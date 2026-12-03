import { useEffect, useState } from 'react';
import { BarChart3, BookOpen, Radar, Shield, ShieldAlert } from 'lucide-react';
import { fetchHealth } from './api/client';
import AuditLogTab from './components/AuditLogTab';
import BenchmarksTab from './components/BenchmarksTab';
import KnowledgeLabTab from './components/KnowledgeLabTab';
import WarRoomTab from './components/WarRoomTab';
import type { LangSmithHealth } from './types';

/** 控制台一级标签页标识。 */
type TabKey = 'warroom' | 'knowledge' | 'benchmarks' | 'audit';

/** 后端健康检查与 MCP / LangSmith 就绪状态摘要。 */
interface HealthSummary {
  ok: boolean;
  mcpCount: number;
  checking: boolean;
  langsmith?: LangSmithHealth;
}

/** 顶部导航栏标签项配置。 */
const NAV_ITEMS: Array<{ key: TabKey; label: string; icon: typeof Shield }> = [
  { key: 'warroom', label: '排障作战室', icon: Radar },
  { key: 'knowledge', label: 'Runbook RAG', icon: BookOpen },
  { key: 'benchmarks', label: '评测看板', icon: BarChart3 },
  { key: 'audit', label: '安全审计', icon: ShieldAlert },
];

/**
 * SentinelOps 控制台根组件：管理顶部导航切换与每 30 秒一次的后端健康轮询。
 */
export default function App() {
  const [tab, setTab] = useState<TabKey>('warroom');
  const [health, setHealth] = useState<HealthSummary>({ ok: false, mcpCount: 0, checking: true });

  useEffect(() => {
    let mounted = true;
    /** 拉取 `/health` 并更新 MCP 就绪数与 LangSmith 状态。 */
    const pollHealth = async () => {
      try {
        const res = await fetchHealth();
        if (!mounted) return;
        setHealth({
          ok: res.status === 'ok',
          mcpCount: Array.isArray(res.mcp_servers) ? res.mcp_servers.length : 0,
          checking: false,
          langsmith: res.langsmith,
        });
      } catch {
        if (!mounted) return;
        setHealth({ ok: false, mcpCount: 0, checking: false });
      }
    };

    pollHealth();
    const timer = window.setInterval(pollHealth, 30000);
    return () => {
      mounted = false;
      window.clearInterval(timer);
    };
  }, []);

  return (
    <div className="bg-obsidian-grid min-h-screen text-zinc-100">
      <header className="sticky top-0 z-30 border-b border-white/[0.07] bg-[#09090B]/80 backdrop-blur-xl">
        <div className="mx-auto flex max-w-[1480px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="relative flex h-9 w-9 items-center justify-center rounded-xl border border-indigo-400/25 bg-gradient-to-br from-indigo-500/20 via-zinc-900 to-zinc-950 shadow-[0_0_24px_-6px_rgba(129,140,248,0.45)]">
              <Shield className="h-4.5 w-4.5 text-indigo-300" />
            </div>
            <div className="flex items-center gap-2.5">
              <h1 className="text-sm font-semibold tracking-tight text-zinc-50 sm:text-[15px]">SentinelOps</h1>
              <span className="hidden rounded-md border border-white/[0.08] bg-white/[0.03] px-2 py-0.5 font-mono text-[10px] font-medium uppercase tracking-wider text-zinc-400 sm:inline-flex">
                AIOps Console
              </span>
            </div>
          </div>

          <nav
            aria-label="主导航"
            className="flex items-center gap-1 rounded-xl border border-white/[0.08] bg-[#111113]/90 p-1 text-xs"
          >
            {NAV_ITEMS.map(({ key, label, icon: Icon }) => {
              const active = tab === key;
              return (
                <button
                  key={key}
                  onClick={() => setTab(key)}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition-all ${
                    active
                      ? 'bg-white/[0.09] text-white shadow-sm ring-1 ring-white/[0.12]'
                      : 'text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-200'
                  }`}
                >
                  <Icon className={`h-3.5 w-3.5 ${active ? 'text-indigo-300' : 'text-zinc-500'}`} />
                  <span>{label}</span>
                </button>
              );
            })}
          </nav>

          <div className="flex items-center gap-2">
            {health.ok && health.langsmith && (
              <div
                className={`hidden items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium sm:inline-flex ${
                  health.langsmith.enabled
                    ? 'border-sky-500/30 bg-sky-500/10 text-sky-300'
                    : 'border-white/[0.08] bg-white/[0.03] text-zinc-400'
                }`}
                title={`LangSmith project: ${health.langsmith.project}`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    health.langsmith.enabled ? 'bg-sky-400' : 'bg-zinc-500'
                  }`}
                />
                <span>
                  {health.langsmith.enabled
                    ? `LangSmith: ${health.langsmith.project}`
                    : 'LangSmith: Off'}
                </span>
              </div>
            )}
            <div
              className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-[11px] font-medium tabular-nums ${
                health.checking
                  ? 'border-white/[0.08] bg-white/[0.03] text-zinc-400'
                  : health.ok
                    ? 'border-emerald-500/25 bg-emerald-500/[0.08] text-emerald-300'
                    : 'border-rose-500/30 bg-rose-500/[0.08] text-rose-300'
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  health.checking
                    ? 'bg-zinc-400'
                    : health.ok
                      ? 'animate-pulse-dot bg-emerald-400'
                      : 'bg-rose-400'
                }`}
              />
              <span>
                {health.checking
                  ? 'Connecting...'
                  : health.ok
                    ? `${health.mcpCount} MCP Ready`
                    : 'Backend Offline'}
              </span>
            </div>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1480px] px-4 py-6 sm:px-6">
        {tab === 'warroom' && <WarRoomTab />}
        {tab === 'knowledge' && <KnowledgeLabTab />}
        {tab === 'benchmarks' && <BenchmarksTab />}
        {tab === 'audit' && <AuditLogTab />}
      </main>
    </div>
  );
}
