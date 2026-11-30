"""Read-only Prometheus observability MCP server (metrics-mcp)."""
from __future__ import annotations

import httpx
from pydantic import BaseModel, ConfigDict, Field

from ..settings import Settings
from .protocol import MCPServer, MCPTool


class HealthMetricsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service: str = Field(default="order-service", min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9\-_]+$")


class PromQLArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    promql: str = Field(min_length=1, max_length=400)


class EmptyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


def build_metrics_mcp(settings: Settings) -> MCPServer:
    server = MCPServer("metrics-mcp", read_only=True)
    prom_base = settings.prometheus_url.rstrip("/")

    def _query_instant(expr: str, client: httpx.Client | None = None) -> tuple[float | None, list[dict]]:
        if client is None:
            with httpx.Client(timeout=5.0, trust_env=False) as temp_client:
                resp = temp_client.get(f"{prom_base}/api/v1/query", params={"query": expr})
                resp.raise_for_status()
                payload = resp.json()
        else:
            resp = client.get(f"{prom_base}/api/v1/query", params={"query": expr})
            resp.raise_for_status()
            payload = resp.json()
        if payload.get("status") != "success":
            raise RuntimeError(f"Prometheus query failed: {payload}")
        results = payload.get("data", {}).get("result", [])
        if not results:
            return 0.0, []
        try:
            first_val = round(float(results[0]["value"][1]), 4)
        except (KeyError, TypeError, ValueError):
            first_val = None
        return first_val, results[:10]

    def get_service_health_metrics(args: HealthMetricsArgs) -> dict:
        svc = args.service
        queries = {
            "http_5xx_rate": f'sum(rate(http_server_requests_seconds_count{{application="{svc}",status=~"5.."}}[1m])) / clamp_min(sum(rate(http_server_requests_seconds_count{{application="{svc}"}}[1m])), 0.001)',
            "http_p99_seconds": f'histogram_quantile(0.99, sum(rate(http_server_requests_seconds_bucket{{application="{svc}"}}[1m])) by (le))',
            "http_rps": f'sum(rate(http_server_requests_seconds_count{{application="{svc}"}}[1m]))',
            "hikari_active": 'hikaricp_connections_active{pool="OrderHikariPool"}',
            "hikari_pending": 'hikaricp_connections_pending{pool="OrderHikariPool"}',
            "hikari_max": 'hikaricp_connections_max{pool="OrderHikariPool"}',
            "cache_hits_total": "sentinel_cache_hits_total",
            "cache_misses_total": "sentinel_cache_misses_total",
            "downstream_errors_total": "sentinel_downstream_errors_total",
            "jvm_heap_used_mb": f'sum(jvm_memory_used_bytes{{application="{svc}",area="heap"}}) / 1048576',
            "jvm_heap_max_mb": f'sum(jvm_memory_max_bytes{{application="{svc}",area="heap"}}) / 1048576',
        }
        with httpx.Client(timeout=5.0, trust_env=False) as client:
            metrics = {name: _query_instant(expr, client=client)[0] for name, expr in queries.items()}
        hits = metrics.get("cache_hits_total") or 0.0
        misses = metrics.get("cache_misses_total") or 0.0
        total_cache = hits + misses
        metrics["cache_hit_ratio"] = round(hits / total_cache, 4) if total_cache > 0 else None
        return {"service": svc, "prometheus_url": prom_base, "metrics": metrics}

    def query_prometheus(args: PromQLArgs) -> dict:
        val, rows = _query_instant(args.promql)
        return {"promql": args.promql, "scalar_preview": val, "series_count": len(rows), "series": rows}

    def list_firing_alerts(_args: EmptyArgs) -> dict:
        with httpx.Client(timeout=5.0, trust_env=False) as client:
            resp = client.get(f"{prom_base}/api/v1/alerts")
            resp.raise_for_status()
            payload = resp.json()
        alerts = payload.get("data", {}).get("alerts", [])
        summarized = [
            {
                "name": a.get("labels", {}).get("alertname"),
                "severity": a.get("labels", {}).get("severity"),
                "state": a.get("state"),
                "summary": a.get("annotations", {}).get("summary"),
                "activeAt": a.get("activeAt"),
            }
            for a in alerts
        ]
        return {"count": len(summarized), "alerts": summarized}

    server.register_tool(
        MCPTool(
            name="get_service_health_metrics",
            description="Fetch current Prometheus SLI/SLO metrics (5xx rate, P99 latency, HikariCP pool, Redis cache counters, JVM heap) for order-service.",
            args_model=HealthMetricsArgs,
            handler=get_service_health_metrics,
        )
    )
    server.register_tool(
        MCPTool(
            name="query_prometheus",
            description="Run a read-only PromQL instant query against Prometheus.",
            args_model=PromQLArgs,
            handler=query_prometheus,
        )
    )
    server.register_tool(
        MCPTool(
            name="list_firing_alerts",
            description="List currently firing or pending Prometheus alert rules.",
            args_model=EmptyArgs,
            handler=list_firing_alerts,
        )
    )
    return server
