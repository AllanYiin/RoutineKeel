"""Separately measure contract conformance and behavior for a selected local Adapter."""

import json
import subprocess
import sys
from inspect import Parameter, signature

from jsonschema.exceptions import SchemaError
from pydantic import Field, JsonValue, ValidationError
from routinekeel_contracts.adapter_sdk import (
    AdapterError,
    BindingReview,
    supports_sdk_version,
)
from routinekeel_contracts.bindings import (
    EnvironmentBinding,
    EnvironmentLock,
    ImplementationAdapter,
)
from routinekeel_contracts.domain_assets import canonical_json, content_hash
from routinekeel_contracts.graph import ForEach, Repeat, Task
from routinekeel_contracts.graph_validator import validate_blueprint
from routinekeel_contracts.models import Contract, Identifier
from routinekeel_contracts.privacy import contains_private_data

from ..blueprints.installer import draft_dir, read_archive
from ..blueprints.source import check_schema, inspect_blueprint
from ..execution.process import worker_environment
from ..runtime import FlowError
from .locking import find_receipt, persist_lock, write_receipts
from .portable import (
    automatic_probe,
    binding_batch_enabled,
    binding_inventory,
    graph_requirements,
    local_entry,
    resolve_requirement,
)
from .production_provenance import production_provider_rules


class AdapterCase(Contract):
    id: Identifier
    inputs: dict[Identifier, JsonValue]
    expected: dict[Identifier, JsonValue] | None = None
    expected_schema: dict[Identifier, dict[str, JsonValue]] | None = None
    expected_error: str | None = Field(default=None, max_length=80)


LOCAL_PREREQUISITE_ERRORS = frozenset({
    "OFFLINE_RESOURCE_MISSING", "ENV_MISSING", "COMPUTE_DEVICE_CONFIRMATION_REQUIRED",
})


def _tasks(graph):
    tasks = {}

    def visit(body, prefix=""):
        for node in body.nodes:
            key = prefix + node.id
            if isinstance(node, Task):
                tasks[key] = node
            elif isinstance(node, (ForEach, Repeat)):
                visit(node.body, key + "/")

    visit(graph)
    return tasks


def graph_fingerprint(graph):
    return content_hash(graph.model_dump(mode="json", exclude_none=True))


def _source(ws, draft_id):
    source, _files = inspect_blueprint(read_archive(draft_dir(ws, draft_id) / "source.zip"))
    if source["source_hash"] != draft_id or source.get("blueprint_schema_version") != 2:
        raise FlowError("BINDING_STALE", "資格檢查需要同一版本的 Graph v2 藍圖。")
    graph, _ = validate_blueprint(source["graph"])
    return graph


@binding_inventory()
def _plan(ws, graph, draft_id, selections, *, offline=False, case_supplies=None, toolchain_plans=None,
          share_observation=False, allow_partial=False):
    from .capabilities import capability_observation

    rules = graph_requirements(graph)
    tasks = _tasks(graph)
    if (
        not rules
        or not isinstance(selections, dict)
        or not selections
        or not selections.keys() <= rules.keys()
    ):
        raise FlowError("INVALID_CONFIGURATION", "請指定藍圖中各必要能力的目標 Adapter。")
    choices = {}
    providers = production_provider_rules({"quality_contract": graph.quality_contract})
    observation = capability_observation(ws.root, refresh=not offline) if share_observation or binding_batch_enabled() else None
    for key, adapter in sorted(selections.items()):
        decision, candidates = resolve_requirement(
            key, tasks[key], rules[key], ws.root, offline=offline, observation=observation,
            workflow=graph.workflow.model_dump(mode="json"),
            selected_plan=(toolchain_plans or {}).get(key),
            provider_rule=providers[key] or {} if key in providers else None,
        )
        choice = candidates.get(adapter) if isinstance(adapter, str) else None
        if not choice or not choice[0]["allowed"] or choice[1] is None:
            if allow_partial:
                continue
            raise FlowError(decision["code"], "選擇的 Adapter 未觀測到或現時無權使用。")
        choices[key] = choice
    suites = graph.quality_contract.get("adapter_cases", {})
    if not isinstance(suites, dict):
        raise FlowError("INVALID_CONFIGURATION", "Adapter 案例須以工作節點或需求識別碼索引。")
    cases = {
        key: suites.get(key, suites.get(rules[key].id)) or (case_supplies or {}).get(key, [])
        for key in choices
    }
    public = {
        "blueprint_hash": draft_id,
        "graph_hash": graph_fingerprint(graph),
        "adapters": {key: pair[0] for key, pair in choices.items()},
        "case_hashes": {key: content_hash(value) for key, value in cases.items()},
        "local_only": all(pair[0]["locus"] == "local_runtime" for pair in choices.values()),
    }
    if contains_private_data(public):
        raise FlowError("SECRET_IN_PORTABLE_PACKAGE", "候選描述含私人資料，資格檢查已受阻。")
    return {**public, "request_hash": content_hash(public)}, tasks, rules, choices, cases


def describe_qualification(ws, draft_id, selections):
    graph = _source(ws, draft_id)
    return _plan(ws, graph, draft_id, selections)[0]


def execute_local(binding, node, inputs, parameters, *, workspace=None, checkpoint_dir=None, cancel_requested=None):
    from .session import checked_value

    for key, value in inputs.items():
        checked_value(value, node["inputs"][key]["port"])
    if binding["provider"] == "toolchain":
        from .toolchain_plan import execute_local_chain

        outputs = execute_local_chain(binding, inputs, workspace=workspace)
    elif binding["provider"] == "builtin":
        value = next(iter(inputs.values()))
        if binding["tool"] == "text.upper":
            value = value.upper()
        elif binding["tool"] not in {"text.copy", "json.identity"}:
            raise FlowError("CAPABILITY_UNAVAILABLE", "缺少內建工具。")
        outputs = {next(iter(node["outputs"])): value}
    elif "preparation" in binding:
        from .preparation import execute_prepared

        outputs = execute_prepared(workspace, binding, inputs, parameters)
    else:
        adapter = ImplementationAdapter.model_validate(binding["portable_adapter"])
        if not supports_sdk_version(adapter.sdk_version):
            raise FlowError("ADAPTER_SDK_UNSUPPORTED", "本機底座不支援此 Adapter 的 SDK 版本。")
        live = local_entry(adapter)
        if live is None or live[1] != binding["implementation_hash"]:
            raise FlowError("BINDING_STALE", "本機 Adapter 指紋已更改。")
        handler = live[0].load()
        try:
            keyword_only = {name for name, parameter in signature(handler).parameters.items()
                            if parameter.kind == Parameter.KEYWORD_ONLY}
        except (TypeError, ValueError):
            keyword_only = set()
        context = {}
        if "assets" in keyword_only:
            from ..blueprints.sessions import Assets
            from ..workspace import Workspace

            if workspace is None:
                raise FlowError("CAPABILITY_UNAVAILABLE", "素材 Adapter 需要本機工作區。")
            context["assets"] = Assets(Workspace(workspace).runtime)
        if "checkpoint_dir" in keyword_only:
            context["checkpoint_dir"] = checkpoint_dir
        if "cancel_requested" in keyword_only:
            context["cancel_requested"] = cancel_requested
        try:
            outputs = handler(inputs, parameters, **context)
        except AdapterError as error:
            if error.code not in adapter.error_codes:
                raise FlowError("CONTRACT_MISMATCH", "Adapter 回報未宣告的失敗類型。") from None
            if error.code == "input_rejected":
                raise FlowError("ADAPTER_INPUT_REJECTED", "Adapter 拒絕不符合契約的輸入。") from None
            raise FlowError("ADAPTER_EXECUTION_FAILED", "Adapter 未能完成本機運算。") from None
    if not isinstance(outputs, dict) or outputs.keys() != node["outputs"].keys():
        raise FlowError("CONTRACT_MISMATCH", "Adapter 交付埠與合約不同。")
    for key, value in outputs.items():
        checked_value(value, node["outputs"][key])
    canonical_json(outputs)
    return outputs


def _adapter_cases(node, raw_cases):
    rule = getattr(node, "capability_requirement", None)
    inputless_local = (
        rule is not None
        and not node.inputs
        and node.side_effect == "none"
        and not node.permissions
        and rule.execution_loci == ["local_runtime"]
        and rule.constraints.offline_only
    )
    minimum = 1 if inputless_local else 2
    if not isinstance(raw_cases, list) or not minimum <= len(raw_cases) <= 20:
        raise ValueError("invalid suite")
    cases = [AdapterCase.model_validate(item) for item in raw_cases]
    positives = [case for case in cases if case.expected_error is None]
    if (
        len({case.id for case in cases}) != len(cases)
        or len({content_hash(case.inputs) for case in positives}) < minimum
        or (inputless_local and any(case.expected is None for case in positives))
        or any(
            sum(value is not None for value in (case.expected, case.expected_schema, case.expected_error)) != 1
            for case in cases
        )
        or any(case.inputs.keys() != node.inputs.keys() for case in cases)
        or any(
            (case.expected if case.expected is not None else case.expected_schema).keys() != node.outputs.keys()
            for case in positives
        )
    ):
        raise ValueError("invalid suite")
    for case in positives:
        for schema in (case.expected_schema or {}).values():
            if not schema:
                raise ValueError("empty output schema")
            try:
                check_schema(schema)
            except (FlowError, SchemaError, RecursionError) as error:
                raise ValueError("invalid expected output schema") from error
    return cases


def validate_adapter_cases(ws, draft_id, key, raw_cases):
    graph = _source(ws, draft_id)
    rule = graph_requirements(graph).get(key)
    suites = graph.quality_contract.get("adapter_cases", {})
    if rule is None or suites.get(key, suites.get(rule.id)):
        raise FlowError("INVALID_CONFIGURATION", "已確認的 Adapter 案例須經藍圖修訂。")
    try:
        _adapter_cases(_tasks(graph)[key], raw_cases)
        if len(canonical_json(raw_cases)) > 2 * 1024**2:
            raise ValueError("suite exceeds limit")
    except (ValidationError, TypeError, ValueError) as exc:
        raise FlowError(
            "INVALID_CONFIGURATION",
            "有輸入的 Adapter 請提供至少兩組不同輸入與獨立預期值。無輸入的本機離線 Adapter 請提供確切預期輸出。",
        ) from exc


def _isolated_probe(argv, raw, workspace, *, managed):
    env = worker_environment()
    if not managed:
        result = subprocess.run(argv, input=raw, capture_output=True, cwd=workspace, env=env, timeout=90, check=False)
        return result.returncode, result.stdout

    from ..execution.process import exchange_in_job

    env.setdefault("OMP_NUM_THREADS", "2")
    env.setdefault("OPENBLAS_NUM_THREADS", "2")
    return exchange_in_job(argv, raw, cwd=workspace, env=env, timeout=300)


def _measure(node, binding, raw_cases, limit_ms=None, *, workspace=None, managed=False):
    try:
        cases = _adapter_cases(node, raw_cases)
    except (ValidationError, TypeError, ValueError):
        return ({"status": "NOT_RUN", "code": "TRIAL_CASES_REQUIRED"}, {"status": "NOT_RUN"})
    raw = canonical_json(
        {
            "binding": binding,
            "node": node.model_dump(mode="json"),
            "limit_ms": limit_ms,
            "workspace": str(workspace) if workspace is not None else None,
            "cases": [case.model_dump(mode="json") for case in cases],
        }
    )
    # Run the same package and adapter entry-point policy in an independent interpreter.
    try:
        if len(raw) > 2 * 1024**2:
            raise ValueError("suite exceeds limit")
        exit_code, output = _isolated_probe(
            [sys.executable, "-I", "-m", "flow_base.graph.adapter_probe"],
            raw, workspace, managed=managed,
        )
        evidence = json.loads(output)
        if exit_code or not isinstance(evidence, dict):
            raise ValueError("probe failed")
        return evidence["conformance"], evidence["behavior"]
    except subprocess.TimeoutExpired:
        return {"status": "FAIL", "code": "ADAPTER_TIMEOUT"}, {"status": "NOT_RUN"}
    except (OSError, ValueError, KeyError):
        return {"status": "NOT_RUN", "code": "ADAPTER_PROBE_UNAVAILABLE"}, {"status": "NOT_RUN"}


def _host_measure(workspace, proposal, node_id, candidate, expected):
    from .capabilities import host_catalog
    from .model_budget import batch_count, metered_candidate, usage_evidence

    if any(case.expected_schema is not None for case in expected):
        return (
            {"status": "NOT_RUN", "code": "HOST_OUTPUT_SCHEMA_EXPECTATION_UNSUPPORTED"},
            {"status": "NOT_RUN"},
        )
    unavailable = (
        {"status": "NOT_RUN", "code": "AUTHORIZED_HOST_QUALIFICATION_REQUIRED"},
        {"status": "NOT_RUN"},
    )
    try:
        budget = candidate.get("model_budget") or {}
        batched = "model_call_batch" in budget
        measured_model = metered_candidate(candidate)
        if batched:
            counts = [batch_count(budget, case.inputs) for case in expected]
            if 0 not in counts or 1 not in counts or max(counts) < 2:
                return (
                    {"status": "NOT_RUN", "code": "MODEL_BUDGET_CASES_REQUIRED"},
                    {"status": "NOT_RUN"},
                )
        record = host_catalog(workspace).get(candidate["tool"], {})
        observed = record.get("portable_qualification")
        if (
            not isinstance(observed, dict)
            or observed.get("observation") != "executed"
            or observed.get("request_hash") != proposal["request_hash"]
            or observed.get("environment_fingerprint") != candidate["environment_fingerprint"]
            or observed.get("case_hash") != proposal["case_hashes"][node_id]
            or observed.get("model_version") != candidate["model_version"]
        ):
            return unavailable
        chain = candidate.get("toolchain_plan")
        if chain and observed.get("toolchain_graph_hash") != chain["compiled_graph_hash"]:
            return unavailable
        approval = observed.get("authorization_hash")
        if (
            not isinstance(approval, str)
            or len(approval) != 64
            or any(char not in "0123456789abcdef" for char in approval)
        ):
            return unavailable
        required = {"inputs", "outputs", "permissions", "timeout", "side_effects", "budget"}
        tests = observed.get("conformance", {})
        if (
            not isinstance(tests, dict)
            or tests.keys() != required
             or not all(result in {"PASS", "FAIL", "NOT_RUN"} for result in tests.values())
        ):
            return unavailable
        results = observed.get("results", [])
        if not isinstance(results, list) or len(results) != len(expected):
            return unavailable
        behavior = []
        for case, result in zip(expected, results, strict=True):
            if (
                not isinstance(result, dict)
                or result.get("id") != case.id
                or result.get("input_hash") != content_hash(case.inputs)
                or type(result.get("cost_micro_usd")) is not int
                or not 0 <= result["cost_micro_usd"] <= candidate["cost_micro_usd"]
            ):
                return unavailable
            if chain and not _host_chain_case(chain, result):
                return unavailable
            passed = (
                result.get("error") == case.expected_error
                if case.expected_error
                else result.get("error") is None
                and result.get("output_hash") == content_hash(case.expected)
            )
            measurement = {}
            if measured_model:
                measured = result.get("measurement")
                if not isinstance(measured, dict) or not usage_evidence(budget, measured):
                    return (
                        {"status": "NOT_RUN", "code": "MODEL_BUDGET_MEASUREMENT_REQUIRED"},
                        {"status": "NOT_RUN"},
                    )
                calls = measured["model_calls"]
                required_calls = batch_count(budget, case.inputs) if batched else None
                limit = budget.get("model_calls", required_calls)
                within_budget = calls <= limit and (required_calls is None or required_calls <= limit)
                if batched and not case.expected_error:
                    within_budget &= calls == required_calls and all(
                        batch["outcome"] == "succeeded" for batch in measured["batches"]
                    )
                if not within_budget:
                    tests = {**tests, "budget": "FAIL"}
                passed &= within_budget
                measurement = {
                    "input_hash": result["input_hash"], "model_calls": calls,
                    "model_call_limit": limit, "elapsed_ms": measured["elapsed_ms"],
                    **({"required_model_calls": required_calls} if batched else {}),
                }
            behavior.append(
                {
                    "id": case.id,
                    "status": "PASS" if passed else "FAIL",
                    "cost_micro_usd": result["cost_micro_usd"],
                    **measurement,
                }
            )
    except (FlowError, ValueError, TypeError, AttributeError):
        return unavailable
    return (
        {
            "status": "FAIL" if "FAIL" in tests.values() else "NOT_RUN" if "NOT_RUN" in tests.values() else "PASS",
            "probes": tests,
            "approval_evidence_sha256": approval,
            **({"observed_model_budget": True} if measured_model else {}),
        },
        {
            "status": "PASS" if all(row["status"] == "PASS" for row in behavior) else "FAIL",
            "cases": behavior,
        },
    )


def _host_chain_case(chain, result):
    evidence = result.get("steps")
    if not isinstance(evidence, list) or not evidence:
        return False
    expected = {step["id"]: step for step in chain["steps"]}
    seen, total = set(), 0
    for item in evidence:
        if not isinstance(item, dict) or not isinstance(item.get("step_id"), str):
            return False
        key = item["step_id"]
        step = expected.get(key)
        cost = item.get("cost_micro_usd")
        if (
            step is None or key in seen
            or item.get("binding_fingerprint") != step["binding_fingerprint"]
            or not isinstance(item.get("provider_receipt"), str) or not item["provider_receipt"].strip()
            or type(cost) is not int or not 0 <= cost <= step["cost_micro_usd"]
        ):
            return False
        predecessors = {value[11:].split("/", 1)[0] for value in step["inputs"].values()
                        if value.startswith("artifact://")}
        if not predecessors <= seen:
            return False
        seen.add(key)
        total += cost
    return total == result["cost_micro_usd"] and (bool(result.get("error")) or seen == expected.keys())


def qualify_bindings(ws, draft_id, selections, review):
    graph = _source(ws, draft_id)
    proposal, tasks, rules, choices, cases = _plan(ws, graph, draft_id, selections)
    if (
        not isinstance(review, BindingReview)
        or review.request_hash != proposal["request_hash"]
        or not review.evidence.strip()
    ):
        raise FlowError("USER_CONFIRMATION_REQUIRED", "請核對並確認這次資格檢查的作用範圍。")
    reports = {
        key: _report(ws, proposal, key, candidate, transport, tasks[key], rules[key], cases[key], review.evidence)
        for key, (candidate, transport) in choices.items()
    }
    return _finish(ws, graph, proposal, rules, choices, reports)


def _report(ws, proposal, key, candidate, transport, node, rule, cases, evidence, *, managed=False):
    if candidate["locus"] == "local_runtime" and not transport["network"]:
        if managed:
            conformance, behavior = _measure(node, transport, cases, rule.constraints.max_latency_ms,
                                             workspace=ws.root, managed=True)
        else:
            conformance, behavior = _measure(node, transport, cases, rule.constraints.max_latency_ms, workspace=ws.root)
    else:
        try:
            host_cases = _adapter_cases(node, cases)
        except (ValidationError, TypeError, ValueError):
            conformance = {"status": "NOT_RUN", "code": "TRIAL_CASES_REQUIRED"}
            behavior = {"status": "NOT_RUN"}
        else:
            conformance, behavior = _host_measure(ws.root, proposal, key, candidate, host_cases)
    statuses = {conformance["status"], behavior["status"]}
    verdict = "FAIL" if "FAIL" in statuses else "NOT_RUN" if "NOT_RUN" in statuses else "PASS"
    return {
        "graph_hash": proposal["graph_hash"],
        "blueprint_hash": proposal["blueprint_hash"],
        "node": key,
        "adapter": candidate["adapter"],
        "verdict": verdict,
        "environment_fingerprint": candidate["environment_fingerprint"],
        "conformance": conformance,
        "behavior": behavior,
        "case_hash": proposal["case_hashes"][key],
        "review_hash": content_hash([proposal["request_hash"], evidence]),
        **({"model_budget_verified": True, "provider_version": candidate["provider_version"],
            "declared_model_budget": candidate["model_budget"]}
           if verdict == "PASS" and conformance.get("observed_model_budget") else {}),
        **({"toolchain_plan_id": candidate["toolchain_plan"]["plan_id"],
            "toolchain_graph_hash": candidate["toolchain_plan"]["compiled_graph_hash"]}
           if candidate.get("toolchain_plan") else {}),
    }


def _individual_scope(proposal, node):
    body = {
        **{key: proposal[key] for key in ("blueprint_hash", "graph_hash")},
        "adapters": {node: proposal["adapters"][node]},
        "case_hashes": {node: proposal["case_hashes"][node]},
        "local_only": proposal["adapters"][node]["locus"] == "local_runtime",
    }
    return {**body, "request_hash": content_hash(body)}


def complete_bindings(ws, draft_id, selections, attempted, *, offline=False, case_supplies=None,
                      toolchain_plans=None, selected_local_writes=(), operation_store=None, retry_failed=False):
    """Probe safe local candidates or consume previously authorized host observations."""
    graph = _source(ws, draft_id)
    foreach = bool(operation_store and operation_store.foreach)
    proposal, tasks, rules, choices, cases = _plan(
        ws, graph, draft_id, selections, offline=offline, case_supplies=case_supplies,
        toolchain_plans=toolchain_plans, share_observation=foreach, allow_partial=foreach,
    )
    from functools import partial

    from ..blueprints.binding_operations import BindingOperation

    outcomes, reports, jobs, planned = {}, {}, [], {}
    for key, (candidate, transport) in choices.items():
        scope = _individual_scope(proposal, key)
        previous = attempted.get(key, {})
        report = find_receipt(ws.root, proposal, key, candidate)
        if report is None and automatic_probe(
            candidate, transport, allow_local_write=key in selected_local_writes,
        ):
            if previous.get("request_hash") == scope["request_hash"] and previous.get("report"):
                report = previous["report"]
            else:
                local_write = transport["side_effect"] == "local_write"
                measure = partial(
                    _report, ws, scope, key, candidate, transport, tasks[key], rules[key], cases[key],
                    "local qualification with selected write scope" if local_write else
                    "local read-only qualification policy",
                )
                if operation_store is None:
                    report = measure()
                else:
                    if operation_store.foreach:
                        measure = partial(measure, managed=True)
                    resource = "binding-local-write" if local_write else None
                    if operation_store.foreach and not resource and candidate.get("model_version"):
                        device = (transport.get("resources") or {}).get("gpu_device")
                        resource = f"binding-gpu:{device}" if isinstance(device, str) and device else "binding-model-default"
                    operation = BindingOperation(
                        "qualify", scope["request_hash"],
                        resource_key=resource,
                    )
                    jobs.append((operation, measure, lambda item: item["verdict"] == "PASS"))
                    planned[key] = operation.id
        if report is None and candidate["locus"] == "host_mediated":
            report = _report(ws, scope, key, candidate, transport, tasks[key], rules[key], cases[key],
                             "host-controlled authorization evidence")
        outcomes[key] = {"request_hash": scope["request_hash"], "scope": scope, "report": report}
        if report is not None:
            reports[key] = report
    if jobs:
        measured = operation_store.run(jobs, retry_failed=retry_failed)
        for key, operation_id in planned.items():
            report = measured.get(operation_id)
            if report is None:
                continue
            error = report.get("operation_error")
            if error is not None:
                if operation_store.foreach:
                    outcomes[key]["operation_error"] = error
                    continue
                raise FlowError(error["code"], error["message"], **error["details"])
            reports[key] = outcomes[key]["report"] = report
    if operation_store is None:
        result = _finish(ws, graph, proposal, rules, choices, reports, offline=offline, case_supplies=case_supplies)
    else:
        with operation_store.runtime.lock("blueprint-completion:" + operation_store.work_id, timeout=10):
            if operation_store.work_stopped():
                raise FlowError("REVISION_CONFLICT", "補強工作已更新，請先重新讀取狀態。")
            result = _finish(ws, graph, proposal, rules, choices, reports, offline=offline, case_supplies=case_supplies,
                             share_observation=operation_store.foreach)
    return {**result, "outcomes": outcomes}


def _finish(ws, graph, proposal, rules, choices, reports, *, offline=False, case_supplies=None,
            share_observation=False):
    bindings = {}
    for node_id, report in reports.items():
        if report["verdict"] == "PASS":
            candidate = choices[node_id][0]
            rule = rules[node_id]
            bindings[node_id] = EnvironmentBinding(
                requirement_id=rule.id,
                capability=f"{rule.capability}@{candidate.get('capability_version', rule.version or '1.0.0')}",
                adapter=candidate["adapter"],
                execution_locus=candidate["locus"],
                provider_version=candidate["provider_version"],
                model_version=candidate["model_version"],
                permission_scope=candidate["permission_scope"],
                schema_hash=candidate["schema_hash"],
                implementation_hash=candidate["implementation_hash"],
                environment_fingerprint=candidate["environment_fingerprint"],
                qualification_receipt=content_hash(report),
                toolchain_plan=candidate.get("toolchain_plan"),
            )
    workflow = graph.workflow
    lock = None
    if bindings.keys() == rules.keys():
        draft_id = proposal["blueprint_hash"]
        selections = {node: pair[0]["adapter"] for node, pair in choices.items()}
        selected_plans = {
            node: pair[0]["toolchain_plan"] for node, pair in choices.items() if pair[0].get("toolchain_plan")
        }
        confirmation = _plan(ws, graph, draft_id, selections, offline=offline, case_supplies=case_supplies,
                             toolchain_plans=selected_plans, share_observation=share_observation)[0]
        if confirmation["request_hash"] != proposal["request_hash"]:
            raise FlowError("BINDING_STALE", "試做期間 Adapter、權限或環境已更新。")
        selected = EnvironmentLock(
            binding_schema_version="1.0",
            workflow=f"{workflow.id}@{workflow.version}",
            graph_hash=proposal["graph_hash"],
            blueprint_hash=draft_id,
            pattern_refs=[record["ref"] for record in graph.provenance.get("pattern_compositions", [])],
            bindings=bindings,
        )
        lock = persist_lock(ws.root, selected, reports)
    else:
        write_receipts(ws.root, proposal["graph_hash"], reports)
    return {"status": "qualified" if lock else "blocked", "reports": reports, "lock": lock}
