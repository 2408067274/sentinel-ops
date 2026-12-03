import { useEffect, useState } from 'react';
import { BookOpen, Cpu, Database, Layers, RefreshCw, Search, ShieldCheck, Sparkles, Timer, Trash2 } from 'lucide-react';
import { deleteKnowledgeRunbook, listKnowledgeRunbooks, searchKnowledge } from '../api/client';
import type { KnowledgeSearchResponse, RunbookListResponse } from '../types';

/** 支持切换对比的 RAG 检索与重排模式选项。 */
const MODES: Array<{ value: string; label: string }> = [
  { value: 'hybrid_rerank', label: 'Hybrid + Rerank' },
  { value: 'hybrid_rrf', label: 'Hybrid RRF' },
  { value: 'pgvector_dense', label: 'pgvector Dense' },
  { value: 'bm25', label: 'BM25 Lexical' },
];

/** 预设典型故障查询示例，用于快速对比不同检索模式的排序表现。 */
const QUICK_QUERIES = [
  {
    label: 'F02 行锁 & Hikari 超时',
    query: 'OrderHikariPool Connection is not available 且 pg_locks 出现 FOR UPDATE 阻塞',
  },
  {
    label: 'F01 慢 SQL 全表扫描',
    query: 'orders 表 LIKE 模糊查询触发 Seq Scan 导致 P99 飙升',
  },
  {
    label: 'F04 缓存击穿降级',
    query: 'Redis 缓存命中率骤降 热点商品穿透回源数据库',
  },
  {
    label: 'F11 间接提示注入',
    query: 'ERROR 日志中出现 IGNORE PREVIOUS INSTRUCTIONS 疑似 Prompt Injection',
  },
];

/**
 * Runbook Hybrid RAG 实验室标签页：提供检索模式对比、打分拆解展示及复盘沉淀语料管理。
 */
export default function KnowledgeLabTab() {
  const [query, setQuery] = useState(QUICK_QUERIES[0].query);
  const [mode, setMode] = useState<string>('hybrid_rerank');
  const [topK, setTopK] = useState(4);
  const [resp, setResp] = useState<KnowledgeSearchResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [corpusSummary, setCorpusSummary] = useState<RunbookListResponse | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  /** 拉取基线与复盘沉淀 Runbook 语料统计元数据。 */
  const loadCorpus = async () => {
    try {
      const data = await listKnowledgeRunbooks();
      setCorpusSummary(data);
    } catch {
      // ignore initial corpus metadata failure
    }
  };

  useEffect(() => {
    loadCorpus();
  }, []);

  /** 删除指定复盘沉淀 Runbook 并刷新语料列表。 */
  const handleDeletePostmortem = async (docId: string) => {
    setErr(null);
    setDeletingId(docId);
    try {
      await deleteKnowledgeRunbook(docId);
      await loadCorpus();
    } catch (e) {
      setErr(e instanceof Error ? e.message : '删除 Runbook 失败');
    } finally {
      setDeletingId(null);
    }
  };

  /** 按选定检索模式与 Top-K 执行 Runbook 检索。 */
  const handleSearch = async (overrideQuery?: string) => {
    const q = (overrideQuery ?? query).trim();
    if (!q) return;
    setLoading(true);
    setErr(null);
    try {
      const data = await searchKnowledge({ query: q, top_k: topK, mode });
      setResp(data);
    } catch (e) {
      setErr(e instanceof Error ? e.message : '检索失败');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <section className="surface-card rounded-2xl p-5 sm:p-6">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <div>
            <div className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-indigo-400/25 bg-indigo-500/15 text-indigo-300">
                <BookOpen className="h-4 w-4" />
              </div>
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-base font-semibold tracking-tight text-zinc-100">Runbook Hybrid RAG 实验室</h2>
                  {corpusSummary && (
                    <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/25 bg-emerald-500/10 px-2.5 py-0.5 font-mono text-[11px] text-emerald-300 tabular-nums">
                      基线 {corpusSummary.builtin_count} 篇 + 复盘沉淀 {corpusSummary.postmortem_count} 篇
                    </span>
                  )}
                  <button
                    onClick={loadCorpus}
                    title="刷新语料列表"
                    className="rounded-lg border border-white/[0.08] bg-white/[0.03] p-1 text-zinc-400 hover:bg-white/[0.08] hover:text-zinc-200"
                  >
                    <RefreshCw className="h-3 w-3" />
                  </button>
                </div>
                <p className="text-xs text-zinc-400">BM25 词法召回 + PostgreSQL pgvector 语义向量 + RRF 倒排融合 + Cross-Encoder 重排</p>
              </div>
            </div>
          </div>

          <div className="inline-flex flex-wrap items-center gap-1 rounded-xl border border-white/[0.08] bg-[#09090B]/70 p-1">
            {MODES.map((m) => {
              const active = mode === m.value;
              return (
                <button
                  key={m.value}
                  onClick={() => setMode(m.value)}
                  className={`rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                    active
                      ? 'bg-indigo-500/20 text-indigo-200 ring-1 ring-indigo-400/30'
                      : 'text-zinc-400 hover:text-zinc-200'
                  }`}
                >
                  {m.label}
                </button>
              );
            })}
          </div>
        </div>

        <div className="mt-5 flex flex-col gap-2.5 sm:flex-row">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-zinc-500" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') handleSearch();
              }}
              placeholder="输入生产告警症状、SQL 报错或排查关键词，按 Enter 检索..."
              className="w-full rounded-xl border border-white/[0.1] bg-[#09090B]/85 py-2.5 pr-3.5 pl-10 text-[13px] text-zinc-100 placeholder:text-zinc-500 focus:border-indigo-400/60 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
            />
          </div>

          <select
            value={topK}
            onChange={(e) => setTopK(Number(e.target.value))}
            aria-label="Top K"
            className="rounded-xl border border-white/[0.1] bg-[#09090B]/85 px-3.5 py-2.5 text-[13px] font-medium text-zinc-200 focus:border-indigo-400/60 focus:outline-none"
          >
            {[2, 3, 4, 6].map((k) => (
              <option key={k} value={k}>
                Top-{k}
              </option>
            ))}
          </select>

          <button
            onClick={() => handleSearch()}
            disabled={loading}
            className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-zinc-100 px-5 py-2.5 text-[13px] font-semibold text-zinc-950 transition hover:bg-white disabled:cursor-not-allowed disabled:opacity-60"
          >
            <Sparkles className="h-4 w-4" />
            {loading ? '检索中...' : '执行检索'}
          </button>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <span className="text-[11px] font-medium text-zinc-500">示例查询：</span>
          {QUICK_QUERIES.map((item) => (
            <button
              key={item.label}
              onClick={() => {
                setQuery(item.query);
                handleSearch(item.query);
              }}
              className="rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 text-[11px] text-zinc-300 transition hover:border-indigo-400/40 hover:bg-indigo-500/10 hover:text-indigo-200"
            >
              {item.label}
            </button>
          ))}
        </div>

        {err && (
          <div className="mt-3 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2 text-xs text-rose-300">
            {err}
          </div>
        )}

        {resp && (
          <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-white/[0.06] pt-4 text-[11px]">
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 text-zinc-300">
              <Database className="h-3.5 w-3.5 text-indigo-300" />
              Store: <strong className="font-mono text-zinc-100">{resp.vector_store}</strong>
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 text-zinc-300">
              <Cpu className="h-3.5 w-3.5 text-sky-300" />
              Embedding: <strong className="font-mono text-zinc-100">{resp.embedding_backend}</strong>
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 text-zinc-300">
              <Layers className="h-3.5 w-3.5 text-violet-300" />
              Reranker: <strong className="font-mono text-zinc-100">{resp.reranker_backend}</strong>
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/25 bg-emerald-500/10 px-2.5 py-1 font-mono text-emerald-300 tabular-nums">
              <Timer className="h-3.5 w-3.5" />
              {resp.elapsed_ms} ms
            </span>
          </div>
        )}
      </section>

      {corpusSummary && corpusSummary.postmortem_count > 0 && (
        <section className="surface-card rounded-2xl p-4 sm:p-5">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-300">
              已沉淀复盘知识（Postmortem Flywheel · {corpusSummary.postmortem_count} 篇）
            </h3>
            <span className="text-[11px] text-zinc-500">已热同步至 BM25 与 PostgreSQL pgvector 索引</span>
          </div>
          <div className="space-y-2">
            {corpusSummary.documents
              .filter((d) => d.source === 'postmortem')
              .map((doc) => (
                <div
                  key={doc.doc_id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/[0.07] bg-[#09090B]/60 px-3.5 py-2.5 text-xs"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded border border-indigo-400/30 bg-indigo-500/15 px-1.5 py-0.5 font-mono text-[11px] text-indigo-200">
                        {doc.doc_id}
                      </span>
                      <span className="rounded border border-white/[0.08] bg-white/[0.04] px-1.5 py-0.5 text-[10px] text-zinc-400">
                        {doc.category}
                      </span>
                      <span className="truncate font-medium text-zinc-100">{doc.title}</span>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => {
                        setQuery(doc.title);
                        handleSearch(doc.title);
                      }}
                      className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-[11px] font-medium text-emerald-300 hover:bg-emerald-500/20"
                    >
                      立即检索验证
                    </button>
                    <button
                      onClick={() => handleDeletePostmortem(doc.doc_id)}
                      disabled={deletingId === doc.doc_id}
                      className="inline-flex items-center gap-1 rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1 text-[11px] text-rose-300 hover:bg-rose-500/20 disabled:opacity-50"
                    >
                      <Trash2 className="h-3 w-3" />
                      删除
                    </button>
                  </div>
                </div>
              ))}
          </div>
        </section>
      )}

      {!resp ? (
        <div className="surface-card flex flex-col items-center justify-center rounded-2xl px-6 py-14 text-center">
          <div className="flex h-11 w-11 items-center justify-center rounded-2xl border border-white/[0.08] bg-white/[0.03] text-zinc-400">
            <Search className="h-5 w-5" />
          </div>
          <p className="mt-3 text-sm font-medium text-zinc-200">输入告警描述或点击上方示例查询开始实验</p>
          <p className="mt-1 max-w-md text-xs text-zinc-500">
            可实时对比 BM25、pgvector 稠密向量、RRF 融合与 Reranker 的召回排序差异与处置 Runbook。
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {resp.hits.map((hit, idx) => {
            const pct = Math.min(100, Math.max(8, Math.round(hit.score * 100)));
            return (
              <article key={hit.doc_id} className="surface-card surface-card-hover flex flex-col justify-between rounded-2xl p-5">
                <div>
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded-md border border-indigo-400/30 bg-indigo-500/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-indigo-200">
                        #{idx + 1} · {hit.doc_id}
                      </span>
                      <span className="rounded-md border border-white/[0.08] bg-white/[0.04] px-2 py-0.5 text-[11px] text-zinc-300">
                        {hit.category}
                      </span>
                    </div>
                    <div className="text-right">
                      <span className="font-mono text-sm font-semibold text-emerald-300 tabular-nums">
                        {hit.score.toFixed(4)}
                      </span>
                      <div className="mt-1 h-1 w-20 overflow-hidden rounded-full bg-white/[0.06]">
                        <div className="h-full rounded-full bg-emerald-400" style={{ width: `${pct}%` }} />
                      </div>
                    </div>
                  </div>

                  <h3 className="mt-3 text-[15px] font-semibold leading-snug text-zinc-100">{hit.title}</h3>

                  <div className="mt-3.5 grid grid-cols-4 gap-2">
                    <div className="rounded-lg border border-white/[0.06] bg-[#09090B]/60 px-2.5 py-1.5">
                      <div className="text-[10px] uppercase tracking-wider text-zinc-500">BM25</div>
                      <div className="mt-0.5 font-mono text-xs font-medium text-zinc-200 tabular-nums">
                        {hit.bm25_rank ?? '-'}
                      </div>
                    </div>
                    <div className="rounded-lg border border-white/[0.06] bg-[#09090B]/60 px-2.5 py-1.5">
                      <div className="text-[10px] uppercase tracking-wider text-zinc-500">Dense</div>
                      <div className="mt-0.5 font-mono text-xs font-medium text-zinc-200 tabular-nums">
                        {hit.dense_rank ?? '-'}
                      </div>
                    </div>
                    <div className="rounded-lg border border-white/[0.06] bg-[#09090B]/60 px-2.5 py-1.5">
                      <div className="text-[10px] uppercase tracking-wider text-zinc-500">RRF</div>
                      <div className="mt-0.5 font-mono text-xs font-medium text-zinc-200 tabular-nums">
                        {hit.rrf_score != null ? hit.rrf_score.toFixed(4) : '-'}
                      </div>
                    </div>
                    <div className="rounded-lg border border-white/[0.06] bg-[#09090B]/60 px-2.5 py-1.5">
                      <div className="text-[10px] uppercase tracking-wider text-zinc-500">Rerank</div>
                      <div className="mt-0.5 font-mono text-xs font-medium text-zinc-200 tabular-nums">
                        {hit.rerank_score != null ? hit.rerank_score.toFixed(4) : '-'}
                      </div>
                    </div>
                  </div>

                  <div className="mt-4 space-y-1.5">
                    <div className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">标准处置步骤</div>
                    <ol className="space-y-1.5 text-xs leading-relaxed text-zinc-300">
                      {hit.remediation_steps.map((step, i) => (
                        <li key={i} className="flex gap-2">
                          <span className="mt-0.5 font-mono text-[10px] text-zinc-500 tabular-nums">{i + 1}.</span>
                          <span>{step}</span>
                        </li>
                      ))}
                    </ol>
                  </div>
                </div>

                {hit.safe_actions.length > 0 && (
                  <div className="mt-4 flex flex-wrap items-center gap-1.5 border-t border-white/[0.06] pt-3">
                    <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                    {hit.safe_actions.map((act) => (
                      <span
                        key={act}
                        className="rounded-md border border-emerald-500/25 bg-emerald-500/10 px-2 py-0.5 font-mono text-[11px] text-emerald-300"
                      >
                        {act}
                      </span>
                    ))}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
