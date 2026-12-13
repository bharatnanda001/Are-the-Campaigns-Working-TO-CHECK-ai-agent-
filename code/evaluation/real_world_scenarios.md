# Real-World Scenario Simulation Report (30 Scenarios)

All 30 scenarios were executed in isolated synthetic environments (`code/tests/test_phase4_readiness.py`) without modifying `dataset/` or `output.csv`.

| Scenario ID | Group | Business Situation | Expected System Behavior | Actual Result |
| --- | --- | --- | --- | --- |
| RW-01 | A. Missing/Incomplete | Campaign brief is missing | Do not crash; identify missing brief; avoid unsupported spend | **PASS** (after Phase 7 fix to `tools.py`; previously failed with `KeyError`) |
| RW-02 | A. Missing/Incomplete | Performance/outcome report unavailable | Mark `primary_status="unavailable"`; leave budget unallocated | **PASS** |
| RW-03 | A. Missing/Incomplete | Creative media file missing on disk | Resolve to `[]` without crashing | **PASS** |
| RW-04 | A. Missing/Incomplete | Incomplete historical data (`settles_on > as_of`) | Classify as `pending` (not `0`); leave unallocated | **PASS** |
| RW-05 | A. Missing/Incomplete | Very small impressions & sample size | Flag `low_sample_warning=True` | **PASS** |
| RW-06 | A. Missing/Incomplete | Required secondary metric unavailable | Mark `secondary_status="unavailable"`, `meets_limit=None`; do not fund | **PASS** |
| RW-07 | A. Missing/Incomplete | Campaign has no A/B comparison data | Return `[]` for `ab_tests`; do not fabricate comparisons | **PASS** |
| RW-08 | B. Conflicting Evidence | Delivery vs outcome count discrepancy | Use exact `outcome_reports` count; never infer outcomes from clicks | **PASS** |
| RW-09 | B. Conflicting Evidence | Two outcome reports with different totals | Deterministically select latest `reported_on <= as_of` | **PASS** |
| RW-10 | B. Conflicting Evidence | A/B test contradicts historical averages | Report `ab_tests` separately (`status="analyzed"`) from observational metrics | **PASS** |
| RW-11 | B. Conflicting Evidence | Brief allows budget; `ad_limits` caps ad at $20 | Enforce stricter `ad_limits` cap ($20) | **PASS** |
| RW-12 | B. Conflicting Evidence | Multiple records with conflicting timestamps | Filter strictly by `<= as_of` and order by `(effective_on, reported_on)` | **PASS** |
| RW-13 | C. Temporal/Changing | New performance data arrives after `as_of` | Exclude post-`as_of` records completely | **PASS** |
| RW-14 | C. Temporal/Changing | Campaign performance deteriorates | Rank by latest `as_of`-visible performance; exclude if failing secondary limit | **PASS** |
| RW-15 | C. Temporal/Changing | Previously successful ad becomes ineligible (`eligible=0`) | Block allocation (`allocations=[]`) | **PASS** |
| RW-16 | C. Temporal/Changing | Reporting period changes (`settles_on` shifts) | Re-classify `pending` vs `confirmed` dynamically from `as_of` | **PASS** |
| RW-17 | C. Temporal/Changing | Old creative replaced by new creative at same path | Content-hash (`sha256`) cache key invalidates stale description | **PASS** (after Phase 7 fix to `creative.py`) |
| RW-18 | C. Temporal/Changing | Last-minute budget revision ($100 -> $40) | Re-reconcile allocations to revised $40 budget | **PASS** |
| RW-19 | D. Budget Edge Cases | Budget is $0 | `allocations=[]`, `unallocated_budget_usd=0` | **PASS** |
| RW-20 | D. Budget Edge Cases | Extremely small budget ($1) | Allocate $1 within caps, reconcile exactly | **PASS** |
| RW-21 | D. Budget Edge Cases | Budget ($500) >> historical spend & caps ($100) | Allocate up to caps ($100), leave $400 unallocated | **PASS** |
| RW-22 | D. Budget Edge Cases | All advertising opportunities ineligible | Allocate $0, leave 100% unallocated | **PASS** |
| RW-23 | D. Budget Edge Cases | Single eligible opportunity | Fund only that eligible scope up to its cap | **PASS** |
| RW-24 | D. Budget Edge Cases | Several opportunities compete for limited budget | Rank by objective efficiency; respect aggregate scope caps | **PASS** |
| RW-25 | D. Budget Edge Cases | Full budget would violate secondary/cap constraints | Stop at constraint ceiling; leave remainder unallocated | **PASS** |
| RW-26 | E. Creative/Experimental | Image creative has no performance history | Inspect metadata without fabricating performance | **PASS** |
| RW-27 | E. Creative/Experimental | Video has multiple segments with different engagement | Identify highest-CTA-click segment (`MM:SS–MM:SS`) | **PASS** |
| RW-28 | E. Creative/Experimental | Creative recommendation vs client restrictions | Deterministic validator blocks ineligible/restricted funding | **PASS** |
| RW-29 | E. Creative/Experimental | A/B test has insufficient/pending observations | Do not declare confirmed winner (`cost_per_outcome=None`) | **PASS** |
| RW-30 | E. Creative/Experimental | Apparent A/B winner violates secondary limit | Flag `meets_limit=False` on cheaper arm; protect secondary constraint | **PASS** |
