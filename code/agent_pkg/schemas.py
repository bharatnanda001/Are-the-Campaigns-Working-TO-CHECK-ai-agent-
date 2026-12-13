"""Pydantic schemas for inputs, evidence records, and output.csv contract."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal
from pydantic import BaseModel, Field


ObjectiveType = Literal["cost_per_outcome", "net_value", "max_confirmed_outcomes"]
OperatorType = Literal["<=", ">="]
MetricStatus = Literal["confirmed", "pending", "unavailable", "partial_window", "projected"]


class MarketingRequest(BaseModel):
    case_id: str
    campaign_id: str
    question: str
    as_of: date
    decision_deadline: date
    budget_usd: float
    objective: ObjectiveType
    success_event: str
    outcome_value_usd: float | None = None
    incentive_cost_usd: float | None = None
    secondary_metric: str
    secondary_operator: OperatorType
    secondary_limit_pct: float


class CampaignBrief(BaseModel):
    campaign_id: str
    title: str
    about: str
    primary_metric_text: str
    qualifying_outcome_text: str
    total_budget_usd: float | None = None
    testing_allowance_usd: float | None = None
    decision_deadline_text: str = ""
    raw_markdown: str
    source_id: str


class AdRecord(BaseModel):
    ad_id: str
    campaign_id: str
    ad_copy: str | None = None
    cta: str | None = None
    media_path: str = ""
    resolved_media_paths: list[str] = Field(default_factory=list)
    ad_source: Literal["campaign", "peer"]
    brand: str


class ScopeRecord(BaseModel):
    scope_id: str
    case_id: str | None = None
    country: str
    region: str | None = None
    audience: str
    platform: str
    channel: str
    device: str | None = None
    os: str | None = None
    language: str | None = None
    age_band: str | None = None
    eligible: int | None = None
    max_spend_usd: float | None = None


class DeliveryRecord(BaseModel):
    delivery_id: str
    scope_id: str
    delivery_date: date
    impressions: int
    clicks: int
    interactions: int | None = None
    video_starts: int | None = None
    spend_usd: float
    ad_id: str


class OutcomeRecord(BaseModel):
    report_id: str
    delivery_id: str
    event: str
    stage: Literal["funnel", "outcome"]
    count: int | None = None
    reported_on: date
    settles_on: date | None = None
    measurement_definition: str | None = None


class SecondaryRecord(BaseModel):
    report_id: str
    delivery_id: str
    metric: str
    numerator: int | None = None
    denominator: int | None = None
    window_days: int
    reported_on: date
    settles_on: date | None = None


class AdLimitRecord(BaseModel):
    limit_id: str
    scope_id: str
    ad_id: str
    max_spend_usd: float | None = None
    remaining_capacity: int | None = None
    effective_on: date
    reported_on: date
    reason: str


class ABTestArmRecord(BaseModel):
    comparison_id: str
    arm_id: str
    delivery_id: str
    assignment_method: str
    changed_element: str
    held_fixed: str
    reported_on: date


class VideoSegmentRecord(BaseModel):
    segment_report_id: str
    delivery_id: str
    segment_start_ms: int
    segment_end_ms: int
    playbacks_at_start: int
    playbacks_at_end: int
    cta_clicks: int | None = None
    reported_on: date


class ToolResult(BaseModel):
    tool_name: str
    as_of_applied: date
    source_ids: list[str] = Field(default_factory=list)
    data: Any


# --- Output CSV JSON Schemas (matching dataset/output_json.md) ---

class ScopeRef(BaseModel):
    scope_id: str


class AllocationItem(BaseModel):
    ad_variant_id: str
    scope: ScopeRef
    allocation_usd: float | int


class PrimaryMetricVal(BaseModel):
    name: str
    value: float | int | None = None
    unit: str
    status: MetricStatus


class SecondaryMetricVal(BaseModel):
    name: str
    value: float | int | None = None
    unit: str
    status: MetricStatus
    operator: OperatorType
    limit: float | int
    meets_limit: bool | None = None


class DecisionMetricItem(BaseModel):
    ad_variant_id: str
    scope: ScopeRef
    primary: PrimaryMetricVal
    secondary: SecondaryMetricVal


class CreativeRecItem(BaseModel):
    ad_variant_id: str | None = None
    element: str
    proposed_change: str
    reference: str | None = None
    reason: str | None = None
    source_id: str | None = None


class ComparisonItem(BaseModel):
    status: Literal["analyzed", "proposed"]
    comparison_id: str | None = None
    arms: list[str]
    varied: list[str]
    held_fixed: list[str]
    finding: str | None = None
    decision_rule: str | None = None
    estimated_cost_usd: float | int | None = None
    available_for_test_usd: float | int | None = None
    fits_budget: bool | None = None
    fits_deadline: bool | None = None


class EvidenceRefItem(BaseModel):
    source_id: str
    detail: str


class CaseDecision(BaseModel):
    case_id: str
    allocations_json: list[AllocationItem] = Field(default_factory=list)
    unallocated_budget_usd: float | int
    decision_metrics_json: list[DecisionMetricItem] = Field(default_factory=list)
    creative_recommendations_json: list[CreativeRecItem] = Field(default_factory=list)
    comparisons_json: list[ComparisonItem] = Field(default_factory=list)
    evidence_refs_json: list[EvidenceRefItem] = Field(default_factory=list)
    rationale: str
