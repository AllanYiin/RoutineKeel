"""Media efficiency decisions attach to compatible, observed samples and work."""

import pytest
from flow_base.core.run_context import activate
from flow_base.efficiency.operation_metrics import record_operation
from test_efficiency_evidence import assessment as assessment  # noqa: PLC0414 - Re-export the pytest fixture.


@pytest.mark.parametrize(("kind", "metrics", "rule", "expected"), [
    ("media_decode", {"source_decodes": 1, "reference_samples": 32000, "analysis_samples": 32000,
                      "separator_input_samples": 88200}, "DATA-06", "pass"),
    ("media_decode", {"source_decodes": 2, "reference_samples": 32000, "analysis_samples": 32000,
                      "separator_input_samples": 88200}, "DATA-06", "warning"),
    ("media_decode", {"source_decodes": 1, "reference_samples": 32000, "analysis_samples": 31999,
                      "separator_input_samples": 88200}, "DATA-06", "blocked"),
    ("media_selection", {"sample_rate": 16000, "source_samples": 160000, "selected_samples": 16000,
                         "skipped_silence_samples": 144000}, "DATA-05", "pass"),
    ("media_selection", {"sample_rate": 16000, "source_samples": 160000, "selected_samples": 16000,
                         "skipped_silence_samples": 144001}, "DATA-05", "blocked"),
    ("media_selection", {"sample_rate": 16000, "source_samples": 160000, "selected_samples": 0,
                         "skipped_silence_samples": 160000}, "DATA-05", "needs_evidence"),
])
def test_media_rules_scope_decisions_to_measured_activity(assessment, kind, metrics, rule, expected):
    service, context = assessment
    context.event_sink = context.reporter.event_recorder
    with activate(context):
        record_operation(context.runtime, kind, {**metrics, "private_source": "discard"})
    report = service.inspect_efficiency(context.run_id)
    result = next(row for row in report["assessment"]["findings"] if row["rule_id"] == rule)
    assert result["verdict"] == expected
    observation, = result["evidence"]["observations"]
    assert observation["metrics"] == metrics
