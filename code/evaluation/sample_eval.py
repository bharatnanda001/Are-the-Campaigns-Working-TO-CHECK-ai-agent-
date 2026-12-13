"""Part 1: Independent sample validation against dataset/sample_output.csv."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class SampleComparisonSummary:
    total: int
    alloc_set_matches: int
    alloc_exact_matches: int
    unallocated_matches: int
    meets_limit_matches: int
    primary_status_matches: int
    creative_presence_matches: int
    comparison_presence_matches: int
    case_diffs: list[dict[str, Any]] = field(default_factory=list)
    failure_patterns: list[str] = field(default_factory=list)


def _norm_allocs(raw: str) -> list[tuple[str, str, float]]:
    items = json.loads(raw)
    return sorted(
        (x["ad_variant_id"], x["scope"]["scope_id"], round(float(x["allocation_usd"]), 2))
        for x in items
    )


def _norm_alloc_pairs(raw: str) -> set[tuple[str, str]]:
    items = json.loads(raw)
    return {(x["ad_variant_id"], x["scope"]["scope_id"]) for x in items}


def compare_sample_outputs(
    generated_csv: Path, reference_csv: Path
) -> SampleComparisonSummary:
    with open(generated_csv, "r", encoding="utf-8", newline="") as f:
        gen_rows = {r["case_id"]: r for r in csv.DictReader(f)}
    with open(reference_csv, "r", encoding="utf-8", newline="") as f:
        ref_rows = {r["case_id"]: r for r in csv.DictReader(f)}

    alloc_set_matches = 0
    alloc_exact_matches = 0
    unallocated_matches = 0
    meets_limit_matches = 0
    primary_status_matches = 0
    creative_presence_matches = 0
    comparison_presence_matches = 0
    case_diffs: list[dict[str, Any]] = []
    pattern_counts: dict[str, int] = {
        "allocation_amount_or_scope_diff": 0,
        "missing_proposed_test_or_comparison": 0,
        "missing_creative_recommendation": 0,
        "secondary_meets_limit_diff": 0,
    }

    for cid, ref in ref_rows.items():
        gen = gen_rows.get(cid)
        if gen is None:
            case_diffs.append({"case_id": cid, "issue": "missing_from_generated"})
            continue

        g_allocs = _norm_allocs(gen["allocations_json"])
        r_allocs = _norm_allocs(ref["allocations_json"])
        g_pairs = _norm_alloc_pairs(gen["allocations_json"])
        r_pairs = _norm_alloc_pairs(ref["allocations_json"])

        if g_pairs == r_pairs:
            alloc_set_matches += 1
        if g_allocs == r_allocs:
            alloc_exact_matches += 1
        else:
            pattern_counts["allocation_amount_or_scope_diff"] += 1

        if abs(float(gen["unallocated_budget_usd"]) - float(ref["unallocated_budget_usd"])) < 0.05:
            unallocated_matches += 1

        # Compare decision_metrics_json on overlapping (ad, scope) keys
        g_dm = {
            (m["ad_variant_id"], m["scope"]["scope_id"]): m
            for m in json.loads(gen["decision_metrics_json"])
        }
        r_dm = {
            (m["ad_variant_id"], m["scope"]["scope_id"]): m
            for m in json.loads(ref["decision_metrics_json"])
        }
        ml_ok = True
        ps_ok = True
        for k, rm in r_dm.items():
            gm = g_dm.get(k)
            if gm is None:
                continue
            if gm["secondary"]["meets_limit"] != rm["secondary"]["meets_limit"]:
                ml_ok = False
            if gm["primary"]["status"] != rm["primary"]["status"]:
                ps_ok = False
        if ml_ok:
            meets_limit_matches += 1
        else:
            pattern_counts["secondary_meets_limit_diff"] += 1
        if ps_ok:
            primary_status_matches += 1

        g_cr = bool(json.loads(gen["creative_recommendations_json"]))
        r_cr = bool(json.loads(ref["creative_recommendations_json"]))
        if g_cr == r_cr:
            creative_presence_matches += 1
        elif r_cr and not g_cr:
            pattern_counts["missing_creative_recommendation"] += 1

        g_cmp = bool(json.loads(gen["comparisons_json"]))
        r_cmp = bool(json.loads(ref["comparisons_json"]))
        if g_cmp == r_cmp:
            comparison_presence_matches += 1
        elif r_cmp and not g_cmp:
            pattern_counts["missing_proposed_test_or_comparison"] += 1

        if g_allocs != r_allocs or not ml_ok:
            case_diffs.append({
                "case_id": cid,
                "gen_allocs": g_allocs,
                "ref_allocs": r_allocs,
                "gen_unalloc": gen["unallocated_budget_usd"],
                "ref_unalloc": ref["unallocated_budget_usd"],
                "meets_limit_match": ml_ok,
            })

    patterns = [f"{k}: {v} sample cases" for k, v in pattern_counts.items() if v > 0]
    return SampleComparisonSummary(
        total=len(ref_rows),
        alloc_set_matches=alloc_set_matches,
        alloc_exact_matches=alloc_exact_matches,
        unallocated_matches=unallocated_matches,
        meets_limit_matches=meets_limit_matches,
        primary_status_matches=primary_status_matches,
        creative_presence_matches=creative_presence_matches,
        comparison_presence_matches=comparison_presence_matches,
        case_diffs=case_diffs,
        failure_patterns=patterns,
    )
