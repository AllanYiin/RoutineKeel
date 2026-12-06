"""Plan a bounded semantic sample from recorded pytest collections."""

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from run_sampled_regression import ROOT, SAMPLE_SIZE, SUITES, run_worker, write_json

COMMON_INPUTS = (
    "tests/conftest.py",
    "tests/studio/conftest.py",
    "flow_base/uv.lock",
    "workflow_studio/uv.lock",
)


def fingerprint(path):
    file = ROOT / path
    return hashlib.sha256(file.read_bytes()).hexdigest() if file.is_file() else None


def matches(change, scope):
    return change == scope or change.startswith(scope.rstrip("/") + "/")


def index_collections(directory, metadata):
    records = {}
    modules = metadata["modules"]
    files = set(COMMON_INPUTS)
    for suite in sorted(SUITES):
        ids = json.loads(
            (directory / f"{suite}-collection.json").read_text(encoding="utf-8")
        )
        for node_id in ids:
            module = node_id.split("::", 1)[0]
            if module not in modules:
                continue
            if node_id in records:
                raise ValueError(f"Duplicate node ID {node_id}")
            info = modules[module]
            files.add(module)
            records[node_id] = {
                "suite": suite,
                "module": module,
                "scopes": info["scopes"],
                "group": info.get("equivalent", {}).get(node_id, node_id),
                "critical": node_id in info.get("critical", []),
            }
    fingerprints = {path: fingerprint(path) for path in sorted(files)}
    module_fingerprints = {
        module: {path: fingerprints[path] for path in (*COMMON_INPUTS, module)}
        for module in sorted(files - set(COMMON_INPUTS))
    }
    return _signed_index(
        {
            "schema_version": 1,
            "module_fingerprints": module_fingerprints,
            "records": records,
        }
    )


def _signed_index(data):
    return {
        **data,
        "sha256": hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest(),
    }


def semantic_sample(index, changes, seed, failed=()):
    if index.get("schema_version") != 1:
        raise ValueError("Unsupported semantic index")
    data = {key: value for key, value in index.items() if key != "sha256"}
    if _signed_index(data)["sha256"] != index.get("sha256"):
        raise ValueError("Semantic index fingerprint mismatch")
    current = {
        path: fingerprint(path)
        for path in {
            path for inputs in index["module_fingerprints"].values() for path in inputs
        }
    }
    stale = {
        module
        for module, inputs in index["module_fingerprints"].items()
        if any(current[path] != expected for path, expected in inputs.items())
    }
    selected, protected, groups, refresh = [], [], {}, set()
    covered_changes = set()
    failures = set(failed)
    for node_id, info in sorted(index["records"].items()):
        relevant = {
            path
            for path in changes
            if any(matches(path, scope) for scope in (*info["scopes"], info["module"]))
        }
        if not relevant and node_id not in failures:
            continue
        covered_changes.update(relevant)
        if info["module"] in stale:
            refresh.add(info["module"])
            continue
        item = {
            "suite": info["suite"],
            "node_id": node_id,
            "group": info["group"],
            "changes": sorted(relevant),
        }
        if node_id in failures or info["critical"]:
            protected.append(
                {
                    **item,
                    "reason": "prior_failure" if node_id in failures else "critical",
                }
            )
        else:
            groups.setdefault(info["group"], []).append(item)
    selected.extend(protected[:SAMPLE_SIZE])
    represented = {item["group"] for item in selected}
    generator = random.Random(seed)
    candidates = sorted(set(groups) - represented)
    generator.shuffle(candidates)
    for group in candidates[: SAMPLE_SIZE - len(selected)]:
        selected.append(
            {**generator.choice(groups[group]), "reason": "semantic_representative"}
        )
        represented.add(group)
    return {
        "schema_version": 1,
        "seed": seed,
        "index_sha256": index["sha256"],
        "selected": selected,
        "uncovered_groups": sorted(set(candidates) - represented),
        "uncovered_critical": protected[SAMPLE_SIZE:],
        "refresh_modules": sorted(refresh),
        "unmapped_changes": sorted(set(changes) - covered_changes),
        "exit_codes": {},
    }


def refresh_modules(index, modules, metadata, output):
    routes = {info["module"]: info["suite"] for info in index["records"].values()}
    paths = {
        suite: sorted(module for module in modules if routes[module] == suite)
        for suite in SUITES
    }
    with TemporaryDirectory(
        prefix="semantic-refresh-", dir=output.parent.resolve()
    ) as scratch:
        directory = Path(scratch)
        write_json(directory / "collection-paths.json", paths)
        for suite, scoped in paths.items():
            if scoped:
                if run_worker("_collect", suite, directory, no_sync=True):
                    log = directory / f"{suite}-collect.log"
                    output.with_suffix(f".{suite}.log").write_bytes(log.read_bytes())
                    raise ValueError(f"Scoped collection failed for {suite}.")
            else:
                write_json(directory / f"{suite}-collection.json", [])
        fresh = index_collections(directory, metadata)
    records = {
        node_id: row
        for node_id, row in index["records"].items()
        if row["module"] not in modules
    }
    for module in modules:
        if module not in fresh["module_fingerprints"]:
            fresh["module_fingerprints"][module] = {
                path: fingerprint(path) for path in (*COMMON_INPUTS, module)
            }
    return _signed_index(
        {
            "schema_version": 1,
            "records": {**records, **fresh["records"]},
            "module_fingerprints": {
                **index["module_fingerprints"],
                **fresh["module_fingerprints"],
            },
        }
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    index = subparsers.add_parser("index")
    index.add_argument("--collections", type=Path, required=True)
    index.add_argument(
        "--metadata", type=Path, default=Path(__file__).with_suffix(".json")
    )
    index.add_argument("--output", type=Path, required=True)
    preview = subparsers.add_parser("preview")
    preview.add_argument("--index", type=Path, required=True)
    preview.add_argument("--changed", action="append", required=True)
    preview.add_argument("--failed", action="append", default=[])
    preview.add_argument("--seed", type=int, required=True)
    preview.add_argument("--output", type=Path, required=True)
    preview.add_argument(
        "--refresh-stale",
        action="store_true",
        help="Recollect only affected stale modules.",
    )
    preview.add_argument(
        "--metadata", type=Path, default=Path(__file__).with_suffix(".json")
    )
    preview.add_argument(
        "--verify-collection",
        action="store_true",
        help="Collect selected pytest nodes in existing Windows environments without executing them.",
    )
    args = parser.parse_args()
    if args.command == "index":
        value = index_collections(
            args.collections, json.loads(args.metadata.read_text(encoding="utf-8"))
        )
    else:
        accepted_index = json.loads(args.index.read_text(encoding="utf-8"))
        value = semantic_sample(accepted_index, args.changed, args.seed, args.failed)
        if args.refresh_stale and value["refresh_modules"]:
            if sys.platform != "win32":
                parser.error("Collection refresh requires native Windows.")
            refreshed = value["refresh_modules"]
            accepted_index = refresh_modules(
                accepted_index,
                refreshed,
                json.loads(args.metadata.read_text(encoding="utf-8")),
                args.output,
            )
            write_json(args.output.with_suffix(".index.json"), accepted_index)
            value = semantic_sample(
                accepted_index, args.changed, args.seed, args.failed
            )
            value["refreshed_modules"] = refreshed
    write_json(args.output, value)
    if args.command == "preview" and args.verify_collection:
        if sys.platform != "win32" or args.output.name != "sample.json":
            parser.error(
                "Collection verification requires native Windows and --output <directory>/sample.json."
            )
        value["collection_exit_codes"] = {
            suite: run_worker(
                "_collect_selected", suite, args.output.parent.resolve(), no_sync=True
            )
            for suite in SUITES
            if any(item["suite"] == suite for item in value["selected"])
        }
        write_json(args.output, value)
        return next(
            (code for code in value["collection_exit_codes"].values() if code), 0
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
