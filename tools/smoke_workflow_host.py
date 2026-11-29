"""Exercise an actual coding host's MCP tool calls with a local synthetic model."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from time import sleep
from urllib.parse import urlsplit


def _fixture_answer(question, value, user_text):
    return {"question_id": question["question_id"], "scope_hash": question["scope_hash"],
            "value": value, "user_text": user_text}


class Fixture:
    def __init__(self, workspace, graph, review, runtime_python, *, complete_journey=False):
        self.workspace = workspace
        self.graph = graph
        self.review = review
        self.runtime_python = str(runtime_python)
        self.result = {}
        self.calls = []
        self.phase = 0
        self.work_id = None
        self.execution_id = None
        self.queue_worker = None
        self.run_id = None
        self.workflow_ref = None
        self.finalized_revision = None
        self.complete_journey = complete_journey
        self.question_types = set()
        self.share = None
        self.pause_after_submission = False
        self.handoff = None
        self.tool_inventory = []
        self.requests = []

    def next(self, request):
        tools = {}
        offered = request.get("tools") or []
        if len(self.requests) < 8:
            self.requests.append({
                "phase": self.phase, "tool_count": len(offered),
                "routinekeel_advertised": any("routinekeel" in row.get("name", "") for row in offered),
            })
        for tool in offered:
            name = tool.get("name", "")
            if "routinekeel" not in name:
                continue
            if tool.get("type") == "namespace":
                for member in tool.get("tools") or []:
                    if member.get("name"):
                        tools[member["name"]] = (member["name"], name)
            else:
                tools[name.rsplit("__", 1)[-1]] = (name, None)
        if not self.tool_inventory:
            self.tool_inventory = [
                {"type": tool.get("type"), "name": tool.get("name"),
                 "members": [item.get("name") for item in tool.get("tools", [])]}
                for tool in (request.get("tools") or []) if "routinekeel" in tool.get("name", "")
            ]
        if self.phase < (14 if self.complete_journey else 12) and "workflow_design" not in tools:
            return None
        for message in request.get("messages", []):
            content = message.get("content", [])
            if not isinstance(content, list):
                continue
            for block in content:
                if block.get("type") == "tool_result":
                    self._remember(block.get("content"))
        for block in request.get("input", []):
            if block.get("type") == "function_call_output":
                self._remember(block.get("output"))

        if self.pause_after_submission and self.phase == 8:
            if self.result.get("work_id") != self.work_id or self.result.get("status") not in {"finalizing", "finalized"}:
                raise ValueError("The first host did not return the accepted finalization work.")
            self.handoff = {"work_id": self.work_id, "revision": self.result["revision"],
                            "status": self.result["status"]}
            return None

        selected = "workflow_design"
        advance = True
        if self.phase == 0:
            call = {"operation": "host_contract"}
        elif self.phase == 1:
            if self.result.get("fallback") != "chat_text":
                raise ValueError("The host did not deliver the local question contract.")
            call = {"operation": "start", "payload": {
                "name": "宿主連線測試", "task": self.graph["workflow"]["goal"], "request_id": "host-smoke",
                "presentation": "conversation",
                **({"intent": "install"} if self.complete_journey else {}),
            }}
        elif self.phase == 2:
            self.work_id = self.result["work_id"]
            call = {"operation": "questions", "work_id": self.work_id,
                    "payload": {"domains": ["goal"]}}
        elif self.phase == 3:
            question = self.result["questions"][0]
            if question["kind"] != "text":
                raise ValueError("The design question must allow a text response.")
            self.question_types.add(question["kind"])
            call = {"operation": "reply", "work_id": self.result["work_id"], "payload": {
                "expected_revision": self.result["revision"], "request_id": "fixture-answer",
                "user_text": self.graph["workflow"]["goal"],
                "replies": [{"domain": "goal", "question_id": question["question_id"]}],
            }}
        elif self.phase == 4:
            call = self._design("prepare", graph=self.graph, design={"rules": "保留原文"})
        elif self.phase == 5:
            proposal = self.result["proposal"]
            if not proposal["mermaid_markdown"].startswith("```mermaid\n"):
                raise ValueError("The host did not receive a Mermaid draft.")
            call = self._design(
                "confirm_draft", user_text="確認流程", proposal_id=proposal["proposal_id"],
                shown_diagram_sha256=proposal["draft_diagram_sha256"],
                shown_sections={name: values["sha256"] for name, values in proposal["review_sections"].items()},
            )
        elif self.phase == 6:
            call = self._design("review", review=self.review(self.result["proposal"]))
        elif self.phase == 7:
            proposal = self.result["proposal"]
            questions = {question["key"]: question for question in self.result["questions"]}
            confirmation = questions["submit_for_finalization"]
            if confirmation["kind"] != "yes_no":
                raise ValueError("The finalization question must be yes or no.")
            self.question_types.add(confirmation["kind"])
            answers = [_fixture_answer(confirmation, True, "是")]
            if self.complete_journey:
                strategy = questions["case_strategy"]
                option = next((row for row in strategy["options"] if row["id"] == "synthetic_trial"), None)
                if strategy["kind"] != "choice" or option is None:
                    raise ValueError("The case strategy must offer a synthetic trial choice.")
                self.question_types.add(strategy["kind"])
                answers.append(_fixture_answer(strategy, option["id"], option["label"]))
            call = self._design(
                "submit_for_finalization", decision="approve", user_text="是",
                proposal_id=proposal["proposal_id"], review_hash=proposal["review_hash"],
                shown_diagram_sha256=proposal["final_diagram_sha256"],
                shown_sections={name: values["sha256"] for name, values in proposal["review_sections"].items()},
                answers=answers,
            )
        elif self.phase == 8 and self.result.get("status") != "finalized":
            if self.result.get("finalization", {}).get("status") == "needs_input":
                raise ValueError("The test workflow is blocked during finalization.")
            if self.result.get("next_action") == "advance":
                call = {"operation": "advance", "work_id": self.work_id, "payload": {
                    "expected_revision": self.result["revision"],
                    "request_id": f"resume-trial-{self.calls.count('advance')}",
                }}
            else:
                call = {"operation": "status", "work_id": self.work_id}
            advance = False
            sleep(0.8)
        elif self.phase == 8:
            if self.result.get("work_id") != self.work_id:
                raise ValueError("Finalization completed under a different work ID.")
            self.workflow_ref = self.result["finalized"]["reference"]
            self.finalized_revision = self.result["revision"]
            if self.complete_journey and self.result["finalization"]["status"] != "installed":
                raise ValueError("The requested installation did not complete.")
            source = self.workspace / "input.json"
            source.write_text('{"inputs":{"text":"host smoke"}}', encoding="utf-8")
            selected, call = "plan_workflow", {"workflow_id": self.workflow_ref, "source": str(source)}
        elif self.phase == 9:
            action = self.result["plan"]["next_actions"][0]
            selected, call = action["tool"], action["arguments"]
        elif self.phase == 10:
            self.execution_id = self.result["execution_id"]
            self.queue_worker = subprocess.Popen([
                self.runtime_python, "-I", "-X", "utf8", "-m", "flow_base",
                "--workspace", str(self.workspace), "queue-worker", "--once",
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            selected, call = "get_workflow_status", {"execution_id": self.execution_id}
        elif self.phase == 11 and self.result.get("status") != "succeeded":
            if self.result.get("status") in {"failed", "cancelled", "interrupted"}:
                raise ValueError("The fixture workflow did not complete.")
            selected, call = "get_workflow_status", {"execution_id": self.execution_id}
            advance = False
            sleep(0.8)
        elif self.phase == 11:
            self.run_id = self.result["run_id"]
            selected, call = "get_workflow_result", {"execution_id": self.execution_id}
        elif self.complete_journey and self.phase == 12:
            if self.result.get("status") != "succeeded" or not self.result.get("result_available"):
                raise ValueError("The completed run has no results.")
            call = {"operation": "preview_share", "work_id": self.work_id,
                    "payload": {"destination": "shares/workflow.zip"}}
        elif self.complete_journey and self.phase == 13:
            if self.result.get("workflow") != self.workflow_ref or self.result.get("skills") != {}:
                raise ValueError("The share preview did not match the fixture version.")
            call = {"operation": "export_share", "work_id": self.work_id, "payload": {
                "expected_revision": self.finalized_revision, "request_id": "fixture-share",
                "destination": "shares/workflow.zip", "scope_hash": self.result["scope_hash"],
                "approved_skills": [], "user_text": "確認匯出分享",
            }}
        elif self.complete_journey and self.phase == 14:
            archive = self.workspace / "shares" / "workflow.zip"
            if (self.result.get("status") != "exported" or not archive.is_file()
                    or hashlib.sha256(archive.read_bytes()).hexdigest() != self.result.get("archive_sha256")):
                raise ValueError("No verified share archive was returned by the host.")
            self.share = {"relative_path": "shares/workflow.zip", "sha256": self.result["archive_sha256"]}
            return None
        else:
            return None
        if selected not in tools:
            raise ValueError(f"The host did not advertise {selected}.")
        tool, namespace = tools[selected]
        self.calls.append(call.get("operation", selected))
        self.phase += int(advance)
        return tool, call, namespace

    def _design(self, operation, **payload):
        return {"operation": operation, "work_id": self.work_id, "payload": {
            "expected_revision": self.result["revision"], "request_id": operation, **payload,
        }}

    def _remember(self, content):
        if isinstance(content, list):
            for block in content:
                self._remember(block)
            return
        if isinstance(content, dict):
            if content.get("ok") is True:
                self.result = content["result"]
            else:
                for key in ("text", "content", "structuredContent", "output"):
                    if key in content:
                        self._remember(content[key])
            return
        if isinstance(content, str):
            try:
                body = json.loads(content)
            except ValueError:
                start = content.find("{")
                if start < 0:
                    return
                try:
                    body, _ = json.JSONDecoder().raw_decode(content[start:])
                except ValueError:
                    return
            if isinstance(body, (list, dict)):
                self._remember(body)


def anthropic_events(number, result):
    message = {
        "id": f"msg_rk{number}", "type": "message", "role": "assistant", "content": [],
        "model": "rk-local-fixture", "stop_reason": None, "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }
    if result:
        name, payload, _ = result
        content = {"type": "tool_use", "id": f"toolu_rk{number}", "name": name, "input": {}}
        delta = {"type": "input_json_delta", "partial_json": json.dumps(payload, ensure_ascii=False)}
    else:
        content = {"type": "text", "text": ""}
        delta = {"type": "text_delta", "text": "RoutineKeel MCP fixture completed."}
    return [
        {"type": "message_start", "message": message},
        {"type": "content_block_start", "index": 0, "content_block": content},
        {"type": "content_block_delta", "index": 0, "delta": delta},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use" if result else "end_turn",
                                            "stop_sequence": None}, "usage": {"output_tokens": 1}},
        {"type": "message_stop"},
    ]


def openai_events(number, result):
    response_id = f"resp_rk{number}"
    item_id = f"item_rk{number}"
    created = {"id": response_id, "object": "response", "status": "in_progress", "output": []}
    if result:
        name, payload, namespace = result
        item = {"type": "function_call", "id": item_id, "name": name,
                "call_id": f"call_rk{number}", "arguments": json.dumps(payload, ensure_ascii=False),
                **({"namespace": namespace} if namespace else {})}
        empty = {**item, "arguments": "", "status": "in_progress"}
        delta = {"type": "response.function_call_arguments.delta", "item_id": item_id,
                 "output_index": 0, "delta": item["arguments"]}
    else:
        content = {"type": "output_text", "text": "RoutineKeel MCP fixture completed.", "annotations": []}
        item = {"type": "message", "id": item_id, "role": "assistant", "content": [content]}
        empty = {**item, "content": [], "status": "in_progress"}
        delta = {"type": "response.output_text.delta", "item_id": item_id,
                 "output_index": 0, "content_index": 0, "delta": content["text"]}
    done = {**item, "status": "completed"}
    return [
        {"type": "response.created", "response": created},
        {"type": "response.output_item.added", "output_index": 0, "item": empty},
        delta,
        {"type": "response.output_item.done", "output_index": 0, "item": done},
        {"type": "response.completed", "response": {**created, "status": "completed", "output": [done], "usage": {
            "input_tokens": 1, "output_tokens": 1, "total_tokens": 2,
            "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0},
        }}},
    ]


def build_command(host, config, workspace, url, profile):
    env = dict(os.environ)
    cli = shutil.which(host + ".cmd") or shutil.which(host)
    if not cli:
        raise ValueError(f"{host} is unavailable")
    message = "This isolated fixture exercises RoutineKeel using synthetic user turns."
    if host == "claude":
        env.pop("ANTHROPIC_AUTH_TOKEN", None)
        env.update(
            ANTHROPIC_BASE_URL=url, ANTHROPIC_API_KEY="routinekeel-local-fixture",
            CLAUDE_CONFIG_DIR=str(profile), DISABLE_NONESSENTIAL_TRAFFIC="1", ENABLE_TOOL_SEARCH="false",
        )
        return [cli, "--bare", "--strict-mcp-config", "--mcp-config", str(config), "--model",
                "rk-local-fixture", "--permission-mode", "dontAsk", "--allowedTools",
                "mcp__routinekeel__*", "--max-turns", "100", "-p", message,
                "--output-format", "stream-json", "--verbose"], env
    env["ROUTINEKEEL_FIXTURE_KEY"] = "routinekeel-local-fixture"
    source = json.loads(config.read_bytes())["mcpServers"]["routinekeel"]
    server = "mcp_servers.routinekeel_smoke_fixture"
    overrides = {
        "model_provider": "routinekeel_fixture",
        "model_providers.routinekeel_fixture.name": "RoutineKeel local fixture",
        "model_providers.routinekeel_fixture.base_url": url + "/v1",
        "model_providers.routinekeel_fixture.env_key": "ROUTINEKEEL_FIXTURE_KEY",
        "model_providers.routinekeel_fixture.wire_api": "responses",
        "features.plugins": False,
        "features.remote_plugin": False,
        "apps._default.enabled": False,
        "tool_output_token_limit": 12000,
        f"{server}.command": source["command"],
        f"{server}.args": source["args"],
        f"{server}.required": True,
        f"{server}.startup_timeout_sec": 60,
        f"{server}.default_tools_approval_mode": "approve",
        f"{server}.enabled_tools": [
            "workflow_design", "plan_workflow", "submit_workflow",
            "get_workflow_status", "get_workflow_result",
        ],
    }
    for name, value in source.get("env", {}).items():
        overrides[f"{server}.env.{name}"] = value
    user_config = Path.home() / ".codex/config.toml"
    if user_config.is_file():
        with user_config.open("rb") as stream:
            settings = tomllib.load(stream)
        for name in settings.get("mcp_servers", {}):
            overrides[f"mcp_servers.{json.dumps(name)}.enabled"] = False
            overrides[f"mcp_servers.{json.dumps(name)}.url"] = "http://127.0.0.1:9/mcp"
    flags = [part for name, value in overrides.items()
             for part in ("-c", f"{name}={json.dumps(value)}")]
    return [cli, *flags, "exec", "--ephemeral", "--json", "--skip-git-repo-check",
            "--sandbox", "workspace-write", "--cd", str(workspace), "--model", "gpt-5", message], env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--host", choices=("claude", "codex"), default="claude")
    parser.add_argument("--runtime-python", type=Path, default=Path(sys.executable))
    parser.add_argument("--studio-python", type=Path)
    parser.add_argument("--complete-journey", action="store_true", help="Also answer the case strategy, install, and export a share ZIP")
    parser.add_argument("--handoff-to", choices=("claude", "codex"), help="Resume the accepted work through a second host")
    args = parser.parse_args()
    if args.handoff_to == args.host:
        parser.error("The second host must differ from the first")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    workspace = output / "workspace"
    workspace.mkdir(exist_ok=True)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
    from conftest import workflow_design_review
    from test_graph_builder import data_graph

    graph = data_graph()
    graph["workflow"]["goal"] = "用合成資料確認本機工作流入口"
    graph["quality_contract"]["success_criteria"] = ["回傳原文和大寫"]
    runtime_python = args.runtime_python.absolute()
    if not runtime_python.is_file():
        parser.error("The test runtime Python is unavailable")
    if args.studio_python:
        studio_python = args.studio_python.absolute()
        if not studio_python.is_file():
            parser.error("The test Studio Python is unavailable")
        os.environ["ROUTINEKEEL_STUDIO_PYTHON"] = str(studio_python)
    fixture = Fixture(workspace, graph, workflow_design_review.__wrapped__(workspace), runtime_python,
                      complete_journey=args.complete_journey)
    errors = []
    request_numbers = iter(range(1, 1000))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_POST(self):
            path = urlsplit(self.path).path
            if path.endswith("/count_tokens"):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"input_tokens":1}')
                return
            if path not in ("/v1/messages", "/v1/responses"):
                self.send_error(404)
                return
            try:
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                result = fixture.next(request)
                factory = anthropic_events if path == "/v1/messages" else openai_events
                events = factory(next(request_numbers), result)
            except (KeyError, TypeError, ValueError) as error:
                errors.append(str(error))
                self.send_error(400)
                return
            payload = "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    config = output / "mcp.json"
    config.write_text(json.dumps({"mcpServers": {"routinekeel": {
        "command": str(runtime_python),
        "args": ["-I", "-X", "utf8", "-m", "flow_base", "--workspace", str(workspace), "mcp-stdio"],
        "env": {"ROUTINEKEEL_STUDIO_PYTHON": os.environ["ROUTINEKEEL_STUDIO_PYTHON"]}
        if "ROUTINEKEEL_STUDIO_PYTHON" in os.environ else {},
    }}}), encoding="utf-8")
    hosts = [args.host, args.handoff_to] if args.handoff_to else [args.host]
    results = {}
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            for host in hosts:
                fixture.pause_after_submission = bool(args.handoff_to and host == args.host)
                profile = output / (f"profile-{host}" if args.handoff_to else "profile")
                profile.mkdir(exist_ok=True)
                command, env = build_command(host, config, workspace, f"http://127.0.0.1:{server.server_port}", profile)
                result = subprocess.run(
                    command, cwd=workspace, env=env, capture_output=True, timeout=360, check=False,
                )
                results[host] = result.returncode
                prefix = f"{host}-" if args.handoff_to else ""
                (output / (prefix + "events.jsonl")).write_bytes(result.stdout)
                (output / (prefix + "stderr.log")).write_bytes(result.stderr)
                if result.returncode != 0:
                    break
                if fixture.pause_after_submission:
                    if fixture.handoff is None:
                        errors.append("The first host exited before returning the handoff checkpoint.")
                        break
                    fixture.result = {}
        finally:
            server.shutdown()
            worker.join()
    if fixture.queue_worker is not None:
        fixture.queue_worker.wait(timeout=20)
    outputs = next(workspace.glob(".finalized/**/artifacts/results.json"), None)
    result_values = json.loads(outputs.read_bytes()) if outputs else {}
    report = {
        "host": "Claude Code" if args.host == "claude" else "Codex",
        "model": "synthetic loopback fixture", "exit_code": result.returncode,
        **({"hosts": results, "handoff": fixture.handoff} if args.handoff_to else {}),
        "runtime_python": str(runtime_python),
        "calls": fixture.calls, "work_id": fixture.work_id, "run_id": fixture.run_id,
        "workflow": fixture.workflow_ref, "outputs": result_values, "faults": errors,
        "question_types": sorted(fixture.question_types), "share": fixture.share,
        "tool_inventory": fixture.tool_inventory[:30],
        "requests": fixture.requests,
        "passed": len(results) == len(hosts) and all(code == 0 for code in results.values())
        and fixture.run_id is not None and not errors
        and result_values == {"original": "host smoke", "upper": "HOST SMOKE"}
        and (not args.complete_journey or (fixture.share is not None
                                         and fixture.question_types == {"text", "choice", "yes_no"})),
    }
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
