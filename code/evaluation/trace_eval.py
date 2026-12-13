"""Part 3: Independent agent trace evaluation."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


REQUIRED_RETRIEVAL_TOOLS = {
    "get_campaign_brief",
    "get_ad_catalog",
    "get_eligible_scopes",
    "get_delivery_performance",
    "get_primary_outcomes",
    "get_secondary_metrics",
    "get_ad_spending_limits",
    "get_completed_ab_tests",
    "get_video_segment_metrics",
}


@dataclass
class TraceAuditResult:
    case_id: str
    passed: bool
    issues: list[str] = field(default_factory=list)
    tools_used: list[str] = field(default_factory=list)
    mode: str = "unknown"
    repair_attempts: int = 0


def audit_case_trace(
    trace_path: Path,
    expected_as_of: str,
    csv_row: dict[str, str] | None,
) -> TraceAuditResult:
    if not trace_path.exists():
        return TraceAuditResult(
            case_id=trace_path.stem,
            passed=False,
            issues=["Missing trace JSON file"],
        )

    trace: dict[str, Any] = json.loads(trace_path.read_text(encoding="utf-8"))
    cid = trace.get("case_id", trace_path.stem)
    issues: list[str] = []

    if trace.get("as_of") != expected_as_of:
        issues.append(f"Trace as_of mismatch: {trace.get('as_of')} != {expected_as_of}")

    tool_calls = trace.get("tool_calls", [])
    tools_used = [tc.get("tool", "") for tc in tool_calls]
    missing_tools = REQUIRED_RETRIEVAL_TOOLS - set(tools_used)
    if missing_tools:
        issues.append(f"Missing required retrieval tools: {sorted(missing_tools)}")

    for tc in tool_calls:
        if tc.get("as_of") != expected_as_of:
            issues.append(f"Tool {tc.get('tool')} used wrong as_of {tc.get('as_of')}")

    val_block = trace.get("validation", {})
    if not val_block.get("passed", False):
        issues.append(f"Trace validation failed: {val_block.get('errors')}")

    valid_ids = set(trace.get("valid_source_ids", []))
    recorded_decision = trace.get("decision", {})
    for ref in recorded_decision.get("evidence_refs_json", []):
        if ref.get("source_id") not in valid_ids:
            issues.append(f"Unretrieved source_id in trace decision: {ref.get('source_id')}")

    # Verify recorded trace decision matches final CSV row
    if csv_row is not None:
        if json.loads(csv_row["allocations_json"]) != recorded_decision.get("allocations_json"):
            issues.append("CSV allocations_json differs from recorded trace decision")
        if abs(float(csv_row["unallocated_budget_usd"]) - float(recorded_decision.get("unallocated_budget_usd", -1))) > 0.01:
            issues.append("CSV unallocated_budget_usd differs from recorded trace decision")
        if csv_row["rationale"] != recorded_decision.get("rationale"):
            issues.append("CSV rationale differs from recorded trace decision")

    return TraceAuditResult(
        case_id=cid,
        passed=len(issues) == 0,
        issues=issues,
        tools_used=tools_used,
        mode=trace.get("mode", "unknown"),
        repair_attempts=int(trace.get("repair_attempts", 0)),
    )
