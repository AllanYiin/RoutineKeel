"""Measure repeated tool context in a bounded host-model serialization control."""

import argparse
import json
from pathlib import Path
from unittest.mock import patch

from flow_base.adapters import host_model


def observe(rounds):
    requests = []
    tool_content = json.dumps({"sample": "可驗證資料" * 64, "reference": "fixture://artifact"},
                              ensure_ascii=False, separators=(",", ":"))

    class Journal:
        max_rounds = rounds
        context = None

        def __init__(self):
            self.registry = {}
            self.usage = {}

        def begin_model_call(self, _context=None):
            pass

        def end_model_call(self, usage, *, first_delta_ms=None, finish=None):
            self.usage = usage

        def dispatch_tools(self, _calls):
            return [{"role": "tool", "content": tool_content}]

    def generate(_service, _session_id, _task_id, view, request, _profile, _opener, _on_delta, **_options):
        messages = json.loads(request.data)["messages"]
        requests.append({"bytes": len(request.data),
                         "tool_results_included": sum(row["role"] == "tool" for row in messages),
                         "tool_content_utf8_bytes": sum(len(row["content"].encode("utf-8")) for row in messages
                                                        if row["role"] == "tool")})
        assert messages[0]["content"].startswith("保留可核對的資料與引用。")
        calls = [{"function": {"name": "fixture", "arguments": {}}}] if len(requests) < rounds else []
        return "", {"prompt_eval_count": 1, "eval_count": 1, "done_reason": "stop"}, view, 0, calls

    body = {"stream": True, "messages": [{"role": "system", "content": "保留可核對的資料與引用。"},
                                         {"role": "user", "content": "依規格回傳欄位。"}]}
    task = {"id": "control", "scope": {"model_profile": {
        "endpoint": "http://127.0.0.1:11434", "max_output_tokens": 64,
    }}}
    with (patch.object(host_model, "_generate", generate),
          patch.object(host_model, "_running", return_value={}),
          patch.object(host_model, "_device_matches", return_value=True)):
        result = host_model._run_model(None, "control", task, {}, body, {"type": "object"}, None, Journal(), None)
    assert result[-1] and len(requests) == rounds
    assert [row["tool_results_included"] for row in requests] == list(range(rounds))
    return {"rounds": requests, "total_bytes": sum(row["bytes"] for row in requests),
            "cumulative_tool_results": sum(row["tool_results_included"] for row in requests)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = {"scope": "deterministic loopback-free serialization control", "four_rounds": observe(4),
            "eight_rounds": observe(8)}
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    print({key: value["cumulative_tool_results"] for key, value in data.items() if key.endswith("rounds")})


if __name__ == "__main__":
    main()
