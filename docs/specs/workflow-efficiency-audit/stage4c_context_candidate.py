"""Compare projected and repeated tool results in the real request builder."""

import argparse
import json
from pathlib import Path
from unittest.mock import patch

from flow_base.adapters import host_model
from flow_base.graph import tool_calls

OUTPUT = {"result": "雙語內容 bilingual " * 75, "citation": "依據/範例#17",
          "unused_detail": "不在已選欄位中的資料 " * 180}


def trial(path, policy):
    mode = {"tools": {"lookup": "local_lookup"}, "max_rounds": 3, "max_tool_calls": 2}
    if policy is not None:
        mode["context"] = policy
    port = {"type": "string", "required": True}
    target = {"node": {"inputs": {"source": {"port": port}}, "outputs": {key: port for key in OUTPUT}},
              "binding": {"tool": "fixture.lookup", "provider": "builtin"}}
    profile = {"endpoint": "http://127.0.0.1:11434", "model": "fixture:latest", "device": "cpu",
               "instructions": "Use result and citation from the approved lookup.", "max_output_tokens": 128,
               "tool_mode": mode}
    task = {"id": "candidate", "idempotency_key": "a" * 64, "scope_hash": "b" * 64, "inputs": {},
            "scope": {"model_profile": profile, "tool_registry": {"lookup": target}, "resources": {"model_calls": 3}}}
    requests = []

    def generate(_service, _session_id, _task_id, view, request, _profile, _opener, _on_delta, **_options):
        body = json.loads(request.data)
        tool_messages = [row for row in body["messages"] if row["role"] == "tool"]
        requests.append({"bytes": len(request.data), "tool_replies": len(tool_messages)})
        calls = []
        answer = ""
        if "tools" in body:
            calls.append({"id": f"lookup-{len(requests)}", "type": "function",
                          "function": {"name": "lookup", "arguments": {"source": "共同來源"}}})
        else:
            prior = {}
            for row in tool_messages:
                returned = json.loads(row["content"])
                if policy and policy["reuse_identical_results"]:
                    if "$same_tool_result_as" in returned:
                        returned = prior[returned["$same_tool_result_as"]]
                    else:
                        returned = returned["value"]
                prior[row["tool_call_id"]] = returned
            assert len(prior) == 2
            assert all(item["result"] == OUTPUT["result"] and item["citation"] == OUTPUT["citation"]
                       for item in prior.values())
            answer = json.dumps({"result": OUTPUT["result"], "citation": OUTPUT["citation"]}, ensure_ascii=False)
        terminal = {"prompt_eval_count": 1, "eval_count": 1, "done_reason": "stop"}
        return answer, terminal, view, len(requests), calls

    path.mkdir()
    with (patch.object(tool_calls, "receipt_path", return_value=path / "receipt.json"),
          patch.object(tool_calls.ToolRoundJournal, "_invoke", return_value=("succeeded", OUTPUT, None, None)),
          patch.object(host_model, "_generate", generate),
          patch.object(host_model, "_running", return_value={}),
          patch.object(host_model, "_device_matches", return_value=True)):
        journal = tool_calls.ToolRoundJournal(path, task, mode)
        body = host_model._request_body(profile, {"arguments": {"source": "請保留來源引文。"}})
        response = host_model._run_model(None, "control", task, {}, body, {"type": "object"}, None, journal, None)
    assert response[-1] and len(requests) == 3
    assert all(tool["outputs"] == OUTPUT for tool in journal.state["tool_requests"].values())
    return {"requests": requests, "total_bytes": sum(row["bytes"] for row in requests),
            "answer": json.loads(response[0]), "journal": str(journal.path)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    policy = {"max_request_bytes": 16_384, "output_fields": {"lookup": ["result", "citation"]}}
    variants = {
        "legacy": trial(args.output / "legacy", None),
        "projection": trial(args.output / "projection", {**policy, "reuse_identical_results": False}),
        "projection_and_repeat_reference": trial(args.output / "deduplicated",
                                                {**policy, "reuse_identical_results": True}),
    }
    initial = variants["legacy"]
    assert all(variant["answer"] == initial["answer"] for variant in variants.values())
    assert variants["projection_and_repeat_reference"]["total_bytes"] < variants["projection"]["total_bytes"]
    assert variants["projection"]["total_bytes"] < initial["total_bytes"]
    for variant in variants.values():
        del variant["answer"]
    with (args.output / "comparison.json").open("x", encoding="utf-8") as handle:
        json.dump({"scope": "local request serialization and deterministic response control",
                   "matching_answer_and_citation": True, "variants": variants}, handle, indent=2)
    print({key: value["total_bytes"] for key, value in variants.items()})


if __name__ == "__main__":
    main()
