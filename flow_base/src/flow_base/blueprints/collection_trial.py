"""Bind first-draft rewrites to the actual isolated candidate observations."""

from pathlib import Path
from tempfile import TemporaryDirectory

from ..graph.builder import compile_plan_tree
from ..graph.capabilities import resolve_graph
from ..graph.collection_policy import admissible_binding
from ..graph.session import GraphSession
from ..outputs import reject_links
from ..runtime import Runtime, atomic_json, digest, read_json
from .source import require


def seal_rewrite(service, state):
    current = state.get("proposal") or {}
    rewrite = current.get("collection_rewrite")
    if rewrite is None:
        return None
    sealed = {
        "rewrite": rewrite,
        "source": state["source_id"],
        "work": state["work_id"],
        "review_hash": current["review_hash"],
    }
    fingerprint = digest(sealed)
    path = (
        service.workspace.runtime.home / "collection_rewrites" / f"{fingerprint}.json"
    )
    reject_links(path)
    if path.is_file():
        require(digest(read_json(path)) == fingerprint, "既有集合改寫收據不符")
    else:
        atomic_json(path, sealed)
    return fingerprint


def _load(workspace, fingerprint, source):
    require(
        isinstance(fingerprint, str)
        and len(fingerprint) == 64
        and all(c in "0123456789abcdef" for c in fingerprint),
        "集合改寫驗收識別不符",
    )
    path = workspace.runtime.home / "collection_rewrites" / f"{fingerprint}.json"
    reject_links(path)
    saved = read_json(path)
    require(
        saved["source"] == source and digest(saved) == fingerprint, "集合改寫範圍已變更"
    )
    return saved["rewrite"]


def _original_observations(workspace, directory, original, cases):
    bindings = resolve_graph(original, workspace.root, offline=True)
    require(
        bindings["status"] == "ready"
        and all(admissible_binding(b) for b in bindings["bindings"].values()),
        "原流程沒有隔離可重播的純綁定",
    )
    plan = compile_plan_tree(original, digest(original), workspace.root, bindings)
    values = []
    with TemporaryDirectory(prefix="equiv-", dir=directory) as temporary:
        root = Path(temporary)
        runtime = Runtime(root / "share_states")
        for case in cases:
            require(
                not case.get("replies") and not case.get("expected_error"),
                "原流程試做需封閉的資料案例",
            )
            result = GraphSession.begin(
                runtime,
                plan,
                {"inputs": case["inputs"]},
                root,
                bindings["bindings"],
                offline=True,
            )
            require(
                result["status"] == "complete" and not result["pending_tasks"],
                "原流程試做未完成",
            )
            values.append(digest(result["outputs"]))
    return values, bindings["fingerprint"]


def verify_rewrite(
    workspace,
    directory,
    fingerprint,
    source,
    ir,
    bindings,
    cases,
    evidence,
    *,
    plan_hash,
):
    rewrite = _load(workspace, fingerprint, source)
    require(isinstance(cases, list) and cases, "集合改寫需先完成隔離試做")
    require(
        all(admissible_binding(b) for b in bindings.values()),
        "候選集合綁定與原試做範圍不符",
    )
    original = rewrite["original_graph"]
    require(
        digest(original) == rewrite["base_graph_hash"]
        and set(original["inputs"]) <= set(ir["inputs"])
        and original["outputs"].keys() == ir["outputs"].keys(),
        "改寫無法核對原具名輸入及輸出",
    )
    observations = evidence.get("cases", [])
    require(
        [row["case"] for row in observations] == list(range(len(cases)))
        and all(not row["simulated_host_and_review"] for row in observations),
        "集合候選試做證據不完整",
    )
    hashes = [row["observed_outputs_hash"] for row in observations]
    result = {
        "scope_sha256": fingerprint,
        "plan_hash": plan_hash,
        "cases_sha256": digest(cases),
        "candidate_bindings_sha256": digest(bindings),
        "original_graph_sha256": digest(original),
        "run_ids": [row["run_id"] for row in observations],
        "observed_output_hashes": hashes,
    }
    if rewrite["reference_kind"] == "paired_graph":
        previous, resolved = _original_observations(
            workspace, directory, original, cases
        )
        result.update(
            status="paired_cases_equal" if hashes == previous else "different",
            original_output_hashes=previous,
            original_binding_fingerprint=resolved,
        )
    else:
        result["status"] = "business_cases_passed"
    atomic_json(directory / "collection-trial.json", result)
    require(result["status"] != "different", "集合改寫的隔離結果與原流程不同")
    return result
