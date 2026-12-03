"""Preview, publish and verify minimal portable Run evidence."""

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZIP_STORED, BadZipFile, ZipFile, ZipInfo

from ..outputs import reject_links
from ..runtime import FlowError, canonical, digest
from .evidence_facts import SHA256, bounded_bytes, checked_text, run_evidence

BUNDLE_VERSION = 1
MAX_DOCUMENT = 2 * 1024**2
MAX_ARTIFACT = 5 * 1024**3
PROOF_NAME = "provenance.jsonl"
REPOSITORY = "AllanYiin/RoutineKeel"
WORKFLOW = REPOSITORY + "/.github/workflows/packages.yml"
REPORT_NAME = "evidence.json"
FIELDS = frozenset({"identifiers", "workflow", "inputs", "artifacts", "capabilities", "approval", "receipts", "provenance"})
ARTIFACT_ID = re.compile(r"artifact_[1-9][0-9]{0,4}")
MISSING = {"workflow_sha256", "package_sha256", "spec_sha256", "input_fingerprint_missing",
           "delivery_evidence_missing", "external_delivery_not_selected", "delivery_manifest_changed",
           "delivery_manifest_incomplete", "delivery_manifest_unavailable", "artifact_fingerprints_missing",
           "terminal_delivery_evidence_missing"}


def allowed_path(workspace, value, authorized, *, output=False):
    if not isinstance(value, (str, Path)) or not str(value).strip():
        raise FlowError("INVALID_CONFIGURATION", "請指定本機檔案路徑。")
    path = Path(os.path.abspath(workspace.root / Path(value).expanduser()))
    if path.anchor.startswith(("//", "\\\\")) or (not path.is_relative_to(workspace.root) and path not in authorized):
        raise FlowError("PERMISSION_DENIED", "此檔案不在已授權的本機範圍。")
    try:
        reject_links(path)
    except (OSError, FlowError) as exc:
        raise FlowError("PERMISSION_DENIED", "證據包路徑不得包含連結。") from exc
    if output and any(path.is_relative_to(root) for root in (workspace.runtime.home, workspace.runtime.logs)):
        raise FlowError("PERMISSION_DENIED", "請將證據包存放於狀態與日誌目錄之外。")
    return path


def proof_data(workspace, proof, authorized):
    if not isinstance(proof, dict) or set(proof) != {"bundle", "commit", "asset_sha256"}:
        raise FlowError("INVALID_CONFIGURATION", "來源證明需要本機 bundle、發行提交與資產 SHA-256。")
    commit = checked_text(proof["commit"], re.compile(r"[a-f0-9]{40}"))
    asset = checked_text(proof["asset_sha256"], SHA256)
    if not commit or not asset:
        raise FlowError("INVALID_CONFIGURATION", "請提供正式發行的提交與 SHA-256。")
    path = allowed_path(workspace, proof["bundle"], authorized)
    try:
        data = bounded_bytes(path, MAX_DOCUMENT)
        try:
            objects = [json.loads(data)]
        except json.JSONDecodeError:
            objects = [json.loads(line) for line in data.splitlines() if line.strip()]
        if not 1 <= len(objects) <= 128 or any(not isinstance(item, dict) or "mediaType" not in item for item in objects):
            raise ValueError("Expected a Sigstore bundle or bundle JSON lines")
    except (OSError, TypeError, ValueError, RecursionError) as exc:
        raise FlowError("RESOURCE_INTEGRITY_FAILED", "無法讀取有界的簽發證明。") from exc
    return {"status": "verification_required", "repository": REPOSITORY, "workflow": WORKFLOW,
            "commit": commit, "asset_sha256": asset, "bundle_sha256": hashlib.sha256(data).hexdigest()}, data


def preview(workspace, run_id, *, format="json", omit=(), destination=None, proof=None, authorized=frozenset()):
    if format not in {"json", "zip"} or not isinstance(omit, (list, tuple)) or not all(
        isinstance(field, str) and field in FIELDS for field in omit
    ):
        raise FlowError("INVALID_CONFIGURATION", "請選擇 JSON／ZIP 及可省略的分享欄位。")
    omitted = set(omit)
    target = allowed_path(workspace, destination, authorized, output=True) if destination is not None else None
    if target is not None and target.suffix.lower() != "." + format:
        raise FlowError("INVALID_CONFIGURATION", "匯出副檔名必須符合選擇的格式。")
    if proof is not None and (format != "zip" or "provenance" in omitted):
        raise FlowError("INVALID_CONFIGURATION", "附簽發證明須選 ZIP 並保留來源證明欄位。")
    facts, missing = run_evidence(workspace, run_id)
    provenance, attached = ({"status": "provenance_unavailable"}, None) if proof is None else proof_data(
        workspace, proof, authorized,
    )
    facts["provenance"] = provenance
    for key in omitted:
        facts[key] = {"status": "withheld"}
    missing = [item for item in missing if not (
        ("workflow" in omitted and item.endswith("_sha256")) or
        ("inputs" in omitted and item == "input_fingerprint_missing") or
        ("artifacts" in omitted and item == "artifact_fingerprints_missing")
    )]
    content = {"bundle_version": BUNDLE_VERSION, "run_evidence_status": "partial" if missing or omitted else "complete",
               "missing": sorted(set(missing)), "withheld": sorted(omitted), **facts}
    fingerprint = digest(content)
    scope = digest({"content_sha256": fingerprint, "format": format, "destination": str(target) if target else None})
    return {"status": "preview", "format": format, "scope_sha256": scope, "content_sha256": fingerprint,
            "share_fields": sorted(key for key in content if key not in omitted), "content": content,
            "destination": str(target) if target else None,
            "includes_signed_proof": attached is not None}, target, attached


def export(workspace, run_id, *, scope_sha256, destination, format="json", omit=(), proof=None, authorized=frozenset()):
    review, target, attached = preview(workspace, run_id, format=format, omit=omit, destination=destination,
                                      proof=proof, authorized=authorized)
    if target is None or scope_sha256 != review["scope_sha256"]:
        raise FlowError("STATE_CONFLICT", "請先預覽實際分享範圍與輸出位置，再以該次指紋確認。")
    content = review["content"]
    raw = (canonical({"content": content, "content_sha256": review["content_sha256"],
                      "approval": {"status": "confirmed", "scope_sha256": scope_sha256}}) + "\n").encode()
    if len(raw) > MAX_DOCUMENT:
        raise FlowError("RESOURCE_INTEGRITY_FAILED", "證據包超過資料大小上限。")
    if format == "zip":
        buffer = io.BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr(ZipInfo(REPORT_NAME), raw)
            if attached is not None:
                archive.writestr(ZipInfo(PROOF_NAME), attached)
        raw = buffer.getvalue()
    publish(target, raw)
    return {"status": "exported", "content_sha256": review["content_sha256"], "scope_sha256": scope_sha256,
            "export_sha256": hashlib.sha256(raw).hexdigest(), "path": str(target), "format": format}


def publish(target, data):
    staging = None
    try:
        if not target.parent.is_dir():
            raise FlowError("PERMISSION_DENIED", "請選擇已存在的本機匯出資料夾。")
        with tempfile.NamedTemporaryFile(prefix=".rk-evidence-", dir=target.parent, delete=False) as stream:
            staging = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        reject_links(target)
        if os.name == "nt":
            os.rename(staging, target)
        else:
            os.link(staging, target)
    except FileExistsError as exc:
        raise FlowError("OUTPUT_EXISTS", "此證據包路徑已存在。") from exc
    except OSError as exc:
        raise FlowError("DIAGNOSTIC_PERSIST_FAILED", "無法在此路徑建立證據包。") from exc
    finally:
        if staging is not None:
            staging.unlink(missing_ok=True)


def read_bundle(path):
    data = bounded_bytes(path, 2 * MAX_DOCUMENT + 4096)
    attached = None
    if path.suffix.lower() == ".zip":
        with ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            names = {info.filename for info in entries}
            if (REPORT_NAME not in names or not names <= {REPORT_NAME, PROOF_NAME} or len(entries) != len(names)
                    or any(info.file_size > MAX_DOCUMENT or info.compress_type != ZIP_STORED or info.flag_bits & 1
                           for info in entries)):
                raise ValueError("Invalid evidence archive members")
            data = archive.read(REPORT_NAME)
            if PROOF_NAME in names:
                attached = archive.read(PROOF_NAME)
    if len(data) > MAX_DOCUMENT:
        raise ValueError("Evidence JSON exceeds limit")
    result = json.loads(data)
    content, declared = result["content"], result["content_sha256"]
    if (not isinstance(content, dict) or content.get("bundle_version") != BUNDLE_VERSION
            or content.get("run_evidence_status") not in {"complete", "partial"}
            or not checked_text(declared, SHA256) or digest(content) != declared):
        raise ValueError("Evidence content checksum mismatch")
    expected = content.get("provenance", {}).get("bundle_sha256")
    if attached is not None and hashlib.sha256(attached).hexdigest() != expected:
        raise ValueError("Attestation bundle checksum mismatch")
    return content, declared, attached


def observed_file(path):
    reject_links(path)
    try:
        if not path.is_file() or path.stat().st_size > MAX_ARTIFACT:
            return None, None
        with path.open("rb") as stream:
            checksum = hashlib.sha256()
            size = 0
            before = os.fstat(stream.fileno())
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                size += len(block)
                if size > MAX_ARTIFACT:
                    return None, None
                checksum.update(block)
            after = path.stat()
            if (not os.path.samestat(before, after) or before.st_mtime_ns != after.st_mtime_ns
                    or size != before.st_size or size != after.st_size):
                raise ValueError("Artifact changed while reading")
    except (OSError, ValueError):
        return None, None
    return checksum.hexdigest(), size


def verify_provenance(proof, attached, artifact, trust_root):
    if proof.get("status") == "withheld":
        return "withheld"
    if attached is None:
        return "missing_proof"
    if artifact is None:
        return "missing_release_asset"
    expected, _ = observed_file(artifact)
    if expected is None:
        return "missing_release_asset"
    if expected != proof.get("asset_sha256"):
        return "release_asset_digest_mismatch"
    if trust_root is None:
        return "missing_trusted_root"
    try:
        root = bounded_bytes(trust_root, MAX_DOCUMENT)
    except (OSError, ValueError):
        return "missing_trusted_root"
    commit = checked_text(proof.get("commit"), re.compile(r"[a-f0-9]{40}"))
    if not commit or proof.get("repository") != REPOSITORY or proof.get("workflow") != WORKFLOW:
        return "proof_identity_mismatch"
    gh = shutil.which("gh")
    if gh is None:
        return "verifier_unavailable"
    try:
        with tempfile.TemporaryDirectory(prefix="rk-evidence-verification-") as folder:
            independent_root = Path(folder) / "trusted-root.jsonl"
            bundle = Path(folder) / PROOF_NAME
            independent_root.write_bytes(root)
            bundle.write_bytes(attached)
            result = subprocess.run([gh, "attestation", "verify", str(artifact), "--repo", REPOSITORY,
                "--hostname", "github.com", "--bundle", str(bundle), "--custom-trusted-root", str(independent_root),
                "--signer-workflow", WORKFLOW, "--source-ref", "refs/heads/main", "--source-digest", commit,
                "--signer-digest", commit, "--deny-self-hosted-runners", "--predicate-type", "https://slsa.dev/provenance/v1",
                "--format", "json"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                timeout=40, check=False,
                env={**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"})
    except (OSError, subprocess.TimeoutExpired):
        return "verifier_unavailable"
    if result.returncode:
        return "proof_invalid"
    try:
        subject_matches = any(subject["digest"]["sha256"] == expected for row in json.loads(result.stdout)
                              for subject in row["verificationResult"]["statement"]["subject"])
    except (TypeError, ValueError, KeyError):
        return "proof_invalid"
    return "verified" if subject_matches else "proof_invalid"


def verify(workspace, bundle, *, artifacts=None, release_asset=None, trusted_root=None, expected_sha256=None,
           authorized=frozenset()):
    path = allowed_path(workspace, bundle, authorized)
    try:
        content, checksum, attached = read_bundle(path)
        declared = content["artifacts"]
        if isinstance(declared, dict) and declared.get("status") == "withheld":
            declared = []
        expected_files = {row["artifact_id"]: (row["sha256"], row["size_bytes"]) for row in declared}
        if len(expected_files) != len(declared) or any(
            not checked_text(name, ARTIFACT_ID) or not checked_text(pair[0], SHA256)
            or type(pair[1]) is not int or pair[1] < 0 for name, pair in expected_files.items()
        ):
            raise ValueError("Invalid artifact fingerprints")
    except (BadZipFile, OSError, KeyError, ValueError, TypeError, AttributeError, RecursionError) as exc:
        raise FlowError("RESOURCE_INTEGRITY_FAILED", "證據包格式或內容指紋不符。") from exc
    artifacts = {} if artifacts is None else artifacts
    if not isinstance(artifacts, dict) or artifacts.keys() - expected_files.keys():
        raise FlowError("INVALID_CONFIGURATION", "只能選取證據包中已宣告的成果識別碼。")
    if expected_sha256 is not None and expected_sha256 != checksum:
        raise FlowError("RESOURCE_INTEGRITY_FAILED", "證據包與獨立取得的預期指紋不符。")
    results = {}
    for name, pair in sorted(expected_files.items()):
        if name not in artifacts:
            results[name] = "missing_file"
            continue
        selected = allowed_path(workspace, artifacts[name], authorized)
        observation = observed_file(selected)
        results[name] = ("missing_file" if observation[0] is None else
                         "digest_match" if observation == pair else "digest_mismatch")
    provenance = verify_provenance(content["provenance"], attached,
                                   allowed_path(workspace, release_asset, authorized) if release_asset else None,
                                   allowed_path(workspace, trusted_root, authorized) if trusted_root else None)
    withheld = content.get("withheld")
    missing = content.get("missing")
    return {"content_sha256": checksum, "integrity": "digest_match", "independent_digest_checked": expected_sha256 is not None,
            "run_evidence_status": content["run_evidence_status"], "artifacts": results, "provenance": provenance,
            "withheld": sorted({item for item in withheld if isinstance(item, str) and item in FIELDS})
            if isinstance(withheld, list) else [],
            "missing": sorted({item for item in missing if isinstance(item, str) and item in MISSING})
            if isinstance(missing, list) else []}
