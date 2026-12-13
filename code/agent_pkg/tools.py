"""Typed, traceable evidence retrieval tools over the read-only SQLite databases."""

from __future__ import annotations

from datetime import date
from typing import Callable

from .ingestion import DatabaseManager, resolve_media_paths
from .schemas import (
    ABTestArmRecord,
    AdLimitRecord,
    AdRecord,
    CampaignBrief,
    DeliveryRecord,
    MarketingRequest,
    OutcomeRecord,
    ScopeRecord,
    SecondaryRecord,
    ToolResult,
    VideoSegmentRecord,
)
from .temporal import resolve_effective_ad_limits


class EvidenceToolset:
    """Provides 11 structured, as_of-safe retrieval tools for a run."""

    def __init__(
        self,
        db: DatabaseManager,
        briefs: dict[str, CampaignBrief],
        requests_by_id: dict[str, MarketingRequest],
        creative_inspector: Callable[[AdRecord, list[VideoSegmentRecord]], dict] | None = None,
    ) -> None:
        self.db = db
        self.briefs = briefs
        self.requests_by_id = requests_by_id
        self.creative_inspector = creative_inspector

    def get_request_context(self, case_id: str) -> ToolResult:
        req = self.requests_by_id[case_id]
        return ToolResult(
            tool_name="get_request_context",
            as_of_applied=req.as_of,
            source_ids=[f"request:{case_id}"],
            data=req,
        )

    def get_campaign_brief(self, campaign_id: str, as_of: date) -> ToolResult:
        brief = self.briefs.get(campaign_id)
        if brief is None:
            brief = CampaignBrief(
                campaign_id=campaign_id,
                title=f"Missing brief for {campaign_id}",
                about="Campaign brief unavailable at retrieval time.",
                primary_metric_text="",
                qualifying_outcome_text="",
                raw_markdown="",
                source_id=f"campaign_brief:missing:{campaign_id}",
            )
        return ToolResult(
            tool_name="get_campaign_brief",
            as_of_applied=as_of,
            source_ids=[brief.source_id],
            data=brief,
        )

    def get_ad_catalog(
        self, campaign_id: str, as_of: date, include_peers: bool = True
    ) -> ToolResult:
        conn = self.db.get_conn("ads.sqlite")
        if include_peers:
            rows = conn.execute(
                "SELECT * FROM ads WHERE campaign_id = ? ORDER BY ad_id", (campaign_id,)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM ads WHERE campaign_id = ? AND ad_source = 'campaign' ORDER BY ad_id",
                (campaign_id,),
            ).fetchall()
        ads = [
            AdRecord(
                ad_id=r["ad_id"],
                campaign_id=r["campaign_id"],
                ad_copy=r["ad_copy"],
                cta=r["cta"],
                media_path=r["media_path"] or "",
                resolved_media_paths=resolve_media_paths(
                    r["media_path"] or "", self.db.dataset_dir
                ),
                ad_source=r["ad_source"],
                brand=r["brand"],
            )
            for r in rows
        ]
        return ToolResult(
            tool_name="get_ad_catalog",
            as_of_applied=as_of,
            source_ids=[a.ad_id for a in ads],
            data=ads,
        )

    def get_eligible_scopes(
        self, case_id: str, as_of: date, include_peer_scopes: bool = False
    ) -> ToolResult:
        conn = self.db.get_conn("case_scopes.sqlite")
        if include_peer_scopes:
            rows = conn.execute(
                "SELECT * FROM case_scopes WHERE case_id = ? OR case_id IS NULL ORDER BY scope_id",
                (case_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM case_scopes WHERE case_id = ? ORDER BY scope_id",
                (case_id,),
            ).fetchall()
        scopes = [ScopeRecord(**dict(r)) for r in rows]
        return ToolResult(
            tool_name="get_eligible_scopes",
            as_of_applied=as_of,
            source_ids=[s.scope_id for s in scopes],
            data=scopes,
        )

    def get_delivery_performance(self, scope_ids: list[str], as_of: date) -> ToolResult:
        if not scope_ids:
            return ToolResult(
                tool_name="get_delivery_performance",
                as_of_applied=as_of,
                source_ids=[],
                data=[],
            )
        conn = self.db.get_conn("delivery_report.sqlite")
        placeholders = ",".join("?" for _ in scope_ids)
        rows = conn.execute(
            f"SELECT * FROM delivery_report WHERE scope_id IN ({placeholders}) AND delivery_date <= ? ORDER BY delivery_date, delivery_id",
            (*scope_ids, as_of.isoformat()),
        ).fetchall()
        deliveries = [
            DeliveryRecord(
                delivery_id=r["delivery_id"],
                scope_id=r["scope_id"],
                delivery_date=date.fromisoformat(r["delivery_date"]),
                impressions=r["impressions"],
                clicks=r["clicks"],
                interactions=r["interactions"],
                video_starts=r["video_starts"],
                spend_usd=r["spend_usd"],
                ad_id=r["ad_id"],
            )
            for r in rows
        ]
        return ToolResult(
            tool_name="get_delivery_performance",
            as_of_applied=as_of,
            source_ids=[d.delivery_id for d in deliveries],
            data=deliveries,
        )

    def get_primary_outcomes(
        self, delivery_ids: list[str], as_of: date, success_event: str | None = None
    ) -> ToolResult:
        if not delivery_ids:
            return ToolResult(
                tool_name="get_primary_outcomes",
                as_of_applied=as_of,
                source_ids=[],
                data=[],
            )
        conn = self.db.get_conn("outcome_reports.sqlite")
        placeholders = ",".join("?" for _ in delivery_ids)
        params: list[str] = [*delivery_ids, as_of.isoformat()]
        sql = f"SELECT * FROM outcome_reports WHERE delivery_id IN ({placeholders}) AND reported_on <= ?"
        if success_event:
            sql += " AND (event = ? OR stage = 'funnel')"
            params.append(success_event)
        sql += " ORDER BY reported_on, report_id"
        rows = conn.execute(sql, params).fetchall()
        outcomes = [
            OutcomeRecord(
                report_id=r["report_id"],
                delivery_id=r["delivery_id"],
                event=r["event"],
                stage=r["stage"],
                count=r["count"],
                reported_on=date.fromisoformat(r["reported_on"]),
                settles_on=date.fromisoformat(r["settles_on"]) if r["settles_on"] else None,
                measurement_definition=r["measurement_definition"],
            )
            for r in rows
        ]
        return ToolResult(
            tool_name="get_primary_outcomes",
            as_of_applied=as_of,
            source_ids=[o.report_id for o in outcomes],
            data=outcomes,
        )

    def get_secondary_metrics(
        self, delivery_ids: list[str], as_of: date, metric: str | None = None
    ) -> ToolResult:
        if not delivery_ids:
            return ToolResult(
                tool_name="get_secondary_metrics",
                as_of_applied=as_of,
                source_ids=[],
                data=[],
            )
        conn = self.db.get_conn("secondary_reports.sqlite")
        placeholders = ",".join("?" for _ in delivery_ids)
        params: list[str] = [*delivery_ids, as_of.isoformat()]
        sql = f"SELECT * FROM secondary_reports WHERE delivery_id IN ({placeholders}) AND reported_on <= ?"
        if metric:
            sql += " AND metric = ?"
            params.append(metric)
        sql += " ORDER BY reported_on, report_id"
        rows = conn.execute(sql, params).fetchall()
        secs = [
            SecondaryRecord(
                report_id=r["report_id"],
                delivery_id=r["delivery_id"],
                metric=r["metric"],
                numerator=r["numerator"],
                denominator=r["denominator"],
                window_days=r["window_days"],
                reported_on=date.fromisoformat(r["reported_on"]),
                settles_on=date.fromisoformat(r["settles_on"]) if r["settles_on"] else None,
            )
            for r in rows
        ]
        return ToolResult(
            tool_name="get_secondary_metrics",
            as_of_applied=as_of,
            source_ids=[s.report_id for s in secs],
            data=secs,
        )

    def get_ad_spending_limits(self, scope_ids: list[str], as_of: date) -> ToolResult:
        if not scope_ids:
            return ToolResult(
                tool_name="get_ad_spending_limits",
                as_of_applied=as_of,
                source_ids=[],
                data={},
            )
        conn = self.db.get_conn("ad_limits.sqlite")
        placeholders = ",".join("?" for _ in scope_ids)
        rows = conn.execute(
            f"SELECT * FROM ad_limits WHERE scope_id IN ({placeholders}) AND reported_on <= ? AND effective_on <= ? ORDER BY effective_on, reported_on, limit_id",
            (*scope_ids, as_of.isoformat(), as_of.isoformat()),
        ).fetchall()
        raw_limits = [
            AdLimitRecord(
                limit_id=r["limit_id"],
                scope_id=r["scope_id"],
                ad_id=r["ad_id"],
                max_spend_usd=r["max_spend_usd"],
                remaining_capacity=r["remaining_capacity"],
                effective_on=date.fromisoformat(r["effective_on"]),
                reported_on=date.fromisoformat(r["reported_on"]),
                reason=r["reason"],
            )
            for r in rows
        ]
        resolved = resolve_effective_ad_limits(raw_limits, as_of)
        return ToolResult(
            tool_name="get_ad_spending_limits",
            as_of_applied=as_of,
            source_ids=[v.limit_id for v in resolved.values()],
            data=resolved,
        )

    def get_completed_ab_tests(self, delivery_ids: list[str], as_of: date) -> ToolResult:
        if not delivery_ids:
            return ToolResult(
                tool_name="get_completed_ab_tests",
                as_of_applied=as_of,
                source_ids=[],
                data=[],
            )
        conn = self.db.get_conn("ab_tests.sqlite")
        placeholders = ",".join("?" for _ in delivery_ids)
        comp_rows = conn.execute(
            f"SELECT DISTINCT comparison_id FROM ab_tests WHERE delivery_id IN ({placeholders}) AND reported_on <= ?",
            (*delivery_ids, as_of.isoformat()),
        ).fetchall()
        comp_ids = [r["comparison_id"] for r in comp_rows]
        if not comp_ids:
            return ToolResult(
                tool_name="get_completed_ab_tests",
                as_of_applied=as_of,
                source_ids=[],
                data=[],
            )
        c_ph = ",".join("?" for _ in comp_ids)
        rows = conn.execute(
            f"SELECT * FROM ab_tests WHERE comparison_id IN ({c_ph}) AND reported_on <= ? ORDER BY comparison_id, arm_id, delivery_id",
            (*comp_ids, as_of.isoformat()),
        ).fetchall()
        arms = [
            ABTestArmRecord(
                comparison_id=r["comparison_id"],
                arm_id=r["arm_id"],
                delivery_id=r["delivery_id"],
                assignment_method=r["assignment_method"],
                changed_element=r["changed_element"],
                held_fixed=r["held_fixed"],
                reported_on=date.fromisoformat(r["reported_on"]),
            )
            for r in rows
        ]
        return ToolResult(
            tool_name="get_completed_ab_tests",
            as_of_applied=as_of,
            source_ids=sorted({a.comparison_id for a in arms}),
            data=arms,
        )

    def get_video_segment_metrics(self, delivery_ids: list[str], as_of: date) -> ToolResult:
        if not delivery_ids:
            return ToolResult(
                tool_name="get_video_segment_metrics",
                as_of_applied=as_of,
                source_ids=[],
                data=[],
            )
        conn = self.db.get_conn("video_segment_metrics.sqlite")
        placeholders = ",".join("?" for _ in delivery_ids)
        rows = conn.execute(
            f"SELECT * FROM video_segment_metrics WHERE delivery_id IN ({placeholders}) AND reported_on <= ? ORDER BY delivery_id, segment_start_ms",
            (*delivery_ids, as_of.isoformat()),
        ).fetchall()
        segs = [
            VideoSegmentRecord(
                segment_report_id=r["segment_report_id"],
                delivery_id=r["delivery_id"],
                segment_start_ms=r["segment_start_ms"],
                segment_end_ms=r["segment_end_ms"],
                playbacks_at_start=r["playbacks_at_start"],
                playbacks_at_end=r["playbacks_at_end"],
                cta_clicks=r["cta_clicks"],
                reported_on=date.fromisoformat(r["reported_on"]),
            )
            for r in rows
        ]
        return ToolResult(
            tool_name="get_video_segment_metrics",
            as_of_applied=as_of,
            source_ids=[s.segment_report_id for s in segs],
            data=segs,
        )

    def inspect_creative_asset(
        self, ad: AdRecord, video_segments: list[VideoSegmentRecord], as_of: date
    ) -> ToolResult:
        if self.creative_inspector is not None:
            info = self.creative_inspector(ad, video_segments)
        else:
            info = {
                "ad_id": ad.ad_id,
                "ad_copy": ad.ad_copy,
                "cta": ad.cta,
                "media_paths": ad.resolved_media_paths,
                "video_segments_count": len(video_segments),
            }
        src_ids = [ad.ad_id] + [s.segment_report_id for s in video_segments]
        return ToolResult(
            tool_name="inspect_creative_asset",
            as_of_applied=as_of,
            source_ids=src_ids,
            data=info,
        )
