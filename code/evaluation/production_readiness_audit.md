# Production Readiness Architecture Audit

## 1. End-to-End Request Flow
1. **Ingestion (`code/ingestion.py`, `code/main.py`)**: `load_requests()` parses CSV rows into `MarketingRequest` Pydantic models; `load_campaign_briefs()` parses 30 Markdown briefs; `DatabaseManager` opens 8 local SQLite files in read-only URI mode (`PRAGMA query_only = ON`).
2. **Evidence Retrieval (`code/tools.py`)**: `EvidenceToolset` queries `case_scopes`, `ads`, `delivery_report`, `outcome_reports`, `secondary_reports`, `ad_limits`, `ab_tests`, and `video_segment_metrics` filtered by `<= as_of`.
3. **Analytics & Constraints (`code/analytics.py`, `comparisons.py`, `allocator.py`)**: Computes `cost_per_outcome`, `net_value`, `max_confirmed_outcomes`, secondary rates, `ab_tests` arm summaries, and constrained allocations respecting `eligible == 1`, aggregate `scope.max_spend_usd`, `ad_limits`, and `remaining_capacity`.
4. **Creative & LLM Synthesis (`code/creative.py`, `agent.py`, `llm_client.py`)**: Caches `.jpg` descriptions by `rel_path`, inspects `video_segment_metrics`, and runs `LLMClient.chat_json()` (when `OPENAI_API_KEY` is set) or deterministic synthesis, followed by `validator.py` (with up to 2 repair retries) and `tracing.py`.

## 2. Identified Architectural Weaknesses (Pre-Fix Audit)

| # | Area | Finding | Severity | Affected Module |
| --- | --- | --- | --- | --- |
| 1 | Missing error handling | `get_campaign_brief()` raises unhandled `KeyError` if a campaign brief `.md` file is missing. | High | `code/agent_pkg/tools.py` |
| 2 | Malformed CSV / duplicates | `load_requests()` crashes on a single malformed row and does not reject or isolate duplicate `case_id`s. | High | `code/agent_pkg/ingestion.py` |
| 3 | Stale creative cache | `CreativeIntelligenceEngine._cache` keys only by `rel_path`, not file content hash (`sha256`), risking stale descriptions if a media asset is updated in place. | Medium | `code/agent_pkg/creative.py` |
| 4 | Conflicting evidence | `compute_pair_performances()` picks `max(recs)` by `(reported_on, report_id)` when multiple outcome/secondary reports share a `delivery_id`, without surfacing conflicting values. | Medium | `code/agent_pkg/analytics.py` |
| 5 | Prompt injection defense | `SYSTEM_PROMPT` does not explicitly instruct the LLM to treat `ad_copy`, `campaign_brief`, and `ad_limits.reason` as untrusted data. | High | `code/agent_pkg/prompts.py` |
| 6 | Unbounded API usage | `LLMClient` has no configurable `MAX_RUN_COST_USD` / `MAX_CALLS` circuit breaker. | Medium | `code/agent_pkg/llm_client.py` |
| 7 | Static batch vs live | System reads local static SQLite/CSV snapshots; it has no live ad-platform connectors, streaming ingestion, or automated alerting. | Info (Scope) | Architecture-wide |
