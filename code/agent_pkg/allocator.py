"""Constrained budget allocation engine respecting eligibility, scope-level caps, and secondary limits."""

from __future__ import annotations

from dataclasses import dataclass

from .analytics import PairPerformance
from .schemas import AdLimitRecord, AllocationItem, MarketingRequest, ScopeRef


@dataclass
class AllocationResult:
    allocations: list[AllocationItem]
    unallocated_budget_usd: float | int
    excluded_reasons: list[dict]


def _clean_num(val: float) -> float | int:
    return int(round(val)) if abs(val - round(val)) < 1e-6 else round(val, 2)


def compute_constrained_allocations(
    request: MarketingRequest,
    performances: list[PairPerformance],
    ad_limits: dict[tuple[str, str], AdLimitRecord],
) -> AllocationResult:
    """Allocate budget across eligible, secondary-compliant, confirmed pairs within aggregate scope & ad caps."""
    candidates: list[tuple[float, PairPerformance, float]] = []
    excluded: list[dict] = []
    scope_remaining: dict[str, float] = {}

    for perf in performances:
        scope = perf.scope
        if scope is None or scope.case_id != request.case_id or scope.eligible != 1:
            excluded.append({"ad_id": perf.ad_id, "scope_id": perf.scope_id, "reason": "ineligible_or_peer_scope"})
            continue

        if perf.scope_id not in scope_remaining:
            scope_remaining[perf.scope_id] = (
                scope.max_spend_usd if scope.max_spend_usd is not None else request.budget_usd
            )

        if perf.primary_status != "confirmed" or perf.primary_value is None:
            excluded.append({"ad_id": perf.ad_id, "scope_id": perf.scope_id, "reason": f"primary_{perf.primary_status}"})
            continue

        if perf.secondary_status != "confirmed" or perf.meets_limit is not True:
            excluded.append({"ad_id": perf.ad_id, "scope_id": perf.scope_id, "reason": f"secondary_{perf.secondary_status}_meets_{perf.meets_limit}"})
            continue

        ad_cap = request.budget_usd
        lim = ad_limits.get((perf.scope_id, perf.ad_id))
        if lim is not None:
            if lim.remaining_capacity is not None and lim.remaining_capacity <= 0:
                excluded.append({"ad_id": perf.ad_id, "scope_id": perf.scope_id, "reason": f"remaining_capacity_0 ({lim.limit_id})"})
                continue
            if lim.max_spend_usd is not None:
                ad_cap = min(ad_cap, lim.max_spend_usd)

        if ad_cap <= 0 or scope_remaining[perf.scope_id] <= 0:
            excluded.append({"ad_id": perf.ad_id, "scope_id": perf.scope_id, "reason": "zero_spend_cap"})
            continue

        # Rank by per-dollar efficiency so historical spend volume does not bias allocation
        spend = max(perf.spend_usd, 1e-6)
        if request.objective == "cost_per_outcome":
            rank_key = perf.primary_value
        elif request.objective == "net_value":
            rank_key = -(perf.primary_value / spend)
        else:  # max_confirmed_outcomes
            rank_key = -(perf.primary_value / spend)

        candidates.append((rank_key, perf, ad_cap))

    candidates.sort(key=lambda x: (x[0], x[1].ad_id, x[1].scope_id))

    remaining = request.budget_usd
    allocations: list[AllocationItem] = []
    seen_pairs: set[tuple[str, str]] = set()

    for _, perf, ad_cap in candidates:
        if remaining <= 1e-9:
            break
        pair = (perf.ad_id, perf.scope_id)
        if pair in seen_pairs:
            continue
        s_rem = scope_remaining.get(perf.scope_id, 0.0)
        if s_rem <= 1e-9:
            continue
        alloc_amt = min(remaining, ad_cap, s_rem)
        if alloc_amt > 1e-9:
            seen_pairs.add(pair)
            allocations.append(
                AllocationItem(
                    ad_variant_id=perf.ad_id,
                    scope=ScopeRef(scope_id=perf.scope_id),
                    allocation_usd=_clean_num(alloc_amt),
                )
            )
            remaining -= alloc_amt
            scope_remaining[perf.scope_id] = s_rem - alloc_amt

    unallocated = _clean_num(max(0.0, remaining))
    return AllocationResult(
        allocations=allocations,
        unallocated_budget_usd=unallocated,
        excluded_reasons=excluded,
    )
