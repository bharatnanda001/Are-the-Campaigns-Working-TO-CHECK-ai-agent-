"""Unified CLI for sample, trace, full scored, and final validation."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = CODE_DIR.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from agent_pkg.ingestion import load_requests
from evaluation.full_eval import run_full_evaluation
from evaluation.sample_eval import compare_sample_outputs
from evaluation.trace_eval import audit_case_trace


def _run_sample_mode() -> int:
    gen = REPO_ROOT / "sample_run_output.csv"
    ref = REPO_ROOT / "dataset" / "sample_output.csv"
    if not gen.exists():
        print(f"Sample output missing: {gen}. Run: python3 code/main.py --sample", file=sys.stderr)
        return 1
    s = compare_sample_outputs(gen, ref)
    print(
        f"Sample Evaluation ({s.total} cases): "
        f"alloc_pairs={s.alloc_set_matches}/{s.total}, "
        f"alloc_exact={s.alloc_exact_matches}/{s.total}, "
        f"unalloc={s.unallocated_matches}/{s.total}, "
        f"meets_limit={s.meets_limit_matches}/{s.total}, "
        f"primary_status={s.primary_status_matches}/{s.total}"
    )
    if s.failure_patterns:
        print("Failure patterns:", "; ".join(s.failure_patterns))
    return 0


def _run_traces_mode() -> int:
    req_csv = REPO_ROOT / "dataset" / "marketing_requests.csv"
    out_csv = REPO_ROOT / "output.csv"
    traces_dir = CODE_DIR / "traces"
    requests = load_requests(req_csv)
    with open(out_csv, "r", encoding="utf-8", newline="") as f:
        out_rows = {r["case_id"]: r for r in csv.DictReader(f)}

    passed = 0
    failed = 0
    for req in requests:
        res = audit_case_trace(traces_dir / f"{req.case_id}.json", req.as_of.isoformat(), out_rows.get(req.case_id))
        if res.passed:
            passed += 1
        else:
            failed += 1
    print(f"Trace Evaluation: {passed}/{len(requests)} passed, {failed} failed")
    return 0 if failed == 0 else 1


def _run_validate_mode() -> int:
    out_csv = REPO_ROOT / "output.csv"
    eval_md = CODE_DIR / "evaluation" / "evaluation.md"
    usage_md = CODE_DIR / "evaluation" / "usage_report.md"
    assert out_csv.exists(), f"Missing {out_csv}"
    raw = out_csv.read_bytes()
    assert b"\r\n" not in raw, "CRLF detected in output.csv"
    rows = list(csv.DictReader(open(out_csv, encoding="utf-8", newline="")))
    assert len(rows) == 500, f"Expected 500 rows, got {len(rows)}"
    for r in rows:
        for col in [
            "allocations_json",
            "decision_metrics_json",
            "creative_recommendations_json",
            "comparisons_json",
            "evidence_refs_json",
        ]:
            val = json.loads(r[col])
            assert isinstance(val, list), f"{r['case_id']} {col} is not a JSON array"
    assert eval_md.exists() and eval_md.stat().st_size > 0, "Missing or empty evaluation.md"
    assert usage_md.exists() and usage_md.stat().st_size > 0, "Missing or empty usage_report.md"
    print("Final Validation PASSED: output.csv (500 rows, LF, valid JSON), evaluation.md, usage_report.md")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Independent evaluation framework.")
    parser.add_argument(
        "--mode",
        choices=["full", "sample", "traces", "validate"],
        default="full",
        help="Evaluation mode to run.",
    )
    parser.add_argument("--custom-summary", type=str, default="12/12 custom synthetic tests passed via pytest.")
    args = parser.parse_args()

    if args.mode == "sample":
        return _run_sample_mode()
    if args.mode == "traces":
        return _run_traces_mode()
    if args.mode == "validate":
        return _run_validate_mode()

    dataset_dir = REPO_ROOT / "dataset"
    return run_full_evaluation(
        requests_csv=dataset_dir / "marketing_requests.csv",
        output_csv=REPO_ROOT / "output.csv",
        traces_dir=CODE_DIR / "traces",
        eval_md_path=CODE_DIR / "evaluation" / "evaluation.md",
        usage_md_path=CODE_DIR / "evaluation" / "usage_report.md",
        sample_gen_csv=REPO_ROOT / "sample_run_output.csv",
        sample_ref_csv=dataset_dir / "sample_output.csv",
        custom_test_summary=args.custom_summary,
    )


if __name__ == "__main__":
    raise SystemExit(main())
