"""Read-only repository & runtime configuration MCP server (repo-config-mcp)."""
from __future__ import annotations

import subprocess

import httpx
from pydantic import BaseModel, ConfigDict, Field

from ..settings import Settings
from .protocol import MCPServer, MCPTool


class CommitsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=5, ge=1, le=20)


class EmptyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


def build_repo_config_mcp(settings: Settings) -> MCPServer:
    server = MCPServer("repo-config-mcp", read_only=True)
    target_base = settings.target_service_url.rstrip("/")

    def list_recent_commits(args: CommitsArgs) -> dict:
        proc = subprocess.run(
            ["git", "-C", str(settings.repo_root), "log", f"-n{args.limit}", "--pretty=format:%h|%an|%ai|%s"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode != 0:
            return {"commits": [], "note": "No git commit history yet in repository."}
        commits = []
        for line in proc.stdout.splitlines():
            parts = line.split("|", 3)
            if len(parts) == 4:
                commits.append({"sha": parts[0], "author": parts[1], "date": parts[2], "subject": parts[3]})
        return {"count": len(commits), "commits": commits}

    def inspect_runtime_config(_args: EmptyArgs) -> dict:
        with httpx.Client(timeout=5.0, trust_env=False) as client:
            health_resp = client.get(f"{target_base}/actuator/health")
            health_json = health_resp.json() if health_resp.status_code == 200 else {"status": "DOWN"}
            status_resp = client.get(
                f"{target_base}/chaos/status",
                headers={"X-Chaos-Token": settings.chaos_token.get_secret_value()},
            )
            status_resp.raise_for_status()
            raw_state = status_resp.json()

        return {
            "service": "order-service",
            "actuator_health": health_json.get("status"),
            "runtime_config": {
                "downstreamTimeoutMs": raw_state.get("downstreamTimeoutMs"),
                "defaultDownstreamTimeoutMs": 1500,
                "badConfigTimeoutActive": bool(raw_state.get("F08_badConfigTimeout")),
                "leakedHeapMiB": raw_state.get("F09_leakedMiB", 0),
                "activeFaultFlags": [
                    k
                    for k, v in raw_state.items()
                    if k.startswith("F")
                    and (v is True or (isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0))
                ],
            },
        }

    server.register_tool(
        MCPTool(
            name="list_recent_commits",
            description="List recent Git commits in the repository for change-correlation analysis.",
            args_model=CommitsArgs,
            handler=list_recent_commits,
        )
    )
    server.register_tool(
        MCPTool(
            name="inspect_runtime_config",
            description="Inspect live order-service runtime timeout config, heap pressure state, and Actuator health.",
            args_model=EmptyArgs,
            handler=inspect_runtime_config,
        )
    )
    return server
