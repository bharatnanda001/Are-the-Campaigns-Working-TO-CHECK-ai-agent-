"""Independent validator for allocations, metrics, cutoff compliance, and citations."""

from __future__ import annotations

from dataclasses import dataclass, field

from .analytics import PairPerformance
from .schemas import AdLimitRecord, CaseDecision, MarketingRequest, ScopeRecord


@dataclass
class ValidationResult:
    passed: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def validate_decision(
    decision: CaseDecision,
    request: MarketingRequest,
    scopes_by_id: dict[str, ScopeRecord],
    ad_limits: dict[tuple[str, str], AdLimitRecord],
    performances: list[PairPerformance],
    valid_source_ids: set[str],
) -> ValidationResult:
    errors: list[str] = []
    warnings: list[str] = []

    if decision.case_id != request.case_id:
        errors.append(f"case_id mismatch: {decision.case_id} != {request.case_id}")

    # 1. Budget reconciliation
    alloc_sum = sum(float(a.allocation_usd) for a in decision.allocations_json)
    unalloc = float(decision.unallocated_budget_usd)
    if alloc_sum < -1e-6 or unalloc < -1e-6:
        errors.append("Negative allocation_usd or unallocated_budget_usd")
    if abs((alloc_sum + unalloc) - request.budget_usd) > 0.05:
        errors.append(
            f"Budget reconciliation failed: alloc_sum({alloc_sum}) + unalloc({unalloc}) != budget_usd({request.budget_usd})"
        )

    # 2. Eligibility, duplicate, aggregate scope cap, ad cap, and secondary limit checks
    perf_map = {(p.ad_id, p.scope_id): p for p in performances}
    seen_pairs: set[tuple[str, str]] = set()
    scope_totals: dict[str, float] = {}
    for a in decision.allocations_json:
        sid = a.scope.scope_id
        aid = a.ad_variant_id
        pair = (aid, sid)
        if pair in seen_pairs:
            errors.append(f"Duplicate allocation for {pair}")
        seen_pairs.add(pair)
        scope_totals[sid] = scope_totals.get(sid, 0.0) + float(a.allocation_usd)

        scope = scopes_by_id.get(sid)
        if scope is None or scope.case_id != request.case_id or scope.eligible != 1:
            errors.append(f"Ineligible or invalid scope {sid} for {request.case_id}")
        else:
            if scope.max_spend_usd is not None and scope_totals[sid] > scope.max_spend_usd + 1e-6:
                errors.append(f"Aggregate scope allocation {scope_totals[sid]} exceeds scope {sid} cap {scope.max_spend_usd}")

        lim = ad_limits.get((sid, aid))
        if lim is not None:
            if lim.remaining_capacity is not None and lim.remaining_capacity <= 0 and a.allocation_usd > 0:
                errors.append(f"Allocation {pair} violates remaining_capacity=0 ({lim.limit_id})")
            if lim.max_spend_usd is not None and a.allocation_usd > lim.max_spend_usd + 1e-6:
                errors.append(f"Allocation {a.allocation_usd} exceeds ad_limit {lim.max_spend_usd} ({lim.limit_id})")

        perf = perf_map.get(pair)
        if perf is not None:
            if perf.secondary_status != "confirmed" or perf.meets_limit is False:
                errors.append(f"Allocated {pair} fails or lacks confirmed secondary limit")
            if perf.primary_status != "confirmed":
                errors.append(f"Allocated {pair} has non-confirmed primary status: {perf.primary_status}")

    # 3. Metric recalculation check
    for dm in decision.decision_metrics_json:
        pair = (dm.ad_variant_id, dm.scope.scope_id)
        expected = perf_map.get(pair)
        if expected is not None:
            exp_dm = expected.decision_metric
            if dm.primary.status != exp_dm.primary.status:
                errors.append(f"Primary status mismatch for {pair}: {dm.primary.status} != {exp_dm.primary.status}")
            if dm.secondary.meets_limit != exp_dm.secondary.meets_limit:
                errors.append(
                    f"Secondary meets_limit mismatch for {pair}: {dm.secondary.meets_limit} != {exp_dm.secondary.meets_limit}"
                )

    # 4. Citation check
    for ref in decision.evidence_refs_json:
        if ref.source_id not in valid_source_ids:
            errors.append(f"Unverified or out-of-cutoff source_id cited: {ref.source_id}")

    if not decision.rationale.strip():
        errors.append("Rationale cannot be empty")

    return ValidationResult(passed=len(errors) == 0, errors=errors, warnings=warnings)
