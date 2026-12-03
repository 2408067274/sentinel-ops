"""本地 GPU（RTX 4060）BGE-M3 向量化与 BGE-Reranker 重排 HTTP 服务（运行于 pytorch_gpu conda 环境）。

Usage (in conda pytorch_gpu env after installing sentence-transformers or FlagEmbedding):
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
from typing import Any, Literal

from fastapi import FastAPI
from pydantic import BaseModel, Field

BackendChoice = Literal["auto", "sentence_transformers", "flagembedding"]


class EmbeddingRequest(BaseModel):
    """OpenAI 兼容 `/v1/embeddings` 请求体模型。"""

    model: str = "BAAI/bge-m3"
    input: str | list[str]


class RerankRequest(BaseModel):
    """文档重排 `/v1/rerank` 请求体模型。"""

    model: str = "BAAI/bge-reranker-v2-m3"
    query: str
    documents: list[str]
    top_n: int = Field(default=5, ge=1, le=50)


def _resolve_backend(backend: BackendChoice) -> Literal["sentence_transformers", "flagembedding"]:
    """根据显式参数或环境可用性自动选择推理后端（优先 sentence_transformers）。"""
    if backend != "auto":
        return backend
    try:
        import sentence_transformers  # noqa: F401

        return "sentence_transformers"
    except ImportError:
        return "flagembedding"


def _load_sentence_transformers(embed_model_name: str, rerank_model_name: str, device: str, use_fp16: bool) -> tuple[Any, Any]:
    """加载 SentenceTransformer 向量模型与 CrossEncoder 重排模型，并兼容多版本 FP16 传参。"""
    import torch
    from sentence_transformers import CrossEncoder, SentenceTransformer

    st_kwargs: dict[str, Any] = {"device": device}
    if use_fp16:
        st_kwargs["model_kwargs"] = {"torch_dtype": torch.float16}
    try:
        embedder = SentenceTransformer(embed_model_name, **st_kwargs)
    except TypeError:
        embedder = SentenceTransformer(embed_model_name, device=device)

    # 不同版本的 sentence-transformers 对 torch_dtype 参数名支持不同，按兼容优先级依次回退
    ce_kwargs_list: list[dict[str, Any]] = []
    if use_fp16:
        ce_kwargs_list.append({"device": device, "model_kwargs": {"torch_dtype": torch.float16}})
        ce_kwargs_list.append({"device": device, "automodel_args": {"torch_dtype": torch.float16}})
    ce_kwargs_list.append({"device": device})

    reranker = None
    last_err: Exception | None = None
    for kwargs in ce_kwargs_list:
        try:
            reranker = CrossEncoder(rerank_model_name, **kwargs)
            break
        except TypeError as exc:
            last_err = exc
    if reranker is None:
        assert last_err is not None
        raise last_err
    return embedder, reranker


def create_bge_app(
    embed_model_name: str = "BAAI/bge-m3",
    rerank_model_name: str = "BAAI/bge-reranker-v2-m3",
    backend: BackendChoice = "auto",
) -> FastAPI:
    """创建 FastAPI 应用实例，并在 lifespan 启动阶段加载本地向量与重排模型。"""
    state: dict[str, Any] = {}

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        """检测 CUDA 可用性并初始化 FP16/FP32 模型至应用状态字典。"""
        import torch

        # 仅当 CUDA 可用时启用 FP16 推理以节省 4060 显存，CPU 环境回退 FP32
        use_fp16 = torch.cuda.is_available()
        device = "cuda" if use_fp16 else "cpu"
        resolved = _resolve_backend(backend)
        state["device"] = device
        state["backend"] = resolved
        state["embed_model"] = embed_model_name
        state["rerank_model"] = rerank_model_name

        if resolved == "sentence_transformers":
            embedder, reranker = _load_sentence_transformers(embed_model_name, rerank_model_name, device, use_fp16)
        else:
            from FlagEmbedding import BGEM3FlagModel, FlagReranker

            embedder = BGEM3FlagModel(embed_model_name, use_fp16=use_fp16, device=device)
            reranker = FlagReranker(rerank_model_name, use_fp16=use_fp16, device=device)

        state["embedder"] = embedder
        state["reranker"] = reranker
        yield

    app = FastAPI(title="SentinelOps Local BGE-M3 & Reranker Server", lifespan=lifespan)

    @app.get("/health")
    def health():
        """返回服务存活状态及当前推理设备、后端与模型标识。"""
        return {
            "status": "ok",
            "device": state.get("device", "unknown"),
            "backend": state.get("backend", "unknown"),
            "embed_model": state.get("embed_model", embed_model_name),
            "rerank_model": state.get("rerank_model", rerank_model_name),
        }

    @app.post("/v1/embeddings")
    def embeddings(req: EmbeddingRequest):
        """生成输入文本的归一化稠密向量，返回 OpenAI `/v1/embeddings` 兼容格式。"""
        texts = [req.input] if isinstance(req.input, str) else req.input
        if state.get("backend") == "sentence_transformers":
            out = state["embedder"].encode(texts, batch_size=16, normalize_embeddings=True)
        else:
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
        """计算查询与文档列表的 Sigmoid 归一化相关性得分并降序截取 top_n。"""
        if not req.documents:
            return {"model": req.model, "results": []}
        pairs = [[req.query, doc] for doc in req.documents]
        if state.get("backend") == "sentence_transformers":
            import torch

            raw_scores = state["reranker"].predict(pairs, activation_fct=torch.nn.Sigmoid())
            scores = [float(s) for s in (raw_scores.tolist() if hasattr(raw_scores, "tolist") else raw_scores)]
        else:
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
    parser.add_argument("--backend", choices=("auto", "sentence_transformers", "flagembedding"), default="auto")
    parser.add_argument("--embed-model", default=os.environ.get("BGE_EMBED_MODEL", "BAAI/bge-m3"))
    parser.add_argument("--rerank-model", default=os.environ.get("BGE_RERANK_MODEL", "BAAI/bge-reranker-v2-m3"))
    args = parser.parse_args()

    import uvicorn

    uvicorn.run(create_bge_app(args.embed_model, args.rerank_model, backend=args.backend), host=args.host, port=args.port)
