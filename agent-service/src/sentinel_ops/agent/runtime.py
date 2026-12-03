"""协调 PostgresSaver 检查点、工单元数据索引、SSE 事件发射与 HITL 审批恢复的运行时门面。"""
from __future__ import annotations

from typing import Any

from langgraph.types import Command

from .events import IncidentEventStore, IncidentMetadataStore
from .models import ApprovalDecision, IncidentInput


class IncidentConflictError(Exception):
    """工单已存在或当前状态不允许执行该操作时抛出的冲突异常（映射 HTTP 409）。"""

    def __init__(self, code: str):
        """绑定标准冲突错误码。"""
        super().__init__(code)
        self.code = code


class IncidentNotFoundError(Exception):
    """查询或审批不存在的工单线程时抛出的异常（映射 HTTP 404）。"""

    pass


def _thread_config(
    incident_id: str,
    inp: IncidentInput | None = None,
    *,
    phase: str = "investigate",
) -> dict[str, Any]:
    """构造 LangGraph `thread_id` 与 LangSmith 运行标签/元数据配置。"""
    metadata: dict[str, Any] = {"incident_id": incident_id, "phase": phase}
    tags = ["sentinel-ops", f"phase:{phase}"]
    if inp is not None:
        metadata.update({"service": inp.service, "severity": inp.severity_hint})
        tags.extend([f"service:{inp.service}", f"severity:{inp.severity_hint}"])
    return {
        "configurable": {"thread_id": f"incident-{incident_id}"},
        "recursion_limit": 24,
        "run_name": f"incident:{incident_id}:{phase}",
        "tags": tags,
        "metadata": metadata,
    }


def _format_snapshot(incident_id: str, snapshot: Any) -> dict[str, Any]:
    """将 LangGraph StateSnapshot 规整为面向 API 的工单全量状态快照，识别中断审批状态。"""
    values = snapshot.values or {}
    pending_approval = None
    waiting = False
    for task in snapshot.tasks or ():
        if getattr(task, "interrupts", None):
            waiting = True
            pending_approval = task.interrupts[0].value
            break

    status = "WAITING_APPROVAL" if waiting else values.get("status", "COMPLETED")
    return {
        "incident_id": incident_id,
        "status": status,
        "pending_approval": pending_approval,
        "triage_plan": values.get("triage_plan"),
        "reinvestigate_round": values.get("reinvestigate_round", 0),
        "investigator_summaries": values.get("investigator_summaries", []),
        "evidence_items": values.get("evidence_items", []),
        "verdict": values.get("verdict"),
        "approval_decision": values.get("approval_decision"),
        "remediation_result": values.get("remediation_result"),
        "post_check": values.get("post_check"),
        "final_report": values.get("final_report"),
        "timeline": values.get("timeline", []),
        "token_usage": values.get("token_usage", []),
    }


class IncidentRuntime:
    """封装多智能体状态图生命周期调用、事件广播与持久化状态同步的核心运行时。"""

    def __init__(
        self,
        graph: Any,
        event_store: IncidentEventStore | None = None,
        metadata_store: IncidentMetadataStore | None = None,
    ):
        """注入已编译的 LangGraph 状态图、SSE 事件存储与元数据索引存储。"""
        self.graph = graph
        self.event_store = event_store
        self.metadata_store = metadata_store

    def start_incident(self, inp: IncidentInput) -> dict[str, Any]:
        """同步执行工单调查与根因裁决流程，若触发高危修复则停在 `WAITING_APPROVAL` 中断点。"""
        config = _thread_config(inp.incident_id, inp, phase="investigate")
        existing = self.graph.get_state(config)
        if existing.values:
            raise IncidentConflictError("INCIDENT_ALREADY_EXISTS")

        if self.metadata_store is not None:
            self.metadata_store.create_or_get_by_request_id(
                incident_id=inp.incident_id,
                request_id=None,
                title=inp.title,
                service=inp.service,
                severity=inp.severity_hint,
                status="INVESTIGATING",
            )
            self.metadata_store.update_status(inp.incident_id, "INVESTIGATING")
        if self.event_store is not None:
            self.event_store.emit(inp.incident_id, "INCIDENT_STARTED", {"title": inp.title, "service": inp.service})

        initial_state = {
            "incident": inp.model_dump(),
            "reinvestigate_round": 0,
            "evidence_items": [],
            "investigator_summaries": [],
            "timeline": [],
            "token_usage": [],
            "approval_decision": None,
            "remediation_result": None,
            "post_check": None,
            "final_report": None,
            "status": "STARTED",
        }
        try:
            self.graph.invoke(initial_state, config=config)
        except Exception as exc:
            if self.metadata_store is not None:
                self.metadata_store.update_status(inp.incident_id, "FAILED")
            if self.event_store is not None:
                self.event_store.emit(inp.incident_id, "INCIDENT_FAILED", {"error": type(exc).__name__, "message": str(exc)[:300]})
            raise

        formatted = _format_snapshot(inp.incident_id, self.graph.get_state(config))
        verdict = formatted.get("verdict") or {}
        plan = formatted.get("triage_plan") or {}
        if self.metadata_store is not None:
            self.metadata_store.update_status(
                inp.incident_id,
                formatted["status"],
                severity=plan.get("severity"),
                fault_category=verdict.get("fault_category"),
            )
        if self.event_store is not None:
            if formatted["status"] == "WAITING_APPROVAL":
                self.event_store.emit(inp.incident_id, "WAITING_APPROVAL", formatted.get("pending_approval") or {})
            else:
                self.event_store.emit(inp.incident_id, "INCIDENT_COMPLETED", {"status": formatted["status"], "fault_category": verdict.get("fault_category")})
        return formatted

    def get_incident(self, incident_id: str) -> dict[str, Any] | None:
        """从 Checkpointer 读取并格式化指定工单的当前快照，不存在时返回 None。"""
        config = _thread_config(incident_id)
        snapshot = self.graph.get_state(config)
        if not snapshot.values:
            return None
        return _format_snapshot(incident_id, snapshot)

    def approve_incident(self, incident_id: str, decision: ApprovalDecision) -> dict[str, Any]:
        """校验工单处于 `interrupt` 等待态后，使用 `Command(resume=...)` 恢复状态图完成修复与复检。"""
        config = _thread_config(incident_id, phase="resume")
        snapshot = self.graph.get_state(config)
        if not snapshot.values:
            raise IncidentNotFoundError(incident_id)
        if not any(getattr(t, "interrupts", None) for t in (snapshot.tasks or ())):
            raise IncidentConflictError("NOT_AWAITING_APPROVAL")

        if self.event_store is not None:
            self.event_store.emit(
                incident_id,
                "APPROVAL_RECORDED",
                {"approved": decision.approved, "approved_by": decision.approved_by},
            )
        self.graph.invoke(Command(resume=decision.model_dump()), config=config)
        formatted = _format_snapshot(incident_id, self.graph.get_state(config))
        verdict = formatted.get("verdict") or {}
        if self.metadata_store is not None:
            self.metadata_store.update_status(incident_id, formatted["status"], fault_category=verdict.get("fault_category"))
        if self.event_store is not None:
            self.event_store.emit(
                incident_id,
                "INCIDENT_COMPLETED",
                {"status": formatted["status"], "post_check": formatted.get("post_check")},
            )
        return formatted
