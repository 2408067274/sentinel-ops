"""Unit and live PostgreSQL integration tests for Phase 6C Postmortem -> Runbook RAG flywheel."""
from __future__ import annotations

import json
import time
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
from fastapi.testclient import TestClient

from sentinel_ops.api import create_app
from sentinel_ops.runbook_rag import PgVectorRunbookStore, RunbookDocument
from sentinel_ops.settings import Settings

INTERNAL_HEADERS = {"X-Internal-Token": "sentinel-internal-local"}


class _FlywheelProvider:
    """Minimal scripted provider completing a full F08 incident for postmortem drafting."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        sys_prompt = body["messages"][0]["content"]
        if "Triage Supervisor" in sys_prompt:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "severity": "P2",
                                        "summary": "Flywheel test incident",
                                        "investigators": ["observability"],
                                        "focus_queries": {"observability": "timeout"},
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        if "Observability Investigator" in sys_prompt:
            last = body["messages"][-1]
            if last["role"] != "tool":
                return httpx.Response(
                    200,
                    json={
                        "choices": [
                            {
                                "message": {
                                    "content": None,
                                    "tool_calls": [
                                        {
                                            "id": "call-obs-1",
                                            "type": "function",
                                            "function": {"name": "metrics_mcp__list_firing_alerts", "arguments": "{}"},
                                        }
                                    ],
                                }
                            }
                        ]
                    },
                )
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "investigator": "observability",
                                        "key_findings": ["Detected quantum_flux_gateway timeout spike"],
                                        "cited_evidence_ids": ["E-obs-r0-1"],
                                        "prompt_injection_detected": False,
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "status": "NO_ACTION_HEALTHY",
                                    "primary_root_cause": "quantum_flux_gateway 配置超时毛刺已自动收敛",
                                    "fault_category": "bad_config",
                                    "confidence": 0.91,
                                    "cited_evidence_ids": ["E-obs-r0-1"],
                                    "secondary_factors": [],
                                    "ruled_out_hypotheses": [],
                                    "followup_request": "",
                                    "recommended_action": "none",
                                    "recommended_params": {},
                                    "risk_level": "NONE",
                                    "remediation_rationale": "Already recovered.",
                                }
                            )
                        }
                    }
                ]
            },
        )


def test_postmortem_draft_publish_hot_reload_and_delete_boundaries():
    cfg = Settings(_env_file=None, post_check_wait_seconds=0.0, model_api_key="test-key")
    inc_id = f"inc-pm-unit-{uuid4().hex[:8]}"
    unique_phrase = f"quantumfluxtoken_{uuid4().hex[:6]}"

    with TestClient(
        create_app(cfg, enable_pgvector=False, llm_transport=httpx.MockTransport(_FlywheelProvider()))
    ) as client:
        # Missing incident returns 404
        assert client.post("/incidents/nonexistent-inc/postmortem/draft", headers=INTERNAL_HEADERS).status_code == 404

        started = client.post(
            "/incidents/start",
            headers=INTERNAL_HEADERS,
            json={
                "incident_id": inc_id,
                "title": "Flywheel test",
                "description": "Quantum flux timeout",
            },
        )
        assert started.status_code == 200

        draft_resp = client.post(
            f"/incidents/{inc_id}/postmortem/draft",
            headers=INTERNAL_HEADERS,
            json={"use_llm": False},
        )
        assert draft_resp.status_code == 200
        draft = draft_resp.json()
        assert draft["draft_mode"] == "deterministic"
        assert draft["source_incident_id"] == inc_id
        assert draft["cited_evidence_ids"] == ["E-obs-r0-1"]

        # Reject invalid safe_actions outside whitelist
        bad_pub = client.post(
            "/knowledge/runbooks",
            headers=INTERNAL_HEADERS,
            json={
                "doc_id": f"rb-pm-{uuid4().hex[:6]}",
                "category": draft["category"],
                "title": draft["title"],
                "symptoms": draft["symptoms"],
                "root_cause_signals": draft["root_cause_signals"],
                "remediation_steps": draft["remediation_steps"],
                "safe_actions": ["drop_entire_database"],
                "content": draft["content"],
                "keywords": draft["keywords"],
                "reviewed_by": "sre-reviewer",
                "version": "1.0",
            },
        )
        assert bad_pub.status_code == 400

        custom_id = f"rb-pm-custom-{uuid4().hex[:6]}"
        pub_resp = client.post(
            "/knowledge/runbooks",
            headers=INTERNAL_HEADERS,
            json={
                "doc_id": custom_id,
                "category": "config_change",
                "title": f"[复盘] {unique_phrase} 超时故障处置手册",
                "symptoms": [f"日志出现 {unique_phrase} 超时异常"],
                "root_cause_signals": [f"{unique_phrase} 阈值配置过低"],
                "remediation_steps": ["恢复默认配置并验证 5xx 清零"],
                "safe_actions": ["reset_target_faults"],
                "content": f"由 {inc_id} 沉淀：{unique_phrase} 故障需要检查动态配置并复位。",
                "keywords": [unique_phrase, "config_change"],
                "reviewed_by": "sre-reviewer",
                "version": "1.0",
                "source_incident_id": inc_id,
            },
        )
        assert pub_resp.status_code == 200
        pub_data = pub_resp.json()
        assert pub_data["published"] is True
        assert pub_data["corpus_size"] == 19

        # Immediately searchable via HTTP API AND MCP runbook-rag-mcp!
        search_resp = client.post(
            "/knowledge/search",
            headers=INTERNAL_HEADERS,
            json={"query": unique_phrase, "top_k": 3, "mode": "hybrid_rerank"},
        )
        assert search_resp.status_code == 200
        assert search_resp.json()["hits"][0]["doc_id"] == custom_id

        mcp_resp = client.post(
            "/mcp/runbook-rag-mcp",
            headers=INTERNAL_HEADERS,
            json={
                "jsonrpc": "2.0",
                "id": 99,
                "method": "tools/call",
                "params": {"name": "search_runbooks", "arguments": {"query": unique_phrase, "top_k": 2, "mode": "bm25"}},
            },
        )
        assert mcp_resp.json()["result"]["structuredContent"]["hits"][0]["doc_id"] == custom_id

        listed = client.get("/knowledge/runbooks", headers=INTERNAL_HEADERS).json()
        assert listed["total"] == 19
        assert listed["postmortem_count"] == 1

        # Built-in runbooks MUST be protected from deletion
        assert client.delete("/knowledge/runbooks/rb-db-row-lock", headers=INTERNAL_HEADERS).status_code == 400

        # Deleting custom runbook cleanly shrinks index back to 18
        del_resp = client.delete(f"/knowledge/runbooks/{custom_id}", headers=INTERNAL_HEADERS)
        assert del_resp.status_code == 200
        assert del_resp.json()["corpus_size"] == 18


def test_live_pgvector_postmortem_persists_across_store_reload():
    cfg = Settings(_env_file=None)
    custom_id = f"rb-pm-live-{uuid4().hex[:8]}"
    unique_phrase = f"nebula_timeout_{uuid4().hex[:6]}"
    doc = RunbookDocument(
        doc_id=custom_id,
        category="config_change",
        title=f"[复盘] {unique_phrase} 持久化向量检索验证",
        symptoms=[f"出现 {unique_phrase} 误杀超时"],
        root_cause_signals=[f"运行时开关 {unique_phrase} 参数漂移"],
        remediation_steps=["复位运行时故障并复检"],
        safe_actions=["reset_target_faults"],
        content=f"真实 PostgreSQL pgvector 持久化飞轮验证文档 {unique_phrase}。",
        keywords=[unique_phrase],
        reviewed_by="pytest-live",
        version="1.0",
    )

    store1 = PgVectorRunbookStore.load_default(postgres_dsn=cfg.postgres_dsn)
    try:
        store1.index_corpus()
        res = store1.upsert_document(doc)
        assert res["vector_store"] == "pgvector"
        assert res["corpus_size"] >= 19

        # Fresh store instance simulating process restart must reload persisted custom doc from PostgreSQL
        store2 = PgVectorRunbookStore.load_default(postgres_dsn=cfg.postgres_dsn)
        total = store2.index_corpus()
        assert total >= 19
        assert store2.get_document(custom_id) is not None

        for mode in ("pgvector_dense", "hybrid_rerank"):
            hits = store2.search(f"{unique_phrase} 参数漂移误杀超时", top_k=3, mode=mode).hits
            assert hits and hits[0].doc_id == custom_id
    finally:
        store1.delete_document(custom_id)
        with psycopg.connect(cfg.postgres_dsn) as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM runbook_chunks WHERE doc_id = %s", (custom_id,))
            conn.commit()
