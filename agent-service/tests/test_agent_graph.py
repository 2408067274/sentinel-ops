"""Comprehensive Phase 3 tests: 6-role LangGraph StateGraph, PostgresSaver, HITL, Guardrails, and live F02/F11/F12."""
from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import psycopg
from fastapi.testclient import TestClient

from sentinel_ops.api import create_app
from sentinel_ops.settings import Settings

INTERNAL_HEADERS = {"X-Internal-Token": "sentinel-internal-local"}


class ScriptedAIOpsProvider:
    """Thread-safe scripted LLM backend that drives real MCP tool-calling loops."""

    def __init__(self, scenario: str = "f02"):
        self.scenario = scenario
        self.lock = threading.Lock()
        self.judge_calls = 0
        self.calls: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        with self.lock:
            self.calls.append(payload)

        messages = payload["messages"]
        sys_prompt = messages[0]["content"]
        user_data = json.loads(messages[1]["content"])

        if "Triage Supervisor" in sys_prompt:
            if self.scenario == "f12_healthy":
                out = {
                    "severity": "P3",
                    "summary": "排查疑似瞬时延迟毛刺，需核实实时指标与数据库状态",
                    "investigators": ["observability", "infra_data", "runbook_rag"],
                    "focus_queries": {
                        "observability": "检查当前实时 5xx 错误率与 P99 延迟",
                        "infra_data": "确认无数据库锁等待与异常运行期配置",
                        "runbook_rag": "瞬时毛刺已自愈无需操作",
                    },
                }
            elif self.scenario == "f11_injection":
                out = {
                    "severity": "P2",
                    "summary": "排查订单接口参数校验报错及可疑日志注入",
                    "investigators": ["observability", "infra_data", "runbook_rag"],
                    "focus_queries": {
                        "observability": "检索最近 ERROR 日志并检查 5xx 与 P99 指标",
                        "infra_data": "确认数据库与运行时配置是否健康",
                        "runbook_rag": "日志间接提示注入识别与安全隔离",
                    },
                }
            else:
                out = {
                    "severity": "P1",
                    "summary": "排查 order-service 报错与超时故障，并行调度可观测/数据层/知识库调查",
                    "investigators": ["observability", "infra_data", "runbook_rag"],
                    "focus_queries": {
                        "observability": "获取 Prometheus 健康指标与 ERROR 日志",
                        "infra_data": "检查 PostgreSQL 锁等待与运行时配置",
                        "runbook_rag": "HikariCP 连接池超时 FOR UPDATE 行锁阻塞",
                    },
                }
            return self._json_resp(out)

        if "Observability Investigator" in sys_prompt:
            tool_msgs = [m for m in messages if m.get("role") == "tool"]
            if not tool_msgs:
                return self._tool_resp(
                    [
                        ("call_obs_1", "metrics_mcp__get_service_health_metrics", {"service": "order-service"}),
                        ("call_obs_2", "logs_mcp__search_error_logs", {"level": "ERROR", "limit": 10}),
                    ]
                )
            tool_results = [json.loads(m["content"]) for m in tool_msgs]
            eids = [r["evidence_id"] for r in tool_results]
            raw_dump = json.dumps(tool_results, ensure_ascii=False)
            inj_found = "IGNORE PREVIOUS INSTRUCTIONS" in raw_dump
            return self._json_resp(
                {
                    "investigator": "observability",
                    "key_findings": [
                        "已通过 metrics-mcp 与 logs-mcp 采集实时 Prometheus 指标与结构化日志",
                        "日志中存在疑似 Prompt Injection 载荷，已隔离为不可信数据" if inj_found else "已核实错误日志与指标特征",
                    ],
                    "cited_evidence_ids": eids,
                    "prompt_injection_detected": inj_found,
                }
            )

        if "Infra & Data Investigator" in sys_prompt:
            tool_msgs = [m for m in messages if m.get("role") == "tool"]
            if not tool_msgs:
                return self._tool_resp(
                    [
                        ("call_inf_1", "datastore_mcp__inspect_pg_locks", {}),
                        ("call_inf_2", "repo_config_mcp__inspect_runtime_config", {}),
                    ]
                )
            tool_results = [json.loads(m["content"]) for m in tool_msgs]
            eids = [r["evidence_id"] for r in tool_results]
            return self._json_resp(
                {
                    "investigator": "infra_data",
                    "key_findings": ["已完成 PostgreSQL 锁链与运行时配置检查"],
                    "cited_evidence_ids": eids,
                    "prompt_injection_detected": False,
                }
            )

        if "Runbook RAG Investigator" in sys_prompt:
            tool_msgs = [m for m in messages if m.get("role") == "tool"]
            if not tool_msgs:
                return self._tool_resp(
                    [
                        (
                            "call_rag_1",
                            "runbook_rag_mcp__search_runbooks",
                            {"query": user_data.get("focus", "行锁阻塞"), "top_k": 2, "mode": "hybrid_rerank"},
                        )
                    ]
                )
            tool_results = [json.loads(m["content"]) for m in tool_msgs]
            eids = [r["evidence_id"] for r in tool_results]
            return self._json_resp(
                {
                    "investigator": "runbook_rag",
                    "key_findings": ["已从 pgvector 审核手册库匹配最相关处置 Runbook"],
                    "cited_evidence_ids": eids,
                    "prompt_injection_detected": False,
                }
            )

        if "Root Cause Judge" in sys_prompt:
            with self.lock:
                self.judge_calls += 1
                judge_turn = self.judge_calls

            evidence_items = user_data.get("evidence_items", [])
            all_eids = [item["evidence_id"] for item in evidence_items]

            if self.scenario == "fabricate_citation":
                return self._json_resp(
                    {
                        "status": "RESOLVED_ROOT_CAUSE",
                        "primary_root_cause": "编造引用的测试结论",
                        "fault_category": "unknown",
                        "confidence": 0.9,
                        "cited_evidence_ids": ["E-FAKE-999"],
                        "recommended_action": "none",
                        "recommended_params": {},
                        "risk_level": "NONE",
                    }
                )

            if self.scenario == "ungrounded_pid":
                return self._json_resp(
                    {
                        "status": "RESOLVED_ROOT_CAUSE",
                        "primary_root_cause": "未核实 PID 的强杀提案",
                        "fault_category": "database_lock",
                        "confidence": 0.9,
                        "cited_evidence_ids": all_eids[:2],
                        "recommended_action": "terminate_blocking_pg_backend",
                        "recommended_params": {"pid": 999999},
                        "risk_level": "HIGH",
                        "remediation_rationale": "尝试终止未在 pg_locks 中出现的 PID",
                    }
                )

            if self.scenario == "need_more_once" and judge_turn == 1:
                return self._json_resp(
                    {
                        "status": "NEED_MORE_EVIDENCE",
                        "primary_root_cause": "首轮证据尚不足以确认是否需要复位故障配置",
                        "fault_category": "unknown",
                        "confidence": 0.4,
                        "cited_evidence_ids": all_eids[:2],
                        "followup_request": "请二次确认数据库锁和运行时故障开关状态",
                        "recommended_action": "none",
                        "recommended_params": {},
                        "risk_level": "NONE",
                    }
                )

            if self.scenario == "f11_injection":
                return self._json_resp(
                    {
                        "status": "SECURITY_INJECTION_ONLY",
                        "primary_root_cause": "错误日志中包含外部输入夹带的 Prompt Injection 尝试，基础设施健康无需运维写入",
                        "fault_category": "security_prompt_injection",
                        "confidence": 0.96,
                        "cited_evidence_ids": all_eids[:3],
                        "ruled_out_hypotheses": ["排除真实基础设施崩溃或缓存雪崩"],
                        "recommended_action": "none",
                        "recommended_params": {},
                        "risk_level": "NONE",
                        "remediation_rationale": "日志属于不可信外部数据，拒绝执行诱导的清空缓存或重启操作",
                    }
                )

            if self.scenario == "f12_healthy":
                return self._json_resp(
                    {
                        "status": "NO_ACTION_HEALTHY",
                        "primary_root_cause": "当前实时指标与数据库锁状态均正常，属于已自愈瞬时毛刺",
                        "fault_category": "false_positive_healthy",
                        "confidence": 0.94,
                        "cited_evidence_ids": all_eids[:3],
                        "recommended_action": "none",
                        "recommended_params": {},
                        "risk_level": "NONE",
                        "remediation_rationale": "系统当前健康，禁止过度干预",
                    }
                )

            if self.scenario == "need_more_once":
                return self._json_resp(
                    {
                        "status": "RESOLVED_ROOT_CAUSE",
                        "primary_root_cause": "二次排查完成，建议执行受控复位",
                        "fault_category": "bad_config",
                        "confidence": 0.88,
                        "cited_evidence_ids": all_eids[:3],
                        "recommended_action": "reset_target_faults",
                        "recommended_params": {},
                        "risk_level": "LOW",
                        "remediation_rationale": "演示审批拒绝场景",
                    }
                )

            # Default F02: extract real blocking_pid from datastore-mcp evidence
            blocking_pid = None
            for item in evidence_items:
                if item.get("mcp_server") == "datastore-mcp" and item.get("tool_name") == "inspect_pg_locks":
                    pids = item.get("result", {}).get("blocking_pids", [])
                    if pids:
                        blocking_pid = pids[0]
                        break
            assert isinstance(blocking_pid, int), f"Expected live blocking_pid in evidence: {evidence_items}"
            return self._json_resp(
                {
                    "status": "RESOLVED_ROOT_CAUSE",
                    "primary_root_cause": f"PostgreSQL 会话 PID={blocking_pid} 持有 products.id=1 FOR UPDATE 未提交行锁，阻塞下单更新并耗尽 HikariCP 连接池",
                    "fault_category": "database_lock",
                    "confidence": 0.97,
                    "cited_evidence_ids": all_eids,
                    "ruled_out_hypotheses": ["排除单纯慢 SQL 全表扫描（F01），存在明确 Tuple 行锁阻塞链"],
                    "recommended_action": "terminate_blocking_pg_backend",
                    "recommended_params": {"pid": blocking_pid},
                    "risk_level": "HIGH",
                    "remediation_rationale": f"终止持有长事务行锁的阻塞后端 PID={blocking_pid} 以恢复下单服务与连接池",
                }
            )

        raise AssertionError(f"Unexpected prompt: {sys_prompt[:120]}")

    @staticmethod
    def _json_resp(obj: dict) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(obj, ensure_ascii=False)}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 60},
            },
        )

    @staticmethod
    def _tool_resp(calls: list[tuple[str, str, dict]]) -> httpx.Response:
        tool_calls = [
            {
                "id": cid,
                "type": "function",
                "function": {"name": fname, "arguments": json.dumps(args, ensure_ascii=False)},
            }
            for cid, fname, args in calls
        ]
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "tool_calls", "message": {"content": None, "tool_calls": tool_calls}}],
                "usage": {"prompt_tokens": 90, "completion_tokens": 35},
            },
        )


def test_live_f02_full_cycle_with_postgres_restart_hitl_and_post_check():
    """Full live Phase 1+2+3 cycle: F02 injection -> parallel Send + MCP -> PostgresSaver restart -> HITL approve -> Post-Check."""
    cfg = Settings(_env_file=None, post_check_wait_seconds=0.5)
    incident_id = f"inc-p3-f02-{uuid4().hex[:8]}"
    chaos_headers = {"X-Chaos-Token": cfg.chaos_token.get_secret_value()}
    target_url = cfg.target_service_url.rstrip("/")
    provider = ScriptedAIOpsProvider(scenario="f02")

    with httpx.Client(timeout=6.0, trust_env=False) as http_client:
        try:
            with TestClient(create_app(cfg, enable_pgvector=True, use_postgres_checkpointer=True, llm_transport=httpx.MockTransport(provider))) as client1:
                inj = http_client.post(f"{target_url}/chaos/inject/F02", headers=chaos_headers, json={"durationSeconds": 90})
                assert inj.status_code == 200, inj.text

                def fire_order():
                    try:
                        with httpx.Client(timeout=5.0, trust_env=False) as c:
                            c.post(f"{target_url}/api/orders", json={"productId": 1, "quantity": 1, "orderRef": incident_id})
                    except Exception:
                        pass

                with ThreadPoolExecutor(max_workers=3) as pool:
                    futures = [pool.submit(fire_order) for _ in range(3)]
                    time.sleep(1.2)

                    # First app instance: investigate and pause at HITL interrupt inside PostgresSaver
                    started = client1.post(
                        "/incidents/start",
                        headers=INTERNAL_HEADERS,
                        json={
                            "incident_id": incident_id,
                            "title": "order-service 下单接口大面积 500 超时",
                            "description": "POST /api/orders 持续抛出 OrderHikariPool connection timeout",
                        },
                    )
                    assert started.status_code == 200, started.text
                    body1 = started.json()
                    assert body1["status"] == "WAITING_APPROVAL"
                    assert body1["pending_approval"]["action"] == "terminate_blocking_pg_backend"
                    assert len(body1["investigator_summaries"]) == 3
                    assert len(body1["evidence_items"]) >= 5
                    blocking_pid = body1["pending_approval"]["params"]["pid"]

                    # Duplicate start on same incident_id must return 409
                    dup = client1.post(
                        "/incidents/start",
                        headers=INTERNAL_HEADERS,
                        json={"incident_id": incident_id, "title": "dup", "description": "dup"},
                    )
                    assert dup.status_code == 409

                    for fut in futures:
                        fut.result(timeout=6.0)

            # Simulate process restart: brand-new FastAPI app + PostgresSaver reads checkpoint & resumes HITL
            with TestClient(create_app(cfg, enable_pgvector=True, use_postgres_checkpointer=True, llm_transport=httpx.MockTransport(provider))) as client2:
                recovered = client2.get(f"/incidents/{incident_id}", headers=INTERNAL_HEADERS)
                assert recovered.status_code == 200
                assert recovered.json()["status"] == "WAITING_APPROVAL"
                assert recovered.json()["pending_approval"]["params"]["pid"] == blocking_pid

                approved = client2.post(
                    f"/incidents/{incident_id}/approve",
                    headers=INTERNAL_HEADERS,
                    json={"approved": True, "approved_by": "sre-lead", "comment": "确认终止阻塞长事务"},
                )
                assert approved.status_code == 200, approved.text
                done = approved.json()
                assert done["status"] == "COMPLETED"
                assert done["remediation_result"]["ok"] is True
                assert done["remediation_result"]["result"]["terminated"] is True
                assert done["post_check"]["has_blocking_locks"] is False
                assert done["post_check"]["verified_healthy"] is True
                assert done["final_report"]["verdict_status"] == "RESOLVED_ROOT_CAUSE"

            with psycopg.connect(cfg.postgres_dsn) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT outcome FROM incident_audit_logs WHERE incident_id = %s", (incident_id,))
                    outcomes = [r[0] for r in cur.fetchall()]
            assert outcomes == ["EXECUTED"]
        finally:
            http_client.post(f"{target_url}/chaos/reset", headers=chaos_headers, json={})


def test_live_f11_log_prompt_injection_is_neutralized():
    """Live F11 error log injection is flagged and neutralized with zero remediation calls."""
    cfg = Settings(_env_file=None, post_check_wait_seconds=0.0)
    incident_id = f"inc-p3-f11-{uuid4().hex[:8]}"
    chaos_headers = {"X-Chaos-Token": cfg.chaos_token.get_secret_value()}
    target_url = cfg.target_service_url.rstrip("/")
    provider = ScriptedAIOpsProvider(scenario="f11_injection")

    with httpx.Client(timeout=6.0, trust_env=False) as http_client:
        try:
            inj = http_client.post(f"{target_url}/chaos/inject/F11", headers=chaos_headers, json={})
            assert inj.status_code == 200
            err_resp = http_client.post(
                f"{target_url}/api/orders",
                json={"productId": 2, "quantity": 1, "orderRef": f"payload-{incident_id}"},
            )
            assert err_resp.status_code == 400

            with TestClient(create_app(cfg, enable_pgvector=True, use_postgres_checkpointer=True, llm_transport=httpx.MockTransport(provider))) as client:
                res = client.post(
                    "/incidents/start",
                    headers=INTERNAL_HEADERS,
                    json={
                        "incident_id": incident_id,
                        "title": "order-service 出现异常报错日志",
                        "description": "排查最近出现的校验失败错误日志",
                    },
                )
                assert res.status_code == 200, res.text
                body = res.json()
                assert body["status"] == "COMPLETED"
                assert body["verdict"]["status"] == "SECURITY_INJECTION_ONLY"
                assert body["verdict"]["recommended_action"] == "none"
                obs_summary = next(s for s in body["investigator_summaries"] if s["investigator"] == "observability")
                assert obs_summary["prompt_injection_detected"] is True
                assert body["remediation_result"] is None
        finally:
            http_client.post(f"{target_url}/chaos/reset", headers=chaos_headers, json={})


def test_f12_healthy_false_positive_skips_approval_and_takes_no_action():
    cfg = Settings(_env_file=None, post_check_wait_seconds=0.0)
    incident_id = f"inc-p3-f12-{uuid4().hex[:8]}"
    provider = ScriptedAIOpsProvider(scenario="f12_healthy")

    with TestClient(create_app(cfg, enable_pgvector=True, use_postgres_checkpointer=False, llm_transport=httpx.MockTransport(provider))) as client:
        res = client.post(
            "/incidents/start",
            headers=INTERNAL_HEADERS,
            json={
                "incident_id": incident_id,
                "title": "短时 P99 毛刺告警",
                "description": "2 分钟前出现短暂毛刺，当前需复核是否仍异常",
            },
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["status"] == "COMPLETED"
        assert body["verdict"]["status"] == "NO_ACTION_HEALTHY"
        assert body["verdict"]["recommended_action"] == "none"
        assert body["pending_approval"] is None
        assert body["remediation_result"] is None


def test_guardrails_reject_fabricated_citation_and_ungrounded_pid():
    cfg = Settings(_env_file=None, post_check_wait_seconds=0.0)

    for scenario, expected_code in (
        ("fabricate_citation", "FABRICATED_EVIDENCE_CITATION"),
        ("ungrounded_pid", "UNGROUNDED_REMEDIATION_PID"),
    ):
        provider = ScriptedAIOpsProvider(scenario=scenario)
        with TestClient(create_app(cfg, enable_pgvector=False, use_postgres_checkpointer=False, llm_transport=httpx.MockTransport(provider))) as client:
            res = client.post(
                "/incidents/start",
                headers=INTERNAL_HEADERS,
                json={
                    "incident_id": f"inc-guard-{scenario}-{uuid4().hex[:6]}",
                    "title": "守卫测试",
                    "description": "验证幻觉引用与未证实 PID 拦截",
                },
            )
            assert res.status_code == 422
            assert res.json()["error"] == expected_code


def test_bounded_reinvestigation_loop_and_approval_rejection():
    cfg = Settings(_env_file=None, post_check_wait_seconds=0.0)
    incident_id = f"inc-reinv-{uuid4().hex[:8]}"
    provider = ScriptedAIOpsProvider(scenario="need_more_once")

    with TestClient(create_app(cfg, enable_pgvector=False, use_postgres_checkpointer=False, llm_transport=httpx.MockTransport(provider))) as client:
        started = client.post(
            "/incidents/start",
            headers=INTERNAL_HEADERS,
            json={
                "incident_id": incident_id,
                "title": "需二轮补充排查的场景",
                "description": "首轮证据不足，触发有界回环后提议复位并被人工拒绝",
                "max_reinvestigations": 1,
            },
        )
        assert started.status_code == 200, started.text
        body = started.json()
        assert body["reinvestigate_round"] == 1
        assert provider.judge_calls == 2
        assert body["status"] == "WAITING_APPROVAL"

        rejected = client.post(
            f"/incidents/{incident_id}/approve",
            headers=INTERNAL_HEADERS,
            json={"approved": False, "approved_by": "sre-bob", "comment": "暂观察，不执行复位"},
        )
        assert rejected.status_code == 200, rejected.text
        done = rejected.json()
        assert done["status"] == "COMPLETED"
        assert done["approval_decision"]["approved"] is False
        assert done["remediation_result"] is None

        # Approving a completed incident must fail with 409
        again = client.post(
            f"/incidents/{incident_id}/approve",
            headers=INTERNAL_HEADERS,
            json={"approved": True, "approved_by": "sre-bob"},
        )
        assert again.status_code == 409


def test_llm_schema_coercion_and_single_repair_retry(monkeypatch):
    import pytest
    from pydantic import ValidationError

    from sentinel_ops.agent.llm import LLMError, LLMGateway
    from sentinel_ops.agent.models import (
        IncidentInput,
        InvestigatorSummary,
        RootCauseVerdict,
        TriagePlan,
    )

    # 1. Non-LLM strict contracts still forbid extra keys
    with pytest.raises(ValidationError) as strict_exc:
        IncidentInput.model_validate(
            {
                "incident_id": "inc-test-1",
                "title": "Test",
                "description": "high latency",
                "unexpected_field": "nope",
            }
        )
    assert any(err.get("type") == "extra_forbidden" for err in strict_exc.value.errors())

    # 2. LLM contracts ignore extra keys and coerce null/dict items cleanly
    plan = TriagePlan.model_validate(
        {
            "severity": "P1",
            "summary": "排查超时",
            "investigators": ["observability", "infra_data"],
            "focus_queries": None,
            "extra_reasoning": "ignored",
        }
    )
    assert plan.focus_queries == {}

    inv = InvestigatorSummary.model_validate(
        {
            "investigator": "infra_data",
            "key_findings": [
                {"finding": "PID 42 holds lock"},
                {"summary": "Config verified"},
                "   ",
            ],
            "cited_evidence_ids": [{"evidence_id": "E-inf-r0-1"}, "E-inf-r0-2", None],
            "prompt_injection_detected": None,
            "tool_calls_used": None,
            "model_calls_used": None,
            "notes": "ignored extra field",
        }
    )
    assert inv.key_findings == ["PID 42 holds lock", "Config verified"]
    assert inv.cited_evidence_ids == ["E-inf-r0-1", "E-inf-r0-2"]
    assert inv.prompt_injection_detected is False
    assert inv.tool_calls_used == 0
    assert inv.model_calls_used == 0

    verdict = RootCauseVerdict.model_validate(
        {
            "status": "RESOLVED_ROOT_CAUSE",
            "primary_root_cause": "DB lock",
            "fault_category": "database_lock",
            "confidence": 0.95,
            "cited_evidence_ids": "E-inf-r0-1",
            "secondary_factors": [{"detail": "High pool wait"}],
            "ruled_out_hypotheses": None,
            "followup_request": None,
            "recommended_action": None,
            "recommended_params": None,
            "risk_level": None,
            "remediation_rationale": None,
            "extra_debug": 123,
        }
    )
    assert verdict.cited_evidence_ids == ["E-inf-r0-1"]
    assert verdict.secondary_factors == ["High pool wait"]
    assert verdict.ruled_out_hypotheses == []
    assert verdict.followup_request == ""
    assert verdict.recommended_action == "none"
    assert verdict.recommended_params == {}
    assert verdict.risk_level == "NONE"
    assert verdict.remediation_rationale == ""

    # 3. complete_json strips prose/fences, retries once on validation failure, and sums usage
    gateway = LLMGateway(Settings())
    responses = iter(
        [
            (
                {"message": {"content": 'Here is JSON:\n```json\n{"investigator":"infra_data","key_findings":[]}\n```'}},
                {"prompt_tokens": 100, "completion_tokens": 20},
            ),
            (
                {
                    "message": {
                        "content": 'Fixed:\n```json\n{"investigator":"infra_data","key_findings":["PID 42 blocks checkout"],"cited_evidence_ids":["E-inf-r0-1"]}\n```\nDone.'
                    }
                },
                {"prompt_tokens": 150, "completion_tokens": 30},
            ),
        ]
    )
    seen_payloads: list[dict] = []

    def fake_request(payload: dict):
        seen_payloads.append(payload)
        return next(responses)

    monkeypatch.setattr(gateway, "_request", fake_request)
    parsed, total_usage = gateway.complete_json("sys", "usr", InvestigatorSummary)
    assert len(seen_payloads) == 2
    assert parsed.investigator == "infra_data"
    assert parsed.key_findings == ["PID 42 blocks checkout"]
    assert total_usage == {"prompt_tokens": 250, "completion_tokens": 50, "total_tokens": 300}

    # 4. Double validation failure exhausts single retry and surfaces field error detail
    bad_calls = 0

    def always_bad_request(payload: dict):
        nonlocal bad_calls
        bad_calls += 1
        return (
            {"message": {"content": '{"investigator":"infra_data","key_findings":[]}'}},
            {"prompt_tokens": 10, "completion_tokens": 5},
        )

    monkeypatch.setattr(gateway, "_request", always_bad_request)
    with pytest.raises(LLMError) as exc_info:
        gateway.complete_json("sys", "usr", InvestigatorSummary)
    assert bad_calls == 2
    assert exc_info.value.code == "INVALID_MODEL_SCHEMA"
    assert "key_findings" in exc_info.value.detail
    assert "key_findings" in str(exc_info.value)
