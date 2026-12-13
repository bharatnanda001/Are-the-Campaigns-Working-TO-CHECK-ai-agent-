"""CLI entry point for generating output.csv from marketing_requests.csv."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

# Ensure code/ is on sys.path regardless of working directory
CODE_DIR = Path(__file__).resolve().parent
REPO_ROOT = CODE_DIR.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from agent_pkg.agent import process_case
from agent_pkg.creative import CreativeIntelligenceEngine
from agent_pkg.ingestion import DatabaseManager, load_campaign_briefs, load_requests
from agent_pkg.llm_client import LLMClient
from agent_pkg.schemas import CaseDecision
from agent_pkg.tools import EvidenceToolset

OUTPUT_HEADER = [
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
]


def _compact_json(obj: object) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def write_output_csv(decisions: list[CaseDecision], out_path: Path) -> None:
    """Atomically write decisions to CSV with UTF-8 encoding and LF line endings."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
    with open(tmp_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(OUTPUT_HEADER)
        for d in decisions:
            payload = d.model_dump(mode="json")
            writer.writerow([
                payload["case_id"],
                _compact_json(payload["allocations_json"]),
                payload["unallocated_budget_usd"],
                _compact_json(payload["decision_metrics_json"]),
                _compact_json(payload["creative_recommendations_json"]),
                _compact_json(payload["comparisons_json"]),
                _compact_json(payload["evidence_refs_json"]),
                payload["rationale"],
            ])
    os.replace(tmp_path, out_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the HackerRank Orchestrate marketing agent.")
    parser.add_argument("--sample", action="store_true", help="Run on sample_marketing_requests.csv instead of scored requests.")
    parser.add_argument("--limit", type=int, default=0, help="Optional limit on number of requests to process.")
    parser.add_argument("--workers", type=int, default=int(os.getenv("AGENT_MAX_WORKERS", "8")), help="Worker threads.")
    parser.add_argument("--offline", action="store_true", help="Force deterministic offline mode without LLM API calls.")
    parser.add_argument("--output", type=Path, default=None, help="Override output CSV path.")
    args = parser.parse_args()

    dataset_dir = REPO_ROOT / "dataset"
    req_file = dataset_dir / ("sample_marketing_requests.csv" if args.sample else "marketing_requests.csv")
    out_path = args.output or (REPO_ROOT / ("sample_run_output.csv" if args.sample else "output.csv"))
    traces_dir = CODE_DIR / ("traces_sample" if args.sample else "traces")

    requests = load_requests(req_file)
    if args.limit > 0:
        requests = requests[: args.limit]

    briefs = load_campaign_briefs(dataset_dir / "campaign_briefs")
    db = DatabaseManager(dataset_dir)
    requests_by_id = {r.case_id: r for r in requests}

    llm_client = LLMClient(force_offline=args.offline)
    creative_engine = CreativeIntelligenceEngine(
        dataset_dir=dataset_dir,
        cache_path=CODE_DIR / ".cache" / "creative_cache.json",
        llm_client=llm_client,
    )

    results_map: dict[str, CaseDecision] = {}
    failed_validation = 0

    def _run_one(req):
        toolset = EvidenceToolset(db=db, briefs=briefs, requests_by_id=requests_by_id)
        return process_case(req, toolset, creative_engine, llm_client, traces_dir)

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {pool.submit(_run_one, r): r.case_id for r in requests}
        for fut in as_completed(futures):
            cid = futures[fut]
            decision, val = fut.result()
            results_map[cid] = decision
            if not val.passed:
                failed_validation += 1

    ordered = [results_map[r.case_id] for r in requests]
    write_output_csv(ordered, out_path)

    # Save run usage summary
    traces_dir.mkdir(parents=True, exist_ok=True)
    usage_summary = {
        "requests_count": len(ordered),
        "llm_enabled": llm_client.enabled,
        "failed_validation_count": failed_validation,
        "models": {
            m: {
                "calls": st.calls,
                "prompt_tokens": st.prompt_tokens,
                "completion_tokens": st.completion_tokens,
                "total_tokens": st.prompt_tokens + st.completion_tokens,
                "estimated_cost_usd": round(st.estimated_cost_usd, 6),
            }
            for m, st in llm_client.usage_by_model.items()
        },
    }
    (traces_dir / "run_summary.json").write_text(
        json.dumps(usage_summary, indent=2), encoding="utf-8"
    )
    print(f"Processed {len(ordered)} requests -> {out_path} (validation failures: {failed_validation})")
    return 0 if failed_validation == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
