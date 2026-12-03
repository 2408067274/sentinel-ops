"""只读 SRE 故障处置手册混合检索 MCP Server（runbook-rag-mcp）。"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ..runbook_rag import PgVectorRunbookStore, RetrievalMode
from .protocol import MCPResource, MCPServer, MCPTool


class SearchRunbooksArgs(BaseModel):
    """混合检索（BM25 + pgvector + RRF + Reranker）Runbook 的参数模型。"""

    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=400)
    top_k: int = Field(default=3, ge=1, le=8)
    mode: RetrievalMode = "hybrid_rerank"
    category: str | None = Field(default=None, max_length=64)


class GetRunbookArgs(BaseModel):
    """按 `doc_id` 精确获取单篇审计通过 Runbook 文档的参数模型。"""

    model_config = ConfigDict(extra="forbid")
    doc_id: str = Field(min_length=1, max_length=120, pattern=r"^[a-z0-9\-_]+$")


class EmptyArgs(BaseModel):
    """无入参工具的严格空参数模型（禁止额外字段）。"""

    model_config = ConfigDict(extra="forbid")


def build_runbook_rag_mcp(store: PgVectorRunbookStore) -> MCPServer:
    """构建并注册只读的 runbook-rag-mcp 工具与 `runbook://audited/` 资源读取器。"""
    server = MCPServer("runbook-rag-mcp", read_only=True)

    def search_runbooks(args: SearchRunbooksArgs) -> dict:
        """按指定检索模式（默认 hybrid_rerank）检索审计通过的 SRE Runbook 片段。"""
        return store.search(args.query, top_k=args.top_k, mode=args.mode, category=args.category).model_dump()

    def get_runbook(args: GetRunbookArgs) -> dict:
        """根据 `doc_id` 获取完整 Runbook 文档内容，不存在时抛出 ValueError。"""
        doc = store.get_document(args.doc_id)
        if doc is None:
            raise ValueError(f"Runbook not found: {args.doc_id}")
        return doc.model_dump()

    def list_runbook_categories(_args: EmptyArgs) -> dict:
        """汇总所有已入库 Runbook 的故障分类及文档数量。"""
        return {"categories": store.list_categories()}

    server.register_tool(
        MCPTool(
            name="search_runbooks",
            description="Hybrid search (BM25 + pgvector Dense + RRF + Reranker) over audited SRE incident runbooks.",
            args_model=SearchRunbooksArgs,
            handler=search_runbooks,
        )
    )
    server.register_tool(
        MCPTool(
            name="get_runbook",
            description="Fetch an audited SRE runbook document by doc_id.",
            args_model=GetRunbookArgs,
            handler=get_runbook,
        )
    )
    server.register_tool(
        MCPTool(
            name="list_runbook_categories",
            description="List audited runbook categories and document counts.",
            args_model=EmptyArgs,
            handler=list_runbook_categories,
        )
    )

    resources = [
        MCPResource(
            uri=f"runbook://audited/{doc.doc_id}",
            name=doc.title,
            description=f"[{doc.category}] {doc.doc_id}",
        )
        for doc in store.documents
    ]

    def read_resource(uri: str) -> str | None:
        """解析 `runbook://audited/<doc_id>` URI 并返回对应 Runbook 的 JSON 文本。"""
        if not uri.startswith("runbook://audited/"):
            return None
        doc_id = uri.removeprefix("runbook://audited/")
        doc = store.get_document(doc_id)
        return doc.model_dump_json() if doc else None

    server.register_resources(resources, read_resource)
    # 挂载 store 引用供内部测试或评估脚本复用同一索引实例
    server.runbook_store = store  # type: ignore[attr-defined]
    return server
