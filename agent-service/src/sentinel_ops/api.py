"""SentinelOps FastAPI 网关：集成 MCP JSON-RPC 转发、Redis Stream 异步队列、SSE 实时流及多智能体运维接口。"""
from __future__ import annotations

import asyncio
import json
import os
import random
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path
from typing import Any, Literal

import httpx
import redis as redis_lib
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from pydantic import BaseModel, ConfigDict, Field

from .agent.events import (
    TERMINAL_EVENT_KINDS,
    AsyncIncidentDispatcher,
    IncidentEventStore,
    IncidentMetadataStore,
    SimpleRateLimiter,
)
from .agent.graph import build_incident_graph
from .agent.llm import LLMError, LLMGateway
from .agent.mcp_bridge import MCPBridge
from .agent.models import AgentGuardrailError, ApprovalDecision, IncidentInput
from .agent.postmortem import ALLOWED_RUNBOOK_SAFE_ACTIONS, generate_postmortem_draft
from .agent.runtime import IncidentConflictError, IncidentNotFoundError, IncidentRuntime
from .agent.watcher import AutoTriageWatcher, build_alertmanager_incident
from .db import create_pg_pool, pg_connection
from .mcp.cli import build_mcp_registry
from .runbook_rag import RetrievalMode, RunbookDocument
from .settings import Settings
from .tracing import configure_langsmith, langsmith_status


class EnqueueIncidentRequest(IncidentInput):
    """异步入队工单请求体，扩展可选 `request_id` 用于幂等防重。"""

    request_id: str | None = Field(default=None, min_length=1, max_length=64)


class ChaosInjectBody(BaseModel):
    """混沌故障注入代理接口的请求参数模型。"""

    model_config = ConfigDict(extra="forbid")
    durationSeconds: int = Field(default=60, ge=5, le=300)
    timeoutMs: int = Field(default=50, ge=10, le=5000)
    mb: int = Field(default=192, ge=16, le=192)
    trigger_traffic: bool = True


class KnowledgeSearchBody(BaseModel):
    """Runbook 混合知识检索接口的请求参数模型。"""

    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=400)
    top_k: int = Field(default=3, ge=1, le=8)
    mode: RetrievalMode = "hybrid_rerank"
    category: str | None = Field(default=None, max_length=64)


class AutoTriageToggleBody(BaseModel):
    """自动巡检监听器（Auto-Triage）开关请求体。"""

    model_config = ConfigDict(extra="forbid")
    enabled: bool


class PostmortemDraftBody(BaseModel):
    """复盘 Runbook 草稿合成请求体，支持开关大模型润色。"""

    model_config = ConfigDict(extra="forbid")
    use_llm: bool = True


class PublishRunbookBody(BaseModel):
    """人工审核后热发布（Upsert）Runbook 文档的请求体。"""

    model_config = ConfigDict(extra="forbid")
    doc_id: str = Field(min_length=3, max_length=120, pattern=r"^[a-z0-9][a-z0-9\-_]{2,119}$")
    category: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=2, max_length=240)
    symptoms: list[str] = Field(min_length=1, max_length=12)
    root_cause_signals: list[str] = Field(min_length=1, max_length=12)
    remediation_steps: list[str] = Field(min_length=1, max_length=12)
    safe_actions: list[str] = Field(default_factory=list, max_length=3)
    content: str = Field(min_length=10, max_length=4000)
    keywords: list[str] = Field(default_factory=list, max_length=24)
    reviewed_by: str = Field(min_length=1, max_length=64)
    version: str = Field(default="1.0", min_length=1, max_length=24)
    source_incident_id: str | None = Field(default=None, max_length=64)


def _enqueue_incident_core(app_state: Any, inp: IncidentInput, request_id: str | None) -> dict[str, Any]:
    """幂等校验并写入工单元数据后将工单推入异步队列，命中 `request_id` 时直接返回重放结果。"""
    row, replayed = app_state.metadata_store.create_or_get_by_request_id(
        incident_id=inp.incident_id,
        request_id=request_id,
        title=inp.title,
        service=inp.service,
        severity=inp.severity_hint,
        status="QUEUED",
    )
    if replayed:
        return {"incident_id": row["incident_id"], "status": row["status"], "idempotent_replay": True}

    if app_state.incident_runtime.get_incident(inp.incident_id) is not None:
        raise IncidentConflictError("INCIDENT_ALREADY_EXISTS")

    app_state.dispatcher.enqueue(inp)
    return {"incident_id": inp.incident_id, "status": "QUEUED", "idempotent_replay": False}


def _fire_background_traffic(target_url: str, fault_id: str, duration_s: float = 6.0) -> None:
    """故障注入后在后台并发向目标服务发送模拟业务流量，促使异常指标与日志快速显现。"""
    def _run() -> None:
        """启动 4 并发压测线程并在到期后自动退出。"""
        base = target_url.rstrip("/")
        deadline = time.monotonic() + duration_s

        def _hit() -> None:
            """按故障类型向目标订单服务发起对应端点请求。"""
            with httpx.Client(timeout=4.0, trust_env=False) as client:
                while time.monotonic() < deadline:
                    try:
                        if fault_id == "F01":
                            client.get(f"{base}/api/orders/search", params={"keyword": "regular_fulfillment_42"})
                        elif fault_id == "F04":
                            client.get(f"{base}/api/products/{random.randint(1, 5)}")
                        else:
                            pid = 1 if fault_id == "F02" else random.randint(1, 5)
                            client.post(f"{base}/api/orders", json={"productId": pid, "quantity": 1, "orderRef": f"warroom-{fault_id}"})
                    except Exception:
                        pass
                    time.sleep(0.15)

        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = [pool.submit(_hit) for _ in range(4)]
            for f in futs:
                f.result()

    threading.Thread(target=_run, name=f"chaos-burst-{fault_id}", daemon=True).start()


def create_app(
    settings: Settings | None = None,
    *,
    enable_pgvector: bool = True,
    use_postgres_checkpointer: bool | None = None,
    enable_redis_queue: bool | None = None,
    llm_transport: httpx.BaseTransport | None = None,
    rate_limit_max_requests: int = 30,
    enable_auto_watcher: bool | None = None,
    worker_concurrency: int | None = None,
) -> FastAPI:
    """FastAPI 应用工厂：组装 PG 双连接池、MCP 注册表、LangGraph 运行时、异步队列、巡检器与全量路由。"""
    cfg = settings or Settings()
    pg_cp_enabled = enable_pgvector if use_postgres_checkpointer is None else use_postgres_checkpointer
    redis_enabled = pg_cp_enabled if enable_redis_queue is None else enable_redis_queue

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        """管理连接池、Runbook 向量索引、异步消费线程及自动巡检器的启动与优雅停机。"""
        dsn_override = "__DEFAULT__" if enable_pgvector else None
        redis_client = (
            redis_lib.Redis(host=cfg.redis_host, port=cfg.redis_port, socket_timeout=3.0, decode_responses=True)
            if redis_enabled
            else None
        )
        configure_langsmith(cfg)
        llm = LLMGateway(cfg, transport=llm_transport)

        with ExitStack() as stack:
            # 双连接池隔离：pg_pool 使用默认 tuple 行工厂并注册 pgvector，服务业务查询与向量检索；
            # cp_pool 启用 dict_row 且禁用服务端 prepare，专供 LangGraph PostgresSaver 持久化状态检查点。
            pg_pool = (
                stack.enter_context(
                    create_pg_pool(
                        cfg.postgres_dsn,
                        min_size=cfg.pg_pool_min_size,
                        max_size=cfg.pg_pool_max_size,
                        register_pgvector=True,
                    )
                )
                if (enable_pgvector or pg_cp_enabled)
                else None
            )
            cp_pool = (
                stack.enter_context(
                    create_pg_pool(
                        cfg.postgres_dsn,
                        min_size=cfg.pg_pool_min_size,
                        max_size=cfg.pg_pool_max_size,
                        dict_rows=True,
                    )
                )
                if pg_cp_enabled
                else None
            )

            registry = build_mcp_registry(
                cfg,
                postgres_dsn_override=dsn_override,
                pg_pool=pg_pool if enable_pgvector else None,
                redis_client=redis_client,
            )
            runbook_store = registry["runbook-rag-mcp"].runbook_store
            if enable_pgvector:
                runbook_store.index_corpus()
            bridge = MCPBridge(registry)

            event_store = IncidentEventStore(redis_client=redis_client)
            metadata_store = IncidentMetadataStore(
                postgres_dsn=cfg.postgres_dsn if pg_cp_enabled else None,
                pg_pool=pg_pool if pg_cp_enabled else None,
            )
            rate_limiter = SimpleRateLimiter(max_requests=rate_limit_max_requests, window_seconds=60.0)

            if pg_cp_enabled and cp_pool is not None:
                checkpointer = PostgresSaver(cp_pool)
                checkpointer.setup()
            else:
                checkpointer = MemorySaver()

            graph = build_incident_graph(
                llm,
                bridge,
                cfg,
                checkpointer,
                event_sink=event_store.emit,
            )
            runtime = IncidentRuntime(graph, event_store=event_store, metadata_store=metadata_store)
            dispatcher = AsyncIncidentDispatcher(
                runtime.start_incident,
                event_store=event_store,
                metadata_store=metadata_store,
                redis_client=redis_client,
                max_workers=worker_concurrency or cfg.worker_concurrency,
            )
            dispatcher.start()

            watcher_enabled = (
                enable_auto_watcher
                if enable_auto_watcher is not None
                else (cfg.auto_triage_enabled and llm_transport is None and "PYTEST_CURRENT_TEST" not in os.environ)
            )
            auto_watcher = AutoTriageWatcher(
                bridge,
                lambda inp, req_id: _enqueue_incident_core(app.state, inp, req_id),
                metadata_store.list_recent,
                poll_seconds=cfg.auto_triage_poll_seconds,
                cooldown_seconds=cfg.auto_triage_cooldown_seconds,
                enabled=watcher_enabled,
            )

            app.state.settings = cfg
            app.state.llm = llm
            app.state.pg_pool = pg_pool
            app.state.cp_pool = cp_pool
            app.state.mcp_registry = registry
            app.state.runbook_store = runbook_store
            app.state.bridge = bridge
            app.state.incident_runtime = runtime
            app.state.event_store = event_store
            app.state.metadata_store = metadata_store
            app.state.dispatcher = dispatcher
            app.state.rate_limiter = rate_limiter
            app.state.auto_watcher = auto_watcher
            if watcher_enabled:
                auto_watcher.start()
            try:
                yield
            finally:
                auto_watcher.stop()
                dispatcher.stop()
                if redis_client is not None:
                    redis_client.close()
                llm.close()

    app = FastAPI(title="SentinelOps Agent & MCP Gateway", version="0.3.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:35173", "http://localhost:35173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(AgentGuardrailError)
    async def guardrail_error_handler(_request: Request, exc: AgentGuardrailError):
        """将多智能体护栏校验异常映射为 HTTP 422 响应。"""
        return JSONResponse(status_code=422, content={"error": exc.code, "message": exc.message})

    @app.exception_handler(LLMError)
    async def llm_error_handler(_request: Request, exc: LLMError):
        """将大模型网关异常按其携带状态码（502/503/504）转换为 JSON 响应。"""
        return JSONResponse(status_code=exc.status, content={"error": exc.code})

    @app.exception_handler(IncidentConflictError)
    async def conflict_handler(_request: Request, exc: IncidentConflictError):
        """将工单状态冲突异常映射为 HTTP 409 响应。"""
        return JSONResponse(status_code=409, content={"error": exc.code})

    @app.exception_handler(IncidentNotFoundError)
    async def not_found_handler(_request: Request, _exc: IncidentNotFoundError):
        """将工单不存在异常映射为 HTTP 404 响应。"""
        return JSONResponse(status_code=404, content={"error": "INCIDENT_NOT_FOUND"})

    def _check_token(provided: str) -> None:
        """使用恒定时间比对校验内部服务访问令牌，防止时序侧信道泄露。"""
        expected = cfg.internal_token.get_secret_value()
        if not expected or not secrets.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
            raise HTTPException(status_code=401, detail="UNAUTHORIZED")

    def authorize_internal(x_internal_token: str = Header(default="")) -> None:
        """校验常规 HTTP 请求头中的 `X-Internal-Token` 鉴权依赖。"""
        _check_token(x_internal_token)

    def authorize_sse(
        x_internal_token: str = Header(default=""),
        token: str = Query(default=""),
    ) -> None:
        """兼容浏览器 EventSource 与 Webhook URL Query 传参的令牌鉴权依赖。"""
        _check_token(x_internal_token or token)

    @app.get("/health")
    def health(request: Request):
        """健康检查接口：返回已加载的 MCP Server 列表、连接池状态、并发度与 LangSmith 状态。"""
        return {
            "status": "ok",
            "mcp_servers": sorted(request.app.state.mcp_registry.keys()),
            "pg_pool_enabled": request.app.state.pg_pool is not None,
            "worker_concurrency": request.app.state.dispatcher.max_workers,
            "langsmith": langsmith_status(request.app.state.settings),
        }

    @app.get("/mcp/servers", dependencies=[Depends(authorize_internal)])
    def list_servers(request: Request):
        """列出全部已注册 MCP Server 的读写属性及暴露的工具名称清单。"""
        return {
            "servers": [
                {"name": name, "read_only": srv.read_only, "tools": [t.name for t in srv._tools.values()]}
                for name, srv in sorted(request.app.state.mcp_registry.items())
            ]
        }

    @app.post("/mcp/{server_name}", dependencies=[Depends(authorize_internal)])
    async def call_mcp(server_name: str, request: Request):
        """统一 MCP JSON-RPC 2.0 HTTP 代理入口，转发请求至指定 MCP Server。"""
        server = request.app.state.mcp_registry.get(server_name)
        if server is None:
            raise HTTPException(status_code=404, detail=f"Unknown MCP server: {server_name}")
        try:
            payload = await request.json()
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
            )
        return server.handle_request(payload)

    @app.get("/incidents", dependencies=[Depends(authorize_internal)])
    def list_incidents(request: Request, limit: int = Query(default=30, ge=1, le=100)):
        """查询最近创建的工单元数据摘要列表。"""
        return {"incidents": request.app.state.metadata_store.list_recent(limit=limit)}

    @app.post("/incidents/start", dependencies=[Depends(authorize_internal)])
    def start_incident(body: IncidentInput, request: Request):
        """同步触发工单排障流程并直接返回最新状态快照（用于同步评测或调试）。"""
        return request.app.state.incident_runtime.start_incident(body)

    @app.post("/incidents/enqueue", status_code=202, dependencies=[Depends(authorize_internal)])
    def enqueue_incident(body: EnqueueIncidentRequest, request: Request):
        """受限流保护的异步工单入队接口，支持 `request_id` 幂等重放，返回 HTTP 202。"""
        if not request.app.state.rate_limiter.allow("enqueue"):
            raise HTTPException(status_code=429, detail="RATE_LIMIT_EXCEEDED")

        inp = IncidentInput(**body.model_dump(exclude={"request_id"}))
        return _enqueue_incident_core(request.app.state, inp, body.request_id)

    @app.post("/webhooks/alertmanager", dependencies=[Depends(authorize_sse)])
    async def alertmanager_webhook(request: Request):
        """接收 Prometheus Alertmanager v4 Webhook 推送，解析 firing 告警后幂等入队。"""
        try:
            payload = await request.json()
        except ValueError:
            raise HTTPException(status_code=400, detail="INVALID_JSON") from None
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="INVALID_PAYLOAD")

        parsed = build_alertmanager_incident(payload)
        if parsed is None:
            return JSONResponse(
                status_code=200,
                content={"accepted": False, "reason": "no_firing_alerts", "incident_id": None},
            )
        if not request.app.state.rate_limiter.allow("enqueue"):
            raise HTTPException(status_code=429, detail="RATE_LIMIT_EXCEEDED")

        inp, req_id = parsed
        result = _enqueue_incident_core(request.app.state, inp, req_id)
        return JSONResponse(status_code=202, content={"accepted": True, **result})

    @app.get("/auto-triage/status", dependencies=[Depends(authorize_internal)])
    def auto_triage_status(request: Request):
        """获取后台自动巡检监听器（AutoTriageWatcher）的当前运行与抑制状态。"""
        return request.app.state.auto_watcher.status()

    @app.post("/auto-triage/toggle", dependencies=[Depends(authorize_internal)])
    def auto_triage_toggle(body: AutoTriageToggleBody, request: Request):
        """动态开启或暂停后台自动巡检监听器。"""
        return request.app.state.auto_watcher.set_enabled(body.enabled)

    @app.get("/incidents/{incident_id}/events", dependencies=[Depends(authorize_sse)])
    async def stream_incident_events(
        incident_id: str,
        request: Request,
        after: int = Query(default=0, ge=0),
        follow: bool = Query(default=False),
        last_event_id: str | None = Header(default=None),
    ):
        """基于 SSE 实时推送指定工单的执行轨迹事件，支持 `Last-Event-ID` 与 `after` 游标断点续传。"""
        cursor = after
        if last_event_id is not None and last_event_id.strip().isdigit():
            cursor = max(cursor, int(last_event_id.strip()))

        store: IncidentEventStore = request.app.state.event_store

        async def event_stream():
            """异步生成器：低延迟等待增量事件并输出标准 SSE 帧，遇终态事件自动收口（除非 `follow=True`）。"""
            nonlocal cursor
            idle_polls = 0
            max_idle_polls = 40
            while idle_polls < max_idle_polls:
                if await request.is_disconnected():
                    break
                batch = await store.wait_for_events_async(incident_id, cursor, timeout=0.5)
                if not batch:
                    idle_polls += 1
                    continue
                idle_polls = 0
                terminal_seen = False
                for ev in batch:
                    cursor = ev["id"]
                    yield f"id: {ev['id']}\nevent: {ev['kind']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                    if ev["kind"] in TERMINAL_EVENT_KINDS:
                        terminal_seen = True
                if terminal_seen and not follow:
                    break

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/incidents/{incident_id}", dependencies=[Depends(authorize_internal)])
    def get_incident(incident_id: str, request: Request):
        """获取单个工单的完整状态快照（含调查摘要、证据、裁决、审批及复检结果）。"""
        result = request.app.state.incident_runtime.get_incident(incident_id)
        if result is None:
            raise IncidentNotFoundError(incident_id)
        return result

    @app.post("/incidents/{incident_id}/approve", dependencies=[Depends(authorize_internal)])
    def approve_incident(incident_id: str, body: ApprovalDecision, request: Request):
        """提交 HITL 人工审批决策（批准或拒绝），唤醒挂起中的 LangGraph 线程继续执行。"""
        return request.app.state.incident_runtime.approve_incident(incident_id, body)

    @app.get("/telemetry/live", dependencies=[Depends(authorize_internal)])
    def live_telemetry(request: Request):
        """实时聚合目标服务的健康指标、告警列表、运行时配置与 PostgreSQL 锁状态，供作战室仪表盘展示。"""
        bridge: MCPBridge = request.app.state.bridge
        _, metrics_res, _ = bridge.call_tool("metrics-mcp", "get_service_health_metrics", {"service": "order-service"})
        _, alerts_res, _ = bridge.call_tool("metrics-mcp", "list_firing_alerts", {})
        _, cfg_res, _ = bridge.call_tool("repo-config-mcp", "inspect_runtime_config", {})
        _, locks_res, _ = bridge.call_tool("datastore-mcp", "inspect_pg_locks", {})
        return {
            "metrics": metrics_res.get("metrics", {}),
            "alerts": alerts_res.get("alerts", []),
            "runtime_config": cfg_res.get("runtime_config", {}),
            "actuator_health": cfg_res.get("actuator_health", "UNKNOWN"),
            "pg_locks": {
                "has_blocking_locks": locks_res.get("has_blocking_locks", False),
                "blocking_pids": locks_res.get("blocking_pids", []),
            },
        }

    @app.post("/chaos/inject/{fault_id}", dependencies=[Depends(authorize_internal)])
    def proxy_chaos_inject(fault_id: str, request: Request, body: ChaosInjectBody | None = None):
        """向目标 Java 服务注入单故障或复合故障（如 F10），重置自动巡检冷却并按需发起背景流量。"""
        req_body = body or ChaosInjectBody()
        normalized = fault_id.upper()
        sub_faults = ("F02", "F04") if normalized == "F10" else (normalized,)
        payload = {"durationSeconds": req_body.durationSeconds, "timeoutMs": req_body.timeoutMs, "mb": req_body.mb}
        results: list[dict[str, Any]] = []
        with httpx.Client(timeout=5.0, trust_env=False) as client:
            for sub in sub_faults:
                resp = client.post(
                    f"{cfg.target_service_url.rstrip('/')}/chaos/inject/{sub}",
                    headers={"X-Chaos-Token": cfg.chaos_token.get_secret_value()},
                    json=payload,
                )
                if resp.status_code >= 400:
                    raise HTTPException(status_code=resp.status_code, detail=resp.text)
                results.append(resp.json())
        request.app.state.auto_watcher.reset_cooldown()
        if req_body.trigger_traffic:
            for sub in sub_faults:
                _fire_background_traffic(
                    cfg.target_service_url,
                    sub,
                    duration_s=20.0 if sub == "F02" else 12.0,
                )
        if normalized == "F10":
            return {
                **results[-1],
                "injected": "F10",
                "composite": True,
                "injected_faults": list(sub_faults),
                "results": results,
            }
        return results[0]

    @app.post("/chaos/reset", dependencies=[Depends(authorize_internal)])
    def proxy_chaos_reset(request: Request):
        """清除目标 Java 服务的全部混沌故障状态并重置自动巡检冷却期。"""
        with httpx.Client(timeout=5.0, trust_env=False) as client:
            resp = client.post(
                f"{cfg.target_service_url.rstrip('/')}/chaos/reset",
                headers={"X-Chaos-Token": cfg.chaos_token.get_secret_value()},
                json={},
            )
        if resp.status_code >= 400:
            raise HTTPException(status_code=resp.status_code, detail=resp.text)
        request.app.state.auto_watcher.reset_cooldown()
        return resp.json()

    @app.post("/knowledge/search", dependencies=[Depends(authorize_internal)])
    def knowledge_search(body: KnowledgeSearchBody, request: Request):
        """调用 `runbook-rag-mcp` 执行 Runbook 混合知识检索并返回命中列表与耗时。"""
        ok, res, elapsed_ms = request.app.state.bridge.call_tool(
            "runbook-rag-mcp",
            "search_runbooks",
            body.model_dump(exclude_none=True),
        )
        if not ok:
            raise HTTPException(status_code=500, detail=res)
        return {**res, "elapsed_ms": elapsed_ms}

    @app.get("/knowledge/runbooks", dependencies=[Depends(authorize_internal)])
    def list_knowledge_runbooks(request: Request):
        """列出当前知识库中的全部 Runbook 文档及内置/复盘沉淀分类统计。"""
        docs = request.app.state.runbook_store.list_documents()
        builtin_count = sum(1 for d in docs if d["source"] == "builtin")
        return {
            "total": len(docs),
            "builtin_count": builtin_count,
            "postmortem_count": len(docs) - builtin_count,
            "documents": docs,
        }

    @app.post("/incidents/{incident_id}/postmortem/draft", dependencies=[Depends(authorize_internal)])
    def draft_postmortem_runbook(
        incident_id: str,
        request: Request,
        body: PostmortemDraftBody | None = None,
    ):
        """基于已裁决工单的取证快照合成复盘 Runbook 草稿，供人工审阅修改后发布。"""
        snapshot = request.app.state.incident_runtime.get_incident(incident_id)
        if snapshot is None:
            raise IncidentNotFoundError(incident_id)
        if not snapshot.get("verdict"):
            raise IncidentConflictError("VERDICT_NOT_READY")
        req_body = body or PostmortemDraftBody()
        return generate_postmortem_draft(snapshot, request.app.state.llm, use_llm=req_body.use_llm).model_dump()

    @app.post("/knowledge/runbooks", dependencies=[Depends(authorize_internal)])
    def publish_knowledge_runbook(body: PublishRunbookBody, request: Request):
        """校验受控动作白名单后热更新 Runbook 知识库（pgvector + BM25），并记录发布审计日志。"""
        invalid_actions = [a for a in body.safe_actions if a not in ALLOWED_RUNBOOK_SAFE_ACTIONS]
        if invalid_actions:
            raise HTTPException(status_code=400, detail=f"UNSUPPORTED_SAFE_ACTIONS:{','.join(invalid_actions)}")
        doc = RunbookDocument(
            doc_id=body.doc_id,
            category=body.category,
            title=body.title,
            symptoms=body.symptoms,
            root_cause_signals=body.root_cause_signals,
            remediation_steps=body.remediation_steps,
            safe_actions=body.safe_actions,
            content=body.content,
            keywords=body.keywords,
            reviewed_by=body.reviewed_by,
            version=body.version,
        )
        meta = request.app.state.runbook_store.upsert_document(doc)
        if request.app.state.pg_pool is not None:
            try:
                with pg_connection(cfg.postgres_dsn, request.app.state.pg_pool) as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO incident_audit_logs (incident_id, action, actor, params_json, outcome)
                            VALUES (%s, %s, %s, %s::jsonb, %s)
                            """,
                            (
                                body.source_incident_id or body.doc_id,
                                "publish_postmortem_runbook",
                                body.reviewed_by,
                                json.dumps({"doc_id": doc.doc_id, "category": doc.category}, ensure_ascii=False),
                                "PUBLISHED",
                            ),
                        )
            except Exception:
                pass
        return {"published": True, "document": doc.model_dump(), **meta}

    @app.delete("/knowledge/runbooks/{doc_id}", dependencies=[Depends(authorize_internal)])
    def delete_knowledge_runbook(doc_id: str, request: Request):
        """删除非内置的复盘沉淀 Runbook 文档，保护基础内置知识不被误删。"""
        outcome = request.app.state.runbook_store.delete_document(doc_id)
        if outcome == "builtin_protected":
            raise HTTPException(status_code=400, detail="BUILTIN_RUNBOOK_PROTECTED")
        if outcome == "not_found":
            raise HTTPException(status_code=404, detail="RUNBOOK_NOT_FOUND")
        return {
            "deleted": True,
            "doc_id": doc_id,
            "corpus_size": len(request.app.state.runbook_store.documents),
        }

    @app.get("/audit/logs", dependencies=[Depends(authorize_internal)])
    def list_audit_logs(
        request: Request,
        limit: int = Query(default=50, ge=1, le=200),
        action: str | None = Query(default=None, max_length=64),
        outcome: str | None = Query(default=None, max_length=32),
        incident_id: str | None = Query(default=None, max_length=64),
    ):
        """按动作、结果与工单号过滤查询 `incident_audit_logs` 审计流水及全局聚合统计。"""
        empty_summary = {"total": 0, "failed_or_denied": 0, "executed": 0, "published": 0}
        if request.app.state.pg_pool is None:
            return {"logs": [], "total": 0, "summary": empty_summary, "source": "unavailable"}

        clauses: list[str] = []
        params: list[Any] = []
        if action and action.strip():
            clauses.append("action = %s")
            params.append(action.strip())
        if outcome and outcome.strip():
            clauses.append("outcome = %s")
            params.append(outcome.strip().upper())
        if incident_id and incident_id.strip():
            clauses.append("incident_id ILIKE %s")
            params.append(f"%{incident_id.strip()}%")
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with pg_connection(cfg.postgres_dsn, request.app.state.pg_pool) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT id, incident_id, action, actor, params_json, outcome, created_at
                    FROM incident_audit_logs
                    {where_sql}
                    ORDER BY created_at DESC, id DESC
                    LIMIT %s
                    """,
                    (*params, limit),
                )
                rows = cur.fetchall()
                cur.execute(
                    """
                    SELECT
                        COUNT(*)::int AS total,
                        COUNT(*) FILTER (WHERE outcome IN ('REJECTED', 'DENIED', 'FAILED'))::int AS failed_or_denied,
                        COUNT(*) FILTER (WHERE outcome = 'EXECUTED')::int AS executed,
                        COUNT(*) FILTER (WHERE outcome = 'PUBLISHED')::int AS published
                    FROM incident_audit_logs
                    """
                )
                agg = cur.fetchone() or (0, 0, 0, 0)

        logs = [
            {
                "id": int(row[0]),
                "incident_id": str(row[1]),
                "action": str(row[2]),
                "actor": str(row[3]),
                "params_json": row[4] if isinstance(row[4], dict) else (json.loads(row[4]) if row[4] else {}),
                "outcome": str(row[5]),
                "created_at": row[6].isoformat() if hasattr(row[6], "isoformat") else str(row[6]),
            }
            for row in rows
        ]
        summary = {
            "total": int(agg[0] or 0),
            "failed_or_denied": int(agg[1] or 0),
            "executed": int(agg[2] or 0),
            "published": int(agg[3] or 0),
        }
        return {"logs": logs, "total": len(logs), "summary": summary, "source": "postgres"}

    @app.get("/benchmarks/summary", dependencies=[Depends(authorize_internal)])
    def benchmarks_summary():
        """汇总读取 `verification/` 目录下的检索与多智能体评测 JSON 报告。"""
        ver_dir = Path(cfg.repo_root) / "verification"
        reports: dict[str, object] = {}
        for name in (
            "phase2-retrieval-eval.json",
            "phase5-retrieval-bge.json",
            "phase5-retrieval-hard-bge.json",
            "phase5-agent-eval.json",
            "phase5-model-comparison.json",
            "phase5-vllm-vs-deepseek.json",
        ):
            path = ver_dir / name
            if path.exists():
                try:
                    reports[name] = json.loads(path.read_text(encoding="utf-8"))
                except ValueError:
                    pass
        return {"verification_dir": str(ver_dir), "reports": reports}

    return app
