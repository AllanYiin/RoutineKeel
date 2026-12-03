"""Load verified v1 skill attachments through a disposable Documa catalog."""

import re
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from routinekeel_contracts.documa import (
    documa_cli,
    index_skill_catalog,
    load_skill_bundle,
)
from routinekeel_contracts.errors import StudioError
from routinekeel_contracts.paths import safe_relative
from routinekeel_contracts.skill_files import SKILL_BUNDLE, check_skill_bundle

from ..runtime import FlowError


def _skill_text(source, name, alias):
    text = source.decode("utf-8-sig")
    match = re.match(r"^---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, re.DOTALL)
    metadata = yaml.safe_load(match[1]) if match else {}
    if not isinstance(metadata, dict):
        raise TypeError("invalid skill frontmatter")
    metadata.update(name=alias, description=metadata.get("description") or name)
    body = text[match.end() :] if match else text
    return "---\n" + yaml.safe_dump(metadata, allow_unicode=True) + "---\n" + body


def _materialize(catalog, aliases, declared, files):
    for name, payload in files.items():
        if not name.startswith("skills/"):
            continue
        _, key, relative = name.split("/", 2)
        relative = safe_relative(relative)
        if relative == "skill_lifecycle.yaml":
            continue
        target = catalog / aliases[key] / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if relative == "SKILL.md":
            target.write_text(_skill_text(payload, key, aliases[key]), encoding="utf-8")
        else:
            target.write_bytes(payload)
    for key, alias in aliases.items():
        dependencies = [
            f"bundle:{aliases[child]}" for child in declared[key].get("uses", [])
        ]
        (catalog / alias / "skill_lifecycle.yaml").write_text(
            yaml.safe_dump({"dependencies": {"skills": dependencies}}), encoding="utf-8"
        )


def _selected_text(bundle):
    # The rendered wrapper includes temporary source paths and is unsuitable
    # for pinned workflow plans. The loader also returns the selected raw blocks.
    return "\n\n".join(item["text"] for item in bundle["blocks"])


def load_bundled_skills(workspace, plan, source, files):
    selected = [node for node in plan["steps"] if node["skills"]]
    for node in plan["steps"]:
        node["skill_text"] = {}
    if not selected:
        return
    declared = {row["id"]: row for row in source["skills"]["skills"]}
    aliases = {key: f"skill-{number}" for number, key in enumerate(sorted(declared), 1)}
    try:
        executable = documa_cli(workspace)
        with TemporaryDirectory(prefix="rk-bundled-skills-") as temporary:
            directory = Path(temporary)
            catalog, store = directory / "catalog", directory / "store"
            _materialize(catalog, aliases, declared, files)
            index_skill_catalog(executable, store, catalog, "bundle")
            for node in selected:
                referenced = list(node["skills"])
                for key in referenced:
                    referenced.extend(
                        child
                        for child in declared[key].get("uses", [])
                        if child not in referenced
                    )
                for key in referenced:
                    bundle = load_skill_bundle(
                        executable, store, node["title"], [f"bundle:{aliases[key]}"]
                    )
                    if bundle.get("status") != "ok" or not bundle.get(
                        "rendered_skill_md"
                    ):
                        raise FlowError(
                            "DOCUMA_SKILL_LOAD",
                            "Documa 無法載入藍圖內附技能。",
                            skill=key,
                            reason=bundle.get("code"),
                        )
                    node["skill_text"][key] = _selected_text(bundle)
    except (StudioError, OSError, TypeError, ValueError, yaml.YAMLError) as exc:
        raise FlowError(
            "DOCUMA_SKILL_LOAD", "Documa 無法索引或載入藍圖內附技能。"
        ) from exc


def load_reviewed_skill_entries(workspace, attachments, assignments):
    if not assignments:
        return {}
    entries = {}
    for name in assignments:
        prefix = f"skills/{name}/"
        bundle = attachments.get(prefix + SKILL_BUNDLE)
        members = (
            check_skill_bundle(bundle)
            if bundle is not None
            else {
                key.removeprefix(prefix): data
                for key, data in attachments.items()
                if key.startswith(prefix)
            }
        )
        require_entry = members.get("SKILL.md")
        if not require_entry:
            raise FlowError(
                "DOCUMA_SKILL_LOAD", "定稿指定的技能缺少已驗證來源。", skill=name
            )
        try:
            entries[name] = require_entry.decode("utf-8-sig")
        except UnicodeError as exc:
            raise FlowError(
                "DOCUMA_SKILL_LOAD", "定稿指定的技能入口不是有效文字。", skill=name
            ) from exc
    return entries
