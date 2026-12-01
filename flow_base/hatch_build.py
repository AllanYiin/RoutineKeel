"""Embed the repository's versioned host skill in wheel and source distributions."""

from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        root = Path(self.root).resolve()
        packaged = Path("flow_base/_skills/routinekeel-internal")
        source = root.parent / "skills/routinekeel-internal"
        if (root / "src" / packaged / "SKILL.md").is_file():
            # The source distribution already contains the resources under src/.
            return
        prefix = packaged if self.target_name == "wheel" else Path("src") / packaged
        files = (
            "SKILL.md",
            "references/operations/design.md",
            "references/operations/review.md",
            "references/operations/delivery.md",
            "references/readiness_report.md",
            "assets/evals/evals.json",
            "assets/evals/regression_gates.json",
            "skill_lifecycle.yaml",
        )
        for name in files:
            path = source / name
            if not path.is_file() or path.resolve() != path:
                raise ValueError(f"Missing or linked built-in skill file: {name}")
            build_data["force_include"][str(path)] = (prefix / name).as_posix()
