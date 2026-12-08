import asyncio
import json
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import perf_counter_ns

import pytest
from flow_base.adapters.host_dispatch import dispatch_mcp
from flow_base.core.service import WorkflowService
from flow_base.runtime import FlowError
from test_graph_builder import data_graph, import_graph

REFERENCE_TEXT = " ".join(f"EVIDENCE-{index:02d}" for index in range(24))
EVIDENCE_FIELDS = {
    "citation": "ALPHA317",
    "exception": "例外 C42 / release requires human approval",
    "terminal_status": "review_required",
    "diagnostic": "LOCAL-TRACE heartbeat waiting on verifier. " * 120,
}

SERVER = '''
import json, sys
from pathlib import Path

journal = Path(sys.argv[1])
advertised = sys.argv[2] == "advertise"
paid = sys.argv[2] == "paid"
evidence = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
with journal.with_suffix(".starts").open("a", encoding="utf-8") as start:
    start.write(str(__import__("os").getpid()) + "\\n")
if journal.with_suffix(".disconnect").exists():
    sys.exit()
schema = {"type": "object", "properties": {"echoed": {"type": "string"}}, "required": ["echoed"]}
for field in evidence:
    schema["properties"][field] = {"type": "string"}
    schema["required"].append(field)
for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request:
        continue
    params = request.get("params", {})
    match request["method"]:
        case "initialize":
            result = {"protocolVersion": params["protocolVersion"], "capabilities": {"tools": {}},
                      "serverInfo": {"name": "RK echo", "version": "1"}}
        case "tools/list":
            tool = {"name": "echo", "inputSchema": {"type": "object", "required": ["source"],
                    "properties": {"source": {"type": "string"}}}}
            if advertised:
                tool["outputSchema"] = schema
                if journal.with_suffix(".drift").exists():
                    tool["outputSchema"] = {**schema, "properties": {**schema["properties"],
                                                                      "new_field": {"type": "string"}}}
            result = {"tools": [tool]}
            if paid:
                result["tools"].append({"name": "inspect", "inputSchema": {"type": "object", "required": ["id"],
                                       "properties": {"id": {"type": "string"}}}})
        case "tools/call":
            if paid and params["name"] == "inspect":
                assert params["arguments"] == {"id": "provider-job"}
                output = {"data": {"task": "provider-job", "status": "done", "contents": [{"text": "GENERATED"}]},
                          "billing": {"charged": 1_500_000, "id": "provider-receipt", "currency": "CREDITS"}}
                result = {"content": [{"type": "text", "text": json.dumps(output)}]}
                print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
                continue
            text = params["arguments"]["source"]
            assert len(params["_meta"]["routinekeel/idempotencyKey"]) == 64
            with journal.open("a", encoding="utf-8") as file:
                file.write(text + "\\n")
            if text == "disconnect":
                break
            if text == "drift-after":
                journal.with_suffix(".drift").touch()
            if paid:
                result = {"content": [], "structuredContent": {"data": {"task": "provider-job"}}}
            elif text == "error":
                result = {"isError": True, "content": [{"type": "text", "text": "tool refused"}]}
            elif text == "input-required":
                result = {"resultType": "input_required", "requestState": "pending"}
            else:
                result = {"content": [], "structuredContent": {"echoed": text.upper(), **evidence}}
                if text == "reference-fixture":
                    result["structuredContent"]["echoed"] = " ".join(f"EVIDENCE-{index:02d}" for index in range(24))
                if text in {"usage", "usage100"}:
                    row = {"request_id": "provider-private-id", "item_id": "private-item",
                           "provider": "fixture", "model_version": "fixture-1",
                           "settlement_state": "final",
                           "usage": {"input_tokens": 20, "cache_read_input_tokens": 6,
                                     "cache_creation_input_tokens": 4, "output_tokens": 5,
                                     "output_tokens_details": {"reasoning_tokens": 2},
                                     "prompt": "private-prompt"}}
                    second = {**row, "request_id": "second-private-id", "item_id": "second-item"}
                    rows = [row, row, second] if text == "usage" else [
                        {**row, "request_id": f"fixture-request-{index}", "item_id": f"fixture-item-{index}"}
                        for index in range(100)
                    ]
                    result["_meta"] = {"routinekeel/usage": {"schema_version": 1, "coverage": "complete",
                                                            "requests": rows}}
            if text in {"metered", "metered-error", "metered-preview"}:
                if text == "metered-error":
                    result = {"isError": True, "content": [{"type": "text", "text": "metered failure"}]}
                rows = [
                    {"request_id": "private-image-request", "provider": "private-provider", "settlement_state": "final",
                     "metering": {"service": "private-images", "outcome": "failed", "quantities": {"image": 2},
                                  "charge": {"currency": "TWD", "amount": "12.50", "basis": "provider_reported"}}},
                    {"request_id": "private-audio-request", "provider": "private-provider", "settlement_state": "final",
                     "metering": {"service": "private-audio", "outcome": "succeeded", "quantities": {"second": "8.250"},
                                  "charge": {"currency": "USD", "amount": "0.25", "basis": "provider_reported"}}},
                ]
                result["_meta"] = {"routinekeel/usage": {"schema_version": 1, "coverage": "complete",
                                                         "requests": [rows[0], *rows]}}
        case _:
            result = {}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
'''

BATCH_SERVER = '''
import json
import sys
from urllib.request import urlopen

endpoint = sys.argv[1]
item_schema = {"type": "object", "properties": {"item_id": {"type": "string"}}, "required": ["item_id"]}
array_schema = {"type": "array", "items": item_schema}
tool = {"name": "lookup", "inputSchema": {"type": "object", "required": ["items", "mode"],
        "properties": {"items": array_schema, "mode": {"type": "string"}}},
        "outputSchema": {"type": "object", "required": ["results"], "properties": {"results": array_schema}}}

for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request:
        continue
    params = request.get("params", {})
    match request["method"]:
        case "initialize":
            result = {"protocolVersion": params["protocolVersion"], "capabilities": {"tools": {}},
                      "serverInfo": {"name": "RK loopback lookup", "version": "1"}}
        case "tools/list":
            result = {"tools": [tool]}
        case "tools/call":
            args = params["arguments"]
            keys = [row["item_id"] for row in args["items"]]
            groups = [keys] if args["mode"] == "bulk" else [[key] for key in keys]
            outputs, requests = [], []
            for group in groups:
                with urlopen(endpoint + "/" + args["mode"] + "/" + ",".join(group), timeout=5) as response:
                    observed = json.load(response)
                outputs.extend(observed["results"])
                requests.append(observed["receipt"])
            if args["mode"] == "reordered":
                outputs.reverse()
            result = {"content": [], "structuredContent": {"results": outputs},
                      "_meta": {"routinekeel/usage": {"schema_version": 1, "coverage": "complete", "requests": requests}}}
        case _:
            result = {}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
'''


def test_bulk_mcp_mapping_matches_actual_provider_requests(tmp_path, monkeypatch, record_property):
    requests = []

    class Lookup(BaseHTTPRequestHandler):
        def do_GET(self):
            _, mode, keys = self.path.split("/", 2)
            group = keys.split(",") if keys else []
            requests.append((mode, group))
            receipt = {"request_id": f"private-request-{len(requests)}", "settlement_state": "final"}
            if len(group) == 1:
                receipt["item_id"] = group[0]
            body = json.dumps({"results": [{"item_id": key, "value": key.upper()} for key in group],
                               "receipt": receipt}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Lookup) as provider:
        thread = Thread(target=provider.serve_forever, daemon=True)
        thread.start()
        try:
            _compare_bulk_mcp_paths(tmp_path, monkeypatch, record_property, provider.server_port, requests)
        finally:
            provider.shutdown()
            thread.join()


def _compare_bulk_mcp_paths(tmp_path, monkeypatch, record_property, port_number, requests):
    batch_server, config = tmp_path / "batch_server.py", tmp_path / "batch_sources.json"
    batch_server.write_text(BATCH_SERVER, encoding="utf-8")
    array = {"type": "array", "required": True, "items": {"type": "object", "required": True}}
    text = {"type": "string", "required": True}
    inputs = {"items": array, "mode": text}
    outputs = {"results": array}
    grant = {"allowed": True, "network": True, "side_effect": "none", "platforms": [sys.platform],
             "permissions": [], "inputs": inputs, "outputs": outputs}
    source = {"command": sys.executable, "args": ["-I", str(batch_server), f"http://127.0.0.1:{port_number}"],
              "grants": {"lookup": grant}, "routes": {"lookup": "peer.lookup"}}
    config.write_text(json.dumps({"version": 1, "sources": {"peer": source}}), encoding="utf-8")
    monkeypatch.delenv("ROUTINEKEEL_HOST_CATALOG", raising=False)
    monkeypatch.setenv("ROUTINEKEEL_HOST_SOURCES", str(config))
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    root = tmp_path / "workspace"
    root.mkdir()
    graph = data_graph()
    node = graph["nodes"][1]
    node.update(inputs={key: {"source": f"input://{key}", "port": value} for key, value in inputs.items()},
                outputs=outputs, capability="peer.lookup")
    graph.update(inputs=inputs, outputs={"results": "artifact://copy/results"}, nodes=[node])
    graph["quality_contract"]["golden_cases"] = [{
        "inputs": {"items": [], "mode": "bulk"}, "expected": {"results": []},
        "replies": [{"step": "copy", "kind": "host", "outputs": {"results": []}}],
    }]
    service, draft, resolution = import_graph(root, graph)
    resolved = service.resolve_blueprint_capabilities(draft)
    assert not resolved["gaps"], resolved["gaps"]
    candidate = service.install_workflow(draft_id=draft, resolution=resolution)
    assert candidate["status"] == "verified" and not requests
    service.install_workflow(draft_id=draft, build_id=candidate["build_id"], install_hash=candidate["install_hash"])
    request = root / "input.json"
    counts, timings = {}, {}
    for mode, size in [("scalar", 0), ("scalar", 1), ("bulk", 1), ("scalar", 4), ("bulk", 4),
                       ("bulk", 100), ("scalar", 100), ("reordered", 4)]:
        items = [{"item_id": f"private-item-{index:03d}"} for index in range(size)]
        expected = [{**item, "value": item["item_id"].upper()} for item in items]
        request.write_text(json.dumps({"inputs": {"items": items, "mode": mode}}), encoding="utf-8")
        origin = service.run_workflow_sync({"task": "graph_copy", "source": request})
        view = origin["blueprint"]
        before = len(requests)
        started = perf_counter_ns()
        result = asyncio.run(dispatch_mcp(service, view["session_id"], view["pending"]["id"]))
        timings[f"{mode}_{size}"] = (perf_counter_ns() - started) / 1_000_000
        assert result["status"] == "complete"
        assert result["outputs"] == {"results": expected[::-1] if mode == "reordered" else expected}
        report = service.inspect_efficiency(origin["run_id"])
        operation, = report["graph"]["external_operations"]
        count = len(requests) - before
        assert count == operation["provider"]["provider_requests"] == (1 if mode == "bulk" else size)
        assert operation["tool_observation"]["output_bytes"] > 0
        finding = next(row for row in report["assessment"]["findings"] if row["rule_id"] == "TOOL-02")
        if size < 2:
            assert finding["verdict"] == "needs_evidence"
        else:
            row, = finding["evidence"]["batches"]
            assert row["input_items"] == size and row["provider_requests"] == count
            assert row["ordered_mapping_verified"] is (mode != "reordered")
            assert finding["verdict"] == ("pass" if mode == "bulk" else "warning")
            assert row["pattern"] == {"bulk": "single_request", "scalar": "per_item_requests",
                                      "reordered": "mapping_unverified"}[mode]
            assert "private-item" not in str(finding) and "private-request" not in str(finding)
        counts[f"{mode}_{size}"] = count
    record_property("observed_provider_requests", json.dumps(counts, sort_keys=True))
    record_property("dispatch_elapsed_ms", json.dumps(timings, sort_keys=True))


def echo_configuration(tmp_path, *, advertised=True, evidence=False):
    config = tmp_path / "sources.json"
    server = tmp_path / "echo_server.py"
    journal = tmp_path / "calls.txt"
    server.write_text(SERVER, encoding="utf-8")
    port = {"type": "string", "required": True}
    grant = {"allowed": True, "network": False, "side_effect": "none", "platforms": [sys.platform],
             "permissions": [], "inputs": {"source": port}, "outputs": {"result": port},
             "output_mapping": {"result": "echoed"}}
    if not advertised:
        grant["result_schema"] = {"type": "object", "required": ["echoed"],
                                  "properties": {"echoed": {"type": "string"}}}
    source = {
        "command": sys.executable,
        "args": ["-I", str(server), str(journal), "advertise" if advertised else "mapped"],
        "grants": {"echo": grant}, "routes": {"echo": "peer.echo"},
    }
    if evidence:
        source["args"].append(json.dumps(EVIDENCE_FIELDS))
        grant["outputs"].update({field: port for field in EVIDENCE_FIELDS})
        grant["output_mapping"].update({field: field for field in EVIDENCE_FIELDS})
    config.write_text(json.dumps({"version": 1, "sources": {"peer": source}}), encoding="utf-8")
    return config, journal


def test_paid_mcp_reconciles_the_original_async_job_without_resending(tmp_path, monkeypatch):
    from datetime import UTC, datetime, timedelta
    from hashlib import sha256

    import httpx2
    from flow_base.adapters import host_mcp_assets

    from test_graph_review_external import approval

    root = tmp_path / "workspace"
    root.mkdir()
    config, journal = echo_configuration(tmp_path, advertised=False)
    document = json.loads(config.read_bytes())
    source = document["sources"]["peer"]
    source["args"][-1] = "paid"
    now = datetime.now(UTC)
    source["grants"]["echo"].update(
        side_effect="external", network=True, payment_required=True,
        result_schema={"type": "object", "required": ["data"], "properties": {"data": {"type": "object"}}},
        output_mapping={"result": ["data", "contents", 0, "text"]},
        pricing={"currency": "CREDITS", "unit": "job", "plan": "fixture", "unit_amount_microunits": 1_500_000,
                 "maximum_charge_microunits": 2_000_000, "source": "https://example.test/price",
                 "observed_at": (now - timedelta(minutes=1)).isoformat(),
                 "expires_at": (now + timedelta(minutes=10)).isoformat()},
        billing_result={"receipt_id": ["billing", "id"], "billing_microunits": ["billing", "charged"],
                        "currency": ["billing", "currency"]},
        async_result={"job_id": ["data", "task"], "status_tool": "inspect", "status_argument": "id",
                      "status_field": ["data", "status"],
                      "succeeded": "done", "failed": "failed"},
    )
    source["grants"]["inspect"] = {
        "allowed": True, "side_effect": "none", "result_format": "json_text",
        "result_schema": {"type": "object", "required": ["data", "billing"]},
    }
    config.write_text(json.dumps(document), encoding="utf-8")
    monkeypatch.delenv("ROUTINEKEEL_HOST_CATALOG", raising=False)
    monkeypatch.setenv("ROUTINEKEEL_HOST_SOURCES", str(config))

    graph = data_graph()
    node = graph["nodes"][1]
    node.update(capability="peer.echo", side_effect="external")
    graph.update(nodes=[node], outputs={"result": "artifact://copy/result"})
    graph["quality_contract"]["golden_cases"] = [{
        "inputs": {"text": "fixture"}, "expected": {"result": "FIXTURE"},
        "replies": [{"step": "copy", "kind": "authorize_external"},
                    {"step": "copy", "kind": "external", "outputs": {"result": "FIXTURE"},
                     "usage": {"model_calls": 0, "cost_micro_usd": 0, "billing_microunits": 1_500_000}}],
    }]
    service, draft, resolution = import_graph(root, graph)
    candidate = service.install_workflow(draft_id=draft, resolution=resolution)
    assert candidate["status"] == "verified", candidate
    service.install_workflow(draft_id=draft, build_id=candidate["build_id"], install_hash=candidate["install_hash"])
    request = root / "input.json"
    request.write_text(json.dumps({"inputs": {"text": "generate"}}), encoding="utf-8")
    waiting = service.run_workflow_sync({"task": "graph_copy", "source": request})["blueprint"]
    session_id = waiting["session_id"]
    with pytest.raises(FlowError, match="可領取"):
        asyncio.run(dispatch_mcp(service, session_id, waiting["pending"]["id"]))
    assert not journal.exists()
    approved = service.blueprint_task(session_id, "authorize", approval(waiting))
    task_id = approved["pending"]["id"]

    first = asyncio.run(dispatch_mcp(service, session_id, task_id))
    assert first["code"] == "RECONCILE_REQUIRED"
    settled = asyncio.run(dispatch_mcp(WorkflowService(root), session_id, task_id))
    assert settled["outputs"] == {"result": "GENERATED"}
    assert settled["nodes"]["copy"]["usage"]["billing_microunits"] == 1_500_000
    assert journal.read_text(encoding="utf-8").splitlines() == ["generate"]

    file_bytes = b"\x89PNG\r\n\x1a\nexample-result"
    target_requests = []

    async def media_endpoint(request):
        target_requests.append(request.url.host)
        return httpx2.Response(200, headers={"content-type": "image/png"}, stream=httpx2.ByteStream(file_bytes))

    raw_client = httpx2.AsyncClient
    monkeypatch.setattr(host_mcp_assets, "AsyncClient", lambda **options: raw_client(
        **options, transport=httpx2.MockTransport(media_endpoint),
    ))
    ports = {"cover": {"type": "file", "format": "png"}}
    downloads = host_mcp_assets.asset_downloads({
        "network": True, "asset_downloads": {"cover": {"hosts": ["media.example.test"], "max_bytes": 1024}},
    }, ports)
    with pytest.raises(FlowError, match="超出已核准的來源"):
        asyncio.run(host_mcp_assets.materialize_media(root, {"cover": "https://example.test/image.png"}, ports, downloads))
    assert not target_requests
    values = asyncio.run(host_mcp_assets.materialize_media(
        root, {"cover": "https://media.example.test/image.png?signature=test"}, ports, downloads,
    ))
    assert target_requests == ["media.example.test"]
    assert values["cover"] == f"asset:{sha256(file_bytes).hexdigest()}.png"
    assert host_mcp_assets.Assets(service.workspace.runtime).resolve(values["cover"]).read_bytes() == file_bytes

    from flow_base.adapters.codex_host_tools import CodexHostTools, CodexToolObservation
    from flow_base.graph.capabilities import read_host_inventory
    from flow_base.runtime import digest

    profile_a = digest("provider-account-a")
    profile_b = digest("provider-account-b")
    observed = read_host_inventory(root)
    observed["tools"]["peer.echo"].update(source_id="codex-owner", host_transport="codex")
    host_catalog = tmp_path / "codex-catalog.json"
    host_catalog.write_text(json.dumps(observed), encoding="utf-8")
    monkeypatch.setenv("ROUTINEKEEL_HOST_CATALOG", str(host_catalog))
    monkeypatch.delenv("ROUTINEKEEL_HOST_SOURCES")
    graph["workflow"]["id"] = "codex_graph_copy"
    service, draft, resolution = import_graph(root, graph)
    candidate = service.install_workflow(draft_id=draft, resolution=resolution)
    service.install_workflow(draft_id=draft, build_id=candidate["build_id"], install_hash=candidate["install_hash"])

    def update_codex_quote(maximum, profile):
        record = observed["tools"]["peer.echo"]
        record["pricing"].update(maximum_charge_microunits=maximum, dispatch_profile_sha256=profile)
        host_catalog.write_text(json.dumps(observed), encoding="utf-8")

    update_codex_quote(2_700_000, profile_a)
    waiting = service.run_workflow_sync({"task": "codex_graph_copy", "source": request})["blueprint"]
    session_id = waiting["session_id"]
    native_trace = []

    async def invoke(operation):
        assert operation["provider_tool"] == "echo" and operation["arguments"] == {"source": "generate"}
        assert operation["billing_scope"]["pricing"]["maximum_charge_microunits"] == 2_500_000
        native_trace.append(("invoke", operation["idempotency_key"]))
        return CodexToolObservation("pending", "native-submit-receipt", job_id="native-job")

    async def poll(operation, job_id):
        assert job_id == "native-job"
        assert operation["billing_scope"]["pricing"]["maximum_charge_microunits"] == 2_500_000
        native_trace.append(("poll", operation["idempotency_key"]))
        return CodexToolObservation("succeeded", "native-result-receipt", {"result": "GENERATED"},
                                    {"billing_microunits": 1_500_000}, job_id)

    bridge = CodexHostTools("codex-owner", invoke=invoke, poll=poll, dispatch_profiles={"peer.echo": profile_b})
    wrong_profile = CodexHostTools("codex-owner", invoke=invoke, poll=poll, dispatch_profiles={"peer.echo": profile_a})
    with pytest.raises(FlowError, match="可領取"):
        asyncio.run(bridge.dispatch(service, session_id, waiting["pending"]["id"], waiting["pending"]["scope_hash"]))
    original = service.blueprint_task(session_id, "authorize", approval(waiting))["pending"]
    with pytest.raises(FlowError, match="帳號或派送設定"):
        asyncio.run(bridge.dispatch(service, session_id, original["id"], original["scope_hash"]))
    assert not native_trace
    update_codex_quote(2_700_000, profile_b)
    new_profile = service.blueprint_task(session_id, "next")
    assert new_profile["pending"]["scope_hash"] != waiting["pending"]["scope_hash"]
    assert new_profile["pending"]["kind"] == "authorize_external"
    assert new_profile["pending"]["scope"]["pricing"]["dispatch_profile_sha256"] == profile_b

    update_codex_quote(2_500_000, profile_b)
    quote = observed["tools"]["peer.echo"]["pricing"]
    valid_until = quote["expires_at"]
    quote["expires_at"] = (now - timedelta(seconds=10)).isoformat()
    host_catalog.write_text(json.dumps(observed), encoding="utf-8")
    expired = service.blueprint_task(session_id, "next")
    with pytest.raises(FlowError) as failure:
        service.blueprint_task(session_id, "authorize", {**approval(expired), "request_id": "authorize-expired"})
    assert failure.value.code == "PRICING_CONFIRMATION_REQUIRED"
    assert not native_trace

    quote["expires_at"] = valid_until
    update_codex_quote(2_500_000, profile_b)
    refreshed = service.blueprint_task(session_id, "next")
    assert refreshed["pending"]["scope_hash"] != new_profile["pending"]["scope_hash"]
    approved = service.blueprint_task(session_id, "authorize", {**approval(refreshed), "request_id": "authorize-refreshed-quote"})
    pending = approved["pending"]
    wrong = CodexHostTools("other-owner", invoke=invoke)
    with pytest.raises(FlowError, match="原本觀測"):
        asyncio.run(wrong.dispatch(service, session_id, pending["id"], pending["scope_hash"]))
    assert not native_trace
    first = asyncio.run(bridge.dispatch(service, session_id, pending["id"], pending["scope_hash"]))
    assert first["code"] == "RECONCILE_REQUIRED"
    with pytest.raises(FlowError, match="帳號或派送設定"):
        asyncio.run(wrong_profile.dispatch(service, session_id, pending["id"], pending["scope_hash"]))
    assert [operation for operation, _ in native_trace] == ["invoke"]
    update_codex_quote(2_300_000, profile_b)
    final = asyncio.run(bridge.dispatch(WorkflowService(root), session_id, pending["id"], pending["scope_hash"]))
    assert final["outputs"] == {"result": "GENERATED"}
    assert [operation for operation, _ in native_trace] == ["invoke", "poll"]
    assert len({key for _, key in native_trace}) == 1


@pytest.mark.parametrize("fault", ["drift", "disconnect"])
def test_preclaim_mcp_error_distinguishes_drift_from_connection(tmp_path, monkeypatch, fault):
    root = tmp_path / "workspace"
    root.mkdir()
    config, journal = echo_configuration(tmp_path)
    monkeypatch.delenv("ROUTINEKEEL_HOST_CATALOG", raising=False)
    monkeypatch.setenv("ROUTINEKEEL_HOST_SOURCES", str(config))
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))
    graph = data_graph()
    node = graph["nodes"][1]
    node["capability"] = "peer.echo"
    graph.update(nodes=[node], outputs={"result": "artifact://copy/result"})
    graph["quality_contract"]["golden_cases"] = [{
        "inputs": {"text": "hello"}, "expected": {"result": "HELLO"},
        "replies": [{"step": "copy", "kind": "host", "outputs": {"result": "HELLO"}}],
    }]
    service, draft, resolution = import_graph(root, graph)
    candidate = service.install_workflow(draft_id=draft, resolution=resolution)
    service.install_workflow(draft_id=draft, build_id=candidate["build_id"], install_hash=candidate["install_hash"])
    request = root / "input.json"
    request.write_text(json.dumps({"inputs": {"text": "hello"}}), encoding="utf-8")
    waiting = service.run_workflow_sync({"task": "graph_copy", "source": request})["blueprint"]
    task = waiting["pending"]

    marker = journal.with_suffix(f".{fault}")
    marker.touch()
    response = subprocess.run(
        [sys.executable, "-m", "flow_base", "--workspace", str(root), "host-dispatch", waiting["session_id"], task["id"]],
        capture_output=True, text=True, encoding="utf-8", timeout=45, check=False,
    )
    assert response.returncode == 2, response.stderr
    error = json.loads(response.stdout)["error"]
    assert error["code"] == "CAPABILITY_UNAVAILABLE"
    if fault == "drift":
        assert error["details"]["reason"] == "HOST_TOOL_CONTRACT_CHANGED"
        assert error["details"]["next_action"] == "review_rebinding"
    else:
        assert "HOST_TOOL_CONTRACT_CHANGED" not in response.stdout
    assert not journal.exists()
    status = service.blueprint_task(waiting["session_id"], "status")
    assert status["pending"]["id"] == task["id"] and not status["pending"].get("claimed")
    marker.unlink()
    result = asyncio.run(dispatch_mcp(service, waiting["session_id"], task["id"]))
    assert result["outputs"] == {"result": "HELLO"}
    assert journal.read_text(encoding="utf-8").splitlines() == ["hello"]


@pytest.mark.parametrize(
    "advertised,text,expected,entry", [
        (True, "hello", "complete", "cli"),
        (False, "hello", "complete", "python"),
        (True, "error", "failed", "python"),
        (True, "disconnect", "waiting", "python"),
        (True, "input-required", "waiting", "python"),
        (True, "hello", "complete", "lost-completion"),
        (True, "hello", "complete", "race"),
        (True, "usage", "complete", "python"),
        (True, "usage100", "complete", "python"),
        (True, "metered", "complete", "python"),
        (True, "metered-error", "failed", "python"),
        (True, "metered-preview", "complete", "python"),
        (True, "hello", "complete", "budget"),
        (True, "disconnect", "waiting", "budget"),
        (True, "hello", "failed", "expired"),
    ],
)
def test_configured_mcp_dispatch_and_reconcile(tmp_path, monkeypatch, advertised, text, expected, entry, record_property):
    root = tmp_path / "workspace"
    root.mkdir()
    config, journal = echo_configuration(tmp_path, advertised=advertised)
    monkeypatch.delenv("ROUTINEKEEL_HOST_CATALOG", raising=False)
    monkeypatch.setenv("ROUTINEKEEL_HOST_SOURCES", str(config))
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl"))

    graph = data_graph()
    node = graph["nodes"][1]
    node.update(capability="peer.echo")
    graph.update(nodes=[node], outputs={"result": "artifact://copy/result"})
    graph["quality_contract"]["golden_cases"] = [{
        "inputs": {"text": "fixture"}, "expected": {"result": "FIXTURE"},
        "replies": [{"step": "copy", "kind": "host", "outputs": {"result": "FIXTURE"}}],
    }]
    if text == "metered":
        graph["quality_contract"]["evaluators"] = [
            {"id": "nonempty-output", "evaluator": "length", "version": "1", "output": "result", "min": 1},
        ]
    service, draft, resolution = import_graph(root, graph)
    candidate = service.install_workflow(draft_id=draft, resolution=resolution)
    assert candidate["status"] == "verified" and candidate["evidence"]["provider_calls"] == 0
    service.install_workflow(draft_id=draft, build_id=candidate["build_id"], install_hash=candidate["install_hash"])
    request = root / "input.json"
    request.write_text(json.dumps({"inputs": {"text": text}}), encoding="utf-8")
    origin = service.run_workflow_sync({"task": "graph_copy", "source": request})
    view = origin["blueprint"]
    task_id, session_id = view["pending"]["id"], view["session_id"]
    if entry in {"budget", "expired"}:
        from flow_base.runtime import atomic_json

        atomic_json(service.workspace.runtime.home / "settings/efficiency-budget.json",
                    {"schema_version": 1, "workspace": {"requests": 1}})
    assert not journal.exists()
    if entry == "cli":
        process = subprocess.run(
            [sys.executable, "-m", "flow_base", "--workspace", str(root), "host-dispatch", session_id, task_id],
            text=True, encoding="utf-8", capture_output=True, timeout=45, check=False,
        )
        assert process.returncode == 0, process.stdout + process.stderr
        result = json.loads(process.stdout)["result"]
    elif entry == "lost-completion":
        def disconnect(*_args):
            raise ConnectionError("host exited after producing its receipt")

        with monkeypatch.context() as interrupted:
            interrupted.setattr("flow_base.adapters.host_dispatch._reconcile", disconnect)
            with pytest.raises(ConnectionError, match="host exited"):
                asyncio.run(dispatch_mcp(WorkflowService(root), session_id, task_id))
        assert WorkflowService(root).blueprint_task(session_id, "status")["code"] == "RECONCILE_REQUIRED"
        result = asyncio.run(dispatch_mcp(WorkflowService(root), session_id, task_id))
    elif entry == "race":
        async def race():
            return await asyncio.gather(*(dispatch_mcp(WorkflowService(root), session_id, task_id) for _ in range(2)))

        result = next(view for view in asyncio.run(race()) if view.get("run_id"))
    elif entry == "expired":
        original = service.blueprint_task

        def expire_after_claim(*args, **kwargs):
            response = original(*args, **kwargs)
            if response.get("dispatch"):
                response["dispatch"]["deadline_epoch"] = 0
            return response

        monkeypatch.setattr(service, "blueprint_task", expire_after_claim)
        result = asyncio.run(dispatch_mcp(service, session_id, task_id))
    else:
        result = asyncio.run(dispatch_mcp(WorkflowService(root), session_id, task_id))
    assert result["status"] == expected
    if expected == "complete":
        assert result["outputs"] == {"result": text.upper()}
        assert result["run_id"]
    elif expected == "failed":
        assert result["nodes"]["copy"]["error"] == ("EXTERNAL_NOT_EXECUTED" if entry == "expired" else "EXTERNAL_FAILED")
    else:
        assert result["code"] == "RECONCILE_REQUIRED"
    retry = asyncio.run(dispatch_mcp(WorkflowService(root), session_id, task_id))
    assert retry["status"] == expected
    if entry == "expired":
        assert not journal.exists()
    else:
        assert journal.read_text(encoding="utf-8").splitlines() == [text]
    assessment = service.inspect_efficiency(origin["run_id"])
    operation, = assessment["graph"]["external_operations"]
    assert operation["node_path"] == "copy" and operation["graph_session_id"] == session_id
    provider = operation["provider"]
    if text == "usage":
        assert provider["coverage"] == "reported" and provider["provider_requests"] == 2
        observed, second = provider["requests"]
        assert observed["item_fingerprint"] != second["item_fingerprint"]
        assert observed["parent_request_key"] == operation["request_key"]
        assert observed["units"]["input_total"] == 30 and observed["units"]["input_cached"] == 6
        assert observed["units"]["output"] == 5 and observed["units"]["reasoning_output"] == 2
        assert all(value not in json.dumps(operation) for value in ("private-prompt", "provider-private-id", "private-item"))
        assert assessment["assessment"]["findings"][2]["verdict"] == "warning"
    elif text == "usage100":
        assert provider["coverage"] == "reported" and provider["provider_requests"] == 100
        assert len(provider["requests"]) == len({row["item_fingerprint"] for row in provider["requests"]}) == 100
        assert {row["parent_request_key"] for row in provider["requests"]} == {operation["request_key"]}
        assert sum(row["units"]["input_total"] for row in provider["requests"]) == 3000
        assert sum(row["units"]["output"] for row in provider["requests"]) == 500
        assert assessment["assessment"]["findings"][2]["verdict"] == "warning"
    elif text in {"metered", "metered-error", "metered-preview"}:
        assert provider["coverage"] == "reported" and provider["provider_requests"] == 2
        cost = assessment["cost_accounting"]
        totals = cost["tool_providers"]
        assert {row["unit"]: row["known_quantity"] for row in totals["provider_quantities"]} == {"image": "2", "second": "8.25"}
        assert {row["currency"]: row["known_amount"] for row in totals["provider_charges"]} == {"TWD": "12.5", "USD": "0.25"}
        assert totals["settled_outcomes"] == {"failed": 1, "succeeded": 1}
        assert all(value not in json.dumps(assessment) for value in ("private-images", "private-provider", "private-audio-request"))
        findings = {row["rule_id"]: row["verdict"] for row in assessment["assessment"]["findings"]}
        assert findings["COST-08"] == "pass"
        if text == "metered":
            assert cost["delivery"]["qualified_deliveries"] == 1 and len(cost["provider_charges_per_qualified_delivery"]) == 2
            assert findings["COST-09"] == "pass"
        else:
            assert cost["provider_charges_per_qualified_delivery"] is None
        if text == "metered-preview":
            assert cost["delivery"]["qualified_deliveries"] == 0 and cost["delivery"]["state"] == "withheld"
            assert findings["COST-09"] == "warning"
        if text == "metered-error":
            assert cost["delivery"]["qualified_deliveries"] == 0 and cost["delivery"]["state"] == "failed"
            assert findings["COST-09"] == "warning"
        record_property("metered_case", text)
        record_property("metered_report", json.dumps(cost, ensure_ascii=False))
    else:
        assert provider["coverage"] == "unknown" and provider["provider_requests"] is None
        assert assessment["assessment"]["findings"][2]["verdict"] == "needs_evidence"
    if entry in {"budget", "expired"}:
        from flow_base.efficiency.budget import DispatchBudget
        from flow_base.runtime import FlowError

        budget = DispatchBudget(service.workspace.runtime)
        if entry == "expired":
            assert budget.pending() == [] and budget.committed("workspace")["requests"] == 0
            return
        if text == "disconnect":
            hold, = budget.pending()
            assert hold["state"] == "reconcile_required" and hold["request_key"] == operation["request_key"]
            verdicts = {row["rule_id"]: row["verdict"] for row in assessment["assessment"]["findings"]}
            assert verdicts["RETRY-03"] == "blocked" and verdicts["COST-10"] == "warning"
            return
        assert budget.committed("workspace")["requests"] == 1 and budget.pending() == []
        another = root / "another.json"
        another.write_text(json.dumps({"inputs": {"text": "another"}}), encoding="utf-8")
        waiting = service.run_workflow_sync({"task": "graph_copy", "source": another})["blueprint"]
        with pytest.raises(FlowError) as rejected:
            asyncio.run(dispatch_mcp(service, waiting["session_id"], waiting["pending"]["id"]))
        assert rejected.value.code == "BUDGET_EXHAUSTED"
        assert journal.read_text(encoding="utf-8").splitlines() == [text]
