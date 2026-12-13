# Regression Report

## Summary of Changes Tested
1. **Aggregate Scope Cap & Per-Dollar Efficiency (`allocator.py`, `validator.py`)**: Enforced `scope_remaining[scope_id]` across all ads in a scope and ranked `net_value` / `max_confirmed_outcomes` by per-dollar efficiency (`primary_value / spend_usd`).
2. **Proposed Future Test Engine (`comparisons.py`)**: Added `build_proposed_test()` to generate `status="proposed"` A/B test designs and parse test costs/deadlines from `question` (`estimated_cost_usd`, `available_for_test_usd`, `fits_budget`, `fits_deadline`).
3. **Generalized Creative Recommendations & Rationale Uncertainty (`agent.py`)**: Extended creative recommendations to cover copy, CTA, image, and peer-ad angles grounded in `ads.sqlite` and `video_segment_metrics.sqlite`; enriched `rationale` with excluded/pending/cap counts.
4. **Expanded Phase 2 Test Suite (`test_comprehensive_phase2.py`)**: Added 6 new unit/boundary/malformed-input/CSV-contract tests (24 total pytest tests).

## Regression Results
- **Unit & Integration Tests (`pytest code/tests -v`)**: **24/24 passed** in 0.89s (0 regressions).
- **Sample Evaluation (37 cases vs `dataset/sample_output.csv`)**:
  - **Improved**: `alloc_pairs` (22/37 → **37/37**), `alloc_exact` (21/37 → **37/37**), `unalloc` (23/37 → **37/37**), `missing_proposed_test_or_comparison` (5 → **0**), `missing_creative_recommendation` (5 → **0**).
  - **Unchanged (100% preserved)**: `meets_limit` (**37/37**), `primary_status` (**37/37**).
- **Full Scored Run (500 cases)**:
  - **Improved**: `creative_recommendations_json` emitted (21 → **314**), `comparisons_json` `status="proposed"` emitted (0 → **73**), `rationale` now explains pending/secondary-limit/cap exclusions.
  - **Unchanged (100% preserved)**: 500/500 rows, 500/500 6-axis validation passed, 500/500 trace audit passed, 0 temporal leakage violations.
- **New Regressions**: **None**.
