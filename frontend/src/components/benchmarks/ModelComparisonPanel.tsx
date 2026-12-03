import { Cpu, Gauge, Scale, Zap } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { ModelComparisonReport } from '../../types';

/** ModelComparisonPanel 组件入参。 */
interface Props {
  report?: ModelComparisonReport;
}

/**
 * 多模型横向对比面板：对比 Baseline 与 Candidate 模型在核心场景上的 RCA 准确率、延迟加速比与 Token 消耗比。
 */
export default function ModelComparisonPanel({ report }: Props) {
  if (!report) {
    return (
      <div className="surface-card rounded-2xl p-8 text-center text-xs text-zinc-400">
        未检测到模型横向对比报告，请运行{' '}
        <code className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-zinc-200">
          agent-service/scripts/evaluate_model_comparison.py --output verification/phase5-model-comparison.json
        </code>{' '}
        生成报告。
      </div>
    );
  }

  const { baseline, candidate, delta } = report;
  const chartData = report.case_ids.map((caseId) => {
    const b = baseline.cases.find((c) => c.case_id === caseId);
    const c = candidate.cases.find((item) => item.case_id === caseId);
    return {
      case_id: caseId,
      baseline_s: Number((((b?.elapsed_ms ?? 0) / 1000)).toFixed(2)),
      candidate_s: Number((((c?.elapsed_ms ?? 0) / 1000)).toFixed(2)),
    };
  });

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="surface-card rounded-2xl p-5">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>Baseline · {baseline.label}</span>
            <Zap className="h-4 w-4 text-indigo-300" />
          </div>
          <div className="mt-2 flex items-baseline gap-3">
            <span className="font-mono text-2xl font-semibold text-zinc-50 tabular-nums">
              {(baseline.summary.rca_accuracy * 100).toFixed(1)}% RCA
            </span>
            <span className="font-mono text-xs text-indigo-300 tabular-nums">
              P50 {(baseline.summary.latency_p50_ms / 1000).toFixed(1)}s
            </span>
          </div>
          <div className="mt-2 font-mono text-[11px] text-zinc-400 tabular-nums">
            Action {(baseline.summary.action_accuracy * 100).toFixed(1)}% · Guardrail{' '}
            {(baseline.summary.guardrail_pass_rate * 100).toFixed(1)}% ·{' '}
            {Math.round(baseline.summary.avg_tokens_per_case)} tok/case
          </div>
        </div>

        <div className="surface-card rounded-2xl p-5">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>Candidate · {candidate.label}</span>
            <Cpu className="h-4 w-4 text-emerald-300" />
          </div>
          <div className="mt-2 flex items-baseline gap-3">
            <span className="font-mono text-2xl font-semibold text-zinc-50 tabular-nums">
              {(candidate.summary.rca_accuracy * 100).toFixed(1)}% RCA
            </span>
            <span className="font-mono text-xs text-emerald-300 tabular-nums">
              P50 {(candidate.summary.latency_p50_ms / 1000).toFixed(1)}s
            </span>
          </div>
          <div className="mt-2 font-mono text-[11px] text-zinc-400 tabular-nums">
            Action {(candidate.summary.action_accuracy * 100).toFixed(1)}% · Guardrail{' '}
            {(candidate.summary.guardrail_pass_rate * 100).toFixed(1)}% ·{' '}
            {Math.round(candidate.summary.avg_tokens_per_case)} tok/case
          </div>
        </div>

        <div className="surface-card rounded-2xl p-5">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>横向差值 (Candidate vs Baseline)</span>
            <Scale className="h-4 w-4 text-amber-300" />
          </div>
          <div className="mt-2 flex items-baseline gap-3">
            <span className="font-mono text-2xl font-semibold text-zinc-50 tabular-nums">
              {delta.baseline_vs_candidate_speedup_x ? `${delta.baseline_vs_candidate_speedup_x}x` : 'N/A'}
            </span>
            <span className="text-xs text-zinc-400">耗时比 (Flash 为基准)</span>
          </div>
          <div className="mt-2 flex items-center gap-2 font-mono text-[11px] text-zinc-400 tabular-nums">
            <Gauge className="h-3.5 w-3.5 text-sky-300" />
            <span>
              RCA Δ {(delta.rca_accuracy_diff * 100).toFixed(1)}% · Token 比{' '}
              {delta.candidate_vs_baseline_token_ratio ?? 'N/A'}x
            </span>
          </div>
        </div>
      </div>

      <section className="surface-card rounded-2xl p-5 sm:p-6">
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-zinc-100">
              核心场景耗时对比：{baseline.label} vs {candidate.label}（{report.case_ids.length} 类关键场景）
            </h3>
            <p className="mt-0.5 text-xs text-zinc-500">评估时间：{report.evaluated_at}</p>
          </div>
        </div>

        <div className="h-64 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData} barGap={8}>
              <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="rgba(255,255,255,0.07)" />
              <XAxis dataKey="case_id" axisLine={false} tickLine={false} tick={{ fontSize: 12, fill: '#a1a1aa' }} />
              <YAxis axisLine={false} tickLine={false} tick={{ fontSize: 11, fill: '#71717a' }} unit="s" />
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
              <Bar dataKey="baseline_s" name={`${baseline.label} (s)`} fill="#818cf8" radius={[6, 6, 0, 0]} />
              <Bar dataKey="candidate_s" name={`${candidate.label} (s)`} fill="#34d399" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>

        <div className="mt-6 overflow-x-auto rounded-xl border border-white/[0.07]">
          <table className="w-full text-left font-mono text-xs text-zinc-300 tabular-nums">
            <thead className="border-b border-white/[0.08] bg-white/[0.02] text-[11px] uppercase tracking-wider text-zinc-400">
              <tr>
                <th className="px-4 py-3 font-medium">Case</th>
                <th className="px-4 py-3 font-medium">{baseline.label} Result</th>
                <th className="px-4 py-3 font-medium">{baseline.label} Latency / Tok</th>
                <th className="px-4 py-3 font-medium">{candidate.label} Result</th>
                <th className="px-4 py-3 font-medium">{candidate.label} Latency / Tok</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.06]">
              {report.case_ids.map((caseId) => {
                const b = baseline.cases.find((item) => item.case_id === caseId);
                const c = candidate.cases.find((item) => item.case_id === caseId);
                return (
                  <tr key={caseId} className="hover:bg-white/[0.02]">
                    <td className="px-4 py-3 font-semibold text-zinc-100">{caseId}</td>
                    <td className="px-4 py-3">
                      <span className={b?.passed ? 'text-emerald-300' : 'text-rose-300'}>
                        {b?.passed ? 'PASS' : 'FAIL'}
                      </span>{' '}
                      <span className="text-zinc-400">({b?.actual_category || 'N/A'})</span>
                    </td>
                    <td className="px-4 py-3 text-zinc-300">
                      {b ? `${(b.elapsed_ms / 1000).toFixed(2)}s / ${b.total_tokens.toLocaleString()}` : '—'}
                    </td>
                    <td className="px-4 py-3">
                      <span className={c?.passed ? 'text-emerald-300' : 'text-rose-300'}>
                        {c?.passed ? 'PASS' : 'FAIL'}
                      </span>{' '}
                      <span className="text-zinc-400">({c?.actual_category || 'N/A'})</span>
                    </td>
                    <td className="px-4 py-3 text-zinc-300">
                      {c ? `${(c.elapsed_ms / 1000).toFixed(2)}s / ${c.total_tokens.toLocaleString()}` : '—'}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
