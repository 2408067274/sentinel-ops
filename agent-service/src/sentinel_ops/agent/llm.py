"""Synchronous OpenAI-compatible & DeepSeek LLM Gateway with strict structured JSON & tool-calling."""
from __future__ import annotations

import threading
from collections.abc import Mapping
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from ..settings import Settings
from ..tracing import langsmith_span

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    def __init__(self, code: str, status: int = 502, detail: str | None = None):
        self.code = code
        self.status = status
        self.detail = detail or code
        super().__init__(f"{code}: {detail}" if detail and detail != code else code)


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 3 and lines[-1].strip().startswith("```"):
            text = "\n".join(lines[1:-1]).strip()
    if not (text.startswith("{") and text.endswith("}")):
        start = text.find("{")
        end = text.rfind("}")
        if 0 <= start < end:
            text = text[start : end + 1]
    return text


class LLMGateway:
    """Thread-safe OpenAI-compatible gateway supporting DeepSeek and local vLLM/Qwen."""

    def __init__(
        self,
        settings: Settings,
        client: httpx.Client | None = None,
        transport: httpx.BaseTransport | None = None,
    ):
        self.settings = settings
        self._owns_client = client is None
        self.client = client or httpx.Client(
            base_url=settings.model_base_url.rstrip("/") + "/",
            timeout=settings.model_timeout_seconds,
            follow_redirects=False,
            transport=transport,
            trust_env=False,
        )
        self._limiter = threading.Semaphore(settings.model_max_concurrent)

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def complete_json(
        self,
        system: str,
        user: str,
        schema: type[T],
        *,
        max_tokens: int = 1600,
        max_retries: int = 1,
    ) -> tuple[T, dict[str, Any]]:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        total_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        expected_fields = list(schema.model_fields.keys())

        with langsmith_span(
            f"llm.complete_json.{schema.__name__}",
            run_type="llm",
            inputs={"model": self.settings.model_name, "schema": schema.__name__, "messages": messages},
            metadata={"backend": self.settings.model_backend},
        ) as span:
            for attempt in range(max_retries + 1):
                payload: dict[str, Any] = {
                    "model": self.settings.model_name,
                    "temperature": 0,
                    "max_tokens": max_tokens,
                    "response_format": {"type": "json_object"},
                    "messages": messages,
                }
                choice, usage = self._request(payload)
                prompt_tokens = int(usage.get("prompt_tokens") or 0)
                completion_tokens = int(usage.get("completion_tokens") or 0)
                total_usage["prompt_tokens"] += prompt_tokens
                total_usage["completion_tokens"] += completion_tokens
                total_usage["total_tokens"] += int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))

                raw = choice.get("message", {}).get("content")
                if not isinstance(raw, str):
                    raise LLMError("INVALID_MODEL_OUTPUT")
                cleaned = _strip_json_fences(raw)
                try:
                    parsed = schema.model_validate_json(cleaned)
                    span.add_outputs({"parsed": parsed.model_dump(mode="json"), "usage": total_usage})
                    return parsed, total_usage
                except ValidationError as exc:
                    parts = []
                    for err in exc.errors()[:3]:
                        loc = ".".join(str(p) for p in err.get("loc", ())) or "<root>"
                        parts.append(f"{loc}: {err.get('msg', 'invalid')}")
                    short_summary = "; ".join(parts)[:300]
                    if attempt < max_retries:
                        messages.extend(
                            [
                                {"role": "assistant", "content": raw},
                                {
                                    "role": "user",
                                    "content": (
                                        "Your previous JSON output failed schema validation.\n"
                                        f"Errors: {short_summary}\n"
                                        f"Expected top-level JSON fields: {expected_fields}\n"
                                        "Return ONLY a single corrected JSON object matching the schema."
                                    ),
                                },
                            ]
                        )
                        continue
                    raise LLMError("INVALID_MODEL_SCHEMA", detail=short_summary) from exc
            raise LLMError("INVALID_MODEL_SCHEMA")

    def tool_turn(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        max_tokens: int = 1600,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        payload: dict[str, Any] = {
            "model": self.settings.model_name,
            "temperature": 0,
            "max_tokens": max_tokens,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
        }
        with langsmith_span(
            "llm.tool_turn",
            run_type="llm",
            inputs={"model": self.settings.model_name, "messages": messages, "tool_count": len(tools)},
            metadata={"backend": self.settings.model_backend},
        ) as span:
            choice, usage = self._request(payload)
            message = choice.get("message")
            if not isinstance(message, Mapping):
                raise LLMError("INVALID_MODEL_OUTPUT")
            tool_calls = message.get("tool_calls")
            if tool_calls:
                if not isinstance(tool_calls, list) or len(tool_calls) > 8:
                    raise LLMError("INVALID_TOOL_CALL")
                for call in tool_calls:
                    if (
                        not isinstance(call, Mapping)
                        or call.get("type") != "function"
                        or not isinstance(call.get("id"), str)
                        or not isinstance(call.get("function"), Mapping)
                        or not isinstance(call["function"].get("name"), str)
                        or not isinstance(call["function"].get("arguments"), str)
                    ):
                        raise LLMError("INVALID_TOOL_CALL")
                result_msg = {"role": "assistant", "content": message.get("content"), "tool_calls": tool_calls}
                span.add_outputs({"message": result_msg, "usage": usage})
                return result_msg, usage

            content = message.get("content")
            if not isinstance(content, str):
                raise LLMError("INVALID_MODEL_OUTPUT")
            result_msg = {"role": "assistant", "content": content}
            span.add_outputs({"message": result_msg, "usage": usage})
            return result_msg, usage

    def _request(self, payload: dict[str, Any]) -> tuple[Mapping[str, Any], dict[str, Any]]:
        if self.settings.model_backend == "deepseek":
            payload["thinking"] = {"type": "disabled"}

        api_key = self.settings.model_api_key.get_secret_value()
        if not api_key and self.client._transport.__class__.__name__ == "HTTPTransport":
            raise LLMError("MODEL_API_KEY_UNCONFIGURED", status=503)

        acquired = self._limiter.acquire(timeout=3.0)
        if not acquired:
            raise LLMError("MODEL_BUSY", status=503)
        try:
            resp = self.client.post(
                "chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {api_key or 'mock-key'}"},
            )
        except httpx.TimeoutException:
            raise LLMError("MODEL_TIMEOUT", status=504) from None
        except httpx.RequestError:
            raise LLMError("MODEL_UNAVAILABLE", status=502) from None
        finally:
            self._limiter.release()

        if resp.status_code == 429:
            raise LLMError("MODEL_RATE_LIMITED", status=503)
        if resp.status_code in (401, 403):
            raise LLMError("MODEL_AUTH_FAILED", status=502)
        if resp.status_code >= 400:
            raise LLMError("MODEL_UPSTREAM_ERROR", status=502)

        try:
            body = resp.json()
            choice = body["choices"][0]
            raw_usage = body.get("usage") or {}
            usage = {
                "prompt_tokens": int(raw_usage.get("prompt_tokens") or 0),
                "completion_tokens": int(raw_usage.get("completion_tokens") or 0),
            }
            return choice, usage
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMError("INVALID_MODEL_OUTPUT") from None
