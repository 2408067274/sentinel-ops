import { Activity, Database, Gauge, Lock } from 'lucide-react';
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { LiveTelemetry, TelemetryPoint } from '../../types';

/** TelemetryBento 组件入参。 */
interface TelemetryBentoProps {
  telemetry: LiveTelemetry | null;
  series: TelemetryPoint[];
}

/**
 * 实时遥测 Bento 指标网格：展示 5xx 错误率、P99 延迟、HikariCP 连接池、PG 锁状态及双轴实时趋势图。
 */
export default function TelemetryBento({ telemetry, series }: TelemetryBentoProps) {
  const errRatePct = (telemetry?.metrics.http_5xx_rate || 0) * 100;
  const p99Ms = Math.round((telemetry?.metrics.http_p99_seconds || 0) * 1000);
  const hikariActive = telemetry?.metrics.hikari_active ?? 0;
  const hikariMax = telemetry?.metrics.hikari_max ?? 10;
  const hikariPct = hikariMax > 0 ? Math.min(100, Math.round((hikariActive / hikariMax) * 100)) : 0;
  const hitRatioPct =
    telemetry?.metrics.cache_hit_ratio != null ? `${(telemetry.metrics.cache_hit_ratio * 100).toFixed(1)}%` : '--';
  const heapUsedMb = Math.round(telemetry?.metrics.jvm_heap_used_mb || 0);

  return (
    <section className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      <div className="grid grid-cols-2 gap-3 lg:col-span-5">
        <div className="surface-card surface-card-hover rounded-2xl p-4">
          <div className="flex items-center justify-between text-[11px] font-medium text-zinc-400">
            <span>HTTP 5xx 错误率</span>
            <Activity className={`h-3.5 w-3.5 ${errRatePct > 1 ? 'text-rose-400' : 'text-zinc-500'}`} />
          </div>
          <div
            className={`mt-2 font-mono text-2xl font-semibold tracking-tight tabular-nums ${
              errRatePct > 1 ? 'text-rose-300' : 'text-zinc-50'
            }`}
          >
            {errRatePct.toFixed(1)}%
          </div>
          <div className="mt-1 text-[11px] text-zinc-500">
            目标服务：<span className="font-mono text-zinc-400">{telemetry?.actuator_health || 'CHECKING'}</span>
          </div>
        </div>

        <div className="surface-card surface-card-hover rounded-2xl p-4">
          <div className="flex items-center justify-between text-[11px] font-medium text-zinc-400">
            <span>P99 响应延迟</span>
            <Gauge className={`h-3.5 w-3.5 ${p99Ms > 1000 ? 'text-amber-400' : 'text-indigo-300'}`} />
          </div>
          <div
            className={`mt-2 font-mono text-2xl font-semibold tracking-tight tabular-nums ${
              p99Ms > 1500 ? 'text-rose-300' : p99Ms > 500 ? 'text-amber-300' : 'text-zinc-50'
            }`}
          >
            {p99Ms} <span className="text-xs font-normal text-zinc-400">ms</span>
          </div>
          <div className="mt-1 font-mono text-[11px] text-zinc-500 tabular-nums">
            RPS {telemetry?.metrics.http_rps != null ? telemetry.metrics.http_rps.toFixed(1) : '--'}
          </div>
        </div>

        <div className="surface-card surface-card-hover rounded-2xl p-4">
          <div className="flex items-center justify-between text-[11px] font-medium text-zinc-400">
            <span>HikariCP 连接池</span>
            <Database className={`h-3.5 w-3.5 ${hikariPct >= 80 ? 'text-rose-400' : 'text-zinc-500'}`} />
          </div>
          <div className="mt-2 font-mono text-2xl font-semibold tracking-tight text-zinc-50 tabular-nums">
            {hikariActive}
            <span className="text-sm font-normal text-zinc-500"> / {hikariMax}</span>
          </div>
          <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
            <div
              className={`h-full rounded-full transition-all duration-300 ${
                hikariPct >= 80 ? 'bg-rose-400' : hikariPct >= 50 ? 'bg-amber-400' : 'bg-indigo-400'
              }`}
              style={{ width: `${hikariPct}%` }}
            />
          </div>
        </div>

        <div className="surface-card surface-card-hover rounded-2xl p-4">
          <div className="flex items-center justify-between text-[11px] font-medium text-zinc-400">
            <span>PostgreSQL 锁 & 运行态</span>
            <Lock className={`h-3.5 w-3.5 ${telemetry?.pg_locks.has_blocking_locks ? 'text-rose-400' : 'text-emerald-400'}`} />
          </div>
          <div className="mt-2 flex items-center gap-2">
            {telemetry?.pg_locks.has_blocking_locks ? (
              <span className="inline-flex items-center gap-1.5 font-mono text-sm font-semibold text-rose-300 tabular-nums">
                <span className="animate-pulse-dot h-2 w-2 rounded-full bg-rose-400" />
                PID {telemetry.pg_locks.blocking_pids.join(', ')}
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-emerald-300">
                <span className="h-2 w-2 rounded-full bg-emerald-400" />
                无阻塞锁
              </span>
            )}
          </div>
          <div className="mt-2 flex items-center justify-between font-mono text-[11px] text-zinc-500 tabular-nums">
            <span>Cache {hitRatioPct}</span>
            <span>Heap {heapUsedMb}MB</span>
          </div>
        </div>
      </div>

      <div className="surface-card rounded-2xl p-4 sm:p-5 lg:col-span-7">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-zinc-100">order-service 实时遥测趋势</h2>
            <p className="text-[11px] text-zinc-500">每 4 秒同步 Prometheus P99 延迟（左轴 ms）与 HTTP 5xx 错误率（右轴 %）</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {telemetry?.alerts && telemetry.alerts.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5">
                {telemetry.alerts.slice(0, 3).map((al, idx) => (
                  <span
                    key={`${al.name || 'alert'}-${idx}`}
                    className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 font-mono text-[10px] font-medium ${
                      al.severity === 'critical'
                        ? 'border-rose-500/35 bg-rose-500/15 text-rose-200'
                        : 'border-amber-500/35 bg-amber-500/15 text-amber-200'
                    }`}
                  >
                    <span className="animate-pulse-dot h-1.5 w-1.5 rounded-full bg-current" />
                    {al.name || 'Alert'}
                  </span>
                ))}
              </div>
            )}
            <div className="flex items-center gap-3 text-[11px] text-zinc-400">
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-indigo-400" />
                P99 (ms)
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-rose-400" />
                5xx (%)
              </span>
            </div>
          </div>
        </div>

        <div className="h-44 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={series}>
              <defs>
                <linearGradient id="p99Grad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#818cf8" stopOpacity={0.28} />
                  <stop offset="95%" stopColor="#818cf8" stopOpacity={0.0} />
                </linearGradient>
                <linearGradient id="errGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#fb7185" stopOpacity={0.28} />
                  <stop offset="95%" stopColor="#fb7185" stopOpacity={0.0} />
                </linearGradient>
              </defs>
              <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
              <XAxis dataKey="ts" axisLine={false} tickLine={false} tick={{ fontSize: 10, fill: '#71717a' }} />
              <YAxis
                yAxisId="latency"
                orientation="left"
                axisLine={false}
                tickLine={false}
                width={42}
                tick={{ fontSize: 10, fill: '#818cf8' }}
              />
              <YAxis
                yAxisId="err"
                orientation="right"
                axisLine={false}
                tickLine={false}
                width={36}
                domain={[0, 'auto']}
                tick={{ fontSize: 10, fill: '#fb7185' }}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: '#111114',
                  borderColor: 'rgba(255,255,255,0.12)',
                  borderRadius: '12px',
                  fontSize: '12px',
                  color: '#f4f4f5',
                }}
              />
              <Area
                yAxisId="latency"
                type="monotone"
                dataKey="p99Ms"
                name="P99 (ms)"
                stroke="#818cf8"
                strokeWidth={2}
                fill="url(#p99Grad)"
              />
              <Area
                yAxisId="err"
                type="monotone"
                dataKey="errPct"
                name="5xx (%)"
                stroke="#fb7185"
                strokeWidth={2}
                fill="url(#errGrad)"
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      </div>
    </section>
  );
}
