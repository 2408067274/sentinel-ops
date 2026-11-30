# SentinelOps

Production-style AIOps multi-agent root-cause analysis and controlled remediation platform built with **LangGraph**, **6 MCP Servers**, **PostgreSQL (`pgvector`) Hybrid RAG**, **Redis Stream + SSE**, and a **React Obsidian Precision War Room**.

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
  │  · Zero-Touch Auto-Triage & Chaos Lab · Live Dual-Axis Telemetry    │
  │  · Evidence JSON Slide-Over Drawer    · Runbook RAG & Benchmarks    │
  └─────────────────────────────────────────────────────────────────────┘
```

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
| `F11` | Log Prompt Injection | Logs adversarial instruction + throws HTTP `400` validation error | Recent `ERROR` log injection signature neutralized as untrusted data |

## Verification Commands

```powershell
# Backend test suite (14 tests covering graph, HITL, guardrails, Redis Stream, SSE, watcher & MCP RAG)
.\agent-service\.venv\Scripts\python.exe -m pytest agent-service\tests -v

# Frontend TypeScript check & production build
cd frontend && npm run build
```
