"""Standalone stdio launcher for any SentinelOps MCP server."""
from __future__ import annotations

import argparse
import sys

import redis
from psycopg_pool import ConnectionPool

from ..runbook_rag import HttpReranker, OpenAICompatibleEmbedder, PgVectorRunbookStore
from ..settings import Settings
from .datastore_mcp import build_datastore_mcp
from .logs_mcp import build_logs_mcp
from .metrics_mcp import build_metrics_mcp
from .remediation_mcp import build_remediation_mcp
from .repo_config_mcp import build_repo_config_mcp
from .runbook_rag_mcp import build_runbook_rag_mcp


def build_mcp_registry(
    settings: Settings,
    *,
    postgres_dsn_override: str | None = "__DEFAULT__",
    pg_pool: ConnectionPool | None = None,
    redis_client: redis.Redis | None = None,
) -> dict:
    dsn = settings.postgres_dsn if postgres_dsn_override == "__DEFAULT__" else postgres_dsn_override
    effective_pool = pg_pool if dsn else None
    embedder = (
        OpenAICompatibleEmbedder(
            settings.embedding_base_url,
            model=settings.embedding_model,
            api_key=settings.embedding_api_key.get_secret_value(),
            dimension=settings.embedding_dim,
        )
        if settings.embedding_base_url
        else None
    )
    reranker = (
        HttpReranker(
            settings.reranker_url,
            model=settings.reranker_model,
            api_key=settings.reranker_api_key.get_secret_value(),
        )
        if settings.reranker_url
        else None
    )
    store = PgVectorRunbookStore.load_default(
        postgres_dsn=dsn,
        pg_pool=effective_pool,
        embedder=embedder,
        reranker=reranker,
    )
    return {
        "metrics-mcp": build_metrics_mcp(settings),
        "logs-mcp": build_logs_mcp(settings),
        "datastore-mcp": build_datastore_mcp(settings, pg_pool=effective_pool, redis_client=redis_client),
        "repo-config-mcp": build_repo_config_mcp(settings),
        "runbook-rag-mcp": build_runbook_rag_mcp(store),
        "remediation-mcp": build_remediation_mcp(settings, pg_pool=effective_pool, redis_client=redis_client),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a SentinelOps MCP server over JSON-RPC stdio.")
    parser.add_argument(
        "server",
        choices=["metrics-mcp", "logs-mcp", "datastore-mcp", "repo-config-mcp", "runbook-rag-mcp", "remediation-mcp"],
    )
    args = parser.parse_args()
    registry = build_mcp_registry(Settings())
    registry[args.server].serve_stdio()
    return 0


if __name__ == "__main__":
    sys.exit(main())
