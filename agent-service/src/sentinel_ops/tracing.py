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
    return bool(os.environ.get("PYTEST_CURRENT_TEST"))


def is_langsmith_active(settings: Settings | None = None) -> bool:
    """Return True only when LangSmith tracing is explicitly active and configured."""
    if _in_pytest() and not os.environ.get("SENTINEL_LANGSMITH_ALLOW_IN_TESTS"):
        return False
    if settings is not None:
        return bool(settings.langsmith_tracing and settings.langsmith_api_key.get_secret_value().strip())
    flag = (os.environ.get("LANGSMITH_TRACING") or os.environ.get("LANGCHAIN_TRACING_V2") or "").strip().lower()
    api_key = (os.environ.get("LANGSMITH_API_KEY") or os.environ.get("LANGCHAIN_API_KEY") or "").strip()
    return flag in _TRUE_VALUES and bool(api_key)


def langsmith_status(settings: Settings | None = None) -> dict[str, Any]:
    """Return non-secret LangSmith runtime status for /health and UI display."""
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
    """Synchronize LangSmith environment variables from Settings cleanly."""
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
    """Zero-overhead placeholder span when LangSmith tracing is disabled."""

    outputs: dict[str, Any] | None = None

    def add_outputs(self, outputs: dict[str, Any]) -> None:
        return None


class _WrappedSpan:
    """Adapter around LangSmith RunTree exposing a safe add_outputs helper."""

    def __init__(self, run: Any):
        self._run = run

    def add_outputs(self, outputs: dict[str, Any]) -> None:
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
    """Open a nested LangSmith trace span when active, else yield a zero-overhead noop."""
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
