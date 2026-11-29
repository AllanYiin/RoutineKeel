"""Local Documa CLI boundary shared by Studio and Flow Base."""

import hashlib
import json
import math
import os
import shutil
import subprocess
from pathlib import Path

from .errors import StudioError

DOCUMENT_EXTENSIONS = frozenset(
    {
        ".pdf",
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".ppt",
        ".pptx",
        ".docm",
        ".xlsm",
        ".pptm",
        ".html",
        ".htm",
        ".xhtml",
        ".eml",
        ".msg",
        ".ipynb",
    }
)
DOCUMA_CONFIG = frozenset({"ROUTINEKEEL_DOCUMA", "ROUTINEKEEL_DOCUMA_SKILL_STORE"})
_PROCESS_ENV = frozenset(
    {
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "PATH",
        "TEMP",
        "TMP",
        "TMPDIR",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMDATA",
        "HOME",
        "HOMEDRIVE",
        "HOMEPATH",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "XDG_CACHE_HOME",
        "XDG_CONFIG_HOME",
    }
)


def documa_cli(workspace):
    observed = os.environ.get("ROUTINEKEEL_DOCUMA") or shutil.which("documa")
    executable = Path(observed or "")
    if (
        not executable.is_absolute()
        or not executable.is_file()
        or executable.resolve().is_relative_to(Path(workspace).resolve())
        or (os.name == "nt" and executable.suffix.lower() != ".exe")
    ):
        raise StudioError(
            "DOCUMA_UNAVAILABLE",
            "請安裝 Documa，或設定 ROUTINEKEEL_DOCUMA 的絕對執行檔路徑。",
        )
    return executable.resolve()


def call_documa(
    executable, *arguments, directory, timeout=120, allow_unsuccessful=False
):
    environment = {
        key: value for key, value in os.environ.items() if key.upper() in _PROCESS_ENV
    }
    environment.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    try:
        result = subprocess.run(
            [str(executable), *map(str, arguments)],
            cwd=directory,
            capture_output=True,
            check=False,
            timeout=timeout,
            encoding="utf-8",
            errors="strict",
            env=environment,
        )
        payload = json.loads(result.stdout)
        if isinstance(payload, dict) and (
            (result.returncode == 0 and payload.get("status", "ok") == "ok")
            or (
                allow_unsuccessful
                and payload.get("status") in {"error", "needs_narrowing"}
            )
        ):
            return payload
        raise ValueError("Documa did not return a structured response")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise StudioError(
            "DOCUMA_FAILED",
            f"Documa {arguments[0]} 執行失敗，請檢查本機安裝與輸入格式。",
        ) from exc


def document_provider(workspace, directory):
    executable = documa_cli(workspace)
    version = call_documa(executable, "--version", directory=directory).get("documa_version")
    if not isinstance(version, str) or not version:
        raise StudioError("DOCUMA_FAILED", "Documa 未回報可核對的版本。")
    try:
        with executable.open("rb") as source:
            implementation = hashlib.file_digest(source, "sha256").hexdigest()
    except OSError as exc:
        raise StudioError("DOCUMA_UNAVAILABLE", "無法核對 Documa 執行檔。") from exc
    return executable, version, implementation


def build_document_index(executable, source, folder):
    processed = call_documa(
        executable, "process", source, "--out", folder, directory=folder
    )
    return _index_document(executable, processed, folder)


def _index_document(executable, processed, folder):
    ir_path = folder / "documa.ir.json"
    index_path = folder / "context.json"
    context = call_documa(
        executable,
        "context-build",
        "document",
        ir_path,
        "--out",
        index_path,
        "--store-dir",
        folder / "store",
        directory=folder,
    )
    return (
        {
            "document_id": processed["document_id"],
            "parser": processed.get("parser"),
            "block_count": context["block_count"],
            "relation_count": context["relation_count"],
        },
        ir_path,
        index_path,
    )


def _text_by_page(pages):
    return {page["page_number"]: " ".join(" ".join(
        (block.get("text") or {}).get("raw_text", "") for block in page["blocks"]
    ).split()) for page in pages}


def build_pdf_ocr_candidate(executable, source, native_ir, folder):
    """Keep the native index available while qualifying Documa's OCR output."""
    if source.suffix.lower() != ".pdf":
        return None, None
    try:
        return _build_pdf_ocr_candidate(executable, source, native_ir, folder)
    except (OSError, ValueError, KeyError, TypeError, StopIteration) as exc:
        raise StudioError("DOCUMENT_OCR_INCOMPLETE", "Documa 未提供可驗證的掃描頁證據，已保留原始文件索引。") from exc


def _build_pdf_ocr_candidate(executable, source, native_ir, folder):
    pages = json.loads(native_ir.read_bytes())["pages"]
    native_text = {page: text for page, text in _text_by_page(pages).items() if text}
    scanned = {page["page_number"] for page in pages if page["page_number"] not in native_text and page["images"]}
    receipt = {"mode": "native_only", "pages": len(pages), "native_pages": len(native_text),
               "scan_candidates": len(scanned), "full_page_ocr": 0, "native_pages_ocr": 0,
               "other_pages_ocr": 0, "scan_pages_read": 0, "low_confidence_pages": 0, "image_ocr": 0}
    if not scanned:
        return None, receipt

    processed = call_documa(executable, "process", source, "--ocr", "--out", folder, directory=folder)
    result = json.loads((folder / "documa.ir.json").read_bytes())["pages"]
    stages = json.loads((folder / "pipeline_report.json").read_bytes())["stages"]
    ocr = next(stage["report"] for stage in stages if stage["stage_name"] == "ocr")
    full_pages = {page["page"] for page in ocr.get("pages", ()) if page["mode"] == "full-page"}
    scanned_read = {page["page"] for page in ocr.get("pages", ()) if page["mode"] == "full-page" and page["blocks_created"] > 0}
    native_pages_ocr = full_pages & native_text.keys()
    results = _text_by_page(result)
    low_confidence = {page["page_number"] for page in result if page.get("metadata", {}).get("ocr_low_confidence") is True}
    readable = {page for page in scanned & scanned_read - low_confidence if results.get(page)}
    receipt.update(full_page_ocr=len(full_pages), native_pages_ocr=len(native_pages_ocr),
                   other_pages_ocr=len(full_pages - scanned - native_text.keys()),
                   scan_pages_read=len(readable), low_confidence_pages=len(scanned & low_confidence),
                   image_ocr=ocr.get("images_ocr", 0))
    if native_pages_ocr or any(results.get(page) != text for page, text in native_text.items()):
        return None, {**receipt, "mode": "native_changed"}
    if scanned != readable:
        return None, {**receipt, "mode": "scan_unresolved"}
    return _index_document(executable, processed, folder), {**receipt, "mode": "image_ocr"}


def require_complete_pdf_ocr(receipt):
    if receipt and receipt["mode"] == "native_changed":
        raise StudioError("DOCUMENT_OCR_INCOMPLETE", "Documa OCR 會替換原生文字，已保留原始文件索引。")
    if receipt and receipt["mode"] == "scan_unresolved":
        raise StudioError("DOCUMENT_OCR_INCOMPLETE", "Documa 未取得所有掃描候選頁的文字，已保留原始文件索引。")


def search_document_index(executable, index_path, query, *, directory, route="auto", include_pdf_spans=False):
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 1000:
        raise StudioError("DOCUMENT_QUERY", "文件查詢須有 1–1000 個字元。")
    if route not in {"auto", "lexical-first", "graph-first", "overview"}:
        raise StudioError("DOCUMENT_QUERY", "未知的 Documa 查詢路徑。")
    found = call_documa(
        executable,
        "context-search",
        "--route",
        route,
        "--max-evidence-blocks",
        "3",
        "--",
        index_path,
        query,
        directory=directory,
    )
    spans = _pdf_spans(index_path, {item["blockId"] for item in found["candidates"]}) if include_pdf_spans else {}
    candidates = []
    for item in found["candidates"]:
        row = {
            key: item[key]
            for key in (
                "blockId",
                "title",
                "snippet",
                "graphPath",
                "sourceSpan",
                "reasons",
            )
            if key in item
        }
        if row.get("title") == item.get("sourceLocator"):
            row["title"] = "文件"
        if "sourceSpan" not in row and (span := spans.get(row.get("blockId"))):
            row["sourceSpan"] = span
        candidates.append(row)
    return {
        "candidates": candidates,
        "graph_used": found["graphUsed"],
        "route": found["route"],
    }


def _pdf_spans(index_path, block_ids):
    if not block_ids:
        return {}
    context = json.loads(index_path.read_bytes())
    spans = {}
    for block in context["blocks"]:
        if block["blockId"] not in block_ids:
            continue
        metadata = block.get("metadata", {})
        pages = metadata.get("pageRefs")
        if not isinstance(pages, list) or not pages or any(type(page) is not int or page < 1 for page in pages):
            continue
        span = {"pageRefs": pages}
        boxes = metadata.get("bboxRefs")
        if isinstance(boxes, list) and boxes and all(
            isinstance(box, list) and len(box) == 4
            and all(type(value) in (int, float) and math.isfinite(value) for value in box) for box in boxes
        ):
            span["bboxRefs"] = boxes
        spans[block["blockId"]] = span
    return spans


def load_skills(workspace, task, *, skill_names=(), max_tokens=None):
    """Only Documa's operator-configured trusted catalog can supply instructions."""
    if not isinstance(task, str) or not 1 <= len(task.strip()) <= 16000:
        raise StudioError("INPUT_INVALID", "請提供 1–16000 個字元的載入任務。")
    if (
        not isinstance(skill_names, (tuple, list))
        or len(skill_names) > 20
        or any(
            not isinstance(name, str) or not 1 <= len(name.strip()) <= 200
            for name in skill_names
        )
        or (
            max_tokens is not None
            and (type(max_tokens) is not int or not 1 <= max_tokens <= 100000)
        )
    ):
        raise StudioError("INPUT_INVALID", "技能名稱、數量或 token 預算無效。")
    store = Path(os.environ.get("ROUTINEKEEL_DOCUMA_SKILL_STORE", ""))
    if not store.is_absolute() or not store.is_dir():
        return {
            "status": "needs_narrowing",
            "code": "SKILL_CONFIG_MISSING",
            "candidates": [],
        }
    return load_skill_bundle(
        documa_cli(workspace), store, task, skill_names, max_tokens=max_tokens
    )


def load_skill_bundle(executable, store, task, skill_names, *, max_tokens=None):
    options = ["--store-dir", str(store.resolve())]
    for name in skill_names:
        options.append("--skill=" + name)
    if max_tokens is not None:
        options.extend(["--max-tokens", str(max_tokens)])
    return call_documa(
        executable,
        "skills",
        "load",
        *options,
        "--",
        task,
        directory=store,
        allow_unsuccessful=True,
    )
