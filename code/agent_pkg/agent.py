"""End-to-end per-case marketing decision agent orchestrator."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from .allocator import compute_constrained_allocations
from .analytics import PairPerformance, compute_pair_performances
from .comparisons import analyze_completed_ab_tests, build_proposed_test
from .creative import CreativeIntelligenceEngine
from .llm_client import LLMClient
from .prompts import SYSTEM_PROMPT, build_decision_user_prompt, build_repair_prompt
from .schemas import (
    CaseDecision,
    ComparisonItem,
    CreativeRecItem,
    EvidenceRefItem,
    MarketingRequest,
)
from .tools import EvidenceToolset
from .tracing import save_case_trace
from .validator import ValidationResult, validate_decision


def _build_deterministic_decision(
    request: MarketingRequest,
    brief_source_id: str,
    performances: list[PairPerformance],
    alloc_result: Any,
    ab_analyses: list[Any],
    creative_insights: list[dict[str, Any]],
) -> CaseDecision:
    """Construct a strictly evidence-grounded CaseDecision without fabricating claims."""
    decision_metrics = [p.decision_metric for p in performances]
    comparisons = [a.item for a in ab_analyses]

    creative_recs: list[CreativeRecItem] = []
    ql = request.question.lower()
    if any(k in ql for k in ("timestamp", "opening", "video", "segment", "shot")):
        for ci in creative_insights:
            segs = ci.get("video_segments") or []
            if segs:
                best_seg = max(segs, key=lambda s: (s.get("cta_clicks") or 0))
                if (best_seg.get("cta_clicks") or 0) > 0:
                    creative_recs.append(
                        CreativeRecItem(
                            ad_variant_id=ci["ad_id"],
                            element="video opening",
                            proposed_change=(
                                f"Test opening with the high-engagement segment ({best_seg['window']}) "
                                f"which recorded {best_seg['cta_clicks']} CTA clicks."
                            ),
                            reference=best_seg["window"],
                            reason="Grounded in video_segment_metrics CTA click concentration.",
                            source_id=best_seg["segment_report_id"],
                        )
                    )
                    break

    if not creative_recs and any(k in ql for k in ("copy", "sentence", "line", "peer", "creative", "image", "cup", "poster")):
        # Prefer peer ad if question mentions peer/borrow, else first campaign ad with copy
        target_ci = None
        if "peer" in ql or "borrow" in ql:
            target_ci = next((c for c in creative_insights if c.get("ad_source") == "peer" and c.get("ad_copy")), None)
        if target_ci is None:
            target_ci = next((c for c in creative_insights if c.get("ad_source") == "campaign" and c.get("ad_copy")), None)
        if target_ci is not None:
            copy_snippet = (target_ci.get("ad_copy") or "")[:120]
            creative_recs.append(
                CreativeRecItem(
                    ad_variant_id=target_ci["ad_id"],
                    element="ad copy" if target_ci.get("ad_copy") else "creative asset",
                    proposed_change=f"Test a focused copy/creative refinement on {target_ci['ad_id']} aligned to {request.success_event}.",
                    reference=copy_snippet or None,
                    reason=f"Grounded in {target_ci['ad_id']} ({target_ci.get('ad_source')}) creative catalog record.",
                    source_id=target_ci["ad_id"],
                )
            )

    proposed_cmp = build_proposed_test(request, alloc_result.unallocated_budget_usd, creative_recs)
    if proposed_cmp is not None:
        comparisons.append(proposed_cmp)

    evidence_refs: list[EvidenceRefItem] = [
        EvidenceRefItem(
            source_id=brief_source_id,
            detail=f"Campaign brief for {request.campaign_id} ({request.objective}).",
        )
    ]
    seen_refs = {brief_source_id}
    for p in performances:
        for rid in p.outcome_report_ids + p.secondary_report_ids:
            if rid not in seen_refs:
                seen_refs.add(rid)
                evidence_refs.append(
                    EvidenceRefItem(
                        source_id=rid,
                        detail=f"Metrics for {p.ad_id} in {p.scope_id}: primary={p.primary_status}, secondary={p.secondary_status}.",
                    )
                )
    for a in ab_analyses:
        if a.comparison_id not in seen_refs:
            seen_refs.add(a.comparison_id)
            evidence_refs.append(
                EvidenceRefItem(source_id=a.comparison_id, detail=a.item.finding or "Completed A/B test.")
            )

    alloc_desc = (
        ", ".join(f"{a.ad_variant_id}@{a.scope.scope_id}=${a.allocation_usd}" for a in alloc_result.allocations)
        if alloc_result.allocations
        else "no eligible confirmed placements"
    )
    excl_reasons = [e["reason"] for e in alloc_result.excluded_reasons]
    pending_cnt = sum(1 for r in excl_reasons if "pending" in r)
    sec_fail_cnt = sum(1 for r in excl_reasons if "meets_False" in r)
    cap_cnt = sum(1 for r in excl_reasons if "cap" in r or "capacity" in r)
    excl_notes = []
    if pending_cnt:
        excl_notes.append(f"{pending_cnt} pending/unsettled")
    if sec_fail_cnt:
        excl_notes.append(f"{sec_fail_cnt} secondary-limit failures")
    if cap_cnt:
        excl_notes.append(f"{cap_cnt} capped")
    excl_str = f" Excluded/constrained pairs: {', '.join(excl_notes)}." if excl_notes else ""
    rationale = (
        f"As of {request.as_of.isoformat()}, evaluated {len(performances)} ad-scope pairs for "
        f"{request.objective} with {request.secondary_metric} {request.secondary_operator} {request.secondary_limit_pct}%. "
        f"Allocated to {alloc_desc}; left ${alloc_result.unallocated_budget_usd} unallocated.{excl_str}"
    )

    return CaseDecision(
        case_id=request.case_id,
        allocations_json=alloc_result.allocations,
        unallocated_budget_usd=alloc_result.unallocated_budget_usd,
        decision_metrics_json=decision_metrics,
        creative_recommendations_json=creative_recs,
        comparisons_json=comparisons,
        evidence_refs_json=evidence_refs,
        rationale=rationale,
    )


def process_case(
    request: MarketingRequest,
    toolset: EvidenceToolset,
    creative_engine: CreativeIntelligenceEngine,
    llm_client: LLMClient,
    traces_dir: Path,
) -> tuple[CaseDecision, ValidationResult]:
    """Run full evidence retrieval, analytics, LLM synthesis, validation, and tracing."""
    t0 = time.perf_counter()
    tool_calls_log: list[dict[str, Any]] = []
    valid_source_ids: set[str] = set()

    def _track(res: Any) -> Any:
        valid_source_ids.update(res.source_ids)
        tool_calls_log.append({
            "tool": res.tool_name,
            "as_of": res.as_of_applied.isoformat(),
            "source_count": len(res.source_ids),
        })
        return res.data

    brief = _track(toolset.get_campaign_brief(request.campaign_id, request.as_of))
    ads = _track(toolset.get_ad_catalog(request.campaign_id, request.as_of, include_peers=True))
    scopes = _track(toolset.get_eligible_scopes(request.case_id, request.as_of, include_peer_scopes=False))
    scope_ids = [s.scope_id for s in scopes]
    scopes_by_id = {s.scope_id: s for s in scopes}

    deliveries = _track(toolset.get_delivery_performance(scope_ids, request.as_of))
    delivery_ids = [d.delivery_id for d in deliveries]
    deliveries_by_id = {d.delivery_id: d for d in deliveries}

    outcomes = _track(toolset.get_primary_outcomes(delivery_ids, request.as_of, request.success_event))
    secondaries = _track(toolset.get_secondary_metrics(delivery_ids, request.as_of, request.secondary_metric))
    ad_limits = _track(toolset.get_ad_spending_limits(scope_ids, request.as_of))
    ab_records = _track(toolset.get_completed_ab_tests(delivery_ids, request.as_of))
    vid_segments = _track(toolset.get_video_segment_metrics(delivery_ids, request.as_of))

    # Creative inspection for ads that ran in this case
    ran_ad_ids = {d.ad_id for d in deliveries}
    creative_insights: list[dict[str, Any]] = []
    for ad in ads:
        if ad.ad_id in ran_ad_ids or ad.ad_source == "peer":
            ad_segs = [s for s in vid_segments if deliveries_by_id.get(s.delivery_id) and deliveries_by_id[s.delivery_id].ad_id == ad.ad_id]
            toolset.creative_inspector = creative_engine.inspect_ad
            ci = _track(toolset.inspect_creative_asset(ad, ad_segs, request.as_of))
            creative_insights.append(ci)

    performances = compute_pair_performances(request, scopes_by_id, deliveries, outcomes, secondaries)
    ab_analyses = analyze_completed_ab_tests(request, ab_records, deliveries_by_id, outcomes, secondaries)
    alloc_result = compute_constrained_allocations(request, performances, ad_limits)

    deterministic_decision = _build_deterministic_decision(
        request, brief.source_id, performances, alloc_result, ab_analyses, creative_insights
    )

    decision = deterministic_decision
    llm_tokens = {"prompt_tokens": 0, "completion_tokens": 0}
    repair_attempts = 0
    mode = "deterministic"

    if llm_client.enabled:
        mode = "llm_hybrid"
        packet = {
            "request": request.model_dump(mode="json"),
            "campaign_brief": brief.model_dump(mode="json"),
            "scopes": [s.model_dump(mode="json") for s in scopes],
            "active_ad_limits": [v.model_dump(mode="json") for v in ad_limits.values()],
            "deterministic_metrics": [p.decision_metric.model_dump(mode="json") for p in performances],
            "deterministic_allocations": [a.model_dump(mode="json") for a in alloc_result.allocations],
            "deterministic_unallocated_usd": alloc_result.unallocated_budget_usd,
            "analyzed_ab_tests": [a.item.model_dump(mode="json") for a in ab_analyses],
            "creative_insights": creative_insights,
            "valid_source_ids": sorted(valid_source_ids),
        }
        user_prompt = build_decision_user_prompt(packet)
        try:
            raw_json, tok = llm_client.chat_json(SYSTEM_PROMPT, user_prompt)
            llm_tokens["prompt_tokens"] += tok["prompt_tokens"]
            llm_tokens["completion_tokens"] += tok["completion_tokens"]
            if raw_json:
                candidate = CaseDecision.model_validate_json(raw_json)
                val = validate_decision(
                    candidate, request, scopes_by_id, ad_limits, performances, valid_source_ids
                )
                while not val.passed and repair_attempts < 2:
                    repair_attempts += 1
                    rep_json, r_tok = llm_client.chat_json(
                        SYSTEM_PROMPT, build_repair_prompt(val.errors, raw_json)
                    )
                    llm_tokens["prompt_tokens"] += r_tok["prompt_tokens"]
                    llm_tokens["completion_tokens"] += r_tok["completion_tokens"]
                    if rep_json:
                        raw_json = rep_json
                        candidate = CaseDecision.model_validate_json(raw_json)
                        val = validate_decision(
                            candidate, request, scopes_by_id, ad_limits, performances, valid_source_ids
                        )
                if val.passed:
                    decision = candidate
        except Exception:
            # Fall back to deterministic decision if LLM fails; never fabricate evidence
            mode = "deterministic_fallback"

    final_val = validate_decision(
        decision, request, scopes_by_id, ad_limits, performances, valid_source_ids
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    save_case_trace(
        traces_dir,
        request.case_id,
        {
            "case_id": request.case_id,
            "campaign_id": request.campaign_id,
            "as_of": request.as_of.isoformat(),
            "mode": mode,
            "elapsed_ms": elapsed_ms,
            "llm_tokens": llm_tokens,
            "repair_attempts": repair_attempts,
            "tool_calls": tool_calls_log,
            "valid_source_ids": sorted(valid_source_ids),
            "validation": {"passed": final_val.passed, "errors": final_val.errors},
            "decision": decision.model_dump(mode="json"),
        },
    )
    return decision, final_val
