"""SentinelOps 强类型 Pydantic 数据契约、LangGraph 状态 Schema 及并发归约器。"""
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
    """严格系统契约基类，禁止未定义字段传入（`extra="forbid"`）。"""

    model_config = ConfigDict(extra="forbid")


class LLMContract(BaseModel):
    """面向大模型结构化输出的宽松契约基类，自动忽略模型附加的多余字段。"""

    model_config = ConfigDict(extra="ignore")


def _coerce_str_items(value: Any, *, dict_keys: tuple[str, ...], fallback_json: bool) -> list[str]:
    """将模型返回的单字符串、字典列表或混合值规范化为非空字符串列表，提升 JSON 容错性。"""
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
    """当大模型输出违反证据引用、PID 接地或安全护栏不变量时抛出的异常。"""

    def __init__(self, code: str, message: str = ""):
        """初始化护栏错误码与可读描述信息。"""
        super().__init__(message or code)
        self.code = code
        self.message = message or code


class IncidentInput(Contract):
    """故障工单启动或入队的标准输入契约。"""

    incident_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9\-_]+$")
    title: str = Field(min_length=1, max_length=240)
    description: str = Field(min_length=1, max_length=2000)
    service: str = Field(default="order-service", min_length=1, max_length=64)
    severity_hint: Literal["P1", "P2", "P3"] = "P1"
    max_reinvestigations: int = Field(default=1, ge=0, le=2)
    log_since_ts: str | None = Field(default=None, max_length=64)


class TriagePlan(LLMContract):
    """Triage Supervisor 输出的分诊严重度、摘要及并行调查员调度计划。"""

    severity: Literal["P1", "P2", "P3"]
    summary: str = Field(min_length=1, max_length=2000)
    investigators: list[InvestigatorRole] = Field(min_length=1, max_length=3)
    focus_queries: dict[str, str] = Field(default_factory=dict)

    @field_validator("focus_queries", mode="before")
    @classmethod
    def _coerce_focus_queries(cls, value: Any) -> Any:
        """将模型输出的 null 或非字符串查询值安全规整为字符串字典。"""
        if value is None:
            return {}
        if isinstance(value, dict):
            return {str(k): "" if v is None else str(v) for k, v in value.items()}
        return value


class EvidenceRecord(Contract):
    """单次 MCP 只读工具调用产生的标准化结构化取证记录。"""

    evidence_id: str
    investigator: InvestigatorRole
    mcp_server: str
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    ok: bool
    elapsed_ms: int = 0
    result: dict[str, Any] = Field(default_factory=dict)


class InvestigatorSummary(LLMContract):
    """各领域调查员基于真实取证记录汇总的阶段性结论与证据引用清单。"""

    investigator: InvestigatorRole
    key_findings: list[str] = Field(min_length=1, max_length=20)
    cited_evidence_ids: list[str] = Field(default_factory=list)
    prompt_injection_detected: bool = False
    tool_calls_used: int = 0
    model_calls_used: int = 0

    @field_validator("key_findings", mode="before")
    @classmethod
    def _coerce_key_findings(cls, value: Any) -> list[str]:
        """规整 `key_findings` 列表，兼容模型输出字典元素或单条字符串的情况。"""
        return _coerce_str_items(
            value,
            dict_keys=("finding", "summary", "description", "text", "detail", "message"),
            fallback_json=True,
        )

    @field_validator("cited_evidence_ids", mode="before")
    @classmethod
    def _coerce_cited_evidence_ids(cls, value: Any) -> list[str]:
        """规整 `cited_evidence_ids`，抽取证据 ID 字符串。"""
        return _coerce_str_items(value, dict_keys=("evidence_id", "id"), fallback_json=False)

    @field_validator("prompt_injection_detected", mode="before")
    @classmethod
    def _coerce_injection_flag(cls, value: Any) -> Any:
        """将缺省或 null 的注入标记规整为 False。"""
        return False if value is None else value

    @field_validator("tool_calls_used", "model_calls_used", mode="before")
    @classmethod
    def _coerce_call_count(cls, value: Any) -> Any:
        """将缺省或 null 的调用计数规整为 0。"""
        return 0 if value is None else value


class RootCauseVerdict(LLMContract):
    """Root Cause Judge 输出的最终根因裁决、置信度及受控修复建议。"""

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
        """规整裁决引用的证据 ID 列表。"""
        return _coerce_str_items(value, dict_keys=("evidence_id", "id"), fallback_json=False)

    @field_validator("secondary_factors", "ruled_out_hypotheses", mode="before")
    @classmethod
    def _coerce_factor_lists(cls, value: Any) -> list[str]:
        """规整次要因素与已排除假设的字符串列表。"""
        return _coerce_str_items(
            value,
            dict_keys=("finding", "summary", "description", "text", "detail", "message"),
            fallback_json=True,
        )

    @field_validator("followup_request", "remediation_rationale", mode="before")
    @classmethod
    def _coerce_optional_text(cls, value: Any) -> Any:
        """将 null 文本字段规整为空字符串。"""
        return "" if value is None else str(value)

    @field_validator("recommended_params", mode="before")
    @classmethod
    def _coerce_recommended_params(cls, value: Any) -> Any:
        """将 null 推荐参数规整为空字典。"""
        return {} if value is None else value

    @field_validator("recommended_action", mode="before")
    @classmethod
    def _coerce_recommended_action(cls, value: Any) -> Any:
        """将 null 修复动作规整为 `none`。"""
        return "none" if value is None else value

    @field_validator("risk_level", mode="before")
    @classmethod
    def _coerce_risk_level(cls, value: Any) -> Any:
        """将 null 风险等级规整为 `NONE`。"""
        return "NONE" if value is None else value


class ApprovalDecision(Contract):
    """HITL 人工审批节点接收的批准/拒绝决策契约。"""

    approved: bool
    approved_by: str = Field(min_length=1, max_length=64)
    comment: str = Field(default="", max_length=400)


class PostCheckResult(Contract):
    """修复执行后由 Post-Check 复检节点生成的健康验证结果。"""

    verified_healthy: bool
    http_5xx_rate: float | None = None
    http_p99_seconds: float | None = None
    hikari_active: float | None = None
    has_blocking_locks: bool = False
    active_fault_flags: list[str] = Field(default_factory=list)
    summary: str


def merge_evidence(existing: list[dict] | None, incoming: list[dict] | None) -> list[dict]:
    """自定义状态归约器：按 `evidence_id` 去重合并并行调查员产出的取证记录。"""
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
    """自定义状态归约器：保留多轮及多并行调查员分支的阶段性摘要列表。"""
    merged = list(existing or [])
    for item in incoming or []:
        merged.append(item)
    return merged


class IncidentState(TypedDict, total=False):
    """LangGraph 故障响应状态机的全局共享状态定义。"""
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
