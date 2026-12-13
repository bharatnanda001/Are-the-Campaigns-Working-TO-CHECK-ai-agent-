# HackerRank Orchestrate December 2026 — Marketing Decision Agent

## Setup

1. Install Python dependencies from `code/requirements.txt`:
   ```bash
   pip install -r code/requirements.txt
   ```
2. Configure environment variables (optional for LLM hybrid mode; if `OPENAI_API_KEY` is unset, the agent runs in deterministic evidence-grounded mode):
   ```bash
   cp code/.env.example .env
   # Set OPENAI_API_KEY, OPENAI_MODEL, OPENAI_VISION_MODEL
   ```

## Reproduce `output.csv` and Evaluation Reports

Run from the repository root:

```bash
python3 code/main.py
python3 code/evaluation/main.py
```

- `code/main.py` processes all 500 scored requests in `dataset/marketing_requests.csv`, persists per-case traces in `code/traces/`, and writes `output.csv` at the repository root (UTF-8, LF line endings, compact JSON).
- `code/evaluation/main.py` independently re-retrieves `as_of`-filtered evidence for all 500 cases, verifies budget reconciliation, eligibility, caps, metric calculations, and citations, and writes `code/evaluation/evaluation.md` and `code/evaluation/usage_report.md`.

## Architecture & Design Highlights

- **Temporal Cutoff Engine (`code/agent_pkg/temporal.py`)**: Enforces `<= as_of` across `delivery_date`, `reported_on`, and `effective_on`, resolves multi-version `ad_limits` rows, and distinguishes `confirmed` (including `0`) from `pending` (`settles_on > as_of`) and `unavailable`.
- **Deterministic Analytics & Constrained Allocator (`code/agent_pkg/analytics.py`, `allocator.py`)**: Computes `cost_per_outcome`, `net_value`, `max_confirmed_outcomes`, and secondary protection rates using exact denominators, and allocates only to eligible, secondary-compliant, confirmed placements within `scope.max_spend_usd` and `ad_limits`.
- **Comparisons & Creative Intelligence (`code/agent_pkg/comparisons.py`, `creative.py`)**: Evaluates completed `ab_tests` arms and caches creative inspections (`.jpg` carousels and `.mp4` `video_segment_metrics` timestamps).
- **Nondeterminism**: When `OPENAI_API_KEY` is set, the LLM runs at `temperature=0.0` with a deterministic validator/repair loop (`code/agent_pkg/validator.py`). Minor phrasing differences in `rationale` may occur across LLM runs, while all numeric metrics and budget caps are deterministically enforced.

## Tests & Independent Evaluation Commands

Run from the repository root:

```bash
# 1. Unit tests + 12 custom synthetic evaluation cases
pytest code/tests

# 2. Sample evaluation (37 sample cases vs dataset/sample_output.csv)
python3 code/main.py --sample --offline
python3 code/evaluation/main.py --mode sample

# 3. Trace evaluation (500 scored agent traces)
python3 code/evaluation/main.py --mode traces

# 4. Full scored evaluation (writes evaluation/evaluation.md and evaluation/usage_report.md)
python3 code/evaluation/main.py --mode full

# 5. Final validation (checks output.csv schema/LF/JSON and both evaluation reports)
python3 code/evaluation/main.py --mode validate
```
