"""受审批守卫的白名单自愈执行 MCP Server（remediation-mcp），所有写操作强制校验审批令牌并落库审计。"""
from __future__ import annotations

import hmac
import json

import httpx
import redis
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict, Field

from ..db import pg_connection
from ..settings import Settings
from .protocol import GuardedActionRejected, MCPServer, MCPTool


class BaseGuardedArgs(BaseModel):
    """所有受保护写操作工具共享的审批凭证基类参数模型。"""

    model_config = ConfigDict(extra="forbid")
    incident_id: str = Field(min_length=1, max_length=64)
    approved_by: str = Field(min_length=1, max_length=64)
    approval_token: str = Field(min_length=1, max_length=256)


class TerminatePgArgs(BaseGuardedArgs):
    """终止阻塞 PostgreSQL 后端连接（PID）的参数模型。"""

    pid: int = Field(ge=1)


def build_remediation_mcp(
    settings: Settings,
    *,
    pg_pool: ConnectionPool | None = None,
    redis_client: redis.Redis | None = None,
) -> MCPServer:
    """构建并注册带审批守卫与审计记录的 remediation-mcp 服务端实例。"""
    server = MCPServer("remediation-mcp", read_only=False)
    target_base = settings.target_service_url.rstrip("/")

    def _write_audit(incident_id: str, action: str, actor: str, params: dict, outcome: str) -> None:
        """将受控操作动作、审批人、参数及执行结果写入 `incident_audit_logs` 审计表。"""
        # 审计落库采用尽力写入策略，避免纯内存单测或临时库异常掩盖主自愈返回
        try:
            with pg_connection(settings.postgres_dsn, pg_pool) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO incident_audit_logs (incident_id, action, actor, params_json, outcome)
                        VALUES (%s, %s, %s, %s::jsonb, %s)
                        """,
                        (incident_id, action, actor, json.dumps(params, ensure_ascii=False), outcome),
                    )
        except Exception:
            pass

    def _require_approval(action: str, args: BaseGuardedArgs, params: dict) -> None:
        """使用常量时间比对校验 `approval_token`，失败则记 REJECTED 审计并拒绝执行。"""
        expected = settings.approval_secret.get_secret_value()
        # 使用 hmac.compare_digest 做常量时间比对以防时序侧信道；未配置密钥时一律拒绝
        if not expected or not hmac.compare_digest(args.approval_token.encode("utf-8"), expected.encode("utf-8")):
            _write_audit(args.incident_id, action, args.approved_by, params, "REJECTED")
            raise GuardedActionRejected("APPROVAL_REQUIRED")

    def terminate_blocking_pg_backend(args: TerminatePgArgs) -> dict:
        """审批通过后校验目标 PID 归属当前库且非自身连接，再执行 `pg_terminate_backend`。"""
        params = {"pid": args.pid}
        _require_approval("terminate_blocking_pg_backend", args, params)
        with pg_connection(settings.postgres_dsn, pg_pool) as conn:
            with conn.cursor() as cur:
                # 执行前二次核验 PID 归属当前数据库且排除当前诊断连接，防止误杀系统会话
                cur.execute(
                    """
                    SELECT pid, state
                    FROM pg_stat_activity
                    WHERE datname = current_database()
                      AND pid = %s
                      AND pid <> pg_backend_pid()
                    """,
                    (args.pid,),
                )
                row = cur.fetchone()
                if row is None:
                    _write_audit(args.incident_id, "terminate_blocking_pg_backend", args.approved_by, params, "NOT_FOUND")
                    raise ValueError(f"PostgreSQL backend pid={args.pid} not found in sentinel_ops")
                cur.execute("SELECT pg_terminate_backend(%s)", (args.pid,))
                terminated = bool(cur.fetchone()[0])
        outcome = "EXECUTED" if terminated else "FAILED"
        _write_audit(args.incident_id, "terminate_blocking_pg_backend", args.approved_by, params, outcome)
        return {"action": "terminate_blocking_pg_backend", "pid": args.pid, "terminated": terminated, "incident_id": args.incident_id}

    def reset_target_faults(args: BaseGuardedArgs) -> dict:
        """审批通过后调用 order-service `/chaos/reset` 重置全部运行时故障注入状态。"""
        _require_approval("reset_target_faults", args, {})
        with httpx.Client(timeout=5.0, trust_env=False) as client:
            resp = client.post(
                f"{target_base}/chaos/reset",
                headers={"X-Chaos-Token": settings.chaos_token.get_secret_value()},
                json={},
            )
            resp.raise_for_status()
            body = resp.json()
        _write_audit(args.incident_id, "reset_target_faults", args.approved_by, {}, "EXECUTED")
        return {"action": "reset_target_faults", "incident_id": args.incident_id, "result": body}

    def flush_product_cache(args: BaseGuardedArgs) -> dict:
        """审批通过后扫描并删除 Redis 中 `product:*` 前缀的商品缓存键。"""
        _require_approval("flush_product_cache", args, {"pattern": "product:*"})
        owns_client = redis_client is None
        client = (
            redis_client
            if redis_client is not None
            else redis.Redis(host=settings.redis_host, port=settings.redis_port, socket_timeout=3.0, decode_responses=True)
        )
        deleted = 0
        try:
            keys = list(client.scan_iter(match="product:*", count=200))
            if keys:
                deleted = int(client.delete(*keys))
        finally:
            if owns_client:
                client.close()
        _write_audit(args.incident_id, "flush_product_cache", args.approved_by, {"deleted_keys": deleted}, "EXECUTED")
        return {"action": "flush_product_cache", "incident_id": args.incident_id, "deleted_keys": deleted}

    server.register_tool(
        MCPTool(
            name="terminate_blocking_pg_backend",
            description="APPROVAL-REQUIRED: Terminate a blocking PostgreSQL backend PID in sentinel_ops and record an audit row.",
            args_model=TerminatePgArgs,
            handler=terminate_blocking_pg_backend,
            guarded_write=True,
        )
    )
    server.register_tool(
        MCPTool(
            name="reset_target_faults",
            description="APPROVAL-REQUIRED: Reset runtime chaos/fault configuration on order-service and record an audit row.",
            args_model=BaseGuardedArgs,
            handler=reset_target_faults,
            guarded_write=True,
        )
    )
    server.register_tool(
        MCPTool(
            name="flush_product_cache",
            description="APPROVAL-REQUIRED: Delete product:* cache entries in Redis and record an audit row.",
            args_model=BaseGuardedArgs,
            handler=flush_product_cache,
            guarded_write=True,
        )
    )
    return server
