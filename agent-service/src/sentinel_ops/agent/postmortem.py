"""严格基于已验证工单证据的故障复盘（Postmortem）到 Runbook 草稿合成器。"""
from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, Field, field_validator

from .llm import LLMError, LLMGateway
from .models import LLMContract, _coerce_str_items

ALLOWED_RUNBOOK_SAFE_ACTIONS = frozenset(
    {
        "terminate_blocking_pg_backend",
        "reset_target_faults",
        "flush_product_cache",
    }
)

_FAULT_TO_RUNBOOK_CATEGORY: dict[str, str] = {
    "database_lock": "database",
    "database_slow_sql": "database",
    "database_pool_config": "database",
    "cache_stampede": "cache",
    "cache_penetration": "cache",
    "downstream_timeout": "application",
    "bad_config": "config_change",
    "jvm_memory": "jvm",
    "security_prompt_injection": "security",
    "false_positive_healthy": "triage",
    "multi_fault": "triage",
    "unknown": "triage",
}

_SAFE_SLUG_RE = re.compile(r"[^a-z0-9\-_]+")

POSTMORTEM_SYSTEM_PROMPT = """You are an SRE Postmortem Technical Writer for SentinelOps.
Generate a structured, reusable Runbook draft strictly from the resolved incident snapshot provided in JSON.
CRITICAL RULES:
1. Ground every symptom, root_cause_signal, remediation_step, and content statement ONLY in the provided verdict, investigator_summaries, evidence_items, and post_check. Never invent metrics, PIDs, or steps not supported by evidence.
2. safe_actions MUST be a subset of ["terminate_blocking_pg_backend", "reset_target_faults", "flush_product_cache"] (empty list [] if no remediation action was needed).
3. Write clear, actionable SRE Chinese so future similar incidents match this Runbook via both BM25 keywords and semantic search.

Return JSON ONLY matching:
{"title":"...","symptoms":["..."],"root_cause_signals":["..."],"remediation_steps":["..."],"safe_actions":[],"content":"...","keywords":["..."]}"""


class PostmortemDraftLLM(LLMContract):
    """大模型生成复盘 Runbook 草稿时的结构化 JSON 输出契约。"""

    title: str = Field(min_length=4, max_length=200)
    symptoms: list[str] = Field(min_length=1, max_length=8)
    root_cause_signals: list[str] = Field(min_length=1, max_length=8)
    remediation_steps: list[str] = Field(min_length=1, max_length=8)
    safe_actions: list[str] = Field(default_factory=list, max_length=3)
    content: str = Field(min_length=10, max_length=2500)
    keywords: list[str] = Field(min_length=1, max_length=16)

    @field_validator("symptoms", "root_cause_signals", "remediation_steps", "keywords", mode="before")
    @classmethod
    def _coerce_lists(cls, value: Any) -> list[str]:
        """规整症状、根因信号、修复步骤及关键词列表，兼容模型输出字典项的情况。"""
        return _coerce_str_items(
            value,
            dict_keys=("item", "summary", "text", "description", "step", "signal"),
            fallback_json=True,
        )

    @field_validator("safe_actions", mode="before")
    @classmethod
    def _coerce_actions(cls, value: Any) -> list[str]:
        """过滤并规整受控安全动作白名单，剔除未授权的动作名称。"""
        items = _coerce_str_items(value, dict_keys=("action", "name"), fallback_json=False)
        return [item for item in items if item in ALLOWED_RUNBOOK_SAFE_ACTIONS]


class PostmortemDraftResponse(BaseModel):
    """返回给前端复盘审阅弹窗的完整 Runbook 草稿响应模型。"""

    doc_id: str
    category: str
    title: str
    symptoms: list[str]
    root_cause_signals: list[str]
    remediation_steps: list[str]
    safe_actions: list[str]
    content: str
    keywords: list[str]
    reviewed_by: str
    version: str
    source_incident_id: str
    cited_evidence_ids: list[str]
    draft_mode: str


def _default_doc_id(incident_id: str) -> str:
    """根据工单 ID 生成符合 Runbook 命名规范且长度受控的默认 `doc_id`。"""
    slug = _SAFE_SLUG_RE.sub("-", incident_id.lower()).strip("-")
    raw = f"rb-pm-{slug}" if slug else "rb-pm-incident"
    return raw[:80]


def _collect_findings(snapshot: dict[str, Any]) -> list[str]:
    """从工单快照的各调查员摘要中提取去重后的关键发现列表。"""
    findings: list[str] = []
    for summary in snapshot.get("investigator_summaries") or []:
        for f in summary.get("key_findings") or []:
            text = str(f).strip()
            if text and text not in findings:
                findings.append(text)
    return findings


def build_deterministic_postmortem_draft(snapshot: dict[str, Any]) -> PostmortemDraftResponse:
    """不依赖实时大模型，纯基于工单裁决与取证快照构建确定性的复盘 Runbook 草稿。"""
    incident_id = str(snapshot.get("incident_id") or "unknown")
    verdict = snapshot.get("verdict") or {}
    triage = snapshot.get("triage_plan") or {}
    post_check = snapshot.get("post_check") or {}

    fault_cat = str(verdict.get("fault_category") or "unknown")
    rb_category = _FAULT_TO_RUNBOOK_CATEGORY.get(fault_cat, "triage")
    primary_rc = str(verdict.get("primary_root_cause") or triage.get("summary") or f"{fault_cat} 异常排查复盘").strip()
    recommended_action = str(verdict.get("recommended_action") or "none")
    cited_ids = list(verdict.get("cited_evidence_ids") or [])
    findings = _collect_findings(snapshot)

    title = f"[复盘] {fault_cat}: {primary_rc[:88]}"
    symptoms = findings[:3] or [str(triage.get("summary") or primary_rc)]
    root_cause_signals = [primary_rc] + [f for f in findings[3:5] if f != primary_rc]

    steps: list[str] = []
    if findings:
        steps.append(f"优先核对关键监控与取证信号（{'; '.join(findings[:2])[:180]}）。")
    if recommended_action in ALLOWED_RUNBOOK_SAFE_ACTIONS:
        rationale = str(verdict.get("remediation_rationale") or "").strip()
        steps.append(f"经 HITL 人工审批确认证据后，执行受控动作 `{recommended_action}`。{rationale[:160]}".strip())
    else:
        steps.append("经交叉验证确认无需执行破坏性变更，保持监控观察即可。")
    if post_check:
        steps.append(f"执行 Post-Check 复检：{post_check.get('summary') or '确认 5xx、延迟及数据库锁清零'}。")

    safe_actions = [recommended_action] if recommended_action in ALLOWED_RUNBOOK_SAFE_ACTIONS else []
    keywords = [fault_cat, rb_category, incident_id]
    if recommended_action in ALLOWED_RUNBOOK_SAFE_ACTIONS:
        keywords.append(recommended_action)
    for item in snapshot.get("evidence_items") or []:
        tool = str(item.get("tool_name") or "").strip()
        if tool and tool not in keywords:
            keywords.append(tool)
            if len(keywords) >= 8:
                break

    content_parts = [
        f"本 Runbook 由工单 {incident_id} 排障闭环沉淀生成（引用证据：{', '.join(cited_ids) or '无'}）。",
        f"根因结论：{primary_rc}。",
    ]
    if verdict.get("secondary_factors"):
        content_parts.append("次要关联因素：" + "；".join(str(x) for x in verdict["secondary_factors"][:3]) + "。")
    if post_check.get("summary"):
        content_parts.append(f"复检验证：{post_check['summary']}")

    return PostmortemDraftResponse(
        doc_id=_default_doc_id(incident_id),
        category=rb_category,
        title=title[:180],
        symptoms=symptoms,
        root_cause_signals=root_cause_signals,
        remediation_steps=steps,
        safe_actions=safe_actions,
        content="\n".join(content_parts),
        keywords=keywords,
        reviewed_by="sre-operator",
        version="1.0",
        source_incident_id=incident_id,
        cited_evidence_ids=cited_ids,
        draft_mode="deterministic",
    )


def generate_postmortem_draft(
    snapshot: dict[str, Any],
    llm: LLMGateway | None = None,
    *,
    use_llm: bool = True,
) -> PostmortemDraftResponse:
    """从已裁决的工单快照合成可供人工审阅发布的 Runbook 草稿；LLM 不可用或异常时自动回退至确定性草稿。"""
    fallback = build_deterministic_postmortem_draft(snapshot)
    if not use_llm or llm is None:
        return fallback

    evidence_digest = [
        {
            "evidence_id": item.get("evidence_id"),
            "mcp_server": item.get("mcp_server"),
            "tool_name": item.get("tool_name"),
            "ok": item.get("ok"),
            "result": item.get("result"),
        }
        for item in (snapshot.get("evidence_items") or [])[:12]
    ]
    payload = {
        "incident_id": snapshot.get("incident_id"),
        "triage_plan": snapshot.get("triage_plan"),
        "verdict": snapshot.get("verdict"),
        "investigator_summaries": snapshot.get("investigator_summaries"),
        "post_check": snapshot.get("post_check"),
        "evidence_items": evidence_digest,
    }
    try:
        draft_llm, _usage = llm.complete_json(
            POSTMORTEM_SYSTEM_PROMPT,
            json.dumps(payload, ensure_ascii=False),
            PostmortemDraftLLM,
            max_tokens=1400,
        )
    except LLMError:
        return fallback

    sanitized_actions = [a for a in draft_llm.safe_actions if a in ALLOWED_RUNBOOK_SAFE_ACTIONS]
    verdict_action = str((snapshot.get("verdict") or {}).get("recommended_action") or "none")
    if not sanitized_actions and verdict_action in ALLOWED_RUNBOOK_SAFE_ACTIONS:
        sanitized_actions = [verdict_action]

    return PostmortemDraftResponse(
        doc_id=fallback.doc_id,
        category=fallback.category,
        title=draft_llm.title,
        symptoms=draft_llm.symptoms,
        root_cause_signals=draft_llm.root_cause_signals,
        remediation_steps=draft_llm.remediation_steps,
        safe_actions=sanitized_actions,
        content=draft_llm.content,
        keywords=draft_llm.keywords,
        reviewed_by=fallback.reviewed_by,
        version=fallback.version,
        source_incident_id=fallback.source_incident_id,
        cited_evidence_ids=fallback.cited_evidence_ids,
        draft_mode="llm",
    )
