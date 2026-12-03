import type {
  AuditLogsResponse,
  AutoTriageStatus,
  BenchmarksReportsMap,
  HealthResponse,
  IncidentDetail,
  IncidentSummaryRow,
  KnowledgeSearchResponse,
  LiveTelemetry,
  PostmortemDraft,
  PublishRunbookResponse,
  RunbookListResponse,
  SSEEventItem,
} from '../types';

/** 可选内部鉴权 Token，通过 Vite 环境变量注入请求头 `X-Internal-Token`。 */
const OPTIONAL_TOKEN = (import.meta.env.VITE_INTERNAL_TOKEN as string | undefined)?.trim();

/**
 * 统一封装 `/api` HTTP 请求：自动注入内部鉴权头与 JSON Content-Type，并在非 2xx 时抛出错误文本。
 */
async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {});
  if (OPTIONAL_TOKEN && !headers.has('X-Internal-Token')) {
    headers.set('X-Internal-Token', OPTIONAL_TOKEN);
  }
  if (init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const resp = await fetch(`/api${path}`, { ...init, headers });
  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(text || `HTTP ${resp.status}`);
  }
  return (await resp.json()) as T;
}

/** 获取后端服务健康状态、已挂载 MCP 服务列表与 LangSmith 追踪状态。 */
export function fetchHealth(): Promise<HealthResponse> {
  return apiFetch('/health');
}

/** 按动作、结果或工单 ID 过滤查询 PostgreSQL 安全审计日志。 */
export function fetchAuditLogs(filters?: {
  limit?: number;
  action?: string;
  outcome?: string;
  incident_id?: string;
}): Promise<AuditLogsResponse> {
  const params = new URLSearchParams();
  if (filters?.limit) params.set('limit', String(filters.limit));
  if (filters?.action) params.set('action', filters.action);
  if (filters?.outcome) params.set('outcome', filters.outcome);
  if (filters?.incident_id) params.set('incident_id', filters.incident_id);
  const qs = params.toString();
  return apiFetch(`/audit/logs${qs ? `?${qs}` : ''}`);
}

/** 拉取靶场服务实时遥测（Prometheus 指标、告警、运行态开关、PG 锁）。 */
export function fetchLiveTelemetry(): Promise<LiveTelemetry> {
  return apiFetch('/telemetry/live');
}

/** 向靶场注入指定故障场景，默认附带突发压测流量。 */
export function injectFault(faultId: string, triggerTraffic = true): Promise<Record<string, unknown>> {
  return apiFetch(`/chaos/inject/${encodeURIComponent(faultId)}`, {
    method: 'POST',
    body: JSON.stringify({ trigger_traffic: triggerTraffic }),
  });
}

/** 复位靶场全部混沌故障开关并清理阻塞态。 */
export function resetFaults(): Promise<Record<string, unknown>> {
  return apiFetch('/chaos/reset', { method: 'POST' });
}

/** 获取历史故障排障工单摘要列表。 */
export function listIncidents(): Promise<{ incidents: IncidentSummaryRow[] }> {
  return apiFetch('/incidents');
}

/** 将新故障工单入队至 Redis Stream，支持通过 `request_id` 实现幂等重放。 */
export function enqueueIncident(payload: {
  incident_id: string;
  request_id: string;
  title: string;
  description: string;
  service?: string;
  severity_hint?: 'P1' | 'P2' | 'P3';
}): Promise<{ incident_id: string; status: string; idempotent_replay: boolean }> {
  return apiFetch('/incidents/enqueue', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/** 查询单个故障工单的完整状态、证据链、根因裁决与复检详情。 */
export function getIncident(incidentId: string): Promise<IncidentDetail> {
  return apiFetch(`/incidents/${encodeURIComponent(incidentId)}`);
}

/** 提交 HITL 人工审批决定（批准执行白名单自愈或拒绝变更）并恢复图执行。 */
export function approveIncident(
  incidentId: string,
  decision: { approved: boolean; approved_by: string; comment: string },
): Promise<IncidentDetail> {
  return apiFetch(`/incidents/${encodeURIComponent(incidentId)}/approve`, {
    method: 'POST',
    body: JSON.stringify(decision),
  });
}

/** 调用 Hybrid RAG 检索引擎查询匹配 Runbook，支持切换检索与重排模式。 */
export function searchKnowledge(payload: {
  query: string;
  top_k: number;
  mode: string;
  category?: string;
}): Promise<KnowledgeSearchResponse> {
  return apiFetch('/knowledge/search', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/** 获取 Phase 2 / Phase 5 离线与端到端评测报告汇总。 */
export function fetchBenchmarks(): Promise<{ verification_dir: string; reports: BenchmarksReportsMap }> {
  return apiFetch('/benchmarks/summary');
}

/** 列出当前 Runbook 语料库中的基线文档与复盘沉淀文档元数据。 */
export function listKnowledgeRunbooks(): Promise<RunbookListResponse> {
  return apiFetch('/knowledge/runbooks');
}

/** 基于已排查工单的根因与证据链起草 Postmortem Runbook 草案。 */
export function draftIncidentPostmortem(incidentId: string, useLlm = true): Promise<PostmortemDraft> {
  return apiFetch(`/incidents/${encodeURIComponent(incidentId)}/postmortem/draft`, {
    method: 'POST',
    body: JSON.stringify({ use_llm: useLlm }),
  });
}

/** 审核并发布复盘 Runbook 至知识库，热更新 BM25 与 pgvector 索引。 */
export function publishKnowledgeRunbook(payload: {
  doc_id: string;
  category: string;
  title: string;
  symptoms: string[];
  root_cause_signals: string[];
  remediation_steps: string[];
  safe_actions: string[];
  content: string;
  keywords: string[];
  reviewed_by: string;
  version: string;
  source_incident_id?: string | null;
}): Promise<PublishRunbookResponse> {
  return apiFetch('/knowledge/runbooks', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/** 删除已沉淀的复盘 Runbook 并同步清理在线检索索引。 */
export function deleteKnowledgeRunbook(docId: string): Promise<{ deleted: boolean; doc_id: string; corpus_size: number }> {
  return apiFetch(`/knowledge/runbooks/${encodeURIComponent(docId)}`, {
    method: 'DELETE',
  });
}

/** 获取后台自动告警巡检守护进程的运行状态与冷却信息。 */
export function fetchAutoTriageStatus(): Promise<AutoTriageStatus> {
  return apiFetch('/auto-triage/status');
}

/** 开启或关闭后台自动告警巡检。 */
export function toggleAutoTriage(enabled: boolean): Promise<AutoTriageStatus> {
  return apiFetch('/auto-triage/toggle', {
    method: 'POST',
    body: JSON.stringify({ enabled }),
  });
}

/**
 * 订阅指定工单的 SSE 实时排查事件流：
 * 使用 `fetch` 流式读取并携带 `Last-Event-ID`（与 `after` 查询参数）实现断线续传与增量回放。
 */
export async function streamIncidentEvents(
  incidentId: string,
  afterSeq: number,
  onEvent: (event: SSEEventItem) => void,
  signal?: AbortSignal,
): Promise<void> {
  const headers: Record<string, string> = {
    'Last-Event-ID': String(afterSeq),
  };
  if (OPTIONAL_TOKEN) {
    headers['X-Internal-Token'] = OPTIONAL_TOKEN;
  }
  const resp = await fetch(`/api/incidents/${encodeURIComponent(incidentId)}/events?after=${afterSeq}`, {
    headers,
    signal,
  });
  if (!resp.ok || !resp.body) {
    throw new Error(`SSE stream failed (${resp.status})`);
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';

  /** 解析单个双换行分隔的 SSE 帧并回调 `onEvent`。 */
  const flushFrame = (frame: string) => {
    const lines = frame.split(/\r?\n/);
    const dataLines: string[] = [];
    for (const line of lines) {
      if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trimStart());
      }
    }
    if (dataLines.length > 0) {
      const parsed = JSON.parse(dataLines.join('\n')) as SSEEventItem;
      onEvent(parsed);
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      if (buffer.trim()) {
        flushFrame(buffer);
      }
      break;
    }
    buffer += decoder.decode(value, { stream: true });
    let idx = buffer.indexOf('\n\n');
    while (idx !== -1) {
      const frame = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      if (frame.trim()) {
        flushFrame(frame);
      }
      idx = buffer.indexOf('\n\n');
    }
  }
}
