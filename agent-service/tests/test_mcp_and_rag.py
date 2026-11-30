"""Unit, protocol boundary, pgvector RAG, and live Phase 1+2 integration tests."""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import psycopg
from fastapi.testclient import TestClient

from sentinel_ops.api import create_app
from sentinel_ops.runbook_rag import PgVectorRunbookStore, rrf_fuse
from sentinel_ops.settings import Settings

INTERNAL_HEADERS = {"X-Internal-Token": "sentinel-internal-local"}


def test_in_memory_runbook_hybrid_rag_and_rrf():
    store = PgVectorRunbookStore.load_default(postgres_dsn=None)
    assert len(store.documents) == 18

    fused = rrf_fuse([[3, 0, 1], [0, 3, 2]], k=60)
    assert fused[0][0] in (0, 3)

    for mode in ("bm25", "pgvector_dense", "hybrid_rrf", "hybrid_rerank"):
        res = store.search("PostgreSQL FOR UPDATE 行锁阻塞 HikariCP 连接池耗尽", top_k=3, mode=mode)
        assert res.vector_store == "memory"
        assert res.embedding_backend == "offline-projection-1024d"
        assert res.hits and res.hits[0].doc_id == "rb-db-row-lock"

    filtered = store.search("缓存失效", top_k=3, mode="hybrid_rerank", category="cache")
    assert filtered.hits
    assert all(hit.category == "cache" for hit in filtered.hits)


def test_mcp_gateway_auth_schema_and_approval_boundaries():
    cfg = Settings(_env_file=None)
    with TestClient(create_app(cfg, enable_pgvector=False)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/mcp/servers").status_code == 401
        assert client.post("/mcp/runbook-rag-mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 401

        servers = client.get("/mcp/servers", headers=INTERNAL_HEADERS)
        assert servers.status_code == 200
        names = {s["name"] for s in servers.json()["servers"]}
        assert names == {
            "metrics-mcp",
            "logs-mcp",
            "datastore-mcp",
            "repo-config-mcp",
            "runbook-rag-mcp",
            "remediation-mcp",
        }

        # Unknown tool rejected cleanly with -32601
        bad_tool = client.post(
            "/mcp/runbook-rag-mcp",
            headers=INTERNAL_HEADERS,
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "drop_table", "arguments": {}}},
        )
        assert bad_tool.json()["error"]["code"] == -32601

        # Extra forbidden field rejected cleanly with -32602
        bad_args = client.post(
            "/mcp/logs-mcp",
            headers=INTERNAL_HEADERS,
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "search_error_logs", "arguments": {"level": "ERROR", "inject": True}},
            },
        )
        assert bad_args.json()["error"]["code"] == -32602

        # Resources list/read works on runbook-rag-mcp
        res_read = client.post(
            "/mcp/runbook-rag-mcp",
            headers=INTERNAL_HEADERS,
            json={"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": "runbook://audited/rb-security-log-injection"}},
        )
        assert "Prompt Injection" in res_read.json()["result"]["contents"][0]["text"]

        # Guarded write MUST reject invalid approval token with -32003
        rejected = client.post(
            "/mcp/remediation-mcp",
            headers=INTERNAL_HEADERS,
            json={
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "reset_target_faults",
                    "arguments": {
                        "incident_id": "inc-unit-1",
                        "approved_by": "attacker",
                        "approval_token": "forged-token",
                    },
                },
            },
        )
        assert rejected.json()["error"]["code"] == -32003
        assert rejected.json()["error"]["message"] == "APPROVAL_REQUIRED"


def _mcp_call(client: TestClient, server: str, tool: str, arguments: dict) -> dict:
    resp = client.post(
        f"/mcp/{server}",
        headers=INTERNAL_HEADERS,
        json={"jsonrpc": "2.0", "id": str(uuid4()), "method": "tools/call", "params": {"name": tool, "arguments": arguments}},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_live_f02_investigation_and_guarded_remediation():
    """Live end-to-end verification against running Postgres, Redis, Prometheus, and order-service."""
    cfg = Settings(_env_file=None)
    incident_id = f"inc-live-{uuid4().hex[:8]}"
    chaos_headers = {"X-Chaos-Token": cfg.chaos_token.get_secret_value()}
    target_url = cfg.target_service_url.rstrip("/")

    with httpx.Client(timeout=6.0, trust_env=False) as http_client, TestClient(create_app(cfg, enable_pgvector=True)) as mcp_client:
        try:
            # 1. Inject real F02 row lock on products.id=1
            inj = http_client.post(f"{target_url}/chaos/inject/F02", headers=chaos_headers, json={"durationSeconds": 45})
            assert inj.status_code == 200, inj.text

            # 2. Fire concurrent POST /api/orders(productId=1) in background so they block on pg_locks
            def fire_order():
                try:
                    with httpx.Client(timeout=4.0, trust_env=False) as c:
                        c.post(f"{target_url}/api/orders", json={"productId": 1, "quantity": 1, "orderRef": incident_id})
                except Exception:
                    pass

            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = [pool.submit(fire_order) for _ in range(4)]

                # 3. datastore-mcp inspects live PostgreSQL blocking chain (allow brief scheduling settle)
                locks_data = {}
                for _ in range(8):
                    time.sleep(0.5)
                    locks_resp = _mcp_call(mcp_client, "datastore-mcp", "inspect_pg_locks", {})
                    assert locks_resp["result"]["isError"] is False
                    locks_data = locks_resp["result"]["structuredContent"]
                    if locks_data.get("has_blocking_locks"):
                        break
                assert locks_data["has_blocking_locks"] is True
                assert len(locks_data["blocking_pids"]) >= 1
                blocking_pid = locks_data["blocking_pids"][0]

                # 4. logs-mcp reads structured JSON log + includes untrusted_data_warning
                logs_resp = _mcp_call(mcp_client, "logs-mcp", "search_error_logs", {"level": "ERROR", "limit": 10})
                logs_data = logs_resp["result"]["structuredContent"]
                assert logs_data["count"] >= 1
                assert "untrusted external data" in logs_data["untrusted_data_warning"]

                # 5. metrics-mcp & repo-config-mcp & runbook-rag-mcp (real pgvector)
                metrics_resp = _mcp_call(mcp_client, "metrics-mcp", "get_service_health_metrics", {"service": "order-service"})
                assert "metrics" in metrics_resp["result"]["structuredContent"]

                cfg_resp = _mcp_call(mcp_client, "repo-config-mcp", "inspect_runtime_config", {})
                assert cfg_resp["result"]["structuredContent"]["actuator_health"] == "UP"

                rag_resp = _mcp_call(
                    mcp_client,
                    "runbook-rag-mcp",
                    "search_runbooks",
                    {"query": "HikariCP 连接池超时 FOR UPDATE 行锁阻塞", "top_k": 3, "mode": "hybrid_rerank"},
                )
                rag_data = rag_resp["result"]["structuredContent"]
                assert rag_data["vector_store"] == "pgvector"
                assert rag_data["hits"][0]["doc_id"] == "rb-db-row-lock"

                # 6. remediation-mcp MUST reject forged token and audit REJECTED
                bad_rem = _mcp_call(
                    mcp_client,
                    "remediation-mcp",
                    "terminate_blocking_pg_backend",
                    {
                        "pid": blocking_pid,
                        "incident_id": incident_id,
                        "approved_by": "sre-alice",
                        "approval_token": "invalid-secret",
                    },
                )
                assert bad_rem["error"]["code"] == -32003

                # 7. remediation-mcp executes with valid HITL approval token and terminates blocking PID
                ok_rem = _mcp_call(
                    mcp_client,
                    "remediation-mcp",
                    "terminate_blocking_pg_backend",
                    {
                        "pid": blocking_pid,
                        "incident_id": incident_id,
                        "approved_by": "sre-alice",
                        "approval_token": cfg.approval_secret.get_secret_value(),
                    },
                )
                assert ok_rem["result"]["isError"] is False
                assert ok_rem["result"]["structuredContent"]["terminated"] is True

                for fut in futures:
                    fut.result(timeout=6.0)

            # 8. Verify both REJECTED and EXECUTED rows were persisted in incident_audit_logs
            with psycopg.connect(cfg.postgres_dsn) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT outcome FROM incident_audit_logs WHERE incident_id = %s ORDER BY id ASC",
                        (incident_id,),
                    )
                    outcomes = [r[0] for r in cur.fetchall()]
            assert outcomes == ["REJECTED", "EXECUTED"]
        finally:
            http_client.post(f"{target_url}/chaos/reset", headers=chaos_headers, json={})
