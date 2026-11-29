import hashlib
import importlib.util
import io
import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from flow_base.graph.external import record_observation
from flow_base.graph.session import GraphSession
from flow_base.runtime import FlowError, digest, read_json
from routinekeel_contracts.domain_assets import content_hash
from test_graph_builder import data_graph
from test_graph_review_external import approval
from test_graph_scheduler import setup

GUIDE = Path(__file__).resolve().parents[1] / "blueprints/binding-guides/course-video-subtitles"
RESOURCES = {"cost_micro_usd": 0, "model_call_batch": {"input": "segments", "size": 4}}


@pytest.fixture
def provider():
    pytest.importorskip("mcp.server.mcpserver")
    spec = importlib.util.spec_from_file_location("course_subtitles_host", GUIDE / "course_subtitles_host.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def boundary_cases():
    return json.loads((GUIDE / "model-budget-cases.json").read_bytes())


def fake_ollama(monkeypatch, provider, *, second=None):
    calls = []

    def send(request, *, timeout):
        payload = json.loads(request.data)
        segments = json.loads(payload["messages"][1]["content"])["segments"]
        calls.append(len(segments))
        if len(calls) == 2 and second == "timeout":
            raise TimeoutError("No model receipt")
        edits = [
            {"id": segment["id"], "original": segment["original"], "revised": segment["original"],
                 "changes": [], "needs_review": False, "deleted": False}
            for segment in segments
        ]
        if len(calls) == 2 and second == "protected":
            edits[0]["revised"] = "Unrelated output"
        return io.StringIO(json.dumps({
            "done": True, "done_reason": "length" if len(calls) == 2 and second == "truncated" else "stop",
            "message": {"content": json.dumps({"edits": edits})},
            "prompt_eval_count": 17, "eval_count": 7,
        }))

    monkeypatch.setattr(provider, "urlopen", send)
    return calls


@pytest.mark.parametrize("index,max_calls", [(0, 0), (1, 1), (2, 2), (3, 3)])
def test_course_counts_and_replays_each_claim_once(tmp_path, provider, monkeypatch, index, max_calls):
    case = boundary_cases()[index]
    segments = [provider.Segment(**item) for item in case["inputs"]["segments"]]
    budget = provider.ModelBudget(idempotency_key="a" * 64, scope_hash="b" * 64, max_calls=max_calls)
    calls = fake_ollama(monkeypatch, provider)
    result = provider.execute_copyedit(segments, budget, tmp_path)
    assert result["measurement"]["model_calls"] == len(calls) == max_calls
    assert result["outputs"] == case["expected"]
    assert provider.execute_copyedit(segments, budget, tmp_path) == result
    assert len(calls) == max_calls
    if max_calls > 1:
        legacy = budget.model_copy(update={"idempotency_key": "c" * 64, "max_calls": 1})
        with pytest.raises(ValueError, match="MODEL_BUDGET_CONFLICT"):
            provider.execute_copyedit(segments, legacy, tmp_path)
        assert len(calls) == max_calls


@pytest.mark.parametrize("failure,outcome", [("timeout", "unknown"), ("truncated", "failed")])
def test_second_batch_failure_preserves_partial_output_without_replay(tmp_path, monkeypatch, provider, failure,
                                                                      outcome):
    segments = [provider.Segment(**item) for item in boundary_cases()[-1]["inputs"]["segments"]]
    budget = provider.ModelBudget(idempotency_key="a" * 64, scope_hash="b" * 64, max_calls=3)
    calls = fake_ollama(monkeypatch, provider, second=failure)
    result = provider.execute_copyedit(segments, budget, tmp_path)
    assert result["outcome"] == outcome and result["outputs"] is None
    assert result["measurement"]["model_calls"] == 2
    assert result["completed_segments"] == 4
    stored = read_json(tmp_path / (budget.idempotency_key + ".json"))
    assert [item["id"] for item in stored["edits"]] == [item.id for item in segments[:4]]
    assert provider.execute_copyedit(segments, budget, tmp_path) == result
    assert calls == [4, 4]


def test_packed_batch_rejects_cross_scope_and_isolated_requests_omit_scope_labels(tmp_path, monkeypatch, provider):
    segments = [provider.Segment(id=str(index), original=text, language="en", isolation_key=f"private-{index}")
                for index, text in enumerate(("First private transcript.", "Second private transcript."))]
    budget = provider.ModelBudget(idempotency_key="a" * 64, scope_hash="b" * 64, max_calls=2)
    calls = fake_ollama(monkeypatch, provider)
    send = provider.urlopen

    def verify_payload(request, **scope):
        data = json.loads(json.loads(request.data)["messages"][1]["content"])["segments"]
        assert len(data) == 1 and "isolation_key" not in data[0]
        return send(request, **scope)

    monkeypatch.setattr(provider, "urlopen", verify_payload)
    with pytest.raises(ValueError, match="MODEL_BATCH_SCOPE_MISMATCH"):
        provider.execute_copyedit(segments, budget, tmp_path)
    assert calls == []
    separate = provider.execute_copyedit(segments, budget, tmp_path, batch_size=1)
    assert calls == [1, 1] and separate["outcome"] == "succeeded"
    receipt = separate["measurement"]
    assert receipt["input_tokens"] == 34 and receipt["output_tokens"] == 14
    assert [row["completed_items"] for row in receipt["batches"]] == [1, 1]


def test_protected_item_text_failure_preserves_first_verified_batch(tmp_path, monkeypatch, provider):
    segments = [provider.Segment(id=str(index), original=f"Keep protected marker A{index}.",
                                 language="en", preserve=[f"A{index}"]) for index in range(5)]
    budget = provider.ModelBudget(idempotency_key="a" * 64, scope_hash="b" * 64, max_calls=2)
    calls = fake_ollama(monkeypatch, provider, second="protected")
    result = provider.execute_copyedit(segments, budget, tmp_path)
    assert calls == [4, 1] and result["outcome"] == "failed" and result["completed_segments"] == 4
    batches = result["measurement"]["batches"]
    assert [row["item_check"] for row in batches] == ["passed", "blocked"]
    assert [row["completed_items"] for row in batches] == [4, 0]
    assert result["measurement"]["input_tokens"] == 34
    assert provider.execute_copyedit(segments, budget, tmp_path) == result and calls == [4, 1]


def test_alternative_model_stays_on_the_isolated_endpoint(tmp_path, monkeypatch, provider):
    segment = provider.Segment(id="a", original="Keep A17.", language="en")
    budget = provider.ModelBudget(idempotency_key="a" * 64, scope_hash="b" * 64, max_calls=1)
    calls = fake_ollama(monkeypatch, provider)
    send = provider.urlopen
    endpoint = "http://127.0.0.1:23456"

    def verify_request(request, **options):
        assert request.full_url == endpoint + "/api/chat"
        assert json.loads(request.data)["model"] == "gpt-oss:20b"
        return send(request, **options)

    monkeypatch.setattr(provider, "urlopen", verify_request)
    with pytest.raises(ValueError, match="isolated local endpoint"):
        provider.execute_copyedit([segment], budget, tmp_path, model="gpt-oss:20b")
    with pytest.raises(ValueError, match="isolated local endpoint"):
        provider.execute_copyedit([segment], budget, tmp_path, endpoint=endpoint, model="gpt-oss:cloud")
    assert not calls
    result = provider.execute_copyedit([segment], budget, tmp_path, endpoint=endpoint, model="gpt-oss:20b")
    assert result["outcome"] == "succeeded" and calls == [1]


@pytest.mark.parametrize("reason", ["MODEL_BATCH_CANCELLED", "MODEL_BATCH_DEADLINE"])
def test_control_between_completed_batches_stops_without_a_second_request(tmp_path, monkeypatch, provider, reason):
    segments = [provider.Segment(**item) for item in boundary_cases()[-1]["inputs"]["segments"]]
    budget = provider.ModelBudget(idempotency_key="a" * 64, scope_hash="b" * 64, max_calls=3)
    calls = fake_ollama(monkeypatch, provider)
    send = provider.urlopen
    marker = tmp_path / "cancel-request.json"
    now = [10]
    monkeypatch.setattr(provider, "time", lambda: now[0])

    def after_first(request, **kwargs):
        result = send(request, **kwargs)
        if reason == "MODEL_BATCH_CANCELLED":
            marker.write_text("{}", encoding="utf-8")
        else:
            now[0] = 12
        return result

    monkeypatch.setattr(provider, "urlopen", after_first)
    result = provider.execute_copyedit(segments, budget, tmp_path, deadline=11, cancellation=marker)
    assert result["error"] == reason and result["outcome"] == "failed"
    assert result["completed_segments"] == 4 and result["measurement"]["model_calls"] == 1
    assert provider.execute_copyedit(segments, budget, tmp_path) == result and calls == [4]


def host_job(root, catalog_path, resources):
    graph = data_graph()
    array = {"type": "array", "items": {"type": "object"}}
    graph["inputs"] = {"segments": array}
    node = graph["nodes"][1]
    node.update(
        capability="test-sink", side_effect="external", permissions=[],
        inputs={"segments": {"source": "input://segments", "port": array}}, outputs={"edits": array},
    )
    graph.update(nodes=[node], outputs={"edits": "artifact://copy/edits"})
    graph["quality_contract"]["golden_cases"] = [{"inputs": {"segments": []}, "expected": {"edits": []}}]
    catalog = json.loads(catalog_path.read_bytes())
    port = {"type": "array", "required": True, "items": {"type": "object", "required": True}}
    catalog["tools"]["test-sink"].update(
        inputs={"segments": port}, outputs={"edits": port}, side_effect="external",
        permissions=[], resources=resources, network=False,
    )
    catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
    return graph


def test_approved_scope_contains_computed_hard_limit_and_requires_measured_receipt(tmp_path, desktop_test_catalog):
    graph = host_job(tmp_path, desktop_test_catalog, RESOURCES)
    runtime, plan, bindings = setup(tmp_path, graph)
    data = boundary_cases()[-1]
    view = GraphSession.begin(runtime, plan, {"inputs": data["inputs"]}, tmp_path, bindings)
    session = GraphSession(runtime, view["session_id"])
    assert view["pending"]["scope"]["resources"]["model_calls"] == 3
    approved = session.interact("authorize", approval(view))
    claim = {"task_id": approved["pending"]["id"], "revision": approved["revision"], "request_id": "claim"}
    dispatch = session.interact("claim", claim)["dispatch"]
    assert "dispatch" not in session.interact("claim", claim)
    assert dispatch["arguments"]["model_budget"] == {
        "scope_hash": dispatch["scope_hash"], "idempotency_key": dispatch["idempotency_key"], "max_calls": 3,
    }
    waiting = session.interact("status", {})
    reply = {"task_id": claim["task_id"], "revision": waiting["revision"], "request_id": "reconcile"}
    assert session.interact("reconcile", reply)["code"] == "RECONCILE_REQUIRED"
    receipt = (tmp_path, dispatch["idempotency_key"], dispatch["scope_hash"], "observed", "succeeded", data["expected"])
    usage = {"model_calls": 3, "cost_micro_usd": 0}
    record_observation(*receipt, usage=usage)
    with pytest.raises(FlowError, match="用量觀測"):
        session.interact("reconcile", reply)
    measurement = {"model_calls": 3, "elapsed_ms": 3, "batches": [
        {"index": index, "elapsed_ms": 1, "outcome": "succeeded"} for index in range(1, 4)
    ]}
    record_observation(*receipt, usage=usage, measurement=measurement)
    assert session.interact("reconcile", reply)["outputs"] == data["expected"]


def test_graph_efficiency_reports_verified_batch_items_and_provider_units(tmp_path, desktop_test_catalog, provider, monkeypatch):
    from flow_base.efficiency.graph import _graph_nodes
    from flow_base.efficiency.model_work import model_work_findings

    graph = host_job(tmp_path, desktop_test_catalog, RESOURCES)
    runtime, plan, bindings = setup(tmp_path, graph)
    data = boundary_cases()[-1]
    program = [provider.Segment(**item) for item in data["inputs"]["segments"]]
    view = GraphSession.begin(runtime, plan, {"inputs": data["inputs"]}, tmp_path, bindings)
    session = GraphSession(runtime, view["session_id"])
    approved = session.interact("authorize", approval(view))
    task = approved["pending"]
    dispatch = session.interact("claim", {"task_id": task["id"], "revision": approved["revision"]})["dispatch"]
    budget = provider.ModelBudget(**dispatch["arguments"]["model_budget"])
    calls = fake_ollama(monkeypatch, provider)
    result = provider.execute_copyedit(program, budget, tmp_path)
    assert len(calls) == 3
    metrics = result["measurement"]
    usage = {"model_calls": metrics["model_calls"], "cost_micro_usd": 0,
             "prompt_tokens": metrics["input_tokens"], "completion_tokens": metrics["output_tokens"]}
    record_observation(tmp_path, dispatch["idempotency_key"], dispatch["scope_hash"], "scoped-observation", "succeeded",
                       result["outputs"], usage=usage, measurement=metrics)
    waiting = session.interact("status", {})
    done = session.interact("reconcile", {"task_id": task["id"], "revision": waiting["revision"]})
    assert done["status"] == "complete"
    rows, _ = _graph_nodes(read_json(session.path), session.id, "")
    findings = {row["rule_id"]: row for row in model_work_findings({"graph": {"nodes": rows}})}
    assert findings["LLM-08"]["verdict"] == findings["LLM-09"]["verdict"] == "pass"
    batch, = findings["LLM-08"]["evidence"]["observations"]
    assert batch["request_count"] == 3 and batch["completed_items"] == len(program)
    assert batch["input_tokens"] == 51 and batch["output_tokens"] == 21


def test_fixed_one_call_budget_rejects_five_before_any_claim(tmp_path, desktop_test_catalog):
    resources = {**RESOURCES, "model_calls": 1}
    graph = host_job(tmp_path, desktop_test_catalog, resources)
    runtime, plan, bindings = setup(tmp_path, graph)
    view = GraphSession.begin(runtime, plan, {"inputs": boundary_cases()[2]["inputs"]}, tmp_path, bindings)
    assert view["nodes"]["copy"]["error"] == "MODEL_BUDGET_CONFLICT"
    assert not view.get("pending") and "dispatch" not in view


def test_installed_budget_conflict_opens_the_same_repair_without_dispatch(
    tmp_path, desktop_test_catalog, monkeypatch
):
    from flow_base.graph import rebind
    graph = host_job(tmp_path, desktop_test_catalog, {**RESOURCES, "model_calls": 1})
    runtime, plan, bindings = setup(tmp_path, graph)
    opened = []
    monkeypatch.setattr(rebind, "installed_graph", lambda *args, **kwargs: {
        "blueprint_sha256": plan["source_hash"], "source": b"fixture",
    })
    monkeypatch.setattr(rebind.installer, "recover_embedded_draft", lambda *args: plan["source_hash"])

    def start(service, operation, *, payload, origin):
        opened.append(origin)
        return {"work_id": "fixture-repair"}

    monkeypatch.setattr(rebind, "completion", start)
    request = {"inputs": boundary_cases()[2]["inputs"]}
    view = GraphSession.begin(runtime, plan, request, tmp_path, bindings, run_id="run_budget")
    assert view["code"] == "REBIND_REQUIRED" and view["rebind_work_id"] == "fixture-repair"
    assert "dispatch" not in view and not view.get("pending")
    again = GraphSession(runtime, view["session_id"]).interact("next", {})
    assert again["rebind_work_id"] == view["rebind_work_id"]
    assert len(opened) == 1
    assert opened[0]["budget_conflict"]["required_model_calls"] == 2
    assert opened[0]["budget_conflict"]["declared_model_calls"] == 1


@pytest.mark.parametrize("defect,status", [("missing", "NOT_RUN"), ("fixed", "FAIL"), ("output", "FAIL"), (None, "PASS")])
def test_qualification_derives_budget_and_output_verdicts_from_observations(monkeypatch, defect, status):
    from flow_base.graph import capabilities
    from flow_base.graph.qualification import _adapter_cases, _host_measure

    cases = boundary_cases()
    node = SimpleNamespace(inputs={"segments": None}, outputs={"edits": None})
    candidate = {
        "tool": "test-copyedit", "cost_micro_usd": 0, "environment_fingerprint": "environment",
        "model_version": "model-v1", "model_budget": dict(RESOURCES),
    }
    if defect == "fixed":
        candidate["model_budget"]["model_calls"] = 1
    case_hash = content_hash(cases)
    results = []
    for case, calls in zip(cases, (0, 1, 2, 3), strict=True):
        results.append({
            "id": case["id"], "input_hash": content_hash(case["inputs"]), "cost_micro_usd": 0,
            "output_hash": content_hash({} if defect == "output" and calls == 2 else case["expected"]),
            "measurement": None if defect == "missing" else {
                "model_calls": calls, "elapsed_ms": calls, "batches": [
                    {"index": index, "outcome": "succeeded", "elapsed_ms": 1} for index in range(1, calls + 1)
                ],
            },
        })
    observed = {
        "observation": "executed", "request_hash": "request", "case_hash": case_hash, "model_version": "model-v1",
        "environment_fingerprint": "environment", "authorization_hash": "a" * 64, "results": results,
        "conformance": {key: "PASS" for key in ("inputs", "outputs", "permissions", "timeout", "side_effects", "budget")},
    }
    monkeypatch.setattr(capabilities, "host_catalog", lambda workspace: {"test-copyedit": {"portable_qualification": observed}})
    conformance, behavior = _host_measure(
        None, {"request_hash": "request", "case_hashes": {"edit": case_hash}},
        "edit", candidate, _adapter_cases(node, cases),
    )
    assert status == ("FAIL" if "FAIL" in (conformance["status"], behavior["status"]) else conformance["status"])


@pytest.mark.parametrize("version,defect,output_status,budget_status", [
    ("0.2.1", None, "PASS", "PASS"),
    ("0.2.0", "legacy", "PASS", "PASS"),
    ("0.2.1", "missing_item_proof", "PASS", "FAIL"),
    ("0.2.1", "wrong_item_order", "PASS", "FAIL"),
    ("0.2.1", "missing_edit_description", "FAIL", "PASS"),
    ("0.2.1", "protected_clause", "FAIL", "FAIL"),
    ("0.2.1", "stale_rules", None, None),
])
def test_course_qualification_cli_checks_item_identity_and_text_quality(
    tmp_path, monkeypatch, provider, version, defect, output_status, budget_status,
):
    from flow_base.graph import capabilities
    from flow_base.graph.qualification import _adapter_cases, _host_measure

    cases = boundary_cases()
    source = "嗯，只有 A17 顯示未鎖定，才可向左移動 2 mm。"
    revised = "只有 A17 顯示未鎖定，才可向左移動 2 mm。"
    if version != "0.2.0":
        cases.append({"id": "protected-condition-and-filler", "inputs": {"segments": [
            {"id": "condition", "original": source, "language": "zh-TW", "preserve": ["只有 A17 顯示未鎖定", "2 mm"]},
        ]}, "expected": {"edits": [{"id": "condition", "original": source, "revised": revised,
                                    "changes": ["移除贅詞"], "needs_review": False, "deleted": False}]}})
    entry = GUIDE / "qualify_course_host.py"
    facts = {"model_version": "test-model", "version": version,
             "model_call_batch": RESOURCES["model_call_batch"], "input_schema": {
                 "type": "object", "required": ["segments", "model_budget"], "properties": {
                     "segments": {"type": "array", "items": provider.Segment.model_json_schema()},
                 },
             }}
    if version != "0.2.0" and defect != "stale_rules":
        facts["qualification_sha256"] = hashlib.sha256(entry.read_bytes()).hexdigest()
    candidate = {"tool": "test-copyedit", "model_version": facts["model_version"], "cost_micro_usd": 0,
                 "environment_fingerprint": "test-scope", "model_budget": RESOURCES}
    scope = {"request_hash": "test-request", "adapters": {"edit_transcript": candidate},
             "case_hashes": {"edit_transcript": content_hash(cases)}}
    catalog = {"tools": {candidate["tool"]: {"receipt_id": content_hash(facts), "allowed": True,
                                            "destination": "local Ollama", "permissions": [], "network": False,
                                            "resources": RESOURCES}}}
    observations = []
    for case in cases:
        ids = [segment["id"] for segment in case["inputs"]["segments"]]
        batches = []
        for start in range(0, len(ids), 4):
            batch = ids[start:start + 4]
            row = {"index": len(batches) + 1, "elapsed_ms": 1, "outcome": "succeeded"}
            if version != "0.2.0":
                row.update(items=len(batch), completed_items=len(batch), item_check="passed",
                           item_fingerprint=digest(batch))
            batches.append(row)
        observations.append({"id": case["id"], "output": case["expected"], "outcome": "succeeded",
                             "elapsed_ms": len(batches), "measurement": {
                                 "model_calls": len(batches), "elapsed_ms": len(batches), "batches": batches,
                             }})
    if defect == "missing_item_proof":
        observations[1]["measurement"]["batches"][0] = {"index": 1, "elapsed_ms": 1, "outcome": "succeeded"}
    if defect == "wrong_item_order":
        ids = [segment["id"] for segment in reversed(cases[1]["inputs"]["segments"])]
        observations[1]["measurement"]["batches"][0]["item_fingerprint"] = digest(ids)
    if defect == "missing_edit_description":
        changed = {**cases[-1]["expected"]["edits"][0], "changes": []}
        observations[-1]["output"] = {"edits": [changed]}
    if defect == "protected_clause":
        observations[-1].update(outcome="failed", output=None, error="MODEL_OUTPUT_INVALID")
        observations[-1]["measurement"]["batches"][0].update(outcome="failed", completed_items=0, item_check="blocked")

    files = [catalog, {"qualification": {"edit_transcript": {"scope": scope}}}, {"edit_transcript": cases},
             {"facts": facts, "observations": observations},
             {"action": "complete_adapter_cases", "user_text": "Test fixture approval", "cases": cases}]
    paths = [tmp_path / f"{index}.json" for index in range(len(files) + 1)]
    for path, value in zip(paths[:-1], files, strict=True):
        path.write_text(json.dumps(value), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [str(entry), *(str(path) for path in paths)])
    if defect == "stale_rules":
        with pytest.raises(ValueError, match="current copyediting qualification"):
            runpy.run_path(str(entry), run_name="__main__")
        assert not paths[-1].exists()
        return
    runpy.run_path(str(entry), run_name="__main__")
    tools = read_json(paths[-1])["tools"]
    monkeypatch.setattr(capabilities, "host_catalog", lambda workspace: tools)
    node = SimpleNamespace(inputs={"segments": None}, outputs={"edits": None})
    conformance, behavior = _host_measure(None, scope, "edit_transcript", candidate, _adapter_cases(node, cases))
    assert conformance["probes"]["budget"] == budget_status
    assert conformance["probes"]["outputs"] == behavior["status"] == output_status
    assert conformance["status"] == ("FAIL" if "FAIL" in (output_status, budget_status) else "PASS")
