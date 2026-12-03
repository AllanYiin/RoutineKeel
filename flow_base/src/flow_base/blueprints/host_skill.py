"""Read built-in workflow design skills without inspecting workspace inputs."""

import hashlib
import re
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from routinekeel_contracts.documa import (
    documa_cli,
    index_skill_catalog,
    load_skill_bundle,
    read_skill_resource,
)
from routinekeel_contracts.errors import StudioError

from ..runtime import FlowError

NAME = "routinekeel-internal"
DIAGRAM_NAME = "mermaid-diagram"
DIAGRAM_SECTION = "mermaid"
DOCUMA_NAME = "documa-evidence"
DOCUMA_SECTION = "documa"
LOADER_NAME = "documa-skill-loader"
LOADER_SECTION = "skill-loader"
SKILL_MEMBER = re.compile(r"(?:references|resources)/[a-z0-9_-]+\.md")
SECTIONS = {
    "design": "草擬、流程變更與初稿確認",
    "review": "工具預檢、定稿校閱與送交",
    "delivery": "工作流補強、驗證、安裝與分享",
}
OPERATIONS = ("host_contract", "skill_section")
ENTRY_INSTRUCTION = (
    "For workflow authoring, revision, tool binding or delivery, begin with host_contract "
    "on workflow_design. Use Documa through skill_section to read the current stage and "
    "other built-in skills on demand. Use status on the original work when resuming. "
    "For routine execution of an installed workflow, use its existing execution entry point."
)


def _skill_root(name):
    packaged = files("flow_base").joinpath("_skills", name)
    module = Path(__file__).resolve()
    if module.parents[2].name == "src" and not packaged.is_dir():
        # Editable installs read the same source used by the build hook.
        return module.parents[4] / "skills" / name
    return packaged


def _read(relative, name=NAME):
    try:
        return _skill_root(name).joinpath(*relative.split("/")).read_bytes()
    except OSError as error:
        raise FlowError(
            "DEPENDENCY_UNAVAILABLE",
            f"缺少 RoutineKeel 內建技能檔案 skills/{name}/{relative}。",
        ) from error


def _entry_index(name, entry):
    text = entry.decode("utf-8")
    header = yaml.safe_load(text.split("---", 2)[1])
    return {
        "name": name,
        "version": header.get("version") or header["metadata"]["version"],
        "entry": text,
        "entry_sha256": hashlib.sha256(entry).hexdigest(),
    }


def skill_index(first_section):
    return {
        **_entry_index(NAME, _read("SKILL.md")),
        "first_section": first_section,
        "sections": dict(SECTIONS),
    }


def builtin_skill_index(name, section):
    index = _entry_index(name, _read("SKILL.md", name))
    return {
        "name": index["name"],
        "version": index["version"],
        "entry_sha256": index["entry_sha256"],
        "path": f"skills/{name}/SKILL.md",
        "section": section,
    }


def _stage_skill(source, destination):
    destination.mkdir()
    for child in source.iterdir():
        if isinstance(child, Path) and child.resolve() != child:
            raise FlowError("DEPENDENCY_UNAVAILABLE", "內建技能含有連結，無法載入。")
        if child.is_dir():
            _stage_skill(child, destination / child.name)
        elif child.is_file():
            (destination / child.name).write_bytes(child.read_bytes())


def _load(workspace, name, section, member):
    try:
        executable = documa_cli(workspace)
        source = _skill_root(name)
        if not source.joinpath(*member.split("/")).is_file():
            raise FlowError(
                "DEPENDENCY_UNAVAILABLE", f"缺少內建技能檔案 skills/{name}/{member}。"
            )
        with TemporaryDirectory(prefix="rk-host-skill-") as temporary:
            root = Path(temporary).resolve()
            catalog, store = root / "catalog", root / "store"
            catalog.mkdir()
            _stage_skill(source, catalog / name)
            index_skill_catalog(executable, store, catalog, "routinekeel")
            bundle = load_skill_bundle(
                executable,
                store,
                f"RoutineKeel {name} {section} {member}",
                [f"routinekeel:{name}"],
                max_tokens=8000,
            )
            if bundle.get("status") != "ok" or not bundle.get("rendered_skill_md"):
                raise FlowError(
                    "DOCUMA_SKILL_LOAD",
                    "Documa 無法載入內建技能。",
                    reason=bundle.get("code"),
                )
            if member == "SKILL.md":
                return bundle["rendered_skill_md"]
            skill_id = bundle["selected_skills"][0]["skill_id"]
            return read_skill_resource(executable, store, skill_id, member)
    except StudioError as error:
        raise FlowError(error.code, str(error)) from error


def skill_section(payload, workspace):
    additional = {
        DIAGRAM_SECTION: DIAGRAM_NAME,
        DOCUMA_SECTION: DOCUMA_NAME,
        LOADER_SECTION: LOADER_NAME,
    }
    if (
        isinstance(payload, dict)
        and isinstance(payload.get("section"), str)
        and payload["section"] in additional
    ):
        section = payload["section"]
        member = payload.get("member", "SKILL.md")
        if (
            set(payload) - {"section", "member"}
            or not isinstance(member, str)
            or (member != "SKILL.md" and not SKILL_MEMBER.fullmatch(member))
        ):
            raise FlowError("INVALID_CONFIGURATION", "請指定內建技能的入口或參考檔案。")
        name = additional[section]
    else:
        if not isinstance(payload, dict) or set(payload) != {"section"}:
            raise FlowError(
                "INVALID_CONFIGURATION", "請以 section 指定一個內建技能章節。"
            )
        section = payload["section"]
        if not isinstance(section, str) or section not in SECTIONS:
            raise FlowError(
                "INVALID_CONFIGURATION", "請使用 host_contract 列出的技能章節。"
            )
        name, member = NAME, f"references/operations/{section}.md"
    content = _load(workspace, name, section, member)
    return {
        "name": name,
        "section": section,
        "member": member,
        "content": content,
        "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
    }
