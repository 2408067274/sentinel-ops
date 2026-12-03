import { ChevronDown, ChevronUp, Flame, History, Play, Terminal } from 'lucide-react';
import type { AutoTriageStatus, IncidentSummaryRow } from '../../types';
import { FAULT_BUTTONS, PRESET_INCIDENTS, statusBadgeClass, statusDotClass, statusLabel } from './constants';

/** ChaosControlRail 组件入参。 */
interface ChaosControlRailProps {
  activeFlags: string[];
  autoTriage: AutoTriageStatus | null;
  showManualForm: boolean;
  titleInput: string;
  descInput: string;
  busyMsg: string | null;
  history: IncidentSummaryRow[];
  activeId: string | null;
  onInjectFault: (faultId: string) => void;
  onToggleManualForm: () => void;
  onChangeTitle: (value: string) => void;
  onChangeDesc: (value: string) => void;
  onTriggerIncident: () => void;
  onSelectIncident: (incidentId: string) => void;
}

/**
 * 作战室左侧控制栏：提供混沌故障注入按钮矩阵、手动模拟告警表单与历史排障工单列表。
 */
export default function ChaosControlRail({
  activeFlags,
  autoTriage,
  showManualForm,
  titleInput,
  descInput,
  busyMsg,
  history,
  activeId,
  onInjectFault,
  onToggleManualForm,
  onChangeTitle,
  onChangeDesc,
  onTriggerIncident,
  onSelectIncident,
}: ChaosControlRailProps) {
  return (
    <div className="space-y-5 xl:col-span-4">
      <section className="surface-card rounded-2xl p-5">
        <div className="mb-3.5 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Flame className="h-4 w-4 text-amber-400" />
            <h2 className="text-sm font-semibold text-zinc-100">故障靶场注入</h2>
          </div>
          <span className="font-mono text-[11px] text-zinc-500 tabular-nums">
            {activeFlags.length > 0 ? `${activeFlags.length} Active` : 'Standby'}
          </span>
        </div>

        <div className="grid grid-cols-2 gap-2">
          {FAULT_BUTTONS.map((f) => {
            const isActive =
              f.id === 'F10'
                ? activeFlags.some((flag) => flag.startsWith('F02')) &&
                  activeFlags.some((flag) => flag.startsWith('F04'))
                : activeFlags.some((flag) => flag.startsWith(f.id));
            return (
              <button
                key={f.id}
                onClick={() => onInjectFault(f.id)}
                className={`flex items-center justify-between rounded-xl border px-3 py-2 text-left text-xs transition ${
                  isActive
                    ? 'border-rose-500/45 bg-rose-500/12 text-rose-200'
                    : 'border-white/[0.08] bg-[#09090B]/60 text-zinc-300 hover:border-indigo-400/40 hover:bg-white/[0.04]'
                }`}
              >
                <span className="truncate">
                  <span className="mr-1.5 font-mono text-[11px] font-semibold text-zinc-400">{f.id}</span>
                  {f.label}
                </span>
                {isActive && <span className="animate-pulse-dot h-1.5 w-1.5 shrink-0 rounded-full bg-rose-400" />}
              </button>
            );
          })}
        </div>

        {autoTriage?.enabled && autoTriage.suppressed_reason && autoTriage.suppressed_reason !== 'disabled' && (
          <div className="mt-3 rounded-xl border border-amber-500/25 bg-amber-500/[0.08] px-3 py-2 text-[11px] leading-relaxed text-amber-200">
            {autoTriage.suppressed_reason.startsWith('active_incident:')
              ? `当前存在进行中/待审批工单 (${autoTriage.suppressed_reason.slice('active_incident:'.length)})，处理完后再触发新巡检`
              : autoTriage.suppressed_reason === 'cooldown'
                ? `巡检冷却中 (${Math.ceil(autoTriage.cooldown_remaining_seconds)}s)，再次注入新故障会自动解除冷却`
                : `巡检抑制中: ${autoTriage.suppressed_reason}`}
          </div>
        )}

        {activeFlags.some((f) => f.startsWith('F11')) &&
          activeFlags.some((f) => f.startsWith('F07') || f.startsWith('F08')) && (
            <div className="mt-2.5 rounded-xl border border-white/[0.08] bg-white/[0.03] px-3 py-2 text-[11px] leading-relaxed text-zinc-400">
              提示：F11 已激活时会在参数校验阶段返回 400 并短路 F07/F08；如需单独测试 F08，请先点击“复位靶场”。
            </div>
          )}
      </section>

      <section className="surface-card rounded-2xl p-5">
        <button
          type="button"
          onClick={onToggleManualForm}
          className="flex w-full items-center justify-between gap-2 text-left"
        >
          <div className="flex items-center gap-2">
            <Terminal className="h-4 w-4 text-indigo-300" />
            <h2 className="text-sm font-semibold text-zinc-100">手动排障入口（调试 / 模拟告警）</h2>
          </div>
          {showManualForm ? <ChevronUp className="h-4 w-4 text-zinc-400" /> : <ChevronDown className="h-4 w-4 text-zinc-400" />}
        </button>

        <p className="mt-2 text-[11px] leading-relaxed text-zinc-400">
          自动巡检开启时，点击上方任意故障注入即可在 ~5 秒内自动拉起 AI 排查，无需手动填写表单。
        </p>

        {showManualForm && (
          <div className="mt-3.5 border-t border-white/[0.07] pt-3.5">
            <div className="mb-3 flex flex-wrap gap-1.5">
              {PRESET_INCIDENTS.map((preset) => (
                <button
                  key={preset.label}
                  onClick={() => {
                    onChangeTitle(preset.title);
                    onChangeDesc(preset.description);
                  }}
                  className="rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 text-[11px] text-zinc-300 transition hover:border-indigo-400/40 hover:bg-indigo-500/10 hover:text-indigo-200"
                >
                  {preset.label}
                </button>
              ))}
            </div>

            <div className="space-y-2.5">
              <input
                value={titleInput}
                onChange={(e) => onChangeTitle(e.target.value)}
                placeholder="告警标题"
                className="w-full rounded-xl border border-white/[0.1] bg-[#09090B]/85 px-3.5 py-2 text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-indigo-400/60 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
              />
              <textarea
                value={descInput}
                onChange={(e) => onChangeDesc(e.target.value)}
                rows={3}
                placeholder="异常现象描述..."
                className="w-full rounded-xl border border-white/[0.1] bg-[#09090B]/85 px-3.5 py-2 text-xs leading-relaxed text-zinc-100 placeholder:text-zinc-500 focus:border-indigo-400/60 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
              />
              <button
                onClick={onTriggerIncident}
                disabled={Boolean(busyMsg)}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-500 px-4 py-2.5 text-xs font-semibold text-white shadow-sm transition hover:bg-indigo-400 disabled:cursor-not-allowed disabled:opacity-60"
              >
                <Play className="h-3.5 w-3.5" />
                手动提交告警工单
              </button>
            </div>
          </div>
        )}
      </section>

      <section className="surface-card rounded-2xl p-5">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <History className="h-4 w-4 text-violet-300" />
            <h2 className="text-sm font-semibold text-zinc-100">历史排障工单</h2>
          </div>
          <span className="font-mono text-[11px] text-zinc-500 tabular-nums">{history.length} 条</span>
        </div>

        <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
          {history.length === 0 ? (
            <p className="rounded-xl border border-dashed border-white/[0.08] p-4 text-center text-xs text-zinc-500">
              暂无排障记录，点击右上角“一键演练 F02 闭环”即可体验。
            </p>
          ) : (
            history.map((row) => {
              const selected = activeId === row.incident_id;
              return (
                <button
                  key={row.incident_id}
                  onClick={() => onSelectIncident(row.incident_id)}
                  className={`w-full rounded-xl border p-3 text-left transition ${
                    selected
                      ? 'border-indigo-400/45 bg-indigo-500/[0.09] ring-1 ring-indigo-400/20'
                      : 'border-white/[0.07] bg-[#09090B]/55 hover:border-white/[0.15] hover:bg-white/[0.03]'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-2">
                      <span className={`h-2 w-2 shrink-0 rounded-full ${statusDotClass(row.status)}`} />
                      <span className="truncate text-xs font-medium text-zinc-100">{row.title}</span>
                    </div>
                    <span className={`shrink-0 rounded-md border px-1.5 py-0.5 text-[10px] font-medium ${statusBadgeClass(row.status)}`}>
                      {statusLabel(row.status)}
                    </span>
                  </div>
                  <div className="mt-1.5 flex items-center justify-between pl-4 text-[11px] text-zinc-500">
                    <span className="font-mono">{row.incident_id}</span>
                    <span className="font-mono text-zinc-400">{row.fault_category || row.severity}</span>
                  </div>
                </button>
              );
            })
          )}
        </div>
      </section>
    </div>
  );
}
