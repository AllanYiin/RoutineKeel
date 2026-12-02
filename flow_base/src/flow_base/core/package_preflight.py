"""Check a workflow package against local observations, without loading it."""

import os
import platform
import sys
from importlib import metadata
from time import time

from pydantic import ValidationError
from routinekeel_contracts.preflight import HostToolRequirement, WorkflowPreflight

from ..graph.capabilities import read_host_inventory
from ..outputs import reject_links
from ..package_updates import _component
from ..runtime import FlowError, digest
from ..workflow_sources import package_metadata
from ..workspace import Manifest

PREFLIGHT_WINDOW_SECONDS = 15 * 60


def read_path(workspace, name):
    try:
        # Use the same portable components as the ZIP reader, including on POSIX.
        parts = [_component(value) for value in name.split("/")]
        path = workspace.root.joinpath(*parts)
        reject_links(path)
        return path
    except (FlowError, OSError):
        return None


def status_row(status, *, code, **fields):
    return {"status": status, "code": code, **fields}


def choices(current, declared):
    if declared is None:
        return status_row("unknown", code="NOT_DECLARED", observed=current)
    matches = current.casefold() in {value.casefold() for value in declared}
    return status_row("supported" if matches else "blocked", code="MATCH" if matches else "NO_MATCH",
                      observed=current, required=declared)


def version_tuple(value):
    parts = tuple(int(part) for part in value.split("."))
    return (*parts, *(0,) * (3 - len(parts)))


def python_check(declared):
    current = sys.version_info[:3]
    observed = ".".join(map(str, current))
    if declared is None:
        return status_row("unknown", code="NOT_DECLARED", observed=observed, scope="active_runtime")
    minimum, below = version_tuple(declared.minimum), version_tuple(declared.below)
    if minimum >= below:
        return status_row("blocked", code="INVALID_VERSION_RANGE", observed=observed, scope="active_runtime")
    matches = minimum <= current < below
    return status_row("supported" if matches else "blocked", code="MATCH" if matches else "PYTHON_UNAVAILABLE",
                      observed=observed, required=declared.model_dump(), scope="active_runtime")


def tool_check(tool, host):
    if isinstance(tool, HostToolRequirement):
        entry = host.get(tool.host_tool)
        if not isinstance(entry, dict) or entry.get("available") is not True:
            return status_row("unknown", code="HOST_TOOL_NOT_OBSERVED", name=tool.host_tool, required=tool.version)
        version = entry.get("version")
        if not isinstance(version, str) or len(version) > 128:
            return status_row("unknown", code="HOST_TOOL_VERSION_UNKNOWN", name=tool.host_tool, required=tool.version)
        if tool.version is not None and version != tool.version:
            return status_row("blocked", code="VERSION_MISMATCH", name=tool.host_tool, required=tool.version,
                              observed=version)
        return status_row("supported", code="HOST_TOOL_OBSERVED", name=tool.host_tool, required=tool.version,
                          observed=version,
                          observation_sha256=digest([tool.host_tool, version, entry.get("receipt_id")]))
    try:
        installed = metadata.version(tool.distribution)
    except metadata.PackageNotFoundError:
        return status_row("blocked", code="TOOL_UNAVAILABLE", name=tool.distribution, required=tool.version)
    matches = tool.version is None or installed == tool.version
    return status_row("supported" if matches else "blocked", code="MATCH" if matches else "VERSION_MISMATCH",
                      name=tool.distribution, required=tool.version, observed=installed)


def model_check(workspace, model, host):
    if model.file is None:
        for item in host.values():
            profile = item.get("model_profile") if isinstance(item, dict) and item.get("available") is True else None
            if isinstance(profile, dict) and profile.get("model") == model.name and profile.get("digest"):
                return status_row("supported", code="HOST_MODEL_OBSERVED", name=model.name,
                                  observation_sha256=digest([profile["digest"], item.get("receipt_id")]))
        return status_row("unknown", code="MODEL_NOT_LOCALLY_OBSERVABLE", name=model.name)
    path = read_path(workspace, model.file)
    if path is None:
        return status_row("blocked", code="PATH_OUTSIDE_SCOPE", name=model.name)
    found = path.is_file()
    return status_row("supported" if found else "blocked", code="FILE_PRESENT" if found else "MODEL_UNAVAILABLE",
                      name=model.name, path=model.file)


def path_check(workspace, declared):
    path = read_path(workspace, declared.path)
    if path is None:
        return status_row("blocked", code="PATH_OUTSIDE_SCOPE", access=declared.access)
    if declared.access == "write":
        return status_row("unknown", code="CONFIRM_PERMISSION", requires_confirmation=True,
                          access=declared.access, path=declared.path)
    found = path.exists()
    return status_row("supported" if found else "blocked", code="PATH_PRESENT" if found else "PATH_UNAVAILABLE",
                      access=declared.access, path=declared.path)


def rows(declared, inspect):
    if declared is None:
        return [status_row("unknown", code="NOT_DECLARED")]
    return [inspect(value) for value in declared]


def inspect_package(workspace, archive):
    identity, source = package_metadata(archive)
    try:
        declaration = WorkflowPreflight.model_validate(source if source is not None else {})
    except ValidationError as exc:
        raise FlowError("INVALID_CONFIGURATION", "工作流預檢宣告不符合資料格式。") from exc
    # Iterating an environment mapping gives keys without reading its values.
    environment_keys = set(iter(os.environ))
    host = {}
    if any(isinstance(tool, HostToolRequirement) for tool in declaration.tools or []) or any(
        model.file is None for model in declaration.models or []
    ):
        try:
            inventory = read_host_inventory(workspace.root, refresh=False, local_files_only=True)
        except FlowError:
            inventory = None
        host = inventory["tools"] if inventory else {}

    def credential_check(name):
        present = (name.upper() if os.name == "nt" else name) in environment_keys
        return status_row("supported" if present else "blocked",
                          code="NAME_PRESENT" if present else "CREDENTIAL_UNAVAILABLE", name=name, present=present)

    expected = 2 if identity["format"] == "graph_blueprint" else Manifest.model_fields["schema_version"].default
    format_match = identity["format_version"] == expected
    checks = {
        "format": [status_row("supported" if format_match else "blocked",
                              code="MATCH" if format_match else "FORMAT_UNSUPPORTED", observed=expected)],
        "os": [choices(platform.system(), declaration.os)],
        "architecture": [choices(platform.machine(), declaration.architecture)],
        "python": [python_check(declaration.python)],
        "tools": rows(declaration.tools, lambda tool: tool_check(tool, host)),
        "models": rows(declaration.models, lambda model: model_check(workspace, model, host)),
        "network": rows(declaration.network, lambda destination: status_row(
            "unknown", code="CONFIRM_PERMISSION", requires_confirmation=True, destination=destination)),
        "paths": rows(declaration.paths, lambda value: path_check(workspace, value)),
        "credentials": rows(declaration.credentials, credential_check),
    }
    statuses = {row["status"] for group in checks.values() for row in group}
    status = next(value for value in ("blocked", "unknown", "supported") if value in statuses)
    report = {"schema_version": 1, "status": status, "package": identity, "checks": checks,
              "environment_sha256": digest({"workspace": str(workspace.root), "checks": checks}),
              "expires_at_epoch_seconds": (int(time()) // PREFLIGHT_WINDOW_SECONDS + 1) * PREFLIGHT_WINDOW_SECONDS,
              "requires_confirmation": any(row.get("requires_confirmation", False)
                                           for group in checks.values() for row in group)}
    return {**report, "preflight_sha256": digest(report)}


def check_receipt(workspace, archive, expected):
    report = inspect_package(workspace, archive)
    if report["preflight_sha256"] != expected:
        raise FlowError("PREFLIGHT_STALE", "套件或本機觀測已變更，請重新預檢。")
    if report["status"] == "blocked":
        raise FlowError("INVALID_CONFIGURATION", "請先處理工作流預檢的阻擋項目。")
    return report["package"]["sha256"]
