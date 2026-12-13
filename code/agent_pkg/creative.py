"""Creative intelligence engine with persistent media-path caching."""

from __future__ import annotations

import base64
import hashlib
import json
import threading
from pathlib import Path
from typing import Any

from .schemas import AdRecord, VideoSegmentRecord


def ms_to_timestamp(ms: int) -> str:
    sec = ms / 1000.0
    mins = int(sec // 60)
    rem = sec - mins * 60
    if abs(rem - round(rem)) < 1e-6:
        return f"{mins:02d}:{int(round(rem)):02d}"
    return f"{mins:02d}:{rem:04.1f}"


class CreativeIntelligenceEngine:
    """Analyzes copy, CTA, images, and video segment metrics with disk caching."""

    def __init__(self, dataset_dir: Path, cache_path: Path, llm_client: Any = None) -> None:
        self.dataset_dir = dataset_dir
        self.cache_path = cache_path
        self.llm_client = llm_client
        self._lock = threading.Lock()
        self._cache: dict[str, dict[str, Any]] = self._load_cache()

    def _load_cache(self) -> dict[str, dict[str, Any]]:
        if self.cache_path.exists():
            try:
                return json.loads(self.cache_path.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _save_cache(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(
            json.dumps(self._cache, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def _describe_image(self, rel_path: str) -> str:
        full_path = self.dataset_dir / rel_path
        file_bytes = full_path.read_bytes() if full_path.exists() else b""
        digest = hashlib.sha256(file_bytes).hexdigest()[:12]
        cache_key = f"{rel_path}:{digest}"

        with self._lock:
            if cache_key in self._cache and "description" in self._cache[cache_key]:
                return self._cache[cache_key]["description"]

        desc = f"Image asset at {rel_path} ({len(file_bytes)} bytes, sha256:{digest})."
        if self.llm_client is not None and self.llm_client.enabled and file_bytes and rel_path.lower().endswith(".jpg"):
            b64 = base64.b64encode(file_bytes).decode("ascii")
            vis_desc = self.llm_client.describe_image(b64, rel_path)
            if vis_desc:
                desc = vis_desc

        with self._lock:
            self._cache[cache_key] = {"description": desc}
            self._save_cache()
        return desc

    def inspect_ad(
        self, ad: AdRecord, video_segments: list[VideoSegmentRecord]
    ) -> dict[str, Any]:
        media_summaries: list[dict[str, str]] = []
        for rel in ad.resolved_media_paths:
            if rel.lower().endswith(".jpg"):
                media_summaries.append({"path": rel, "type": "image", "summary": self._describe_image(rel)})
            elif rel.lower().endswith(".mp4"):
                full_path = self.dataset_dir / rel
                media_summaries.append({
                    "path": rel,
                    "type": "video",
                    "summary": f"Video asset {rel} ({full_path.stat().st_size if full_path.exists() else 0} bytes).",
                })

        segment_summaries = []
        for s in sorted(video_segments, key=lambda x: (x.delivery_id, x.segment_start_ms)):
            retention = (
                round(100.0 * s.playbacks_at_end / s.playbacks_at_start, 2)
                if s.playbacks_at_start > 0
                else 0.0
            )
            segment_summaries.append({
                "segment_report_id": s.segment_report_id,
                "delivery_id": s.delivery_id,
                "window": f"{ms_to_timestamp(s.segment_start_ms)}–{ms_to_timestamp(s.segment_end_ms)}",
                "playbacks_at_start": s.playbacks_at_start,
                "playbacks_at_end": s.playbacks_at_end,
                "retention_pct": retention,
                "cta_clicks": s.cta_clicks,
            })

        return {
            "ad_id": ad.ad_id,
            "ad_source": ad.ad_source,
            "brand": ad.brand,
            "ad_copy": ad.ad_copy,
            "cta": ad.cta,
            "media": media_summaries,
            "video_segments": segment_summaries,
        }
