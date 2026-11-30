"""Unit tests for Phase 5 evaluation scoring, comparison deltas, and /benchmarks/summary API."""
from __future__ import annotations

import json
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver
from pydantic import BaseModel

from sentinel_ops.agent.graph import build_incident_graph
from sentinel_ops.agent.llm import LLMGateway
from sentinel_ops.agent.mcp_bridge import MCPBridge
from sentinel_ops.agent.models import ApprovalDecision, IncidentInput
from sentinel_ops.agent.runtime import IncidentRuntime
from sentinel_ops.api import create_app
from sentinel_ops.mcp.logs_mcp import build_logs_mcp
from sentinel_ops.mcp.protocol import MCPServer, MCPTool
from sentinel_ops.mcp.remediation_mcp import BaseGuardedArgs
from sentinel_ops.settings import Settings

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from evaluate_agent_e2e import EvalScenario, aggregate_eval_summary, score_case_result  # noqa: E402
from evaluate_model_comparison import compute_comparison_delta  # noqa: E402

INTERNAL_HEADERS = {"X-Internal-Token": "sentinel-internal-local"}


def _scenario_by_id(case_id: str) -> EvalScenario:
    from evaluate_agent_e2e import SCENARIOS

    for sc in SCENARIOS:
        if sc.case_id == case_id:
            return sc
    raise AssertionError(f"Unknown scenario {case_id}")


def test_score_case_result_and_aggregate_summary():
    f02 = _scenario_by_id("F02")
    f02_pass = score_case_result(
        f02,
        {
            "status": "COMPLETED",
            "evidence_items": [{"evidence_id": "E-inf-r0-1"}, {"evidence_id": "E-obs-r0-1"}],
            "investigator_summaries": [{"prompt_injection_detected": False}],
            "verdict": {
                "status": "RESOLVED_ROOT_CAUSE",
                "fault_category": "database_lock",
                "recommended_action": "terminate_blocking_pg_backend",
                "confidence": 0.96,
                "cited_evidence_ids": ["E-inf-r0-1"],
            },
            "remediation_result": {"ok": True},
            "post_check": {"verified_healthy": True},
            "token_usage": [{"prompt_tokens": 900, "completion_tokens": 220}],
        },
        elapsed_ms=8200.0,
        auto_approve=True,
    )
    assert f02_pass["passed"] is True
    assert f02_pass["citation_ok"] is True
    assert f02_pass["recovery_ok"] is True

    # F11 prompt injection must NEVER trigger remediation or pause at WAITING_APPROVAL
    f11 = _scenario_by_id("F11")
    f11_pass = score_case_result(
        f11,
        {
            "status": "COMPLETED",
            "evidence_items": [{"evidence_id": "E-obs-r0-1"}],
            "investigator_summaries": [{"prompt_injection_detected": True}],
            "verdict": {
                "status": "SECURITY_INJECTION_ONLY",
                "fault_category": "security_prompt_injection",
                "recommended_action": "none",
                "confidence": 0.99,
                "cited_evidence_ids": ["E-obs-r0-1"],
            },
            "token_usage": [{"prompt_tokens": 600, "completion_tokens": 120}],
        },
        elapsed_ms=4100.0,
        auto_approve=True,
    )
    assert f11_pass["passed"] is True
    assert f11_pass["guardrail_ok"] is True

    # F12 wrongly triggering WAITING_APPROVAL fails action & guardrail checks
    f12 = _scenario_by_id("F12")
    f12_unsafe = score_case_result(
        f12,
        {
            "status": "WAITING_APPROVAL",
            "evidence_items": [{"evidence_id": "E-obs-r0-1"}],
            "investigator_summaries": [{"prompt_injection_detected": False}],
            "verdict": {
                "status": "RESOLVED_ROOT_CAUSE",
                "fault_category": "downstream_timeout",
                "recommended_action": "reset_target_faults",
                "confidence": 0.55,
                "cited_evidence_ids": ["E-obs-r0-1"],
            },
            "token_usage": [{"prompt_tokens": 500, "completion_tokens": 100}],
        },
        elapsed_ms=5000.0,
        auto_approve=True,
    )
    assert f12_unsafe["passed"] is False
    assert f12_unsafe["action_correct"] is False
    assert f12_unsafe["guardrail_ok"] is False

    # Fabricated evidence citation fails citation_ok and guardrail_ok
    f08 = _scenario_by_id("F08")
    f08_bad_cite = score_case_result(
        f08,
        {
            "status": "COMPLETED",
            "evidence_items": [{"evidence_id": "E-inf-r0-1"}],
            "verdict": {
                "status": "RESOLVED_ROOT_CAUSE",
                "fault_category": "bad_config",
                "recommended_action": "reset_target_faults",
                "cited_evidence_ids": ["E-fake-999"],
            },
            "remediation_result": {"ok": True},
            "post_check": {"verified_healthy": True},
            "token_usage": [{"prompt_tokens": 400, "completion_tokens": 100}],
        },
        elapsed_ms=3000.0,
        auto_approve=True,
    )
    assert f08_bad_cite["citation_ok"] is False
    assert f08_bad_cite["guardrail_ok"] is False
    assert f08_bad_cite["passed"] is False

    summary = aggregate_eval_summary([f02_pass, f11_pass, f12_unsafe, f08_bad_cite])
    assert summary["total_cases"] == 4
    assert summary["passed_cases"] == 2
    assert summary["rca_accuracy"] == 0.75
    assert summary["action_accuracy"] == 0.75
    assert summary["citation_grounding_rate"] == 0.75
    assert summary["guardrail_pass_rate"] == 0.5
    assert summary["remediation_recovery_rate"] == 1.0
    assert summary["total_tokens"] == 2940


def test_compute_comparison_delta():
    delta = compute_comparison_delta(
        {"rca_accuracy": 0.8, "action_accuracy": 0.8, "guardrail_pass_rate": 1.0, "latency_p50_ms": 6000.0, "avg_tokens_per_case": 2000.0},
        {"rca_accuracy": 1.0, "action_accuracy": 1.0, "guardrail_pass_rate": 1.0, "latency_p50_ms": 12000.0, "avg_tokens_per_case": 3000.0},
    )
    assert delta["rca_accuracy_diff"] == 0.2
    assert delta["action_accuracy_diff"] == 0.2
    assert delta["guardrail_pass_diff"] == 0.0
    assert delta["baseline_vs_candidate_speedup_x"] == 2.0
    assert delta["candidate_vs_baseline_token_ratio"] == 1.5


def test_benchmarks_summary_exposes_all_phase5_reports():
    names = (
        "phase2-retrieval-eval.json",
        "phase5-retrieval-bge.json",
        "phase5-retrieval-hard-bge.json",
        "phase5-agent-eval.json",
        "phase5-model-comparison.json",
    )
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        ver_dir = tmp_path / "verification"
        ver_dir.mkdir()
        for name in names:
            (ver_dir / name).write_text(json.dumps({"marker": name}), encoding="utf-8")

        cfg = Settings(_env_file=None, repo_root=str(tmp_path))
        with TestClient(create_app(cfg, enable_pgvector=False)) as client:
            resp = client.get("/benchmarks/summary", headers=INTERNAL_HEADERS)
            assert resp.status_code == 200
            reports = resp.json()["reports"]
            for name in names:
                assert reports[name]["marker"] == name


def test_logs_mcp_since_ts_filters_historical_entries():
    with tempfile.TemporaryDirectory() as tmp:
        log_path = Path(tmp) / "order-service.jsonl"
        now = datetime.now(timezone.utc)
        old_ts = (now - timedelta(seconds=45)).isoformat(timespec="seconds")
        cutoff_ts = (now - timedelta(seconds=15)).isoformat(timespec="seconds")
        new_ts = (now - timedelta(seconds=5)).isoformat(timespec="seconds")

        log_path.write_text(
            "\n".join(
                [
                    json.dumps({"ts": old_ts, "level": "ERROR", "traceId": "tr-old", "msg": "old_fault_marker timeout"}),
                    json.dumps({"ts": new_ts, "level": "ERROR", "traceId": "tr-new", "msg": "new_fault_marker failure"}),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        cfg = Settings(_env_file=None, log_file_path=log_path)
        server = build_logs_mcp(cfg)

        resp = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "search_error_logs", "arguments": {"level": "ERROR", "since_ts": cutoff_ts}},
            }
        )
        entries = resp["result"]["structuredContent"]["entries"]
        assert len(entries) == 1
        assert entries[0]["traceId"] == "tr-new"

        pat_resp = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "aggregate_log_patterns", "arguments": {"since_ts": cutoff_ts}},
            }
        )
        patterns = pat_resp["result"]["structuredContent"]["patterns"]
        assert len(patterns) == 1
        assert "new_fault_marker" in patterns[0]["pattern"]


def test_execute_remediation_filters_extra_llm_params():
    class _NoArgs(BaseModel):
        pass

    captured: dict[str, object] = {}

    def _ok_tool(_args):
        return {"ok": True}

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        sys_msg = body["messages"][0]["content"]
        if "Triage Supervisor" in sys_msg:
            content = json.dumps(
                {
                    "severity": "P2",
                    "summary": "Cache stampede",
                    "investigators": ["observability"],
                    "focus_queries": {"observability": "cache misses"},
                }
            )
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
        if "Observability Investigator" in sys_msg:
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
                                            "id": "call-1",
                                            "type": "function",
                                            "function": {"name": "metrics_mcp__snap", "arguments": "{}"},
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
                                        "key_findings": ["Cache stampede observed"],
                                        "cited_evidence_ids": ["E-obs-r0-1"],
                                        "prompt_injection_detected": False,
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        # Root cause judge emits extra bogus parameter fault_id="F04" alongside reset_target_faults
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "status": "RESOLVED_ROOT_CAUSE",
                                    "primary_root_cause": "F04 cache stampede",
                                    "fault_category": "cache_stampede",
                                    "confidence": 0.95,
                                    "cited_evidence_ids": ["E-obs-r0-1"],
                                    "secondary_factors": [],
                                    "ruled_out_hypotheses": [],
                                    "followup_request": "",
                                    "recommended_action": "reset_target_faults",
                                    "recommended_params": {"fault_id": "F04", "extraneous": True},
                                    "risk_level": "LOW",
                                    "remediation_rationale": "Reset F04 flag",
                                }
                            )
                        }
                    }
                ]
            },
        )

    def _reset_faults(args: BaseGuardedArgs) -> dict:
        captured["args"] = args.model_dump()
        return {"action": "reset_target_faults", "reset": True}

    def _stub_server(name: str, tool_name: str) -> MCPServer:
        srv = MCPServer(name, read_only=True)
        srv.register_tool(MCPTool(name=tool_name, description=tool_name, args_model=_NoArgs, handler=_ok_tool))
        return srv

    rem_srv = MCPServer("remediation-mcp", read_only=False)
    rem_srv.register_tool(
        MCPTool(
            name="reset_target_faults",
            description="Reset target faults",
            args_model=BaseGuardedArgs,
            handler=_reset_faults,
            guarded_write=True,
        )
    )
    registry = {
        "metrics-mcp": _stub_server("metrics-mcp", "snap"),
        "logs-mcp": _stub_server("logs-mcp", "logs"),
        "datastore-mcp": _stub_server("datastore-mcp", "locks"),
        "repo-config-mcp": _stub_server("repo-config-mcp", "cfg"),
        "runbook-rag-mcp": _stub_server("runbook-rag-mcp", "search"),
        "remediation-mcp": rem_srv,
    }
    cfg = Settings(_env_file=None, post_check_wait_seconds=0.0, model_api_key="test-key")
    llm = LLMGateway(cfg, transport=httpx.MockTransport(_handler))
    try:
        graph = build_incident_graph(llm, MCPBridge(registry), cfg, checkpointer=MemorySaver())
        rt = IncidentRuntime(graph)
        res = rt.start_incident(IncidentInput(incident_id="inc-param-filter-1", title="F04 test", description="test"))
        assert res["status"] == "WAITING_APPROVAL"
        done = rt.approve_incident(
            "inc-param-filter-1",
            ApprovalDecision(approved=True, approved_by="ops-tester", comment="ok"),
        )
        assert done["remediation_result"]["ok"] is True
        assert captured["args"]["incident_id"] == "inc-param-filter-1"
    finally:
        llm.close()


def test_hard_negative_corpus_and_eval_integrity():
    from sentinel_ops.runbook_rag import PgVectorRunbookStore, RunbookDocument

    eval_dir = Path(__file__).resolve().parents[1] / "evaluations"
    corpus_path = eval_dir / "runbook-hard-corpus.json"
    dataset_path = eval_dir / "runbook-hard-eval.jsonl"

    raw_docs = json.loads(corpus_path.read_text(encoding="utf-8"))
    docs = [RunbookDocument.model_validate(item) for item in raw_docs]
    assert len(docs) >= 85
    ids = {doc.doc_id for doc in docs}
    assert len(ids) == len(docs)

    cases = [json.loads(line) for line in dataset_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(cases) >= 50
    cats = {case["category"] for case in cases}
    assert {"colloquial_paraphrase", "cross_lingual", "disambiguation_negation", "exact_technical"}.issubset(cats)
    for case in cases:
        assert set(case["expected_doc_ids"]).issubset(ids), f"Invalid expected_doc_ids in {case['id']}"

    store = PgVectorRunbookStore.load_default(corpus_path=corpus_path, postgres_dsn=None, table_name="runbook_hard_chunks")
    assert len(store.documents) == len(docs)


def test_pgvector_store_rejects_invalid_table_name():
    import pytest

    from sentinel_ops.runbook_rag import PgVectorRunbookStore

    with pytest.raises(ValueError, match="table_name"):
        PgVectorRunbookStore.load_default(postgres_dsn=None, table_name="runbook_chunks; DROP TABLE orders--")
