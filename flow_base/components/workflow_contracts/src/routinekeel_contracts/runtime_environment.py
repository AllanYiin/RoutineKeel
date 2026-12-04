"""Locate the Python environment owned by a RoutineKeel workspace."""

import json
import os
import re
from pathlib import Path

PRODUCT_MANIFEST = "product/routinekeel-product.json"
PRODUCT_STATE = Path("flow_base/share_states/product")
PRODUCT_ENVIRONMENT_MARKER = ".routinekeel-product"
WORKFLOW_PACKAGE_FORMAT = 1


def python_in(environment):
    return environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def product_manifest_path(root):
    manifest = root / PRODUCT_MANIFEST
    return manifest if manifest.is_file() else root / "routinekeel-product.json"


def product_upgrade_error(workspace):
    root = Path(workspace).resolve()
    pending = root / PRODUCT_STATE / "pending-upgrade.json"
    if product_manifest_path(root).is_file() and (pending.exists() or pending.is_symlink()):
        return {
            "code": "PRODUCT_UPGRADE_PENDING",
            "message": "工作區升級尚未完成。請用根目錄啟動器繼續原升級或回復。",
        }
    return None


def product_environment(prefix):
    environment = Path(prefix).resolve()
    generation = environment.parent
    marker = environment / PRODUCT_ENVIRONMENT_MARKER
    if (environment.name == ".venv" and generation.parent.name == "venvs"
            and generation.parent.parent.name == "product"
            and re.fullmatch(r"[0-9a-f]{16}", generation.name)
            and marker.is_file() and not marker.is_symlink()):
        return environment
    return None


def active_product_environment(root):
    state = root / PRODUCT_STATE
    receipt = state / "active.json"
    if receipt.is_symlink() or not receipt.is_file():
        return None
    try:
        generation = json.loads(receipt.read_text(encoding="utf-8"))["generation"]
    except (TypeError, ValueError, KeyError, OSError):
        return None
    if not isinstance(generation, str) or not re.fullmatch(r"[0-9a-f]{16}", generation):
        return None
    environment = state / "venvs" / generation / ".venv"
    if environment.resolve() != environment or not python_in(environment).is_file():
        return None
    return product_environment(environment)


def workspace_environment(workspace):
    root = Path(workspace).resolve()
    if product_manifest_path(root).is_file():
        return active_product_environment(root)
    base = root / "flow_base"
    shared = root / ".venv"
    if shared.exists() or any((base / name).is_file() for name in ("start.ps1", "start.sh")):
        return shared
    development = base / ".venv"
    if development.exists():
        return development
    return None
