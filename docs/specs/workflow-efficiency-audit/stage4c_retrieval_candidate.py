"""Measure scoped evidence selection and reuse with the installed Documa CLI."""

import argparse
import json
import statistics
import time
from pathlib import Path
from unittest.mock import patch

from flow_base.blueprints.sessions import Assets
from flow_base.graph import documents
from flow_base.runtime import Runtime
from routinekeel_contracts.domain_assets import canonical_json


def fixture(path, citation):
    background = "".join(f"<p>General appendix record {number}. {'Unrelated stock detail. ' * 12}</p>"
                         for number in range(80))
    path.write_text(
        f"<html><body><h1>reconciliation threshold {citation}</h1>"
        f"<p>The reconciliation threshold requires the cited exception {citation}.</p>{background}</body></html>",
        encoding="utf-8",
    )


def compare(root):
    runtime = Runtime(root / "share_states")
    assets = Assets(runtime)
    required = {}
    input_bytes = 0
    for citation in ("ALPHA317", "BETA419"):
        path = root / (citation + ".html")
        fixture(path, citation)
        input_bytes += path.stat().st_size
        required[assets.store(path)] = citation
    indexes = documents.index_documents(runtime, assets, list(required))
    calls = []
    live = documents.search_document_index

    def observe(*args, **kwargs):
        calls.append(args[1].name)
        return live(*args, **kwargs)

    def execute(**mode):
        start, before = time.perf_counter(), len(calls)
        result = documents.search_indexes(runtime, assets, indexes, "reconciliation threshold",
                                          route="lexical-first", **mode)
        assert {row["source"] for row in result} == set(required)
        for row in result:
            expected = required[row["source"]]
            assert any(expected in candidate.get("snippet", "") and candidate.get("blockId")
                       for candidate in row["candidates"])
        return result, {"ms": (time.perf_counter() - start) * 1000, "provider_searches": len(calls) - before,
                        "bytes": len(canonical_json(result)),
                        "evidence_blocks": sum(len(row["candidates"]) for row in result)}

    policy = {"max_evidence_blocks": 2, "max_evidence_bytes": 4096, "minimum_sources": 2}
    pairs = []
    with patch.object(documents, "search_document_index", observe):
        _, original = execute()
        _, warmup = execute(**policy, reuse_query=True)
        assert warmup["provider_searches"] == 2
        for index in range(5):
            order = [False, True] if index % 2 == 0 else [True, False]
            runs = {reuse: execute(**policy, reuse_query=reuse) for reuse in order}
            assert runs[True][0] == runs[False][0]
            assert runs[True][1]["provider_searches"] == 0
            assert runs[False][1]["provider_searches"] == 2
            pairs.append({"search": runs[False][1], "reuse": runs[True][1]})
    median = statistics.median(row["search"]["ms"] for row in pairs)
    saved = statistics.median(row["search"]["ms"] - row["reuse"]["ms"] for row in pairs)
    variation = statistics.median(abs(row["search"]["ms"] - median) for row in pairs)
    threshold = max(median * .05, 20, variation * 2)
    return {"input_bytes": input_bytes, "unbounded": original, "bounded": warmup,
            "citation_coverage": len(required), "pairs": pairs, "paired_saved_median_ms": saved,
            "threshold_ms": threshold, "reduction_verified": saved > threshold}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    report = compare(args.output.resolve())
    with (args.output / "comparison.json").open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
    print({key: value for key, value in report.items() if key != "pairs"})


if __name__ == "__main__":
    main()
