"""Local RTX 4060 BGE-M3 + BGE-Reranker HTTP server (for pytorch_gpu conda env).

Usage (in conda pytorch_gpu env after installing FlagEmbedding / sentence-transformers):
    set HF_ENDPOINT=https://hf-mirror.com
    conda activate pytorch_gpu
    python agent-service/scripts/bge_model_server.py --port 38100

Exposes OpenAI-compatible:
    POST /v1/embeddings  (BAAI/bge-m3, 1024-dim normalized)
    POST /v1/rerank      (BAAI/bge-reranker-v2-m3)
"""
from __future__ import annotations

import argparse
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pydantic import BaseModel, Field


class EmbeddingRequest(BaseModel):
    model: str = "BAAI/bge-m3"
    input: str | list[str]


class RerankRequest(BaseModel):
    model: str = "BAAI/bge-reranker-v2-m3"
    query: str
    documents: list[str]
    top_n: int = Field(default=5, ge=1, le=50)


def create_bge_app(embed_model_name: str = "BAAI/bge-m3", rerank_model_name: str = "BAAI/bge-reranker-v2-m3") -> FastAPI:
    state: dict = {}

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        import torch
        from FlagEmbedding import BGEM3FlagModel, FlagReranker

        use_fp16 = torch.cuda.is_available()
        device = "cuda" if torch.cuda.is_available() else "cpu"
        state["device"] = device
        state["embedder"] = BGEM3FlagModel(embed_model_name, use_fp16=use_fp16, device=device)
        state["reranker"] = FlagReranker(rerank_model_name, use_fp16=use_fp16, device=device)
        yield

    app = FastAPI(title="SentinelOps Local BGE-M3 & Reranker Server", lifespan=lifespan)

    @app.get("/health")
    def health():
        return {"status": "ok", "device": state.get("device", "unknown")}

    @app.post("/v1/embeddings")
    def embeddings(req: EmbeddingRequest):
        texts = [req.input] if isinstance(req.input, str) else req.input
        out = state["embedder"].encode(texts, batch_size=16, max_length=2048)["dense_vecs"]
        return {
            "object": "list",
            "model": req.model,
            "data": [
                {"object": "embedding", "index": idx, "embedding": vec.tolist()}
                for idx, vec in enumerate(out)
            ],
        }

    @app.post("/v1/rerank")
    def rerank(req: RerankRequest):
        if not req.documents:
            return {"model": req.model, "results": []}
        pairs = [[req.query, doc] for doc in req.documents]
        scores = state["reranker"].compute_score(pairs, normalize=True)
        if isinstance(scores, (float, int)):
            scores = [float(scores)]
        ranked = sorted(enumerate(scores), key=lambda x: -float(x[1]))[: req.top_n]
        return {
            "model": req.model,
            "results": [{"index": idx, "relevance_score": float(score)} for idx, score in ranked],
        }

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=38100)
    parser.add_argument("--embed-model", default=os.environ.get("BGE_EMBED_MODEL", "BAAI/bge-m3"))
    parser.add_argument("--rerank-model", default=os.environ.get("BGE_RERANK_MODEL", "BAAI/bge-reranker-v2-m3"))
    args = parser.parse_args()

    import uvicorn

    uvicorn.run(create_bge_app(args.embed_model, args.rerank_model), host=args.host, port=args.port)
