import { Wrench } from 'lucide-react';
import type { EvidenceRecord, SSEEventItem } from '../../types';
import { formatEventTitle, formatNodeLabel } from './constants';

/** ExecutionTimeline 组件入参。 */
interface ExecutionTimelineProps {
  sseEvents: SSEEventItem[];
  evidenceById: Map<string, EvidenceRecord>;
  onSelectEvidence: (record: EvidenceRecord) => void;
}

/**
 * AI 排查实时执行时间线：按 SSE 序号渲染节点调度与 MCP 工具调用事件，并支持点击 `evidence_id` 打开证据抽屉。
 */
export default function ExecutionTimeline({
  sseEvents,
  evidenceById,
  onSelectEvidence,
}: ExecutionTimelineProps) {
  return (
    <section className="surface-card rounded-2xl p-5">
      <div className="mb-4 flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <Wrench className="h-4 w-4 text-indigo-300" />
          <h2 className="text-sm font-semibold text-zinc-100">AI 排查实时执行时间线</h2>
        </div>
        <span className="font-mono text-[11px] text-zinc-500 tabular-nums">{sseEvents.length} events</span>
      </div>

      {sseEvents.length === 0 ? (
        <p className="rounded-xl border border-dashed border-white/[0.08] p-4 text-center text-xs text-zinc-500">
          正在连接 SSE 实时事件流，等待节点调度事件...
        </p>
      ) : (
        <div className="max-h-[460px] space-y-0 overflow-y-auto pr-2">
          {sseEvents.map((ev, index) => {
            const isTool = ev.kind === 'TOOL_CALLED';
            const isErrEv = ev.kind === 'INCIDENT_FAILED';
            const isWait = ev.kind === 'WAITING_APPROVAL';
            const isDone = ev.kind === 'INCIDENT_COMPLETED';
            const eid = typeof ev.data.evidence_id === 'string' ? ev.data.evidence_id : null;
            const rec = eid ? evidenceById.get(eid) : undefined;
            const isLast = index === sseEvents.length - 1;

            return (
              <div key={ev.id} className="relative flex gap-3.5 pb-3.5">
                {!isLast && <div className="absolute top-5 bottom-0 left-[9px] w-px bg-white/[0.08]" />}
                <div className="relative z-10 mt-1 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-white/[0.1] bg-[#111113]">
                  <span
                    className={`h-2 w-2 rounded-full ${
                      isErrEv
                        ? 'bg-rose-400'
                        : isDone
                          ? 'bg-emerald-400'
                          : isWait
                            ? 'bg-amber-400'
                            : isTool
                              ? 'bg-violet-400'
                              : 'bg-indigo-400'
                    }`}
                  />
                </div>

                <div
                  className={`min-w-0 flex-1 rounded-xl border p-3 text-xs ${
                    isErrEv
                      ? 'border-rose-500/40 bg-rose-500/[0.08]'
                      : isTool
                        ? 'border-white/[0.09] bg-[#09090B]/75'
                        : 'border-white/[0.06] bg-white/[0.02]'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className={`font-semibold ${isErrEv ? 'text-rose-200' : 'text-zinc-100'}`}>
                        #{ev.id} {formatEventTitle(ev.kind)}
                      </span>
                      <span className="font-mono text-[10px] text-zinc-500">{ev.kind}</span>
                    </div>
                    <span className="shrink-0 font-mono text-[10px] text-zinc-500 tabular-nums">
                      {ev.ts.slice(11, 23)}
                    </span>
                  </div>

                  {(typeof ev.data.node === 'string' ||
                    typeof ev.data.mcp_server === 'string' ||
                    typeof ev.data.elapsed_ms === 'number' ||
                    (eid && rec)) && (
                    <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
                      {typeof ev.data.node === 'string' && (
                        <span className="rounded-md border border-white/[0.08] bg-white/[0.04] px-2 py-0.5 text-zinc-300">
                          {formatNodeLabel(ev.data.node)}
                        </span>
                      )}
                      {typeof ev.data.mcp_server === 'string' && (
                        <span className="rounded-md border border-violet-400/25 bg-violet-500/15 px-2 py-0.5 font-mono text-[10px] text-violet-200">
                          {ev.data.mcp_server}.{String(ev.data.tool_name || '')}
                        </span>
                      )}
                      {typeof ev.data.elapsed_ms === 'number' && (
                        <span className="font-mono text-[10px] text-zinc-400 tabular-nums">
                          {ev.data.elapsed_ms} ms
                        </span>
                      )}
                      {eid && rec && (
                        <button
                          onClick={() => onSelectEvidence(rec)}
                          className="rounded-md border border-indigo-400/35 bg-indigo-500/15 px-2 py-0.5 font-mono text-[10px] text-indigo-200 transition hover:bg-indigo-500/25"
                        >
                          查看 {eid}
                        </button>
                      )}
                    </div>
                  )}

                  {isErrEv && typeof ev.data.message === 'string' && (
                    <div className="mt-2 rounded-lg border border-rose-500/25 bg-[#09090B]/90 px-2.5 py-1.5 font-mono text-[11px] text-rose-200">
                      {ev.data.message}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
