"""遵循最小权限原则的 MCP 工具桥接器，按调查员角色隔离暴露只读 MCP 工具。"""
from __future__ import annotations

from time import perf_counter
from typing import Any
from uuid import uuid4

from ..mcp.protocol import MCPServer
from ..tracing import langsmith_span
from .models import InvestigatorRole

INVESTIGATOR_SERVER_SCOPES: dict[InvestigatorRole, tuple[str, ...]] = {
    "observability": ("metrics-mcp", "logs-mcp"),
    "infra_data": ("datastore-mcp", "repo-config-mcp"),
    "runbook_rag": ("runbook-rag-mcp",),
}


class MCPBridge:
    """将 LangGraph 节点桥接到基于 JSON-RPC 2.0 的 MCP Server，并强制执行角色作用域隔离。"""

    def __init__(self, registry: dict[str, MCPServer]):
        """绑定已注册的 MCP Server 实例映射表。"""
        self.registry = registry

    def list_openai_tools(self, role: InvestigatorRole) -> tuple[list[dict[str, Any]], dict[str, tuple[str, str]]]:
        """根据调查员角色导出 OpenAI Function Calling 工具定义与函数名反查表。"""
        allowed_servers = INVESTIGATOR_SERVER_SCOPES[role]
        openai_tools: list[dict[str, Any]] = []
        fn_map: dict[str, tuple[str, str]] = {}

        for server_name in allowed_servers:
            server = self.registry[server_name]
            resp = server.handle_request({"jsonrpc": "2.0", "id": f"list-{server_name}", "method": "tools/list", "params": {}})
            tools = resp.get("result", {}).get("tools", [])
            server_prefix = server_name.replace("-", "_")
            for tool in tools:
                tool_name = tool["name"]
                fn_name = f"{server_prefix}__{tool_name}"
                fn_map[fn_name] = (server_name, tool_name)
                openai_tools.append(
                    {
                        "type": "function",
                        "function": {
                            "name": fn_name,
                            "description": f"[{server_name}] {tool['description']}",
                            "parameters": tool["inputSchema"],
                        },
                    }
                )
        return openai_tools, fn_map

    def call_tool(self, server_name: str, tool_name: str, arguments: dict[str, Any]) -> tuple[bool, dict[str, Any], int]:
        """调用指定 MCP Server 工具并记录 LangSmith Tool Span，返回 `(是否成功, 结构化结果, 耗时毫秒)`。"""
        with langsmith_span(
            f"mcp.{server_name}.{tool_name}",
            run_type="tool",
            inputs={"server": server_name, "tool": tool_name, "arguments": arguments},
            metadata={"server": server_name, "tool": tool_name},
        ) as span:
            server = self.registry.get(server_name)
            if server is None:
                err_payload = {"error": f"UNKNOWN_MCP_SERVER:{server_name}"}
                span.add_outputs({"ok": False, "elapsed_ms": 0, "result": err_payload})
                return False, err_payload, 0
            started = perf_counter()
            resp = server.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": str(uuid4()),
                    "method": "tools/call",
                    "params": {"name": tool_name, "arguments": arguments},
                }
            )
            elapsed_ms = round((perf_counter() - started) * 1000)
            if "error" in resp:
                err_payload = {"jsonrpc_error": resp["error"]}
                span.add_outputs({"ok": False, "elapsed_ms": elapsed_ms, "result": err_payload})
                return False, err_payload, elapsed_ms
            result = resp.get("result", {})
            is_err = bool(result.get("isError", False))
            structured = result.get("structuredContent")
            if structured is None:
                structured = {"content": result.get("content", [])}
            ok = not is_err
            span.add_outputs({"ok": ok, "elapsed_ms": elapsed_ms, "result": structured})
            return ok, structured, elapsed_ms
