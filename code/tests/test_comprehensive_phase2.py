"""Comprehensive Phase 2 unit, boundary, malformed-input, and integration tests."""

from __future__ import annotations

import csv
import json
import sys
from datetime import date
from pathlib import Path

import pytest

CODE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = CODE_DIR.parent
DATASET_DIR = REPO_ROOT / "dataset"
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from agent_pkg.allocator import compute_constrained_allocations
from agent_pkg.analytics import compute_pair_performances, extract_ad_unit_contributions
from agent_pkg.comparisons import build_proposed_test
from agent_pkg.ingestion import load_requests
from agent_pkg.schemas import (
    CaseDecision,
    DeliveryRecord,
    MarketingRequest,
    OutcomeRecord,
    ScopeRecord,
    SecondaryRecord,
)
from agent_pkg.validator import validate_decision


def test_boundary_zero_budget_request():
    req = MarketingRequest(
        case_id="c_zero",
        campaign_id="campaign_03",
        question="Seattle has already assigned the spend.",
        as_of=date(2026, 6, 15),
        decision_deadline=date(2026, 6, 17),
        budget_usd=0.0,
        objective="cost_per_outcome",
        success_event="order",
        secondary_metric="uninstall_rate",
        secondary_operator="<=",
        secondary_limit_pct=10.0,
    )
    scopes = {"s1": ScopeRecord(scope_id="s1", case_id="c_zero", country="US", audience="a", platform="FB", channel="fb", eligible=1, max_spend_usd=50.0)}
    delivs = [DeliveryRecord(delivery_id="d1", scope_id="s1", delivery_date=date(2026, 6, 10), impressions=1000, clicks=50, spend_usd=50.0, ad_id="a1")]
    outs = [OutcomeRecord(report_id="o1", delivery_id="d1", event="order", stage="outcome", count=5, reported_on=date(2026, 6, 14))]
    secs = [SecondaryRecord(report_id="sr1", delivery_id="d1", metric="uninstall_rate", numerator=1, denominator=25, window_days=7, reported_on=date(2026, 6, 14))]
    perfs = compute_pair_performances(req, scopes, delivs, outs, secs)
    alloc = compute_constrained_allocations(req, perfs, {})
    assert alloc.allocations == []
    assert alloc.unallocated_budget_usd == 0


def test_malformed_csv_missing_file(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        load_requests(tmp_path / "does_not_exist.csv")


def test_duplicate_case_id_rejected(tmp_path: Path):
    dup_csv = tmp_path / "dup.csv"
    row = "c1,camp1,q,2026-06-10,2026-06-12,100,cost_per_outcome,ev,,,sec,<=,10\n"
    dup_csv.write_text(
        "case_id,campaign_id,question,as_of,decision_deadline,budget_usd,objective,success_event,outcome_value_usd,incentive_cost_usd,secondary_metric,secondary_operator,secondary_limit_pct\n"
        + row + row,
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Duplicate case_id"):
        load_requests(dup_csv)


def test_net_value_question_contribution_parsing():
    q = "The signed contribution terms published on 2026-12-15 are $22 per qualifying unit for ad_09 and $25 for ad_11."
    contribs = extract_ad_unit_contributions(q)
    assert contribs["ad_09"] == 22.0
    assert contribs["ad_11"] == 25.0


def test_validator_rejects_unverified_citation_and_budget_mismatch():
    req = MarketingRequest(
        case_id="c_val",
        campaign_id="campaign_03",
        question="test",
        as_of=date(2026, 6, 10),
        decision_deadline=date(2026, 6, 12),
        budget_usd=100.0,
        objective="cost_per_outcome",
        success_event="order",
        secondary_metric="ret",
        secondary_operator="<=",
        secondary_limit_pct=10.0,
    )
    bad = CaseDecision(
        case_id="c_val",
        allocations_json=[],
        unallocated_budget_usd=50.0,  # mismatch: 0 + 50 != 100
        decision_metrics_json=[],
        creative_recommendations_json=[],
        comparisons_json=[],
        evidence_refs_json=[{"source_id": "fake_id_999", "detail": "fabricated"}],
        rationale="test",
    )
    res = validate_decision(bad, req, {}, {}, [], {"campaign_brief:starbucks.md"})
    assert not res.passed
    assert any("Budget reconciliation" in e for e in res.errors)
    assert any("fake_id_999" in e for e in res.errors)


def test_scored_output_csv_contract_if_present():
    out_csv = REPO_ROOT / "output.csv"
    if not out_csv.exists():
        pytest.skip("output.csv not yet generated")
    raw = out_csv.read_bytes()
    assert b"\r\n" not in raw
    with open(out_csv, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == [
            "case_id",
            "allocations_json",
            "unallocated_budget_usd",
            "decision_metrics_json",
            "creative_recommendations_json",
            "comparisons_json",
            "evidence_refs_json",
            "rationale",
        ]
        rows = list(reader)
    assert len(rows) == 500
    assert len({r["case_id"] for r in rows}) == 500
    for r in rows:
        for col in [
            "allocations_json",
            "decision_metrics_json",
            "creative_recommendations_json",
            "comparisons_json",
            "evidence_refs_json",
        ]:
            assert isinstance(json.loads(r[col]), list)


def test_proposed_test_cost_and_deadline_feasibility():
    req = MarketingRequest(
        case_id="c_prop",
        campaign_id="campaign_30",
        question="Reserve an experiment at $25 of media for each arm and a $10 setup fee, needing results by 2026-06-25.",
        as_of=date(2026, 6, 15),
        decision_deadline=date(2026, 6, 17),
        budget_usd=100.0,
        objective="cost_per_outcome",
        success_event="workflow",
        secondary_metric="fail_rate",
        secondary_operator="<=",
        secondary_limit_pct=12.0,
    )
    prop = build_proposed_test(req, unallocated_budget_usd=65, creative_recs=[])
    assert prop is not None
    assert prop.status == "proposed"
    assert prop.comparison_id is None
    assert prop.estimated_cost_usd == 60
    assert prop.available_for_test_usd == 65
    assert prop.fits_budget is True
    assert prop.fits_deadline is True
