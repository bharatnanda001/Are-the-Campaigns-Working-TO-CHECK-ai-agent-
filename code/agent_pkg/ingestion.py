"""Data ingestion for CSV requests, read-only SQLite databases, campaign briefs, and media."""

from __future__ import annotations

import csv
import re
import sqlite3
import threading
from datetime import date
from pathlib import Path

from .schemas import CampaignBrief, MarketingRequest


REQUIRED_SQLITE_TABLES: dict[str, set[str]] = {
    "ads.sqlite": {"ads"},
    "case_scopes.sqlite": {"case_scopes"},
    "ad_limits.sqlite": {"ad_limits"},
    "delivery_report.sqlite": {"delivery_report"},
    "outcome_reports.sqlite": {"outcome_reports"},
    "secondary_reports.sqlite": {"secondary_reports"},
    "ab_tests.sqlite": {"ab_tests"},
    "video_segment_metrics.sqlite": {"video_segment_metrics"},
}


def _opt_float(val: str | None) -> float | None:
    if val is None or val.strip() == "":
        return None
    return float(val)


def load_requests(csv_path: Path) -> list[MarketingRequest]:
    """Load and validate marketing requests from CSV, rejecting duplicate case_ids."""
    if not csv_path.exists():
        raise FileNotFoundError(f"Requests CSV not found: {csv_path}")
    requests: list[MarketingRequest] = []
    seen_ids: set[str] = set()
    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            cid = row["case_id"].strip()
            if cid in seen_ids:
                raise ValueError(f"Duplicate case_id in requests CSV: {cid}")
            seen_ids.add(cid)
            requests.append(
                MarketingRequest(
                    case_id=cid,
                    campaign_id=row["campaign_id"].strip(),
                    question=row["question"].strip(),
                    as_of=date.fromisoformat(row["as_of"].strip()),
                    decision_deadline=date.fromisoformat(row["decision_deadline"].strip()),
                    budget_usd=float(row["budget_usd"]),
                    objective=row["objective"].strip(),  # type: ignore[arg-type]
                    success_event=row["success_event"].strip(),
                    outcome_value_usd=_opt_float(row.get("outcome_value_usd")),
                    incentive_cost_usd=_opt_float(row.get("incentive_cost_usd")),
                    secondary_metric=row["secondary_metric"].strip(),
                    secondary_operator=row["secondary_operator"].strip(),  # type: ignore[arg-type]
                    secondary_limit_pct=float(row["secondary_limit_pct"]),
                )
            )
    return requests


def load_campaign_briefs(briefs_dir: Path) -> dict[str, CampaignBrief]:
    """Parse all Markdown campaign briefs into a dict keyed by campaign_id."""
    if not briefs_dir.exists():
        raise FileNotFoundError(f"Campaign briefs directory not found: {briefs_dir}")
    briefs: dict[str, CampaignBrief] = {}
    for md_path in sorted(briefs_dir.glob("*.md")):
        raw = md_path.read_text(encoding="utf-8")
        cid_match = re.search(r"\*\*Campaign ID\*\*\s+`([^`]+)`", raw)
        if not cid_match:
            raise ValueError(f"Missing Campaign ID in brief {md_path}")
        campaign_id = cid_match.group(1).strip()

        title_match = re.search(r"^#\s+(.+)$", raw, flags=re.MULTILINE)
        title = title_match.group(1).strip() if title_match else md_path.stem

        about_match = re.search(
            r"## What the campaign is about\s+(.*?)(?=\n## |\Z)", raw, flags=re.DOTALL
        )
        about = about_match.group(1).strip() if about_match else ""

        pm_match = re.search(r"\*\*Primary metric\*\*\s+(.+)", raw)
        qo_match = re.search(r"\*\*Qualifying outcome\*\*\s+(.+)", raw)
        tb_match = re.search(r"\*\*Total budget\*\*\s+USD\s+([0-9]+(?:\.[0-9]+)?)", raw)
        ta_match = re.search(r"\*\*Testing allowance\*\*\s+Up to USD\s+([0-9]+(?:\.[0-9]+)?)", raw)
        dd_match = re.search(r"\*\*Decision deadline\*\*\s+(.+)", raw)

        briefs[campaign_id] = CampaignBrief(
            campaign_id=campaign_id,
            title=title,
            about=about,
            primary_metric_text=pm_match.group(1).strip() if pm_match else "",
            qualifying_outcome_text=qo_match.group(1).strip() if qo_match else "",
            total_budget_usd=float(tb_match.group(1)) if tb_match else None,
            testing_allowance_usd=float(ta_match.group(1)) if ta_match else None,
            decision_deadline_text=dd_match.group(1).strip() if dd_match else "",
            raw_markdown=raw,
            source_id=f"campaign_brief:{md_path.name}",
        )
    return briefs


def resolve_media_paths(media_path_str: str, dataset_dir: Path) -> list[str]:
    """Split newline-separated carousel media paths and validate existence on disk."""
    if not media_path_str or not media_path_str.strip():
        return []
    resolved: list[str] = []
    for part in media_path_str.splitlines():
        rel = part.strip()
        if not rel:
            continue
        full = dataset_dir / rel
        if full.exists():
            resolved.append(rel)
    return resolved


class DatabaseManager:
    """Thread-safe read-only SQLite connection manager with startup schema validation."""

    def __init__(self, dataset_dir: Path) -> None:
        self.dataset_dir = dataset_dir
        self._local = threading.local()
        self.validate_databases()

    def validate_databases(self) -> None:
        for db_name, expected_tables in REQUIRED_SQLITE_TABLES.items():
            db_path = self.dataset_dir / db_name
            if not db_path.exists():
                raise FileNotFoundError(f"Required SQLite database missing: {db_path}")
            conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
            try:
                tables = {
                    r[0]
                    for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                missing = expected_tables - tables
                if missing:
                    raise ValueError(f"{db_name} missing tables: {missing}")
            finally:
                conn.close()

    def get_conn(self, db_name: str) -> sqlite3.Connection:
        conns: dict[str, sqlite3.Connection] = getattr(self._local, "conns", None)
        if conns is None:
            conns = {}
            self._local.conns = conns
        if db_name not in conns:
            db_path = self.dataset_dir / db_name
            conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only = ON")
            conns[db_name] = conn
        return conns[db_name]

    def close_thread_conns(self) -> None:
        conns: dict[str, sqlite3.Connection] = getattr(self._local, "conns", None)
        if conns:
            for c in conns.values():
                c.close()
            conns.clear()
