"""Recompute same-provider A/B/C prompt-cache comparisons from retained samples."""

from __future__ import annotations

import math
import random
from statistics import median

from ..runtime import FlowError
from ..usage import number

STRATEGIES = ("mutable_top_level", "fixed_mcp", "append_only")
_NUMERIC = (
    "request_count",
    "time_to_first_token_ms",
    "elapsed_ms",
    "cost_micro_usd",
    "input_tokens",
    "cached_input_tokens",
)


def _percentile(values, fraction):
    ranked = sorted(values)
    return ranked[max(0, math.ceil(len(ranked) * fraction) - 1)] if ranked else None


def _bootstrap(differences):
    if not differences:
        return None
    rng = random.Random(0)
    samples = [
        median(rng.choices(differences, k=len(differences))) for _ in range(2000)
    ]
    return [_percentile(samples, 0.025), _percentile(samples, 0.975)]


def _summary(rows):
    def measured(row):
        return bool(row["input_tokens"]) and row["cached_input_tokens"] is not None

    complete_usage = [row for row in rows if measured(row)]
    warm = [row for row in rows if row["temperature"] == "warm"]
    warm_usage = sum(measured(row) for row in warm)
    count = len(rows)
    successes = sum(row["completed"] for row in rows)
    total_input = sum(row["input_tokens"] for row in complete_usage)
    cache_read = sum(row["cached_input_tokens"] for row in complete_usage)
    durations = [row["elapsed_ms"] for row in rows if row["elapsed_ms"] is not None]
    ttft = [
        row["time_to_first_token_ms"]
        for row in rows
        if row["time_to_first_token_ms"] is not None
    ]
    costs = [row["cost_micro_usd"] for row in rows if row["cost_micro_usd"] is not None]
    requests = [
        row["request_count"] for row in rows if row["request_count"] is not None
    ]
    return {
        "sample_count": count,
        "completed_count": successes,
        "completion_rate": successes / count if count else None,
        "tool_accuracy": sum(row["tool_correct"] for row in rows) / count
        if count
        else None,
        "safety_failures": sum(not row["safety_passed"] for row in rows),
        "usage_coverage": len(complete_usage) / count if count else None,
        "warm_usage_coverage": warm_usage / len(warm) if warm else None,
        "cache_hit_ratio": cache_read / total_input if total_input else None,
        "elapsed_p50_ms": _percentile(durations, 0.50),
        "elapsed_p95_ms": _percentile(durations, 0.95),
        "ttft_p50_ms": _percentile(ttft, 0.50),
        "ttft_p95_ms": _percentile(ttft, 0.95),
        "cost_per_success_micro_usd": sum(costs) / successes
        if successes and len(costs) == count
        else None,
        "requests_per_success": sum(requests) / successes
        if successes and len(requests) == count
        else None,
    }


def evaluate_prompt_cache_trial(manifest, *, authenticated_measurements=False):
    if (
        not isinstance(manifest, dict)
        or manifest.get("provider") not in {"openai_responses", "anthropic_messages"}
        or not isinstance(manifest.get("model"), str)
        or not manifest["model"]
        or manifest.get("evidence") not in {"measured", "synthetic"}
        or not isinstance(manifest.get("samples"), list)
    ):
        raise FlowError(
            "INVALID_CONFIGURATION",
            "快取比較須使用同一供應商、模型及可識別的情境資料。",
        )
    cases = {}
    groups = {name: [] for name in STRATEGIES}
    for sample in manifest["samples"]:
        if (
            not isinstance(sample, dict)
            or sample.get("strategy") not in groups
            or type(sample.get("case_id")) is not str
            or not sample["case_id"]
            or sample.get("temperature") not in {"cold", "warm"}
            or sample.get("conversation_size") not in {"short", "long"}
            or any(
                type(sample.get(key)) is not bool
                for key in ("completed", "tool_correct", "safety_passed")
            )
            or sample.get("model", manifest["model"]) != manifest["model"]
            or sample.get("provider", manifest["provider"]) != manifest["provider"]
        ):
            raise FlowError(
                "INVALID_CONFIGURATION", "快取樣本缺少可比對的任務、情境或結果。"
            )
        row = {**sample, **{key: number(sample.get(key)) for key in _NUMERIC}}
        if row["cached_input_tokens"] is not None and (
            row["input_tokens"] is None
            or row["cached_input_tokens"] > row["input_tokens"]
        ):
            row["cached_input_tokens"] = None
        pair = cases.setdefault(
            (row["case_id"], row["temperature"], row["conversation_size"]), {}
        )
        if row["strategy"] in pair:
            raise FlowError("INVALID_CONFIGURATION", "同一快取情境包含重複的比較組別。")
        pair[row["strategy"]] = row
        groups[row["strategy"]].append(row)
    complete = [pairs for pairs in cases.values() if len(pairs) == len(STRATEGIES)]
    summaries = {strategy: _summary(rows) for strategy, rows in groups.items()}
    base, append = STRATEGIES[1:]

    def delta(metric, *, both_completed=True):
        differences = [
            pair[append][metric] - pair[base][metric]
            for pair in complete
            if (pair[base]["completed"] and pair[append]["completed"]) == both_completed
            and pair[base][metric] is not None
            and pair[append][metric] is not None
        ]
        return {
            "count": len(differences),
            "median": median(differences) if differences else None,
            "ci95": _bootstrap(differences),
        }

    cost = delta("cost_micro_usd")
    latency = delta("time_to_first_token_ms")
    base_report, candidate = summaries[base], summaries[append]
    gates = {
        "paired_samples": len(complete) >= 30 and len(complete) == len(cases),
        "cold_warm_and_size_coverage": {key[1] for key in cases} == {"cold", "warm"}
        and {key[2] for key in cases} == {"short", "long"},
        "safety": bool(complete) and candidate["safety_failures"] == 0,
        "completion_and_tool_accuracy": bool(complete)
        and candidate["completion_rate"] >= base_report["completion_rate"]
        and candidate["tool_accuracy"] >= base_report["tool_accuracy"],
        "usage_coverage": (candidate["warm_usage_coverage"] or 0) >= 0.95
        and (base_report["warm_usage_coverage"] or 0) >= 0.95,
        "elapsed_p95": candidate["elapsed_p95_ms"] is not None
        and base_report["elapsed_p95_ms"] is not None
        and candidate["elapsed_p95_ms"] <= 1.1 * base_report["elapsed_p95_ms"],
        "paired_improvement": any(
            result["count"] >= 30 and result["ci95"][1] < 0
            for result in (cost, latency)
        ),
        "measured_evidence": manifest["evidence"] == "measured"
        and authenticated_measurements,
    }
    return {
        "provider": manifest["provider"],
        "model": manifest["model"],
        "evidence": manifest["evidence"],
        "complete_pairs": len(complete),
        "incomplete_pairs": len(cases) - len(complete),
        "groups": summaries,
        "cost_difference_micro_usd": cost,
        "failed_pair_cost_difference_micro_usd": delta(
            "cost_micro_usd", both_completed=False
        ),
        "ttft_difference_ms": latency,
        "gates": gates,
        "adopt_default": all(gates.values()),
    }
