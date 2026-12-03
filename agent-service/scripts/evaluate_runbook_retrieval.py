"""基于真实 PostgreSQL pgvector 的 Golden Dataset Runbook 检索基准评测脚本（Phase 2）。

对比 BM25、pgvector Dense、Hybrid RRF 与 Hybrid RRF + Reranker 四种检索模式在
agent-service/evaluations/runbook-retrieval-golden.jsonl 上的召回与排序指标。
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

from sentinel_ops.runbook_rag import (
    HttpReranker,
    OpenAICompatibleEmbedder,
    PgVectorRunbookStore,
    RetrievalMode,
)
from sentinel_ops.settings import Settings

MODES: tuple[RetrievalMode, ...] = ("bm25", "pgvector_dense", "hybrid_rrf", "hybrid_rerank")


def _percentile(values: list[float], p: float) -> float:
    """计算延迟样本列表的指定百分位数（如 P50/P95），保留 3 位小数。"""
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((p / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 3)


def _ndcg_at_k(ranked_ids: list[str], expected: set[str], k: int) -> float:
    """计算前 k 个检索结果的归一化折损累计增益（nDCG@k）。"""
    dcg = 0.0
    for rank, doc_id in enumerate(ranked_ids[:k], start=1):
        if doc_id in expected:
            dcg += 1.0 / math.log2(rank + 1)
    ideal_hits = min(len(expected), k)
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_hits + 1))
    return (dcg / idcg) if idcg > 0 else 0.0


def evaluate_mode(
    store: PgVectorRunbookStore,
    cases: list[dict],
    mode: RetrievalMode,
    *,
    candidate_pool: int = 12,
) -> dict:
    """在指定检索模式下遍历评测集，统计 Recall@1/3/5、MRR@5、nDCG@5、延迟分位数及分类明细。"""
    r1 = r3 = r5 = 0
    mrr_total = 0.0
    ndcg_total = 0.0
    latencies_ms: list[float] = []
    misses: list[dict] = []
    cat_stats: dict[str, dict[str, float]] = {}

    for case in cases:
        expected = set(case["expected_doc_ids"])
        cat = str(case.get("category") or "default")
        started = perf_counter()
        result = store.search(case["query"], top_k=5, mode=mode, candidate_pool=candidate_pool)
        latencies_ms.append((perf_counter() - started) * 1000.0)
        ranked_ids = [hit.doc_id for hit in result.hits]

        hit1 = 1 if any(doc_id in expected for doc_id in ranked_ids[:1]) else 0
        r1 += hit1
        if any(doc_id in expected for doc_id in ranked_ids[:3]):
            r3 += 1
        if any(doc_id in expected for doc_id in ranked_ids[:5]):
            r5 += 1

        rr = 0.0
        for rank, doc_id in enumerate(ranked_ids[:5], start=1):
            if doc_id in expected:
                rr = 1.0 / rank
                break
        ndcg = _ndcg_at_k(ranked_ids, expected, 5)
        mrr_total += rr
        ndcg_total += ndcg

        bucket = cat_stats.setdefault(cat, {"cases": 0.0, "r1": 0.0, "mrr": 0.0, "ndcg": 0.0})
        bucket["cases"] += 1.0
        bucket["r1"] += hit1
        bucket["mrr"] += rr
        bucket["ndcg"] += ndcg

        if not hit1:
            misses.append(
                {
                    "id": case["id"],
                    "category": cat,
                    "expected": sorted(expected),
                    "top3": ranked_ids[:3],
                }
            )

    by_category = {
        cat: {
            "cases": int(b["cases"]),
            "recall_at_1": round(b["r1"] / b["cases"], 4),
            "mrr_at_5": round(b["mrr"] / b["cases"], 4),
            "ndcg_at_5": round(b["ndcg"] / b["cases"], 4),
        }
        for cat, b in cat_stats.items()
    }

    total = len(cases) or 1
    return {
        "mode": mode,
        "cases": len(cases),
        "recall_at_1": round(r1 / total, 4),
        "recall_at_3": round(r3 / total, 4),
        "recall_at_5": round(r5 / total, 4),
        "mrr_at_5": round(mrr_total / total, 4),
        "ndcg_at_5": round(ndcg_total / total, 4),
        "latency_p50_ms": _percentile(latencies_ms, 50),
        "latency_p95_ms": _percentile(latencies_ms, 95),
        "by_category": by_category,
        "top1_misses": misses,
    }


def main() -> None:
    """加载语料与评测集、预热 pgvector 查询路径，输出四模式对比表及可选 JSON 报告。"""
    default_dataset = Path(__file__).resolve().parents[1] / "evaluations" / "runbook-retrieval-golden.jsonl"
    settings = Settings()

    parser = argparse.ArgumentParser(description="Evaluate Runbook Hybrid RAG against PostgreSQL pgvector.")
    parser.add_argument("--corpus", type=Path, default=None, help="Optional custom runbooks JSON corpus path.")
    parser.add_argument("--dataset", type=Path, default=default_dataset)
    parser.add_argument("--pg-table", default="runbook_chunks")
    parser.add_argument("--candidate-pool", type=int, default=12)
    parser.add_argument("--postgres-dsn", default=settings.postgres_dsn)
    parser.add_argument("--embedding-base-url", default=settings.embedding_base_url)
    parser.add_argument("--embedding-model", default=settings.embedding_model)
    parser.add_argument("--reranker-url", default=settings.reranker_url)
    parser.add_argument("--reranker-model", default=settings.reranker_model)
    parser.add_argument("--force-reindex", action="store_true")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    embedder = (
        OpenAICompatibleEmbedder(args.embedding_base_url, model=args.embedding_model)
        if args.embedding_base_url
        else None
    )
    reranker = HttpReranker(args.reranker_url, model=args.reranker_model) if args.reranker_url else None

    store = PgVectorRunbookStore.load_default(
        corpus_path=args.corpus,
        postgres_dsn=args.postgres_dsn or None,
        embedder=embedder,
        reranker=reranker,
        table_name=args.pg_table,
    )
    indexed_count = store.index_corpus(force=args.force_reindex)

    cases = [
        json.loads(line)
        for line in args.dataset.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    # 预先执行一次稠密检索以预热 pgvector 连接与查询计划，避免首条查询拉高 P50/P95
    store.search("warmup", top_k=1, mode="pgvector_dense")
    results = [evaluate_mode(store, cases, mode, candidate_pool=args.candidate_pool) for mode in MODES]

    report = {
        "evaluated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "corpus": str(args.corpus) if args.corpus else "builtin:knowledge/runbooks.json",
        "dataset": str(args.dataset),
        "pg_table": args.pg_table,
        "corpus_size": indexed_count,
        "query_count": len(cases),
        "vector_store": "pgvector" if args.postgres_dsn else "memory",
        "embedding_backend": store.embedder.backend_name,
        "reranker_backend": store.reranker.backend_name,
        "results": results,
    }

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"Vector store: {report['vector_store']} | Embedding: {report['embedding_backend']} | "
        f"Reranker: {report['reranker_backend']} | Indexed: {indexed_count}"
    )
    print(f"{'Mode':<16} {'R@1':>7} {'R@3':>7} {'R@5':>7} {'MRR@5':>7} {'nDCG@5':>7} {'P50ms':>8} {'P95ms':>8}")
    for row in results:
        print(
            f"{row['mode']:<16} {row['recall_at_1']:>7.4f} {row['recall_at_3']:>7.4f} "
            f"{row['recall_at_5']:>7.4f} {row['mrr_at_5']:>7.4f} {row['ndcg_at_5']:>7.4f} "
            f"{row['latency_p50_ms']:>8.3f} {row['latency_p95_ms']:>8.3f}"
        )


if __name__ == "__main__":
    main()
