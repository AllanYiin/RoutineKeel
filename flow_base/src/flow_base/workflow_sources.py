"""Locate persisted workflow version sources by their content digest."""

import re

from .outputs import reject_links
from .runtime import FlowError

WORKFLOW_SOURCES = "workflow_sources"
LEGACY_DRAFT_SOURCES = "blueprint_drafts"


def directory(home, source_hash):
    if not isinstance(source_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", source_hash):
        raise FlowError("INVALID_CONFIGURATION", "工作流版本來源指紋無效。")
    folder = home / WORKFLOW_SOURCES / source_hash
    reject_links(folder)
    if not folder.exists():
        legacy = home / LEGACY_DRAFT_SOURCES / source_hash
        if legacy.exists() or legacy.is_symlink():
            reject_links(legacy)
            return legacy
    return folder
