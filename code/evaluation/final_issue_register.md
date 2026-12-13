# Final Issue Register

| ID | Category | Issue | Severity | Module / Location | Status |
| --- | --- | --- | --- | --- | --- |
| FIN-01 | Data & Evidence | `load_requests()` does not reject duplicate `case_id`s, risking silent dictionary overwrites. | Medium | `code/agent_pkg/ingestion.py` | To be fixed in Phase 2 |
| FIN-02 | Output Reliability | `write_output_csv()` writes directly to `output.csv`; interrupted execution could leave a partial file. | Medium | `code/main.py` | To be fixed in Phase 2 |
| FIN-03 | Release Hygiene | Unused `code/common/` directory (`__init__.py` + stale `.pyc` files) present in `code/`. | Low | `code/common/` | To be cleaned in Phase 7 |
| FIN-04 | Packaging | `code.zip` and `chat_transcript.zip` predate Phase 2 & Phase 4 code/report updates. | High | Repo root | To be rebuilt in Phase 8 |
| FIN-05 | External LLM | `OPENAI_API_KEY` is unset in this environment; live LLM/VLM API calls run in deterministic offline mode. | Informational | Environment | Documented in `usage_report.md` |
