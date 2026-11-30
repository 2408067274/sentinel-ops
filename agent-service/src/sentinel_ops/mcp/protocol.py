"""Shared JSON-RPC 2.0 MCP Server base with strict Pydantic schema validation."""
from __future__ import annotations

import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

PROTOCOL_VERSION = "2024-11-05"


class GuardedActionRejected(Exception):
    """Raised when a guarded write tool lacks valid human approval."""

    def __init__(self, reason: str = "APPROVAL_REQUIRED"):
        super().__init__(reason)
        self.reason = reason


@dataclass
class MCPTool:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[[BaseModel], dict[str, Any]]
    guarded_write: bool = False

    def definition(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.args_model.model_json_schema(),
            "annotations": {
                "readOnlyHint": not self.guarded_write,
                "destructiveHint": self.guarded_write,
            },
        }


@dataclass
class MCPResource:
    uri: str
    name: str
    description: str
    mime_type: str = "application/json"


def _ok(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _err(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


class MCPServer:
    """Stateless JSON-RPC 2.0 MCP Server."""

    def __init__(self, name: str, version: str = "0.1.0", *, read_only: bool = True):
        self.name = name
        self.version = version
        self.read_only = read_only
        self._tools: dict[str, MCPTool] = {}
        self._resources: list[MCPResource] = []
        self._resource_reader: Callable[[str], str | None] | None = None

    def register_tool(self, tool: MCPTool) -> None:
        self._tools[tool.name] = tool

    def register_resources(self, resources: list[MCPResource], reader: Callable[[str], str | None]) -> None:
        self._resources = resources
        self._resource_reader = reader

    def handle_request(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0" or not isinstance(payload.get("method"), str):
            return _err(payload.get("id") if isinstance(payload, dict) else None, -32600, "Invalid JSON-RPC request")

        req_id = payload.get("id")
        method = payload["method"]
        params = payload.get("params") or {}
        if not isinstance(params, dict):
            return _err(req_id, -32602, "Params must be an object")

        if method == "initialize":
            caps: dict[str, Any] = {"tools": {}}
            if self._resources:
                caps["resources"] = {}
            return _ok(
                req_id,
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "serverInfo": {"name": self.name, "version": self.version},
                    "capabilities": caps,
                },
            )
        if method == "ping":
            return _ok(req_id, {})
        if method == "tools/list":
            return _ok(req_id, {"tools": [t.definition() for t in self._tools.values()]})
        if method == "tools/call":
            return self._call_tool(req_id, params)
        if method == "resources/list":
            return _ok(
                req_id,
                {
                    "resources": [
                        {
                            "uri": r.uri,
                            "name": r.name,
                            "description": r.description,
                            "mimeType": r.mime_type,
                        }
                        for r in self._resources
                    ]
                },
            )
        if method == "resources/read":
            uri = params.get("uri")
            if not isinstance(uri, str) or self._resource_reader is None:
                return _err(req_id, -32602, "Unsupported resource URI")
            text = self._resource_reader(uri)
            if text is None:
                return _err(req_id, -32004, "Resource not found")
            return _ok(req_id, {"contents": [{"uri": uri, "mimeType": "application/json", "text": text}]})

        return _err(req_id, -32601, f"Method not found: {method}")

    def _call_tool(self, req_id: Any, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        raw_args = params.get("arguments") or {}
        if not isinstance(name, str) or not isinstance(raw_args, dict):
            return _err(req_id, -32602, "Invalid tool call parameters")
        tool = self._tools.get(name)
        if tool is None:
            return _err(req_id, -32601, f"Unknown tool: {name}")
        try:
            args = tool.args_model.model_validate(raw_args)
        except ValidationError:
            return _err(req_id, -32602, f"Tool arguments failed schema validation for {name}")
        try:
            result = tool.handler(args)
        except GuardedActionRejected as exc:
            return _err(req_id, -32003, exc.reason)
        except Exception as exc:
            return _ok(
                req_id,
                {
                    "content": [{"type": "text", "text": json.dumps({"error": str(exc)}, ensure_ascii=False)}],
                    "structuredContent": {"error": str(exc)},
                    "isError": True,
                },
            )
        return _ok(
            req_id,
            {
                "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                "structuredContent": result,
                "isError": False,
            },
        )

    def serve_stdio(self) -> None:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError:
                resp = _err(None, -32700, "Parse error")
            else:
                resp = self.handle_request(req)
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
