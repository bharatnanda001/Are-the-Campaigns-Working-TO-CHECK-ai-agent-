"""Temporal evidence engine enforcing as_of cutoffs and observation maturity."""

from __future__ import annotations

from datetime import date
from typing import TypeVar

from .schemas import AdLimitRecord, MetricStatus

T = TypeVar("T")


def filter_by_cutoff(records: list[T], date_attr: str, as_of: date) -> list[T]:
    """Keep only records whose date attribute is <= as_of."""
    return [r for r in records if getattr(r, date_attr) <= as_of]


def resolve_effective_ad_limits(
    limits: list[AdLimitRecord], as_of: date
) -> dict[tuple[str, str], AdLimitRecord]:
    """Return the active limit per (scope_id, ad_id) as of `as_of`.

    Filters out any row with reported_on > as_of or effective_on > as_of,
    then picks the most recent (effective_on, reported_on, limit_id).
    """
    active: dict[tuple[str, str], AdLimitRecord] = {}
    for lim in limits:
        if lim.reported_on > as_of or lim.effective_on > as_of:
            continue
        key = (lim.scope_id, lim.ad_id)
        prev = active.get(key)
        if prev is None or (
            lim.effective_on,
            lim.reported_on,
            lim.limit_id,
        ) > (prev.effective_on, prev.reported_on, prev.limit_id):
            active[key] = lim
    return active


def classify_observation_status(
    value: int | float | None,
    settles_on: date | None,
    as_of: date,
    is_partial_window: bool = False,
) -> MetricStatus:
    """Distinguish confirmed (including 0) from pending, partial_window, and unavailable."""
    if value is None:
        if settles_on is not None and settles_on > as_of:
            return "pending"
        return "unavailable"
    if is_partial_window:
        return "partial_window"
    return "confirmed"
