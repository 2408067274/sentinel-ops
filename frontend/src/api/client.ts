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

const OPTIONAL_TOKEN = (import.meta.env.VITE_INTERNAL_TOKEN as string | undefined)?.trim();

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

export function fetchHealth(): Promise<HealthResponse> {
  return apiFetch('/health');
}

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

export function fetchLiveTelemetry(): Promise<LiveTelemetry> {
  return apiFetch('/telemetry/live');
}

export function injectFault(faultId: string, triggerTraffic = true): Promise<Record<string, unknown>> {
  return apiFetch(`/chaos/inject/${encodeURIComponent(faultId)}`, {
    method: 'POST',
    body: JSON.stringify({ trigger_traffic: triggerTraffic }),
  });
}

export function resetFaults(): Promise<Record<string, unknown>> {
  return apiFetch('/chaos/reset', { method: 'POST' });
}

export function listIncidents(): Promise<{ incidents: IncidentSummaryRow[] }> {
  return apiFetch('/incidents');
}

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

export function getIncident(incidentId: string): Promise<IncidentDetail> {
  return apiFetch(`/incidents/${encodeURIComponent(incidentId)}`);
}

export function approveIncident(
  incidentId: string,
  decision: { approved: boolean; approved_by: string; comment: string },
): Promise<IncidentDetail> {
  return apiFetch(`/incidents/${encodeURIComponent(incidentId)}/approve`, {
    method: 'POST',
    body: JSON.stringify(decision),
  });
}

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

export function fetchBenchmarks(): Promise<{ verification_dir: string; reports: BenchmarksReportsMap }> {
  return apiFetch('/benchmarks/summary');
}

export function listKnowledgeRunbooks(): Promise<RunbookListResponse> {
  return apiFetch('/knowledge/runbooks');
}

export function draftIncidentPostmortem(incidentId: string, useLlm = true): Promise<PostmortemDraft> {
  return apiFetch(`/incidents/${encodeURIComponent(incidentId)}/postmortem/draft`, {
    method: 'POST',
    body: JSON.stringify({ use_llm: useLlm }),
  });
}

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

export function deleteKnowledgeRunbook(docId: string): Promise<{ deleted: boolean; doc_id: string; corpus_size: number }> {
  return apiFetch(`/knowledge/runbooks/${encodeURIComponent(docId)}`, {
    method: 'DELETE',
  });
}

export function fetchAutoTriageStatus(): Promise<AutoTriageStatus> {
  return apiFetch('/auto-triage/status');
}

export function toggleAutoTriage(enabled: boolean): Promise<AutoTriageStatus> {
  return apiFetch('/auto-triage/toggle', {
    method: 'POST',
    body: JSON.stringify({ enabled }),
  });
}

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
