"""Documa previews and graph search for versioned Studio source snapshots."""

import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from routinekeel_contracts.documa import (
    build_document_index,
    build_pdf_ocr_candidate,
    documa_cli,
    document_provider,
    require_complete_pdf_ocr,
    search_document_index,
    selective_pdf_ocr_provider,
)
from routinekeel_contracts.errors import StudioError

from .models import Preview
from .security import reject_links


def materialize_source(root, name, payload):
    folder = root / "documa_sources"
    folder.mkdir(exist_ok=True)
    reject_links(folder)
    fingerprint = hashlib.sha256(payload).hexdigest()
    path = document_source_path(root, name, fingerprint)
    try:
        reject_links(path)
    except FileNotFoundError:
        pass
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != fingerprint:
        with NamedTemporaryFile(dir=folder, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(payload)
        try:
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    return path


def document_source_path(root, name, fingerprint):
    return root / "documa_sources" / (fingerprint + Path(name).suffix.lower())


def _preview(navigation, limit):
    text = "\n\n".join(block["body"] for block in navigation["blocks"] if block.get("body"))
    return Preview("document", text[:limit], truncated=len(text) > limit)


def preview_document(workspace, path, limit):
    executable = documa_cli(workspace)
    with TemporaryDirectory(prefix="documa-preview-") as temporary:
        _, _, context = build_document_index(executable, path, Path(temporary))
        return _preview(json.loads(context.read_bytes()), limit)


def index_source(root, name, payload, limit, *, provider=None):
    executable, version, implementation = provider or document_provider(root, root)
    source = materialize_source(root, name, payload)
    with TemporaryDirectory(prefix="documa-", dir=root) as temporary:
        metadata, ir, context = build_document_index(executable, source, Path(temporary))
        metadata.update(provider_version=version, provider_implementation=implementation)
        ir_bytes, context_bytes = ir.read_bytes(), context.read_bytes()
    preview = _preview(json.loads(context_bytes), limit)
    blobs = {}
    for key, content in (("ir", ir_bytes), ("index", context_bytes)):
        fingerprint = hashlib.sha256(content).hexdigest()
        metadata[key + "_sha256"] = fingerprint
        blobs[fingerprint] = content
    return preview, metadata, blobs


def reuse_source_index(metadata, provider, load_blob, source, limit):
    _, version, implementation = provider
    if (metadata.get("provider_version"), metadata.get("provider_implementation")) != (
        version,
        implementation,
    ):
        return None
    try:
        load_blob(metadata["ir_sha256"])
        context = json.loads(load_blob(metadata["index_sha256"]))
        if context.get("metadata", {}).get("sourceName") == str(source):
            return _preview(context, limit)
        return None
    except (StudioError, KeyError, ValueError, TypeError, AttributeError):
        return None


def search_source(
    root, name, payload, context, query, *, route="auto", expected_provider=None, native_ir=None
):
    executable, version, implementation = document_provider(root, root)
    source = materialize_source(root, name, payload)
    with TemporaryDirectory(prefix="documa-query-", dir=root) as temporary:
        folder = Path(temporary)
        index = folder / "context.json"
        if expected_provider == (version, implementation) and json.loads(context).get(
            "metadata", {}
        ).get("sourceName") == str(source):
            index.write_bytes(context)
            if native_ir is not None:
                ir = folder / "documa.ir.json"
                ir.write_bytes(native_ir)
        else:
            _, ir, index = build_document_index(executable, source, folder)
        receipt = None
        if native_ir is not None:
            ocr_folder = folder / "ocr"
            ocr_folder.mkdir()
            selective = selective_pdf_ocr_provider(executable, version, folder)
            candidate, receipt = build_pdf_ocr_candidate(
                executable, source, ir, ocr_folder, selective=selective
            )
            require_complete_pdf_ocr(receipt)
            if candidate is not None:
                _, _, index = candidate
        result = search_document_index(
            executable,
            index,
            query,
            directory=folder,
            route=route,
            **({"include_pdf_spans": True} if receipt and receipt["mode"] == "image_ocr" else {}),
        )
        return {**result, **({"ocr": receipt} if receipt is not None else {})}
