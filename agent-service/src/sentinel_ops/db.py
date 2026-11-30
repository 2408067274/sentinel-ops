"""Shared PostgreSQL connection pool helpers for SentinelOps."""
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
    """Create an open psycopg_pool.ConnectionPool configured for SentinelOps."""
    conn_kwargs: dict[str, Any] = {"autocommit": True, "connect_timeout": 5}
    if dict_rows:
        conn_kwargs["prepare_threshold"] = 0
        conn_kwargs["row_factory"] = dict_row

    configure: Callable[[psycopg.Connection[Any]], None] | None = None
    if register_pgvector:

        def _configure_vector(conn: psycopg.Connection[Any]) -> None:
            try:
                register_vector(conn)
            except Exception:
                # Extension may not be created until ensure_schema runs on a fresh DB.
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
    """Borrow a connection from pool when available, or open a short-lived fallback connection."""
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
