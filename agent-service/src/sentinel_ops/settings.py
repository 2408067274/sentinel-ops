"""SentinelOps Agent 服务与各 MCP Server 的全局运行时配置。"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """基于环境变量（前缀 `SENTINEL_`）与 `.env` 文件加载的运行配置模型。"""

    model_config = SettingsConfigDict(
        env_file=_REPO_ROOT / ".env",
        env_prefix="SENTINEL_",
        extra="ignore",
    )

    postgres_dsn: str = "postgresql://sentinel:sentinel_dev_pw@127.0.0.1:35432/sentinel_ops"
    redis_host: str = "127.0.0.1"
    redis_port: int = 36379
    prometheus_url: str = "http://127.0.0.1:39090"
    target_service_url: str = "http://127.0.0.1:38081"
    chaos_token: SecretStr = SecretStr("sentinel-chaos-local")

    log_file_path: Path = _REPO_ROOT / "logs" / "order-service.jsonl"
    repo_root: Path = _REPO_ROOT

    internal_token: SecretStr = SecretStr("sentinel-internal-local")
    approval_secret: SecretStr = SecretStr("sentinel-hitl-approval-local")

    embedding_base_url: str = ""
    embedding_model: str = "BAAI/bge-m3"
    embedding_api_key: SecretStr = SecretStr("")
    embedding_dim: int = Field(default=1024, ge=64, le=4096)

    reranker_url: str = ""
    reranker_model: str = "BAAI/bge-reranker-v2-m3"
    reranker_api_key: SecretStr = SecretStr("")

    model_base_url: str = "https://api.deepseek.com"
    model_backend: Literal["deepseek", "openai-compatible"] = "deepseek"
    model_name: str = "deepseek-chat"
    model_api_key: SecretStr = SecretStr("")
    model_timeout_seconds: float = Field(default=45.0, ge=2.0, le=180.0)
    model_max_concurrent: int = Field(default=6, ge=1, le=16)
    post_check_wait_seconds: float = Field(default=1.5, ge=0.0, le=15.0)
    auto_triage_enabled: bool = True
    auto_triage_poll_seconds: float = Field(default=5.0, ge=0.2, le=60.0)
    auto_triage_cooldown_seconds: float = Field(default=90.0, ge=1.0, le=600.0)
    pg_pool_min_size: int = Field(default=2, ge=1, le=16)
    pg_pool_max_size: int = Field(default=12, ge=2, le=64)
    worker_concurrency: int = Field(default=3, ge=1, le=16)
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr = SecretStr("")
    langsmith_project: str = "sentinel-ops"
    langsmith_endpoint: str = "https://api.smith.langchain.com"
