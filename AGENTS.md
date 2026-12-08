# AGENTS.md — SentinelOps AI Coding Agent Guide

Guidelines for AI coding agents working in `sentinel-ops` (multi-agent AIOps root-cause analysis and guarded remediation platform).

## 1. Repository Layout & Local Ports

- `agent-service/` — Python 3.11 FastAPI gateway (`api.py`), LangGraph 6-role runtime (`agent/`), 6 JSON-RPC 2.0 MCP servers (`mcp/`), PostgreSQL `pgvector` + BM25 Hybrid RAG (`runbook_rag.py`), optional LangSmith tracing (`tracing.py`), eval scripts (`scripts/`), and tests (`tests/`).
- `target-service/` — Java 21 Spring Boot `order-service` fault lab (`ChaosState`, `ChaosController`, `OrderController`, `OrderService`) exporting Prometheus metrics and JSONL structured logs.
- `frontend/` — React + TypeScript + Vite War Room (`WarRoomTab`, `KnowledgeLabTab`, `BenchmarksTab`, `AuditLogTab`), proxying `/api/*` to FastAPI with `X-Internal-Token` injected server-side in `vite.config.ts`.
- `infra/`, `scripts/`, `verification/`, `docs/` — Postgres/Prometheus configs, dev start/stop scripts, JSON benchmark reports, and reading guides (`docs/PROJECT_READING_GUIDE.md`).

| Component | Local Endpoint | Notes |
| --- | --- | --- |
| PostgreSQL 16 + `pgvector` | `127.0.0.1:35432` | DB `sentinel_ops` (business tables, `runbook_chunks`, `incident_audit_logs`, LangGraph checkpoints) |
| Redis 7.4 | `127.0.0.1:36379` | Cache-aside `product:*`, stream queue `sentinel:incident_queue` (`sentinel-workers`), SSE replay |
| Spring Boot `order-service` | `127.0.0.1:38081` | Target app + `/chaos/*` + `/actuator/prometheus` |
| Prometheus | `127.0.0.1:39090` | 5s scrape interval + alert rules |
| FastAPI Agent & MCP Gateway | `127.0.0.1:38000` | `sentinel_ops.api:create_app --factory` |
| Vite Frontend | `127.0.0.1:35173` | War Room UI |

## 2. Non-Negotiable Architecture & Security Invariants

- **Least-Privilege MCP Isolation**: Never add `remediation-mcp` or write tools to `INVESTIGATOR_SERVER_SCOPES` in `agent-service/src/sentinel_ops/agent/mcp_bridge.py`. Investigators remain strictly read-only.
- **Guardrails & HITL Approval**: Never weaken `AgentGuardrailError`, `cited_evidence_ids` existence validation, grounded PostgreSQL PID verification (`inspect_pg_locks` / `inspect_pg_activity` check in `agent/graph.py`), `ALLOWED_REMEDIATION_PARAMS`, `BaseGuardedArgs(extra="forbid")`, or constant-time HMAC `approval_token` verification + `incident_audit_logs` recording in `agent-service/src/sentinel_ops/mcp/remediation_mcp.py`.
- **Untrusted Log Defense & Time Scoping**: Preserve `untrusted_data_warning` metadata on logs (`logs_mcp.py`) and per-incident `since_ts` clamping (`_clamp_since_ts` in `graph.py`) so historical errors or `F11` prompt injections cannot mislead RCA or trigger write tools.
- **Dual PostgreSQL Connection Pools**: Keep `pg_pool` (business queries + `pgvector` registration) and `cp_pool` (`dict_row` + `prepare_threshold=0` exclusively for LangGraph `PostgresSaver`) separate in `agent-service/src/sentinel_ops/db.py`.
- **Knowledge Flywheel Protection**: Preserve `_builtin_ids` deletion protection in `runbook_rag.py` and whitelisted `ALLOWED_RUNBOOK_SAFE_ACTIONS` validation in `api.py` / `postmortem.py`.
- **Secrets Hygiene**: Never read, print, log, expose on `/health`, or commit `.env` or secret values (`SENTINEL_MODEL_API_KEY`, `SENTINEL_INTERNAL_TOKEN`, `SENTINEL_APPROVAL_SECRET`, `SENTINEL_CHAOS_TOKEN`, `SENTINEL_LANGSMITH_API_KEY`).

## 3. Development, Testing & Environment Commands (Windows + WSL2)

- **Start / Stop Full Dev Stack**:
  - `.\start-dev.bat` / `.\stop-dev.bat` (or `.\scripts\sentinel-dev.ps1 -Action status`)
  - Infrastructure only (inside WSL2): `wsl -d Ubuntu-24.04 -- bash -lc "cd /mnt/e/Study/project/sentinel-ops && docker compose up -d --wait"`
- **PowerShell 5.1 Rule**: Do NOT chain commands with `&&`. Use `; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }`.
- **Backend Pytest (28 tests)**:
  - Always stop any dev server listening on `:38000` before running `pytest` so live workers do not compete with tests on the Redis Stream consumer group `sentinel-workers`.
  - Run: `.\agent-service\.venv\Scripts\python.exe -m pytest agent-service\tests -v`
- **Java Compile Check**:
  - `mvn -f target-service/pom.xml test-compile`
- **Frontend TypeScript + Vite Build** (Node.js at `D:\SoftWare\NodeJs` if not on default `PATH`):
  - `cd frontend` then `npm.cmd run build` (`tsc --noEmit && vite build`)
- **Post-Drill Cleanup**: After any live chaos test or fault injection (`F01`–`F11`), always call `POST /chaos/reset` and confirm `GET /chaos/status` (with `X-Chaos-Token`) shows all fault flags reset to `false` / `0`.

## 4. Coding & Documentation Conventions

- **Chinese Docstrings & Comments**: Keep concise Chinese docstrings/Javadoc/JSDoc on modules, classes/interfaces, and functions/methods explaining intent and invariants. In Python files, place the module docstring at line 1 strictly **before** `from __future__ import annotations`.
- **Prompt & Schema Stability**: Do not modify LLM system prompts (`TRIAGE_PROMPT`, `INVESTIGATOR_PROMPT`, `JUDGE_PROMPT`), Pydantic `Field(description=...)`, MCP `MCPTool(description=...)`, or API response/error keys unless the task explicitly calls for behavior changes.
- **Git Safety**: Never use `git add -A`. Stage explicit paths, inspect `git status` before committing, and verify zero stray or secret files are included.
