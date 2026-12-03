"""LangSmith 链路追踪开关管理与零开销 Span 上下文封装。"""
from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Any, Iterator

from sentinel_ops.settings import Settings

try:
    from langsmith.run_helpers import trace as _ls_trace
except Exception:  # pragma: no cover - defensive fallback if SDK absent
    _ls_trace = None

_TRUE_VALUES = {"1", "true", "yes", "on"}


def _in_pytest() -> bool:
    """判断当前是否运行在 pytest 单测环境中（默认屏蔽外发追踪上报）。"""
    return bool(os.environ.get("PYTEST_CURRENT_TEST"))


def is_langsmith_active(settings: Settings | None = None) -> bool:
    """仅当 LangSmith 追踪已显式启用且 API Key 非空时返回 True。"""
    if _in_pytest() and not os.environ.get("SENTINEL_LANGSMITH_ALLOW_IN_TESTS"):
        return False
    if settings is not None:
        return bool(settings.langsmith_tracing and settings.langsmith_api_key.get_secret_value().strip())
    flag = (os.environ.get("LANGSMITH_TRACING") or os.environ.get("LANGCHAIN_TRACING_V2") or "").strip().lower()
    api_key = (os.environ.get("LANGSMITH_API_KEY") or os.environ.get("LANGCHAIN_API_KEY") or "").strip()
    return flag in _TRUE_VALUES and bool(api_key)


def langsmith_status(settings: Settings | None = None) -> dict[str, Any]:
    """返回不含敏感密钥的 LangSmith 运行时状态，供 `/health` 与前端展示。"""
    if settings is not None:
        return {
            "enabled": bool(settings.langsmith_tracing and settings.langsmith_api_key.get_secret_value().strip()),
            "project": settings.langsmith_project,
        }
    return {
        "enabled": is_langsmith_active(),
        "project": os.environ.get("LANGSMITH_PROJECT") or "sentinel-ops",
    }


def configure_langsmith(settings: Settings) -> dict[str, Any]:
    """根据 Settings 同步更新进程级 LangSmith 环境变量。"""
    api_key = settings.langsmith_api_key.get_secret_value().strip()
    enabled = bool(settings.langsmith_tracing and api_key)
    if enabled and not _in_pytest():
        os.environ["LANGSMITH_TRACING"] = "true"
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGSMITH_API_KEY"] = api_key
        os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project
        os.environ["LANGSMITH_ENDPOINT"] = settings.langsmith_endpoint
    else:
        os.environ["LANGSMITH_TRACING"] = "false"
        os.environ["LANGCHAIN_TRACING_V2"] = "false"
        if settings.langsmith_project:
            os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project
    return {"enabled": enabled, "project": settings.langsmith_project}


class _NoopSpan:
    """LangSmith 追踪未启用时使用的零开销空 Span 占位实现。"""

    outputs: dict[str, Any] | None = None

    def add_outputs(self, outputs: dict[str, Any]) -> None:
        """空操作输出记录方法。"""
        return None


class _WrappedSpan:
    """对 LangSmith RunTree 的轻量适配器，提供容错的 `add_outputs` 接口。"""

    def __init__(self, run: Any):
        """绑定底层的 LangSmith Run 对象。"""
        self._run = run

    def add_outputs(self, outputs: dict[str, Any]) -> None:
        """安全写入当前 Span 的输出结果，异常时静默降级以免影响主流程。"""
        if self._run is None:
            return
        try:
            self._run.outputs = outputs
        except Exception:
            pass


@contextmanager
def langsmith_span(
    name: str,
    run_type: str = "chain",
    *,
    inputs: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
    tags: list[str] | None = None,
    project_name: str | None = None,
) -> Iterator[_NoopSpan | _WrappedSpan]:
    """若追踪已激活则开启嵌套 LangSmith Span，否则返回零开销 `_NoopSpan`。"""
    if _ls_trace is None or not is_langsmith_active():
        yield _NoopSpan()
        return
    with _ls_trace(
        name,
        run_type=run_type,  # type: ignore[arg-type]
        inputs=inputs,
        metadata=metadata,
        tags=tags,
        project_name=project_name,
    ) as run:
        yield _WrappedSpan(run)
