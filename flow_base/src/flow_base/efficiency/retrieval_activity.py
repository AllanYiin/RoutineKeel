"""Scope retrieval findings to verified document and query observations."""

from .io_activity import finding


def retrieval_findings(report):
    activity = report.get("operation_activity") or {}
    measurements = activity.get("measurements", [])
    observed = activity.get("coverage") == "observed"
    searches = [row for row in measurements if row["kind"] == "document_search"]
    indexes = [row for row in measurements if row["kind"] == "document_index"]
    ocr = [row for row in measurements if row["kind"] == "document_ocr"]
    return [
        finding("DATA-01", "document_retrieval", observed,
                [(row, _evidence_budget(row["metrics"])) for row in searches]),
        finding("DATA-02", "document_retrieval", observed, _query_repetition(searches)),
        finding("DATA-03", "document_retrieval", observed, [(row, _freshness(row["metrics"])) for row in indexes]),
        finding("DATA-04", "pdf_text_and_ocr", observed, [(row, _ocr_coverage(row["metrics"])) for row in ocr]),
        finding("DATA-07", "document_retrieval", observed, [(row, _incremental(row["metrics"])) for row in indexes]),
        finding("DATA-08", "document_source_coverage", observed,
                [(row, _selection_coverage(row["metrics"])) for row in searches]),
    ]


def _ocr_coverage(metrics):
    mode = metrics.get("mode")
    if mode in ("native_changed", "scan_unresolved"):
        return "blocked"
    if metrics.get("other_pages_ocr", 0) > 0:
        return "warning"
    if mode == "image_ocr" and metrics.get("scan_pages_read", 0) > 0 and metrics["scan_pages_read"] == metrics.get("scan_candidates"):
        return "pass"
    if mode == "native_only" and metrics.get("native_pages", 0) > 0 and metrics.get("full_page_ocr") == 0:
        return "pass"
    return "needs_evidence"


def _evidence_budget(metrics):
    if metrics.get("insufficient") is True:
        return "blocked"
    if metrics.get("bounded") is True and metrics.get("candidates_returned", 0) > 0:
        return "pass"
    return "needs_evidence"


def _query_repetition(rows):
    seen, result = set(), []
    for row in rows:
        m = row["metrics"]
        key = m.get("source_scope"), m.get("evidence_fingerprint")
        verdict = "needs_evidence"
        if m.get("searches_reused", 0) > 0 and m.get("searches_executed") == 0:
            verdict = "pass"
        elif all(key) and m.get("searches_executed", 0) > 0:
            if key in seen:
                verdict = "warning"
            seen.add(key)
        result.append((row, verdict))
    return result


def _freshness(metrics):
    if metrics.get("stale_rejected") is True:
        return "blocked"
    if metrics.get("indexes_reused", 0) > 0:
        return "pass"
    return "needs_evidence"


def _incremental(metrics):
    if metrics.get("indexes_reused", 0) > 0 and metrics.get("indexes_built", 0) > 0:
        return "pass"
    return "needs_evidence"


def _selection_coverage(metrics):
    minimum, found, retained = (metrics.get(field) for field in ("minimum_sources", "sources_found", "sources_returned"))
    if (metrics.get("bounded") is not True or minimum is None or found is None or retained is None
            or found < minimum):
        return "needs_evidence"
    return "pass" if retained >= minimum else "blocked"
