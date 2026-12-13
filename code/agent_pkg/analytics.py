"""Deterministic marketing analytics engine for primary and secondary metrics."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from .schemas import (
    DecisionMetricItem,
    DeliveryRecord,
    MarketingRequest,
    MetricStatus,
    OutcomeRecord,
    PrimaryMetricVal,
    ScopeRecord,
    ScopeRef,
    SecondaryMetricVal,
    SecondaryRecord,
)
from .temporal import classify_observation_status


@dataclass
class PairPerformance:
    ad_id: str
    scope_id: str
    scope: ScopeRecord | None
    deliveries: list[DeliveryRecord]
    spend_usd: float
    impressions: int
    clicks: int
    outcomes: int | None
    outcome_status: MetricStatus
    outcome_report_ids: list[str]
    secondary_num: int | None
    secondary_den: int | None
    secondary_status: MetricStatus
    secondary_report_ids: list[str]
    primary_value: float | None
    primary_unit: str
    primary_status: MetricStatus
    secondary_value: float | None
    meets_limit: bool | None
    low_sample_warning: bool
    decision_metric: DecisionMetricItem


def extract_ad_unit_contributions(question: str) -> dict[str, float]:
    """Parse per-ad contribution amounts from question text when net_value omits outcome_value_usd."""
    out: dict[str, float] = {}
    for m in re.finditer(r"\$([0-9]+(?:\.[0-9]+)?)\s+(?:per\s+[\w\s]+?\s+)?for\s+(ad_\d+)", question, re.I):
        out[m.group(2)] = float(m.group(1))
    for m in re.finditer(r"(ad_\d+)\s*(?:is|at|=|:)\s*\$([0-9]+(?:\.[0-9]+)?)", question, re.I):
        out[m.group(1)] = float(m.group(2))
    return out


def evaluate_operator(value: float, operator: str, limit: float) -> bool:
    if operator == "<=":
        return value <= limit + 1e-9
    return value >= limit - 1e-9


def compute_pair_performances(
    request: MarketingRequest,
    scopes_by_id: dict[str, ScopeRecord],
    deliveries: list[DeliveryRecord],
    outcomes: list[OutcomeRecord],
    secondaries: list[SecondaryRecord],
) -> list[PairPerformance]:
    """Aggregate deliveries by (ad_id, scope_id) and compute exact primary/secondary metrics."""
    by_pair: dict[tuple[str, str], list[DeliveryRecord]] = defaultdict(list)
    for d in deliveries:
        by_pair[(d.ad_id, d.scope_id)].append(d)

    out_by_deliv: dict[str, list[OutcomeRecord]] = defaultdict(list)
    for o in outcomes:
        if o.event == request.success_event and o.stage == "outcome":
            out_by_deliv[o.delivery_id].append(o)

    sec_by_deliv: dict[str, list[SecondaryRecord]] = defaultdict(list)
    for s in secondaries:
        if s.metric == request.secondary_metric:
            sec_by_deliv[s.delivery_id].append(s)

    ad_contribs = extract_ad_unit_contributions(request.question)
    results: list[PairPerformance] = []

    for (ad_id, scope_id), delivs in sorted(by_pair.items()):
        total_spend = sum(d.spend_usd for d in delivs)
        total_impr = sum(d.impressions for d in delivs)
        total_clicks = sum(d.clicks for d in delivs)

        # Outcomes aggregation
        rel_outcomes: list[OutcomeRecord] = []
        for d in delivs:
            # Take latest report per delivery if multiple exist
            recs = out_by_deliv.get(d.delivery_id, [])
            if recs:
                rel_outcomes.append(max(recs, key=lambda r: (r.reported_on, r.report_id)))

        if not rel_outcomes:
            outcomes_sum = None
            out_status: MetricStatus = "unavailable"
        elif any(r.count is None for r in rel_outcomes):
            outcomes_sum = None
            pending_any = any(
                classify_observation_status(r.count, r.settles_on, request.as_of) == "pending"
                for r in rel_outcomes
            )
            out_status = "pending" if pending_any else "unavailable"
        else:
            outcomes_sum = sum(int(r.count or 0) for r in rel_outcomes)
            out_status = "confirmed"

        # Secondary aggregation
        rel_secs: list[SecondaryRecord] = []
        for d in delivs:
            recs = sec_by_deliv.get(d.delivery_id, [])
            if recs:
                rel_secs.append(max(recs, key=lambda r: (r.reported_on, r.report_id)))

        if not rel_secs:
            sec_num = None
            sec_den = None
            sec_status: MetricStatus = "unavailable"
        elif any(r.numerator is None for r in rel_secs):
            sec_num = None
            sec_den = sum(int(r.denominator or 0) for r in rel_secs if r.denominator is not None)
            pending_any = any(
                classify_observation_status(r.numerator, r.settles_on, request.as_of) == "pending"
                for r in rel_secs
            )
            sec_status = "pending" if pending_any else "unavailable"
        else:
            sec_num = sum(int(r.numerator or 0) for r in rel_secs)
            sec_den = sum(int(r.denominator or 0) for r in rel_secs)
            sec_status = "confirmed" if sec_den > 0 else "unavailable"

        # Primary metric calculation
        primary_val: float | None = None
        primary_status: MetricStatus = out_status
        if request.objective == "cost_per_outcome":
            primary_unit = "USD"
            if out_status == "confirmed" and outcomes_sum is not None:
                if outcomes_sum > 0:
                    primary_val = round(total_spend / outcomes_sum, 4)
                else:
                    primary_val = None
                    primary_status = "unavailable"
        elif request.objective == "max_confirmed_outcomes":
            primary_unit = "count"
            if out_status == "confirmed" and outcomes_sum is not None:
                primary_val = float(outcomes_sum)
        else:  # net_value
            primary_unit = "USD"
            if out_status == "confirmed" and outcomes_sum is not None:
                unit_val = ad_contribs.get(ad_id, request.outcome_value_usd)
                inc_cost = request.incentive_cost_usd or 0.0
                if unit_val is not None:
                    primary_val = round(outcomes_sum * (unit_val - inc_cost) - total_spend, 4)
                else:
                    primary_val = None
                    primary_status = "unavailable"

        # Secondary metric calculation
        sec_val: float | None = None
        meets_limit: bool | None = None
        if sec_status == "confirmed" and sec_num is not None and sec_den and sec_den > 0:
            sec_val = round(100.0 * sec_num / sec_den, 4)
            meets_limit = evaluate_operator(sec_val, request.secondary_operator, request.secondary_limit_pct)

        low_sample = (
            (outcomes_sum is not None and outcomes_sum < 5)
            or (sec_den is not None and sec_den < 20)
        )

        dm = DecisionMetricItem(
            ad_variant_id=ad_id,
            scope=ScopeRef(scope_id=scope_id),
            primary=PrimaryMetricVal(
                name=request.objective,
                value=primary_val,
                unit=primary_unit,
                status=primary_status,
            ),
            secondary=SecondaryMetricVal(
                name=request.secondary_metric,
                value=sec_val,
                unit="percent",
                status=sec_status,
                operator=request.secondary_operator,
                limit=request.secondary_limit_pct,
                meets_limit=meets_limit,
            ),
        )

        results.append(
            PairPerformance(
                ad_id=ad_id,
                scope_id=scope_id,
                scope=scopes_by_id.get(scope_id),
                deliveries=delivs,
                spend_usd=total_spend,
                impressions=total_impr,
                clicks=total_clicks,
                outcomes=outcomes_sum,
                outcome_status=out_status,
                outcome_report_ids=[r.report_id for r in rel_outcomes],
                secondary_num=sec_num,
                secondary_den=sec_den,
                secondary_status=sec_status,
                secondary_report_ids=[r.report_id for r in rel_secs],
                primary_value=primary_val,
                primary_unit=primary_unit,
                primary_status=primary_status,
                secondary_value=sec_val,
                meets_limit=meets_limit,
                low_sample_warning=low_sample,
                decision_metric=dm,
            )
        )

    return results
