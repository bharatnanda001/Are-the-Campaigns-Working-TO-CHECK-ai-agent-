"""A/B test comparison engine for completed experiments and proposed test feasibility."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from .analytics import evaluate_operator
from .schemas import (
    ABTestArmRecord,
    ComparisonItem,
    DeliveryRecord,
    MarketingRequest,
    OutcomeRecord,
    SecondaryRecord,
)
from .temporal import classify_observation_status


@dataclass
class AnalyzedABTest:
    comparison_id: str
    item: ComparisonItem
    arm_details: list[dict]
    source_ids: list[str]


def analyze_completed_ab_tests(
    request: MarketingRequest,
    ab_records: list[ABTestArmRecord],
    deliveries_by_id: dict[str, DeliveryRecord],
    outcomes: list[OutcomeRecord],
    secondaries: list[SecondaryRecord],
) -> list[AnalyzedABTest]:
    """Summarize each completed A/B comparison_id visible by as_of."""
    by_comp: dict[str, list[ABTestArmRecord]] = defaultdict(list)
    for r in ab_records:
        by_comp[r.comparison_id].append(r)

    out_by_deliv = {
        o.delivery_id: o
        for o in outcomes
        if o.event == request.success_event and o.stage == "outcome"
    }
    sec_by_deliv = {
        s.delivery_id: s
        for s in secondaries
        if s.metric == request.secondary_metric
    }

    analyzed: list[AnalyzedABTest] = []
    for comp_id, rows in sorted(by_comp.items()):
        by_arm: dict[str, list[ABTestArmRecord]] = defaultdict(list)
        for r in rows:
            by_arm[r.arm_id].append(r)

        arm_names = sorted(by_arm.keys())
        arm_details: list[dict] = []
        source_ids: list[str] = [comp_id]
        finding_parts: list[str] = []

        for arm_id in arm_names:
            arm_rows = by_arm[arm_id]
            d_ids = [ar.delivery_id for ar in arm_rows]
            delivs = [deliveries_by_id[d] for d in d_ids if d in deliveries_by_id]
            spend = sum(d.spend_usd for d in delivs)

            arm_outs = [out_by_deliv[d] for d in d_ids if d in out_by_deliv]
            if not arm_outs or any(o.count is None for o in arm_outs):
                out_count = None
                out_status = "pending" if any(
                    classify_observation_status(o.count, o.settles_on, request.as_of) == "pending"
                    for o in arm_outs
                ) else "unavailable"
            else:
                out_count = sum(int(o.count or 0) for o in arm_outs)
                out_status = "confirmed"

            arm_secs = [sec_by_deliv[d] for d in d_ids if d in sec_by_deliv]
            if not arm_secs or any(s.numerator is None for s in arm_secs):
                sec_num = None
                sec_den = sum(int(s.denominator or 0) for s in arm_secs if s.denominator is not None)
                sec_status = "pending" if any(
                    classify_observation_status(s.numerator, s.settles_on, request.as_of) == "pending"
                    for s in arm_secs
                ) else "unavailable"
                sec_rate = None
                meets = None
            else:
                sec_num = sum(int(s.numerator or 0) for s in arm_secs)
                sec_den = sum(int(s.denominator or 0) for s in arm_secs)
                sec_status = "confirmed" if sec_den > 0 else "unavailable"
                sec_rate = round(100.0 * sec_num / sec_den, 2) if sec_den > 0 else None
                meets = (
                    evaluate_operator(sec_rate, request.secondary_operator, request.secondary_limit_pct)
                    if sec_rate is not None
                    else None
                )

            cpo = round(spend / out_count, 2) if (out_count and out_count > 0) else None
            source_ids.extend([o.report_id for o in arm_outs])
            source_ids.extend([s.report_id for s in arm_secs])

            arm_details.append({
                "arm_id": arm_id,
                "delivery_ids": d_ids,
                "spend_usd": spend,
                "outcomes": out_count,
                "outcome_status": out_status,
                "cost_per_outcome": cpo,
                "secondary_num": sec_num,
                "secondary_den": sec_den,
                "secondary_rate_pct": sec_rate,
                "secondary_status": sec_status,
                "meets_limit": meets,
            })

            p_str = (
                f"${cpo}/outcome (${spend:.0f} / {out_count})"
                if cpo is not None
                else f"outcomes {out_status}"
            )
            s_str = (
                f"{sec_rate}% ({sec_num}/{sec_den}, meets_limit={meets})"
                if sec_rate is not None
                else f"secondary {sec_status}"
            )
            finding_parts.append(f"{arm_id} ({','.join(d_ids)}): {p_str}; {request.secondary_metric} {s_str}")

        varied_texts = sorted({r.changed_element for r in rows})
        fixed_texts = sorted({r.held_fixed for r in rows})
        item = ComparisonItem(
            status="analyzed",
            comparison_id=comp_id,
            arms=arm_names,
            varied=varied_texts,
            held_fixed=fixed_texts,
            finding=" | ".join(finding_parts),
        )
        analyzed.append(
            AnalyzedABTest(
                comparison_id=comp_id,
                item=item,
                arm_details=arm_details,
                source_ids=sorted(set(source_ids)),
            )
        )

    return analyzed


def build_proposed_test(
    request: MarketingRequest,
    unallocated_budget_usd: float | int,
    creative_recs: list,
) -> ComparisonItem | None:
    """Build a grounded status='proposed' A/B test when the request asks for a future test."""
    q = request.question
    ql = q.lower()
    asks_test = any(
        kw in ql
        for kw in (
            "propose",
            "future test",
            "follow-up test",
            "experiment",
            "testable",
            "opening-shot test",
            "opening shot",
            "what to test",
        )
    )
    if not asks_test:
        return None

    # Parse per-arm cost or total test cost if stated in question
    est_cost: float | None = None
    m_per_arm = re.search(
        r"\$([0-9]+(?:\.[0-9]+)?)\s+(?:of\s+media\s+)?(?:for\s+each|per)\s+arm", ql
    )
    if m_per_arm:
        est_cost = 2.0 * float(m_per_arm.group(1))
        m_fee = re.search(r"\$([0-9]+(?:\.[0-9]+)?)\s+(?:one-time|setup|production)?\s*fee", ql)
        if m_fee:
            est_cost += float(m_fee.group(1))

    avail = float(unallocated_budget_usd)
    fits_budget: bool | None = (avail >= est_cost) if est_cost is not None else None

    # Check if question mentions a specific date for using the result
    fits_deadline: bool | None = None
    m_date = re.search(r"by\s+(20\d{2}-\d{2}-\d{2})", ql)
    if m_date:
        target_dt = date.fromisoformat(m_date.group(1))
        # Conservative 7-day delivery + reporting settlement check
        fits_deadline = (request.as_of + timedelta(days=7)) <= target_dt

    if creative_recs:
        rec = creative_recs[0]
        element = rec.element
        arms = [f"control ({rec.ad_variant_id or 'current'} {element})", f"treatment ({rec.proposed_change[:60]})"]
        varied = [element]
    elif "copy" in ql or "sentence" in ql or "line" in ql:
        arms = ["current ad copy", "revised copy variant"]
        varied = ["ad copy"]
    else:
        arms = ["current creative", "proposed creative variant"]
        varied = ["creative element"]

    obj_phrase = {
        "cost_per_outcome": f"lowers cost per {request.success_event}",
        "net_value": f"increases net value from {request.success_event}",
        "max_confirmed_outcomes": f"increases confirmed {request.success_event} count",
    }[request.objective]

    decision_rule = (
        f"Switch if the treatment {obj_phrase} and {request.secondary_metric} stays "
        f"{request.secondary_operator} {request.secondary_limit_pct}% after both arms settle."
    )

    return ComparisonItem(
        status="proposed",
        comparison_id=None,
        arms=arms,
        varied=varied,
        held_fixed=["audience", "placement", "offer", "equal arm spend"],
        decision_rule=decision_rule,
        estimated_cost_usd=int(est_cost) if est_cost is not None and est_cost.is_integer() else est_cost,
        available_for_test_usd=int(avail) if avail.is_integer() else avail,
        fits_budget=fits_budget,
        fits_deadline=fits_deadline,
    )
