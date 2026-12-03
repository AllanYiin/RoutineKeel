"""Embed the repository's versioned host skills in wheel and source distributions."""

from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

SKILLS = {
    "documa-evidence": ("references/*.md",),
    "routinekeel-internal": (
        "references/operations/*.md",
        "references/readiness_report.md",
    ),
    "mermaid-diagram": (
        "LICENSE.txt",
        "references/*.md",
        "resources/*.md",
        "resources/*.html.template",
        "scripts/*.md",
        "scripts/*.py",
        "policies/*.yaml",
    ),
}
COMMON_FILES = ("SKILL.md", "skill_lifecycle.yaml", "assets/evals/*.json")
BOOTSTRAP_SKILL = "documa-skill-loader"


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        root = Path(self.root).resolve()
        for name, patterns in {
            **SKILLS,
            BOOTSTRAP_SKILL: ("agents/openai.yaml",),
        }.items():
            packaged = Path("flow_base/_skills") / name
            if (root / "src" / packaged / "SKILL.md").is_file():
                # The source distribution already contains the resources under src/.
                continue
            source = root.parent / "skills" / name
            prefix = packaged if self.target_name == "wheel" else Path("src") / packaged
            common = ("SKILL.md",) if name == BOOTSTRAP_SKILL else COMMON_FILES
            for pattern in (*common, *patterns):
                matches = sorted(source.glob(pattern))
                if not matches:
                    raise ValueError(f"Missing built-in skill file: {name}/{pattern}")
                for path in matches:
                    if not path.is_file() or path.resolve() != path:
                        raise ValueError(f"Invalid built-in skill file: {path}")
                    target = prefix / path.relative_to(source)
                    build_data["force_include"][str(path)] = target.as_posix()
