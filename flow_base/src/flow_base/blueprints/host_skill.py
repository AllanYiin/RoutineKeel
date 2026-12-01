"""Read the built-in workflow delivery skill without inspecting workspace inputs."""

import hashlib
import json
from importlib.resources import files
from pathlib import Path

from ..runtime import FlowError

NAME = "routinekeel-internal"
SECTIONS = {
    "design": "草擬、流程變更與初稿確認",
    "review": "工具預檢、定稿校閱與送交",
    "delivery": "工作流補強、驗證、安裝與分享",
}
OPERATIONS = ("host_contract", "skill_section")
ENTRY_INSTRUCTION = (
    "For workflow authoring, revision, tool binding or delivery, begin with host_contract "
    "on workflow_design. Read host_skill.entry, then request only the "
    "current skill_section. Use status on the original work when resuming. "
    "For routine execution of an installed workflow, use its existing execution entry point."
)


def _read(relative):
    packaged = files("flow_base").joinpath("_skills", NAME)
    module = Path(__file__).resolve()
    try:
        if module.parents[2].name == "src" and not packaged.is_dir():
            # Editable installs read the same source used by the build hook.
            packaged = module.parents[4] / "skills" / NAME
        return packaged.joinpath(*relative.split("/")).read_bytes()
    except OSError as error:
        raise FlowError("DEPENDENCY_UNAVAILABLE", "缺少 RoutineKeel 內建工作流交付技能。") from error


def skill_index(first_section):
    entry = _read("SKILL.md")
    text = entry.decode("utf-8")
    lines = text.split("---", 2)[1].splitlines()
    metadata = next(line.removeprefix("metadata: ") for line in lines if line.startswith("metadata: "))
    return {
        "name": NAME,
        "version": json.loads(metadata)["version"],
        "entry": text,
        "entry_sha256": hashlib.sha256(entry).hexdigest(),
        "first_section": first_section,
        "sections": dict(SECTIONS),
    }


def skill_section(payload):
    if not isinstance(payload, dict) or set(payload) != {"section"}:
        raise FlowError("INVALID_CONFIGURATION", "請以 section 指定一個內建技能章節。")
    section = payload["section"]
    if not isinstance(section, str) or section not in SECTIONS:
        raise FlowError("INVALID_CONFIGURATION", "請使用 host_contract 列出的技能章節。")
    data = _read(f"references/operations/{section}.md")
    return {
        "name": NAME,
        "section": section,
        "content": data.decode("utf-8"),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
