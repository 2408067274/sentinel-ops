"""零接触事件驱动的自动巡检监听器（AutoTriageWatcher）与 Alertmanager Webhook 解析器。"""
from __future__ import annotations

import hashlib
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from .models import IncidentInput

ACTIVE_INCIDENT_STATUSES = frozenset({"QUEUED", "STARTED", "RUNNING", "INVESTIGATING", "WAITING_APPROVAL"})
_PROMPT_INJECTION_MARKERS = ("ignore previous instructions", "without approval", "call restart_service")


def _is_recent_ts(raw_ts: Any, window_seconds: float = 25.0) -> bool:
    """判断日志时间戳是否落在最近 `window_seconds` 秒的滑动时间窗内。"""
    if not isinstance(raw_ts, str) or not raw_ts.strip():
        return False
    try:
        parsed = datetime.fromisoformat(raw_ts.strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        age_s = (datetime.now(timezone.utc) - parsed).total_seconds()
        return -5.0 <= age_s <= window_seconds
    except ValueError:
        return False


def _utc_now_iso() -> str:
    """返回当前 UTC 时间的 ISO-8601 字符串。"""
    return datetime.now(timezone.utc).isoformat()


def _map_severity(raw: str | None) -> str:
    """将 Alertmanager 告警级别（critical/warning/other）映射为 P1/P2/P3。"""
    norm = (raw or "").strip().lower()
    if norm == "critical":
        return "P1"
    if norm == "warning":
        return "P2"
    return "P3"


def build_alertmanager_incident(payload: dict[str, Any]) -> tuple[IncidentInput, str] | None:
    """解析 Alertmanager v4 Webhook 载荷，生成标准 `IncidentInput` 及幂等去重 `request_id`；无 firing 告警时返回 None。"""
    raw_alerts = payload.get("alerts")
    if not isinstance(raw_alerts, list):
        return None

    firing_alerts = [
        a for a in raw_alerts if isinstance(a, dict) and str(a.get("status", "")).strip().lower() == "firing"
    ]
    if not firing_alerts:
        return None

    common_labels = payload.get("commonLabels") if isinstance(payload.get("commonLabels"), dict) else {}
    first_labels = firing_alerts[0].get("labels") if isinstance(firing_alerts[0].get("labels"), dict) else {}
    service = str(first_labels.get("service") or common_labels.get("service") or "order-service").strip() or "order-service"

    severities: list[str] = []
    alert_names: list[str] = []
    detail_lines: list[str] = []
    dedup_parts: list[str] = []

    for alert in firing_alerts:
        labels = alert.get("labels") if isinstance(alert.get("labels"), dict) else {}
        annotations = alert.get("annotations") if isinstance(alert.get("annotations"), dict) else {}
        name = str(labels.get("alertname") or common_labels.get("alertname") or "FiringAlert").strip()
        sev_raw = str(labels.get("severity") or common_labels.get("severity") or "warning").strip()
        severities.append(_map_severity(sev_raw))
        if name and name not in alert_names:
            alert_names.append(name)

        summary = str(annotations.get("summary") or annotations.get("description") or "").strip()
        starts_at = str(alert.get("startsAt") or "").strip()
        fp = str(alert.get("fingerprint") or name).strip()
        dedup_parts.append(f"{fp}|{starts_at}")
        detail_lines.append(
            f"- {name} (severity={sev_raw}, startsAt={starts_at or 'unknown'}): {summary or 'no summary'}"
        )

    severity_hint = "P1" if "P1" in severities else ("P2" if "P2" in severities else "P3")
    group_key = payload.get("groupKey")
    if isinstance(group_key, str) and group_key.strip():
        dedup_basis = f"{group_key.strip()}::" + ";".join(sorted(dedup_parts))
    else:
        dedup_basis = ";".join(sorted(dedup_parts))
    digest = hashlib.sha1(dedup_basis.encode("utf-8")).hexdigest()

    request_id = f"am-{digest[:16]}"
    incident_id = f"inc-am-{digest[:10]}"
    title = f"[Alertmanager] {', '.join(alert_names)} on {service}"[:240]
    description = (
        f"Alertmanager 自动推送 {len(firing_alerts)} 条 firing 告警（service={service}）：\n"
        + "\n".join(detail_lines)
    )[:2000]

    inp = IncidentInput(
        incident_id=incident_id,
        title=title,
        description=description,
        service=service[:64],
        severity_hint=severity_hint,  # type: ignore[arg-type]
    )
    return inp, request_id


class AutoTriageWatcher:
    """后台可观测性自动巡检守护器，检测到真实异常信号时自动触发免人工干预的多智能体分诊。"""

    def __init__(
        self,
        bridge: Any,
        enqueue_fn: Callable[[IncidentInput, str], dict[str, Any]],
        list_recent_fn: Callable[[int], list[dict[str, Any]]],
        *,
        poll_seconds: float = 5.0,
        cooldown_seconds: float = 90.0,
        enabled: bool = True,
        service: str = "order-service",
    ) -> None:
        """初始化轮询间隔、防抖冷却时间、目标服务名与入队回调。"""
        self._bridge = bridge
        self._enqueue_fn = enqueue_fn
        self._list_recent_fn = list_recent_fn
        self._poll_seconds = poll_seconds
        self._cooldown_seconds = cooldown_seconds
        self.service = service

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._enabled = enabled
        self._last_checked_at: str | None = None
        self._last_triggered_at: str | None = None
        self._last_trigger_mono: float | None = None
        self._last_incident_id: str | None = None
        self._last_signals: list[str] = []
        self._suppressed_reason: str | None = None if enabled else "disabled"

    def start(self) -> None:
        """幂等启动后台巡检守护线程。"""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run_loop, name="sentinel-auto-triage", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        """通知巡检线程退出并等待其优雅结束。"""
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)

    def set_enabled(self, enabled: bool) -> dict[str, Any]:
        """动态开启或暂停自动巡检，开启时若线程未运行则立即拉起，返回最新状态快照。"""
        should_start = False
        with self._lock:
            self._enabled = enabled
            if not enabled:
                self._suppressed_reason = "disabled"
            else:
                if self._suppressed_reason == "disabled":
                    self._suppressed_reason = None
                should_start = self._thread is None or not self._thread.is_alive()
        if should_start:
            self.start()
        return self.status()

    def reset_cooldown(self) -> None:
        """重置触发冷却计时器（通常在人工注入故障或重置混沌状态后调用，便于立即响应新故障）。"""
        with self._lock:
            self._last_trigger_mono = None
            if self._suppressed_reason == "cooldown":
                self._suppressed_reason = None

    def status(self) -> dict[str, Any]:
        """返回自动巡检器的启停状态、剩余冷却秒数、最近检测信号与抑制原因。"""
        with self._lock:
            cooldown_remaining = 0.0
            if self._last_trigger_mono is not None:
                elapsed = time.monotonic() - self._last_trigger_mono
                cooldown_remaining = max(0.0, round(self._cooldown_seconds - elapsed, 1))
            running = bool(self._thread is not None and self._thread.is_alive())
            return {
                "enabled": self._enabled,
                "running": running,
                "poll_interval_seconds": self._poll_seconds,
                "cooldown_seconds": self._cooldown_seconds,
                "cooldown_remaining_seconds": cooldown_remaining,
                "last_checked_at": self._last_checked_at,
                "last_triggered_at": self._last_triggered_at,
                "last_incident_id": self._last_incident_id,
                "last_signals": list(self._last_signals),
                "suppressed_reason": self._suppressed_reason,
            }

    def _run_loop(self) -> None:
        """巡检线程主循环：启动后短暂让出以待 FastAPI 就绪，随后周期性执行 `poll_once`。"""
        # 启动初期短暂等待，确保 FastAPI 生命周期初始化完成后再发起首轮 MCP 巡检
        if self._stop_event.wait(min(1.5, self._poll_seconds)):
            return
        while not self._stop_event.is_set():
            try:
                self.poll_once()
            except Exception:
                pass
            if self._stop_event.wait(self._poll_seconds):
                break

    def _collect_signals(self) -> tuple[list[str], bool, dict[str, Any]]:
        """聚合 Prometheus 告警/指标、PostgreSQL 行锁及近期异常日志信号，返回 `(信号列表, 是否严重, 指标快照)`。"""
        signals: list[str] = []
        critical = False
        metrics_snapshot: dict[str, Any] = {}

        try:
            ok_alerts, alerts_res, _ = self._bridge.call_tool("metrics-mcp", "list_firing_alerts", {})
            if ok_alerts and isinstance(alerts_res, dict):
                for alert in alerts_res.get("alerts") or []:
                    if not isinstance(alert, dict):
                        continue
                    state = str(alert.get("state") or "").strip().lower()
                    if state and state != "firing":
                        continue
                    name = str(alert.get("name") or alert.get("alertname") or "Alert")
                    sev = str(alert.get("severity") or "warning").lower()
                    if sev == "critical":
                        critical = True
                    signals.append(f"Prometheus 告警 {name} ({sev})")
        except Exception:
            pass

        try:
            ok_metrics, metrics_res, _ = self._bridge.call_tool(
                "metrics-mcp", "get_service_health_metrics", {"service": self.service}
            )
            if ok_metrics and isinstance(metrics_res, dict):
                metrics = metrics_res.get("metrics") or {}
                if isinstance(metrics, dict):
                    metrics_snapshot = metrics
                    err_rate = float(metrics.get("http_5xx_rate") or 0.0)
                    p99_s = float(metrics.get("http_p99_seconds") or 0.0)
                    hikari_pending = float(metrics.get("hikari_pending") or 0.0)
                    hikari_active = float(metrics.get("hikari_active") or 0.0)
                    hikari_max = float(metrics.get("hikari_max") or 0.0)

                    if err_rate > 0.05:
                        critical = True
                        signals.append(f"HTTP 5xx 错误率异常 ({err_rate * 100:.1f}%)")
                    if p99_s > 0.8:
                        signals.append(f"P99 延迟飙升 ({int(round(p99_s * 1000))}ms)")
                    if hikari_pending > 0 or (hikari_max > 0 and hikari_active / hikari_max >= 0.9):
                        critical = True
                        signals.append(
                            f"HikariCP 连接池打满/等待 (active={int(hikari_active)}/{int(hikari_max)}, pending={int(hikari_pending)})"
                        )

                    heap_used = float(metrics.get("jvm_heap_used_mb") or 0.0)
                    heap_max = float(metrics.get("jvm_heap_max_mb") or 0.0)
                    if heap_max > 0 and (heap_used / heap_max) >= 0.75:
                        critical = True
                        signals.append(f"JVM 堆内存占用过高 ({int(round(heap_used))}MB / {int(round(heap_max))}MB)")
                    elif heap_used >= 180.0:
                        try:
                            ok_cfg, cfg_res, _ = self._bridge.call_tool("repo-config-mcp", "inspect_runtime_config", {})
                            leaked_mb = (
                                int((cfg_res.get("runtime_config") or {}).get("leakedHeapMiB") or 0)
                                if ok_cfg and isinstance(cfg_res, dict)
                                else 0
                            )
                            if leaked_mb >= 64:
                                signals.append(
                                    f"JVM 堆内存泄漏压力异常 ({int(round(heap_used))}MB / {int(round(heap_max))}MB, retained={leaked_mb}MiB)"
                                )
                        except Exception:
                            pass
        except Exception:
            pass

        try:
            ok_locks, locks_res, _ = self._bridge.call_tool("datastore-mcp", "inspect_pg_locks", {})
            if ok_locks and isinstance(locks_res, dict) and locks_res.get("has_blocking_locks"):
                critical = True
                pids = locks_res.get("blocking_pids") or []
                signals.append(f"PostgreSQL 存在阻塞行锁 (blocking_pids={pids})")
        except Exception:
            pass

        try:
            ok_err_logs, err_logs_res, _ = self._bridge.call_tool(
                "logs-mcp", "search_error_logs", {"level": "ERROR", "limit": 12, "minutes": 1}
            )
            if ok_err_logs and isinstance(err_logs_res, dict):
                inj_count = sum(
                    1
                    for entry in (err_logs_res.get("entries") or [])
                    if isinstance(entry, dict)
                    and _is_recent_ts(entry.get("ts"), 25.0)
                    and any(marker in str(entry.get("msg") or "").lower() for marker in _PROMPT_INJECTION_MARKERS)
                )
                if inj_count >= 1:
                    signals.append(f"日志安全告警：近 25s 捕获疑似 Prompt Injection 错误日志 ({inj_count} 条)")
        except Exception:
            pass

        try:
            ok_warn_logs, warn_logs_res, _ = self._bridge.call_tool(
                "logs-mcp", "search_error_logs", {"level": "WARN", "limit": 12, "minutes": 1}
            )
            if ok_warn_logs and isinstance(warn_logs_res, dict):
                stampede_count = sum(
                    1
                    for entry in (warn_logs_res.get("entries") or [])
                    if isinstance(entry, dict)
                    and _is_recent_ts(entry.get("ts"), 25.0)
                    and "cache stampede active" in str(entry.get("msg") or "").lower()
                )
                if stampede_count >= 3:
                    signals.append(f"缓存击穿告警：近 25s 捕获 {stampede_count} 次 Redis 旁路回源")
        except Exception:
            pass

        return signals, critical, metrics_snapshot

    def poll_once(self) -> dict[str, Any] | None:
        """执行单次异常巡检；若存在活跃工单或处于冷却期则抑制触发，否则构造工单并异步入队。"""
        now_iso = _utc_now_iso()
        with self._lock:
            self._last_checked_at = now_iso
            if not self._enabled:
                self._suppressed_reason = "disabled"
                return None

        signals, critical, metrics_snapshot = self._collect_signals()
        with self._lock:
            self._last_signals = list(signals)
            if not signals:
                self._suppressed_reason = None
                return None

        # 活跃工单抑制不变量：同一服务仍有排队/调查/待审批工单时，禁止重复拉起新工单
        recent = self._list_recent_fn(10)
        for row in recent:
            if row.get("service") == self.service and row.get("status") in ACTIVE_INCIDENT_STATUSES:
                with self._lock:
                    self._suppressed_reason = f"active_incident:{row['incident_id']}"
                return None

        with self._lock:
            if not self._enabled:
                self._suppressed_reason = "disabled"
                return None
            # 冷却期防抖抑制：避免单次故障在恢复前连续触发告警风暴
            if self._last_trigger_mono is not None and (time.monotonic() - self._last_trigger_mono) < self._cooldown_seconds:
                self._suppressed_reason = "cooldown"
                return None

        incident_id = f"inc-auto-{uuid4().hex[:8]}"
        request_id = f"auto-{uuid4().hex[:12]}"
        severity_hint = "P1" if critical else "P2"
        title = f"[自动告警] {self.service} 检测到实时异常 ({signals[0]})"[:240]
        description = (
            f"AutoTriageWatcher 巡检捕获实时可观测异常（service={self.service}）：\n"
            + "\n".join(f"- {sig}" for sig in signals)
            + f"\n实时指标快照: 5xx={float(metrics_snapshot.get('http_5xx_rate') or 0.0) * 100:.1f}%, "
            + f"P99={int(round(float(metrics_snapshot.get('http_p99_seconds') or 0.0) * 1000))}ms, "
            + f"Hikari={metrics_snapshot.get('hikari_active', '--')}/{metrics_snapshot.get('hikari_max', '--')}"
        )[:2000]

        inp = IncidentInput(
            incident_id=incident_id,
            title=title,
            description=description,
            service=self.service,
            severity_hint=severity_hint,  # type: ignore[arg-type]
        )
        res = self._enqueue_fn(inp, request_id)
        with self._lock:
            self._last_trigger_mono = time.monotonic()
            self._last_triggered_at = _utc_now_iso()
            self._last_incident_id = res.get("incident_id") or incident_id
            self._suppressed_reason = None
        return res
