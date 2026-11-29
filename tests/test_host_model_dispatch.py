import asyncio
import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.request import Request, urlopen

import pytest
from flow_base.adapters.host_dispatch import dispatch_host
from flow_base.graph.external import read_observation
from test_graph_builder import data_graph, import_graph

MODEL = "gemma4:e2b"
DIGEST = "1" * 64
RESULT = "evidence-ready"


@pytest.fixture
def model_server():
    posts = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send_body(self, body, media):
            self.send_response(200)
            self.send_header("Content-Type", media)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/api/version":
                self.send_body(b'{"version":"0.40.18"}', "application/json")
                return
            row = {"name": MODEL, "digest": DIGEST, "size_vram": 0, "context_length": 1024}
            self.send_body(json.dumps({"models": [row]}).encode(), "application/json")

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            posts.append(request)
            inputs = json.loads(request["messages"][1]["content"])["inputs"]
            supplied = inputs["source"]
            replies = [message for message in request["messages"] if message["role"] == "tool"]
            if request.get("tools"):
                tool_text = "disconnect" if supplied == "mcp-cutoff" else "ready"
                if supplied == "context-large-tool":
                    tool_text = "帶來源的示範文字。" * 500
                if supplied in {"protected-tool", "protected-error"}:
                    tool_text = "error" if supplied == "protected-error" else "evidence-fixture"
                name = request["tools"][0]["function"]["name"]
                if name == "sample_rate":
                    arguments = {"media": inputs["media"]}
                elif name == "character_count":
                    arguments = {"text": supplied}
                else:
                    arguments = {"source": tool_text}
                ident = "call_first"
                if supplied == "tool-dependency" and replies:
                    ident = "call_second"
                    arguments = {"source": json.loads(replies[0]["content"])["result"] + "-next"}
                if supplied == "tool-serial-independent" and replies:
                    ident = "call_second"
                    arguments = {"source": "next"}
                calls = [{"id": ident, "function": {"name": name, "arguments": arguments}}]
                if supplied in {"tool-two", "tool-limit", "tool-unsafe", "tool-duplicate"}:
                    name = "unauthorized" if supplied == "tool-unsafe" else "uppercase"
                    second = tool_text if supplied == "tool-duplicate" else "next"
                    calls.append({"id": "call_second", "function": {"name": name, "arguments": {"source": second}}})
                rows = [{"model": MODEL, "message": {"tool_calls": calls}, "done": False}]
            else:
                result = "/".join(str(next(iter(json.loads(message["content"]).values())))
                                  for message in replies) if replies else RESULT
                if not supplied or supplied.startswith("必要引文"):
                    result = supplied
                if supplied in {"cycle-a", "cycle-b", "progress-a"}:
                    result = {"cycle-a": "cycle-b", "cycle-b": "cycle-a", "progress-a": "progress-b"}[supplied]
                if supplied == "protected-tool" and replies:
                    evidence = json.loads(replies[-1]["content"])
                    result = "/".join((evidence["citation"], evidence["exception"].split()[1], evidence["terminal_status"]))
                chunks = ['{"result":', json.dumps(result) + "}"]
                if supplied == "invalid":
                    chunks[-1] = '4}'
                if supplied in {"fenced", "fenced-invalid"}:
                    value = 4 if supplied == "fenced-invalid" else RESULT
                    chunks = ["```json\n", json.dumps({"result": value}) + "\n```"]
                rows = [{"model": MODEL, "message": {"content": chunk}, "done": False} for chunk in chunks]
            if supplied not in {"disconnect", "tool-cutoff"} and (
                supplied != "tool-cutoff-late" or request.get("tools")
            ):
                rows.append({"model": MODEL, "message": {"content": ""}, "done": True,
                             "done_reason": "length" if supplied == "output-truncated" else "stop",
                             "prompt_eval_count": 1000 if supplied == "provider-window" else 24,
                             "eval_count": 9})
            self.send_body("".join(json.dumps(row) + "\n" for row in rows).encode(), "application/x-ndjson")

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", posts
        finally:
            server.shutdown()
            thread.join()


def new_job(root, catalog_file, endpoint, source, *, model=MODEL, digest=DIGEST, device="cpu", tool_mode=None,
            tool_provider="text.upper", response_envelope=None, instructions=None, max_output_tokens=48,
            context_budget=None, tool_outputs=None, repeated_model=False, publish_repeated=False, copy_witness=None):
    root.mkdir()
    graph = data_graph()
    node = graph["nodes"][1]
    node["capability"] = "model-echo"
    nodes = [node]
    baseline = {}
    if tool_mode:
        node["depends_on"] = ["local_upper"]
        node["permissions"] = ["tool_use"]
        graph["inputs"]["baseline"] = {"type": "string"}
        baseline = {"baseline": "before-model"}
        nodes.append({**graph["nodes"][0], "id": "local_upper", "capability": tool_provider, "inputs": {
            "source": {"source": "input://baseline", "port": {"type": "string"}},
        }})
        if tool_outputs:
            nodes[-1]["outputs"] = {field: {"type": "string"} for field in ("result", *tool_outputs)}
    graph.update(nodes=nodes, outputs={"result": "artifact://copy/result"})
    fixed_input = copy_witness if copy_witness is not None else "fixture"
    fixed_result = copy_witness if copy_witness is not None else RESULT
    expected = {"result": fixed_result}
    elevated = device == "gpu" or bool(tool_mode)
    replies = [{"step": "copy", "kind": "external" if elevated else "host",
                "outputs": {"result": fixed_result}, "deltas": [json.dumps({"result": fixed_result})],
                "stream_completed": True, "usage": {"model_calls": 1, "cost_micro_usd": 0}}]
    if elevated:
        replies.insert(0, {"step": "copy", "kind": "authorize_external"})
    if tool_provider != "text.upper":
        replies.insert(0, {"step": "local_upper", "kind": "host",
                           "outputs": {"result": "BEFORE-MODEL", **(tool_outputs or {})}})
    if repeated_model:
        nodes.append({**node, "id": "repeated"})
        reply = {**replies[-1], "step": "repeated"}
        if publish_repeated:
            graph["outputs"]["repeated"] = "artifact://repeated/result"
            expected["repeated"] = RESULT
            replies.append(reply)
        else:
            node["depends_on"] = ["repeated"]
            replies.insert(0, reply)
    graph["quality_contract"]["golden_cases"] = [{"inputs": {"text": fixed_input, **baseline},
           "expected": expected, "replies": replies}]
    catalog = json.loads(catalog_file.read_bytes())
    port = {"type": "string", "required": True}
    catalog["tools"]["model-echo"] = {
        **catalog["tools"]["test-sink"], "tool": "model-echo", "permissions": node["permissions"],
        "network": False, "side_effect": "none", "destination": "local-ollama",
        "inputs": {"source": port}, "outputs": {"result": port},
        "resources": {"model_calls": tool_mode.get("max_rounds", 3) if tool_mode else 1, "cost_micro_usd": 0},
        "model_profile": {"provider": "ollama", "endpoint": endpoint, "model": model, "digest": digest,
                          "device": device, "max_output_tokens": max_output_tokens,
                          "instructions": instructions or (
                              f"Call the tool uppercase once with source={source!r} and wait for its result. "
                              "Use the tool response field result unchanged as the final result."
                              if tool_mode else "Copy the exact value of inputs.source into result."
                          ), **({"tool_mode": tool_mode} if tool_mode else {}),
                          **({"response_envelope": response_envelope} if response_envelope else {}),
                          **({"context_budget": context_budget} if context_budget else {})},
        "result_schema": {"type": "object", "properties": {"result": {"type": "string"}},
                          "required": ["result"], "additionalProperties": False},
    }
    catalog_file.write_text(json.dumps(catalog), encoding="utf-8")
    service, key, resolution = import_graph(root, graph)
    built = service.install_workflow(draft_id=key, resolution=resolution)
    assert built["status"] == "verified" and built["evidence"]["provider_calls"] == 0
    service.install_workflow(draft_id=key, build_id=built["build_id"], install_hash=built["install_hash"])
    request = root / "input.json"
    request.write_text(json.dumps({"inputs": {"text": source, **baseline}}), encoding="utf-8")
    run = service.run_workflow_sync({"task": "graph_copy", "source": request})
    return service, {**run["blueprint"], "run_id": run["run_id"]}


def installed_model_loop(root, catalog_file, endpoint, *, each=True, deterministic=False, model=MODEL, digest=DIGEST,
                         progress=None, exact_result=None):
    from test_graph_iterations import loop_graph

    root.mkdir()
    graph = loop_graph(each)
    node, = graph["nodes"]
    node["limits"]["max_model_calls"] = 3
    work, = node["body"]["nodes"]
    work["outputs"] = {"result": {"type": "string"}}
    result_ref = "artifact://work/result"
    node["body"]["outputs"] = {"result" if each else "value": result_ref}
    if not each:
        node["condition"].update(source=result_ref, value=RESULT)
        if progress is not None:
            node["progress"] = progress
    if deterministic:
        work["capability"] = "text.copy"
    else:
        work["capability"] = "model-echo"
        catalog = json.loads(catalog_file.read_bytes())
        port = {"type": "string", "required": True}
        catalog["tools"][work["capability"]] = {
            **catalog["tools"]["test-sink"], "tool": work["capability"], "network": False,
            "side_effect": "none", "destination": "local-ollama", "permissions": [],
            "inputs": {"source": port}, "outputs": {"result": port},
            "resources": {"model_calls": 1, "cost_micro_usd": 0},
            "model_profile": {
                "provider": "ollama", "endpoint": endpoint, "model": model, "digest": digest,
                "max_output_tokens": 96,
                "instructions": ("The entire string in inputs.source is the required result. Copy it character for "
                                 "character, including introductory words, spaces, punctuation, accents and Chinese "
                                 "text. Return it in result without extracting codes or abbreviating it."),
            },
            "result_schema": {"type": "object", "properties": {"result": {
                "type": "string", **({"const": exact_result} if exact_result is not None else {}),
            }},
                              "required": ["result"], "additionalProperties": False},
        }
        catalog_file.write_text(json.dumps(catalog), encoding="utf-8")
    inputs, output = ({"rows": []}, []) if each else ({"start": RESULT}, RESULT)
    graph["quality_contract"]["golden_cases"] = [{"inputs": inputs, "expected": {"answer": output}}]
    service, key, resolution = import_graph(root, graph)
    built = service.install_workflow(draft_id=key, resolution=resolution)
    assert built["status"] == "verified" and built["evidence"]["provider_calls"] == 0
    service.install_workflow(draft_id=key, build_id=built["build_id"], install_hash=built["install_hash"])
    return service


def start_model_loop(service, inputs):
    request = service.workspace.root / "input.json"
    request.write_text(json.dumps({"inputs": inputs}, ensure_ascii=False), encoding="utf-8")
    return service.run_workflow_sync({"task": "graph_copy", "source": request})


def execute_model_loop(service, inputs):
    run = start_model_loop(service, inputs)
    view = run["blueprint"]
    while view["pending_tasks"]:
        assert view["pending"]["kind"] == "host"
        view = asyncio.run(dispatch_host(service, view["session_id"], view["pending"]["id"]))
    assert view["status"] == "complete", view["nodes"]
    return run["run_id"], view["outputs"]


@pytest.mark.parametrize(("each", "skips"), [(True, True), (True, False), (False, True), (False, False)],
                         ids=["empty-collection", "empty-string-item", "condition-met", "condition-unmet"])
def test_graph_model_short_circuit_depends_on_the_declared_work(
    tmp_path, desktop_test_catalog, monkeypatch, model_server, each, skips,
):
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint, posts = model_server
    service = installed_model_loop(tmp_path / "workspace", desktop_test_catalog, endpoint, each=each)
    if each:
        value = [] if skips else [""]
        inputs, expected = {"rows": value}, value
    else:
        inputs, expected = {"start": RESULT if skips else "requires-model"}, RESULT
    run_id, outputs = execute_model_loop(service, inputs)
    report = service.inspect_efficiency(run_id, node_path="loop")
    finding = next(row for row in report["assessment"]["findings"] if row["rule_id"] == "LLM-02")
    assert outputs == {"answer": expected}
    assert len(posts) == (0 if skips else 1)
    assert finding["verdict"] == ("pass" if skips else "needs_evidence")
    expected_observations = [{"node_path": "loop", "attempt": 1, "model_calls": 0, "model_capable_steps": 1,
                              "verdict": "pass", "reason": "empty_collection" if each else "condition_already_met"}]
    assert finding["evidence"]["observations"] == (expected_observations if skips else [])
    graph = service.inspect_efficiency(run_id)["graph"]
    assert len(graph["external_operations"]) == (0 if skips else 1)
    if skips:
        assert graph["coverage"] == "observed_nodes"
        assert not any(row["node_path"].startswith("loop[") for row in graph["nodes"])
    else:
        child = next(row for row in graph["nodes"] if row["node_path"] == "loop[0]/work")
        assert child["units"]["model_calls"] == 1


@pytest.mark.parametrize(("source", "limit", "calls", "repeats", "outcome"), [
    ("必要引文 ALPHA317", None, 3, 3, "MAX_ITERATIONS"),
    ("必要引文 ALPHA317", 2, 2, 2, "NO_NEW_PROGRESS"),
    ("cycle-a", 1, 2, 1, "NO_NEW_PROGRESS"),
    ("progress-a", 1, 2, 0, None),
], ids=["legacy-limit", "repeated-state", "cycle", "new-progress"])
def test_repeat_model_stops_after_no_new_progress(tmp_path, desktop_test_catalog, monkeypatch, model_server,
                                                  source, limit, calls, repeats, outcome):
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint, posts = model_server
    progress = {"outputs": ["value"], "max_no_new_rounds": limit} if limit else None
    service = installed_model_loop(tmp_path / "workspace", desktop_test_catalog, endpoint, each=False, progress=progress)
    initial = start_model_loop(service, {"start": source})
    view = initial["blueprint"]
    while view["pending_tasks"]:
        view = asyncio.run(dispatch_host(service, view["session_id"], view["pending"]["id"]))
    assert view["status"] == ("failed" if outcome else "complete") and len(posts) == calls
    assert view["nodes"]["loop"].get("error") == outcome
    report = service.inspect_efficiency(initial["run_id"], node_path="loop")
    rule = next(item for item in report["assessment"]["findings"] if item["rule_id"] == "LLM-05")
    assert rule["verdict"] == ("pass" if limit else "warning")
    observed, = rule["evidence"]["observations"]
    assert observed["model_calls"] == observed["rounds_completed"] == calls
    assert observed["repetitions"] == repeats
    assert observed["stopped_for_no_progress"] == (outcome == "NO_NEW_PROGRESS")
    assert observed["cost_micro_usd"] == 0


@pytest.mark.parametrize("published", [False, True], ids=["one-output-unused", "both-outputs-consumed"])
def test_repeated_model_candidates_report_unconsumed_receipts(tmp_path, desktop_test_catalog, monkeypatch, model_server, published):
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint, posts = model_server
    service, view = new_job(tmp_path / "workspace", desktop_test_catalog, endpoint, RESULT,
                            repeated_model=True, publish_repeated=published)
    run_id = view["run_id"]
    while view["pending_tasks"]:
        view = asyncio.run(dispatch_host(service, view["session_id"], view["pending"]["id"]))
    assert view["status"] == "complete" and len(posts) == 2
    report = service.inspect_efficiency(run_id)
    rule = next(row for row in report["assessment"]["findings"] if row["rule_id"] == "LLM-06")
    group, = rule["evidence"]["groups"]
    assert rule["verdict"] == ("pass" if published else "warning")
    assert {item["node_path"]: item["consumed"] for item in group["candidates"]} == {"copy": True, "repeated": published}
    assert group["unconsumed_model_calls"] == (0 if published else 1)
    assert group["unconsumed_cost_micro_usd"] == 0
    assert len(report["graph"]["external_operations"]) == 2
    routes = next(row for row in report["assessment"]["findings"] if row["rule_id"] == "GRAPH-05")
    assert routes["verdict"] == ("needs_evidence" if published else "warning")
    assert routes["evidence"]["unused_costed_ports"] == (
        [] if published else [{"node_path": "repeated", "evidence": ["result"]}]
    )


def test_explicit_deterministic_copy_matches_the_reference_on_the_same_inputs(
    tmp_path, desktop_test_catalog, monkeypatch, model_server,
):
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint, posts = model_server
    rows = ["", "必要引文 ALPHA317 / Straße / 繁體中文"]
    hosted = installed_model_loop(tmp_path / "hosted", desktop_test_catalog, endpoint)
    local = installed_model_loop(tmp_path / "deterministic", desktop_test_catalog, endpoint, deterministic=True)
    _, baseline = execute_model_loop(hosted, {"rows": rows})
    local_run, candidate = execute_model_loop(local, {"rows": rows})
    assert baseline == candidate == {"answer": rows}
    assert len(posts) == 2
    assert not local.inspect_efficiency(local_run)["graph"]["external_operations"]

    _, semantic = execute_model_loop(hosted, {"rows": ["requires-model"]})
    assert semantic == {"answer": [RESULT]} and len(posts) == 3


def test_named_model_routing_compares_settled_runs_and_preserves_failed_attempts(
    tmp_path, desktop_test_catalog, monkeypatch, record_property,
):
    from flow_base.graph.external import receipt_path
    from flow_base.graph.session import GraphSession
    from flow_base.runtime import FlowError, atomic_json, read_json
    from test_workspace import cli

    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    standard = "gpt-oss:20b"
    profiles = {MODEL: DIGEST, standard: "2" * 64}
    sent = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def reply(self, rows, media):
            content = "\n".join(json.dumps(row) for row in rows).encode()
            self.send_response(200)
            self.send_header("Content-Type", media)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self):
            self.reply([{"models": [{"name": name, "digest": value, "size_vram": 0}
                                    for name, value in profiles.items()]}], "application/json")

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            model = data["model"]
            message = json.loads(data["messages"][1]["content"])["inputs"]["source"]
            sent.append((model, message))
            small = model == MODEL
            self.reply([
                {"model": model, "message": {"content": json.dumps({
                    "result": "低信心" if small and message == "例外規則" else message,
                })}, "done": False},
                {"model": model, "done": True, "done_reason": "length" if small and message == "複雜限制" else "stop",
                 "prompt_eval_count": 9 if small else 24, "eval_count": 3 if small else 9},
            ], "application/x-ndjson")

    root = tmp_path / "workspace"
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            endpoint = f"http://127.0.0.1:{server.server_port}"
            service, first = new_job(root, desktop_test_catalog, endpoint, "短字串")
            asyncio.run(dispatch_host(service, first["session_id"], first["pending"]["id"]))
            runtime = service.workspace.runtime
            initial = read_json(GraphSession(runtime, first["session_id"]).path)
            models = {MODEL: {"easy": first["run_id"]}, standard: {}}
            texts = {"easy": "短字串", "hard": "例外規則", "limited": "複雜限制"}
            for model, model_digest in profiles.items():
                workflow = "graph_copy"
                if model != MODEL:
                    catalog = read_json(desktop_test_catalog)
                    catalog["tools"]["model-echo"]["model_profile"].update(model=model, digest=model_digest)
                    atomic_json(desktop_test_catalog, catalog)
                    graph = initial["plan"]["graph"]
                    workflow = "graph_copy_route_alt"
                    graph["workflow"]["id"] = workflow
                    _, draft, resolution = import_graph(root, graph)
                    candidate = service.install_workflow(draft_id=draft, resolution=resolution)
                    assert candidate["status"] == "verified"
                    installed = service.install_workflow(draft_id=draft, build_id=candidate["build_id"],
                                                         install_hash=candidate["install_hash"])
                    assert installed["status"] == "installed"
                for case, text in texts.items():
                    if case in models[model]:
                        continue
                    path = root / f"routing-{case}.json"
                    atomic_json(path, {"inputs": {"text": text}})
                    run = service.run_workflow_sync({"task": workflow, "source": path})
                    trial = run["blueprint"]
                    asyncio.run(dispatch_host(service, trial["session_id"], trial["pending"]["id"]))
                    models[model][case] = run["run_id"]
        finally:
            server.shutdown()
            worker.join()

    small, large = models[MODEL], models[standard]
    payload = {"node": "copy", "cases": [{"id": case, "inputs": {"text": text}, "expected": {"result": text}}
                                            for case, text in texts.items()], "routes": [
        {"id": "large", "strategy": "direct", "runs": {case: [large[case]] for case in texts}},
        {"id": "small", "strategy": "direct", "runs": {case: [small[case]] for case in texts}},
        {"id": "tiered", "strategy": "tiered", "runs": {case: [small[case] if case == "easy" else large[case]] for case in texts}},
        {"id": "escalate", "strategy": "escalation", "runs": {
            case: [small[case]] if case == "easy" else [small[case], large[case]] for case in texts
        }},
    ]}
    report = service.inspect_efficiency(model_routing=payload)
    assert report["assessment"]["findings"][0]["rule_id"] == "LLM-03"
    assert report["assessment"]["findings"][0]["verdict"] == "warning"
    assert report["lowest_cost_qualified_routes"] == ["large", "tiered", "escalate"]
    routes = {row["id"]: row for row in report["routes"]}
    assert [routes[key]["model_requests"] for key in ("large", "small", "tiered", "escalate")] == [3, 3, 3, 5]
    assert [routes[key]["input_tokens"] for key in ("large", "small", "tiered", "escalate")] == [72, 27, 57, 75]
    assert routes["small"]["qualified_deliveries"] == 1
    limited = next(row for row in routes["escalate"]["cases"] if row["id"] == "limited")
    assert limited["qualified"] and limited["attempts"][0]["requests"][0]["outcome"] == "failed"
    assert routes["escalate"]["cost_per_qualified_delivery"] == {"cost_micro_usd": 0, "deliveries": 3}
    record_property("recorded_routes", json.dumps({
        key: [item["qualified_deliveries"], item["model_requests"], item["input_tokens"], item["output_tokens"]]
        for key, item in routes.items()
    }))
    record_property("model_routing_assessment", json.dumps(report, ensure_ascii=False))

    mismatched = json.loads(json.dumps(payload))
    for case in mismatched["cases"]:
        case["expected"] = {"result": "另一份答案"}
    unqualified = service.inspect_efficiency(model_routing=mismatched)
    assert unqualified["assessment"]["findings"][0]["verdict"] == "blocked"
    assert all(row["cost_per_qualified_delivery"] is None for row in unqualified["routes"])
    mismatched["routes"][0]["runs"]["easy"], mismatched["routes"][0]["runs"]["hard"] = (
        mismatched["routes"][0]["runs"]["hard"], mismatched["routes"][0]["runs"]["easy"],
    )
    with pytest.raises(FlowError, match="獨立案例不一致"):
        service.inspect_efficiency(model_routing=mismatched)

    path = root / "model-routing.json"
    atomic_json(path, payload)
    assert cli(root, "efficiency", "inspect", "--model-routing", path)["result"] == report
    assert len(sent) == 6

    from test_mcp_stdio import call, client_for

    async def check_mcp():
        async with client_for(root) as client:
            response = await call(client, "efficiency_inspect", model_routing=payload)
            assert response["ok"] and response["result"] == report

    asyncio.run(check_mcp())
    assert len(sent) == 6
    key = limited["attempts"][0]["requests"][0]["request_key"]
    observed = receipt_path(root, key)
    settled = read_json(observed)
    receipt = json.loads(json.dumps(settled))
    receipt["efficiency_usage"]["local_model_rounds"][0]["units"]["input_total"] = 500
    atomic_json(observed, receipt)
    with pytest.raises(FlowError, match="已保存的用量"):
        service.inspect_efficiency(model_routing=payload)
    atomic_json(observed, settled)
    record_property("model_routing_workspace", str(root))
    record_property("model_routing_catalog", str(desktop_test_catalog))


@pytest.mark.parametrize("mode", [
    "verified-copy", "ambiguous-holdout",
    pytest.param("native-copy", marks=pytest.mark.skipif(not os.environ.get("ROUTINEKEEL_TEST_OLLAMA_MODEL"),
                                                        reason="local model integration opt-in")),
])
def test_named_deterministic_copy_compares_actual_run_receipts_before_activation(
    tmp_path, desktop_test_catalog, monkeypatch, model_server, mode, record_property,
):
    from flow_base.graph.session import GraphSession
    from flow_base.runtime import FlowError

    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint, posts = model_server
    model, digest = MODEL, DIGEST
    native, equivalent = mode == "native-copy", mode != "ambiguous-holdout"
    if native:
        endpoint = os.environ.get("ROUTINEKEEL_TEST_OLLAMA_ENDPOINT", "http://127.0.0.1:11434")
        model = os.environ["ROUTINEKEEL_TEST_OLLAMA_MODEL"]
        with urlopen(endpoint + "/api/tags", timeout=5) as response:
            digest = next(row["digest"] for row in json.load(response)["models"] if row["name"] == model)
        fixed, changed_at, held = RESULT, "ALPHA-317", "BETA-419"
    else:
        fixed, changed_at = "必要引文 固定 ALPHA317", "必要引文 修正case Straße"
        held = "必要引文 未見 case" if equivalent else "requires-model"
    root = tmp_path / "workspace"
    service, first = new_job(root, desktop_test_catalog, endpoint, fixed, model=model, digest=digest, copy_witness=fixed)
    first_id = first["run_id"]
    first = asyncio.run(dispatch_host(service, first["session_id"], first["pending"]["id"]))
    assert first["outputs"] == {"result": fixed}

    def executed(source):
        path = root / "repair-case.json"
        path.write_text(json.dumps({"inputs": {"text": source}}, ensure_ascii=False), encoding="utf-8")
        run = service.run_workflow_sync({"task": "graph_copy", "source": path})
        view = run["blueprint"]
        done = asyncio.run(dispatch_host(service, view["session_id"], view["pending"]["id"]))
        return run["run_id"], done["outputs"]["result"]

    changed_id, actual_changed = executed(changed_at)
    held_id, actual_held = executed(held)
    assert actual_changed == changed_at and actual_held == (held if equivalent else RESULT)
    report = service.inspect_efficiency(first_id, node_path="copy")
    rule = next(row for row in report["assessment"]["findings"] if row["rule_id"] == "LLM-01")
    option, = rule["evidence"]["candidates"]
    assert "replace_text_copy" in option["options"] and rule["verdict"] == "needs_evidence"
    prepared = service.workflow_evolution(first_id, "prepare_efficiency", {
        "request_id": "prepare-copy", "action": "replace_text_copy", "node_path": "copy",
        "finding_ref": rule["finding_ref"], "expected_version": "1.0.0",
    })
    assert prepared["phase"] == "exported" and prepared["qualification"]["verdict"] == "PASS"
    holdout = root / "holdout.json"
    holdout.write_text(json.dumps([{"inputs": {"text": held}, "expected": {"result": held}}]), encoding="utf-8")

    def act(state, operation, request_id, **params):
        return service.workflow_evolution(first_id, operation, {
            "proposal_id": state["proposal_id"], "expected_revision": state["revision"], "request_id": request_id,
            **params,
        })

    compared = act(prepared, "compare", "compare-real-receipts", baseline_runs=[first_id, changed_id, held_id],
                   change_cases=[{"inputs": {"text": changed_at}, "expected": {"result": changed_at}}],
                   holdout_file=str(holdout), holdout_origin="獨立建立的文字案例", unseen_by_proposer=True)
    comparison = compared["comparison"]
    assert comparison["paired"]["coverage"] == "recorded_model_runs"
    assert comparison["paired"]["baseline_model_calls"] == 3 and comparison["paired"]["candidate_model_calls"] == 0
    assert comparison["paired"]["baseline_quality_passed"] is equivalent
    assert comparison["paired"]["candidate_quality_passed"]
    assert len(posts) == (0 if native else 3)
    approval = {"comparison_hash": compared["comparison_hash"], "user_text": "在隔離測具採用已比較的本機複製"}
    if not equivalent:
        assert compared["phase"] == "comparison_failed"
        with pytest.raises(FlowError, match="比較"):
            act(compared, "activate", "deny-mismatch", **approval)
        assert service.describe_workflow("graph_copy")["version"] == "1.0.0"
        return

    assert compared["phase"] == "compared" and service.describe_workflow("graph_copy")["version"] == "1.0.0"
    original_session = GraphSession(service.workspace.runtime, "job_" + held_id[4:])
    prior = original_session.path.read_bytes()
    tampered = json.loads(prior)
    settled, = tampered["efficiency_external"]
    settled["usage"]["local_model_rounds"][0]["units"]["input_total"] += 1
    original_session.path.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(FlowError, match="回執或等值比較已改變"):
        act(compared, "activate", "deny-changed-receipt", **approval)
    original_session.path.write_bytes(prior)
    active = act(compared, "activate", "approve-exact", **approval)
    assert active["phase"] == "active" and service.describe_workflow("graph_copy")["version"] == "1.0.1"
    verify_input = root / "candidate-input.json"
    verify_input.write_text(json.dumps({"inputs": {"text": held}}))
    final = service.run_workflow_sync({"task": "graph_copy", "source": verify_input})
    assert final["blueprint"]["outputs"] == {"result": held} and len(posts) == (0 if native else 3)
    rolled_back = act(active, "rollback", "rollback-copy", user_text="在隔離測具復回原版")
    assert rolled_back["phase"] == "rolled_back" and service.describe_workflow("graph_copy")["version"] == "1.0.0"
    record_property("baseline_model_calls", comparison["paired"]["baseline_model_calls"])
    record_property("candidate_model_calls", comparison["paired"]["candidate_model_calls"])
    record_property("baseline_input_tokens", sum(row["input_tokens"] for row in comparison["paired"]["baseline_runs"]))
    record_property("baseline_output_tokens", sum(row["output_tokens"] for row in comparison["paired"]["baseline_runs"]))


@pytest.mark.skipif(not os.environ.get("ROUTINEKEEL_TEST_OLLAMA_MODEL"), reason="local model integration opt-in")
def test_real_local_model_and_explicit_copy_are_checked_against_the_same_expected_output(
    tmp_path, desktop_test_catalog, monkeypatch, record_property,
):
    from flow_base.adapters import host_model
    from flow_base.blueprints.trial import matches

    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint = os.environ.get("ROUTINEKEEL_TEST_OLLAMA_ENDPOINT", "http://127.0.0.1:11434")
    model = os.environ["ROUTINEKEEL_TEST_OLLAMA_MODEL"]
    with urlopen(endpoint + "/api/tags", timeout=5) as response:
        digest = next(row["digest"] for row in json.load(response)["models"] if row["name"] == model)
    hosted = installed_model_loop(tmp_path / "hosted", desktop_test_catalog, endpoint, model=model, digest=digest)
    local = installed_model_loop(tmp_path / "deterministic", desktop_test_catalog, endpoint, deterministic=True)

    called = []
    generate = host_model._generate

    def observe(*args, **kwargs):
        called.append(1)
        return generate(*args, **kwargs)

    monkeypatch.setattr(host_model, "_generate", observe)
    sources = [RESULT, "必要引文 ALPHA317 / Straße"]
    hosted_run, baseline = execute_model_loop(hosted, {"rows": sources})
    calls = len(called)
    local_run, candidate = execute_model_loop(local, {"rows": sources})
    expected = {"answer": sources}
    assert matches(candidate, expected, None)
    assert baseline["answer"][0] == sources[0]
    assert calls == len(called) == len(sources)
    observations = hosted.inspect_efficiency(hosted_run)["graph"]["external_operations"]
    provider_rounds = [entry for operation in observations for entry in operation["local_model_rounds"]]
    assert len(observations) == len(provider_rounds) == 2
    assert not local.inspect_efficiency(local_run)["graph"]["external_operations"]
    record_property("baseline_matches_expected", matches(baseline, expected, None))
    record_property("candidate_matches_expected", True)
    record_property("matching_items", sum(matches(actual, wanted, None)
                                          for actual, wanted in zip(baseline["answer"], sources, strict=True)))
    record_property("baseline_model_calls", calls)
    record_property("candidate_model_calls", len(called) - calls)
    record_property("baseline_input_tokens", sum(row["units"]["input_total"] for row in provider_rounds))
    record_property("baseline_output_tokens", sum(row["units"]["output"] for row in provider_rounds))


@pytest.mark.skipif(not os.environ.get("ROUTINEKEEL_TEST_OLLAMA_MODEL"), reason="local model integration opt-in")
def test_real_local_model_calls_are_retained_when_progress_stops(tmp_path, desktop_test_catalog, monkeypatch, record_property):
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint = os.environ.get("ROUTINEKEEL_TEST_OLLAMA_ENDPOINT", "http://127.0.0.1:11434")
    model = os.environ["ROUTINEKEEL_TEST_OLLAMA_MODEL"]
    with urlopen(endpoint + "/api/tags", timeout=5) as response:
        digest = next(row["digest"] for row in json.load(response)["models"] if row["name"] == model)
    service = installed_model_loop(tmp_path / "workspace", desktop_test_catalog, endpoint, each=False,
                                   model=model, digest=digest, exact_result="unfinished",
                                   progress={"outputs": ["value"], "max_no_new_rounds": 2})
    run = start_model_loop(service, {"start": "unfinished"})
    view = run["blueprint"]
    while view["pending_tasks"]:
        view = asyncio.run(dispatch_host(service, view["session_id"], view["pending"]["id"]))
    assert view["nodes"]["loop"]["error"] == "NO_NEW_PROGRESS", view["nodes"]
    operations = service.inspect_efficiency(run["run_id"])["graph"]["external_operations"]
    rounds = [row for operation in operations for row in operation["local_model_rounds"]]
    assert len(operations) == len(rounds) == 2
    assert all(row["settlement_state"] == "final" and row["units"]["input_total"] > 0 for row in rounds)
    record_property("provider_requests", len(rounds))
    record_property("reported_input_tokens", sum(row["units"]["input_total"] for row in rounds))
    record_property("reported_output_tokens", sum(row["units"]["output"] for row in rounds))


@pytest.mark.skipif(not os.environ.get("ROUTINEKEEL_TEST_OLLAMA_MODEL"), reason="local model integration opt-in")
def test_real_local_model_candidate_audit_keeps_unconsumed_usage(tmp_path, desktop_test_catalog,
                                                           monkeypatch, record_property):
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint = os.environ.get("ROUTINEKEEL_TEST_OLLAMA_ENDPOINT", "http://127.0.0.1:11434")
    model = os.environ["ROUTINEKEEL_TEST_OLLAMA_MODEL"]
    with urlopen(endpoint + "/api/tags", timeout=5) as response:
        digest = next(row["digest"] for row in json.load(response)["models"] if row["name"] == model)
    service, view = new_job(tmp_path / "workspace", desktop_test_catalog, endpoint, RESULT,
                            model=model, digest=digest, repeated_model=True)
    run_id = view["run_id"]
    while view["pending_tasks"]:
        view = asyncio.run(dispatch_host(service, view["session_id"], view["pending"]["id"]))
    assert view["outputs"] == {"result": RESULT}
    report = service.inspect_efficiency(run_id)
    rule = next(item for item in report["assessment"]["findings"] if item["rule_id"] == "LLM-06")
    group, = rule["evidence"]["groups"]
    assert rule["verdict"] == "warning" and group["unconsumed_model_calls"] == 1
    receipts = report["graph"]["external_operations"]
    unconsumed, = [row for row in receipts if row["node_path"] == "repeated"]
    provider_round, = unconsumed["local_model_rounds"]
    assert len(receipts) == 2 and provider_round["settlement_state"] == "final"
    assert provider_round["units"]["input_total"] > 0
    record_property("provider_requests", len(receipts))
    record_property("unconsumed_model_calls", group["unconsumed_model_calls"])
    record_property("unconsumed_input_tokens", provider_round["units"]["input_total"])
    record_property("unconsumed_output_tokens", provider_round["units"]["output"])


@pytest.mark.parametrize("source,status", [
    (RESULT, "complete"), ("recover", "complete"), ("disconnect", "waiting"), ("invalid", "failed"),
])
def test_host_model_streams_into_installed_graph(tmp_path, desktop_test_catalog, monkeypatch, model_server, source, status):
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint, posts = model_server
    root = tmp_path / "workspace"
    service, view = new_job(root, desktop_test_catalog, endpoint, source)
    task, session_id = view["pending"], view["session_id"]
    assert task["scope"]["model_profile"]["digest"] == DIGEST and not posts
    events = []
    if source == "recover":
        def lose_completion(*_args):
            raise ConnectionError("screen closed before model completion")

        with monkeypatch.context() as interrupted:
            interrupted.setattr("flow_base.adapters.host_model._reconcile", lose_completion)
            with pytest.raises(ConnectionError, match="screen closed"):
                asyncio.run(dispatch_host(service, session_id, task["id"], on_delta=events.append))
        assert service.blueprint_task(session_id, "status")["code"] == "RECONCILE_REQUIRED"
        final = asyncio.run(dispatch_host(service, session_id, task["id"]))
    else:
        final = asyncio.run(dispatch_host(service, session_id, task["id"], on_delta=events.append))
    assert final["status"] == status
    assert [event["sequence"] for event in events] == [0, 1]
    receipt = read_observation(root, task["idempotency_key"], task["scope_hash"])
    if status == "complete":
        assert final["outputs"] == {"result": RESULT}
        assert json.loads("".join(event["text"] for event in events)) == final["outputs"]
        assert final["nodes"]["copy"]["usage"] == {"model_calls": 1, "cost_micro_usd": 0,
                                                  "prompt_tokens": 24, "completion_tokens": 9}
        assert receipt["stream"]["count"] == 2
    elif status == "failed":
        assert final["nodes"]["copy"]["error"] == "EXTERNAL_FAILED"
        assert receipt["usage"]["model_calls"] == 1 and not receipt["outputs"]
    else:
        assert final["code"] == "RECONCILE_REQUIRED" and receipt is None
    assert asyncio.run(dispatch_host(service, session_id, task["id"]))["status"] == status
    assert len(posts) == 1 and posts[0]["options"] == {"temperature": 0, "num_gpu": 0, "num_predict": 48}


def test_model_gpu_choice_is_bound_to_an_authorization_gate(tmp_path, desktop_test_catalog, monkeypatch, model_server):
    from flow_base.runtime import FlowError

    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint, posts = model_server
    service, view = new_job(tmp_path / "workspace", desktop_test_catalog, endpoint, RESULT, device="gpu")
    pending = view["pending"]
    assert pending["kind"] == "authorize_external" and pending["scope"]["model_profile"]["device"] == "gpu"
    with pytest.raises(FlowError, match="可領取"):
        asyncio.run(dispatch_host(service, view["session_id"], pending["id"]))
    assert posts == []


def test_model_digest_drift_blocks_before_claim(tmp_path, desktop_test_catalog, monkeypatch, model_server):
    from flow_base.runtime import FlowError

    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint, posts = model_server
    service, initial = new_job(tmp_path / "workspace", desktop_test_catalog, endpoint, RESULT, digest="2" * 64)
    with pytest.raises(FlowError, match="指紋"):
        asyncio.run(dispatch_host(service, initial["session_id"], initial["pending"]["id"]))
    assert posts == []
    assert service.blueprint_task(initial["session_id"], "status")["pending"]["claimed"] is False


def test_portable_model_qualification_is_bound_to_execution_profile(tmp_path):
    from flow_base.graph.portable import _catalog_adapters
    from routinekeel_contracts.graph import Task
    from test_capability_resolver import adapter, csv_node

    record = adapter("model-echo")
    record["resources"] = {"model_calls": 1, "cost_micro_usd": 0}
    record["model_profile"] = {"provider": "ollama", "model": MODEL, "digest": DIGEST, "max_output_tokens": 48}
    record["portable"]["model_version"] = DIGEST
    node = Task.model_validate(csv_node())
    first, _ = _catalog_adapters(node, tmp_path, {"model-echo": record})
    record["model_profile"]["max_output_tokens"] = 64
    changed, _ = _catalog_adapters(node, tmp_path, {"model-echo": record})
    assert first[0][2] != changed[0][2]
    record["portable"]["model_version"] = "2" * 64
    incompatible, rejected = _catalog_adapters(node, tmp_path, {"model-echo": record})
    assert not incompatible and rejected[0]["field"] == "model_version"


def approve_tool_mode(service, view, *, tool="text.upper"):
    task = view["pending"]
    assert task["kind"] == "authorize_external"
    assert task["scope"]["tool_registry"]["uppercase"]["binding"]["tool"] == tool
    return service.blueprint_task(view["session_id"], "authorize", {
        "task_id": task["id"], "revision": view["revision"], "scope_hash": task["scope_hash"],
        "payload_hash": task["payload_hash"], "user_text": "同意此隔離測試執行具名本機工具",
    })


def configure_model_mcp(tmp_path, catalog_file, monkeypatch, *, evidence=False):
    from flow_base.adapters.host_inventory import refresh_configured_inventory
    from test_host_mcp_dispatch import echo_configuration

    config, calls = echo_configuration(tmp_path, evidence=evidence)
    observed = refresh_configured_inventory(config, tmp_path / "mcp-observed.json")
    catalog = json.loads(catalog_file.read_bytes())
    catalog["tools"].update(observed["tools"])
    catalog["tools"]["peer.echo"]["portable_qualification"] = {"observation": "fixture"}
    catalog_file.write_text(json.dumps(catalog), encoding="utf-8")
    monkeypatch.setenv("ROUTINEKEEL_HOST_SOURCES", str(config))
    return calls


def enter_model_after_mcp(service, view):
    task = view["pending"]
    assert task["scope"]["provider_tool"] == "echo" and task["inputs"] == {"source": "before-model"}
    view = asyncio.run(dispatch_host(service, view["session_id"], task["id"]))
    return approve_tool_mode(service, view, tool="peer.echo")


def protected_tool_mode(compacted):
    context = {"max_request_bytes": 32_768}
    if compacted:
        context.update(required_output_fields={"uppercase": ["citation", "exception", "terminal_status"]},
                       diagnostic_fields={"uppercase": ["diagnostic"]})
    return {"tools": {"uppercase": "local_upper"}, "max_rounds": 2, "max_tool_calls": 1, "context": context}


@pytest.mark.parametrize("mode", ["full", "protected", "terminal-error"])
def test_tool_compaction_preserves_evidence_and_terminal_outcomes(
    tmp_path, desktop_test_catalog, monkeypatch, model_server, mode,
):
    from flow_base.graph.external import receipt_path
    from test_host_mcp_dispatch import EVIDENCE_FIELDS

    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    calls = configure_model_mcp(tmp_path, desktop_test_catalog, monkeypatch, evidence=True)
    endpoint, posts = model_server
    source = "protected-error" if mode == "terminal-error" else "protected-tool"
    root = tmp_path / "workspace"
    service, view = new_job(root, desktop_test_catalog, endpoint, source, tool_provider="peer.echo",
                            tool_mode=protected_tool_mode(mode != "full"), tool_outputs=EVIDENCE_FIELDS)
    run_id = view["run_id"]
    view = enter_model_after_mcp(service, view)
    task = view["pending"]
    expected_fields = task["scope"]["model_profile"]["tool_mode"]["context"]
    final = asyncio.run(dispatch_host(service, view["session_id"], task["id"]))
    receipt = read_observation(root, task["idempotency_key"], task["scope_hash"])
    journal = receipt_path(root, task["idempotency_key"]).with_suffix(".tool-rounds.json")
    entry, = json.loads(journal.read_bytes())["tool_requests"].values()
    assert calls.read_text(encoding="utf-8").splitlines() == [
        "before-model", "error" if mode == "terminal-error" else "evidence-fixture",
    ]
    if mode == "terminal-error":
        assert final["status"] == "failed" and len(posts) == 1
        assert receipt["usage"]["model_calls"] == 1 and receipt["outcome"] == "failed"
        assert entry["outcome"] == "failed" and entry["provider_receipt"]
        return
    assert final["outputs"] == {"result": "ALPHA317/C42/review_required"}
    assert len(posts) == receipt["usage"]["model_calls"] == 2
    assert all(entry["outputs"][field] == value for field, value in EVIDENCE_FIELDS.items())
    reply, = [message for message in posts[-1]["messages"] if message["role"] == "tool"]
    shown = json.loads(reply["content"])
    assert all(shown[field] == EVIDENCE_FIELDS[field] for field in ("citation", "exception", "terminal_status"))
    checks = {row["rule_id"]: row for row in service.inspect_efficiency(run_id)["assessment"]["findings"]}
    if mode == "protected":
        assert "diagnostic" not in shown and "LOCAL-TRACE" not in json.dumps(posts)
        assert expected_fields["required_output_fields"]["uppercase"] == ["citation", "exception", "terminal_status"]
        detail, = checks["CTX-09"]["evidence"]["protected_tool_replies"]
        assert detail["required_fields"] == detail["retained_fields"] == 3
        assert detail["diagnostic_bytes_omitted"] > 5000
        assert checks["CTX-08"]["verdict"] == checks["CTX-09"]["verdict"] == "pass"
    else:
        assert shown["diagnostic"] == EVIDENCE_FIELDS["diagnostic"]
        assert expected_fields == {"max_request_bytes": 32_768, "output_fields": {}, "reuse_identical_results": False}
        assert checks["CTX-08"]["verdict"] == checks["CTX-09"]["verdict"] == "needs_evidence"


@pytest.mark.parametrize("source,allowance,status", [
    ("tool-two", 2, "complete"), ("tool-limit", 1, "failed"),
    ("tool-unsafe", 2, "failed"), ("tool-cutoff", 2, "waiting"),
    ("tool-cutoff-late", 2, "waiting"),
])
def test_host_model_tool_round_budget_and_approval(tmp_path, desktop_test_catalog, monkeypatch,
                                                   model_server, source, allowance, status):
    from flow_base.graph.external import receipt_path
    from flow_base.runtime import FlowError, read_json

    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint, posts = model_server
    root = tmp_path / "workspace"
    service, view = new_job(root, desktop_test_catalog, endpoint, source, tool_mode={
        "tools": {"uppercase": "local_upper"}, "max_rounds": 2, "max_tool_calls": allowance,
    })
    with pytest.raises(FlowError, match="可領取"):
        asyncio.run(dispatch_host(service, view["session_id"], view["pending"]["id"]))
    assert not posts
    view = approve_tool_mode(service, view)
    task, session_id = view["pending"], view["session_id"]
    result = asyncio.run(dispatch_host(service, session_id, task["id"]))
    assert result["status"] == status
    operation = receipt_path(root, task["idempotency_key"])
    journal = read_json(operation.with_suffix(".tool-rounds.json"))
    assert journal["scope_hash"] == task["scope_hash"]
    if status == "complete":
        assert len(posts) == 2 and result["outputs"] == {"result": "READY/NEXT"}
        assert result["nodes"]["copy"]["usage"]["tool_calls"] == 2
        assert result["nodes"]["copy"]["usage"]["model_calls"] == 2
        calls = [message for message in posts[1]["messages"] if message["role"] == "tool"]
        assert [call["tool_call_id"] for call in calls] == ["call_first", "call_second"]
        assert [entry["outcome"] for entry in journal["tool_requests"].values()] == ["succeeded"] * 2
    elif source == "tool-cutoff-late":
        assert len(posts) == 2 and result["code"] == "RECONCILE_REQUIRED" and not operation.exists()
        assert len(journal["tool_requests"]) == 1
        assert journal["tool_requests"]["call_first"]["outputs"] == {"result": "READY"}
        assert [entry["outcome"] for entry in journal["model_requests"]] == ["observed", "unknown"]
    else:
        assert len(posts) == 1 and not journal["tool_requests"]
        if status == "waiting":
            assert result["code"] == "RECONCILE_REQUIRED" and not operation.exists()
            request, = journal["model_requests"]
            assert request["outcome"] == "unknown" and "usage" not in request
            assert request["context"]["request_bytes"] > 0
        else:
            assert result["nodes"]["copy"]["error"] == "EXTERNAL_FAILED" and journal["rejection"]
    assert asyncio.run(dispatch_host(service, session_id, task["id"]))["status"] == status
    assert len(posts) == (2 if status == "complete" or source == "tool-cutoff-late" else 1)


@pytest.mark.parametrize("reuse", [None, True], ids=["legacy", "reuse-pure-call"])
def test_installed_model_duplicate_tools_keep_replies_and_expose_physical_calls(
    tmp_path, desktop_test_catalog, monkeypatch, model_server, reuse,
):
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint, posts = model_server
    mode = {"tools": {"uppercase": "local_upper"}, "max_rounds": 2, "max_tool_calls": 2}
    if reuse is not None:
        mode["reuse_verified_pure_calls"] = reuse
    service, view = new_job(tmp_path / "workspace", desktop_test_catalog, endpoint, "tool-duplicate", tool_mode=mode)
    run_id = view["run_id"]
    view = approve_tool_mode(service, view)
    result = asyncio.run(dispatch_host(service, view["session_id"], view["pending"]["id"]))
    assert result["status"] == "complete" and result["outputs"] == {"result": "READY/READY"}
    assert result["nodes"]["copy"]["usage"]["tool_calls"] == 2
    assert [row["tool_call_id"] for row in posts[1]["messages"] if row["role"] == "tool"] == ["call_first", "call_second"]
    report = service.inspect_efficiency(run_id)
    operation, = report["graph"]["external_operations"]
    assert len(operation["tool_submissions"]) == (1 if reuse else 2)
    assert len(operation.get("tool_reuses", [])) == (1 if reuse else 0)
    finding = next(row for row in report["assessment"]["findings"] if row["rule_id"] == "TOOL-07")
    assert finding["verdict"] == ("pass" if reuse else "warning")


def test_same_round_tools_match_serial_outputs_with_one_fewer_model_call(
    tmp_path, desktop_test_catalog, monkeypatch, model_server, record_property,
):
    from time import perf_counter_ns

    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint, posts = model_server
    timings = {}
    for source, expected_rounds in (("tool-serial-independent", [1, 2]), ("tool-two", [1, 1])):
        rounds = max(expected_rounds) + 1
        mode = {"tools": {"uppercase": "local_upper"}, "max_rounds": rounds, "max_tool_calls": 2}
        service, view = new_job(tmp_path / source, desktop_test_catalog, endpoint, source, tool_mode=mode)
        run_id = view["run_id"]
        view = approve_tool_mode(service, view)
        start_calls = len(posts)
        started = perf_counter_ns()
        result = asyncio.run(dispatch_host(service, view["session_id"], view["pending"]["id"]))
        timings[source] = (perf_counter_ns() - started) / 1_000_000
        assert result["outputs"] == {"result": "READY/NEXT"}
        assert len(posts) - start_calls == rounds
        observed, = service.inspect_efficiency(run_id)["graph"]["external_operations"]
        assert len(observed["local_model_rounds"]) == rounds
        assert [tool["dispatch_window"]["round"] for tool in observed["tool_submissions"]] == expected_rounds
        assert all(tool["provider"]["provider_requests"] == 0 for tool in observed["tool_submissions"])
    record_property("dispatch_elapsed_ms", json.dumps(timings, sort_keys=True))


@pytest.mark.parametrize("source,status", [("mcp-ready", "complete"), ("mcp-cutoff", "waiting")])
def test_model_tool_round_uses_locked_mcp_and_preserves_unknown_receipt(
    tmp_path, desktop_test_catalog, monkeypatch, model_server, source, status,
):
    from flow_base.graph.external import receipt_path
    from flow_base.runtime import read_json

    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    calls = configure_model_mcp(tmp_path, desktop_test_catalog, monkeypatch)
    endpoint, posts = model_server
    root = tmp_path / "workspace"
    service, view = new_job(root, desktop_test_catalog, endpoint, source, tool_provider="peer.echo",
                            tool_mode={"tools": {"uppercase": "local_upper"}, "max_rounds": 2, "max_tool_calls": 1})
    assert not calls.exists() and not posts
    view = enter_model_after_mcp(service, view)
    task, session_id = view["pending"], view["session_id"]
    final = asyncio.run(dispatch_host(service, session_id, task["id"]))
    assert final["status"] == status
    operation = receipt_path(root, task["idempotency_key"])
    journal = read_json(operation.with_suffix(".tool-rounds.json"))
    entry = journal["tool_requests"]["call_first"]
    assert entry["operation_key"] != task["idempotency_key"]
    assert asyncio.run(dispatch_host(service, session_id, task["id"]))["status"] == status
    if status == "complete":
        assert final["outputs"] == {"result": "READY"}
        assert len(posts) == 2 and entry["provider_receipt"] and entry["outcome"] == "succeeded"
        assert calls.read_text(encoding="utf-8").splitlines() == ["before-model", "ready"]
    else:
        assert final["code"] == "RECONCILE_REQUIRED" and not operation.exists()
        assert len(posts) == 1 and entry["outcome"] == "unknown" and entry["error"] == "TOOL_RESULT_UNKNOWN"
        assert calls.read_text(encoding="utf-8").splitlines() == ["before-model", "disconnect"]


@pytest.mark.parametrize("projected", [False, True])
def test_dependent_tool_round_uses_the_previous_result(tmp_path, desktop_test_catalog, monkeypatch, model_server, projected):
    from flow_base.graph.external import receipt_path
    from flow_base.runtime import read_json

    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint, posts = model_server
    root = tmp_path / "workspace"
    mode = {
        "tools": {"uppercase": "local_upper"}, "max_rounds": 3, "max_tool_calls": 2,
    }
    if projected:
        mode["context"] = {"max_request_bytes": 8_192, "output_fields": {"uppercase": ["result"]}}
    service, view = new_job(root, desktop_test_catalog, endpoint, "tool-dependency", tool_mode=mode)
    run_id = view["run_id"]
    view = approve_tool_mode(service, view)
    task = view["pending"]
    final = asyncio.run(dispatch_host(service, view["session_id"], task["id"]))
    assert final["outputs"] == {"result": "READY/READY-NEXT"}
    operation = receipt_path(root, task["idempotency_key"])
    journal = read_json(operation.with_suffix(".tool-rounds.json"))
    assert journal["tool_requests"]["call_second"]["arguments"] == {"source": "READY-next"}
    assert final["nodes"]["copy"]["usage"]["model_calls"] == len(posts) == 3
    prefix = [post["messages"][0]["content"] for post in posts]
    assert (len(set(prefix)) == 1) == projected
    rounds = journal["model_requests"]
    assert [row["context"]["tool_replies"] for row in rounds] == [0, 1, 2]
    assert [row["context"]["retained_tool_replies"] for row in rounds] == [0, 0, 1]
    assert "first_delta_ms" not in rounds[0]["context"]
    assert rounds[-1]["context"]["first_delta_ms"] >= 0
    report = service.inspect_efficiency(run_id)
    rules = {finding["rule_id"]: finding for finding in report["assessment"]["findings"]}
    assert rules["CTX-01"]["verdict"] == "warning"
    assert rules["CTX-05"]["verdict"] == ("needs_evidence" if projected else "warning")


@pytest.mark.parametrize("source,sends,outcome", [
    ("繁體中文。 " * 300, 0, "not_executed"),
    ("context-large-tool", 1, "failed"),
], ids=["initial-payload", "tool-followup"])
def test_context_byte_ceiling_preserves_unsent_and_already_observed_requests(
    tmp_path, desktop_test_catalog, monkeypatch, model_server, source, sends, outcome,
):
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint, posts = model_server
    root = tmp_path / "workspace"
    service, view = new_job(root, desktop_test_catalog, endpoint, source, tool_mode={
        "tools": {"uppercase": "local_upper"}, "max_rounds": 3, "max_tool_calls": 2,
        "context": {"max_request_bytes": 1_500, "output_fields": {"uppercase": ["result"]}},
    })
    run_id = view["run_id"]
    view = approve_tool_mode(service, view)
    task = view["pending"]
    final = asyncio.run(dispatch_host(service, view["session_id"], task["id"]))
    assert final["status"] == "failed"
    assert len(posts) == sends
    receipt = read_observation(root, task["idempotency_key"], task["scope_hash"])
    assert receipt["outcome"] == outcome
    if sends:
        assert receipt["usage"]["model_calls"] == sends
        assert receipt["efficiency_usage"]["tool_submissions"][0]["outcome"] == "succeeded"
    else:
        assert "usage" not in receipt and receipt["efficiency_usage"]["local_model_rounds"] == []
    report = service.inspect_efficiency(run_id)
    rule = next(row for row in report["assessment"]["findings"] if row["rule_id"] == "CTX-10")
    assert rule["verdict"] == "blocked"
    refusal, = rule["evidence"]["byte_limit_refusals"]
    assert refusal["request_bytes"] > refusal["limit_bytes"] == 1_500


@pytest.mark.parametrize("source,sends,outcome,context_verdict,output_verdict", [
    ("必要引文 ALPHA317 and BETA419", 1, "succeeded", "pass", "pass"),
    ("", 1, "succeeded", "pass", "pass"),
    ("繁中 / code('é') / " * 300, 0, "not_executed", "blocked", "needs_evidence"),
    ("provider-window", 1, "failed", "blocked", "needs_evidence"),
    ("output-truncated", 1, "failed", "pass", "warning"),
], ids=["required-citations", "empty-string-is-data", "input-refusal", "reported-shortfall", "output-length"])
def test_bound_context_reserves_output_and_retains_native_terminal_evidence(
    tmp_path, desktop_test_catalog, monkeypatch, model_server, source, sends, outcome, context_verdict, output_verdict,
):
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint, posts = model_server
    root = tmp_path / "workspace"
    budget = {"context_tokens": 1024, "template_reserve_tokens": 64, "ollama_version": "0.40.18"}
    service, view = new_job(root, desktop_test_catalog, endpoint, source, context_budget=budget)
    task = view["pending"]
    final = asyncio.run(dispatch_host(service, view["session_id"], task["id"]))
    receipt = read_observation(root, task["idempotency_key"], task["scope_hash"])
    assert len(posts) == sends and receipt["outcome"] == outcome
    report = service.inspect_efficiency(view["run_id"])
    rules = {row["rule_id"]: row for row in report["assessment"]["findings"]}
    assert rules["CTX-10"]["verdict"] == context_verdict
    assert rules["LLM-04"]["verdict"] == output_verdict
    assert rules["CTX-07"]["verdict"] == output_verdict
    if not sends:
        refusal, = rules["CTX-10"]["evidence"]["token_budget_refusals"]
        assert refusal["input_estimate_tokens"] + refusal["output_reserve_tokens"] > 1024
        assert "usage" not in receipt
        return

    sent, = posts
    assert sent["truncate"] is False and sent["shift"] is False
    assert sent["options"]["num_ctx"] == 1024 and sent["options"]["num_predict"] == 48
    assert receipt["usage"]["model_calls"] == 1 and receipt["usage"]["completion_tokens"] == 9
    if outcome == "succeeded":
        assert final["outputs"] == {"result": source}
        actual, = rules["CTX-10"]["evidence"]["token_estimates"]
        assert actual["reported_input_tokens"] == 24 < actual["estimated_input_tokens"]
        assert receipt["efficiency_usage"]["usable_result_ms"] >= 0
    else:
        assert "stream" not in receipt and final["status"] == "failed"


def test_token_ceiling_after_tools_keeps_prior_usage_and_never_sends_followup(
    tmp_path, desktop_test_catalog, monkeypatch, model_server,
):
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint, posts = model_server
    root = tmp_path / "workspace"
    service, view = new_job(root, desktop_test_catalog, endpoint, "context-large-tool", tool_mode={
        "tools": {"uppercase": "local_upper"}, "max_rounds": 3, "max_tool_calls": 2,
        "context": {"max_request_bytes": 100_000, "output_fields": {"uppercase": ["result"]}},
    }, context_budget={"context_tokens": 4096, "template_reserve_tokens": 64, "ollama_version": "0.40.18"})
    view = approve_tool_mode(service, view)
    task = view["pending"]
    assert asyncio.run(dispatch_host(service, view["session_id"], task["id"]))["status"] == "failed"
    assert len(posts) == 1
    receipt = read_observation(root, task["idempotency_key"], task["scope_hash"])
    assert receipt["outcome"] == "failed" and receipt["usage"]["model_calls"] == 1
    assert receipt["efficiency_usage"]["tool_submissions"][0]["outcome"] == "succeeded"
    assert receipt["efficiency_usage"]["token_budget_refusal"]["context_tokens"] == 4096
    assert "context_limit" not in receipt["efficiency_usage"]


def test_context_policy_requires_same_provider_version_before_claim(tmp_path, desktop_test_catalog, model_server):
    from flow_base.runtime import FlowError

    endpoint, posts = model_server
    root = tmp_path / "workspace"
    service, view = new_job(root, desktop_test_catalog, endpoint, RESULT, context_budget={
        "context_tokens": 1024, "template_reserve_tokens": 64, "ollama_version": "0.40.17",
    })
    task = view["pending"]
    with pytest.raises(FlowError, match="上下文預算的綁定不同"):
        asyncio.run(dispatch_host(service, view["session_id"], task["id"]))
    assert not posts and read_observation(root, task["idempotency_key"], task["scope_hash"]) is None


@pytest.mark.parametrize(("field", "changed"), [
    ("output_fields", {}),
    ("required_output_fields", {"uppercase": ["result"]}),
], ids=["projected-fields", "required-fields"])
def test_changed_projection_requires_new_scope_before_sending(
    tmp_path, desktop_test_catalog, monkeypatch, model_server, field, changed,
):
    from flow_base.runtime import FlowError

    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint, posts = model_server
    root = tmp_path / "workspace"
    service, view = new_job(root, desktop_test_catalog, endpoint, RESULT, tool_mode={
        "tools": {"uppercase": "local_upper"}, "max_rounds": 2, "max_tool_calls": 1,
        "context": {"max_request_bytes": 4_096, "output_fields": {"uppercase": ["result"]}},
    })
    view = approve_tool_mode(service, view)
    catalog = json.loads(desktop_test_catalog.read_text(encoding="utf-8"))
    catalog["tools"]["model-echo"]["model_profile"]["tool_mode"]["context"][field] = changed
    desktop_test_catalog.write_text(json.dumps(catalog), encoding="utf-8")
    with pytest.raises(FlowError, match="模型設定已變更"):
        asyncio.run(dispatch_host(service, view["session_id"], view["pending"]["id"]))
    assert not posts


@pytest.mark.parametrize(("source", "envelope", "expected"), [
    ("fenced", None, "failed"),
    ("fenced", "json_fence", "complete"),
    ("fenced-invalid", "json_fence", "failed"),
])
def test_fence_repair_requires_bound_mode_and_a_valid_payload(
    tmp_path, desktop_test_catalog, monkeypatch, model_server, source, envelope, expected,
):
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint, posts = model_server
    root = tmp_path / "workspace"
    service, view = new_job(root, desktop_test_catalog, endpoint, source, response_envelope=envelope)
    task = view["pending"]
    final = asyncio.run(dispatch_host(service, view["session_id"], task["id"]))
    assert len(posts) == 1 and final["status"] == expected
    receipt = read_observation(root, task["idempotency_key"], task["scope_hash"])
    assert receipt["usage"]["model_calls"] == 1
    if expected == "complete":
        assert final["outputs"] == {"result": RESULT}
        assert receipt["efficiency_usage"]["response_repair"] == "json_fence"
        assert receipt["efficiency_usage"]["usable_result_ms"] >= 0
    else:
        assert "response_repair" not in receipt["efficiency_usage"]


@pytest.mark.skipif(not os.environ.get("ROUTINEKEEL_TEST_OLLAMA_MODEL"), reason="local model integration opt-in")
def test_cli_streams_from_real_local_ollama(tmp_path, desktop_test_catalog, monkeypatch):
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    model = os.environ["ROUTINEKEEL_TEST_OLLAMA_MODEL"]
    endpoint = os.environ.get("ROUTINEKEEL_TEST_OLLAMA_ENDPOINT", "http://127.0.0.1:11434")
    with urlopen(endpoint + "/api/tags", timeout=5) as response:
        digest = next(row["digest"] for row in json.load(response)["models"] if row["name"] == model)
    root = tmp_path / "workspace"
    _, view = new_job(root, desktop_test_catalog, endpoint, RESULT, model=model, digest=digest)
    task = view["pending"]
    process = subprocess.run([sys.executable, "-m", "flow_base", "--workspace", str(root),
                              "host-dispatch", view["session_id"], task["id"], "--stream"],
                             encoding="utf-8", capture_output=True, timeout=145, check=False)
    assert process.returncode == 0, process.stdout + process.stderr
    final = json.loads(process.stdout)["result"]
    events = [json.loads(line) for line in process.stderr.splitlines() if line.startswith('{"type": "delta"')]
    assert len(events) > 1 and json.loads("".join(event["text"] for event in events)) == {"result": RESULT}
    assert final["outputs"] == {"result": RESULT} and final["run_id"]
    receipt = read_observation(root, task["idempotency_key"], task["scope_hash"])
    assert receipt["usage"]["model_calls"] == 1 and receipt["usage"]["completion_tokens"] > 0
    assert receipt["usage"]["prompt_tokens"] > 0 and receipt["stream"]["count"] == len(events)


@pytest.mark.parametrize("tool_provider", ["text.upper", "peer.echo"])
@pytest.mark.parametrize("projected", [False, True])
@pytest.mark.skipif(not os.environ.get("ROUTINEKEEL_TEST_OLLAMA_MODEL"), reason="local model integration opt-in")
def test_cli_roundtrip_from_real_local_ollama(tmp_path, desktop_test_catalog, monkeypatch, tool_provider, projected):
    from flow_base.graph.external import receipt_path
    from flow_base.runtime import read_json

    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    model = os.environ["ROUTINEKEEL_TEST_OLLAMA_MODEL"]
    endpoint = os.environ.get("ROUTINEKEEL_TEST_OLLAMA_ENDPOINT", "http://127.0.0.1:11434")
    with urlopen(endpoint + "/api/tags", timeout=5) as response:
        digest = next(row["digest"] for row in json.load(response)["models"] if row["name"] == model)
    calls = configure_model_mcp(tmp_path, desktop_test_catalog, monkeypatch) if tool_provider == "peer.echo" else None
    root = tmp_path / "workspace"
    mode = {
        "tools": {"uppercase": "local_upper"}, "max_rounds": 2, "max_tool_calls": 1,
    }
    if projected:
        mode["context"] = {"max_request_bytes": 8_192, "output_fields": {"uppercase": ["result"]},
                           "reuse_identical_results": True}
    service, view = new_job(root, desktop_test_catalog, endpoint, RESULT, model=model, digest=digest,
                            tool_provider=tool_provider, tool_mode=mode)
    view = enter_model_after_mcp(service, view) if calls else approve_tool_mode(service, view)
    task = view["pending"]
    process = subprocess.run([sys.executable, "-m", "flow_base", "--workspace", str(root),
                              "host-dispatch", view["session_id"], task["id"], "--stream"],
                             encoding="utf-8", capture_output=True, timeout=200, check=False)
    assert process.returncode == 0, process.stdout + process.stderr
    final = json.loads(process.stdout)["result"]
    assert final.get("outputs") == {"result": RESULT.upper()}, (final.get("status"), process.stderr)
    operation = receipt_path(root, task["idempotency_key"])
    journal = read_json(operation.with_suffix(".tool-rounds.json"))
    receipt = read_observation(root, task["idempotency_key"], task["scope_hash"])
    assert receipt["usage"]["model_calls"] == 2 and receipt["usage"]["tool_calls"] == 1
    tool = next(iter(journal["tool_requests"].values()))
    assert tool["name"] == "uppercase" and tool["outputs"] == final["outputs"]
    if calls:
        assert tool["provider_receipt"] and calls.read_text(encoding="utf-8").splitlines() == ["before-model", RESULT]


@pytest.mark.skipif(not os.environ.get("ROUTINEKEEL_TEST_OLLAMA_MODEL"), reason="local model integration opt-in")
@pytest.mark.parametrize("reuse", [False, True])
def test_real_local_model_uses_a_repeated_result_reference(tmp_path, desktop_test_catalog, monkeypatch, reuse,
                                                          record_property):
    from flow_base.graph.external import receipt_path
    from flow_base.runtime import read_json
    from routinekeel_contracts.domain_assets import canonical_json
    from test_host_mcp_dispatch import REFERENCE_TEXT

    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    model = os.environ["ROUTINEKEEL_TEST_OLLAMA_MODEL"]
    endpoint = os.environ.get("ROUTINEKEEL_TEST_OLLAMA_ENDPOINT", "http://127.0.0.1:11434")
    with urlopen(endpoint + "/api/tags", timeout=5) as response:
        digest = next(row["digest"] for row in json.load(response)["models"] if row["name"] == model)
    calls = configure_model_mcp(tmp_path, desktop_test_catalog, monkeypatch)
    sample = "reference-fixture"
    root = tmp_path / "workspace"
    service, view = new_job(root, desktop_test_catalog, endpoint, sample, model=model, digest=digest,
                            max_output_tokens=256, tool_provider="peer.echo", tool_mode={
        "tools": {"uppercase": "local_upper"}, "max_rounds": 3, "max_tool_calls": 2,
        "context": {"max_request_bytes": 8_192, "output_fields": {"uppercase": ["result"]},
                    "reuse_identical_results": reuse},
    }, instructions=(
        "For this check call uppercase exactly twice with the exact same inputs.source string. "
        "After both tool replies, compare the two tool values. If they are identical return "
        '{"result":"same"}, otherwise return {"result":"different"}.'
    ))
    view = enter_model_after_mcp(service, view)
    task = view["pending"]
    result = asyncio.run(dispatch_host(service, view["session_id"], task["id"]))
    path = receipt_path(root, task["idempotency_key"]).with_suffix(".tool-rounds.json")
    journal = read_json(path)
    rounds = [(row["outcome"], row.get("usage")) for row in journal["model_requests"]]
    assert result.get("outputs") == {"result": "same"}, (
        result["status"], result["nodes"]["copy"].get("error"), rounds, list(journal["tool_requests"]),
    )
    first, second = journal["tool_requests"].values()
    expected = {"result": REFERENCE_TEXT}
    assert first["outputs"] == second["outputs"] == expected
    assert calls.read_text(encoding="utf-8").splitlines() == ["before-model", sample, sample]
    content_bytes = journal["model_requests"][-1]["context"]["tool_content_utf8_bytes"]
    if reuse:
        assert content_bytes < 2 * len(canonical_json({"value": expected}))
    else:
        assert content_bytes == 2 * len(canonical_json(expected))
    record_property("tool_content_utf8_bytes", content_bytes)
    record_property("model_calls", len(rounds))
    record_property("max_output_tokens", 256)


@pytest.mark.skipif(not os.environ.get("ROUTINEKEEL_TEST_OLLAMA_MODEL"), reason="local model integration opt-in")
@pytest.mark.parametrize("mode", ["baseline", "bounded", "truncated"])
def test_real_local_context_preserves_required_citations_and_counts_tokens(
    tmp_path, desktop_test_catalog, monkeypatch, record_property, mode,
):
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    endpoint = os.environ.get("ROUTINEKEEL_TEST_OLLAMA_ENDPOINT", "http://127.0.0.1:11434")
    model = os.environ["ROUTINEKEEL_TEST_OLLAMA_MODEL"]
    with urlopen(endpoint + "/api/tags", timeout=5) as response:
        digest = next(row["digest"] for row in json.load(response)["models"] if row["name"] == model)
    with urlopen(endpoint + "/api/version", timeout=5) as response:
        version = json.load(response)["version"]
    budget = {"context_tokens": 4096, "template_reserve_tokens": 256, "ollama_version": version}
    source = "A: ALPHA317\n" + "資料／background: parse('é'); 欄位不屬於引用。\n" * 22 + "B: BETA419"
    instructions = ("Read the exact codes in lines beginning A: and B: from inputs.source. Retain both source IDs. "
                    "Join them in A then B order with / and no spaces. Return that exact value as result.")
    root = tmp_path / "workspace"
    service, view = new_job(root, desktop_test_catalog, endpoint, source, model=model, digest=digest,
                            max_output_tokens=6 if mode == "truncated" else 128, instructions=instructions,
                            context_budget=None if mode == "baseline" else budget)
    task = view["pending"]
    final = asyncio.run(dispatch_host(service, view["session_id"], task["id"]))
    receipt = read_observation(root, task["idempotency_key"], task["scope_hash"])
    measured, = receipt["efficiency_usage"]["local_model_rounds"]
    record_property("reported_input_tokens", measured["units"]["input_total"])
    record_property("reported_output_tokens", receipt["usage"]["completion_tokens"])
    record_property("stop_reason", measured["finish"]["reason"])
    if mode != "baseline":
        estimate = measured["context"]["token_budget"]
        assert measured["units"]["input_total"] <= estimate["input_estimate_tokens"]
        assert estimate["input_estimate_tokens"] + estimate["output_reserve_tokens"] <= 4096
        record_property("estimated_input_tokens", estimate["input_estimate_tokens"])
    if mode == "truncated":
        assert measured["finish"]["reason"] == "length"
        assert final["status"] == "failed" and "stream" not in receipt
    else:
        assert final["outputs"] == {"result": "ALPHA317/BETA419"}
        assert measured["finish"]["reason"] == "stop"


@pytest.mark.skipif(not os.environ.get("ROUTINEKEEL_TEST_OLLAMA_MODEL"), reason="local model integration opt-in")
@pytest.mark.parametrize("compacted", [False, True], ids=["full", "protected"])
def test_real_local_followup_uses_the_required_tool_evidence_after_compaction(
    tmp_path, desktop_test_catalog, monkeypatch, record_property, compacted,
):
    from flow_base.adapters import host_model
    from test_host_mcp_dispatch import EVIDENCE_FIELDS

    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    calls = configure_model_mcp(tmp_path, desktop_test_catalog, monkeypatch, evidence=True)
    endpoint = os.environ.get("ROUTINEKEEL_TEST_OLLAMA_ENDPOINT", "http://127.0.0.1:11434")
    model = os.environ["ROUTINEKEEL_TEST_OLLAMA_MODEL"]
    with urlopen(endpoint + "/api/tags", timeout=5) as response:
        digest = next(row["digest"] for row in json.load(response)["models"] if row["name"] == model)
    instructions = (
        "Call the tool uppercase exactly once with source='evidence-fixture' and wait for its result. "
        "After receiving the tool result, join its citation, the code after 例外 in exception, and terminal_status "
        "with a slash and no spaces. Copy underscores exactly. Return the joined string as result."
    )
    workspace = tmp_path / "workspace"
    service, view = new_job(workspace, desktop_test_catalog, endpoint, "evidence-fixture", model=model, digest=digest,
                            instructions=instructions, max_output_tokens=192, tool_provider="peer.echo",
                            tool_mode=protected_tool_mode(compacted), tool_outputs=EVIDENCE_FIELDS)
    view = enter_model_after_mcp(service, view)
    task = view["pending"]
    warmup = Request(endpoint + "/api/generate", data=json.dumps({
        "model": model, "prompt": "", "options": {"num_gpu": 0}, "keep_alive": "30s",
    }).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(warmup, timeout=90) as response:
        assert json.load(response)["done_reason"] == "load"
    generate = host_model._generate
    native_calls = []

    def use_recorded_proposal(service, session_id, task_id, view, request, *args, **kwargs):
        if "tools" in json.loads(request.data):
            call = {"id": "required-evidence", "type": "function", "function": {
                "name": "uppercase", "arguments": {"source": "evidence-fixture"},
            }}
            end = {"done_reason": "stop", "prompt_eval_count": 0, "eval_count": 0}
            return "", end, view, kwargs["count"], [call]
        native_calls.append(1)
        return generate(service, session_id, task_id, view, request, *args, **kwargs)

    monkeypatch.setattr(host_model, "_generate", use_recorded_proposal)
    final = asyncio.run(dispatch_host(service, view["session_id"], task["id"]))
    result = final["outputs"]["result"]
    citation, first_separator, remainder = result.partition("/")
    exception, last_separator, status = remainder.rpartition("/")
    assert first_separator and last_separator
    assert citation == EVIDENCE_FIELDS["citation"] and status == EVIDENCE_FIELDS["terminal_status"]
    assert exception in {"C42", EVIDENCE_FIELDS["exception"]}
    receipt = read_observation(workspace, task["idempotency_key"], task["scope_hash"])
    rounds = receipt["efficiency_usage"]["local_model_rounds"]
    assert len(rounds) == 2 and len(native_calls) == 1
    assert calls.read_text(encoding="utf-8").splitlines() == ["before-model", "evidence-fixture"]
    second = rounds[-1]
    if compacted:
        assert second["context"]["tool_projection"]["retained_fields"] == 3
    else:
        assert "tool_projection" not in second["context"]
    record_property("fixture_proposals", len(rounds) - len(native_calls))
    record_property("native_followup_calls", len(native_calls))
    record_property("tool_content_bytes", second["context"]["tool_content_utf8_bytes"])
    record_property("followup_input_tokens", second["units"]["input_total"])
    record_property("output_value", result)
    record_property("code_only_format_passed", exception == "C42")
