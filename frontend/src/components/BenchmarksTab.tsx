import { useEffect, useState } from 'react';
import { BarChart3, Bot, GitCompare, RefreshCw, SearchCheck } from 'lucide-react';
import { fetchBenchmarks } from '../api/client';
import type { BenchmarksReportsMap } from '../types';
import AgentEvalPanel from './benchmarks/AgentEvalPanel';
import ModelComparisonPanel from './benchmarks/ModelComparisonPanel';
import RetrievalBenchmarkPanel from './benchmarks/RetrievalBenchmarkPanel';

/** 评测看板子视图标签标识。 */
type BenchmarkSection = 'retrieval' | 'agent' | 'models';

/**
 * 量化评测总览看板：加载并切换 RAG 检索、Agent E2E 及多模型横向对比三类报告面板。
 */
export default function BenchmarksTab() {
  const [reports, setReports] = useState<BenchmarksReportsMap>({});
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [section, setSection] = useState<BenchmarkSection>('retrieval');

  /** 从后端 `/benchmarks/summary` 拉取最新评测 JSON 报告集合。 */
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

  const hardReport = reports['phase5-retrieval-hard-bge.json'];
  const bgeReport = reports['phase5-retrieval-bge.json'];
  const offlineReport = reports['phase2-retrieval-eval.json'];
  const agentReport = reports['phase5-agent-eval.json'];
  const comparisonReport = reports['phase5-model-comparison.json'] ?? reports['phase5-vllm-vs-deepseek.json'];

  const tabs: Array<{ id: BenchmarkSection; label: string; ready: boolean; icon: typeof SearchCheck }> = [
    { id: 'retrieval', label: 'RAG 检索评测 (BGE-M3 / 困难集)', ready: Boolean(hardReport || bgeReport || offlineReport), icon: SearchCheck },
    { id: 'agent', label: 'Agent 8 场景 E2E 评测', ready: Boolean(agentReport), icon: Bot },
    { id: 'models', label: '多模型横向对比', ready: Boolean(comparisonReport), icon: GitCompare },
  ];

  return (
    <div className="space-y-6">
      <section className="surface-card flex flex-wrap items-center justify-between gap-4 rounded-2xl p-5">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl border border-indigo-400/25 bg-indigo-500/15 text-indigo-300">
            <BarChart3 className="h-4.5 w-4.5" />
          </div>
          <div>
            <h2 className="text-base font-semibold tracking-tight text-zinc-100">Phase 5 量化评测总览看板</h2>
            <p className="text-xs text-zinc-400">
              覆盖 BGE-M3 真实语义检索、8 类混沌场景端到端护栏与恢复率、以及多模型横向基准
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="inline-flex flex-wrap items-center gap-1 rounded-xl border border-white/[0.08] bg-[#09090B]/70 p-1">
            {tabs.map((tab) => {
              const Icon = tab.icon;
              const active = section === tab.id;
              return (
                <button
                  key={tab.id}
                  onClick={() => setSection(tab.id)}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                    active
                      ? 'bg-indigo-500/20 text-indigo-200 ring-1 ring-indigo-400/30'
                      : 'text-zinc-400 hover:text-zinc-200'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  <span>{tab.label}</span>
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${tab.ready ? 'bg-emerald-400' : 'bg-zinc-600'}`}
                    title={tab.ready ? '报告已生成' : '暂未生成'}
                  />
                </button>
              );
            })}
          </div>

          <button
            onClick={load}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.04] px-3.5 py-2 text-xs font-medium text-zinc-200 transition hover:border-white/[0.2] hover:bg-white/[0.08] disabled:opacity-60"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            刷新报告
          </button>
        </div>
      </section>

      {err && (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-300">
          {err}
        </div>
      )}

      {section === 'retrieval' && (
        <RetrievalBenchmarkPanel hardReport={hardReport} bgeReport={bgeReport} offlineReport={offlineReport} />
      )}
      {section === 'agent' && <AgentEvalPanel report={agentReport} />}
      {section === 'models' && <ModelComparisonPanel report={comparisonReport} />}
    </div>
  );
}
