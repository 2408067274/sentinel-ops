import type { IncidentDetail } from '../../types';
import { formatNodeLabel, statusLabel } from './constants';

/** 单个 Agent 节点的 Token 消耗明细行。 */
export interface TokenCallRow {
  node: string;
  label: string;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
}

/** 单次工单排查的模型调用总次数、Token 合计与估算美元费用。 */
export interface TokenUsageSummary {
  rows: TokenCallRow[];
  totalCalls: number;
  promptTokens: number;
  completionTokens: number;
  totalTokens: number;
  estimatedCostUsd: number;
}

/**
 * 汇总工单各 LangGraph 节点的模型 Token 消耗，并按 DeepSeek/OpenAI 兼容单价估算总费用。
 */
export function summarizeTokenUsage(tokenUsage: Array<Record<string, unknown>> | undefined): TokenUsageSummary {
  const rows: TokenCallRow[] = [];
  let promptTokens = 0;
  let completionTokens = 0;
  let totalTokens = 0;

  for (const item of tokenUsage || []) {
    const node = typeof item.node === 'string' && item.node.trim() ? item.node : 'unknown_node';
    const prompt = Number(item.prompt_tokens ?? 0) || 0;
    const completion = Number(item.completion_tokens ?? 0) || 0;
    const total = Number(item.total_tokens ?? prompt + completion) || 0;
    promptTokens += prompt;
    completionTokens += completion;
    totalTokens += total;
    rows.push({
      node,
      label: formatNodeLabel(node),
      prompt_tokens: prompt,
      completion_tokens: completion,
      total_tokens: total,
    });
  }

  // Standard DeepSeek / OpenAI-compatible approximate token cost estimate ($0.28 / 1M in, $0.42 / 1M out)
  const estimatedCostUsd = (promptTokens / 1_000_000) * 0.28 + (completionTokens / 1_000_000) * 0.42;

  return {
    rows,
    totalCalls: rows.length,
    promptTokens,
    completionTokens,
    totalTokens,
    estimatedCostUsd,
  };
}

/**
 * 将工单裁决、取证汇总、自愈复检与 Token 成本序列化为标准 Markdown 故障复盘报告。
 */
export function buildIncidentMarkdownReport(detail: IncidentDetail): string {
  const lines: string[] = [];
  const verdict = detail.verdict;
  const plan = detail.triage_plan;
  const tokenSummary = summarizeTokenUsage(detail.token_usage);

  lines.push(`# SentinelOps 故障复盘报告 — ${detail.incident_id}`);
  lines.push('');
  lines.push(`- **Incident ID**: \`${detail.incident_id}\``);
  lines.push(`- **当前状态**: ${statusLabel(detail.status)} (\`${detail.status}\`)`);
  if (plan?.severity) {
    lines.push(`- **严重等级**: ${plan.severity}`);
  }
  if (plan?.summary) {
    lines.push(`- **分诊摘要**: ${plan.summary}`);
  }
  lines.push('');

  if (verdict) {
    lines.push('## 1. Root Cause Judge 裁决');
    lines.push('');
    lines.push(`- **主因分类**: \`${verdict.fault_category}\``);
    lines.push(`- **置信度**: ${Math.round(verdict.confidence * 100)}%`);
    lines.push(`- **根因结论**: ${verdict.primary_root_cause}`);
    lines.push(
      `- **推荐处置**: \`${verdict.recommended_action}\` (风险等级: \`${verdict.risk_level}\`, 参数: \`${JSON.stringify(verdict.recommended_params || {})}\`)`,
    );
    if (verdict.remediation_rationale) {
      lines.push(`- **处置依据**: ${verdict.remediation_rationale}`);
    }
    lines.push(
      `- **核心证据 ID**: ${verdict.cited_evidence_ids.map((id) => `\`${id}\``).join(', ') || '无'}`,
    );
    if (verdict.secondary_factors.length > 0) {
      lines.push('');
      lines.push('### 次要关联因素');
      for (const f of verdict.secondary_factors) {
        lines.push(`- ${f}`);
      }
    }
    if (verdict.ruled_out_hypotheses.length > 0) {
      lines.push('');
      lines.push('### 已排除假设');
      for (const h of verdict.ruled_out_hypotheses) {
        lines.push(`- ${h}`);
      }
    }
    lines.push('');
  }

  if (detail.investigator_summaries.length > 0) {
    lines.push('## 2. 并行取证员汇总');
    lines.push('');
    for (const inv of detail.investigator_summaries) {
      lines.push(
        `### ${inv.investigator} (${inv.tool_calls_used} tools, cited: ${inv.cited_evidence_ids.join(', ') || 'none'})`,
      );
      for (const finding of inv.key_findings) {
        lines.push(`- ${finding}`);
      }
      lines.push('');
    }
  }

  if (detail.post_check || detail.remediation_result) {
    lines.push('## 3. 自愈执行与恢复复检 (Post-Check)');
    lines.push('');
    if (detail.remediation_result) {
      lines.push(
        `- **自愈动作**: \`${detail.remediation_result.action}\` (ok=${detail.remediation_result.ok}, elapsed=${detail.remediation_result.elapsed_ms}ms)`,
      );
    }
    if (detail.post_check) {
      lines.push(
        `- **复检状态**: ${detail.post_check.verified_healthy ? 'RECOVERED (已恢复)' : 'UNRECOVERED (未完全恢复)'}`,
      );
      lines.push(`- **复检摘要**: ${detail.post_check.summary}`);
      lines.push(
        `- **指标快照**: 5xx=${detail.post_check.http_5xx_rate ?? 'N/A'}, P99=${detail.post_check.http_p99_seconds ?? 'N/A'}s, HikariActive=${detail.post_check.hikari_active ?? 'N/A'}`,
      );
    }
    lines.push('');
  }

  lines.push('## 4. 模型调用与 Token 成本明细');
  lines.push('');
  lines.push(
    `- **总调用次数**: ${tokenSummary.totalCalls} 次 | **总 Token**: ${tokenSummary.totalTokens} (Prompt: ${tokenSummary.promptTokens}, Completion: ${tokenSummary.completionTokens}) | **估算费用**: \$${tokenSummary.estimatedCostUsd.toFixed(6)} USD`,
  );
  lines.push('');
  if (tokenSummary.rows.length > 0) {
    lines.push('| 节点 (Node) | Prompt Tokens | Completion Tokens | Total Tokens |');
    lines.push('| --- | ---: | ---: | ---: |');
    for (const row of tokenSummary.rows) {
      lines.push(`| ${row.label} | ${row.prompt_tokens} | ${row.completion_tokens} | ${row.total_tokens} |`);
    }
    lines.push('');
  }

  return lines.join('\n');
}
