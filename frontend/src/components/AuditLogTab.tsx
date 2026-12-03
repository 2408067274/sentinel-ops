import { useCallback, useEffect, useState } from 'react';
import { RefreshCw, Search, ShieldAlert } from 'lucide-react';
import { fetchAuditLogs } from '../api/client';
import type { AuditLogEntry, AuditLogsSummary } from '../types';

/** 审计过滤下拉框支持的高危/知识动作选项。 */
const ACTION_OPTIONS = [
  { value: '', label: '全部动作 (All)' },
  { value: 'terminate_blocking_pg_backend', label: 'terminate_blocking_pg_backend' },
  { value: 'reset_target_faults', label: 'reset_target_faults' },
  { value: 'flush_product_cache', label: 'flush_product_cache' },
  { value: 'publish_postmortem_runbook', label: 'publish_postmortem_runbook' },
];

/** 审计过滤下拉框支持的执行结果状态选项。 */
const OUTCOME_OPTIONS = [
  { value: '', label: '全部状态 (All)' },
  { value: 'EXECUTED', label: 'EXECUTED' },
  { value: 'PUBLISHED', label: 'PUBLISHED' },
  { value: 'REJECTED', label: 'REJECTED' },
  { value: 'DENIED', label: 'DENIED' },
  { value: 'FAILED', label: 'FAILED' },
  { value: 'NOT_FOUND', label: 'NOT_FOUND' },
];

/** 根据审计结果状态返回对应的徽章边框与配色样式。 */
function outcomeBadgeClass(outcome: string): string {
  switch (outcome.toUpperCase()) {
    case 'EXECUTED':
      return 'border-emerald-500/35 bg-emerald-500/15 text-emerald-300';
    case 'PUBLISHED':
      return 'border-indigo-500/35 bg-indigo-500/15 text-indigo-200';
    case 'REJECTED':
    case 'DENIED':
    case 'FAILED':
      return 'border-rose-500/35 bg-rose-500/15 text-rose-300';
    default:
      return 'border-zinc-600/40 bg-zinc-700/20 text-zinc-300';
  }
}

/**
 * 安全审计与合规中心标签页：实时检索并展示 PostgreSQL `incident_audit_logs` 留痕记录。
 */
export default function AuditLogTab() {
  const [logs, setLogs] = useState<AuditLogEntry[]>([]);
  const [summary, setSummary] = useState<AuditLogsSummary>({
    total: 0,
    failed_or_denied: 0,
    executed: 0,
    published: 0,
  });
  const [source, setSource] = useState<string>('postgres');
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [actionFilter, setActionFilter] = useState<string>('');
  const [outcomeFilter, setOutcomeFilter] = useState<string>('');
  const [incidentFilter, setIncidentFilter] = useState<string>('');

  /** 按当前过滤条件拉取审计日志列表及统计摘要。 */
  const loadLogs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const resp = await fetchAuditLogs({
        limit: 80,
        action: actionFilter || undefined,
        outcome: outcomeFilter || undefined,
        incident_id: incidentFilter.trim() || undefined,
      });
      setLogs(resp.logs);
      setSummary(resp.summary);
      setSource(resp.source);
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载审计日志失败');
    } finally {
      setLoading(false);
    }
  }, [actionFilter, outcomeFilter, incidentFilter]);

  useEffect(() => {
    void loadLogs();
  }, [loadLogs]);

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="surface-card rounded-2xl p-4">
          <div className="text-[11px] font-medium text-zinc-400">总审计记录</div>
          <div className="mt-1 font-mono text-2xl font-semibold text-zinc-100 tabular-nums">{summary.total}</div>
        </div>
        <div className="surface-card rounded-2xl p-4">
          <div className="text-[11px] font-medium text-zinc-400">高危执行成功 (EXECUTED)</div>
          <div className="mt-1 font-mono text-2xl font-semibold text-emerald-300 tabular-nums">{summary.executed}</div>
        </div>
        <div className="surface-card rounded-2xl p-4">
          <div className="text-[11px] font-medium text-zinc-400">拦截 / 失败 (REJECTED/FAILED)</div>
          <div className="mt-1 font-mono text-2xl font-semibold text-rose-300 tabular-nums">
            {summary.failed_or_denied}
          </div>
        </div>
        <div className="surface-card rounded-2xl p-4">
          <div className="text-[11px] font-medium text-zinc-400">知识沉淀入库 (PUBLISHED)</div>
          <div className="mt-1 font-mono text-2xl font-semibold text-indigo-300 tabular-nums">{summary.published}</div>
        </div>
      </div>

      <section className="surface-card rounded-2xl p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <ShieldAlert className="h-4 w-4 text-indigo-300" />
            <div>
              <h2 className="text-sm font-semibold text-zinc-100">安全审计与合规中心</h2>
              <p className="text-[11px] text-zinc-500">
                实时读取 PostgreSQL `incident_audit_logs`：追踪高危受控自愈、拒绝越权调用及 Runbook 发布留痕
              </p>
            </div>
          </div>
          <span className="rounded-full border border-white/[0.08] bg-white/[0.03] px-2.5 py-0.5 font-mono text-[10px] text-zinc-400">
            source: {source}
          </span>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-2.5">
          <select
            aria-label="动作类型过滤"
            value={actionFilter}
            onChange={(e) => setActionFilter(e.target.value)}
            className="rounded-xl border border-white/[0.08] bg-[#09090B]/70 px-3 py-1.5 text-xs text-zinc-200 outline-none focus:border-indigo-400/50"
          >
            {ACTION_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>

          <select
            aria-label="结果状态过滤"
            value={outcomeFilter}
            onChange={(e) => setOutcomeFilter(e.target.value)}
            className="rounded-xl border border-white/[0.08] bg-[#09090B]/70 px-3 py-1.5 text-xs text-zinc-200 outline-none focus:border-indigo-400/50"
          >
            {OUTCOME_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>

          <div className="relative min-w-[200px] flex-1 sm:max-w-xs">
            <Search className="pointer-events-none absolute top-2 left-3 h-3.5 w-3.5 text-zinc-500" />
            <input
              type="text"
              value={incidentFilter}
              onChange={(e) => setIncidentFilter(e.target.value)}
              placeholder="按 Incident / Doc ID 搜索..."
              className="w-full rounded-xl border border-white/[0.08] bg-[#09090B]/70 py-1.5 pr-3 pl-8 text-xs text-zinc-200 placeholder:text-zinc-500 outline-none focus:border-indigo-400/50"
            />
          </div>

          <button
            type="button"
            onClick={() => void loadLogs()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-xl border border-white/[0.08] bg-white/[0.04] px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-white/[0.08] disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            刷新审计
          </button>
        </div>

        {error && (
          <div className="mt-3 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
            {error}
          </div>
        )}

        <div className="mt-4 overflow-x-auto rounded-xl border border-white/[0.07]">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="bg-white/[0.03] text-[11px] uppercase tracking-wider text-zinc-400">
              <tr>
                <th className="px-3 py-2.5 font-medium">时间 (UTC/Local)</th>
                <th className="px-3 py-2.5 font-medium">Incident / 对象</th>
                <th className="px-3 py-2.5 font-medium">高危动作 (Action)</th>
                <th className="px-3 py-2.5 font-medium">操作者 (Actor)</th>
                <th className="px-3 py-2.5 font-medium">结果</th>
                <th className="px-3 py-2.5 font-medium">参数摘要 (Params JSON)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.06] bg-[#09090B]/40">
              {logs.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-xs text-zinc-500">
                    {loading ? '正在查询 PostgreSQL 审计表...' : '暂无符合过滤条件的审计记录'}
                  </td>
                </tr>
              ) : (
                logs.map((row) => (
                  <tr key={row.id} className="transition hover:bg-white/[0.02]">
                    <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[11px] text-zinc-400 tabular-nums">
                      {new Date(row.created_at).toLocaleString()}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-[11px] text-zinc-200">{row.incident_id}</td>
                    <td className="px-3 py-2.5 font-mono text-[11px] text-indigo-200">{row.action}</td>
                    <td className="px-3 py-2.5 text-zinc-300">{row.actor}</td>
                    <td className="px-3 py-2.5">
                      <span
                        className={`inline-block rounded-md border px-2 py-0.5 font-mono text-[10px] font-medium ${outcomeBadgeClass(
                          row.outcome,
                        )}`}
                      >
                        {row.outcome}
                      </span>
                    </td>
                    <td className="max-w-xs truncate px-3 py-2.5 font-mono text-[11px] text-zinc-400">
                      {JSON.stringify(row.params_json)}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
