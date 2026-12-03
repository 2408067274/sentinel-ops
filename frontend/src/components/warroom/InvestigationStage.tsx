import { useState } from 'react';
import {
  AlertTriangle,
  BookPlus,
  Bot,
  Check,
  CheckCircle2,
  Coins,
  Copy,
  Cpu,
  Download,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  XCircle,
} from 'lucide-react';
import type { EvidenceRecord, IncidentDetail, SSEEventItem } from '../../types';
import ExecutionTimeline from './ExecutionTimeline';
import { INVESTIGATOR_LABELS, statusBadgeClass, statusLabel } from './constants';
import { buildIncidentMarkdownReport, summarizeTokenUsage } from './reportExport';

/** InvestigationStage 组件入参。 */
interface InvestigationStageProps {
  activeId: string | null;
  detail: IncidentDetail | null;
  sseEvents: SSEEventItem[];
  evidenceById: Map<string, EvidenceRecord>;
  isFailed: boolean;
  failedEvent: SSEEventItem | undefined;
  busyMsg: string | null;
  approver: string;
  approvalComment: string;
  humanChecked: boolean;
  onQuickDemoF02: () => void;
  onChangeApprover: (value: string) => void;
  onChangeApprovalComment: (value: string) => void;
  onChangeHumanChecked: (checked: boolean) => void;
  onApproval: (approved: boolean) => void;
  onSelectEvidence: (record: EvidenceRecord) => void;
  onDraftPostmortem?: () => void;
  draftingPostmortem?: boolean;
}

/**
 * 作战室右侧主舞台：整合 HITL 人工审批门禁、Post-Check 恢复复检卡片、Root Cause Judge 裁决与证据链、
 * Markdown 报告导出、Token 成本明细及底部 SSE 执行时间线。
 */
export default function InvestigationStage({
  activeId,
  detail,
  sseEvents,
  evidenceById,
  isFailed,
  failedEvent,
  busyMsg,
  approver,
  approvalComment,
  humanChecked,
  onQuickDemoF02,
  onChangeApprover,
  onChangeApprovalComment,
  onChangeHumanChecked,
  onApproval,
  onSelectEvidence,
  onDraftPostmortem,
  draftingPostmortem,
}: InvestigationStageProps) {
  const [copiedMd, setCopiedMd] = useState(false);

  const tokenSummary = detail ? summarizeTokenUsage(detail.token_usage) : null;

  /** 生成当前工单完整复盘 Markdown 并写入剪贴板。 */
  const handleCopyMarkdown = async () => {
    if (!detail) return;
    const md = buildIncidentMarkdownReport(detail);
    try {
      await navigator.clipboard.writeText(md);
      setCopiedMd(true);
      window.setTimeout(() => setCopiedMd(false), 1800);
    } catch {
      // Fallback: silent no-op if clipboard API unavailable
    }
  };

  /** 生成当前工单复盘 Markdown 并触发浏览器本地 `.md` 文件下载。 */
  const handleDownloadMarkdown = () => {
    if (!detail) return;
    const md = buildIncidentMarkdownReport(detail);
    const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${detail.incident_id}.md`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };
  return (
    <div className="space-y-5 xl:col-span-8">
      {!activeId && !detail && sseEvents.length === 0 && (
        <section className="surface-card flex flex-col items-center justify-center rounded-2xl px-6 py-16 text-center">
          <div className="flex h-12 w-12 items-center justify-center rounded-2xl border border-indigo-400/25 bg-indigo-500/15 text-indigo-300">
            <Bot className="h-6 w-6" />
          </div>
          <h3 className="mt-4 text-base font-semibold text-zinc-100">等待故障工单进入排障作战台</h3>
          <p className="mt-1.5 max-w-lg text-xs leading-relaxed text-zinc-400">
            提交工单或选择左侧历史记录后，这里将实时呈现 Triage 分诊、3 路并行 MCP 取证、Root Cause Judge 裁决、HITL 人工审批与 Post-Check 闭环复检。
          </p>
          <button
            onClick={onQuickDemoF02}
            disabled={Boolean(busyMsg)}
            className="mt-5 inline-flex items-center gap-2 rounded-xl bg-zinc-100 px-4 py-2 text-xs font-semibold text-zinc-950 transition hover:bg-white disabled:opacity-60"
          >
            <Sparkles className="h-3.5 w-3.5 text-indigo-600" />
            立即运行 F02 全链路演练
          </button>
        </section>
      )}

      {isFailed && (
        <section className="rounded-2xl border border-rose-500/40 bg-rose-500/[0.08] p-5">
          <div className="flex items-start gap-3">
            <XCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" />
            <div className="min-w-0 flex-1 space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-sm font-semibold text-rose-100">排查流程异常终止</h3>
                {typeof failedEvent?.data.error === 'string' && (
                  <span className="rounded-md border border-rose-400/35 bg-rose-950/80 px-2 py-0.5 font-mono text-[11px] text-rose-200">
                    {failedEvent.data.error}
                  </span>
                )}
              </div>
              <p className="text-xs leading-relaxed text-rose-200/90">
                {typeof failedEvent?.data.message === 'string'
                  ? failedEvent.data.message
                  : '后台节点执行或安全护栏校验未通过，请展开下方时间线排查或重试演练。'}
              </p>
            </div>
          </div>
        </section>
      )}

      {detail?.status === 'WAITING_APPROVAL' && detail.pending_approval && (
        <section className="rounded-2xl border border-amber-500/40 bg-gradient-to-br from-amber-500/[0.12] via-[#131316] to-[#111113] p-5 shadow-[0_0_40px_-15px_rgba(245,158,11,0.3)]">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-amber-400/30 bg-amber-500/20 text-amber-300">
                <ShieldAlert className="h-4 w-4" />
              </div>
              <div>
                <h3 className="text-sm font-semibold text-amber-100">高危受控变更审批 (HITL Gate)</h3>
                <p className="text-[11px] text-amber-200/75">AI 已定位根因与白名单止血方案，需 SRE 人工核对后放行</p>
              </div>
            </div>
            <span className="rounded-md border border-rose-400/30 bg-rose-500/15 px-2.5 py-0.5 font-mono text-[11px] font-semibold text-rose-200">
              RISK: {detail.pending_approval.risk_level}
            </span>
          </div>

          <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="rounded-xl border border-white/[0.08] bg-[#09090B]/75 p-3">
              <div className="text-[10px] uppercase tracking-wider text-zinc-500">Whitelist Action</div>
              <div className="mt-1 font-mono text-xs font-semibold text-amber-200">{detail.pending_approval.action}</div>
            </div>
            <div className="rounded-xl border border-white/[0.08] bg-[#09090B]/75 p-3">
              <div className="text-[10px] uppercase tracking-wider text-zinc-500">Parameters</div>
              <div className="mt-1 font-mono text-xs text-zinc-200">{JSON.stringify(detail.pending_approval.params)}</div>
            </div>
          </div>

          <p className="mt-3 text-xs leading-relaxed text-zinc-200">{detail.pending_approval.rationale}</p>

          <div className="mt-4 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            <input
              value={approver}
              onChange={(e) => onChangeApprover(e.target.value)}
              placeholder="审批人"
              className="rounded-xl border border-white/[0.1] bg-[#09090B]/85 px-3 py-2 text-xs text-zinc-100 focus:border-amber-400/50 focus:outline-none"
            />
            <input
              value={approvalComment}
              onChange={(e) => onChangeApprovalComment(e.target.value)}
              placeholder="审批备注"
              className="rounded-xl border border-white/[0.1] bg-[#09090B]/85 px-3 py-2 text-xs text-zinc-100 focus:border-amber-400/50 focus:outline-none"
            />
          </div>

          <label className="mt-3 flex cursor-pointer items-center gap-2 text-xs text-amber-100/90">
            <input
              type="checkbox"
              checked={humanChecked}
              onChange={(e) => onChangeHumanChecked(e.target.checked)}
              className="h-4 w-4 rounded border-white/20 bg-[#09090B] accent-emerald-400"
            />
            我已人工核对根因与证据引用，确认执行受控变更
          </label>

          <div className="mt-4 flex flex-wrap gap-2.5">
            <button
              onClick={() => onApproval(true)}
              disabled={Boolean(busyMsg)}
              className="inline-flex flex-1 items-center justify-center gap-2 rounded-xl bg-emerald-500 px-4 py-2.5 text-xs font-semibold text-zinc-950 transition hover:bg-emerald-400 disabled:opacity-60"
            >
              <CheckCircle2 className="h-4 w-4" />
              批准执行自愈并自动 Post-Check
            </button>
            <button
              onClick={() => onApproval(false)}
              disabled={Boolean(busyMsg)}
              className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-white/[0.12] bg-white/[0.04] px-4 py-2.5 text-xs font-medium text-zinc-200 transition hover:border-rose-400/50 hover:bg-rose-500/10 hover:text-rose-200 disabled:opacity-60"
            >
              <XCircle className="h-4 w-4" />
              拒绝
            </button>
          </div>
        </section>
      )}

      {detail?.post_check && (
        <section
          className={`rounded-2xl border p-5 ${
            detail.post_check.verified_healthy
              ? 'border-emerald-500/35 bg-emerald-500/[0.08]'
              : 'border-amber-500/35 bg-amber-500/[0.08]'
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2.5">
              {detail.post_check.verified_healthy ? (
                <ShieldCheck className="h-5 w-5 text-emerald-400" />
              ) : (
                <AlertTriangle className="h-5 w-5 text-amber-400" />
              )}
              <h3 className="text-sm font-semibold text-zinc-100">自愈后自动恢复复检 (Post-Check)</h3>
            </div>
            <span
              className={`rounded-md border px-2 py-0.5 text-[11px] font-medium ${
                detail.post_check.verified_healthy
                  ? 'border-emerald-400/30 bg-emerald-500/15 text-emerald-200'
                  : 'border-amber-400/30 bg-amber-500/15 text-amber-200'
              }`}
            >
              {detail.post_check.verified_healthy ? 'VERIFIED HEALTHY' : 'ATTENTION'}
            </span>
          </div>
          <p className="mt-2.5 text-xs leading-relaxed text-zinc-200">{detail.post_check.summary}</p>
          <div className="mt-3 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            <div className="rounded-xl border border-white/[0.07] bg-[#09090B]/60 p-2.5 font-mono text-xs">
              <div className="text-[10px] text-zinc-500">阻塞锁</div>
              <div className={`mt-0.5 font-semibold ${detail.post_check.has_blocking_locks ? 'text-rose-300' : 'text-emerald-300'}`}>
                {detail.post_check.has_blocking_locks ? '仍存在' : '已清零'}
              </div>
            </div>
            <div className="rounded-xl border border-white/[0.07] bg-[#09090B]/60 p-2.5 font-mono text-xs tabular-nums">
              <div className="text-[10px] text-zinc-500">Hikari Active</div>
              <div className="mt-0.5 font-semibold text-zinc-100">{detail.post_check.hikari_active ?? '--'}</div>
            </div>
            <div className="rounded-xl border border-white/[0.07] bg-[#09090B]/60 p-2.5 font-mono text-xs tabular-nums">
              <div className="text-[10px] text-zinc-500">5xx Error Rate</div>
              <div className="mt-0.5 font-semibold text-zinc-100">
                {detail.post_check.http_5xx_rate != null ? `${(detail.post_check.http_5xx_rate * 100).toFixed(1)}%` : '--'}
              </div>
            </div>
            <div className="rounded-xl border border-white/[0.07] bg-[#09090B]/60 p-2.5 font-mono text-xs tabular-nums">
              <div className="text-[10px] text-zinc-500">P99 Latency</div>
              <div className="mt-0.5 font-semibold text-zinc-100">
                {detail.post_check.http_p99_seconds != null ? `${Math.round(detail.post_check.http_p99_seconds * 1000)} ms` : '--'}
              </div>
            </div>
          </div>
        </section>
      )}

      {(detail?.verdict || activeId) && (
        <section className="surface-card rounded-2xl p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <Cpu className="h-4 w-4 text-emerald-400" />
              <h2 className="text-sm font-semibold text-zinc-100">Root Cause Judge 裁决与证据链</h2>
            </div>
            {detail && (
              <div className="flex flex-wrap items-center gap-2">
                {detail.verdict && (
                  <>
                    <button
                      type="button"
                      onClick={() => void handleCopyMarkdown()}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.1] bg-white/[0.04] px-2.5 py-1 text-[11px] font-medium text-zinc-200 transition hover:bg-white/[0.08]"
                    >
                      {copiedMd ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
                      {copiedMd ? '已复制' : '复制 Markdown'}
                    </button>
                    <button
                      type="button"
                      onClick={handleDownloadMarkdown}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.1] bg-white/[0.04] px-2.5 py-1 text-[11px] font-medium text-zinc-200 transition hover:bg-white/[0.08]"
                    >
                      <Download className="h-3.5 w-3.5" />
                      导出 .md
                    </button>
                  </>
                )}
                {detail.verdict && onDraftPostmortem && (
                  <button
                    onClick={onDraftPostmortem}
                    disabled={Boolean(draftingPostmortem)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-400/35 bg-indigo-500/15 px-2.5 py-1 text-[11px] font-medium text-indigo-200 transition hover:bg-indigo-500/25 disabled:opacity-60"
                  >
                    <BookPlus className="h-3.5 w-3.5" />
                    {draftingPostmortem ? '起草中...' : '沉淀复盘 Runbook'}
                  </button>
                )}
                <span className="font-mono text-[11px] text-zinc-500">{detail.incident_id}</span>
                <span className={`rounded-md border px-2 py-0.5 text-[11px] font-medium ${statusBadgeClass(detail.status)}`}>
                  {statusLabel(detail.status)}
                </span>
              </div>
            )}
          </div>

          {!detail?.verdict ? (
            <div className="mt-4 rounded-xl border border-dashed border-white/[0.08] bg-[#09090B]/40 p-5 text-center text-xs text-zinc-400">
              正在汇总 3 路并行取证结果，等待 Root Cause Judge 生成结构化诊断...
            </div>
          ) : (
            <div className="mt-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-white/[0.07] bg-[#09090B]/60 px-4 py-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded-md border border-indigo-400/30 bg-indigo-500/15 px-2.5 py-0.5 font-mono text-xs font-semibold text-indigo-200">
                    {detail.verdict.fault_category}
                  </span>
                  <span className="rounded-md border border-white/[0.08] bg-white/[0.04] px-2.5 py-0.5 font-mono text-[11px] text-zinc-300">
                    {detail.verdict.status}
                  </span>
                </div>

                <div className="flex items-center gap-2.5">
                  <span className="text-[11px] text-zinc-400">置信度</span>
                  <div className="h-1.5 w-24 overflow-hidden rounded-full bg-white/[0.08]">
                    <div
                      className="h-full rounded-full bg-emerald-400"
                      style={{ width: `${Math.round(detail.verdict.confidence * 100)}%` }}
                    />
                  </div>
                  <span className="font-mono text-xs font-semibold text-emerald-300 tabular-nums">
                    {(detail.verdict.confidence * 100).toFixed(0)}%
                  </span>
                </div>
              </div>

              <p className="text-[13px] leading-relaxed text-zinc-200">{detail.verdict.primary_root_cause}</p>

              <div>
                <div className="mb-2 text-[11px] font-medium text-zinc-400">
                  引用证据 ID（点击右侧滑出抽屉查看原始 MCP 工具输出）：
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {detail.verdict.cited_evidence_ids.map((eid) => {
                    const rec = evidenceById.get(eid);
                    return (
                      <button
                        key={eid}
                        onClick={() => rec && onSelectEvidence(rec)}
                        disabled={!rec}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-400/30 bg-indigo-500/10 px-2.5 py-1 font-mono text-[11px] text-indigo-200 transition hover:border-indigo-400/60 hover:bg-indigo-500/20 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        <span>{eid}</span>
                        {rec && <span className="text-[10px] text-indigo-300/70">{rec.tool_name}</span>}
                      </button>
                    );
                  })}
                </div>
              </div>

              {(detail.verdict.secondary_factors.length > 0 || detail.verdict.ruled_out_hypotheses.length > 0) && (
                <div className="grid grid-cols-1 gap-3 border-t border-white/[0.07] pt-4 md:grid-cols-2">
                  {detail.verdict.secondary_factors.length > 0 && (
                    <div className="rounded-xl border border-white/[0.06] bg-[#09090B]/50 p-3.5">
                      <div className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-zinc-400">次要关联因素</div>
                      <ul className="space-y-1.5 text-xs leading-relaxed text-zinc-300">
                        {detail.verdict.secondary_factors.map((factor, idx) => (
                          <li key={idx} className="flex gap-2">
                            <span className="text-amber-400">•</span>
                            <span>{factor}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {detail.verdict.ruled_out_hypotheses.length > 0 && (
                    <div className="rounded-xl border border-white/[0.06] bg-[#09090B]/50 p-3.5">
                      <div className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-zinc-400">已排除假设</div>
                      <ul className="space-y-1.5 text-xs leading-relaxed text-zinc-400">
                        {detail.verdict.ruled_out_hypotheses.map((hyp, idx) => (
                          <li key={idx} className="flex gap-2">
                            <span className="text-zinc-500">✕</span>
                            <span>{hyp}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}

              {detail.investigator_summaries.length > 0 && (
                <div className="border-t border-white/[0.07] pt-4">
                  <div className="mb-2.5 text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                    并行取证员汇总 ({detail.investigator_summaries.length})
                  </div>
                  <div className="grid grid-cols-1 gap-2.5 md:grid-cols-3">
                    {detail.investigator_summaries.map((inv) => (
                      <div key={inv.investigator} className="rounded-xl border border-white/[0.07] bg-[#09090B]/55 p-3">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-semibold text-zinc-200">
                            {INVESTIGATOR_LABELS[inv.investigator] || inv.investigator}
                          </span>
                        </div>
                        <div className="mt-1 flex items-center gap-2 font-mono text-[10px] text-zinc-500 tabular-nums">
                          <span>{inv.tool_calls_used} tools</span>
                          <span>·</span>
                          <span>{inv.cited_evidence_ids.length} cited</span>
                        </div>
                        <ul className="mt-2 space-y-1 text-[11px] leading-relaxed text-zinc-300">
                          {inv.key_findings.slice(0, 2).map((finding, i) => (
                            <li key={i} className="line-clamp-2">
                              • {finding}
                            </li>
                          ))}
                        </ul>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {tokenSummary && (
                <div className="border-t border-white/[0.07] pt-4">
                  <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                      <Coins className="h-3.5 w-3.5 text-amber-300" />
                      <span>模型调用与 Token 成本明细</span>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-zinc-300 tabular-nums">
                      <span>{tokenSummary.totalCalls} calls</span>
                      <span>·</span>
                      <span>{tokenSummary.totalTokens.toLocaleString()} tokens</span>
                      <span>·</span>
                      <span className="text-emerald-300">~${tokenSummary.estimatedCostUsd.toFixed(5)} USD</span>
                    </div>
                  </div>
                  {tokenSummary.rows.length > 0 && (
                    <div className="overflow-x-auto rounded-xl border border-white/[0.07]">
                      <table className="w-full border-collapse text-left font-mono text-[11px] tabular-nums">
                        <thead className="bg-white/[0.03] text-zinc-400">
                          <tr>
                            <th className="px-3 py-1.5 font-medium">Agent 节点</th>
                            <th className="px-3 py-1.5 text-right font-medium">Prompt</th>
                            <th className="px-3 py-1.5 text-right font-medium">Completion</th>
                            <th className="px-3 py-1.5 text-right font-medium">Total</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-white/[0.05] bg-[#09090B]/45 text-zinc-300">
                          {tokenSummary.rows.map((row, idx) => (
                            <tr key={`${row.node}-${idx}`}>
                              <td className="px-3 py-1.5 font-sans text-zinc-200">{row.label}</td>
                              <td className="px-3 py-1.5 text-right text-zinc-400">{row.prompt_tokens.toLocaleString()}</td>
                              <td className="px-3 py-1.5 text-right text-zinc-400">
                                {row.completion_tokens.toLocaleString()}
                              </td>
                              <td className="px-3 py-1.5 text-right font-semibold text-zinc-100">
                                {row.total_tokens.toLocaleString()}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </section>
      )}

      {(sseEvents.length > 0 || detail || activeId) && (
        <ExecutionTimeline
          sseEvents={sseEvents}
          evidenceById={evidenceById}
          onSelectEvidence={onSelectEvidence}
        />
      )}
    </div>
  );
}
