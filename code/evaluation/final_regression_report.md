# Final Regression Report

## Test Suite Summary
- **Unit, Integration, Boundary, Custom & Phase 4 Tests (`pytest code/tests -v`)**: **34/34 passed** in `2.39s` (0 failed, 0 skipped).
- **Sample Dataset (`dataset/sample_marketing_requests.csv`, 37 cases)**:
  - `alloc_pairs`: **37/37**
  - `alloc_exact`: **37/37**
  - `unallocated_budget_usd`: **37/37**
  - `meets_limit`: **37/37**
  - `primary_status`: **37/37**
  - Failure patterns vs `sample_output.csv`: **None**
- **Scored Dataset (`dataset/marketing_requests.csv`, 500 cases)**:
  - Processed: **500/500** (`0` validation failures)
  - 6-Axis Evaluation: **500/500** passed (`0` temporal leakage violations)
  - Trace Audit: **500/500** passed
  - Final Validation (`--mode validate`): **PASSED**
- **Scalability Benchmark (`task-270`)**: `N=1` (`0.047s`), `N=10` (`0.169s`), `N=100` (`1.610s`), `N=500` (`8.107s`), `N=1,000` (`17.898s`), `0` failures.
- **Regressions Introduced**: **None**.
