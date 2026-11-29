"""Use the installed Documa CLI for document parsing and ContextIR navigation."""

import json
from collections import deque
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import ValidationError
from routinekeel_contracts.base_steps import VERSION, DocumentQuery
from routinekeel_contracts.documa import (
    DOCUMENT_EXTENSIONS,
    build_document_index,
    build_pdf_ocr_candidate,
    document_provider,
    require_complete_pdf_ocr,
    search_document_index,
    selective_pdf_ocr_provider,
)
from routinekeel_contracts.domain_assets import canonical_json
from routinekeel_contracts.errors import StudioError

from ..blueprints.sessions import refs
from ..efficiency.operation_metrics import record_operation
from ..runtime import FlowError, digest
from .base_steps import cached_step

_INDEX = "base.document.index"
_OCR_INDEX = "base.document.ocr_index"
_SEARCH = "base.document.search.result"


def _build(executable, assets, source, version):
    with TemporaryDirectory(prefix="rk-documa-", dir=assets.root) as folder:
        document, ir_path, index_path = build_document_index(
            executable, source, Path(folder)
        )
        return {
            "version": VERSION,
            "provider_version": version,
            "source_location_fingerprint": digest(str(source)),
            **document,
            "ir": assets.store(ir_path),
            "index": assets.store(index_path),
        }


def index_documents(runtime, assets, inputs):
    documents = sorted(
        {
            token
            for token in refs(inputs)
            if Path(token[6:]).suffix in DOCUMENT_EXTENSIONS
        }
    )
    if not documents:
        return {}

    indexes = {}
    reused = 0
    try:
        executable, version, implementation = document_provider(runtime.workspace_root, assets.root)
        for token in documents:
            source = assets.resolve(token)
            record, hit = cached_step(
                runtime,
                _INDEX,
                [token, version, implementation],
                lambda source=source: _build(executable, assets, source, version),
                valid=lambda record, source=source: _intact(assets, record, source),
            )
            indexes[token] = record
            reused += int(hit)
    except StudioError as exc:
        raise FlowError(exc.code, str(exc)) from exc
    record_operation(runtime, "document_index", {"sources": len(indexes), "indexes_built": len(indexes) - reused,
                                                   "indexes_reused": reused})
    return indexes


def _context_path(assets, record, source):
    try:
        context = assets.resolve(record["index"])
        location = record.get("source_location_fingerprint")
        if location is not None:
            return context if location == digest(str(source)) else None
        # Old indexes contain the original absolute locator in the verified bytes.
        metadata = json.loads(context.read_bytes()).get("metadata", {})
        return context if metadata.get("sourceName") == str(source) else None
    except (FlowError, OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _intact(assets, record, source):
    try:
        assets.resolve(record["ir"])
    except (FlowError, OSError, KeyError, TypeError):
        return False
    return _context_path(assets, record, source) is not None


def _ocr_index(runtime, assets, token, native, executable, version, implementation, selective):
    source = assets.resolve(token)

    def build():
        with TemporaryDirectory(prefix="rk-documa-ocr-", dir=assets.root) as folder:
            candidate, receipt = build_pdf_ocr_candidate(
                executable, source, assets.resolve(native["ir"]), Path(folder), selective=selective,
            )
            if receipt["mode"] != "native_only" and candidate is None:
                record_operation(runtime, "document_ocr", receipt)
                require_complete_pdf_ocr(receipt)
            if candidate is None:
                return {"index": None, "receipt": receipt}
            document, ir, context = candidate
            return {"index": {**document, "ir": assets.store(ir), "index": assets.store(context),
                              "source_location_fingerprint": digest(str(source))}, "receipt": receipt}

    cache_inputs = [token, native["ir"], version, implementation]
    if selective is not None:
        cache_inputs.append(selective.fingerprint)
    prepared, hit = cached_step(
        runtime, _OCR_INDEX, cache_inputs, build,
        valid=lambda result: result["index"] is None or _intact(assets, result["index"], source),
    )
    record_operation(runtime, "document_ocr", {**prepared["receipt"], "reused": hit})
    return prepared


def search_indexes(runtime, assets, indexes, query, *, route="auto", max_evidence_blocks=None,
                   max_evidence_bytes=None, minimum_sources=None, reuse_query=False, image_ocr=False):
    if (not isinstance(query, str) or not 1 <= len(query.strip()) <= 1000
            or not isinstance(indexes, dict) or len(indexes) > 100):
        raise FlowError(
            "DOCUMENT_QUERY", "查詢須有 1–1000 個字元，每次至多查詢 100 份文件。"
        )
    try:
        policy = DocumentQuery(route=route, max_evidence_blocks=max_evidence_blocks,
                               max_evidence_bytes=max_evidence_bytes, minimum_sources=minimum_sources,
                               reuse_query=reuse_query, image_ocr=image_ocr)
    except ValidationError as exc:
        raise FlowError("DOCUMENT_QUERY", "Documa 查詢或證據上限不符合合約。") from exc
    if policy.minimum_sources and len(indexes) < policy.minimum_sources:
        record_operation(runtime, "document_search", {"minimum_sources": policy.minimum_sources, "insufficient": True})
        raise FlowError("DOCUMENT_EVIDENCE_LIMIT", "已授權文件數量低於本次必要來源數。")
    if not indexes:
        return []

    try:
        executable, version, implementation = document_provider(runtime.workspace_root, assets.root)
        sources = _verified_indexes(runtime, assets, indexes, version, implementation)
        selective = selective_pdf_ocr_provider(executable, version, assets.root) if policy.image_ocr and any(
            Path(token[6:]).suffix.lower() == ".pdf" for token, _, _ in sources
        ) else None
        query = query.strip() if reuse_query else query
        matches, reused = [], 0
        for token, record, context in sources:
            ocr = None
            if policy.image_ocr and Path(token[6:]).suffix.lower() == ".pdf":
                prepared = _ocr_index(runtime, assets, token, record, executable, version, implementation, selective)
                ocr = prepared["receipt"]
                if prepared["index"] is not None:
                    record = prepared["index"]
                    context = assets.resolve(record["index"])

            def search(context=context, ocr=ocr):
                return search_document_index(executable, context, query, directory=assets.root, route=route,
                                             **({"include_pdf_spans": True} if ocr and ocr["mode"] == "image_ocr" else {}))

            if reuse_query:
                found, hit = cached_step(runtime, _SEARCH, [token, record["index"], version, implementation,
                                                             route, query], search)
                reused += int(hit)
            else:
                found = search()
            matches.append({"source": token, "index": record["index"], "document_id": record["document_id"], **found,
                            **({"ocr": ocr} if ocr is not None else {})})
    except StudioError as exc:
        raise FlowError(exc.code, str(exc)) from exc

    # The default keeps the original per-source Documa results and ordering.
    bounded = any(value is not None for value in (max_evidence_blocks, max_evidence_bytes, minimum_sources))
    sources_found = sum(bool(row["candidates"]) for row in matches)
    try:
        selected, duplicates = _select_evidence(matches, policy) if bounded else (matches, 0)
    except FlowError:
        record_operation(runtime, "document_search", {"insufficient": True, "bounded": bounded,
                                                      "searches_reused": reused,
                                                      "searches_executed": len(sources) - reused,
                                                      "sources_found": sources_found, "sources_returned": 0,
                                                      **({"minimum_sources": minimum_sources}
                                                         if minimum_sources is not None else {})})
        raise
    returned = sum(len(row["candidates"]) for row in selected)
    source_count = sum(bool(row["candidates"]) for row in selected)
    insufficient = minimum_sources is not None and source_count < minimum_sources
    record_operation(runtime, "document_search", {
        "source_scope": digest([[(row["source"], row["index"]) for row in matches], route]),
        "query_fingerprint": digest(query), "candidates_found": sum(len(row["candidates"]) for row in matches),
        "candidates_returned": returned, "duplicates_removed": duplicates, "searches_reused": reused,
        "searches_executed": len(sources) - reused, "bounded": bounded, "sources_returned": source_count,
        "sources_found": sources_found,
        "insufficient": insufficient,
        **({"minimum_sources": minimum_sources} if minimum_sources is not None else {}),
        "evidence_fingerprint": digest([(row["source"], [item.get("blockId") or digest(item) for item in row["candidates"]])
                                         for row in selected]),
    })
    if insufficient:
        raise FlowError("DOCUMENT_EVIDENCE_LIMIT", "證據不足以保留本次必要來源，請調整查詢或證據上限。")
    return selected


def _verified_indexes(runtime, assets, indexes, version, implementation):
    def stale():
        record_operation(runtime, "document_index", {"stale_rejected": True})
        raise FlowError("DOCUMENT_INDEX_STALE", "索引與目前的 Documa 或來源不符，須從原文件重建。")

    sources = []
    for token, record in sorted(indexes.items()):
        source = assets.resolve(token)
        trusted, _ = cached_step(runtime, _INDEX, [token, version, implementation], stale)
        if not isinstance(record, dict) or record != trusted:
            stale()
        context = _context_path(assets, trusted, source)
        if context is None:
            stale()
        sources.append((token, record, context))
    return sources


def _select_evidence(matches, policy):
    empty = [{**row, "candidates": []} for row in matches]
    empty_size = len(canonical_json(empty))
    if policy.max_evidence_bytes is not None and empty_size > policy.max_evidence_bytes:
        raise FlowError("DOCUMENT_EVIDENCE_LIMIT", "證據上限不足以保存各已授權來源的引用。")
    selected, duplicates = _fill_evidence(matches, policy, empty, empty_size)
    if (policy.max_evidence_bytes is None or policy.minimum_sources is None
            or sum(bool(row["candidates"]) for row in selected) >= policy.minimum_sources):
        return selected, duplicates

    # The first pass keeps Documa's ranking. If it missed required coverage,
    # reserve the least expensive whole block for each required source first.
    cheapest = []
    for index, row in enumerate(matches):
        if row["candidates"]:
            item = min(row["candidates"], key=lambda candidate: len(canonical_json(candidate)))
            cheapest.append((len(canonical_json(item)), index, item))
    reserved = sorted(cheapest, key=lambda entry: (entry[0], entry[1]))[:policy.minimum_sources]
    reserved_size = empty_size + sum(item_size for item_size, _, _ in reserved)
    if len(reserved) < policy.minimum_sources or reserved_size > policy.max_evidence_bytes:
        return selected, duplicates

    selected = [{**row, "candidates": []} for row in matches]
    for _, index, item in reserved:
        selected[index]["candidates"].append(item)
    return _fill_evidence(matches, policy, selected, reserved_size)


def _fill_evidence(matches, policy, selected, size):
    def identity(index, item):
        return digest([matches[index]["source"], item.get("blockId") or item])

    pending = deque((index, iter(row["candidates"])) for index, row in enumerate(matches))
    seen = {identity(index, item) for index, row in enumerate(selected) for item in row["candidates"]}
    reserved = set(seen)
    count, duplicates = len(seen), 0
    while pending and (policy.max_evidence_blocks is None or count < policy.max_evidence_blocks):
        index, cursor = pending.popleft()
        for item in cursor:
            item_id = identity(index, item)
            if item_id in reserved:
                reserved.remove(item_id)
                continue
            if item_id in seen:
                duplicates += 1
                continue
            evidence = selected[index]["candidates"]
            added = len(canonical_json(item)) + int(bool(evidence))
            if policy.max_evidence_bytes is not None and size + added > policy.max_evidence_bytes:
                continue
            seen.add(item_id)
            evidence.append(item)
            size += added
            count += 1
            pending.append((index, cursor))
            break
    return selected, duplicates
