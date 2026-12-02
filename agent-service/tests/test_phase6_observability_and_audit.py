"""Tests for Phase 6 extensions: LangSmith observability, Audit Log Center API, and F10 composite drill."""
from __future__ import annotations

import json
import os
from uuid import uuid4

import httpx
import psycopg
from fastapi.testclient import TestClient

from sentinel_ops.agent.models import IncidentInput
from sentinel_ops.agent.runtime import _thread_config
from sentinel_ops.api import create_app
from sentinel_ops.settings import Settings
from sentinel_ops.tracing import configure_langsmith, langsmith_span

INTERNAL_HEADERS = {"X-Internal-Token": "sentinel-internal-local"}


class _NoopTransportProvider:
    def __call__(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})


def test_langsmith_configuration_and_health_exposure(monkeypatch):
    monkeypatch.delenv("LANGSMITH_TRACING", raising=False)
    monkeypatch.delenv("LANGCHAIN_TRACING_V2", raising=False)
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)

    cfg_off = Settings(_env_file=None, langsmith_tracing=False, model_api_key="test-key")
    status_off = configure_langsmith(cfg_off)
    assert status_off == {"enabled": False, "project": "sentinel-ops"}
    assert os.environ["LANGSMITH_TRACING"] == "false"

    with langsmith_span("unit.noop", run_type="tool", inputs={"x": 1}) as span:
        span.add_outputs({"ok": True})

    cfg_on = Settings(
        _env_file=None,
        langsmith_tracing=True,
        langsmith_api_key="lsv2_pt_secret_test_value",
        langsmith_project="sentinel-ops-live",
        model_api_key="test-key",
    )
    with TestClient(
        create_app(
            cfg_on,
            enable_pgvector=False,
            use_postgres_checkpointer=False,
            llm_transport=httpx.MockTransport(_NoopTransportProvider()),
        )
    ) as client:
        health_resp = client.get("/health")
        assert health_resp.status_code == 200
        body = health_resp.json()
        assert body["langsmith"] == {"enabled": True, "project": "sentinel-ops-live"}
        assert "lsv2_pt_secret_test_value" not in json.dumps(body)

    thread_cfg = _thread_config(
        "inc-trace-001",
        IncidentInput(
            incident_id="inc-trace-001",
            title="Test",
            description="Tracing metadata test",
            service="order-service",
            severity_hint="P1",
        ),
        phase="investigate",
    )
    assert thread_cfg["run_name"] == "incident:inc-trace-001:investigate"
    assert "service:order-service" in thread_cfg["tags"]
    assert thread_cfg["metadata"]["incident_id"] == "inc-trace-001"


def test_audit_logs_api_memory_fallback_and_live_postgres_filtering():
    cfg_mem = Settings(_env_file=None, model_api_key="test-key")
    with TestClient(
        create_app(
            cfg_mem,
            enable_pgvector=False,
            use_postgres_checkpointer=False,
            llm_transport=httpx.MockTransport(_NoopTransportProvider()),
        )
    ) as mem_client:
        assert mem_client.get("/audit/logs").status_code == 401
        res = mem_client.get("/audit/logs", headers=INTERNAL_HEADERS)
        assert res.status_code == 200
        payload = res.json()
        assert payload["source"] == "unavailable"
        assert payload["logs"] == []
        assert payload["summary"] == {"total": 0, "failed_or_denied": 0, "executed": 0, "published": 0}

    cfg_live = Settings(_env_file=None)
    inc_prefix = f"inc-audit-test-{uuid4().hex[:8]}"
    inc_exec = f"{inc_prefix}-exec"
    inc_deny = f"{inc_prefix}-deny"

    try:
        with psycopg.connect(cfg_live.postgres_dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO incident_audit_logs (incident_id, action, actor, params_json, outcome)
                    VALUES
                        (%s, %s, %s, %s::jsonb, %s),
                        (%s, %s, %s, %s::jsonb, %s)
                    """,
                    (
                        inc_exec,
                        "terminate_blocking_pg_queries",
                        "pytest-operator",
                        json.dumps({"max_pids": 5}),
                        "EXECUTED",
                        inc_deny,
                        "evict_redis_cache_keys",
                        "pytest-operator",
                        json.dumps({"pattern": "*"}),
                        "DENIED",
                    ),
                )
            conn.commit()

        with TestClient(
            create_app(
                cfg_live,
                enable_pgvector=False,
                use_postgres_checkpointer=True,
                llm_transport=httpx.MockTransport(_NoopTransportProvider()),
            )
        ) as live_client:
            filtered = live_client.get(
                "/audit/logs",
                headers=INTERNAL_HEADERS,
                params={"outcome": "DENIED", "incident_id": inc_prefix},
            )
            assert filtered.status_code == 200
            data = filtered.json()
            assert data["source"] == "postgres"
            assert data["total"] == 1
            assert data["logs"][0]["incident_id"] == inc_deny
            assert data["logs"][0]["outcome"] == "DENIED"
            assert data["summary"]["total"] >= 2
            assert data["summary"]["failed_or_denied"] >= 1
            assert data["summary"]["executed"] >= 1
    finally:
        with psycopg.connect(cfg_live.postgres_dsn) as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM incident_audit_logs WHERE incident_id IN (%s, %s)", (inc_exec, inc_deny))
            conn.commit()


def test_composite_f10_chaos_inject_and_reset_cycle():
    cfg = Settings(_env_file=None, model_api_key="test-key")
    chaos_headers = {"X-Chaos-Token": cfg.chaos_token.get_secret_value()}
    with TestClient(
        create_app(
            cfg,
            enable_pgvector=False,
            use_postgres_checkpointer=False,
            llm_transport=httpx.MockTransport(_NoopTransportProvider()),
        )
    ) as client:
        try:
            inject_resp = client.post(
                "/chaos/inject/F10",
                headers=INTERNAL_HEADERS,
                json={"durationSeconds": 15, "trigger_traffic": False},
            )
            assert inject_resp.status_code == 200
            body = inject_resp.json()
            assert body["injected"] == "F10"
            assert body["composite"] is True
            assert body["injected_faults"] == ["F02", "F04"]
            assert body["state"]["F02_rowLockActive"] is True
            assert body["state"]["F04_cacheStampede"] is True

            with httpx.Client(timeout=5.0, trust_env=False) as http_cli:
                status_resp = http_cli.get(f"{cfg.target_service_url.rstrip('/')}/chaos/status", headers=chaos_headers)
                assert status_resp.status_code == 200
                live_state = status_resp.json()
                assert live_state["F02_rowLockActive"] is True
                assert live_state["F04_cacheStampede"] is True
        finally:
            reset_resp = client.post("/chaos/reset", headers=INTERNAL_HEADERS)
            assert reset_resp.status_code == 200
            with httpx.Client(timeout=5.0, trust_env=False) as http_cli:
                after_reset = http_cli.get(
                    f"{cfg.target_service_url.rstrip('/')}/chaos/status",
                    headers=chaos_headers,
                ).json()
                assert after_reset["F02_rowLockActive"] is False
                assert after_reset["F04_cacheStampede"] is False
