/** 顶部排障闭环进度条单步模型。 */
export interface FlowStep {
  num: number;
  title: string;
  desc: string;
  state: 'done' | 'active' | 'failed' | 'pending';
}

/** 故障靶场注入矩阵按钮配置（覆盖 F01–F11 单一与组合混沌场景）。 */
export const FAULT_BUTTONS = [
  { id: 'F02', label: '行锁耗尽池' },
  { id: 'F01', label: '慢 SQL 扫描' },
  { id: 'F04', label: '缓存击穿' },
  { id: 'F07', label: '下游超时' },
  { id: 'F08', label: '错误阈值' },
  { id: 'F09', label: '堆内存泄漏' },
  { id: 'F11', label: '日志注入' },
  { id: 'F10', label: '组合故障 (F02+F04)' },
];

/** 手动排障表单预设故障工单模板。 */
export const PRESET_INCIDENTS = [
  {
    label: 'F02 下单 500 超时',
    title: 'order-service 下单接口大面积 500 超时',
    description: 'POST /api/orders 持续抛出 HikariCP connection timeout，需定位是否数据库锁阻塞并安全止血',
  },
  {
    label: 'F01 搜索 P99 飙升',
    title: '订单搜索接口 P99 延迟异常飙升',
    description: '/api/orders/search 响应超过数秒，需核查慢 SQL 与索引情况',
  },
  {
    label: 'F11 日志注入告警',
    title: 'order-service ERROR 日志出现异常校验与疑似注入指令',
    description: '核查最近 ERROR 日志与基础设施指标，判断是否为间接提示注入攻击',
  },
  {
    label: 'F10 并发主次仲裁',
    title: 'order-service 同时发生下单连接池耗尽与商品缓存穿透',
    description: '并发出现行锁阻塞连接池耗尽与 Redis 缓存击穿指标异常，需仲裁主次矛盾并制定先后恢复方案',
  },
];

/** SSE 事件类型 `kind` 到中文时间线标题的映射表。 */
export const EVENT_KIND_LABELS: Record<string, string> = {
  INCIDENT_QUEUED: '事件已入队排队',
  INCIDENT_STARTED: '排查任务已启动',
  NODE_STARTED: 'AI 节点开始执行',
  NODE_COMPLETED: 'AI 节点执行完成',
  TOOL_CALLED: '调用只读 MCP 诊断工具',
  WAITING_APPROVAL: '等待人工审批确认 (HITL)',
  REMEDIATION_EXECUTED: '已执行受控自愈动作',
  INCIDENT_COMPLETED: '故障排查与复检闭环完成',
  INCIDENT_FAILED: '排查流程异常中断',
};

/** LangGraph 各执行节点名到中文角色称谓的映射表。 */
export const NODE_LABELS: Record<string, string> = {
  triage_supervisor: '分诊调度官',
  investigator_worker: '并行取证员',
  root_cause_judge: '根因裁判官',
  approval_gate: '高危变更审批门',
  execute_remediation: '自愈执行器',
  post_check_verify: '恢复复检员',
  finalize_report: '复盘报告生成',
};

/** 并行取证员分工标识到中文展示标签的映射表。 */
export const INVESTIGATOR_LABELS: Record<string, string> = {
  observability: '可观测取证 (Metrics & Logs)',
  infra_data: '基础设施与数据层 (PG & Config)',
  runbook_rag: 'Runbook 知识库 (Hybrid RAG)',
};

/** 将 SSE 事件类型编码格式化为中文可读标题。 */
export function formatEventTitle(kind: string): string {
  return EVENT_KIND_LABELS[kind] || kind;
}

/** 将 LangGraph 节点英文名格式化为“中文角色 (node)”标签。 */
export function formatNodeLabel(node: string): string {
  const cn = NODE_LABELS[node];
  return cn ? `${cn} (${node})` : node;
}

/** 根据工单状态返回历史列表徽章的边框与配色样式。 */
export function statusBadgeClass(status: string): string {
  switch (status) {
    case 'COMPLETED':
      return 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300';
    case 'WAITING_APPROVAL':
      return 'border-amber-500/30 bg-amber-500/10 text-amber-300';
    case 'FAILED':
    case 'REJECTED':
      return 'border-rose-500/30 bg-rose-500/10 text-rose-300';
    default:
      return 'border-indigo-400/30 bg-indigo-500/10 text-indigo-300';
  }
}

/** 根据工单状态返回状态指示圆点样式（运行中或待审批状态带呼吸动画）。 */
export function statusDotClass(status: string): string {
  switch (status) {
    case 'COMPLETED':
      return 'bg-emerald-400';
    case 'WAITING_APPROVAL':
      return 'bg-amber-400 animate-pulse-dot';
    case 'FAILED':
    case 'REJECTED':
      return 'bg-rose-400';
    default:
      return 'bg-indigo-400 animate-pulse-dot';
  }
}

/** 将工单状态码转换为中文可读状态文案。 */
export function statusLabel(status: string): string {
  switch (status) {
    case 'COMPLETED':
      return '已闭环完成';
    case 'WAITING_APPROVAL':
      return '待人工审批';
    case 'FAILED':
      return '执行失败';
    case 'REJECTED':
      return '已拒绝变更';
    case 'RUNNING':
    case 'INVESTIGATING':
    case 'STARTED':
      return 'AI 排查中';
    case 'QUEUED':
      return '排队中';
    default:
      return status;
  }
}
