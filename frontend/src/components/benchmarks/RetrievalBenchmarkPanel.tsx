import { useState } from 'react';
import { Award, Clock, Cpu, Database, Flame, Layers, Sparkles, Target } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { RetrievalReport } from '../../types';

/** RetrievalBenchmarkPanel 组件入参。 */
interface Props {
  hardReport?: RetrievalReport;
  bgeReport?: RetrievalReport;
  offlineReport?: RetrievalReport;
}

/** 检索评测数据集切换标识（困难集 / 标准 BGE-M3 / 离线基线）。 */
type SourceKey = 'hard' | 'bge' | 'offline';

/** 困难压力集查询难度分类的中文展示标签映射。 */
const CATEGORY_LABELS: Record<string, string> = {
  colloquial_paraphrase: '口语无术语转述 (Colloquial)',
  cross_lingual: '跨语言双语查询 (Cross-Lingual)',
  disambiguation_negation: '排除混淆与对比 (Disambiguation)',
  exact_technical: '精确报错与配置符 (Exact Term)',
};

/**
 * RAG 检索评测面板：对比 BM25、pgvector、RRF 与 Hybrid Rerank 的 Recall@1/MRR@5/nDCG@5 及难度分类拆解。
 */
export default function RetrievalBenchmarkPanel({ hardReport, bgeReport, offlineReport }: Props) {
  const [selectedSource, setSelectedSource] = useState<SourceKey | null>(null);

  const defaultSource: SourceKey = hardReport ? 'hard' : bgeReport ? 'bge' : 'offline';
  const candidateSource = selectedSource ?? defaultSource;
  const activeSource: SourceKey =
    candidateSource === 'hard' && hardReport
      ? 'hard'
      : candidateSource === 'bge' && bgeReport
        ? 'bge'
        : offlineReport && candidateSource === 'offline'
          ? 'offline'
          : defaultSource;

  const retrieval =
    activeSource === 'hard' ? hardReport : activeSource === 'bge' ? bgeReport : offlineReport;

  if (!retrieval) {
    return (
      <div className="surface-card rounded-2xl p-8 text-center text-xs text-zinc-400">
        未检测到 RAG 检索评测报告，请运行{' '}
        <code className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-zinc-200">
          agent-service/scripts/evaluate_runbook_retrieval.py
        </code>{' '}
        生成报告。
      </div>
    );
  }

  const bestRow = retrieval.results.reduce(
    (best, row) => (!best || row.ndcg_at_5 > best.ndcg_at_5 ? row : best),
    retrieval.results[0],
  );

  const bm25Row = retrieval.results.find((r) => r.mode === 'bm25');
  const rerankRow = retrieval.results.find((r) => r.mode === 'hybrid_rerank');
  const categoryKeys = Object.keys(rerankRow?.by_category || bm25Row?.by_category || {});

  return (
    <div className="space-y-5">
      <div className="surface-card flex flex-wrap items-center justify-between gap-3 rounded-2xl px-5 py-3.5">
        <div className="inline-flex flex-wrap items-center gap-1 rounded-xl border border-white/[0.08] bg-[#09090B]/70 p-1">
          <button
            onClick={() => setSelectedSource('hard')}
            disabled={!hardReport}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
              activeSource === 'hard'
                ? 'bg-indigo-500/20 text-indigo-200 ring-1 ring-indigo-400/30'
                : 'text-zinc-400 hover:text-zinc-200 disabled:opacity-40'
            }`}
          >
            <Flame className="h-3.5 w-3.5 text-amber-300" />
            困难压力集 Hard-Negative (90文档/50问)
          </button>
          <button
            onClick={() => setSelectedSource('bge')}
            disabled={!bgeReport}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
              activeSource === 'bge'
                ? 'bg-indigo-500/20 text-indigo-200 ring-1 ring-indigo-400/30'
                : 'text-zinc-400 hover:text-zinc-200 disabled:opacity-40'
            }`}
          >
            <Sparkles className="h-3.5 w-3.5" />
            标准集 GPU BGE-M3 (Phase 5)
          </button>
          <button
            onClick={() => setSelectedSource('offline')}
            disabled={!offlineReport}
            className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
              activeSource === 'offline'
                ? 'bg-indigo-500/20 text-indigo-200 ring-1 ring-indigo-400/30'
                : 'text-zinc-400 hover:text-zinc-200 disabled:opacity-40'
            }`}
          >
            离线基线 Projection (Phase 2)
          </button>
        </div>

        {bm25Row && rerankRow && (
          <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-zinc-300 tabular-nums">
            <span className="rounded-lg border border-emerald-500/25 bg-emerald-500/10 px-2.5 py-1 text-emerald-300">
              BM25 → Hybrid Rerank R@1: {(bm25Row.recall_at_1 * 100).toFixed(1)}% →{' '}
              {(rerankRow.recall_at_1 * 100).toFixed(1)}%
            </span>
            <span className="rounded-lg border border-sky-500/25 bg-sky-500/10 px-2.5 py-1 text-sky-300">
              nDCG@5: {bm25Row.ndcg_at_5.toFixed(4)} → {rerankRow.ndcg_at_5.toFixed(4)}
            </span>
          </div>
        )}
      </div>

      {bestRow && (
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <div className="surface-card rounded-2xl p-4">
            <div className="flex items-center justify-between text-xs text-zinc-400">
              <span>最优 Recall@1</span>
              <Target className="h-4 w-4 text-indigo-300" />
            </div>
            <div className="mt-2 font-mono text-2xl font-semibold tracking-tight text-zinc-50 tabular-nums">
              {(bestRow.recall_at_1 * 100).toFixed(1)}%
            </div>
            <div className="mt-1 font-mono text-[11px] text-indigo-300">{bestRow.mode}</div>
          </div>

          <div className="surface-card rounded-2xl p-4">
            <div className="flex items-center justify-between text-xs text-zinc-400">
              <span>最优 MRR@5</span>
              <Award className="h-4 w-4 text-emerald-300" />
            </div>
            <div className="mt-2 font-mono text-2xl font-semibold tracking-tight text-zinc-50 tabular-nums">
              {bestRow.mrr_at_5.toFixed(4)}
            </div>
            <div className="mt-1 text-[11px] text-zinc-500">平均倒数排名</div>
          </div>

          <div className="surface-card rounded-2xl p-4">
            <div className="flex items-center justify-between text-xs text-zinc-400">
              <span>最优 nDCG@5</span>
              <Layers className="h-4 w-4 text-sky-300" />
            </div>
            <div className="mt-2 font-mono text-2xl font-semibold tracking-tight text-zinc-50 tabular-nums">
              {bestRow.ndcg_at_5.toFixed(4)}
            </div>
            <div className="mt-1 text-[11px] text-zinc-500">归一化折损累计增益</div>
          </div>

          <div className="surface-card rounded-2xl p-4">
            <div className="flex items-center justify-between text-xs text-zinc-400">
              <span>最优模式 P50 耗时</span>
              <Clock className="h-4 w-4 text-amber-300" />
            </div>
            <div className="mt-2 font-mono text-2xl font-semibold tracking-tight text-zinc-50 tabular-nums">
              {bestRow.latency_p50_ms.toFixed(1)} ms
            </div>
            <div className="mt-1 font-mono text-[11px] text-zinc-500 tabular-nums">
              P95 {bestRow.latency_p95_ms.toFixed(1)} ms
            </div>
          </div>
        </div>
      )}

      <section className="surface-card rounded-2xl p-5 sm:p-6">
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-zinc-100">
              检索质量对比（{retrieval.query_count} 条查询 / {retrieval.corpus_size} 篇 Runbook）
            </h3>
            <p className="mt-0.5 text-xs text-zinc-500">评估时间：{retrieval.evaluated_at}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-[11px]">
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 font-mono text-zinc-300">
              <Database className="h-3.5 w-3.5 text-indigo-300" />
              {retrieval.vector_store}
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 font-mono text-zinc-300">
              <Cpu className="h-3.5 w-3.5 text-sky-300" />
              {retrieval.embedding_backend}
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 font-mono text-zinc-300">
              <Layers className="h-3.5 w-3.5 text-emerald-300" />
              {retrieval.reranker_backend}
            </span>
          </div>
        </div>

        <div className="h-72 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={retrieval.results} barGap={6}>
              <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="rgba(255,255,255,0.07)" />
              <XAxis dataKey="mode" axisLine={false} tickLine={false} tick={{ fontSize: 12, fill: '#a1a1aa' }} />
              <YAxis domain={[0, 1]} axisLine={false} tickLine={false} tick={{ fontSize: 11, fill: '#71717a' }} />
              <Tooltip
                cursor={{ fill: 'rgba(255,255,255,0.03)' }}
                contentStyle={{
                  backgroundColor: '#111114',
                  borderColor: 'rgba(255,255,255,0.12)',
                  borderRadius: '12px',
                  fontSize: '12px',
                  color: '#f4f4f5',
                }}
              />
              <Legend wrapperStyle={{ fontSize: '12px', paddingTop: '8px' }} />
              <Bar dataKey="recall_at_1" name="Recall@1" fill="#818cf8" radius={[6, 6, 0, 0]} />
              <Bar dataKey="mrr_at_5" name="MRR@5" fill="#34d399" radius={[6, 6, 0, 0]} />
              <Bar dataKey="ndcg_at_5" name="nDCG@5" fill="#38bdf8" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>

        <div className="mt-6 overflow-x-auto rounded-xl border border-white/[0.07]">
          <table className="w-full text-left font-mono text-xs text-zinc-300 tabular-nums">
            <thead className="border-b border-white/[0.08] bg-white/[0.02] text-[11px] uppercase tracking-wider text-zinc-400">
              <tr>
                <th className="px-4 py-3 font-medium">Mode</th>
                <th className="px-4 py-3 font-medium">Recall@1</th>
                <th className="px-4 py-3 font-medium">Recall@3</th>
                <th className="px-4 py-3 font-medium">MRR@5</th>
                <th className="px-4 py-3 font-medium">nDCG@5</th>
                <th className="px-4 py-3 font-medium">P50 (ms)</th>
                <th className="px-4 py-3 font-medium">P95 (ms)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.06]">
              {retrieval.results.map((r) => {
                const isBest = bestRow && r.mode === bestRow.mode;
                return (
                  <tr key={r.mode} className={isBest ? 'bg-indigo-500/[0.07]' : 'hover:bg-white/[0.02]'}>
                    <td className="px-4 py-3 font-medium text-zinc-100">
                      <div className="flex items-center gap-2">
                        <span>{r.mode}</span>
                        {isBest && (
                          <span className="rounded border border-indigo-400/30 bg-indigo-500/15 px-1.5 py-0.5 text-[10px] text-indigo-200">
                            BEST
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3">{r.recall_at_1.toFixed(4)}</td>
                    <td className="px-4 py-3">{r.recall_at_3.toFixed(4)}</td>
                    <td className="px-4 py-3">{r.mrr_at_5.toFixed(4)}</td>
                    <td className="px-4 py-3 font-semibold text-zinc-100">{r.ndcg_at_5.toFixed(4)}</td>
                    <td className="px-4 py-3 text-zinc-400">{r.latency_p50_ms.toFixed(3)}</td>
                    <td className="px-4 py-3 text-zinc-400">{r.latency_p95_ms.toFixed(3)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {categoryKeys.length > 0 && (
          <div className="mt-6">
            <h4 className="mb-3 text-xs font-semibold uppercase tracking-wider text-zinc-400">
              按查询难度分类 Recall@1 拆解
            </h4>
            <div className="overflow-x-auto rounded-xl border border-white/[0.07]">
              <table className="w-full text-left font-mono text-xs text-zinc-300 tabular-nums">
                <thead className="border-b border-white/[0.08] bg-white/[0.02] text-[11px] uppercase tracking-wider text-zinc-400">
                  <tr>
                    <th className="px-4 py-2.5 font-medium">Category</th>
                    <th className="px-4 py-2.5 font-medium">Cases</th>
                    {retrieval.results.map((r) => (
                      <th key={r.mode} className="px-4 py-2.5 font-medium">
                        {r.mode}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.06]">
                  {categoryKeys.map((cat) => {
                    const casesCount = retrieval.results[0]?.by_category?.[cat]?.cases ?? 0;
                    return (
                      <tr key={cat} className="hover:bg-white/[0.02]">
                        <td className="px-4 py-2.5 font-sans text-xs text-zinc-200">
                          {CATEGORY_LABELS[cat] ?? cat}
                        </td>
                        <td className="px-4 py-2.5 text-zinc-400">{casesCount}</td>
                        {retrieval.results.map((r) => {
                          const val = r.by_category?.[cat]?.recall_at_1 ?? 0;
                          const isTop = bestRow && r.mode === bestRow.mode;
                          return (
                            <td
                              key={r.mode}
                              className={`px-4 py-2.5 ${isTop ? 'font-semibold text-indigo-200' : 'text-zinc-300'}`}
                            >
                              {(val * 100).toFixed(1)}%
                            </td>
                          );
                        })}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
