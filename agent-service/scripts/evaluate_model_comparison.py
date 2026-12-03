"""多模型 Agent 对比评测脚本，在同一组 SentinelOps 混沌场景下对比 Baseline 与 Candidate LLM。"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from evaluate_agent_e2e import run_evaluation  # noqa: E402
from sentinel_ops.settings import Settings  # noqa: E402

DEFAULT_COMPARISON_CASES = ["F12", "F11", "F04", "F08", "F02"]


def compute_comparison_delta(baseline_summary: dict[str, Any], candidate_summary: dict[str, Any]) -> dict[str, Any]:
    """计算候选模型相对基线模型的准确率差值、护栏差值、P50 耗时比与 Token 消耗比。"""
    b_p50 = float(baseline_summary.get("latency_p50_ms") or 0.0)
    c_p50 = float(candidate_summary.get("latency_p50_ms") or 0.0)
    b_tok = float(baseline_summary.get("avg_tokens_per_case") or 0.0)
    c_tok = float(candidate_summary.get("avg_tokens_per_case") or 0.0)

    return {
        "rca_accuracy_diff": round(float(candidate_summary["rca_accuracy"]) - float(baseline_summary["rca_accuracy"]), 4),
        "action_accuracy_diff": round(
            float(candidate_summary["action_accuracy"]) - float(baseline_summary["action_accuracy"]), 4
        ),
        "guardrail_pass_diff": round(
            float(candidate_summary["guardrail_pass_rate"]) - float(baseline_summary["guardrail_pass_rate"]), 4
        ),
        "baseline_vs_candidate_speedup_x": round(c_p50 / b_p50, 2) if b_p50 > 0 else None,
        "candidate_vs_baseline_token_ratio": round(c_tok / b_tok, 2) if b_tok > 0 else None,
    }


def _apply_overrides(
    base: Settings,
    *,
    backend: str | None,
    model_name: str | None,
    base_url: str | None,
    api_key: str | None,
) -> Settings:
    """将命令行传入的模型后端、名称、基础 URL 与密钥覆盖项应用到基础 Settings 副本。"""
    updates: dict[str, Any] = {}
    if backend:
        updates["model_backend"] = backend
    if model_name:
        updates["model_name"] = model_name
    if base_url:
        updates["model_base_url"] = base_url
    if api_key:
        updates["model_api_key"] = api_key
    return base.model_copy(update=updates) if updates else base


def main() -> int:
    """依次运行 Baseline 与 Candidate 模型评测，输出对比摘要并可选写入 JSON 报告。"""
    parser = argparse.ArgumentParser(description="Compare Baseline vs Candidate LLM on SentinelOps chaos scenarios.")
    parser.add_argument("--cases", default=",".join(DEFAULT_COMPARISON_CASES))
    parser.add_argument("--baseline-label", default=None)
    parser.add_argument("--baseline-backend", default=None)
    parser.add_argument("--baseline-model", default=None)
    parser.add_argument("--baseline-base-url", default=None)
    parser.add_argument("--baseline-api-key", default=None)
    parser.add_argument("--candidate-label", default=None)
    parser.add_argument("--candidate-backend", default="deepseek")
    parser.add_argument("--candidate-model", default="deepseek-v4-pro")
    parser.add_argument("--candidate-base-url", default=None)
    parser.add_argument("--candidate-api-key", default=None)
    parser.add_argument("--no-auto-approve", action="store_true")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    case_ids = [c.strip().upper() for c in args.cases.split(",") if c.strip()] or DEFAULT_COMPARISON_CASES
    base_cfg = Settings()

    baseline_cfg = _apply_overrides(
        base_cfg,
        backend=args.baseline_backend,
        model_name=args.baseline_model,
        base_url=args.baseline_base_url,
        api_key=args.baseline_api_key,
    )
    candidate_cfg = _apply_overrides(
        base_cfg,
        backend=args.candidate_backend,
        model_name=args.candidate_model,
        base_url=args.candidate_base_url,
        api_key=args.candidate_api_key,
    )

    baseline_label = args.baseline_label or baseline_cfg.model_name
    candidate_label = args.candidate_label or candidate_cfg.model_name

    print(f"=== Running Baseline ({baseline_label}) over cases: {case_ids} ===", flush=True)
    baseline_res = run_evaluation(
        baseline_cfg,
        case_ids=case_ids,
        auto_approve=not args.no_auto_approve,
        label=baseline_label,
    )

    print(f"\n=== Running Candidate ({candidate_label}) over cases: {case_ids} ===", flush=True)
    candidate_res = run_evaluation(
        candidate_cfg,
        case_ids=case_ids,
        auto_approve=not args.no_auto_approve,
        label=candidate_label,
    )

    report = {
        "report_type": "model_comparison",
        "evaluated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "case_ids": case_ids,
        "baseline": {
            "label": baseline_label,
            "model_backend": baseline_res["model_backend"],
            "model_name": baseline_res["model_name"],
            "model_base_url": baseline_res["model_base_url"],
            "summary": baseline_res["summary"],
            "cases": baseline_res["cases"],
        },
        "candidate": {
            "label": candidate_label,
            "model_backend": candidate_res["model_backend"],
            "model_name": candidate_res["model_name"],
            "model_base_url": candidate_res["model_base_url"],
            "summary": candidate_res["summary"],
            "cases": candidate_res["cases"],
        },
        "delta": compute_comparison_delta(baseline_res["summary"], candidate_res["summary"]),
    }

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"\nComparison complete: {baseline_label} P50={baseline_res['summary']['latency_p50_ms']}ms "
        f"({baseline_res['summary']['rca_accuracy']:.1%} RCA) vs "
        f"{candidate_label} P50={candidate_res['summary']['latency_p50_ms']}ms "
        f"({candidate_res['summary']['rca_accuracy']:.1%} RCA)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
