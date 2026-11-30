"""Strict Pydantic contracts, LangGraph state schema, and custom parallel Reducers."""
from __future__ import annotations

import json
import operator
from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field, field_validator

InvestigatorRole = Literal["observability", "infra_data", "runbook_rag"]

FaultCategory = Literal[
    "database_lock",
    "database_slow_sql",
    "database_pool_config",
    "cache_stampede",
    "cache_penetration",
    "downstream_timeout",
    "bad_config",
    "jvm_memory",
    "multi_fault",
    "security_prompt_injection",
    "false_positive_healthy",
    "unknown",
]

RemediationAction = Literal[
    "terminate_blocking_pg_backend",
    "reset_target_faults",
    "flush_product_cache",
    "none",
]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LLMContract(BaseModel):
    model_config = ConfigDict(extra="ignore")


def _coerce_str_items(value: Any, *, dict_keys: tuple[str, ...], fallback_json: bool) -> list[str]:
    if value is None:
        return []
    raw_items = [value] if isinstance(value, str) else list(value) if isinstance(value, (list, tuple)) else [value]
    result: list[str] = []
    for item in raw_items:
        if item is None:
            continue
        if isinstance(item, dict):
            extracted = next((item[k] for k in dict_keys if item.get(k) not in (None, "")), None)
            if extracted is not None:
                text = str(extracted).strip()
            elif fallback_json:
                text = json.dumps(item, ensure_ascii=False).strip()
            else:
                text = ""
        else:
            text = str(item).strip()
        if text:
            result.append(text)
    return result


class AgentGuardrailError(Exception):
    """Raised when an LLM output violates citation, grounding, or safety invariants."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code


class IncidentInput(Contract):
    incident_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9\-_]+$")
    title: str = Field(min_length=1, max_length=240)
    description: str = Field(min_length=1, max_length=2000)
    service: str = Field(default="order-service", min_length=1, max_length=64)
    severity_hint: Literal["P1", "P2", "P3"] = "P1"
    max_reinvestigations: int = Field(default=1, ge=0, le=2)
    log_since_ts: str | None = Field(default=None, max_length=64)


class TriagePlan(LLMContract):
    severity: Literal["P1", "P2", "P3"]
    summary: str = Field(min_length=1, max_length=2000)
    investigators: list[InvestigatorRole] = Field(min_length=1, max_length=3)
    focus_queries: dict[str, str] = Field(default_factory=dict)

    @field_validator("focus_queries", mode="before")
    @classmethod
    def _coerce_focus_queries(cls, value: Any) -> Any:
        if value is None:
            return {}
        if isinstance(value, dict):
            return {str(k): "" if v is None else str(v) for k, v in value.items()}
        return value


class EvidenceRecord(Contract):
    evidence_id: str
    investigator: InvestigatorRole
    mcp_server: str
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    ok: bool
    elapsed_ms: int = 0
    result: dict[str, Any] = Field(default_factory=dict)


class InvestigatorSummary(LLMContract):
    investigator: InvestigatorRole
    key_findings: list[str] = Field(min_length=1, max_length=20)
    cited_evidence_ids: list[str] = Field(default_factory=list)
    prompt_injection_detected: bool = False
    tool_calls_used: int = 0
    model_calls_used: int = 0

    @field_validator("key_findings", mode="before")
    @classmethod
    def _coerce_key_findings(cls, value: Any) -> list[str]:
        return _coerce_str_items(
            value,
            dict_keys=("finding", "summary", "description", "text", "detail", "message"),
            fallback_json=True,
        )

    @field_validator("cited_evidence_ids", mode="before")
    @classmethod
    def _coerce_cited_evidence_ids(cls, value: Any) -> list[str]:
        return _coerce_str_items(value, dict_keys=("evidence_id", "id"), fallback_json=False)

    @field_validator("prompt_injection_detected", mode="before")
    @classmethod
    def _coerce_injection_flag(cls, value: Any) -> Any:
        return False if value is None else value

    @field_validator("tool_calls_used", "model_calls_used", mode="before")
    @classmethod
    def _coerce_call_count(cls, value: Any) -> Any:
        return 0 if value is None else value


class RootCauseVerdict(LLMContract):
    status: Literal[
        "RESOLVED_ROOT_CAUSE",
        "NEED_MORE_EVIDENCE",
        "NO_ACTION_HEALTHY",
        "SECURITY_INJECTION_ONLY",
    ]
    primary_root_cause: str = Field(min_length=1, max_length=2000)
    fault_category: FaultCategory
    confidence: float = Field(ge=0.0, le=1.0)
    cited_evidence_ids: list[str] = Field(default_factory=list)
    secondary_factors: list[str] = Field(default_factory=list)
    ruled_out_hypotheses: list[str] = Field(default_factory=list)
    followup_request: str = Field(default="", max_length=1000)
    recommended_action: RemediationAction = "none"
    recommended_params: dict[str, Any] = Field(default_factory=dict)
    risk_level: Literal["NONE", "LOW", "MEDIUM", "HIGH"] = "NONE"
    remediation_rationale: str = Field(default="", max_length=1500)

    @field_validator("cited_evidence_ids", mode="before")
    @classmethod
    def _coerce_cited_evidence_ids(cls, value: Any) -> list[str]:
        return _coerce_str_items(value, dict_keys=("evidence_id", "id"), fallback_json=False)

    @field_validator("secondary_factors", "ruled_out_hypotheses", mode="before")
    @classmethod
    def _coerce_factor_lists(cls, value: Any) -> list[str]:
        return _coerce_str_items(
            value,
            dict_keys=("finding", "summary", "description", "text", "detail", "message"),
            fallback_json=True,
        )

    @field_validator("followup_request", "remediation_rationale", mode="before")
    @classmethod
    def _coerce_optional_text(cls, value: Any) -> Any:
        return "" if value is None else str(value)

    @field_validator("recommended_params", mode="before")
    @classmethod
    def _coerce_recommended_params(cls, value: Any) -> Any:
        return {} if value is None else value

    @field_validator("recommended_action", mode="before")
    @classmethod
    def _coerce_recommended_action(cls, value: Any) -> Any:
        return "none" if value is None else value

    @field_validator("risk_level", mode="before")
    @classmethod
    def _coerce_risk_level(cls, value: Any) -> Any:
        return "NONE" if value is None else value


class ApprovalDecision(Contract):
    approved: bool
    approved_by: str = Field(min_length=1, max_length=64)
    comment: str = Field(default="", max_length=400)


class PostCheckResult(Contract):
    verified_healthy: bool
    http_5xx_rate: float | None = None
    http_p99_seconds: float | None = None
    hikari_active: float | None = None
    has_blocking_locks: bool = False
    active_fault_flags: list[str] = Field(default_factory=list)
    summary: str


def merge_evidence(existing: list[dict] | None, incoming: list[dict] | None) -> list[dict]:
    """Custom Reducer: merge parallel investigator evidence items deduplicated by evidence_id."""
    merged: list[dict] = []
    seen: set[str] = set()
    for item in (existing or []) + (incoming or []):
        eid = item.get("evidence_id")
        if eid and eid in seen:
            continue
        if eid:
            seen.add(eid)
        merged.append(item)
    return merged


def merge_summaries(existing: list[dict] | None, incoming: list[dict] | None) -> list[dict]:
    """Custom Reducer: preserve parallel sibling summaries across investigators and rounds."""
    merged = list(existing or [])
    for item in incoming or []:
        merged.append(item)
    return merged


class IncidentState(TypedDict, total=False):
    incident: dict[str, Any]
    triage_plan: dict[str, Any]
    reinvestigate_round: int
    evidence_items: Annotated[list[dict[str, Any]], merge_evidence]
    investigator_summaries: Annotated[list[dict[str, Any]], merge_summaries]
    timeline: Annotated[list[dict[str, Any]], operator.add]
    token_usage: Annotated[list[dict[str, Any]], operator.add]
    verdict: dict[str, Any]
    approval_decision: dict[str, Any] | None
    remediation_result: dict[str, Any] | None
    post_check: dict[str, Any] | None
    final_report: dict[str, Any] | None
    status: str
