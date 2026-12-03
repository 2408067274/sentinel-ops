"""只读 PostgreSQL 与 Redis 诊断 MCP Server（datastore-mcp），严格禁止写表、杀进程或删键操作。"""
from __future__ import annotations

import redis
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict

from ..db import pg_connection
from ..settings import Settings
from .protocol import MCPServer, MCPTool


class ActivityArgs(BaseModel):
    """查询 PostgreSQL 活动会话的工具参数模型。"""

    model_config = ConfigDict(extra="forbid")
    include_idle: bool = False


class EmptyArgs(BaseModel):
    """无入参工具的严格空参数模型（禁止额外字段）。"""

    model_config = ConfigDict(extra="forbid")


def build_datastore_mcp(
    settings: Settings,
    *,
    pg_pool: ConnectionPool | None = None,
    redis_client: redis.Redis | None = None,
) -> MCPServer:
    """构建并注册只读的 datastore-mcp 服务端实例。"""
    # 只读诊断边界：所有终止连接/删键等写操作统一收敛在 remediation-mcp 并受审批守卫
    server = MCPServer("datastore-mcp", read_only=True)

    def inspect_pg_activity(args: ActivityArgs) -> dict:
        """查询当前数据库除自身外的会话状态、等待事件、耗时及前 240 字符 SQL。"""
        sql = """
            SELECT pid,
                   usename,
                   state,
                   wait_event_type,
                   wait_event,
                   ROUND(EXTRACT(EPOCH FROM (NOW() - query_start)) * 1000.0, 2) AS duration_ms,
                   LEFT(query, 240) AS query
            FROM pg_stat_activity
            WHERE datname = current_database()
              AND pid <> pg_backend_pid()
        """
        if not args.include_idle:
            sql += " AND state <> 'idle'"
        sql += " ORDER BY query_start ASC NULLS LAST LIMIT 40"

        with pg_connection(settings.postgres_dsn, pg_pool) as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                rows = cur.fetchall()
        sessions = [
            {
                "pid": r[0],
                "user": r[1],
                "state": r[2],
                "wait_event_type": r[3],
                "wait_event": r[4],
                "duration_ms": float(r[5]) if r[5] is not None else None,
                "query": r[6],
            }
            for r in rows
        ]
        return {"active_session_count": len(sessions), "sessions": sessions}

    def inspect_pg_locks(_args: EmptyArgs) -> dict:
        """基于 `pg_blocking_pids` 识别行锁/表锁阻塞链与根阻塞源 PID，并列出未授锁明细。"""
        sql = """
            SELECT blocked.pid AS blocked_pid,
                   blocked.state AS blocked_state,
                   blocked.wait_event_type,
                   blocked.wait_event,
                   LEFT(blocked.query, 200) AS blocked_query,
                   blocker.pid AS blocking_pid,
                   blocker.state AS blocking_state,
                   ROUND(EXTRACT(EPOCH FROM (NOW() - blocker.xact_start)) * 1000.0, 2) AS blocking_xact_age_ms,
                   LEFT(blocker.query, 200) AS blocking_query,
                   cardinality(pg_blocking_pids(blocker.pid)) = 0 AS is_root_blocker
            FROM pg_stat_activity blocked
            JOIN LATERAL unnest(pg_blocking_pids(blocked.pid)) AS blocker_pid ON true
            JOIN pg_stat_activity blocker ON blocker.pid = blocker_pid
            WHERE blocked.datname = current_database()
            ORDER BY is_root_blocker DESC, blocking_xact_age_ms DESC NULLS LAST
            LIMIT 30
        """
        rel_sql = """
            SELECT l.pid, COALESCE(c.relname, l.locktype) AS relation_or_type, l.locktype, l.mode, l.granted
            FROM pg_locks l
            LEFT JOIN pg_class c ON c.oid = l.relation
            JOIN pg_stat_activity a ON a.pid = l.pid
            WHERE a.datname = current_database()
              AND (NOT l.granted OR l.mode IN ('RowShareLock', 'ExclusiveLock', 'AccessExclusiveLock'))
            LIMIT 40
        """
        with pg_connection(settings.postgres_dsn, pg_pool) as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                block_rows = cur.fetchall()
                cur.execute(rel_sql)
                lock_rows = cur.fetchall()

        chains = [
            {
                "blocked_pid": r[0],
                "blocked_state": r[1],
                "wait_event_type": r[2],
                "wait_event": r[3],
                "blocked_query": r[4],
                "blocking_pid": r[5],
                "blocking_state": r[6],
                "blocking_xact_age_ms": float(r[7]) if r[7] is not None else None,
                "blocking_query": r[8],
                "is_root_blocker": bool(r[9]),
            }
            for r in block_rows
        ]
        locks = [
            {
                "pid": r[0],
                "relation": r[1],
                "locktype": r[2],
                "mode": r[3],
                "granted": bool(r[4]),
            }
            for r in lock_rows
        ]
        root_blocking_pids = sorted({c["blocking_pid"] for c in chains if c["is_root_blocker"]})
        all_blocking_pids = sorted({c["blocking_pid"] for c in chains})
        return {
            "has_blocking_locks": bool(chains),
            "root_blocking_pids": root_blocking_pids,
            "blocking_pids": root_blocking_pids or all_blocking_pids,
            "blocking_chains": chains,
            "notable_locks": locks,
        }

    def inspect_redis_stats(_args: EmptyArgs) -> dict:
        """采集 Redis 键空间命中率、内存占用、淘汰数与最近 5 条慢查询日志。"""
        # 仅释放函数内临时创建的 Redis 连接；外部注入的共享客户端交由调用方管理
        owns_client = redis_client is None
        client = (
            redis_client
            if redis_client is not None
            else redis.Redis(host=settings.redis_host, port=settings.redis_port, socket_timeout=3.0, decode_responses=True)
        )
        try:
            stats = client.info("stats")
            mem = client.info("memory")
            dbsize = client.dbsize()
            slowlog = client.slowlog_get(5)
        finally:
            if owns_client:
                client.close()
        hits = int(stats.get("keyspace_hits", 0))
        misses = int(stats.get("keyspace_misses", 0))
        total = hits + misses
        return {
            "dbsize": dbsize,
            "keyspace_hits": hits,
            "keyspace_misses": misses,
            "hit_ratio": round(hits / total, 4) if total > 0 else None,
            "evicted_keys": int(stats.get("evicted_keys", 0)),
            "used_memory_human": mem.get("used_memory_human"),
            "maxmemory_human": mem.get("maxmemory_human"),
            "slowlog_recent": [
                {"id": entry["id"], "duration_us": entry["duration"], "command": " ".join(str(x) for x in entry["command"][:4])}
                for entry in slowlog
            ],
        }

    server.register_tool(
        MCPTool(
            name="inspect_pg_activity",
            description="Inspect live PostgreSQL sessions, wait events, and query durations in sentinel_ops.",
            args_model=ActivityArgs,
            handler=inspect_pg_activity,
        )
    )
    server.register_tool(
        MCPTool(
            name="inspect_pg_locks",
            description="Inspect PostgreSQL blocking chains (pg_blocking_pids) and ungranted locks.",
            args_model=EmptyArgs,
            handler=inspect_pg_locks,
        )
    )
    server.register_tool(
        MCPTool(
            name="inspect_redis_stats",
            description="Inspect Redis keyspace hits/misses, memory usage, evictions, and recent slowlog entries.",
            args_model=EmptyArgs,
            handler=inspect_redis_stats,
        )
    )
    return server
