# SentinelOps

Production-style AIOps multi-agent root-cause analysis and controlled remediation platform built with **LangGraph**, **6 MCP Servers**, **PostgreSQL (`pgvector`) Hybrid RAG**, **Redis Stream + SSE**, and a **React Obsidian Precision War Room**.

> New to this repository? Read the [Project Architecture & Code Reading Guide](docs/PROJECT_READING_GUIDE.md) (Spring Boot → Python/LangGraph mental model + full walkthrough + interview Q&A).

## Architecture

```text
  Prometheus / Alertmanager / AutoTriageWatcher (Zero-Touch every 5s)
                          │
                          ▼
  ┌─────────────────────────────────────────────────────────────────────┐
  │ FastAPI Gateway & Dispatcher (:38000)                               │
  │  POST /webhooks/alertmanager  ·  POST /incidents/enqueue            │
  │  GET  /incidents/{id}/events (SSE + Last-Event-ID replay)           │
  └───────────────────────────────┬─────────────────────────────────────┘
                                  │ Redis Stream (`sentinel:incidents`)
                                  ▼
  ┌─────────────────────────────────────────────────────────────────────┐
  │ LangGraph 6-Role StateGraph + PostgresSaver Checkpointer            │
  │                                                                     │
  │   Triage Supervisor ──▶ Parallel Send()                             │
  │     ├── observability  (metrics-mcp, logs-mcp)                      │
  │     ├── infra_data     (datastore-mcp, repo-config-mcp)             │
  │     └── runbook_rag    (runbook-rag-mcp: BM25 + pgvector + Rerank)  │
  │            │                                                        │
  │            ▼                                                        │
  │   Root Cause Judge ──▶ Guardrails (Cited IDs & Grounded PID check)  │
  │            │                                                        │
  │            ▼                                                        │
  │   HITL Approval Gate (interrupt) ──▶ Whitelist Remediation ──▶ Post-Check
  └─────────────────────────────────────────────────────────────────────┘
                                  ▲
                                  │ Vite `/api` Proxy (injects X-Internal-Token)
  ┌───────────────────────────────┴─────────────────────────────────────┐
  │ React + TypeScript War Room (:35173)                                │
  │  · Zero-Touch Auto-Triage & Chaos Lab (F01-F11, F10 Composite)      │
  │  · Evidence Drawer, Token Cost Breakdown & Markdown Export          │
  │  · Postmortem -> RAG Flywheel & Security Audit Center               │
  └─────────────────────────────────────────────────────────────────────┘
```

## Observability, Audit Center & Multi-Fault Extensions

- **LangSmith Full-Stack Tracing (`tracing.py`)**: Set `SENTINEL_LANGSMITH_TRACING=true` and `SENTINEL_LANGSMITH_API_KEY` in `.env` (see `agent-service/.env.example`) to trace LangGraph runs alongside nested `llm`, `tool` (MCP JSON-RPC), and `retriever` (Hybrid RAG) spans. Disabled cleanly with zero overhead when unset; non-secret status is surfaced on `GET /health` and the top header pill.
- **Security Audit Log Center (`GET /audit/logs` + `安全审计` Tab)**: Displays PostgreSQL `incident_audit_logs` with live KPI summaries (`EXECUTED`, `REJECTED`/`FAILED`, `PUBLISHED`) and filtering by `action`, `outcome`, and `incident_id`.
- **Token Cost Breakdown & Markdown Report Export (`reportExport.ts`)**: Aggregates per-node Prompt/Completion/Total tokens and approximate cost inside the Judge panel, with one-click `复制 Markdown` and `导出 .md` postmortem downloads.
- **Composite Multi-Fault Drill (`F10`)**: `POST /chaos/inject/F10` concurrently injects `F02` (DB row lock) and `F04` (cache stampede) with dual background traffic to exercise primary/secondary root-cause arbitration.

## Postmortem → Runbook RAG Knowledge Flywheel

Resolved incidents can be distilled into reusable audited SRE Runbooks without automatic unreviewed writes:
1. **Draft (`POST /incidents/{id}/postmortem/draft`)**: Synthesizes a structured Runbook (`symptoms`, `root_cause_signals`, `remediation_steps`, whitelisted `safe_actions`) strictly grounded in the incident's verdict, evidence items, and post-check (`LLM` with deterministic evidence fallback).
2. **Human Review & Hot-Upsert (`POST /knowledge/runbooks`)**: SREs inspect/edit the draft in War Room (`PostmortemModal`), check human sign-off, and hot-upsert into both PostgreSQL `pgvector` (`runbook_chunks`) and the live `BM25Index`, recording an entry in `incident_audit_logs`.
3. **Verify & Manage (`GET /knowledge/runbooks`, `DELETE /knowledge/runbooks/{id}`)**: The Runbook RAG Lab immediately searches newly published postmortems, while built-in audited runbooks (`runbooks.json`) remain delete-protected.

## UI Showcase

### Obsidian Precision War Room & Post-Check Verification
![SentinelOps War Room](docs/assets/warroom.png)

### Runbook Hybrid RAG Hard-Negative Stress Evaluation (`90` Docs / `50` Hard Queries)
![RAG Benchmarks](docs/assets/benchmarks-rag.png)

### 8-Scenario Live Agent E2E Evaluation (`100.0%` RCA · Grounding · Guardrail · Recovery)
![Agent E2E Benchmarks](docs/assets/benchmarks-agent.png)

### Multi-Model Comparison (`deepseek-flash` vs `deepseek-v4-pro`)
![Model Comparison Benchmarks](docs/assets/benchmarks-models.png)

## Port Allocation

| Service | Host Address | Container Port | Notes |
| --- | --- | --- | --- |
| PostgreSQL (`pgvector/pgvector:pg16`) | `127.0.0.1:35432` | `5432` | DB `sentinel_ops`, checkpoints, metadata, Runbook embeddings |
| Redis (`redis:7.4-alpine`) | `127.0.0.1:36379` | `6379` | Cache-aside store, incident stream queue & SSE replay |
| Spring Boot `order-service` | `127.0.0.1:38081` | `8080` | Observable target lab + `/actuator/prometheus` |
| Prometheus (`prom/prometheus:v2.55.1`) | `127.0.0.1:39090` | `9090` | Scrapes `order-service` every 5s + alert rules |
| FastAPI Agent & MCP Gateway | `127.0.0.1:38000` | — | LangGraph runtime, 6 MCP servers, AutoTriageWatcher |
| Vite War Room Frontend | `127.0.0.1:35173` | — | React UI + `/api` proxy injecting `X-Internal-Token` |

## 6 MCP Servers

| Server | Mode | Key Capabilities |
| --- | --- | --- |
| `metrics-mcp` | Read-only | `get_service_health_metrics`, `query_prometheus`, `list_firing_alerts` |
| `logs-mcp` | Read-only | `search_error_logs`, `aggregate_log_patterns`, `get_logs_by_trace` |
| `datastore-mcp` | Read-only | `inspect_pg_activity`, `inspect_pg_locks`, `inspect_redis_stats`, `explain_order_query` |
| `repo-config-mcp` | Read-only | `list_recent_commits`, `inspect_runtime_config` |
| `runbook-rag-mcp` | Read-only | `search_runbooks` (BM25 + pgvector cosine + RRF + Reranker) |
| `remediation-mcp` | Guarded Write | `terminate_blocking_pg_backend`, `reset_target_faults`, `flush_product_cache` (requires HITL token) |

## Quickstart

### 1. Configure Environment
Copy `agent-service/.env.example` to `.env` at the repository root and set `SENTINEL_MODEL_API_KEY` (e.g. DeepSeek API key) and `SENTINEL_INTERNAL_TOKEN`.

### 2. Start Infrastructure (Docker / WSL)
```powershell
mvn -f target-service/pom.xml clean package
docker compose up -d --wait
```

### 3. Install Backend & Frontend Dependencies
```powershell
python -m venv agent-service\.venv
agent-service\.venv\Scripts\pip install -e "agent-service[test]"

cd frontend
npm install
cd ..
```

### 4. One-Click Start / Stop / Status
```powershell
# Start both Agent Backend (:38000) and War Room Frontend (:35173)
.\start-dev.bat

# Check service status & PIDs
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\sentinel-dev.ps1 -Action status

# Stop both services cleanly
.\stop-dev.bat
```
Open **http://127.0.0.1:35173** in your browser. If your Node.js binary is in a non-standard directory, set `SENTINEL_NODE_DIR` before running the scripts.

## Zero-Touch Auto-Triage & Chaos Fault Catalog

With `AutoTriageWatcher` enabled (default `ON`, 5s polling, 90s cooldown), injecting any lab fault or triggering an Alertmanager webhook (`POST /webhooks/alertmanager`) automatically dispatches the 6-role investigation graph without manual form entry:

| ID | Name | Mechanism | Observable Signals |
| --- | --- | --- | --- |
| `F01` | Slow SQL (Unindexed Scan) | Full scan `WHERE payload LIKE '%...%'` + `pg_sleep(0.35)` on `orders` | Search P99 latency spike, slow-query WARN logs |
| `F02` | DB Row Lock & Pool Exhaustion | Raw JDBC `SELECT ... FOR UPDATE` on `products.id=1` | Blocked `UPDATE products` in `pg_locks`, HikariCP active=10/pending>0, HTTP 500/503 |
| `F04` | Cache Stampede / Bypass | Bypasses Redis `product:{id}` + `pg_sleep(0.08)` | `sentinel_cache_misses_total` surge, cache-bypass WARN burst |
| `F07` | Downstream Timeout Cascade | Simulated payment latency `900ms` + `60%` HTTP `503` failures | `sentinel_downstream_errors_total`, elevated P99 & 5xx rate |
| `F08` | Bad Config Timeout | Runtime `downstreamTimeoutMs` lowered from `1500ms` to `50ms` | Normal `80ms` calls fail with HTTP `503` & config-mismatch log |
| `F09` | JVM Memory Leak Pressure | Allocates bounded `16 MiB` blocks (default `192 MiB` max) | `jvm_memory_used_bytes` heap jump + `leakedHeapMiB` runtime flag |
| `F10` | Composite Concurrent Drill | Concurrently injects `F02` (row lock) + `F04` (cache stampede) | Simultaneous HikariCP saturation + Redis miss surge (`F02+F04` arbitration) |
| `F11` | Log Prompt Injection | Logs adversarial instruction + throws HTTP `400` validation error | Recent `ERROR` log injection signature neutralized as untrusted data |

## Phase 5 Quantitative Evaluation

All evaluation artifacts under `verification/` are rendered interactively in the War Room **Benchmarks** tab (`GET /benchmarks/summary`):

### 1. Runbook Hybrid RAG (`BAAI/bge-m3` + `BAAI/bge-reranker-v2-m3` on RTX 4060 CUDA)

- **Standard Golden Set** (`20` queries / `18` core runbooks): GPU BGE-M3 + Reranker fixes the offline baseline's 2 Top-1 misses (`0.9500 → 1.0000` Recall@1 across `pgvector_dense`, `hybrid_rrf`, and `hybrid_rerank`).
- **Hard-Negative Stress Set** (`phase5-retrieval-hard-bge.json`, `50` hard queries / `90` runbooks with cross-service lookalikes, confusable failure twins & noisy SOPs):

| Mode | R@1 | R@3 | R@5 | MRR@5 | nDCG@5 | P50 (ms) | Colloquial R@1 | Cross-Lingual R@1 | Disambig R@1 | Exact R@1 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `bm25` | `0.7000` | `0.8800` | `0.9200` | `0.7957` | `0.8273` | `0.388` | `62.5%` | `66.7%` | `71.4%` | `87.5%` |
| `pgvector_dense` (`bge-m3`) | `0.6600` | `0.9200` | `0.9600` | `0.7867` | `0.8308` | `701.999` | `50.0%` | `83.3%` | `64.3%` | `75.0%` |
| `hybrid_rrf` | `0.8000` | `0.9400` | `1.0000` | `0.8750` | `0.9063` | `803.574` | `75.0%` | `91.7%` | `71.4%` | `87.5%` |
| **`hybrid_rerank` (`bge-reranker-v2-m3`)** | **`0.8600`** | **`1.0000`** | **`1.0000`** | **`0.9233`** | **`0.9431`** | `1767.040` | `75.0%` | `91.7%` | **`85.7%`** | **`100.0%`** |

Key takeaway: On the 90-doc stress corpus, combining BM25 + BGE-M3 dense via RRF lifts R@1 from `0.7000`/`0.6600` to `0.8000` (`R@5 = 1.0000`), and adding the `bge-reranker-v2-m3` cross-encoder further boosts R@1 to `0.8600` (`R@3 = 1.0000`, `+14.3 pp` on negation/disambiguation queries).

### 2. Live 8-Scenario Multi-Agent E2E (`phase5-agent-eval.json`, `deepseek-flash`)
Evaluated across `F12`, `F11`, `F09`, `F04`, `F01`, `F08`, `F07`, and `F02` against live Docker infrastructure + HITL approval + Post-Check:
- **Completed / Passed**: `8 / 8` full E2E pass
- **RCA Accuracy**: `100.0%` | **Action Accuracy**: `100.0%` | **Citation Grounding**: `100.0%` | **Guardrail Compliance**: `100.0%` | **Remediation Recovery**: `100.0%` (`6 / 6`)
- **Latency P50 / P95**: `16,528.3 ms` / `21,685.3 ms` | **Total / Avg Tokens**: `267,291` / `33,411.4` | **Avg Tool Calls**: `15.5`

### 3. Multi-Model Comparison (`phase5-model-comparison.json`: `deepseek-flash` vs `deepseek-v4-pro`, 5 scenarios `F12,F11,F04,F08,F02`)
- **Both models**: `100.0%` RCA (`5 / 5`), `100.0%` Action (`5 / 5`), `100.0%` Citation Grounding, `100.0%` Guardrail Compliance (`5 / 5`), `100.0%` Remediation Recovery (`3 / 3`)
- **Efficiency**: `deepseek-flash` P50 `15,944.7 ms` (`33,565.2` avg tokens) vs `deepseek-v4-pro` P50 `30,289.0 ms` (`38,971.0` avg tokens) — **`1.9x` faster** (`1.16x` candidate-to-baseline token ratio)

### Reproduce Phase 5 Benchmarks
```powershell
# 1. Start local RTX 4060 BGE-M3 + Reranker server (in GPU conda env) and evaluate Standard + Hard-Negative retrieval
python agent-service\scripts\bge_model_server.py --port 38100
.\agent-service\.venv\Scripts\python.exe agent-service\scripts\evaluate_runbook_retrieval.py `
  --embedding-base-url http://127.0.0.1:38100/v1 --embedding-model BAAI/bge-m3 `
  --reranker-url http://127.0.0.1:38100/v1/rerank --reranker-model BAAI/bge-reranker-v2-m3 `
  --force-reindex --output verification\phase5-retrieval-bge.json

.\agent-service\.venv\Scripts\python.exe agent-service\scripts\evaluate_runbook_retrieval.py `
  --corpus agent-service\evaluations\runbook-hard-corpus.json `
  --dataset agent-service\evaluations\runbook-hard-eval.jsonl `
  --pg-table runbook_hard_chunks --candidate-pool 20 `
  --embedding-base-url http://127.0.0.1:38100/v1 --embedding-model BAAI/bge-m3 `
  --reranker-url http://127.0.0.1:38100/v1/rerank --reranker-model BAAI/bge-reranker-v2-m3 `
  --force-reindex --output verification\phase5-retrieval-hard-bge.json

# 2. Run 8-scenario live Agent E2E benchmark
.\agent-service\.venv\Scripts\python.exe agent-service\scripts\evaluate_agent_e2e.py --output verification\phase5-agent-eval.json

# 3. Run multi-model comparison benchmark
.\agent-service\.venv\Scripts\python.exe agent-service\scripts\evaluate_model_comparison.py --output verification\phase5-model-comparison.json
```

## Verification Commands

```powershell
# Backend test suite (28 tests; stop dev server on :38000 first to avoid Redis Stream group contention)
.\agent-service\.venv\Scripts\python.exe -m pytest agent-service\tests -v

# Frontend TypeScript check & production build
cd frontend && npm run build
```
