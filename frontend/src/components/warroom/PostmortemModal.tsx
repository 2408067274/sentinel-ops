import { useEffect, useState } from 'react';
import { BookPlus, CheckCircle2, Sparkles, X } from 'lucide-react';
import { publishKnowledgeRunbook } from '../../api/client';
import type { PostmortemDraft, PublishRunbookResponse } from '../../types';

/** PostmortemModal 组件入参。 */
interface Props {
  draft: PostmortemDraft | null;
  onClose: () => void;
  onPublished?: (res: PublishRunbookResponse) => void;
}

/** 复盘 Runbook 归档可选分类。 */
const CATEGORIES = ['database', 'cache', 'application', 'config_change', 'jvm', 'security', 'network', 'triage'];
/** 允许关联到 Runbook 的白名单自愈动作枚举。 */
const WHITELIST_ACTIONS = ['terminate_blocking_pg_backend', 'reset_target_faults', 'flush_product_cache'];

/**
 * Postmortem Flywheel 审核发布弹窗：
 * 允许 SRE 编辑 AI 起草的症状、根因信号、处置步骤与白名单动作，并在人工勾选审校后热写入 BM25 与 pgvector 知识库。
 */
export default function PostmortemModal({ draft, onClose, onPublished }: Props) {
  const [docId, setDocId] = useState('');
  const [category, setCategory] = useState('database');
  const [title, setTitle] = useState('');
  const [reviewedBy, setReviewedBy] = useState('sre-operator');
  const [symptomsText, setSymptomsText] = useState('');
  const [signalsText, setSignalsText] = useState('');
  const [stepsText, setStepsText] = useState('');
  const [keywordsText, setKeywordsText] = useState('');
  const [safeActions, setSafeActions] = useState<string[]>([]);
  const [content, setContent] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [published, setPublished] = useState<PublishRunbookResponse | null>(null);

  useEffect(() => {
    if (!draft) return;
    setDocId(draft.doc_id);
    setCategory(draft.category);
    setTitle(draft.title);
    setReviewedBy(draft.reviewed_by || 'sre-operator');
    setSymptomsText(draft.symptoms.join('\n'));
    setSignalsText(draft.root_cause_signals.join('\n'));
    setStepsText(draft.remediation_steps.join('\n'));
    setKeywordsText(draft.keywords.join(', '));
    setSafeActions(draft.safe_actions);
    setContent(draft.content);
    setConfirmed(false);
    setErr(null);
    setPublished(null);
  }, [draft]);

  useEffect(() => {
    if (!draft) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [draft, onClose]);

  if (!draft) return null;

  /** 按行拆分为非空字符串数组。 */
  const parseLines = (text: string) =>
    text
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean);

  /** 按中英文逗号或换行拆分 BM25 关键词列表。 */
  const parseKeywords = (text: string) =>
    text
      .split(/[,，\r\n]+/)
      .map((s) => s.trim())
      .filter(Boolean);

  /** 切换单个白名单自愈动作的选中状态。 */
  const toggleAction = (action: string) => {
    setSafeActions((prev) => (prev.includes(action) ? prev.filter((a) => a !== action) : [...prev, action]));
  };

  /** 校验审校勾选与必填字段后，发布复盘 Runbook 至后端知识库并回调 `onPublished`。 */
  const handlePublish = async () => {
    setErr(null);
    if (!confirmed) {
      setErr('请先勾选“我已人工审校复盘内容准确性”后再发布写入知识库。');
      return;
    }
    const symptoms = parseLines(symptomsText);
    const signals = parseLines(signalsText);
    const steps = parseLines(stepsText);
    if (!symptoms.length || !signals.length || !steps.length) {
      setErr('症状、根因信号与标准处置步骤均不能为空。');
      return;
    }
    setSaving(true);
    try {
      const res = await publishKnowledgeRunbook({
        doc_id: docId.trim(),
        category: category.trim(),
        title: title.trim(),
        symptoms,
        root_cause_signals: signals,
        remediation_steps: steps,
        safe_actions: safeActions,
        content: content.trim(),
        keywords: parseKeywords(keywordsText),
        reviewed_by: reviewedBy.trim() || 'sre-operator',
        version: draft.version || '1.0',
        source_incident_id: draft.source_incident_id,
      });
      setPublished(res);
      onPublished?.(res);
    } catch (e) {
      setErr(e instanceof Error ? e.message : '写入 RAG 知识库失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="fixed inset-0 bg-black/75 backdrop-blur-sm" onClick={onClose} />
      <div className="relative z-10 flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-white/[0.1] bg-[#111113] shadow-2xl">
        <div className="flex items-center justify-between border-b border-white/[0.08] px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-indigo-400/30 bg-indigo-500/15 text-indigo-300">
              <BookPlus className="h-4 w-4" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-zinc-100">复盘反哺 Runbook 审核入库 (Postmortem Flywheel)</h3>
              <p className="font-mono text-[11px] text-zinc-400">
                源工单 {draft.source_incident_id} · 引用证据 {draft.cited_evidence_ids.length} 条
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <span className="inline-flex items-center gap-1 rounded-md border border-indigo-400/25 bg-indigo-500/10 px-2 py-0.5 text-[11px] text-indigo-200">
              <Sparkles className="h-3 w-3" />
              {draft.draft_mode === 'llm' ? 'AI 润色起草' : '确定性证据模板'}
            </span>
            <button
              onClick={onClose}
              aria-label="关闭弹窗"
              className="rounded-lg border border-white/[0.08] bg-white/[0.04] p-1.5 text-zinc-400 hover:bg-white/[0.08] hover:text-zinc-100"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4 text-xs">
          {published && (
            <div className="flex items-start gap-2.5 rounded-xl border border-emerald-500/35 bg-emerald-500/10 px-4 py-3 text-emerald-200">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-300" />
              <div>
                <div className="font-semibold">已热更新写入 Runbook Hybrid RAG 知识库</div>
                <div className="mt-0.5 font-mono text-[11px] text-emerald-300/90">
                  doc_id={published.doc_id} · 总语料 {published.corpus_size} 篇 · store={published.vector_store} ({published.embedding_backend})
                </div>
              </div>
            </div>
          )}

          {err && (
            <div className="rounded-xl border border-rose-500/35 bg-rose-500/10 px-4 py-2.5 text-rose-300">{err}</div>
          )}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div>
              <label className="mb-1 block text-[11px] text-zinc-400">Runbook ID (小写字母/数字/-/_)</label>
              <input
                value={docId}
                onChange={(e) => setDocId(e.target.value)}
                className="w-full rounded-xl border border-white/[0.1] bg-[#09090B]/85 px-3 py-2 font-mono text-zinc-100 focus:border-indigo-400/60 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-zinc-400">归档分类 (Category)</label>
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="w-full rounded-xl border border-white/[0.1] bg-[#09090B]/85 px-3 py-2 text-zinc-100 focus:border-indigo-400/60 focus:outline-none"
              >
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-zinc-400">审校责任人 (Reviewed By)</label>
              <input
                value={reviewedBy}
                onChange={(e) => setReviewedBy(e.target.value)}
                className="w-full rounded-xl border border-white/[0.1] bg-[#09090B]/85 px-3 py-2 text-zinc-100 focus:border-indigo-400/60 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="mb-1 block text-[11px] text-zinc-400">Runbook 标题</label>
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="w-full rounded-xl border border-white/[0.1] bg-[#09090B]/85 px-3 py-2 text-zinc-100 focus:border-indigo-400/60 focus:outline-none"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-[11px] text-zinc-400">可观测症状 (每行一条)</label>
              <textarea
                rows={3}
                value={symptomsText}
                onChange={(e) => setSymptomsText(e.target.value)}
                className="w-full rounded-xl border border-white/[0.1] bg-[#09090B]/85 p-2.5 leading-relaxed text-zinc-100 focus:border-indigo-400/60 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-zinc-400">根因信号 (每行一条)</label>
              <textarea
                rows={3}
                value={signalsText}
                onChange={(e) => setSignalsText(e.target.value)}
                className="w-full rounded-xl border border-white/[0.1] bg-[#09090B]/85 p-2.5 leading-relaxed text-zinc-100 focus:border-indigo-400/60 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="mb-1 block text-[11px] text-zinc-400">标准处置与验证步骤 (每行一条)</label>
            <textarea
              rows={3}
              value={stepsText}
              onChange={(e) => setStepsText(e.target.value)}
              className="w-full rounded-xl border border-white/[0.1] bg-[#09090B]/85 p-2.5 leading-relaxed text-zinc-100 focus:border-indigo-400/60 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-[11px] text-zinc-400">正文详解（用于语义向量检索）</label>
            <textarea
              rows={3}
              value={content}
              onChange={(e) => setContent(e.target.value)}
              className="w-full rounded-xl border border-white/[0.1] bg-[#09090B]/85 p-2.5 leading-relaxed text-zinc-100 focus:border-indigo-400/60 focus:outline-none"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-[11px] text-zinc-400">BM25 检索关键词 (逗号分隔)</label>
              <input
                value={keywordsText}
                onChange={(e) => setKeywordsText(e.target.value)}
                className="w-full rounded-xl border border-white/[0.1] bg-[#09090B]/85 px-3 py-2 font-mono text-zinc-100 focus:border-indigo-400/60 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-zinc-400">白名单关联自愈动作</label>
              <div className="flex flex-wrap gap-2 pt-1">
                {WHITELIST_ACTIONS.map((act) => {
                  const active = safeActions.includes(act);
                  return (
                    <button
                      type="button"
                      key={act}
                      onClick={() => toggleAction(act)}
                      className={`rounded-lg border px-2 py-1 font-mono text-[11px] transition ${
                        active
                          ? 'border-emerald-400/40 bg-emerald-500/15 text-emerald-200'
                          : 'border-white/[0.08] bg-white/[0.03] text-zinc-400 hover:text-zinc-200'
                      }`}
                    >
                      {act}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>

          <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-white/[0.08] bg-white/[0.02] px-3.5 py-2.5 text-zinc-200">
            <input
              type="checkbox"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
              className="h-4 w-4 rounded border-white/20 bg-[#09090B] accent-indigo-400"
            />
            我已人工审校复盘内容准确性，确认写入 PostgreSQL pgvector 与 BM25 在线索引
          </label>
        </div>

        <div className="flex items-center justify-end gap-2.5 border-t border-white/[0.08] px-5 py-3.5">
          <button
            onClick={onClose}
            className="rounded-xl border border-white/[0.1] bg-white/[0.04] px-4 py-2 text-xs font-medium text-zinc-300 hover:bg-white/[0.08]"
          >
            关闭
          </button>
          <button
            onClick={handlePublish}
            disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-500 px-4 py-2 text-xs font-semibold text-white transition hover:bg-indigo-400 disabled:opacity-60"
          >
            <BookPlus className="h-3.5 w-3.5" />
            {saving ? '向量化写入中...' : '审核并写入 RAG 知识库'}
          </button>
        </div>
      </div>
    </div>
  );
}
