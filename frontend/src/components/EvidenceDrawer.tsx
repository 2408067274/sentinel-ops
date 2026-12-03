import { useEffect, useState } from 'react';
import { Check, CheckCircle2, Clock, Copy, Server, X, XCircle } from 'lucide-react';
import type { EvidenceRecord } from '../types';

/** EvidenceDrawer 组件入参。 */
interface EvidenceDrawerProps {
  evidence: EvidenceRecord | null;
  onClose: () => void;
}

/**
 * 右侧滑出式证据详情抽屉：展示单条 `evidence_id` 对应的 MCP 工具入参、原始输出与一键复制功能，支持 Esc 关闭。
 */
export default function EvidenceDrawer({ evidence, onClose }: EvidenceDrawerProps) {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    setCopied(false);
    if (!evidence) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [evidence, onClose]);

  if (!evidence) return null;

  const fullPayload = JSON.stringify(
    {
      evidence_id: evidence.evidence_id,
      investigator: evidence.investigator,
      mcp_server: evidence.mcp_server,
      tool_name: evidence.tool_name,
      ok: evidence.ok,
      elapsed_ms: evidence.elapsed_ms,
      arguments: evidence.arguments,
      result: evidence.result,
    },
    null,
    2,
  );

  /** 将当前证据完整 JSON 写入剪贴板并展示短暂成功反馈。 */
  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(fullPayload);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true" aria-label="证据详情抽屉">
      <div
        className="fixed inset-0 bg-black/70 backdrop-blur-sm transition-opacity"
        onClick={onClose}
      />
      <aside className="relative z-10 flex h-full w-full max-w-2xl flex-col border-l border-white/[0.1] bg-[#0D0D10]/95 shadow-2xl backdrop-blur-xl">
        <div className="flex items-start justify-between gap-4 border-b border-white/[0.08] px-6 py-4">
          <div className="min-w-0 space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-md border border-indigo-400/30 bg-indigo-500/15 px-2 py-0.5 font-mono text-xs font-semibold text-indigo-200">
                {evidence.evidence_id}
              </span>
              <span className="rounded-md border border-white/[0.08] bg-white/[0.04] px-2 py-0.5 text-[11px] font-medium text-zinc-300">
                {evidence.investigator}
              </span>
              <span
                className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium ${
                  evidence.ok
                    ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                    : 'border-rose-500/30 bg-rose-500/10 text-rose-300'
                }`}
              >
                {evidence.ok ? <CheckCircle2 className="h-3 w-3" /> : <XCircle className="h-3 w-3" />}
                {evidence.ok ? 'OK' : 'FAILED'}
              </span>
              <span className="inline-flex items-center gap-1 font-mono text-[11px] text-zinc-400 tabular-nums">
                <Clock className="h-3 w-3 text-zinc-500" />
                {evidence.elapsed_ms} ms
              </span>
            </div>
            <div className="flex items-center gap-1.5 font-mono text-xs text-violet-300">
              <Server className="h-3.5 w-3.5 text-violet-400" />
              <span className="truncate">
                {evidence.mcp_server}.{evidence.tool_name}
              </span>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <button
              onClick={handleCopy}
              className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.1] bg-white/[0.04] px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:border-white/[0.2] hover:bg-white/[0.08]"
            >
              {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5 text-zinc-400" />}
              {copied ? '已复制' : '复制 JSON'}
            </button>
            <button
              onClick={onClose}
              aria-label="关闭证据抽屉"
              className="rounded-lg border border-white/[0.08] bg-white/[0.03] p-1.5 text-zinc-400 transition hover:bg-white/[0.08] hover:text-zinc-100"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5">
          <div>
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">Tool Arguments</h3>
            </div>
            <pre className="overflow-x-auto rounded-xl border border-white/[0.07] bg-[#141418] p-4 font-mono text-xs leading-relaxed text-zinc-300">
              {JSON.stringify(evidence.arguments || {}, null, 2)}
            </pre>
          </div>

          <div>
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">Raw MCP Result</h3>
            </div>
            <pre className="overflow-x-auto whitespace-pre-wrap break-words rounded-xl border border-white/[0.07] bg-[#141418] p-4 font-mono text-xs leading-relaxed text-zinc-200">
              {JSON.stringify(evidence.result || {}, null, 2)}
            </pre>
          </div>
        </div>
      </aside>
    </div>
  );
}
