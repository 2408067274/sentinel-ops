"""Read-only Audited SRE Runbook Hybrid RAG MCP server (runbook-rag-mcp)."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ..runbook_rag import PgVectorRunbookStore, RetrievalMode
from .protocol import MCPResource, MCPServer, MCPTool


class SearchRunbooksArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=400)
    top_k: int = Field(default=3, ge=1, le=8)
    mode: RetrievalMode = "hybrid_rerank"
    category: str | None = Field(default=None, max_length=64)


class GetRunbookArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doc_id: str = Field(min_length=1, max_length=120, pattern=r"^[a-z0-9\-_]+$")


class EmptyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


def build_runbook_rag_mcp(store: PgVectorRunbookStore) -> MCPServer:
    server = MCPServer("runbook-rag-mcp", read_only=True)

    def search_runbooks(args: SearchRunbooksArgs) -> dict:
        return store.search(args.query, top_k=args.top_k, mode=args.mode, category=args.category).model_dump()

    def get_runbook(args: GetRunbookArgs) -> dict:
        doc = store.get_document(args.doc_id)
        if doc is None:
            raise ValueError(f"Runbook not found: {args.doc_id}")
        return doc.model_dump()

    def list_runbook_categories(_args: EmptyArgs) -> dict:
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
        if not uri.startswith("runbook://audited/"):
            return None
        doc_id = uri.removeprefix("runbook://audited/")
        doc = store.get_document(doc_id)
        return doc.model_dump_json() if doc else None

    server.register_resources(resources, read_resource)
    server.runbook_store = store  # type: ignore[attr-defined]
    return server
