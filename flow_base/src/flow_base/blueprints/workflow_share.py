"""Expose verified versions as explicitly approved, portable workflow packages."""

import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from routinekeel_contracts.errors import StudioError
from routinekeel_contracts.privacy import contains_private_data
from routinekeel_contracts.skill_files import (
    SKILL_BUNDLE,
    check_skill_bundle,
    is_skill_text,
)

from ..outputs import reject_links
from ..package_updates import _members, _read_archive
from ..runtime import FlowError, atomic_bytes, atomic_json, digest, read_json, sha256
from . import installer
from .adapter import ADAPTER_SOURCE
from .finalized_versions import _candidate, get_version
from .ir import check_with_studio
from .source import inspect_blueprint, require

_EMAIL = re.compile(r"(?<![\w.-])[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z][A-Za-z0-9-]*(?![\w.-])")
_PRIVATE_NAME = re.compile(r"(?:^|[_.-])(?:secrets?|credentials?|passwords?|tokens?|cookies?|private)(?:[_.-]|$)",
                           re.IGNORECASE)
_HISTORY = {"project_id", "interview_revision", "proposal_id", "decisions_hash"}
_OUTER = {"flow.json", "workflow.ir.json", "AGENTS.md", "README.md", "PROVENANCE.md", "settings.example.json"}
_PORTABLE = {"portable-workflow.json", "source.blueprint"}
_PORTABLE_FORMAT = "routinekeel.workflow.portable.v1"


def _blocked(member, reason):
    # Keep the report useful without echoing paths or private content from the member.
    label = member if not contains_private_data(member) and not _EMAIL.search(member) else "受保護成員"
    raise FlowError("WORKFLOW_SHARE_BLOCKED", "此版本含未能安全分享的內容。",
                    member=label, reason=reason,
                    next_action="將當地資料改為具名輸入或移除私人附件，校閱與驗證改版後再匯出。")


def _has_email(value):
    if isinstance(value, dict):
        return any(_has_email(key) or _has_email(item) for key, item in value.items())
    if isinstance(value, list):
        return any(_has_email(item) for item in value)
    return isinstance(value, str) and bool(_EMAIL.search(value))


def _audit(name, raw):
    if any(_PRIVATE_NAME.search(part) for part in PurePosixPath(name).parts):
        _blocked(name, "檔名涉及私人資料或憑證。")
    if not is_skill_text(name):
        _blocked(name, "成員格式無法檢查。")
    try:
        text = raw.decode("utf-8-sig")
        value = json.loads(text) if name.endswith(".json") else text
    except (ValueError, UnicodeError) as exc:
        raise FlowError("WORKFLOW_SHARE_BLOCKED", "成員無法讀取為可檢查的文字。") from exc
    if "\x00" in text or contains_private_data(value) or _has_email(value):
        _blocked(name, "成員含憑證、本機位置、郵件地址或其他私人資料。")


def _source_members(raw, *, remove_history):
    source, files = inspect_blueprint(raw)
    require(source.get("blueprint_schema_version") == 2, "分享套件須使用已定稿的 Graph 工作流。")
    if remove_history:
        files["blueprint.json"] = installer.encoded(_public_graph(source["graph"]))
    elif _HISTORY & source["graph"].get("provenance", {}).keys():
        _blocked("blueprint.json", "分享來源仍含工作區的設計歷史。")
    skills = {}
    for name, data in sorted(files.items()):
        if name == "blueprint.json":
            _audit(name, data)
            continue
        parts = PurePosixPath(name).parts
        if len(parts) < 3 or parts[0] != "skills":
            _blocked(name, "成員不在分享的工作流或技能清單內。")
        if name == f"skills/{parts[1]}/{SKILL_BUNDLE}":
            try:
                nested = check_skill_bundle(data)
            except StudioError:
                _blocked(name, "技能 ZIP 不符合安全包裝契約。")
            for nested_name, nested_data in nested.items():
                _audit(f"skills/{parts[1]}/{nested_name}", nested_data)
        else:
            _audit(name, data)
        skills.setdefault(parts[1], []).append({"member": name, "sha256": hashlib.sha256(data).hexdigest()})
    return files, skills


def _public_graph(graph):
    return {**graph, "provenance": {
        key: item for key, item in graph.get("provenance", {}).items() if key not in _HISTORY
    }}


def _zip_source(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(f"design/{name}", (2020, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def _audit_wheel(manifest, files):
    module = manifest.python_module
    metadata = f"{module}-{manifest.version}.dist-info"
    sources = {"__init__.py", "adapter.py", "plan.json", "tool-signatures.json", "source.blueprint", "conversion.json"}
    expected = {f"{module}/{name}" for name in sources} | {f"{metadata}/{name}" for name in ("METADATA", "WHEEL", "RECORD")}
    wheel = {}
    with zipfile.ZipFile(io.BytesIO(files[manifest.package])) as archive:
        for info, _ in _members(archive, limit=32 * 1024**2, count=16):
            if info.is_dir() or info.filename != info.orig_filename or info.filename not in expected:
                _blocked(info.filename, "wheel 成員不在受控工作流清單中。")
            wheel[info.filename] = archive.read(info)
    require(set(wheel) == expected, "分享 wheel 缺少必要成員。")
    require(wheel[f"{module}/adapter.py"] == ADAPTER_SOURCE and not wheel[f"{module}/__init__.py"],
            "分享只接受受控工作流執行器。")
    for name in ("METADATA", "WHEEL", "RECORD"):
        _audit(f"{metadata}/{name}.txt", wheel[f"{metadata}/{name}"])
    return {name: wheel[f"{module}/{name}"] for name in sources}


def _check_artifact(workspace, manifest, files, registry):
    require(set(files) == _OUTER | {manifest.package}, "分享套件含有未經許可的檔案。")
    for name in _OUTER:
        _audit(name, files[name])
    with installer._temporary_check(workspace.root, "rk-share-check-") as area:
        package = Path(area)
        for name, data in files.items():
            (package / name).write_bytes(data)
        validation = check_with_studio(json.loads(files["workflow.ir.json"]), registry, package)
    require(validation["status"] == "PASS", "分享包未通過必要的工作流與 wheel 驗證。")


def _export_archive(workspace, item):
    _, manifest, files, _ = _candidate(workspace, item, check_live=False)
    require(set(files) == _OUTER | {manifest.package}, "定稿版含有未經許可的套件檔案。")
    wheel = _audit_wheel(manifest, files)
    source_files, skills = _source_members(wheel["source.blueprint"], remove_history=True)
    raw = _zip_source(source_files)
    inspect_blueprint(raw)
    portable = {
        "format": _PORTABLE_FORMAT, "workflow_id": manifest.id, "version": manifest.version,
        "source_sha256": hashlib.sha256(raw).hexdigest(),
    }
    members = {"portable-workflow.json": installer.encoded(portable), "source.blueprint": raw}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(members.items()):
            info = zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0))
            archive.writestr(info, data, zipfile.ZIP_DEFLATED)
    data = buffer.getvalue()
    return data, hashlib.sha256(data).hexdigest(), members, skills


def _destination(service, value):
    require(isinstance(value, str) and value.strip(), "請指定分享 ZIP 的本機位置。")
    requested = Path(value).expanduser()
    requested = requested if requested.is_absolute() else service.workspace.root / requested
    reject_links(requested)
    path = service._path(requested, allow_external=False)
    protected = {"flow_base", "workflow_studio", "workflows", "blueprints", "share_states", "share_logs", ".venv"}
    relative = path.relative_to(service.workspace.root)
    require(relative.parts and path.suffix.lower() == ".zip"
            and not any(part.startswith(".") for part in relative.parts)
            and relative.parts[0].casefold() not in protected, "請將分享 ZIP 放在工作區的分享位置。")
    return path


def _preview(service, state, payload):
    require(set(payload) == {"destination"}, "請提供分享 ZIP 的目的位置。")
    require(state.get("finalized"), "定稿通過後才可匯出分享。")
    destination = _destination(service, payload["destination"])
    item = get_version(service.workspace, state["finalized"]["reference"])
    require(item is not None and item == state["finalized"], "定稿版本的分享來源已變更。")
    content, archive_hash, files, skills = _export_archive(service.workspace, item)
    preview = {
        "work_id": state["work_id"], "workflow": item["reference"], "destination": str(destination),
        "source_sha256": item["archive_sha256"], "archive_sha256": archive_hash,
        "members": [{"name": name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
                    for name, data in sorted(files.items())],
        "skills": skills,
    }
    return {**preview, "scope_hash": digest(preview)}, content, destination


def preview_share(service, state, payload):
    preview, _, destination = _preview(service, state, payload)
    if destination.exists():
        raise FlowError("WORKFLOW_SHARE_DESTINATION", "分享目的地已有檔案，請另選位置。")
    return preview


def export_share(service, state, payload, request_id, request_hash):
    require(set(payload) == {"destination", "scope_hash", "approved_skills", "user_text"}
            and isinstance(payload["user_text"], str) and 0 < len(payload["user_text"].strip()) <= 4000,
            "請先檢視分享清單，並保存使用者的實際匯出確認。")
    answer = payload["user_text"].strip().rstrip("。！.!").strip().casefold()
    require(answer in {"是", "yes", "匯出分享", "確認匯出分享", "同意匯出分享", "請匯出分享",
                       "是，匯出分享", "export for sharing"},
            "請提供使用者明確同意這次匯出分享的實際答覆。")
    preview, content, destination = _preview(service, state, {"destination": payload["destination"]})
    if preview["scope_hash"] != payload["scope_hash"]:
        raise FlowError("REVISION_CONFLICT", "分享版本、套件或目的位置已變更，請先重新預覽。")
    approved = payload["approved_skills"]
    require(isinstance(approved, list) and all(isinstance(name, str) for name in approved)
            and sorted(approved) == sorted(preview["skills"]), "請確認這次隨工作流分享的技能。")
    runtime = service.workspace.runtime
    ticket = runtime.home / "workflow_share_receipts" / state["work_id"] / (digest(request_id) + ".json")
    reject_links(ticket)
    with runtime.lock("workflow-share:" + str(destination).casefold(), timeout=10):
        reject_links(destination)
        if ticket.is_file():
            prior = read_json(ticket)
            if prior["request_hash"] != request_hash:
                raise FlowError("REVISION_CONFLICT", "此分享請求識別碼已用於其他內容。")
            if destination.is_file() and sha256(destination) == preview["archive_sha256"]:
                receipt = {**prior, "status": "exported"}
                atomic_json(ticket, receipt)
                return receipt
            if prior["status"] == "exported":
                raise FlowError("WORKFLOW_SHARE_DESTINATION", "已匯出的檔案已移動或變更，請另建分享請求。")
        elif destination.exists():
            raise FlowError("WORKFLOW_SHARE_DESTINATION", "分享目的地已有檔案，請另選位置。")
        record = {**preview, "request_id": request_id, "request_hash": request_hash,
                  "user_text": payload["user_text"], "status": "pending"}
        atomic_json(ticket, record)
        reject_links(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory(prefix=".rk-share-", dir=destination.parent) as area:
                temporary = Path(area) / "workflow.zip"
                atomic_bytes(temporary, content)
                if os.name == "nt":
                    temporary.rename(destination)
                else:
                    os.link(temporary, destination)
        except OSError as exc:
            raise FlowError("WORKFLOW_SHARE_DESTINATION", "無法在目的位置安全建立分享檔。") from exc
        record["status"] = "exported"
        atomic_json(ticket, record)
        return record


def audit_import(service, path):
    from ..package_updates import MAX_ZIP

    require(path.is_file() and 0 < path.stat().st_size <= MAX_ZIP, "分享 ZIP 不存在或超過大小限制。")
    with path.open("rb") as stream:
        data = stream.read(MAX_ZIP + 1)
    require(len(data) <= MAX_ZIP and zipfile.is_zipfile(io.BytesIO(data)), "分享 ZIP 格式或大小不符。")
    archive_digest = hashlib.sha256(data).hexdigest()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if "portable-workflow.json" in archive.namelist():
            members = {}
            for info, _ in _members(archive, limit=MAX_ZIP, count=2):
                require(not info.is_dir() and info.filename == info.orig_filename
                        and info.filename in _PORTABLE and info.filename not in members,
                        "可攜 ZIP 含有不明或重複成員。")
                members[info.filename] = archive.read(info)
            require(members.keys() == _PORTABLE, "可攜 ZIP 缺少必要成員。")
            _audit("portable-workflow.json", members["portable-workflow.json"])
            manifest = json.loads(members["portable-workflow.json"])
            raw = members["source.blueprint"]
            source_files, _ = _source_members(raw, remove_history=False)
            graph = json.loads(source_files["blueprint.json"])
            identity = graph["workflow"]["id"], graph["workflow"]["version"]
            require(manifest == {
                "format": _PORTABLE_FORMAT, "workflow_id": identity[0], "version": identity[1],
                "source_sha256": hashlib.sha256(raw).hexdigest(),
            }, "可攜 ZIP 的工作流版本或藍圖指紋不符。")
            return identity[0], identity[1], raw, archive_digest
    manifest, files, _, archive_hash = _read_archive(path)
    require(archive_hash == archive_digest, "分享 ZIP 在匯入期間已變更。")
    wheel = _audit_wheel(manifest, files)
    registry = json.loads(wheel["tool-signatures.json"])
    for name in ("plan.json", "tool-signatures.json", "conversion.json"):
        _audit(name, wheel[name])
    source_files, _ = _source_members(wheel["source.blueprint"], remove_history=False)
    source = json.loads(source_files["blueprint.json"])
    require((source["workflow"]["id"], source["workflow"]["version"]) == (manifest.id, manifest.version),
            "分享來源與工作流版本不一致。")
    _check_artifact(service.workspace, manifest, files, registry)
    return manifest.id, manifest.version, wheel["source.blueprint"], archive_hash
