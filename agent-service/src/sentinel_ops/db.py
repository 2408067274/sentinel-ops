"""SentinelOps 共享 PostgreSQL 连接池与连接上下文辅助工具。"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


def create_pg_pool(
    dsn: str,
    *,
    min_size: int = 2,
    max_size: int = 12,
    dict_rows: bool = False,
    register_pgvector: bool = False,
) -> ConnectionPool:
    """创建并打开适用于 SentinelOps 的 `psycopg_pool.ConnectionPool` 连接池。

    当 `dict_rows=True` 时开启 `dict_row` 并关闭预编译语句（专供 LangGraph PostgresSaver 使用）；
    当 `register_pgvector=True` 时自动在建连阶段注册 pgvector 向量类型。
    """
    conn_kwargs: dict[str, Any] = {"autocommit": True, "connect_timeout": 5}
    if dict_rows:
        # LangGraph PostgresSaver 要求 dict_row 行工厂，且关闭服务端 prepare 以避免连接池复用冲突
        conn_kwargs["prepare_threshold"] = 0
        conn_kwargs["row_factory"] = dict_row

    configure: Callable[[psycopg.Connection[Any]], None] | None = None
    if register_pgvector:

        def _configure_vector(conn: psycopg.Connection[Any]) -> None:
            """在新连接建立时尝试注册 pgvector 类型适配器。"""
            try:
                register_vector(conn)
            except Exception:
                # 全新数据库尚未执行 ensure_schema 创建 vector 扩展时允许静默跳过
                pass

        configure = _configure_vector

    return ConnectionPool(
        conninfo=dsn,
        min_size=min_size,
        max_size=max(min_size, max_size),
        kwargs=conn_kwargs,
        configure=configure,
        open=True,
    )


@contextmanager
def pg_connection(
    dsn: str | None,
    pool: ConnectionPool | None = None,
    *,
    register_pgvector: bool = False,
) -> Iterator[psycopg.Connection[Any]]:
    """优先从连接池借用连接，若无连接池则基于 DSN 创建短生命周期直连。"""
    if pool is not None:
        with pool.connection() as conn:
            yield conn
        return
    if not dsn:
        raise RuntimeError("postgres_dsn or pg_pool is required")
    with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as conn:
        if register_pgvector:
            register_vector(conn)
        yield conn
