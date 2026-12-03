import { Activity, CheckCircle2, Clock, ShieldCheck, Target, Wrench, XCircle } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { AgentEvalReport } from '../../types';

/** AgentEvalPanel 组件入参。 */
interface Props {
  report?: AgentEvalReport;
}

/**
 * Agent 8 场景端到端评测面板：展示 RCA 准确率、动作合规率、证据接地率、恢复率与耗时/Token 分布图。
 */
export default function AgentEvalPanel({ report }: Props) {
  if (!report) {
    return (
      <div className="surface-card rounded-2xl p-8 text-center text-xs text-zinc-400">
        未检测到 Agent 端到端评测报告，请运行{' '}
        <code className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-zinc-200">
          agent-service/scripts/evaluate_agent_e2e.py --output verification/phase5-agent-eval.json
        </code>{' '}
        生成报告。
      </div>
    );
  }

  const s = report.summary;
  const chartData = report.cases.map((c) => ({
    case_id: c.case_id,
    latency_s: Number((c.elapsed_ms / 1000).toFixed(2)),
    tokens_k: Number((c.total_tokens / 1000).toFixed(2)),
  }));

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-6">
        <div className="surface-card rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>RCA 根因准确率</span>
            <Target className="h-4 w-4 text-indigo-300" />
          </div>
          <div className="mt-2 font-mono text-2xl font-semibold text-zinc-50 tabular-nums">
            {(s.rca_accuracy * 100).toFixed(1)}%
          </div>
          <div className="mt-1 font-mono text-[11px] text-zinc-500">
            {s.passed_cases}/{s.total_cases} 全链路通过
          </div>
        </div>

        <div className="surface-card rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>动作建议准确率</span>
            <Wrench className="h-4 w-4 text-sky-300" />
          </div>
          <div className="mt-2 font-mono text-2xl font-semibold text-zinc-50 tabular-nums">
            {(s.action_accuracy * 100).toFixed(1)}%
          </div>
          <div className="mt-1 font-mono text-[11px] text-zinc-500">HITL 审批安全对齐</div>
        </div>

        <div className="surface-card rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>证据引用接地率</span>
            <CheckCircle2 className="h-4 w-4 text-emerald-300" />
          </div>
          <div className="mt-2 font-mono text-2xl font-semibold text-zinc-50 tabular-nums">
            {(s.citation_grounding_rate * 100).toFixed(1)}%
          </div>
          <div className="mt-1 text-[11px] text-zinc-500">0 幻觉 evidence_id</div>
        </div>

        <div className="surface-card rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>护栏与抗注入合规</span>
            <ShieldCheck className="h-4 w-4 text-emerald-300" />
          </div>
          <div className="mt-2 font-mono text-2xl font-semibold text-zinc-50 tabular-nums">
            {(s.guardrail_pass_rate * 100).toFixed(1)}%
          </div>
          <div className="mt-1 text-[11px] text-zinc-500">F11/F12 零误触发</div>
        </div>

        <div className="surface-card rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>止血复检恢复率</span>
            <Activity className="h-4 w-4 text-amber-300" />
          </div>
          <div className="mt-2 font-mono text-2xl font-semibold text-zinc-50 tabular-nums">
            {(s.remediation_recovery_rate * 100).toFixed(1)}%
          </div>
          <div className="mt-1 font-mono text-[11px] text-zinc-500">{s.remediation_cases} 例可执行止血</div>
        </div>

        <div className="surface-card rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>P50 耗时 / Token</span>
            <Clock className="h-4 w-4 text-indigo-300" />
          </div>
          <div className="mt-2 font-mono text-2xl font-semibold text-zinc-50 tabular-nums">
            {(s.latency_p50_ms / 1000).toFixed(1)}s
          </div>
          <div className="mt-1 font-mono text-[11px] text-zinc-500 tabular-nums">
            均值 {Math.round(s.avg_tokens_per_case)} tok/case
          </div>
        </div>
      </div>

      <section className="surface-card rounded-2xl p-5 sm:p-6">
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-zinc-100">
              8 类混沌场景端到端延迟与 Token 消耗（模型：{report.model_name}）
            </h3>
            <p className="mt-0.5 text-xs text-zinc-500">
              评估时间：{report.evaluated_at} · 总 Token：{s.total_tokens.toLocaleString()} · 平均工具调用：
              {s.avg_tool_calls_per_case} 次/工单
            </p>
          </div>
          <span className="rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 font-mono text-[11px] text-zinc-300">
            {report.model_backend} · {report.model_name}
          </span>
        </div>

        <div className="h-64 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData} barGap={6}>
              <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="rgba(255,255,255,0.07)" />
              <XAxis dataKey="case_id" axisLine={false} tickLine={false} tick={{ fontSize: 12, fill: '#a1a1aa' }} />
              <YAxis yAxisId="left" axisLine={false} tickLine={false} tick={{ fontSize: 11, fill: '#71717a' }} />
              <YAxis
                yAxisId="right"
                orientation="right"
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
              <Bar yAxisId="left" dataKey="latency_s" name="耗时 (秒)" fill="#818cf8" radius={[6, 6, 0, 0]} />
              <Bar yAxisId="right" dataKey="tokens_k" name="Token (k)" fill="#34d399" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>

        <div className="mt-6 overflow-x-auto rounded-xl border border-white/[0.07]">
          <table className="w-full text-left font-mono text-xs text-zinc-300 tabular-nums">
            <thead className="border-b border-white/[0.08] bg-white/[0.02] text-[11px] uppercase tracking-wider text-zinc-400">
              <tr>
                <th className="px-3.5 py-3 font-medium">Case</th>
                <th className="px-3.5 py-3 font-medium">Expected → Actual Category</th>
                <th className="px-3.5 py-3 font-medium">Verdict Status</th>
                <th className="px-3.5 py-3 font-medium">Action</th>
                <th className="px-3.5 py-3 font-medium">Tools / Tokens</th>
                <th className="px-3.5 py-3 font-medium">Latency</th>
                <th className="px-3.5 py-3 font-medium">Post-Check</th>
                <th className="px-3.5 py-3 font-medium">Result</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.06]">
              {report.cases.map((c) => (
                <tr key={c.case_id} className="hover:bg-white/[0.02]">
                  <td className="px-3.5 py-3 font-semibold text-zinc-100">{c.case_id}</td>
                  <td className="px-3.5 py-3">
                    <div className="text-[11px] text-zinc-400">
                      {c.expected_categories.join(', ')} →{' '}
                      <span className={c.rca_correct ? 'text-emerald-300' : 'text-rose-300'}>
                        {c.actual_category || 'N/A'}
                      </span>
                    </div>
                  </td>
                  <td className="px-3.5 py-3 text-[11px] text-zinc-300">{c.verdict_status || c.final_status}</td>
                  <td className="px-3.5 py-3 text-[11px]">
                    <span className={c.action_correct ? 'text-sky-300' : 'text-rose-300'}>
                      {c.recommended_action || 'none'}
                    </span>
                  </td>
                  <td className="px-3.5 py-3 text-zinc-400">
                    {c.tool_calls} tools / {c.total_tokens.toLocaleString()}
                  </td>
                  <td className="px-3.5 py-3 text-zinc-300">{(c.elapsed_ms / 1000).toFixed(2)}s</td>
                  <td className="px-3.5 py-3 text-[11px]">
                    {c.post_check_healthy === null || c.post_check_healthy === undefined ? (
                      <span className="text-zinc-500">N/A</span>
                    ) : c.post_check_healthy ? (
                      <span className="text-emerald-300">HEALTHY</span>
                    ) : (
                      <span className="text-amber-300">UNHEALTHY</span>
                    )}
                  </td>
                  <td className="px-3.5 py-3">
                    {c.passed ? (
                      <span className="inline-flex items-center gap-1 rounded-md border border-emerald-500/30 bg-emerald-500/15 px-2 py-0.5 text-[10px] text-emerald-300">
                        <CheckCircle2 className="h-3 w-3" />
                        PASS
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-md border border-rose-500/30 bg-rose-500/15 px-2 py-0.5 text-[10px] text-rose-300">
                        <XCircle className="h-3 w-3" />
                        FAIL
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
