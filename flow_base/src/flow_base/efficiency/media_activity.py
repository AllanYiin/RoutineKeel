"""Evaluate observed media work without inferring the quality of unobserved inputs."""

from .io_activity import finding


def media_findings(report):
    activity = report.get("operation_activity") or {}
    measurements = activity.get("measurements", [])
    observed = activity.get("coverage") == "observed"
    return [
        finding("DATA-05", "audio_selection", observed, [
            (row, _selection(row["metrics"])) for row in measurements if row["kind"] == "media_selection"
        ]),
        finding("DATA-06", "audio_decode", observed, [
            (row, _decode(row["metrics"])) for row in measurements if row["kind"] == "media_decode"
        ]),
    ]


def _selection(metrics):
    source, selected, skipped = (metrics.get(field) for field in ("source_samples", "selected_samples", "skipped_silence_samples"))
    if None in (source, selected, skipped) or not metrics.get("sample_rate") or not source:
        return "needs_evidence"
    if selected + skipped > source:
        return "blocked"
    return "pass" if selected and skipped else "needs_evidence"


def _decode(metrics):
    decodes, reference, analysis, separator = (metrics.get(field) for field in (
        "source_decodes", "reference_samples", "analysis_samples", "separator_input_samples",
    ))
    if None in (decodes, reference, analysis, separator) or not decodes or not reference or not separator:
        return "needs_evidence"
    if reference != analysis:
        return "blocked"
    return "pass" if decodes == 1 else "warning"
