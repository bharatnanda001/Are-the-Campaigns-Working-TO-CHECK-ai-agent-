"""Structured per-case trace persistence without logging secrets."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def save_case_trace(traces_dir: Path, case_id: str, trace_payload: dict[str, Any]) -> Path:
    traces_dir.mkdir(parents=True, exist_ok=True)
    out_path = traces_dir / f"{case_id}.json"
    out_path.write_text(
        json.dumps(trace_payload, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    return out_path
