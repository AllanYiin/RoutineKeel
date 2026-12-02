"""Paired replay of an approved, immutable synthetic case set."""

import platform
import sys
from importlib.metadata import PackageNotFoundError, version

from ..blueprints.source import require
from ..outputs import reject_links
from ..runtime import digest, read_json
from .case_sets import confirm, recheck
from .comparison import case_content, case_id, replay, unique
from .proposals import append


def _environment(service, draft_id):
    resolution = service.resolve_blueprint_capabilities(draft_id, offline=True)
    packages = {}
    for name in ("flow-base", "routinekeel-contracts"):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None
    platform_scope = {"os": sys.platform, "machine": platform.machine(), "python": list(sys.version_info[:3]),
                      "runtime_sha256": digest([sys.executable, sys.prefix]), "packages": packages}
    inventory, models = set(), set()
    unknown = resolution["status"] != "ready" or None in packages.values()

    def observe(binding):
        nonlocal unknown
        provider = binding.get("provider")
        if provider == "builtin":
            return
        if provider == "toolchain":
            for child in (binding.get("chain_bindings") or {}).values():
                observe(child)
            return
        # Builtins share the installed Runtime; external implementations and models
        # must be pinned independently of the changing Blueprint graph fingerprint.
        descriptor = binding.get("portable_adapter") or {}
        model = binding.get("model_profile") or {}
        resources = binding.get("resources") or {}
        model_version = model.get("digest") or descriptor.get("model_version")
        unknown |= not bool(provider and binding.get("tool") and binding.get("version"))
        if model or model_version or resources.get("model_calls", 0):
            if isinstance(model_version, str) and model_version:
                models.add(digest([model.get("provider"), model.get("model"), model_version, model.get("device")]))
            else:
                unknown = True
        implementation = {key: binding.get(key) for key in
                          ("provider", "tool", "version", "implementation_hash", "source_id", "provider_tool",
                           "network", "permissions", "side_effect")}
        inventory.add(digest(implementation))

    for binding in resolution["bindings"].values():
        observe(binding)
    facts = {**platform_scope, "tools": sorted(inventory), "models": sorted(models)}
    return {"status": "unverified" if unknown else "observed", "sha256": digest(facts),
            "binding_sha256": resolution["fingerprint"], "tool_count": len(inventory), "model_count": len(models)}


def _matrix(workspace, cases, groups, before, after):
    by_side = [{row["case"]: row for row in report.get("case_observations", [])} for report in (before, after)]
    unknown = {"status": "not_run", "code": None, "run_id": None, "output_hash": None, "quality_status": None,
               "usage": {"review_count": None, "model_calls": None, "cost_micro_usd": None}, "streamed_replies": 0}
    reports = []
    for index, case in enumerate(cases):
        left, right = [{k: v for k, v in side.get(index, unknown).items() if k != "case"} for side in by_side]
        expected = case_content(workspace, case)
        reports.append({"case_sha256": digest(expected), "input_sha256": digest(expected["inputs"]),
                        "settings_sha256": digest(expected.get("config", {})),
                        "groups": [name for name, ids in groups.items() if case_id(case) in ids],
                        "base": left, "candidate": right,
                        "outputs_changed": _changed(left, right, "output_hash"),
                        "quality_changed": _changed(left, right, "quality_status"),
                        "expected_quality": case.get("expected_result_status"), "expected_error": case.get("expected_error")})
    return reports


def _changed(left, right, key):
    return None if left[key] is None or right[key] is None else left[key] != right[key]


def compare_case_set(service, folder, state, params, old, new, defects, old_coverage, new_coverage, *, historical=False):
    summary, document, authorization = confirm(service, state, params)
    root = service.workspace.root
    fixed = unique(old + document["fixed"])
    held = unique(document["holdout"])
    boundaries = unique(document["boundary"], allow_expected_error=True)
    seen = {digest(case_content(root, case["inputs"])) for case in fixed + new + defects + boundaries}
    require(not any(digest(case_content(root, case["inputs"])) in seen for case in held), "保留案例與已用資料重疊。")
    cases = unique(fixed + new + defects + held + boundaries, allow_expected_error=True)
    require(len(cases) <= 20, "合併原版、新版及案例集後須在 20 組內。")
    corpus_hash = digest(case_content(root, cases))
    groups = {name: {case_id(case) for case in rows} for name, rows in (
        ("fixed", fixed), ("candidate_regression", new), ("defect", defects), ("holdout", held), ("boundary", boundaries),
    )}
    caps = params.get("limits", {})
    require(isinstance(caps, dict) and caps.keys() <= {"review_count", "model_calls", "cost_micro_usd"}
            and all(type(value) is int and value >= 0 for value in caps.values()), "比較預算或人工負擔上限無效。")
    baseline, candidate = state["base_source_hash"], state["candidate_key"]
    environment = {"base": _environment(service, baseline), "candidate": _environment(service, candidate)}
    observed = all(row["status"] == "observed" for row in environment.values())
    equal = environment["base"]["sha256"] == environment["candidate"]["sha256"]
    environment["status"] = "equivalent" if observed and equal else "different" if observed else "unverified"
    issues = list(summary["missing"])
    if environment["status"] != "equivalent":
        issues.append("environment_not_equivalent")
    if state.get("efficiency_repair"):
        issues.append("paired_efficiency_evidence_required")
    base = candidate_result = {"passed": False, "measurement": "not_available"}
    if not issues:
        base = replay(service, baseline, cases, coverage=old_coverage, offline=True, collect_cases=True,
                      expected_binding=environment["base"]["binding_sha256"], expected_cases_sha256=corpus_hash)
        candidate_result = replay(service, candidate, cases, coverage=new_coverage, offline=True, collect_cases=True,
                                  expected_binding=environment["candidate"]["binding_sha256"], expected_cases_sha256=corpus_hash)
        if any(_environment(service, key) != environment[side]
               for side, key in (("base", baseline), ("candidate", candidate))):
            environment["status"] = "changed"
            issues.append("environment_changed")
        if digest(case_content(root, cases)) != corpus_hash:
            issues.append("case_content_changed")
    differences = _matrix(root, cases, groups, base, candidate_result)
    if not issues:
        if any(row["base"]["status"] != "passed" for row in differences if "fixed" in row["groups"]):
            issues.append("original_regression_unverified")
        if not candidate_result["passed"] or any(row["candidate"]["status"] != "passed" for row in differences):
            issues.append("required_cases_not_passed")
        if any(candidate_result.get(key) is None or candidate_result[key] > value for key, value in caps.items()):
            issues.append("budget_unverified_or_exceeded")
    report = {"case_set": summary, "case_set_authorization": authorization, "corpus_hash": corpus_hash,
              "base_hash": state["base_wheel_hash"], "environment": environment, "limits": caps,
              "base": base, "candidate": candidate_result, "cases": differences, "issues": issues}
    if historical:
        receipt = {"status": "failed" if issues else "passed", "source_comparison_hash": state["comparison_hash"],
                   "comparison_hash": digest(report), "comparison": report}
        return append(folder, {**state, "case_recheck": receipt}, state["phase"])
    if not issues:
        install = service.install_workflow(draft_id=candidate, build_id=candidate_result["build_id"],
                                           install_hash=candidate_result["install_hash"])
        require(install["status"] == "update_required", "候選須對應原本的正式工作流。")
        update = service.preview_workflow_update(candidate_result["archive"], task=state["workflow_id"])
        report.update(update_plan=update["plan_hash"], from_version=update["from_version"], to_version=update["to_version"])
    return append(folder, {**state, "comparison": report, "comparison_hash": digest(report)},
                  "comparison_failed" if issues else "compared")


def verify_acceptance(service, state):
    from ..blueprints.installer import draft_dir

    report = state["comparison"]
    require(not report["issues"] and report["environment"]["status"] == "equivalent"
            and report["case_set_authorization"].get("user_text"), "缺少相符的案例、環境或授權證據。")
    workspace = service.workspace
    recheck(workspace, report["case_set"])
    candidate = report["candidate"]
    evidence = draft_dir(workspace, state["candidate_key"]) / "builds" / candidate["build_id"] / "cases.json"
    reject_links(evidence)
    require(digest(case_content(workspace.root, read_json(evidence))) == report["corpus_hash"], "比較素材已變更，請重新比較。")
    require(all(_environment(service, key) == report["environment"][side] for side, key in (
        ("base", state["base_source_hash"]), ("candidate", state["candidate_key"]),
    )), "比較環境已變更，請重新比較。")
