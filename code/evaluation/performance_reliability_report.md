# Performance, Reliability & Scalability Report

Measured on Windows (Python 3.14, 8-worker `ThreadPoolExecutor`, deterministic offline mode with `OPENAI_API_KEY` unset) against `dataset/marketing_requests.csv` (and 2x batch for N=1,000) in `task-270`.

| Workload (N) | Total Wall Time | Avg Latency / Request | Peak Traced Memory (`tracemalloc`) | Validation Failures |
| ---: | ---: | ---: | ---: | ---: |
| 1 | `0.047 s` | `47.37 ms/req` | `0.22 MB` | `0` |
| 10 | `0.169 s` | `16.92 ms/req` | `0.76 MB` | `0` |
| 100 | `1.610 s` | `16.10 ms/req` | `2.58 MB` | `0` |
| 500 | `8.107 s` | `16.21 ms/req` | `9.73 MB` | `0` |
| 1,000 | `17.898 s` | `17.90 ms/req` | `19.01 MB` | `0` |

## Reliability & External Dependency Notes
- **Linear Scaling**: Throughput remains steady at ~16–18 ms/request from 10 to 1,000 requests with linear memory growth (~19 MB at 1,000 requests).
- **LLM API Latency & Tokens**: Not measured against live OpenAI/Gemini endpoints because `OPENAI_API_KEY` is unset in this environment; `LLMClient` includes exponential backoff retries (3 attempts), configurable timeouts (`AGENT_TIMEOUT_SECONDS=60`), and `AGENT_MAX_CALLS` / `AGENT_MAX_COST_USD` circuit breakers.
- **Database Unavailability**: `DatabaseManager` validates all 8 SQLite files and required tables at startup and opens connections with `mode=ro` + `PRAGMA query_only = ON`.
