"""Part 4: 12 custom synthetic evaluation cases using isolated fixtures."""

from __future__ import annotations

import sqlite3
import sys
from datetime import date
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from agent_pkg.allocator import compute_constrained_allocations
from agent_pkg.analytics import compute_pair_performances
from agent_pkg.comparisons import analyze_completed_ab_tests
from agent_pkg.creative import CreativeIntelligenceEngine
from agent_pkg.ingestion import DatabaseManager
from agent_pkg.llm_client import LLMClient
from agent_pkg.schemas import (
    ABTestArmRecord,
    AdLimitRecord,
    AdRecord,
    CampaignBrief,
    DeliveryRecord,
    MarketingRequest,
    OutcomeRecord,
    ScopeRecord,
    SecondaryRecord,
    VideoSegmentRecord,
)
from agent_pkg.temporal import filter_by_cutoff, resolve_effective_ad_limits
from agent_pkg.tools import EvidenceToolset


def _req(**overrides) -> MarketingRequest:
    base = dict(
        case_id="syn_case",
        campaign_id="campaign_syn",
        question="Allocate budget",
        as_of=date(2026, 6, 10),
        decision_deadline=date(2026, 6, 12),
        budget_usd=100.0,
        objective="cost_per_outcome",
        success_event="order",
        secondary_metric="return_rate",
        secondary_operator="<=",
        secondary_limit_pct=10.0,
    )
    base.update(overrides)
    return MarketingRequest(**base)


def _scope(sid="s1", eligible=1, max_spend=100.0) -> ScopeRecord:
    return ScopeRecord(
        scope_id=sid, case_id="syn_case", country="US", audience="all",
        platform="FB", channel="fb_feed", eligible=eligible, max_spend_usd=max_spend,
    )


def _deliv(did="d1", sid="s1", aid="ad_1", ddate=date(2026, 6, 1), clicks=50, spend=50.0) -> DeliveryRecord:
    return DeliveryRecord(
        delivery_id=did, scope_id=sid, delivery_date=ddate,
        impressions=1000, clicks=clicks, spend_usd=spend, ad_id=aid,
    )


def test_01_incomplete_outcome_reporting():
    req = _req()
    scopes = {"s1": _scope()}
    delivs = [_deliv()]
    outs = [OutcomeRecord(report_id="o1", delivery_id="d1", event="order", stage="outcome", count=None, reported_on=date(2026, 6, 9), settles_on=date(2026, 6, 15))]
    secs = [SecondaryRecord(report_id="sr1", delivery_id="d1", metric="return_rate", numerator=1, denominator=20, window_days=7, reported_on=date(2026, 6, 9))]
    perfs = compute_pair_performances(req, scopes, delivs, outs, secs)
    assert perfs[0].primary_status == "pending"
    assert perfs[0].primary_value is None
    alloc = compute_constrained_allocations(req, perfs, {})
    assert alloc.allocations == []
    assert alloc.unallocated_budget_usd == 100


def test_02_missing_secondary_metric_evidence():
    req = _req()
    scopes = {"s1": _scope()}
    delivs = [_deliv()]
    outs = [OutcomeRecord(report_id="o1", delivery_id="d1", event="order", stage="outcome", count=10, reported_on=date(2026, 6, 9))]
    perfs = compute_pair_performances(req, scopes, delivs, outs, [])
    assert perfs[0].secondary_status == "unavailable"
    assert perfs[0].meets_limit is None
    alloc = compute_constrained_allocations(req, perfs, {})
    assert alloc.allocations == []


def test_03_secondary_metric_limit_violation():
    req = _req()
    scopes = {"s1": _scope()}
    delivs = [_deliv()]
    outs = [OutcomeRecord(report_id="o1", delivery_id="d1", event="order", stage="outcome", count=10, reported_on=date(2026, 6, 9))]
    secs = [SecondaryRecord(report_id="sr1", delivery_id="d1", metric="return_rate", numerator=3, denominator=20, window_days=7, reported_on=date(2026, 6, 9))]
    perfs = compute_pair_performances(req, scopes, delivs, outs, secs)
    assert perfs[0].secondary_value == 15.0
    assert perfs[0].meets_limit is False
    alloc = compute_constrained_allocations(req, perfs, {})
    assert alloc.allocations == []


def test_04_very_small_sample_sizes():
    req = _req()
    scopes = {"s1": _scope()}
    delivs = [_deliv(spend=20.0)]
    outs = [OutcomeRecord(report_id="o1", delivery_id="d1", event="order", stage="outcome", count=2, reported_on=date(2026, 6, 9))]
    secs = [SecondaryRecord(report_id="sr1", delivery_id="d1", metric="return_rate", numerator=0, denominator=4, window_days=7, reported_on=date(2026, 6, 9))]
    perfs = compute_pair_performances(req, scopes, delivs, outs, secs)
    assert perfs[0].low_sample_warning is True


def test_05_conflicting_ab_results():
    req = _req()
    delivs = {"d1": _deliv("d1", "s1", "ad_1", spend=60.0), "d2": _deliv("d2", "s1", "ad_2", spend=60.0)}
    ab = [
        ABTestArmRecord(comparison_id="ab1", arm_id="arm_01", delivery_id="d1", assignment_method="rand", changed_element="video", held_fixed="copy", reported_on=date(2026, 6, 8)),
        ABTestArmRecord(comparison_id="ab1", arm_id="arm_02", delivery_id="d2", assignment_method="rand", changed_element="text", held_fixed="copy", reported_on=date(2026, 6, 8)),
    ]
    outs = [
        OutcomeRecord(report_id="o1", delivery_id="d1", event="order", stage="outcome", count=10, reported_on=date(2026, 6, 8)),
        OutcomeRecord(report_id="o2", delivery_id="d2", event="order", stage="outcome", count=6, reported_on=date(2026, 6, 8)),
    ]
    secs = [
        SecondaryRecord(report_id="sr1", delivery_id="d1", metric="return_rate", numerator=4, denominator=20, window_days=7, reported_on=date(2026, 6, 8)),
        SecondaryRecord(report_id="sr2", delivery_id="d2", metric="return_rate", numerator=1, denominator=20, window_days=7, reported_on=date(2026, 6, 8)),
    ]
    analyzed = analyze_completed_ab_tests(req, ab, delivs, outs, secs)
    arms = {a["arm_id"]: a for a in analyzed[0].arm_details}
    assert arms["arm_01"]["cost_per_outcome"] < arms["arm_02"]["cost_per_outcome"]
    assert arms["arm_01"]["meets_limit"] is False
    assert arms["arm_02"]["meets_limit"] is True


def test_06_no_eligible_ads():
    req = _req()
    scopes = {"s1": _scope(eligible=0)}
    delivs = [_deliv()]
    outs = [OutcomeRecord(report_id="o1", delivery_id="d1", event="order", stage="outcome", count=10, reported_on=date(2026, 6, 9))]
    secs = [SecondaryRecord(report_id="sr1", delivery_id="d1", metric="return_rate", numerator=1, denominator=20, window_days=7, reported_on=date(2026, 6, 9))]
    perfs = compute_pair_performances(req, scopes, delivs, outs, secs)
    alloc = compute_constrained_allocations(req, perfs, {})
    assert alloc.allocations == []
    assert alloc.unallocated_budget_usd == 100


def test_07_budget_larger_than_supported_opportunities():
    req = _req(budget_usd=200.0)
    scopes = {"s1": _scope(max_spend=75.0)}
    delivs = [_deliv()]
    outs = [OutcomeRecord(report_id="o1", delivery_id="d1", event="order", stage="outcome", count=10, reported_on=date(2026, 6, 9))]
    secs = [SecondaryRecord(report_id="sr1", delivery_id="d1", metric="return_rate", numerator=1, denominator=20, window_days=7, reported_on=date(2026, 6, 9))]
    perfs = compute_pair_performances(req, scopes, delivs, outs, secs)
    alloc = compute_constrained_allocations(req, perfs, {})
    assert alloc.allocations[0].allocation_usd == 75
    assert alloc.unallocated_budget_usd == 125


def test_08_ad_specific_spending_limits():
    req = _req(budget_usd=100.0)
    scopes = {"s1": _scope(max_spend=100.0)}
    delivs = [_deliv(aid="ad_1"), _deliv("d2", "s1", "ad_2")]
    outs = [
        OutcomeRecord(report_id="o1", delivery_id="d1", event="order", stage="outcome", count=10, reported_on=date(2026, 6, 9)),
        OutcomeRecord(report_id="o2", delivery_id="d2", event="order", stage="outcome", count=8, reported_on=date(2026, 6, 9)),
    ]
    secs = [
        SecondaryRecord(report_id="sr1", delivery_id="d1", metric="return_rate", numerator=1, denominator=20, window_days=7, reported_on=date(2026, 6, 9)),
        SecondaryRecord(report_id="sr2", delivery_id="d2", metric="return_rate", numerator=1, denominator=20, window_days=7, reported_on=date(2026, 6, 9)),
    ]
    limits = resolve_effective_ad_limits([
        AdLimitRecord(limit_id="l1", scope_id="s1", ad_id="ad_1", max_spend_usd=30.0, remaining_capacity=None, effective_on=date(2026, 6, 5), reported_on=date(2026, 6, 5), reason="cap"),
        AdLimitRecord(limit_id="l2", scope_id="s1", ad_id="ad_2", max_spend_usd=50.0, remaining_capacity=0, effective_on=date(2026, 6, 5), reported_on=date(2026, 6, 5), reason="sold out"),
    ], req.as_of)
    perfs = compute_pair_performances(req, scopes, delivs, outs, secs)
    alloc = compute_constrained_allocations(req, perfs, limits)
    assert len(alloc.allocations) == 1
    assert alloc.allocations[0].ad_variant_id == "ad_1"
    assert alloc.allocations[0].allocation_usd == 30
    assert alloc.unallocated_budget_usd == 70


def test_09_creative_variants_different_performance():
    req = _req(budget_usd=80.0)
    scopes = {"s1": _scope(max_spend=80.0)}
    delivs = [_deliv("d1", "s1", "ad_1", spend=50.0), _deliv("d2", "s1", "ad_2", spend=50.0)]
    outs = [
        OutcomeRecord(report_id="o1", delivery_id="d1", event="order", stage="outcome", count=5, reported_on=date(2026, 6, 9)),
        OutcomeRecord(report_id="o2", delivery_id="d2", event="order", stage="outcome", count=10, reported_on=date(2026, 6, 9)),
    ]
    secs = [
        SecondaryRecord(report_id="sr1", delivery_id="d1", metric="return_rate", numerator=1, denominator=20, window_days=7, reported_on=date(2026, 6, 9)),
        SecondaryRecord(report_id="sr2", delivery_id="d2", metric="return_rate", numerator=1, denominator=20, window_days=7, reported_on=date(2026, 6, 9)),
    ]
    perfs = compute_pair_performances(req, scopes, delivs, outs, secs)
    alloc = compute_constrained_allocations(req, perfs, {})
    assert alloc.allocations[0].ad_variant_id == "ad_2"
    assert alloc.allocations[0].allocation_usd == 80


def test_10_evidence_only_after_as_of():
    as_of = date(2026, 6, 10)
    delivs = [
        _deliv("d1", ddate=date(2026, 6, 9)),
        _deliv("d_future", ddate=date(2026, 6, 12)),
    ]
    kept = filter_by_cutoff(delivs, "delivery_date", as_of)
    assert [d.delivery_id for d in kept] == ["d1"]


def test_11_video_engagement_contradicts_clicks(tmp_path: Path):
    ce = CreativeIntelligenceEngine(tmp_path, tmp_path / "cache.json", LLMClient(force_offline=True))
    ad = AdRecord(ad_id="ad_v", campaign_id="c1", ad_copy="Watch", cta="Shop", media_path="", ad_source="campaign", brand="B")
    segs = [
        VideoSegmentRecord(segment_report_id="vs1", delivery_id="d1", segment_start_ms=0, segment_end_ms=3000, playbacks_at_start=1000, playbacks_at_end=200, cta_clicks=2, reported_on=date(2026, 6, 9)),
    ]
    info = ce.inspect_ad(ad, segs)
    assert info["video_segments"][0]["retention_pct"] == 20.0


def test_12_highest_click_ad_not_best_business_outcome():
    req = _req(budget_usd=100.0)
    scopes = {"s1": _scope(max_spend=100.0)}
    # ad_clickbait has 200 clicks but only 2 outcomes ($25/outcome); ad_winner has 40 clicks but 10 outcomes ($5/outcome)
    delivs = [
        _deliv("d1", "s1", "ad_clickbait", clicks=200, spend=50.0),
        _deliv("d2", "s1", "ad_winner", clicks=40, spend=50.0),
    ]
    outs = [
        OutcomeRecord(report_id="o1", delivery_id="d1", event="order", stage="outcome", count=2, reported_on=date(2026, 6, 9)),
        OutcomeRecord(report_id="o2", delivery_id="d2", event="order", stage="outcome", count=10, reported_on=date(2026, 6, 9)),
    ]
    secs = [
        SecondaryRecord(report_id="sr1", delivery_id="d1", metric="return_rate", numerator=1, denominator=20, window_days=7, reported_on=date(2026, 6, 9)),
        SecondaryRecord(report_id="sr2", delivery_id="d2", metric="return_rate", numerator=1, denominator=20, window_days=7, reported_on=date(2026, 6, 9)),
    ]
    perfs = compute_pair_performances(req, scopes, delivs, outs, secs)
    alloc = compute_constrained_allocations(req, perfs, {})
    assert alloc.allocations[0].ad_variant_id == "ad_winner"
    assert alloc.allocations[0].allocation_usd == 100


def test_13_aggregate_scope_cap_across_multiple_ads():
    req = _req(budget_usd=100.0)
    scopes = {"s1": _scope(max_spend=77.0)}
    delivs = [_deliv("d1", "s1", "ad_1", spend=50.0), _deliv("d2", "s1", "ad_2", spend=50.0)]
    outs = [
        OutcomeRecord(report_id="o1", delivery_id="d1", event="order", stage="outcome", count=10, reported_on=date(2026, 6, 9)),
        OutcomeRecord(report_id="o2", delivery_id="d2", event="order", stage="outcome", count=5, reported_on=date(2026, 6, 9)),
    ]
    secs = [
        SecondaryRecord(report_id="sr1", delivery_id="d1", metric="return_rate", numerator=1, denominator=20, window_days=7, reported_on=date(2026, 6, 9)),
        SecondaryRecord(report_id="sr2", delivery_id="d2", metric="return_rate", numerator=1, denominator=20, window_days=7, reported_on=date(2026, 6, 9)),
    ]
    perfs = compute_pair_performances(req, scopes, delivs, outs, secs)
    alloc = compute_constrained_allocations(req, perfs, {})
    assert len(alloc.allocations) == 1
    assert alloc.allocations[0].ad_variant_id == "ad_1"
    assert alloc.allocations[0].allocation_usd == 77
    assert alloc.unallocated_budget_usd == 23
