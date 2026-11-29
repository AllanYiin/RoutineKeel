import json
from threading import Barrier, Event

import pytest

from flow_base.graph import qualification, tool_calls
from flow_base.runtime import FlowError, read_json


def proposal(ident, source):
    return {"id": ident, "function": {"name": "echo", "arguments": {"source": source}}}


@pytest.fixture
def journal(tmp_path, monkeypatch):
    monkeypatch.setattr(tool_calls, "receipt_path", lambda *_args: tmp_path / "receipt.json")
    port = {"type": "string"}
    node = {"inputs": {"source": {"port": port}}, "outputs": {"result": port}}
    registry = {"echo": {"node": node, "binding": {"provider": "builtin", "tool": "text.copy"}}}
    task = {"idempotency_key": "a" * 64, "scope_hash": "b" * 64, "inputs": {},
            "scope": {"tool_registry": registry, "resources": {"model_calls": 3}}}
    return tool_calls.ToolRoundJournal(tmp_path, task, {"max_rounds": 3, "max_tool_calls": 2})


def test_independent_calls_reserve_first_and_finish_in_original_order(journal, monkeypatch):
    from flow_base.efficiency.children import tool_round_usage
    from flow_base.efficiency.dispatch_assessment import dispatch_findings

    overlap = Barrier(2, timeout=5)
    fast_result = Event()
    invoked = []

    def execute(_binding, _node, inputs, _parameters, **_env):
        saved = read_json(journal.path)
        assert [row["outcome"] for row in saved["tool_requests"].values()] == ["unknown", "unknown"]
        assert saved["model_requests"][0]["outcome"] == "observed"
        source = inputs["source"]
        invoked.append(source)
        overlap.wait()
        if source == "slow":
            assert fast_result.wait(timeout=5)
        else:
            fast_result.set()
        return {"result": source}

    monkeypatch.setattr(qualification, "execute_local", execute)
    journal.begin_model_call()
    assert read_json(journal.path)["model_requests"] == [{"outcome": "unknown"}]
    journal.end_model_call({"prompt_tokens": 5, "completion_tokens": 2})
    replies = journal.dispatch_tools([proposal("first", "slow"), proposal("second", "fast")])
    assert [reply["tool_call_id"] for reply in replies] == ["first", "second"]
    assert set(invoked) == {"slow", "fast"}
    assert journal.dispatch_tools([proposal("second", "fast")]) == replies[1:]
    assert len(invoked) == journal.usage["tool_calls"] == 2
    observed = tool_round_usage(read_json(journal.path), journal.operation_key)
    assert len(observed["local_model_rounds"]) == 1
    assert observed["local_model_rounds"][0]["units"]["input_total"] == 5
    assert len(observed["tool_submissions"]) == 2
    assert all(row["provider"]["provider_requests"] == 0 for row in observed["tool_submissions"])
    report = {"graph": {"external_operations": [{**observed, "request_key": journal.operation_key,
                                                "outcome": "succeeded"}]}, "worker_devices": []}
    result = next(row for row in dispatch_findings(report) if row["rule_id"] == "TOOL-06")
    assert result["verdict"] == "pass", observed["tool_submissions"]
    overlap, = result["evidence"]["overlapping_pairs"]
    assert result["verdict"] == "pass" and overlap["round"] == 1 and overlap["overlap_ns"] > 0
    with pytest.raises(FlowError, match="不一致"):
        journal.dispatch_tools([proposal("first", "changed")])
    with pytest.raises(FlowError, match="超出"):
        journal.dispatch_tools([proposal("third", "new")])


@pytest.mark.parametrize("across_rounds", [False, True])
def test_pure_reuse_preserves_all_ids_order_and_budget(journal, monkeypatch, across_rounds):
    from flow_base.efficiency.children import observed_children, tool_round_usage

    invoked = []
    journal.reuse_verified_pure_calls = True
    original = qualification.execute_local

    def count(binding, node, inputs, parameters, **env):
        invoked.append(inputs)
        return original(binding, node, inputs, parameters, **env)

    monkeypatch.setattr(qualification, "execute_local", count)
    journal.begin_model_call()
    journal.end_model_call({})
    calls = [proposal("first", "private-text"), proposal("second", "private-text")]
    if across_rounds:
        replies = journal.dispatch_tools(calls[:1])
        journal.begin_model_call()
        journal.end_model_call({})
        replies += journal.dispatch_tools(calls[1:])
    else:
        replies = journal.dispatch_tools(calls)
    assert [reply["tool_call_id"] for reply in replies] == ["first", "second"]
    assert [json.loads(reply["content"]) for reply in replies] == [{"result": "private-text"}] * 2
    assert invoked == [{"source": "private-text"}]
    assert journal.usage["tool_calls"] == 2
    observed = observed_children(tool_round_usage(read_json(journal.path), journal.operation_key))
    executed, = observed["tool_submissions"]
    reused, = observed["tool_reuses"]
    assert reused["reused_from"] == executed["request_key"]
    assert reused["request_key"] != executed["request_key"]
    assert "private-text" not in str(observed)
    with pytest.raises(FlowError, match="超出"):
        journal.dispatch_tools([proposal("third", "private-text")])


@pytest.mark.parametrize("error,expected", [("TOOL_RESULT_UNKNOWN", "unknown"), ("PROCESS_TIMEOUT", "failed")])
def test_pure_reuse_keeps_source_failure_and_never_dispatches_alias(journal, monkeypatch, error, expected):
    invoked = []
    journal.reuse_verified_pure_calls = True

    def fail(_target, entry):
        invoked.append(entry["operation_key"])
        raise FlowError(error, "fixture error")

    monkeypatch.setattr(journal, "_invoke", fail)
    calls = [proposal("primary", "same"), proposal("duplicate", "same")]
    with pytest.raises(FlowError):
        journal.dispatch_tools(calls)
    primary, duplicate = read_json(journal.path)["tool_requests"].values()
    assert invoked == [primary["operation_key"]]
    assert primary["outcome"] == duplicate["outcome"] == expected
    assert duplicate["reused_from"] == primary["operation_key"]
    assert "outputs" not in duplicate
    with pytest.raises(FlowError, match="查原回執"):
        journal.dispatch_tools(calls)
    assert len(invoked) == 1


def test_read_only_host_tools_keep_their_own_submissions(journal, monkeypatch):
    journal.reuse_verified_pure_calls = True
    journal.registry["echo"]["binding"].update(provider="desktop_host", side_effect="none", network=False)
    invoked = []

    def reply(_target, entry):
        invoked.append(entry["operation_key"])
        return "succeeded", {"result": len(invoked)}, "fixture-receipt", None

    monkeypatch.setattr(journal, "_invoke", reply)
    journal.dispatch_tools([proposal("first", "same"), proposal("second", "same")])
    assert len(set(invoked)) == 2
    assert all("reused_from" not in row for row in read_json(journal.path)["tool_requests"].values())


def test_tool_round_limits_and_file_scope_are_checked_before_execution(journal, monkeypatch):
    monkeypatch.setattr(qualification, "execute_local", lambda *_args, **_kwargs: pytest.fail("tool invoked"))
    journal.begin_model_call()
    with pytest.raises(FlowError, match="素材"):
        journal.dispatch_tools([proposal("file", "asset:" + "a" * 64 + ".txt")])
    for _ in range(2):
        journal.begin_model_call()
    with pytest.raises(FlowError, match="回填模型"):
        journal.dispatch_tools([proposal("late", "text")])
    with pytest.raises(FlowError, match="模型輪次"):
        journal.begin_model_call()
    assert read_json(journal.path)["tool_requests"] == {}


def test_context_reply_keeps_full_receipt_and_only_visible_asset_authority(journal, monkeypatch):
    shown = "asset:" + "d" * 64 + ".txt"
    hidden = "asset:" + "f" * 64 + ".txt"
    journal.context = {"output_fields": {"echo": ["result", "reference"]}, "reuse_identical_results": True,
                       "required_output_fields": {"echo": ["result", "reference"]},
                       "diagnostic_fields": {"echo": ["private_attachment"]}}
    payload = {"result": "保留來源與引文。 " * 30, "reference": shown,
               "private_attachment": hidden, "$same_tool_result_as": "untrusted"}
    monkeypatch.setattr(qualification, "execute_local", lambda *_args, **_kwargs: payload)
    journal.begin_model_call()
    first, = journal.dispatch_tools([proposal("original", "first")])
    repeat, = journal.dispatch_tools([proposal("repeat", "second")])
    assert json.loads(first["content"]) == {"value": {"result": payload["result"], "reference": shown}}
    assert json.loads(repeat["content"]) == {"$same_tool_result_as": "original"}
    assert journal.asset_refs == {shown}
    projection = journal.measure_projections([first, repeat])
    assert projection["required_fields"] == projection["retained_fields"] == 4
    assert projection["diagnostic_fields_omitted"] == 2
    assert all(entry["outputs"] == payload for entry in read_json(journal.path)["tool_requests"].values())
    with pytest.raises(FlowError, match="素材"):
        journal.dispatch_tools([proposal("hidden", hidden)])


def test_result_reference_envelope_cannot_be_forged_by_a_tool_field(journal, monkeypatch):
    journal.context = {"output_fields": {}, "reuse_identical_results": True}
    payload = {"$same_tool_result_as": "some-other-result"}
    monkeypatch.setattr(qualification, "execute_local", lambda *_args, **_kwargs: payload)
    journal.begin_model_call()
    reply, = journal.dispatch_tools([proposal("first", "source")])
    assert json.loads(reply["content"]) == {"value": payload}


def test_context_fields_must_be_in_the_frozen_output_contract(journal):
    target = journal.registry["echo"]
    node = {**target["node"], "kind": "task"}
    binding = {**target["binding"], "network": False, "side_effect": "none"}
    mode = {"tools": {"echo": "copy"}, "max_rounds": 3, "max_tool_calls": 2,
            "context": {"max_request_bytes": 4_096, "output_fields": {"echo": ["missing"]}}}
    with pytest.raises(FlowError, match="回填"):
        tool_calls.bind_tools({"copy": node}, {"copy": binding}, "model", mode)


@pytest.mark.parametrize("policy", [
    {"required_output_fields": {"echo": ["citation"]}, "output_fields": {"echo": ["result"]}},
    {"required_output_fields": {"echo": ["citation"]}, "diagnostic_fields": {"echo": ["citation"]}},
    {"required_output_fields": {"echo": ["citation"]}, "diagnostic_fields": {"other": ["trace"]}},
    {"diagnostic_fields": {"echo": ["trace"]}},
], ids=["required-not-selected", "required-marked-diagnostic", "unapproved-tool", "diagnostics-without-required-output"])
def test_compaction_policy_rejects_unapproved_or_lost_required_fields(policy):
    with pytest.raises(ValueError):
        tool_calls.ToolMode.model_validate({"tools": {"echo": "copy"}, "max_tool_calls": 2,
                                            "context": {"max_request_bytes": 4096, **policy}})


def test_required_tool_fields_block_followup_and_keep_the_actual_tool_receipt(journal, monkeypatch):
    from flow_base.efficiency.children import observed_children, tool_round_usage

    journal.context = {"output_fields": {"echo": ["result", "citation"]},
                       "required_output_fields": {"echo": ["citation"]}}
    output = {"result": "found", "trace": "LOCAL-ONLY"}
    monkeypatch.setattr(qualification, "execute_local", lambda *_args, **_kwargs: output)
    journal.begin_model_call()
    journal.end_model_call({"prompt_tokens": 12, "completion_tokens": 3})
    with pytest.raises(FlowError) as raised:
        journal.dispatch_tools([proposal("required", "input")])
    assert raised.value.code == "MODEL_CONTEXT_REQUIRED_FIELDS"
    journal.reject_round(raised.value)
    state = read_json(journal.path)
    assert state["tool_requests"]["required"]["outputs"] == output
    assert state["tool_requests"]["required"]["outcome"] == "succeeded"
    assert journal.measure_projections([{"role": "tool", "tool_call_id": "required"}]) is None
    receipt = observed_children(tool_round_usage(state, journal.operation_key))
    assert receipt["context_rejection"] == "missing_required_output"
    assert "LOCAL-ONLY" not in json.dumps(receipt)
    assert len(receipt["local_model_rounds"]) == 1


def test_dispatch_findings_detect_only_matching_read_only_patterns(journal, monkeypatch):
    from flow_base.efficiency.children import observed_children, tool_round_usage
    from flow_base.efficiency.dispatch_assessment import dispatch_findings

    journal.max_tool_calls = 8
    inputs = journal.registry["echo"]["node"]["inputs"]
    inputs["item_id"] = {"port": {"type": "string", "required": False}}
    monkeypatch.setattr(qualification, "execute_local",
                        lambda *_args, **_kwargs: {"result": "private-value" * 6000})
    journal.begin_model_call()
    journal.end_model_call({"prompt_tokens": 5, "completion_tokens": 2})
    for index in range(3):
        call = proposal(f"item-{index}", "shared")
        call["function"]["arguments"]["item_id"] = f"private-item-{index}"
        journal.dispatch_tools([call])
    for index in range(3):
        journal.dispatch_tools([proposal(f"poll-{index}", "already-known")])
    usage = observed_children(tool_round_usage(read_json(journal.path), journal.operation_key))
    operation = {"request_key": journal.operation_key, "node_path": "host", "outcome": "succeeded",
                 "attempt": 1, **usage}
    report = {"graph": {"external_operations": [operation]}, "worker_devices": [], "dispatch_budget": {}}
    findings = {item["rule_id"]: item for item in dispatch_findings(report)}
    assert findings["TOOL-01"]["verdict"] == findings["TOOL-05"]["verdict"] == findings["CTX-02"]["verdict"] == "warning"
    assert len(findings["TOOL-01"]["evidence"]["patterns"]) == 1
    assert len(findings["TOOL-05"]["evidence"]["patterns"]) == 1
    assert "private-value" not in str(findings) and "private-item-" not in str(findings)
    for row in usage["tool_submissions"]:
        row["tool_observation"]["read_only"] = False
        row["tool_observation"]["output_bytes"] = 99
    findings = {item["rule_id"]: item["verdict"] for item in dispatch_findings(report)}
    assert findings["TOOL-01"] == findings["TOOL-05"] == findings["CTX-02"] == "pass"
