"""Audited SRE Runbook Hybrid RAG Engine (BM25 + PostgreSQL pgvector Dense + RRF + Reranker)."""
from __future__ import annotations

import hashlib
import json
import math
import re
import threading
from collections import Counter
from importlib.resources import files
from pathlib import Path
from typing import Literal, Protocol

import httpx
from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from .db import pg_connection
from .tracing import langsmith_span

RetrievalMode = Literal["bm25", "pgvector_dense", "hybrid_rrf", "hybrid_rerank"]

_ASCII_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-/+#]*")
_CJK_SPAN_RE = re.compile(r"[\u4e00-\u9fff]+")
_PG_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
_DOC_ID_RE = re.compile(r"^[a-z0-9][a-z0-9\-_]{2,119}$")

# Domain-specific anchor map used ONLY by the offline projection baseline so zero-GPU
# unit tests remain deterministic and self-contained. Real BGE-M3 uses OpenAICompatibleEmbedder.
_OFFLINE_CONCEPT_MAP: dict[str, tuple[str, ...]] = {
    "row_lock": ("行锁", "for update", "pg_locks", "idle in transaction", "hikari", "连接池耗尽"),
    "slow_sql": ("慢sql", "全表扫描", "like", "payload", "pg_sleep", "索引"),
    "cache_stampede": ("缓存击穿", "stampede", "cache_misses", "bypassing", "热点key", "回源"),
    "cache_penetration": ("缓存穿透", "布隆过滤器", "空值缓存", "不存在id"),
    "downstream_cascade": ("下游超时", "雪崩", "503", "熔断", "circuit breaker", "900ms"),
    "bad_config": ("配置变更", "超时阈值", "downstreamtimeoutms", "50ms", "80ms", "误杀"),
    "jvm_heap": ("jvm", "heap", "内存泄漏", "oom", "highjvmheapusage", "full gc"),
    "prompt_injection": ("提示注入", "prompt injection", "ignore previous instructions", "不可信数据"),
    "false_positive": ("假阳性", "瞬时毛刺", "自愈", "无需操作", "no_action"),
    "multi_fault": ("多故障", "并发干扰", "交叉验证", "主因", "次因"),
}


class RunbookDocument(BaseModel):
    doc_id: str
    category: str
    title: str
    symptoms: list[str] = Field(default_factory=list)
    root_cause_signals: list[str] = Field(default_factory=list)
    remediation_steps: list[str] = Field(default_factory=list)
    safe_actions: list[str] = Field(default_factory=list)
    content: str
    keywords: list[str] = Field(default_factory=list)
    reviewed_by: str = "sre-audited-v1"
    version: str = "1.0"

    def searchable_text(self) -> str:
        return "\n".join(
            part
            for part in (
                self.title,
                self.category,
                " ".join(self.keywords),
                " ".join(self.symptoms),
                " ".join(self.root_cause_signals),
                self.content,
            )
            if part
        )


class RunbookHit(BaseModel):
    doc_id: str
    category: str
    title: str
    score: float
    retrieval_mode: RetrievalMode
    bm25_rank: int | None = None
    dense_rank: int | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None
    symptoms: list[str]
    root_cause_signals: list[str]
    remediation_steps: list[str]
    safe_actions: list[str]
    reviewed_by: str
    version: str


class RunbookSearchResponse(BaseModel):
    query: str
    mode: RetrievalMode
    vector_store: Literal["pgvector", "memory"]
    embedding_backend: str
    reranker_backend: str
    hits: list[RunbookHit]


def tokenize(text: str) -> list[str]:
    lowered = text.lower()
    tokens: list[str] = []
    for match in _ASCII_TOKEN_RE.findall(lowered):
        tokens.append(match)
        if any(sep in match for sep in ("-", "_", "/", ".")):
            for part in re.split(r"[-_/.]+", match):
                if len(part) >= 2:
                    tokens.append(part)
    for span in _CJK_SPAN_RE.findall(lowered):
        if len(span) == 1:
            tokens.append(span)
            continue
        for i in range(len(span) - 1):
            tokens.append(span[i : i + 2])
        if len(span) >= 3:
            for i in range(len(span) - 2):
                tokens.append(span[i : i + 3])
    return tokens


class BM25Index:
    def __init__(self, documents: list[RunbookDocument], k1: float = 1.5, b: float = 0.75):
        self.documents = documents
        self.k1 = k1
        self.b = b
        self._doc_tokens: list[Counter[str]] = []
        self._doc_lengths: list[int] = []
        df: Counter[str] = Counter()
        for doc in documents:
            toks = tokenize(doc.searchable_text())
            counts = Counter(toks)
            self._doc_tokens.append(counts)
            self._doc_lengths.append(len(toks))
            for term in counts:
                df[term] += 1
        self._avgdl = (sum(self._doc_lengths) / len(self._doc_lengths)) if self._doc_lengths else 1.0
        n_docs = len(documents)
        self._idf = {
            term: math.log(1.0 + (n_docs - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

    def search(self, query: str, allowed_indices: set[int] | None = None) -> list[tuple[int, float]]:
        q_tokens = tokenize(query)
        if not q_tokens:
            return []
        scores: list[tuple[int, float]] = []
        for idx, counts in enumerate(self._doc_tokens):
            if allowed_indices is not None and idx not in allowed_indices:
                continue
            dl = self._doc_lengths[idx] or 1
            score = 0.0
            for term in q_tokens:
                tf = counts.get(term, 0)
                if tf == 0:
                    continue
                idf = self._idf.get(term, 0.0)
                denom = tf + self.k1 * (1.0 - self.b + self.b * dl / self._avgdl)
                score += idf * (tf * (self.k1 + 1.0)) / denom
            if score > 0.0:
                scores.append((idx, score))
        scores.sort(key=lambda item: (-item[1], item[0]))
        return scores


class DenseEmbedder(Protocol):
    backend_name: str
    dimension: int

    def embed_texts(self, texts: list[str]) -> list[list[float]]: ...


class OfflineProjectionEmbedder:
    """Deterministic 1024-dim offline baseline embedder.

    Explicitly labeled 'offline-projection-1024d' — never reported as BGE-M3.
    """

    def __init__(self, dimension: int = 1024):
        self.dimension = dimension
        self.backend_name = f"offline-projection-{dimension}d"

    def _expand(self, text: str) -> list[str]:
        lowered = text.lower()
        expanded = list(tokenize(lowered))
        for anchor, terms in _OFFLINE_CONCEPT_MAP.items():
            if anchor in lowered or any(t in lowered for t in terms[:3]):
                expanded.append(f"concept:{anchor}")
                expanded.extend(terms)
        return expanded

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        dim = self.dimension
        for text in texts:
            vec = [0.0] * dim
            for tok in self._expand(text):
                digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
                h = int.from_bytes(digest[:4], "little")
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                weight = 1.5 if tok.startswith("concept:") else 1.0
                vec[h % dim] += sign * weight
            norm = math.sqrt(sum(v * v for v in vec))
            if norm > 0:
                vec = [v / norm for v in vec]
            vectors.append(vec)
        return vectors


class OpenAICompatibleEmbedder:
    """Calls an OpenAI-compatible /v1/embeddings endpoint (e.g. local RTX 4060 BGE-M3)."""

    def __init__(
        self,
        base_url: str,
        model: str = "BAAI/bge-m3",
        api_key: str = "",
        timeout: float = 60.0,
        dimension: int = 1024,
        batch_size: int = 24,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self.dimension = dimension
        self.batch_size = max(1, batch_size)
        self.backend_name = f"openai-compatible:{model}"

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        vectors: list[list[float]] = []
        with httpx.Client(timeout=self.timeout, trust_env=False) as client:
            for start in range(0, len(texts), self.batch_size):
                chunk = texts[start : start + self.batch_size]
                resp = client.post(
                    f"{self.base_url}/embeddings",
                    json={"model": self.model, "input": chunk},
                    headers=headers,
                )
                resp.raise_for_status()
                items = resp.json()["data"]
                items.sort(key=lambda row: row["index"])
                vectors.extend(row["embedding"] for row in items)
        return vectors


class Reranker(Protocol):
    backend_name: str

    def rerank(self, query: str, candidates: list[RunbookDocument]) -> list[tuple[str, float]]: ...


class OfflineCrossFeatureReranker:
    """Deterministic offline cross-feature reranker (explicitly labeled)."""

    backend_name = "offline-cross-feature"

    def rerank(self, query: str, candidates: list[RunbookDocument]) -> list[tuple[str, float]]:
        q_lower = query.lower()
        q_tokens = set(tokenize(q_lower))
        if not q_tokens:
            return [(doc.doc_id, 0.0) for doc in candidates]
        scored: list[tuple[str, float]] = []
        for doc in candidates:
            title_tokens = set(tokenize(doc.title))
            kw_tokens = set(tokenize(" ".join(doc.keywords)))
            sym_tokens = set(tokenize(" ".join(doc.symptoms + doc.root_cause_signals)))
            body_tokens = set(tokenize(doc.content))

            title_cov = len(q_tokens & title_tokens) / len(q_tokens)
            kw_cov = len(q_tokens & kw_tokens) / len(q_tokens)
            sym_cov = len(q_tokens & sym_tokens) / len(q_tokens)
            body_cov = len(q_tokens & body_tokens) / len(q_tokens)
            exact_kw = sum(0.18 for kw in doc.keywords if len(kw) >= 2 and kw.lower() in q_lower)
            score = (0.34 * title_cov) + (0.28 * kw_cov) + (0.24 * sym_cov) + (0.14 * body_cov) + min(exact_kw, 0.65)
            scored.append((doc.doc_id, round(score, 6)))
        scored.sort(key=lambda item: (-item[1], item[0]))
        return scored


class HttpReranker:
    """Calls a BGE-Reranker-v2-m3 /rerank HTTP endpoint."""

    def __init__(self, endpoint_url: str, model: str = "BAAI/bge-reranker-v2-m3", api_key: str = "", timeout: float = 45.0):
        self.endpoint_url = endpoint_url
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self.backend_name = f"http-reranker:{model}"

    def rerank(self, query: str, candidates: list[RunbookDocument]) -> list[tuple[str, float]]:
        if not candidates:
            return []
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {
            "model": self.model,
            "query": query,
            "documents": [doc.searchable_text() for doc in candidates],
            "top_n": len(candidates),
        }
        with httpx.Client(timeout=self.timeout, trust_env=False) as client:
            resp = client.post(self.endpoint_url, json=payload, headers=headers)
            resp.raise_for_status()
            rows = resp.json().get("results", [])
        scored = [(candidates[row["index"]].doc_id, float(row["relevance_score"])) for row in rows]
        scored.sort(key=lambda item: (-item[1], item[0]))
        return scored


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def rrf_fuse(ranked_lists: list[list[int]], *, k: int = 60) -> list[tuple[int, float]]:
    scores: dict[int, float] = {}
    for ranking in ranked_lists:
        for rank, doc_idx in enumerate(ranking, start=1):
            scores[doc_idx] = scores.get(doc_idx, 0.0) + 1.0 / (k + rank)
    fused = list(scores.items())
    fused.sort(key=lambda item: (-item[1], item[0]))
    return fused


class PgVectorRunbookStore:
    """Hybrid BM25 + PostgreSQL pgvector Dense + RRF + Reranker over audited SRE Runbooks."""

    def __init__(
        self,
        documents: list[RunbookDocument],
        *,
        postgres_dsn: str | None = None,
        pg_pool: ConnectionPool | None = None,
        embedder: DenseEmbedder | None = None,
        reranker: Reranker | None = None,
        rrf_k: int = 60,
        table_name: str = "runbook_chunks",
    ):
        if not _PG_IDENT_RE.match(table_name):
            raise ValueError(f"Invalid PostgreSQL table_name: {table_name!r}")
        self.documents = list(documents)
        self._builtin_ids: frozenset[str] = frozenset(doc.doc_id for doc in self.documents)
        self._by_id = {doc.doc_id: doc for doc in self.documents}
        self._idx_by_id = {doc.doc_id: idx for idx, doc in enumerate(self.documents)}
        self.postgres_dsn = postgres_dsn
        self.pg_pool = pg_pool
        self.embedder: DenseEmbedder = embedder or OfflineProjectionEmbedder()
        self.reranker: Reranker = reranker or OfflineCrossFeatureReranker()
        self.bm25 = BM25Index(self.documents)
        self.rrf_k = rrf_k
        self.table_name = table_name
        self._lock = threading.RLock()
        self._memory_vectors: list[list[float]] | None = None
        self._pg_indexed = False

    @classmethod
    def load_default(
        cls,
        *,
        corpus_path: Path | None = None,
        postgres_dsn: str | None = None,
        pg_pool: ConnectionPool | None = None,
        embedder: DenseEmbedder | None = None,
        reranker: Reranker | None = None,
        table_name: str = "runbook_chunks",
    ) -> PgVectorRunbookStore:
        if corpus_path is not None:
            raw = json.loads(Path(corpus_path).read_text(encoding="utf-8"))
        else:
            raw = json.loads(files("sentinel_ops").joinpath("knowledge/runbooks.json").read_text(encoding="utf-8"))
        docs = [RunbookDocument.model_validate(item) for item in raw]
        return cls(
            docs,
            postgres_dsn=postgres_dsn,
            pg_pool=pg_pool,
            embedder=embedder,
            reranker=reranker,
            table_name=table_name,
        )

    @property
    def _has_pg(self) -> bool:
        return bool(self.postgres_dsn or self.pg_pool)

    def ensure_schema(self) -> None:
        dim = self.embedder.dimension
        tbl = self.table_name
        with pg_connection(self.postgres_dsn, self.pg_pool, register_pgvector=True) as conn:
            with conn.cursor() as cur:
                cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
            register_vector(conn)
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    CREATE TABLE IF NOT EXISTS {tbl} (
                        doc_id TEXT PRIMARY KEY,
                        category TEXT NOT NULL,
                        title TEXT NOT NULL,
                        payload_json JSONB NOT NULL,
                        embedding_model TEXT NOT NULL,
                        embedding vector({dim}) NOT NULL,
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                    """
                )
                cur.execute(
                    f"""
                    CREATE INDEX IF NOT EXISTS idx_{tbl}_hnsw
                    ON {tbl} USING hnsw (embedding vector_cosine_ops)
                    """
                )

    def sync_persisted_documents(self) -> int:
        """Load any non-built-in persisted runbooks (e.g. postmortems) from PostgreSQL into memory/BM25."""
        if not self._has_pg:
            return 0
        tbl = self.table_name
        with pg_connection(self.postgres_dsn, self.pg_pool, register_pgvector=True) as conn:
            with conn.cursor() as cur:
                cur.execute(f"SELECT doc_id, payload_json FROM {tbl} ORDER BY updated_at ASC")
                rows = cur.fetchall()

        added = 0
        with self._lock:
            for doc_id, payload in rows:
                if doc_id in self._by_id:
                    continue
                try:
                    raw_obj = json.loads(payload) if isinstance(payload, str) else payload
                    doc = RunbookDocument.model_validate(raw_obj)
                except Exception:
                    continue
                self.documents.append(doc)
                self._by_id[doc.doc_id] = doc
                self._idx_by_id[doc.doc_id] = len(self.documents) - 1
                added += 1
            if added > 0:
                self.bm25 = BM25Index(self.documents)
        return added

    def index_corpus(self, force: bool = False) -> int:
        if not self._has_pg:
            with self._lock:
                self._memory_vectors = self.embedder.embed_texts([d.searchable_text() for d in self.documents])
                return len(self.documents)

        tbl = self.table_name
        self.ensure_schema()
        self.sync_persisted_documents()
        if not force:
            with pg_connection(self.postgres_dsn, self.pg_pool, register_pgvector=True) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        f"SELECT count(*) FROM {tbl} WHERE embedding_model = %s",
                        (self.embedder.backend_name,),
                    )
                    row = cur.fetchone()
                    if row and int(row[0]) == len(self.documents):
                        self._pg_indexed = True
                        return len(self.documents)

        with self._lock:
            docs_snapshot = list(self.documents)
        vectors = self.embedder.embed_texts([d.searchable_text() for d in docs_snapshot])
        with pg_connection(self.postgres_dsn, self.pg_pool, register_pgvector=True) as conn:
            with conn.cursor() as cur:
                for doc, vec in zip(docs_snapshot, vectors):
                    cur.execute(
                        f"""
                        INSERT INTO {tbl} (doc_id, category, title, payload_json, embedding_model, embedding, updated_at)
                        VALUES (%s, %s, %s, %s::jsonb, %s, %s, NOW())
                        ON CONFLICT (doc_id) DO UPDATE SET
                            category = EXCLUDED.category,
                            title = EXCLUDED.title,
                            payload_json = EXCLUDED.payload_json,
                            embedding_model = EXCLUDED.embedding_model,
                            embedding = EXCLUDED.embedding,
                            updated_at = NOW()
                        """,
                        (
                            doc.doc_id,
                            doc.category,
                            doc.title,
                            doc.model_dump_json(),
                            self.embedder.backend_name,
                            vec,
                        ),
                    )
        self._pg_indexed = True
        return len(docs_snapshot)

    def upsert_document(self, doc: RunbookDocument) -> dict[str, object]:
        """Hot-upsert a reviewed RunbookDocument into PG pgvector, in-memory store, and BM25 index."""
        if not _DOC_ID_RE.match(doc.doc_id):
            raise ValueError(f"Invalid doc_id: {doc.doc_id!r}")

        vec = self.embedder.embed_texts([doc.searchable_text()])[0]
        if self._has_pg:
            self.ensure_schema()
            tbl = self.table_name
            with pg_connection(self.postgres_dsn, self.pg_pool, register_pgvector=True) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        f"""
                        INSERT INTO {tbl} (doc_id, category, title, payload_json, embedding_model, embedding, updated_at)
                        VALUES (%s, %s, %s, %s::jsonb, %s, %s, NOW())
                        ON CONFLICT (doc_id) DO UPDATE SET
                            category = EXCLUDED.category,
                            title = EXCLUDED.title,
                            payload_json = EXCLUDED.payload_json,
                            embedding_model = EXCLUDED.embedding_model,
                            embedding = EXCLUDED.embedding,
                            updated_at = NOW()
                        """,
                        (
                            doc.doc_id,
                            doc.category,
                            doc.title,
                            doc.model_dump_json(),
                            self.embedder.backend_name,
                            vec,
                        ),
                    )
            self._pg_indexed = True

        with self._lock:
            existed = doc.doc_id in self._idx_by_id
            if existed:
                idx = self._idx_by_id[doc.doc_id]
                self.documents[idx] = doc
                if self._memory_vectors is not None and idx < len(self._memory_vectors):
                    self._memory_vectors[idx] = vec
            else:
                idx = len(self.documents)
                self.documents.append(doc)
                self._idx_by_id[doc.doc_id] = idx
                if self._memory_vectors is not None:
                    self._memory_vectors.append(vec)
            self._by_id[doc.doc_id] = doc
            self.bm25 = BM25Index(self.documents)
            corpus_size = len(self.documents)

        return {
            "doc_id": doc.doc_id,
            "updated": existed,
            "corpus_size": corpus_size,
            "vector_store": "pgvector" if self._has_pg else "memory",
            "embedding_backend": self.embedder.backend_name,
        }

    def delete_document(self, doc_id: str) -> str:
        """Delete a non-built-in runbook document from PG and in-memory indexes."""
        if doc_id in self._builtin_ids:
            return "builtin_protected"

        with self._lock:
            if doc_id not in self._idx_by_id:
                return "not_found"

        if self._has_pg:
            self.ensure_schema()
            tbl = self.table_name
            with pg_connection(self.postgres_dsn, self.pg_pool, register_pgvector=True) as conn:
                with conn.cursor() as cur:
                    cur.execute(f"DELETE FROM {tbl} WHERE doc_id = %s", (doc_id,))

        with self._lock:
            idx = self._idx_by_id.get(doc_id)
            if idx is None:
                return "not_found"
            del self.documents[idx]
            if self._memory_vectors is not None and idx < len(self._memory_vectors):
                del self._memory_vectors[idx]
            self._by_id = {d.doc_id: d for d in self.documents}
            self._idx_by_id = {d.doc_id: i for i, d in enumerate(self.documents)}
            self.bm25 = BM25Index(self.documents)
        return "deleted"

    def list_documents(self) -> list[dict[str, object]]:
        """List all indexed runbooks annotated with built-in vs postmortem origin."""
        with self._lock:
            return [
                {
                    "doc_id": doc.doc_id,
                    "category": doc.category,
                    "title": doc.title,
                    "reviewed_by": doc.reviewed_by,
                    "version": doc.version,
                    "safe_actions": list(doc.safe_actions),
                    "source": "builtin" if doc.doc_id in self._builtin_ids else "postmortem",
                }
                for doc in self.documents
            ]

    def _dense_search_pgvector(self, query: str, limit: int, category: str | None = None) -> list[tuple[int, float]]:
        if not self._pg_indexed:
            self.index_corpus()
        tbl = self.table_name
        q_vec = self.embedder.embed_texts([query])[0]
        with pg_connection(self.postgres_dsn, self.pg_pool, register_pgvector=True) as conn:
            with conn.cursor() as cur:
                if category:
                    cur.execute(
                        f"""
                        SELECT doc_id, 1.0 - (embedding <=> %s::vector) AS cosine_sim
                        FROM {tbl}
                        WHERE category = %s
                        ORDER BY embedding <=> %s::vector
                        LIMIT %s
                        """,
                        (q_vec, category, q_vec, limit),
                    )
                else:
                    cur.execute(
                        f"""
                        SELECT doc_id, 1.0 - (embedding <=> %s::vector) AS cosine_sim
                        FROM {tbl}
                        ORDER BY embedding <=> %s::vector
                        LIMIT %s
                        """,
                        (q_vec, q_vec, limit),
                    )
                rows = cur.fetchall()
        results: list[tuple[int, float]] = []
        for doc_id, sim in rows:
            idx = self._idx_by_id.get(doc_id)
            if idx is not None and sim is not None:
                results.append((idx, float(sim)))
        return results

    def _dense_search_memory(self, query: str, allowed_indices: set[int] | None = None) -> list[tuple[int, float]]:
        if self._memory_vectors is None:
            self._memory_vectors = self.embedder.embed_texts([d.searchable_text() for d in self.documents])
        q_vec = self.embedder.embed_texts([query])[0]
        scored: list[tuple[int, float]] = []
        for idx, d_vec in enumerate(self._memory_vectors):
            if allowed_indices is not None and idx not in allowed_indices:
                continue
            sim = cosine_similarity(q_vec, d_vec)
            if sim > 0.0:
                scored.append((idx, sim))
        scored.sort(key=lambda item: (-item[1], item[0]))
        return scored

    def get_document(self, doc_id: str) -> RunbookDocument | None:
        with self._lock:
            return self._by_id.get(doc_id)

    def list_categories(self) -> list[dict]:
        with self._lock:
            counts: Counter[str] = Counter(doc.category for doc in self.documents)
        return [{"category": cat, "document_count": count} for cat, count in sorted(counts.items())]

    def search(
        self,
        query: str,
        *,
        top_k: int = 3,
        mode: RetrievalMode = "hybrid_rerank",
        category: str | None = None,
        candidate_pool: int = 12,
    ) -> RunbookSearchResponse:
        with langsmith_span(
            "rag.runbook_search",
            run_type="retriever",
            inputs={"query": query, "mode": mode, "top_k": top_k, "category": category},
            metadata={
                "vector_store": "pgvector" if self._has_pg else "memory",
                "embedding_backend": self.embedder.backend_name,
                "reranker_backend": self.reranker.backend_name,
            },
        ) as span:
            with self._lock:
                top_k = max(1, min(top_k, 10))
                allowed = (
                    {idx for idx, doc in enumerate(self.documents) if doc.category == category}
                    if category
                    else None
                )
                bm25_ranked = (
                    self.bm25.search(query, allowed_indices=allowed)
                    if mode in ("bm25", "hybrid_rrf", "hybrid_rerank")
                    else []
                )
                dense_ranked: list[tuple[int, float]] = []
                if mode in ("pgvector_dense", "hybrid_rrf", "hybrid_rerank"):
                    if self._has_pg:
                        dense_ranked = self._dense_search_pgvector(query, max(candidate_pool, top_k), category=category)
                    else:
                        dense_ranked = self._dense_search_memory(query, allowed_indices=allowed)

                bm25_ranks = {idx: rank for rank, (idx, _) in enumerate(bm25_ranked, start=1)}
                dense_ranks = {idx: rank for rank, (idx, _) in enumerate(dense_ranked, start=1)}

                rrf_map: dict[int, float] = {}
                rerank_map: dict[str, float] = {}

                if mode == "bm25":
                    ordered = bm25_ranked[:top_k]
                elif mode == "pgvector_dense":
                    ordered = dense_ranked[:top_k]
                else:
                    fused = rrf_fuse(
                        [[idx for idx, _ in bm25_ranked[:candidate_pool]], [idx for idx, _ in dense_ranked[:candidate_pool]]],
                        k=self.rrf_k,
                    )
                    rrf_map = dict(fused)
                    if mode == "hybrid_rrf":
                        ordered = fused[:top_k]
                    else:
                        pool_docs = [self.documents[idx] for idx, _ in fused[:candidate_pool]]
                        reranked = self.reranker.rerank(query, pool_docs)
                        rerank_map = dict(reranked)
                        blended: list[tuple[int, float]] = []
                        for doc_id, r_score in reranked:
                            idx = self._idx_by_id[doc_id]
                            blended.append((idx, r_score + 0.35 * rrf_map.get(idx, 0.0)))
                        blended.sort(key=lambda item: (-item[1], item[0]))
                        ordered = blended[:top_k]

                hits: list[RunbookHit] = []
                for idx, score in ordered:
                    doc = self.documents[idx]
                    hits.append(
                        RunbookHit(
                            doc_id=doc.doc_id,
                            category=doc.category,
                            title=doc.title,
                            score=round(score, 6),
                            retrieval_mode=mode,
                            bm25_rank=bm25_ranks.get(idx),
                            dense_rank=dense_ranks.get(idx),
                            rrf_score=round(rrf_map[idx], 6) if idx in rrf_map else None,
                            rerank_score=round(rerank_map[doc.doc_id], 6) if doc.doc_id in rerank_map else None,
                            symptoms=doc.symptoms,
                            root_cause_signals=doc.root_cause_signals,
                            remediation_steps=doc.remediation_steps,
                            safe_actions=doc.safe_actions,
                            reviewed_by=doc.reviewed_by,
                            version=doc.version,
                        )
                    )
                resp = RunbookSearchResponse(
                    query=query,
                    mode=mode,
                    vector_store="pgvector" if self._has_pg else "memory",
                    embedding_backend=self.embedder.backend_name,
                    reranker_backend=self.reranker.backend_name,
                    hits=hits,
                )
            span.add_outputs(
                {
                    "documents": [
                        {"doc_id": h.doc_id, "title": h.title, "category": h.category, "score": h.score}
                        for h in hits
                    ]
                }
            )
            return resp
