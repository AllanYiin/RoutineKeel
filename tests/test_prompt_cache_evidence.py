"""Prompt-cache evidence keeps provider usage and experiment eligibility explicit."""

from datetime import UTC, datetime, timedelta

import pytest
from flow_base.core.service import WorkflowService
from flow_base.efficiency.prompt_cache import StreamingTiming, normalize_prompt_usage
from flow_base.efficiency.prompt_cache_trial import (
    STRATEGIES,
    evaluate_prompt_cache_trial,
)
from flow_base.runtime import FlowError


def test_provider_usage_fields_and_required_missing_value_semantics():
    openai = normalize_prompt_usage(
        "openai_responses",
        {"input_tokens": 100, "input_tokens_details": {"cached_tokens": 60}},
    )
    assert (
        openai["input_tokens"],
        openai["uncached_input_tokens"],
        openai["cache_hit_ratio"],
    ) == (100, 40, 0.60)
    assert openai["cache_creation_tokens"] is None
    anthropic = normalize_prompt_usage(
        "anthropic_messages",
        {
            "input_tokens": 40,
            "cache_creation_input_tokens": 10,
            "cache_read_input_tokens": 50,
        },
    )
    assert (
        anthropic["input_tokens"],
        anthropic["uncached_input_tokens"],
        anthropic["cache_hit_ratio"],
    ) == (100, 50, 0.50)
    assert anthropic["cache_creation_tokens"] == 10
    assert (
        normalize_prompt_usage("anthropic_messages", {"input_tokens": 40})[
            "input_tokens"
        ]
        is None
    )
    assert (
        normalize_prompt_usage("opaque_host", {"input_tokens": 40})["input_tokens"]
        is None
    )
    assert (
        normalize_prompt_usage("openai_responses", {"input_tokens": 0})[
            "cache_hit_ratio"
        ]
        is None
    )
    assert (
        normalize_prompt_usage(
            "openai_responses",
            {"input_tokens": 10, "input_tokens_details": {"cached_tokens": 11}},
        )["cached_input_tokens"]
        is None
    )


def test_actual_delta_timing_does_not_capture_text_content():
    ticks = iter([0, 4_000_000, 7_000_000, 19_000_000])
    meter = StreamingTiming(now=lambda: next(ticks))
    meter.tool_event()
    meter.text_delta("")
    meter.text_delta("private test text")
    meter.text_delta("ignored")
    assert meter.summary() == {
        "time_to_first_token_ms": 7,
        "time_to_first_tool_ms": 4,
        "elapsed_ms": 19,
    }


def test_observation_idempotency_coverage_and_estimated_cache_savings(tmp_path):
    store = WorkflowService(tmp_path).prompt_cache
    now = datetime.now(UTC) - timedelta(seconds=1)
    usage = {
        "input_tokens": 40,
        "cache_read_input_tokens": 50,
        "cache_creation_input_tokens": 10,
        "output_tokens": 3,
        "private_field": "DO_NOT_STORE_THIS",
    }
    pricing = {
        "version": "fixture-v1",
        "effective_at": (now - timedelta(days=1)).isoformat(),
        "regular": 2_000_000,
        "read": 1_000_000,
        "write": 0,
    }
    first = store.record(
        "anthropic_messages",
        "actual-fixture-id",
        "append_only",
        observed_at=now,
        usage=usage,
        pricing=pricing,
    )
    assert first["estimated_cache_savings_micro_usd"] == 70
    assert first == store.record(
        "anthropic_messages",
        "actual-fixture-id",
        "append_only",
        observed_at=now,
        usage=usage,
        pricing=pricing,
    )
    with pytest.raises(FlowError) as mismatch:
        store.record(
            "anthropic_messages",
            "actual-fixture-id",
            "append_only",
            observed_at=now,
            usage=usage,
        )
    assert mismatch.value.code == "IDEMPOTENCY_CONFLICT"
    store.record(
        "opaque_host", "opaque-fixture-id", "fixed_mcp", observed_at=now, usage=usage
    )
    report = store.diagnose()
    assert (
        report["request_count"] == 2
        and report["usage_coverage"] == 0.5
        and report["cache_hit_ratio"] == 0.5
    )
    assert sum(bucket["request_count"] for bucket in report["daily"]) == 2
    assert "DO_NOT_STORE_THIS" not in str(report) and "actual-fixture-id" not in str(
        report
    )


def _manifest(evidence="synthetic"):
    rows = []
    for index in range(30):
        for offset, strategy in enumerate(STRATEGIES):
            rows.append(
                {
                    "case_id": f"fixture-{index}",
                    "strategy": strategy,
                    "temperature": "warm" if index % 2 else "cold",
                    "conversation_size": "long" if index % 3 else "short",
                    "completed": True,
                    "tool_correct": True,
                    "safety_passed": True,
                    "cost_micro_usd": 120 - 20 * offset,
                    "time_to_first_token_ms": 120 - 10 * offset,
                    "elapsed_ms": 200,
                    "request_count": 2,
                    "input_tokens": 100,
                    "cached_input_tokens": 10 * offset,
                }
            )
    return {
        "provider": "openai_responses",
        "model": "fixture-model",
        "evidence": evidence,
        "samples": rows,
    }


def test_prompt_cache_trial_keeps_unknown_and_synthetic_measurements_ineligible():
    synthetic = evaluate_prompt_cache_trial(_manifest())
    assert synthetic["complete_pairs"] == 30 and synthetic["cost_difference_micro_usd"][
        "ci95"
    ] == [-20, -20]
    assert synthetic["gates"]["paired_improvement"] and not synthetic["adopt_default"]
    supplied = _manifest("measured")
    assert not evaluate_prompt_cache_trial(supplied)["adopt_default"]
    assert evaluate_prompt_cache_trial(supplied, authenticated_measurements=True)[
        "adopt_default"
    ]
    supplied["samples"][2]["completed"] = False
    supplied["samples"][2]["cost_micro_usd"] = 80
    report = evaluate_prompt_cache_trial(supplied, authenticated_measurements=True)
    assert not report["adopt_default"]
    assert report["groups"]["append_only"]["cost_per_success_micro_usd"] == 2400 / 29
