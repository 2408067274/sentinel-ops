#!/usr/bin/env python3
"""Zero-dependency traffic generator and chaos verification harness for SentinelOps."""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

DEFAULT_SERVICE_URL = "http://127.0.0.1:38081"
DEFAULT_PROM_URL = "http://127.0.0.1:39090"
DEFAULT_CHAOS_TOKEN = "sentinel-chaos-local"


def http_json(url: str, *, method: str = "GET", data: dict | None = None, headers: dict | None = None, timeout: float = 10.0) -> tuple[int, dict]:
    body = json.dumps(data).encode("utf-8") if data is not None else None
    req_headers = {"Accept": "application/json"}
    if body is not None:
        req_headers["Content-Type"] = "application/json"
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            parsed = {"raw": raw}
        return err.code, parsed


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((p / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


def prom_query(prom_url: str, query: str) -> float | None:
    qs = urllib.parse.urlencode({"query": query})
    status, payload = http_json(f"{prom_url.rstrip('/')}/api/v1/query?{qs}", timeout=5.0)
    if status != 200 or payload.get("status") != "success":
        return None
    results = payload.get("data", {}).get("result", [])
    if not results:
        return 0.0
    try:
        return round(float(results[0]["value"][1]), 4)
    except (KeyError, ValueError, TypeError):
        return None


def collect_prom_snapshot(prom_url: str) -> dict:
    queries = {
        "http_5xx_rate": 'sum(rate(http_server_requests_seconds_count{application="order-service",status=~"5.."}[1m])) / clamp_min(sum(rate(http_server_requests_seconds_count{application="order-service"}[1m])), 0.001)',
        "http_p99_seconds": 'histogram_quantile(0.99, sum(rate(http_server_requests_seconds_bucket{application="order-service"}[1m])) by (le))',
        "hikari_active": 'hikaricp_connections_active{pool="OrderHikariPool"}',
        "hikari_pending": 'hikaricp_connections_pending{pool="OrderHikariPool"}',
        "cache_hits_total": 'sentinel_cache_hits_total',
        "cache_misses_total": 'sentinel_cache_misses_total',
        "downstream_errors_total": 'sentinel_downstream_errors_total',
        "jvm_heap_used_mb": 'sum(jvm_memory_used_bytes{application="order-service",area="heap"}) / 1048576',
    }
    return {name: prom_query(prom_url, expr) for name, expr in queries.items()}


def run_traffic(service_url: str, duration: float, concurrency: int, fault_focus: str | None = None) -> dict:
    deadline = time.monotonic() + duration
    status_counts: Counter[int] = Counter()
    latencies_ms: list[float] = []
    base = service_url.rstrip("/")

    def pick_request() -> tuple[str, str, dict | None]:
        if fault_focus == "F01":
            return "GET", f"{base}/api/orders/search?keyword=regular_fulfillment_42", None
        if fault_focus == "F04":
            pid = random.randint(1, 5)
            return "GET", f"{base}/api/products/{pid}", None
        if fault_focus in ("F02", "F07", "F08", "F11"):
            pid = 1 if fault_focus == "F02" else random.randint(1, 5)
            return "POST", f"{base}/api/orders", {"productId": pid, "quantity": 1, "orderRef": f"burst-{random.randint(1,999)}"}

        choice = random.random()
        if choice < 0.45:
            return "GET", f"{base}/api/products/{random.randint(1, 5)}", None
        if choice < 0.70:
            return "GET", f"{base}/api/orders/search?region=cn-east&status=PAID", None
        return "POST", f"{base}/api/orders", {"productId": random.randint(1, 5), "quantity": 1, "orderRef": "mix"}

    def worker() -> tuple[Counter[int], list[float]]:
        local_counts: Counter[int] = Counter()
        local_lats: list[float] = []
        while time.monotonic() < deadline:
            method, url, body = pick_request()
            t0 = time.perf_counter()
            try:
                code, _ = http_json(url, method=method, data=body, timeout=6.0)
            except Exception:
                code = 0
            local_lats.append((time.perf_counter() - t0) * 1000.0)
            local_counts[code] += 1
        return local_counts, local_lats

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(worker) for _ in range(concurrency)]
        for fut in futures:
            c, lats = fut.result()
            status_counts.update(c)
            latencies_ms.extend(lats)

    total = sum(status_counts.values())
    return {
        "total_requests": total,
        "status_counts": {str(k): v for k, v in sorted(status_counts.items())},
        "latency_p50_ms": percentile(latencies_ms, 50),
        "latency_p95_ms": percentile(latencies_ms, 95),
    }


def cmd_health(args: argparse.Namespace) -> int:
    code, health = http_json(f"{args.service_url.rstrip('/')}/actuator/health", timeout=5.0)
    prom_code, targets = http_json(f"{args.prom_url.rstrip('/')}/api/v1/targets", timeout=5.0)
    active = targets.get("data", {}).get("activeTargets", []) if prom_code == 200 else []
    order_targets = [t for t in active if t.get("labels", {}).get("job") == "order-service"]
    prom_up = any(t.get("health") == "up" for t in order_targets)

    report = {
        "order_service_http": code,
        "order_service_status": health.get("status"),
        "prometheus_http": prom_code,
        "prometheus_order_service_up": prom_up,
    }
    print(json.dumps(report, indent=2))
    return 0 if (code == 200 and health.get("status") == "UP" and prom_up) else 1


def cmd_traffic(args: argparse.Namespace) -> int:
    summary = run_traffic(args.service_url, args.duration, args.concurrency)
    print(json.dumps(summary, indent=2))
    return 0


def cmd_inject(args: argparse.Namespace) -> int:
    headers = {"X-Chaos-Token": args.chaos_token}
    payload = {"durationSeconds": max(15, int(args.duration) + 15)} if args.fault_id.upper() == "F02" else {}
    code, resp = http_json(
        f"{args.service_url.rstrip('/')}/chaos/inject/{args.fault_id.upper()}",
        method="POST",
        data=payload,
        headers=headers,
    )
    if code != 200:
        print(json.dumps({"error": "INJECT_FAILED", "status": code, "body": resp}, indent=2))
        return 1

    traffic = run_traffic(args.service_url, args.duration, args.concurrency, fault_focus=args.fault_id.upper())
    # Wait briefly so Prometheus finishes the 5s scrape interval covering the burst.
    time.sleep(5.5)
    prom = collect_prom_snapshot(args.prom_url)
    print(json.dumps({"inject": resp, "traffic": traffic, "prometheus": prom}, indent=2))
    return 0


def cmd_reset(args: argparse.Namespace) -> int:
    headers = {"X-Chaos-Token": args.chaos_token}
    code, resp = http_json(f"{args.service_url.rstrip('/')}/chaos/reset", method="POST", data={}, headers=headers)
    if code != 200:
        print(json.dumps({"error": "RESET_FAILED", "status": code, "body": resp}, indent=2))
        return 1
    traffic = run_traffic(args.service_url, 4.0, 4)
    print(json.dumps({"reset": resp, "post_reset_traffic": traffic}, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="SentinelOps Chaos Lab Verification Harness")
    parser.add_argument("--service-url", default=DEFAULT_SERVICE_URL)
    parser.add_argument("--prom-url", default=DEFAULT_PROM_URL)
    parser.add_argument("--chaos-token", default=DEFAULT_CHAOS_TOKEN)

    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("health")

    p_traffic = sub.add_parser("traffic")
    p_traffic.add_argument("--duration", type=float, default=10.0)
    p_traffic.add_argument("--concurrency", type=int, default=6)

    p_inject = sub.add_parser("inject")
    p_inject.add_argument("fault_id")
    p_inject.add_argument("--duration", type=float, default=12.0)
    p_inject.add_argument("--concurrency", type=int, default=12)

    sub.add_parser("reset")

    args = parser.parse_args()
    if args.cmd == "health":
        return cmd_health(args)
    if args.cmd == "traffic":
        return cmd_traffic(args)
    if args.cmd == "inject":
        return cmd_inject(args)
    if args.cmd == "reset":
        return cmd_reset(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
