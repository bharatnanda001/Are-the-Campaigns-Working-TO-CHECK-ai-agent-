"""Unit and integration tests for the marketing decision agent."""

from __future__ import annotations

import csv
import json
import sys
from datetime import date
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = CODE_DIR.parent
DATASET_DIR = REPO_ROOT / "dataset"
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from agent_pkg.allocator import compute_constrained_allocations
from agent_pkg.analytics import compute_pair_performances
from agent_pkg.comparisons import analyze_completed_ab_tests
from agent_pkg.creative import CreativeIntelligenceEngine, ms_to_timestamp
from agent_pkg.ingestion import DatabaseManager, load_campaign_briefs, load_requests, resolve_media_paths
from agent_pkg.llm_client import LLMClient
from agent_pkg.schemas import (
    AdLimitRecord,
    DeliveryRecord,
    MarketingRequest,
    OutcomeRecord,
    ScopeRecord,
    SecondaryRecord,
)
from agent_pkg.temporal import classify_observation_status, resolve_effective_ad_limits
from agent_pkg.tools import EvidenceToolset
from agent_pkg.agent import process_case


def test_ingestion_and_carousel_media():
    db = DatabaseManager(DATASET_DIR)
    briefs = load_campaign_briefs(DATASET_DIR / "campaign_briefs")
    assert len(briefs) == 30
    scored = load_requests(DATASET_DIR / "marketing_requests.csv")
    sample = load_requests(DATASET_DIR / "sample_marketing_requests.csv")
    assert len(scored) == 500
    assert len(sample) == 37

    # Verify newline-separated carousel paths resolve on disk
    conn = db.get_conn("ads.sqlite")
    row = conn.execute("SELECT media_path FROM ads WHERE ad_id = 'ad_36'").fetchone()
    paths = resolve_media_paths(row["media_path"], DATASET_DIR)
    assert len(paths) == 8


def test_temporal_cutoff_and_ad_limits():
    lim_old = AdLimitRecord(
        limit_id="l1", scope_id="s1", ad_id="a1", max_spend_usd=100.0,
        remaining_capacity=None, effective_on=date(2026, 5, 1), reported_on=date(2026, 5, 1), reason="old"
    )
    lim_cur = AdLimitRecord(
        limit_id="l2", scope_id="s1", ad_id="a1", max_spend_usd=50.0,
        remaining_capacity=5, effective_on=date(2026, 5, 10), reported_on=date(2026, 5, 10), reason="cur"
    )
    lim_fut = AdLimitRecord(
        limit_id="l3", scope_id="s1", ad_id="a1", max_spend_usd=200.0,
        remaining_capacity=None, effective_on=date(2026, 5, 20), reported_on=date(2026, 5, 15), reason="future"
    )
    resolved = resolve_effective_ad_limits([lim_old, lim_cur, lim_fut], date(2026, 5, 15))
    assert resolved[("s1", "a1")].limit_id == "l2"

    assert classify_observation_status(None, date(2026, 5, 20), date(2026, 5, 15)) == "pending"
    assert classify_observation_status(None, None, date(2026, 5, 15)) == "unavailable"
    assert classify_observation_status(0, None, date(2026, 5, 15)) == "confirmed"


def test_metrics_zero_denominator_and_allocation():
    req = MarketingRequest(
        case_id="c_test", campaign_id="campaign_03", question="test",
        as_of=date(2026, 6, 5), decision_deadline=date(2026, 6, 7), budget_usd=100.0,
        objective="cost_per_outcome", success_event="ev",
        secondary_metric="sec", secondary_operator="<=", secondary_limit_pct=10.0,
    )
    scopes = {
        "s1": ScopeRecord(scope_id="s1", case_id="c_test", country="US", audience="a", platform="FB", channel="fb", eligible=1, max_spend_usd=60.0),
        "s2": ScopeRecord(scope_id="s2", case_id="c_test", country="US", audience="a", platform="FB", channel="fb", eligible=0, max_spend_usd=60.0),
        "s3": ScopeRecord(scope_id="s3", case_id="c_test", country="US", audience="a", platform="FB", channel="fb", eligible=1, max_spend_usd=80.0),
    }
    delivs = [
        DeliveryRecord(delivery_id="d1", scope_id="s1", delivery_date=date(2026, 6, 1), impressions=1000, clicks=50, spend_usd=50.0, ad_id="a1"),
        DeliveryRecord(delivery_id="d2", scope_id="s2", delivery_date=date(2026, 6, 1), impressions=1000, clicks=50, spend_usd=50.0, ad_id="a1"),
        DeliveryRecord(delivery_id="d3", scope_id="s3", delivery_date=date(2026, 6, 1), impressions=1000, clicks=50, spend_usd=50.0, ad_id="a2"),
    ]
    outs = [
        OutcomeRecord(report_id="o1", delivery_id="d1", event="ev", stage="outcome", count=5, reported_on=date(2026, 6, 4)),
        OutcomeRecord(report_id="o2", delivery_id="d2", event="ev", stage="outcome", count=10, reported_on=date(2026, 6, 4)),
        OutcomeRecord(report_id="o3", delivery_id="d3", event="ev", stage="outcome", count=0, reported_on=date(2026, 6, 4)),
    ]
    secs = [
        SecondaryRecord(report_id="sr1", delivery_id="d1", metric="sec", numerator=1, denominator=20, window_days=7, reported_on=date(2026, 6, 4)),
        SecondaryRecord(report_id="sr2", delivery_id="d2", metric="sec", numerator=0, denominator=20, window_days=7, reported_on=date(2026, 6, 4)),
        SecondaryRecord(report_id="sr3", delivery_id="d3", metric="sec", numerator=1, denominator=20, window_days=7, reported_on=date(2026, 6, 4)),
    ]
    perfs = compute_pair_performances(req, scopes, delivs, outs, secs)
    by_key = {(p.ad_id, p.scope_id): p for p in perfs}
    assert by_key[("a1", "s1")].primary_value == 10.0
    assert by_key[("a1", "s1")].meets_limit is True
    # Zero outcomes -> cost_per_outcome must be unavailable, not ZeroDivisionError
    assert by_key[("a2", "s3")].primary_status == "unavailable"
    assert by_key[("a2", "s3")].primary_value is None

    alloc = compute_constrained_allocations(req, perfs, {})
    assert len(alloc.allocations) == 1
    assert alloc.allocations[0].scope.scope_id == "s1"
    assert alloc.allocations[0].allocation_usd == 60
    assert alloc.unallocated_budget_usd == 40


def test_ab_test_and_creative_timestamp():
    assert ms_to_timestamp(3000) == "00:03"
    assert ms_to_timestamp(7800) == "00:07.8"

    db = DatabaseManager(DATASET_DIR)
    briefs = load_campaign_briefs(DATASET_DIR / "campaign_briefs")
    sample = load_requests(DATASET_DIR / "sample_marketing_requests.csv")
    reqs_by_id = {r.case_id: r for r in sample}
    toolset = EvidenceToolset(db=db, briefs=briefs, requests_by_id=reqs_by_id)
    req = reqs_by_id["case_01"]

    scopes = toolset.get_eligible_scopes(req.case_id, req.as_of).data
    delivs = toolset.get_delivery_performance([s.scope_id for s in scopes], req.as_of).data
    d_ids = [d.delivery_id for d in delivs]
    ab = toolset.get_completed_ab_tests(d_ids, req.as_of).data
    outs = toolset.get_primary_outcomes(d_ids, req.as_of, req.success_event).data
    secs = toolset.get_secondary_metrics(d_ids, req.as_of, req.secondary_metric).data
    analyzed = analyze_completed_ab_tests(req, ab, {d.delivery_id: d for d in delivs}, outs, secs)
    assert len(analyzed) >= 1
    assert analyzed[0].comparison_id == "ab-test_01"


def test_sample_case_end_to_end(tmp_path: Path):
    db = DatabaseManager(DATASET_DIR)
    briefs = load_campaign_briefs(DATASET_DIR / "campaign_briefs")
    sample = load_requests(DATASET_DIR / "sample_marketing_requests.csv")
    reqs_by_id = {r.case_id: r for r in sample}
    toolset = EvidenceToolset(db=db, briefs=briefs, requests_by_id=reqs_by_id)
    llm = LLMClient(force_offline=True)
    ce = CreativeIntelligenceEngine(DATASET_DIR, tmp_path / "cache.json", llm)

    for req in sample[:5]:
        decision, val = process_case(req, toolset, ce, llm, tmp_path / "traces")
        assert val.passed, f"{req.case_id} failed validation: {val.errors}"
        assert (tmp_path / "traces" / f"{req.case_id}.json").exists()
