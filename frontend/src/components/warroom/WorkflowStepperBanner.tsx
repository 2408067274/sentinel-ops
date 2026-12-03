import { AlertTriangle, ArrowRight, Check, Radio, RotateCcw, Sparkles, X } from 'lucide-react';
import type { AutoTriageStatus } from '../../types';
import type { FlowStep } from './constants';

/** WorkflowStepperBanner 组件入参。 */
interface WorkflowStepperBannerProps {
  flowSteps: FlowStep[];
  autoTriage: AutoTriageStatus | null;
  busyMsg: string | null;
  errMsg: string | null;
  autoNotice: string | null;
  onToggleAutoTriage: () => void;
  onChaosReset: () => void;
  onQuickDemoF02: () => void;
  onDismissAutoNotice: () => void;
  onDismissErr: () => void;
}

/**
 * 作战室顶部闭环流程条与操作横幅：展示四阶段排障进度、自动巡检开关、复位/一键演练按钮及全局提示条。
 */
export default function WorkflowStepperBanner({
  flowSteps,
  autoTriage,
  busyMsg,
  errMsg,
  autoNotice,
  onToggleAutoTriage,
  onChaosReset,
  onQuickDemoF02,
  onDismissAutoNotice,
  onDismissErr,
}: WorkflowStepperBannerProps) {
  return (
    <section className="surface-card rounded-2xl p-4 sm:p-5">
      <div className="flex flex-col gap-4 xl:flex-row xl:items-center xl:justify-between">
        <div className="grid flex-1 grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
          {flowSteps.map((step, idx) => {
            const isDone = step.state === 'done';
            const isActive = step.state === 'active';
            const isErr = step.state === 'failed';
            return (
              <div
                key={step.title}
                className={`relative flex items-center gap-3 rounded-xl border px-3.5 py-2.5 transition ${
                  isDone
                    ? 'border-emerald-500/25 bg-emerald-500/[0.06]'
                    : isErr
                      ? 'border-rose-500/35 bg-rose-500/[0.08]'
                      : isActive
                        ? 'border-indigo-400/35 bg-indigo-500/[0.09]'
                        : 'border-white/[0.06] bg-white/[0.02]'
                }`}
              >
                <div
                  className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full border text-xs font-semibold tabular-nums ${
                    isDone
                      ? 'border-emerald-400/40 bg-emerald-500/20 text-emerald-300'
                      : isErr
                        ? 'border-rose-400/40 bg-rose-500/20 text-rose-300'
                        : isActive
                          ? 'border-indigo-400/50 bg-indigo-500/20 text-indigo-200'
                          : 'border-white/[0.1] bg-white/[0.04] text-zinc-500'
                  }`}
                >
                  {isDone ? (
                    <Check className="h-3.5 w-3.5" />
                  ) : isErr ? (
                    <X className="h-3.5 w-3.5" />
                  ) : isActive ? (
                    <span className="animate-pulse-dot h-2 w-2 rounded-full bg-indigo-300" />
                  ) : (
                    step.num
                  )}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5 text-xs font-semibold text-zinc-100">
                    <span className="truncate">{step.title}</span>
                    {idx < flowSteps.length - 1 && (
                      <ArrowRight className="hidden h-3 w-3 shrink-0 text-zinc-600 lg:inline" />
                    )}
                  </div>
                  <p className="truncate text-[11px] text-zinc-400">{step.desc}</p>
                </div>
              </div>
            );
          })}
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2.5">
          <button
            onClick={onToggleAutoTriage}
            title={
              autoTriage?.suppressed_reason
                ? `抑制原因: ${autoTriage.suppressed_reason}`
                : '后台每 5 秒巡检 Prometheus 告警、延迟/5xx 指标与 PostgreSQL 锁'
            }
            className={`inline-flex items-center gap-2 rounded-xl border px-3.5 py-2.5 text-xs font-medium transition ${
              autoTriage?.enabled
                ? 'border-emerald-500/30 bg-emerald-500/[0.08] text-emerald-200 hover:bg-emerald-500/[0.14]'
                : 'border-white/[0.1] bg-white/[0.04] text-zinc-400 hover:border-white/[0.2] hover:text-zinc-200'
            }`}
          >
            <Radio className={`h-3.5 w-3.5 ${autoTriage?.enabled ? 'text-emerald-400' : 'text-zinc-500'}`} />
            <span>自动告警巡检: {autoTriage?.enabled ? 'ON' : 'OFF'}</span>
            {autoTriage?.enabled && autoTriage.cooldown_remaining_seconds > 0 && (
              <span className="font-mono text-[10px] text-emerald-300/75 tabular-nums">
                ({Math.ceil(autoTriage.cooldown_remaining_seconds)}s)
              </span>
            )}
          </button>
          <button
            onClick={onChaosReset}
            disabled={Boolean(busyMsg)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.04] px-3.5 py-2.5 text-xs font-medium text-zinc-200 transition hover:border-white/[0.2] hover:bg-white/[0.08] disabled:opacity-50"
          >
            <RotateCcw className="h-3.5 w-3.5 text-zinc-400" />
            复位靶场
          </button>
          <button
            onClick={onQuickDemoF02}
            disabled={Boolean(busyMsg)}
            className="inline-flex items-center gap-2 rounded-xl bg-zinc-100 px-4 py-2.5 text-xs font-semibold text-zinc-950 shadow-sm transition hover:bg-white disabled:cursor-not-allowed disabled:opacity-60"
          >
            <Sparkles className="h-3.5 w-3.5 text-indigo-600" />
            一键演练 F02 闭环
          </button>
        </div>
      </div>

      {(busyMsg || errMsg || autoNotice) && (
        <div className="mt-3 flex flex-col gap-2">
          {autoNotice && (
            <div className="flex items-center justify-between gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2 text-xs text-emerald-200">
              <div className="flex items-center gap-2">
                <Radio className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                <span>{autoNotice}</span>
              </div>
              <button
                onClick={onDismissAutoNotice}
                className="rounded p-0.5 text-emerald-300/80 hover:bg-emerald-500/20 hover:text-emerald-100"
                aria-label="关闭自动巡检通知"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
          {busyMsg && (
            <div className="flex items-center justify-between gap-2 rounded-xl border border-indigo-400/25 bg-indigo-500/10 px-3.5 py-2 text-xs text-indigo-200">
              <div className="flex items-center gap-2">
                <span className="animate-pulse-dot h-2 w-2 rounded-full bg-indigo-400" />
                <span>{busyMsg}</span>
              </div>
            </div>
          )}
          {errMsg && (
            <div className="flex items-center justify-between gap-2 rounded-xl border border-rose-500/35 bg-rose-500/10 px-3.5 py-2 text-xs text-rose-200">
              <div className="flex items-center gap-2">
                <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-rose-400" />
                <span>{errMsg}</span>
              </div>
              <button
                onClick={onDismissErr}
                className="rounded p-0.5 text-rose-300/80 hover:bg-rose-500/20 hover:text-rose-100"
                aria-label="关闭错误提示"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
