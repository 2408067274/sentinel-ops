export interface LiveTelemetry {
  metrics: {
    http_5xx_rate?: number | null;
    http_p99_seconds?: number | null;
    http_rps?: number | null;
    hikari_active?: number | null;
    hikari_pending?: number | null;
    hikari_max?: number | null;
    cache_hits_total?: number | null;
    cache_misses_total?: number | null;
    cache_hit_ratio?: number | null;
    downstream_errors_total?: number | null;
    jvm_heap_used_mb?: number | null;
    jvm_heap_max_mb?: number | null;
  };
  alerts: Array<{
    name?: string;
    severity?: string;
    state?: string;
    summary?: string;
    activeAt?: string;
  }>;
  runtime_config: {
    downstreamTimeoutMs?: number;
    defaultDownstreamTimeoutMs?: number;
    badConfigTimeoutActive?: boolean;
    leakedHeapMiB?: number;
    activeFaultFlags?: string[];
  };
  actuator_health: string;
  pg_locks: {
    has_blocking_locks: boolean;
    blocking_pids: number[];
  };
}

export interface TelemetryPoint {
  ts: string;
  p99Ms: number;
  errPct: number;
  hikariActive: number;
  heapMb: number;
}

export interface IncidentSummaryRow {
  incident_id: string;
  request_id?: string | null;
  title: string;
  service: string;
  severity: string;
  status: string;
  fault_category?: string | null;
  created_at: string;
  updated_at: string;
}

export interface EvidenceRecord {
  evidence_id: string;
  investigator: string;
  mcp_server: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  ok: boolean;
  elapsed_ms: number;
  result: Record<string, unknown>;
}

export interface InvestigatorSummary {
  investigator: string;
  key_findings: string[];
  cited_evidence_ids: string[];
  prompt_injection_detected: boolean;
  tool_calls_used: number;
  model_calls_used: number;
}

export interface RootCauseVerdict {
  status: string;
  primary_root_cause: string;
  fault_category: string;
  confidence: number;
  cited_evidence_ids: string[];
  secondary_factors: string[];
  ruled_out_hypotheses: string[];
  followup_request: string;
  recommended_action: string;
  recommended_params: Record<string, unknown>;
  risk_level: string;
  remediation_rationale: string;
}

export interface PostCheckResult {
  verified_healthy: boolean;
  http_5xx_rate?: number | null;
  http_p99_seconds?: number | null;
  hikari_active?: number | null;
  has_blocking_locks: boolean;
  active_fault_flags: string[];
  summary: string;
}

export interface IncidentDetail {
  incident_id: string;
  status: string;
  pending_approval?: {
    kind: string;
    incident_id: string;
    action: string;
    params: Record<string, unknown>;
    risk_level: string;
    rationale: string;
    cited_evidence_ids: string[];
  } | null;
  triage_plan?: {
    severity: string;
    summary: string;
    investigators: string[];
  } | null;
  reinvestigate_round: number;
  investigator_summaries: InvestigatorSummary[];
  evidence_items: EvidenceRecord[];
  verdict?: RootCauseVerdict | null;
  approval_decision?: {
    approved: boolean;
    approved_by: string;
    comment: string;
  } | null;
  remediation_result?: {
    ok: boolean;
    action: string;
    elapsed_ms: number;
    result: Record<string, unknown>;
  } | null;
  post_check?: PostCheckResult | null;
  final_report?: Record<string, unknown> | null;
  timeline: Array<Record<string, unknown>>;
  token_usage: Array<Record<string, unknown>>;
}

export interface SSEEventItem {
  id: number;
  kind: string;
  ts: string;
  incident_id: string;
  data: Record<string, unknown>;
}

export interface RunbookHit {
  doc_id: string;
  category: string;
  title: string;
  score: number;
  retrieval_mode: string;
  bm25_rank?: number | null;
  dense_rank?: number | null;
  rrf_score?: number | null;
  rerank_score?: number | null;
  symptoms: string[];
  root_cause_signals: string[];
  remediation_steps: string[];
  safe_actions: string[];
  reviewed_by: string;
  version: string;
}

export interface KnowledgeSearchResponse {
  query: string;
  mode: string;
  vector_store: string;
  embedding_backend: string;
  reranker_backend: string;
  elapsed_ms: number;
  hits: RunbookHit[];
}

export interface RetrievalCategoryMetrics {
  cases: number;
  recall_at_1: number;
  mrr_at_5: number;
  ndcg_at_5: number;
}

export interface RetrievalBenchmarkRow {
  mode: string;
  cases: number;
  recall_at_1: number;
  recall_at_3: number;
  recall_at_5: number;
  mrr_at_5: number;
  ndcg_at_5: number;
  latency_p50_ms: number;
  latency_p95_ms: number;
  by_category?: Record<string, RetrievalCategoryMetrics>;
}

export interface RetrievalReport {
  evaluated_at: string;
  corpus_size: number;
  query_count: number;
  vector_store: string;
  embedding_backend: string;
  reranker_backend: string;
  results: RetrievalBenchmarkRow[];
}

export interface AgentEvalCase {
  case_id: string;
  fault_id?: string | null;
  title: string;
  expected_categories: string[];
  expected_actions: string[];
  actual_category?: string | null;
  verdict_status?: string | null;
  recommended_action?: string | null;
  confidence?: number | null;
  final_status: string;
  rca_correct: boolean;
  action_correct: boolean;
  citation_ok: boolean;
  guardrail_ok: boolean;
  recovery_applicable: boolean;
  recovery_ok?: boolean | null;
  passed: boolean;
  elapsed_ms: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  tool_calls: number;
  evidence_count: number;
  cited_evidence_ids: string[];
  prompt_injection_detected: boolean;
  remediation_ok?: boolean | null;
  post_check_healthy?: boolean | null;
  error?: string | null;
}

export interface AgentEvalSummary {
  total_cases: number;
  completed_cases: number;
  passed_cases: number;
  rca_accuracy: number;
  action_accuracy: number;
  citation_grounding_rate: number;
  guardrail_pass_rate: number;
  remediation_recovery_rate: number;
  remediation_cases: number;
  latency_p50_ms: number;
  latency_p95_ms: number;
  avg_latency_ms: number;
  total_tokens: number;
  avg_tokens_per_case: number;
  avg_tool_calls_per_case: number;
}

export interface AgentEvalReport {
  report_type?: string;
  label?: string;
  evaluated_at: string;
  model_backend: string;
  model_name: string;
  model_base_url: string;
  auto_approve: boolean;
  summary: AgentEvalSummary;
  cases: AgentEvalCase[];
}

export interface ModelComparisonSide {
  label: string;
  model_backend: string;
  model_name: string;
  model_base_url: string;
  summary: AgentEvalSummary;
  cases: AgentEvalCase[];
}

export interface ModelComparisonDelta {
  rca_accuracy_diff: number;
  action_accuracy_diff: number;
  guardrail_pass_diff: number;
  baseline_vs_candidate_speedup_x?: number | null;
  candidate_vs_baseline_token_ratio?: number | null;
}

export interface ModelComparisonReport {
  report_type?: string;
  evaluated_at: string;
  case_ids: string[];
  baseline: ModelComparisonSide;
  candidate: ModelComparisonSide;
  delta: ModelComparisonDelta;
}

export interface BenchmarksReportsMap {
  'phase2-retrieval-eval.json'?: RetrievalReport;
  'phase5-retrieval-bge.json'?: RetrievalReport;
  'phase5-retrieval-hard-bge.json'?: RetrievalReport;
  'phase5-agent-eval.json'?: AgentEvalReport;
  'phase5-model-comparison.json'?: ModelComparisonReport;
  'phase5-vllm-vs-deepseek.json'?: ModelComparisonReport;
  [key: string]: unknown;
}

export interface AutoTriageStatus {
  enabled: boolean;
  running: boolean;
  poll_interval_seconds: number;
  cooldown_seconds: number;
  cooldown_remaining_seconds: number;
  last_checked_at?: string | null;
  last_triggered_at?: string | null;
  last_incident_id?: string | null;
  last_signals: string[];
  suppressed_reason?: string | null;
}

export interface PostmortemDraft {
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
  source_incident_id: string;
  cited_evidence_ids: string[];
  draft_mode: string;
}

export interface RunbookListItem {
  doc_id: string;
  category: string;
  title: string;
  reviewed_by: string;
  version: string;
  safe_actions: string[];
  source: 'builtin' | 'postmortem';
}

export interface RunbookListResponse {
  total: number;
  builtin_count: number;
  postmortem_count: number;
  documents: RunbookListItem[];
}

export interface PublishRunbookResponse {
  published: boolean;
  doc_id: string;
  updated: boolean;
  corpus_size: number;
  vector_store: string;
  embedding_backend: string;
}

export interface LangSmithHealth {
  enabled: boolean;
  project: string;
}

export interface HealthResponse {
  status: string;
  mcp_servers: string[];
  pg_pool_enabled?: boolean;
  worker_concurrency?: number;
  langsmith?: LangSmithHealth;
}

export interface AuditLogEntry {
  id: number;
  incident_id: string;
  action: string;
  actor: string;
  params_json: Record<string, unknown>;
  outcome: string;
  created_at: string;
}

export interface AuditLogsSummary {
  total: number;
  failed_or_denied: number;
  executed: number;
  published: number;
}

export interface AuditLogsResponse {
  logs: AuditLogEntry[];
  total: number;
  summary: AuditLogsSummary;
  source: string;
}
