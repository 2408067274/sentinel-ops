import { useEffect, useState } from 'react';
import { Award, BarChart3, Clock, Cpu, Database, Layers, RefreshCw, Target } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { fetchBenchmarks } from '../api/client';
import type { RetrievalReport } from '../types';

export default function BenchmarksTab() {
  const [reports, setReports] = useState<Record<string, RetrievalReport>>({});
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = async () => {
    setErr(null);
    setLoading(true);
    try {
      const res = await fetchBenchmarks();
      setReports(res.reports || {});
    } catch (e) {
      setErr(e instanceof Error ? e.message : '加载评测报告失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const retrieval = reports['phase2-retrieval-eval.json'];
  const bestRow = retrieval?.results.reduce(
    (best, row) => (!best || row.ndcg_at_5 > best.ndcg_at_5 ? row : best),
    retrieval.results[0],
  );

  return (
    <div className="space-y-6">
      <section className="surface-card flex flex-wrap items-center justify-between gap-4 rounded-2xl p-5">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl border border-indigo-400/25 bg-indigo-500/15 text-indigo-300">
            <BarChart3 className="h-4.5 w-4.5" />
          </div>
          <div>
            <h2 className="text-base font-semibold tracking-tight text-zinc-100">RAG 检索客观评测看板</h2>
            <p className="text-xs text-zinc-400">基于 Golden Dataset 实测报告对比 BM25 / pgvector / RRF / Reranker 指标</p>
          </div>
        </div>

        <button
          onClick={load}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.04] px-3.5 py-2 text-xs font-medium text-zinc-200 transition hover:border-white/[0.2] hover:bg-white/[0.08] disabled:opacity-60"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          刷新报告
        </button>
      </section>

      {err && (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-300">
          {err}
        </div>
      )}

      {!retrieval ? (
        <div className="surface-card rounded-2xl p-8 text-center text-xs text-zinc-400">
          未检测到评测 JSON 文件，请运行 <code className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-zinc-200">evaluate_runbook_retrieval.py</code> 生成报告。
        </div>
      ) : (
        <>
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
                  <span>P50 检索耗时</span>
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
                  Golden Dataset 检索质量对比（{retrieval.query_count} 条查询 / {retrieval.corpus_size} 篇 Runbook）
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
                  <XAxis
                    dataKey="mode"
                    axisLine={false}
                    tickLine={false}
                    tick={{ fontSize: 12, fill: '#a1a1aa' }}
                  />
                  <YAxis
                    domain={[0, 1]}
                    axisLine={false}
                    tickLine={false}
                    tick={{ fontSize: 11, fill: '#71717a' }}
                  />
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
          </section>
        </>
      )}
    </div>
  );
}
