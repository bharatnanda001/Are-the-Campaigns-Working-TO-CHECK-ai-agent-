# Failure Analysis Report

This report documents concrete failures identified during Phase 1/2 testing across the 37 sample requests, 500 scored requests, and custom synthetic tests.

## Failure 1 — Aggregate Scope Spend Cap Violation (Fixed in Phase 1 Iteration)
- **Affected Cases**: 13 sample cases (`case_02`, `case_04`, `case_05`, `case_07`, `case_09`, `case_14`, `case_16`, `case_18`, `case_19`, `case_20`, `case_22`, `case_23`, `case_26`, `case_28`, `case_30`).
- **Expected Behavior**: Total spend across all ads funded within a `scope_id` must not exceed `case_scopes.max_spend_usd`.
- **Actual Behavior (Initial)**: `allocator.py` checked `scope.max_spend_usd` per `(ad_id, scope_id)` pair, allowing a second ad in the same scope to push total scope spend above `scope.max_spend_usd`; `validator.py` also checked per-row instead of aggregate scope spend.
- **Root Cause**: Calculation / constraint modeling bug in `allocator.py` and `validator.py`.
- **Affected Modules**: `code/agent_pkg/allocator.py`, `code/agent_pkg/validator.py`.
- **Severity**: **Critical**.
- **Correction**: Track `scope_remaining[scope_id]` across allocations and enforce `sum(scope_allocations) <= scope.max_spend_usd` in `validator.py`.

## Failure 2 — Volume-Biased Ranking for `net_value` & `max_confirmed_outcomes` (Fixed in Phase 1 Iteration)
- **Affected Cases**: `case_12` (sample) and `net_value`/`max_confirmed_outcomes` scored requests.
- **Expected Behavior**: Rank eligible placements by marginal efficiency per dollar spent (`net_value / spend_usd`, `outcomes / spend_usd`) when allocating new budget.
- **Actual Behavior (Initial)**: Ranked by raw historical `primary_value`, favoring placements with larger historical spend rather than higher return per dollar.
- **Root Cause**: Calculation / ranking bug in `allocator.py`.
- **Affected Module**: `code/agent_pkg/allocator.py`.
- **Severity**: **High**.
- **Correction**: Rank `net_value` and `max_confirmed_outcomes` candidates by `-(primary_value / max(spend_usd, 1e-6))`.

## Failure 3 — Missing Proposed Future A/B Tests (`status="proposed"`) in Offline Mode
- **Affected Cases**: 5 sample cases (`case_30`, `case_33`, `case_34`, `case_636`, `case_637`) and 218/500 scored requests that explicitly ask to propose or cost-check a future test/experiment.
- **Expected Behavior**: When a request asks for a future test/experiment (e.g., opening-shot test, copy test, or budgeted two-arm experiment), emit a `status="proposed"` entry in `comparisons_json` with `arms`, `varied`, `held_fixed`, `decision_rule`, and cost/deadline feasibility fields (`estimated_cost_usd`, `available_for_test_usd`, `fits_budget`, `fits_deadline`) when prices or deadlines are stated.
- **Actual Behavior**: `agent.py` only emitted `status="analyzed"` entries from `ab_tests.sqlite`, resulting in `0` proposed tests across all 500 scored cases when `OPENAI_API_KEY` is unset.
- **Root Cause**: Reasoning / synthesis gap in `code/agent_pkg/comparisons.py` and `code/agent_pkg/agent.py`.
- **Affected Modules**: `code/agent_pkg/comparisons.py`, `code/agent_pkg/agent.py`.
- **Severity**: **High**.
- **Correction**: Add a general, evidence-grounded `propose_future_test()` helper in `comparisons.py` that detects test/experiment requests, parses any stated per-arm media cost / one-time fees / result deadlines from `question`, computes `estimated_cost_usd`, `available_for_test_usd`, `fits_budget`, and `fits_deadline`, and constructs a grounded `ComparisonItem(status="proposed", ...)`.

## Failure 4 — Missing Copy & Peer-Angle Creative Recommendations in Offline Mode
- **Affected Cases**: 5 sample cases (`case_30`, `case_32`, `case_33`, `case_636`, `case_637`) and similar scored cases.
- **Expected Behavior**: When a request asks to inspect ad copy, peer creatives, or image framing (e.g., `case_30` copy, `case_33` peer delivery angle, `case_636`/`case_637` verification instruction in copy), emit a grounded `creative_recommendations_json` entry citing the actual `ad_id` and copy/media evidence.
- **Actual Behavior**: `_build_deterministic_decision` only checked `"timestamp" in question` or `"opening" in question`, ignoring copy, CTA, and peer-ad creative requests.
- **Root Cause**: Overly narrow trigger condition in `code/agent_pkg/agent.py`.
- **Affected Module**: `code/agent_pkg/agent.py`, `code/agent_pkg/creative.py`.
- **Severity**: **Medium**.
- **Correction**: Generalize deterministic creative recommendation extraction to inspect `ad_copy`, `cta`, `video_segment_metrics`, and peer `ad_source='peer'` creatives whenever the request asks for a creative edit, copy test, or peer inspiration, citing exact `ad_id` or `segment_report_id`.

## Failure 5 — Rationale Lacks Specific Unallocated / Exclusion Reasons
- **Affected Cases**: Requests with partial or zero allocation (`unallocated_budget_usd > 0`).
- **Expected Behavior**: Rationale should clearly explain *why* remaining budget was left unallocated (e.g., pending cohorts, secondary limit failures, scope/ad caps, or zero eligible scopes) and acknowledge uncertainty.
- **Actual Behavior**: Generic summary `"left $X unallocated"` without citing the excluded/pending causes.
- **Root Cause**: Synthesis omission in `code/agent_pkg/agent.py`.
- **Affected Module**: `code/agent_pkg/agent.py`.
- **Severity**: **Low**.
- **Correction**: Include summarized exclusion/uncertainty reasons (pending outcomes/secondaries, secondary limit failures, cap saturation) in `rationale`.
