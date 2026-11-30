"""Durable SSE event log, incident metadata index, rate limiter, and Redis Stream async worker."""
from __future__ import annotations

import asyncio
import json
import queue
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

import redis
from psycopg_pool import ConnectionPool

from ..db import pg_connection
from .models import IncidentInput

TERMINAL_EVENT_KINDS = frozenset({"WAITING_APPROVAL", "INCIDENT_COMPLETED", "INCIDENT_FAILED"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class SimpleRateLimiter:
    """Thread-safe sliding-window rate limiter."""

    def __init__(self, max_requests: int = 30, window_seconds: float = 60.0):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            dq = self._hits[key]
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= self.max_requests:
                return False
            dq.append(now)
            return True


class IncidentEventStore:
    """Ordered per-incident event stream backed by Redis Stream or in-memory log."""

    def __init__(self, redis_client: redis.Redis | None = None):
        self.redis = redis_client
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._mem_events: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._async_waiters: dict[str, set[tuple[asyncio.AbstractEventLoop, asyncio.Event]]] = defaultdict(set)

    def _notify_waiters(self, incident_id: str) -> None:
        with self._cond:
            self._cond.notify_all()
            waiters = list(self._async_waiters.get(incident_id, ()))
        for loop, ev in waiters:
            try:
                loop.call_soon_threadsafe(ev.set)
            except RuntimeError:
                pass

    def emit(self, incident_id: str, kind: str, data: dict[str, Any]) -> dict[str, Any]:
        ts = _utc_now()
        if self.redis is not None:
            seq = int(self.redis.incr(f"sentinel:events:seq:{incident_id}"))
            event = {"id": seq, "kind": kind, "ts": ts, "incident_id": incident_id, "data": data}
            self.redis.xadd(
                f"sentinel:events:{incident_id}",
                {
                    "id": str(seq),
                    "kind": kind,
                    "ts": ts,
                    "data": json.dumps(data, ensure_ascii=False),
                },
                maxlen=500,
                approximate=True,
            )
            self._notify_waiters(incident_id)
            return event

        with self._cond:
            bucket = self._mem_events[incident_id]
            seq = len(bucket) + 1
            event = {"id": seq, "kind": kind, "ts": ts, "incident_id": incident_id, "data": data}
            bucket.append(event)
            waiters = list(self._async_waiters.get(incident_id, ()))
            self._cond.notify_all()
        for loop, ev in waiters:
            try:
                loop.call_soon_threadsafe(ev.set)
            except RuntimeError:
                pass
        return event

    def read_after(self, incident_id: str, after_id: int = 0) -> list[dict[str, Any]]:
        if self.redis is not None:
            raw_rows = self.redis.xrange(f"sentinel:events:{incident_id}", min="-", max="+")
            events: list[dict[str, Any]] = []
            for _stream_id, fields in raw_rows:
                seq = int(fields["id"])
                if seq > after_id:
                    events.append(
                        {
                            "id": seq,
                            "kind": fields["kind"],
                            "ts": fields["ts"],
                            "incident_id": incident_id,
                            "data": json.loads(fields["data"]),
                        }
                    )
            events.sort(key=lambda item: item["id"])
            return events

        with self._lock:
            return [dict(ev) for ev in self._mem_events.get(incident_id, []) if ev["id"] > after_id]

    def wait_for_events(self, incident_id: str, after_id: int, timeout: float = 1.0) -> list[dict[str, Any]]:
        events = self.read_after(incident_id, after_id)
        if events:
            return events
        with self._cond:
            self._cond.wait(timeout=timeout)
        return self.read_after(incident_id, after_id)

    async def wait_for_events_async(
        self, incident_id: str, after_id: int, timeout: float = 0.5
    ) -> list[dict[str, Any]]:
        async def _read() -> list[dict[str, Any]]:
            if self.redis is not None:
                return await asyncio.to_thread(self.read_after, incident_id, after_id)
            return self.read_after(incident_id, after_id)

        events = await _read()
        if events:
            return events

        loop = asyncio.get_running_loop()
        wait_ev = asyncio.Event()
        key = (loop, wait_ev)
        with self._lock:
            self._async_waiters[incident_id].add(key)
        try:
            # Close missed-wakeup race between initial read and registering waiter.
            events = await _read()
            if events:
                return events
            try:
                await asyncio.wait_for(wait_ev.wait(), timeout=timeout)
            except asyncio.TimeoutError:
                pass
            return await _read()
        finally:
            with self._lock:
                waiters = self._async_waiters.get(incident_id)
                if waiters is not None:
                    waiters.discard(key)
                    if not waiters:
                        self._async_waiters.pop(incident_id, None)


class IncidentMetadataStore:
    """Stores incident index, request_id idempotency, and summary status in Postgres or memory."""

    def __init__(self, postgres_dsn: str | None = None, *, pg_pool: ConnectionPool | None = None):
        self.postgres_dsn = postgres_dsn
        self.pg_pool = pg_pool
        self._lock = threading.Lock()
        self._mem_rows: dict[str, dict[str, Any]] = {}
        self._mem_req_idx: dict[str, str] = {}
        if self._has_pg:
            self.ensure_schema()

    @property
    def _has_pg(self) -> bool:
        return bool(self.postgres_dsn or self.pg_pool)

    def ensure_schema(self) -> None:
        if not self._has_pg:
            return
        with pg_connection(self.postgres_dsn, self.pg_pool) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS incident_runs (
                        incident_id TEXT PRIMARY KEY,
                        request_id TEXT UNIQUE,
                        title TEXT NOT NULL,
                        service TEXT NOT NULL,
                        severity TEXT NOT NULL,
                        status TEXT NOT NULL,
                        fault_category TEXT,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                    """
                )

    def create_or_get_by_request_id(
        self,
        *,
        incident_id: str,
        request_id: str | None,
        title: str,
        service: str,
        severity: str,
        status: str = "QUEUED",
    ) -> tuple[dict[str, Any], bool]:
        if self._has_pg:
            with pg_connection(self.postgres_dsn, self.pg_pool) as conn:
                with conn.cursor() as cur:
                    if request_id:
                        cur.execute(
                            """
                            SELECT incident_id, request_id, title, service, severity, status, fault_category, created_at, updated_at
                            FROM incident_runs
                            WHERE request_id = %s
                            """,
                            (request_id,),
                        )
                        existing = cur.fetchone()
                        if existing:
                            return self._row_to_dict(existing), True

                    cur.execute(
                        """
                        INSERT INTO incident_runs (incident_id, request_id, title, service, severity, status)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (incident_id) DO UPDATE SET updated_at = NOW()
                        RETURNING incident_id, request_id, title, service, severity, status, fault_category, created_at, updated_at
                        """,
                        (incident_id, request_id, title, service, severity, status),
                    )
                    row = cur.fetchone()
                    return self._row_to_dict(row), False

        with self._lock:
            if request_id and request_id in self._mem_req_idx:
                existing_id = self._mem_req_idx[request_id]
                return dict(self._mem_rows[existing_id]), True
            now = _utc_now()
            row = {
                "incident_id": incident_id,
                "request_id": request_id,
                "title": title,
                "service": service,
                "severity": severity,
                "status": status,
                "fault_category": None,
                "created_at": now,
                "updated_at": now,
            }
            self._mem_rows[incident_id] = row
            if request_id:
                self._mem_req_idx[request_id] = incident_id
            return dict(row), False

    def update_status(
        self,
        incident_id: str,
        status: str,
        *,
        severity: str | None = None,
        fault_category: str | None = None,
    ) -> None:
        if self._has_pg:
            with pg_connection(self.postgres_dsn, self.pg_pool) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE incident_runs
                        SET status = %s,
                            severity = COALESCE(%s, severity),
                            fault_category = COALESCE(%s, fault_category),
                            updated_at = NOW()
                        WHERE incident_id = %s
                        """,
                        (status, severity, fault_category, incident_id),
                    )
            return

        with self._lock:
            row = self._mem_rows.get(incident_id)
            if row:
                row["status"] = status
                if severity:
                    row["severity"] = severity
                if fault_category:
                    row["fault_category"] = fault_category
                row["updated_at"] = _utc_now()

    def list_recent(self, limit: int = 30) -> list[dict[str, Any]]:
        if self._has_pg:
            with pg_connection(self.postgres_dsn, self.pg_pool) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT incident_id, request_id, title, service, severity, status, fault_category, created_at, updated_at
                        FROM incident_runs
                        ORDER BY created_at DESC
                        LIMIT %s
                        """,
                        (limit,),
                    )
                    return [self._row_to_dict(r) for r in cur.fetchall()]

        with self._lock:
            rows = list(self._mem_rows.values())
            rows.sort(key=lambda r: r["created_at"], reverse=True)
            return [dict(r) for r in rows[:limit]]

    @staticmethod
    def _row_to_dict(row: tuple) -> dict[str, Any]:
        return {
            "incident_id": row[0],
            "request_id": row[1],
            "title": row[2],
            "service": row[3],
            "severity": row[4],
            "status": row[5],
            "fault_category": row[6],
            "created_at": row[7].isoformat() if hasattr(row[7], "isoformat") else str(row[7]),
            "updated_at": row[8].isoformat() if hasattr(row[8], "isoformat") else str(row[8]),
        }


class AsyncIncidentDispatcher:
    """Dispatches queued IncidentInput jobs via Redis Stream (or memory queue) across concurrent workers."""

    STREAM_KEY = "sentinel:incident_queue"
    GROUP_NAME = "sentinel-workers"
    CONSUMER_NAME = "worker-1"

    def __init__(
        self,
        handler: Callable[[IncidentInput], Any],
        event_store: IncidentEventStore,
        metadata_store: IncidentMetadataStore,
        redis_client: redis.Redis | None = None,
        *,
        max_workers: int = 2,
    ):
        self.handler = handler
        self.event_store = event_store
        self.metadata_store = metadata_store
        self.redis = redis_client
        self.max_workers = max(1, max_workers)
        self._mem_queue: queue.Queue[str] = queue.Queue()
        self._stop_event = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        if self._threads:
            return
        if self.redis is not None:
            try:
                self.redis.xgroup_create(self.STREAM_KEY, self.GROUP_NAME, id="$", mkstream=True)
            except redis.ResponseError as exc:
                if "BUSYGROUP" not in str(exc):
                    raise
        self._stop_event.clear()
        self._threads = []
        for idx in range(1, self.max_workers + 1):
            t = threading.Thread(
                target=self._run_loop,
                args=(f"worker-{idx}",),
                name=f"sentinel-async-worker-{idx}",
                daemon=True,
            )
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        self._stop_event.set()
        for t in self._threads:
            t.join(timeout=3.0)
        self._threads.clear()

    def enqueue(self, inp: IncidentInput) -> None:
        payload_json = inp.model_dump_json()
        self.event_store.emit(
            inp.incident_id,
            "INCIDENT_QUEUED",
            {"title": inp.title, "service": inp.service, "severity_hint": inp.severity_hint},
        )
        if self.redis is not None:
            self.redis.xadd(self.STREAM_KEY, {"payload": payload_json}, maxlen=1000, approximate=True)
        else:
            self._mem_queue.put(payload_json)

    def _run_loop(self, consumer_name: str = CONSUMER_NAME) -> None:
        while not self._stop_event.is_set():
            if self.redis is not None:
                try:
                    entries = self.redis.xreadgroup(
                        self.GROUP_NAME,
                        consumer_name,
                        {self.STREAM_KEY: ">"},
                        count=1,
                        block=200,
                    )
                except Exception:
                    time.sleep(0.2)
                    continue
                if not entries:
                    continue
                for _stream, messages in entries:
                    for msg_id, fields in messages:
                        self._process_payload(fields["payload"])
                        try:
                            self.redis.xack(self.STREAM_KEY, self.GROUP_NAME, msg_id)
                        except Exception:
                            pass
            else:
                try:
                    payload_json = self._mem_queue.get(timeout=0.15)
                except queue.Empty:
                    continue
                try:
                    self._process_payload(payload_json)
                finally:
                    self._mem_queue.task_done()

    def _process_payload(self, payload_json: str) -> None:
        inp = IncidentInput.model_validate_json(payload_json)
        try:
            self.handler(inp)
        except Exception as exc:
            self.metadata_store.update_status(inp.incident_id, "FAILED")
            self.event_store.emit(
                inp.incident_id,
                "INCIDENT_FAILED",
                {"error": type(exc).__name__, "message": str(exc)[:300]},
            )
