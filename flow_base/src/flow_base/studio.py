"""Bridge to the operator's Studio installation, independent of the data workspace."""

import json
import os
import subprocess
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from queue import Empty, Queue
from threading import Lock, Thread

from routinekeel_contracts.domain_assets import content_hash
from routinekeel_contracts.runtime_environment import (
    product_environment,
    python_in,
    workspace_environment,
)

from .execution.process import worker_environment
from .runtime import FlowError

_studio_bridge = ContextVar("studio_bridge", default=None)


def studio_python():
    product = product_environment(sys.prefix)
    if product is not None:
        return python_in(product)
    executable = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    explicit = os.environ.get("ROUTINEKEEL_STUDIO_PYTHON")
    if explicit:
        candidate = Path(explicit)
        if candidate.is_absolute() and candidate.is_file():
            return candidate
        raise FlowError("DEPENDENCY_UNAVAILABLE", "設定的 Studio Python 路徑不存在。")
    root = Path(sys.prefix).resolve().parent
    candidates = [root / "workflow_studio/.studio-venv", root / ".studio-venv"]
    source = Path(__file__).resolve()
    if source.parent.parent.name == "src" and source.parents[2].name == "flow_base":
        candidates.append(source.parents[3] / "workflow_studio/.venv")
    for env in candidates:
        if (env / executable).is_file():
            return env / executable
    raise FlowError(
        "DEPENDENCY_UNAVAILABLE",
        "請先由發行包的 Studio 啟動器準備環境，或指定 ROUTINEKEEL_STUDIO_PYTHON。",
    )


def _studio_command(workspace):
    environment = product_environment(sys.prefix) or workspace_environment(workspace)
    runtime = str(python_in(environment)) if environment else sys.executable
    return [
        str(studio_python()), "-I", "-X", "utf8", "-m", "workflow_studio",
        "--workspace", str(workspace), "--runtime-python", runtime,
    ]


def _exchange_requests(process, requests):
    ready = False
    with process.stdin, process.stdout:
        while (request := requests.get()) is not None:
            payload, reply = request
            try:
                if not ready:
                    greeting = process.stdout.readline()
                    # Older Studio CLIs reject the bridge command before reading a request.
                    if not greeting and process.wait() == 2:
                        reply.put(None)
                        return
                    if json.loads(greeting) != {"protocol": 1}:
                        raise ValueError("Unsupported Studio bridge protocol")
                    ready = True
                process.stdin.write(payload)
                process.stdin.flush()
                response = json.loads(process.stdout.readline())
                if not isinstance(response, dict) or type(response.get("ok")) is not bool:
                    raise ValueError("Invalid Studio bridge response")
                reply.put(response)
            except (OSError, ValueError) as exc:
                reply.put(exc)
                return


class StudioBridge:
    """Own one lazily started Studio subprocess for an MCP connection."""

    def __init__(self, workspace):
        self.workspace = Path(workspace)
        self._lock = Lock()
        self._process = None
        self._legacy = False

    @contextmanager
    def activate(self):
        token = _studio_bridge.set(self)
        try:
            yield
        finally:
            _studio_bridge.reset(token)

    def _start(self):
        self._requests = Queue()
        self._process = subprocess.Popen(
            [*_studio_command(self.workspace), "bridge"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            encoding="utf-8", env=worker_environment(),
        )
        self._thread = Thread(
            target=_exchange_requests, args=(self._process, self._requests), daemon=True
        )
        self._thread.start()

    def _stop(self, *, force=False):
        process = self._process
        if process is None:
            return
        self._process = None
        self._requests.put(None)
        if force and process.poll() is None:
            process.kill()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        self._thread.join(timeout=2)

    def close(self):
        with self._lock:
            self._stop()

    def response(self, operation, payload, timeout):
        with self._lock:
            if self._legacy:
                return None
            if self._process is not None and self._process.poll() is not None:
                self._stop()
            if self._process is None:
                try:
                    self._start()
                except OSError as exc:
                    raise FlowError("STUDIO_UNAVAILABLE", "無法啟動本機 Studio。") from exc
            reply = Queue(maxsize=1)
            self._requests.put((json.dumps([operation, payload]) + "\n", reply))
            try:
                response = reply.get(timeout=timeout)
            except Empty as exc:
                self._stop(force=True)
                raise subprocess.TimeoutExpired(operation, timeout) from exc
            if isinstance(response, Exception):
                self._stop(force=True)
                raise FlowError("STUDIO_UNAVAILABLE", "Studio 未能回報結果，請檢查本機安裝。") from response
            if response is None:
                self._stop()
                self._legacy = True
            return response


def design_preflight(proposal, workspace, *, tool_snapshot=None):
    from .graph.builder import preflight_graph

    if tool_snapshot is None and proposal.get("combined_confirmation"):
        from .graph.capabilities import capability_observation

        tool_snapshot = capability_observation(workspace, refresh=False)
    graph = proposal["graph"]
    if "design_review" in proposal:
        graph = {
            **graph,
            "provenance": {
                **graph["provenance"],
                "design_review": {
                    "details": proposal["design_review"],
                    "sha256": proposal["review_hash"],
                },
                "skill_files": proposal["skill_files"],
                "skill_sources": proposal["skill_sources"],
            },
        }
    readiness = preflight_graph(graph, workspace, tool_snapshot=tool_snapshot)
    first_install = False
    if proposal.get("workflow_submission") and proposal.get("delivery_intent") == "install":
        from .workspace import Workspace

        first_install = graph["workflow"]["id"] not in Workspace(workspace).discover(read_only=True)
    build_gaps = readiness["build_gaps"]
    case_gaps = []
    if first_install:
        case_codes = {"TRIAL_CASES_REQUIRED", "TRIAL_CASE_NOT_EXECUTABLE"}
        case_gaps = [gap for gap in build_gaps if gap["code"] in case_codes]
        build_gaps = [gap for gap in build_gaps if gap["code"] not in case_codes]
    status = readiness["build_status"]
    if first_install and not readiness["gaps"] and not build_gaps:
        status = readiness["status"]
    result = {
        "status": status,
        "blocks_blueprint_export": False,
        "capability_gaps": readiness["gaps"],
        "build_gaps": build_gaps,
        "binding_environment": readiness["binding_environment"],
        **({"synthetic_trial_case_gaps": case_gaps} if case_gaps else {}),
        **({"basic_verification": readiness["basic_verification"]}
           if "basic_verification" in readiness else {}),
    }
    workflow_submission = proposal.get("workflow_submission")
    if workflow_submission:
        from .blueprints.workflow_questions import preview_tools

        result["tools"] = preview_tools(workspace, graph, readiness, tool_snapshot=tool_snapshot)
    lines = ["\n\n### 建置階段預檢（目前環境）"]
    if result["status"] == "ready":
        lines.append("預檢通過。首次安裝會檢查候選套件的隔離載入，成品驗收依所選方式接續。"
                     if first_install else "預檢通過。候選套件建置後，仍須載入臨時工作區實跑驗收案例。")
    else:
        lines.append(
            "目前環境有待處理項目。確認會改變成果或授權的取捨後送交，底座會沿原工作補齊。"
            if workflow_submission else
            "目前環境的建置預檢有待處理項目。請照常校閱和匯出已確認的藍圖，"
            "再於目標工作區解析工具或補齊建置案例，通過後才能試做候選包。"
        )
        for gap in (*result["capability_gaps"], *result["build_gaps"]):
            context = gap.get("node") or (f"案例 {gap['case']}" if "case" in gap else "建置")
            lines.append(f"- {context}｜{gap['reason']}")
    if case_gaps:
        lines.append("如選擇安裝前合成試做，須先補齊案例資料。採實跑補驗時，成品案例於首次安裝後處理。")
    proposal["build_preflight"] = result
    if workflow_submission:
        proposal["build_preflight_guidance"] = {
            "scope": "workflow_finalization",
            "completion_tool": "workflow_design",
            "message": "在同一件工作確認流程並送交定稿，由底座接續綁定與驗證。",
        }
    else:
        proposal["build_preflight_guidance"] = {
            "scope": "candidate_trial",
            "completion_tool": "workflow_design",
            "message": "以工作流進入定稿，確認目前版本後由底座接續工具補強與試做。",
        }
    proposal["display_text"] += "\n".join(lines)
    return readiness


def studio_request(workspace, operation, params):
    evidence_environment = {}
    if operation == "extract_pattern":
        from .graph.installed import installed_graph

        if "source" in params or not isinstance(params.get("workflow_ref"), str):
            raise FlowError("INVALID_CONFIGURATION", "擷取請指定已安裝的 workflow_id@version。")
        params = {**params, "source": installed_graph(workspace, params["workflow_ref"])}
    if operation in {"propose_pattern_improvement", "compare_pattern_improvement"}:
        from .evolution import patterns

        if "evidence" in params or "report" in params:
            raise FlowError("INVALID_CONFIGURATION", "Pattern 改善證據由本機 Runtime 取得。")
        params = dict(params)
        if operation == "propose_pattern_improvement":
            params["evidence"] = patterns.observe(
                workspace,
                params["source_ref"],
                params.pop("feedback_ids"),
                planned=bool(params.get("planned_reason")),
            )
        else:
            state = studio_request(
                workspace, "get_pattern_improvement", {"proposal_id": params["proposal_id"]},
            )
            if params["expected_revision"] != state["revision"]:
                raise FlowError("REVISION_CONFLICT", "改善提案版本已改變。")
            params["report"] = patterns.compare(
                workspace, state, params.pop("candidate_drafts"), params.pop("negative_cases"),
                params.pop("limits", {}),
            )
        evidence_environment["ROUTINEKEEL_STUDIO_EVIDENCE_SHA256"] = content_hash(params)
    payload = json.dumps(params)
    timeout = 350 if operation == "qualify_pattern" else 45
    bridge = _studio_bridge.get()
    try:
        # Runtime evidence is passed in a per-request environment for these operations.
        response = None
        if bridge is not None and bridge.workspace == Path(workspace) and not evidence_environment:
            response = bridge.response(operation, payload, timeout)
        returncode = 0
        if response is None:
            proc = subprocess.run(
                [*_studio_command(workspace), "interview", operation, "--payload", "-"],
                input=payload, encoding="utf-8", capture_output=True, timeout=timeout,
                env=worker_environment() | evidence_environment, check=False,
            )
            returncode = proc.returncode
            response = json.loads(proc.stdout)
        if not response["ok"]:
            raise FlowError(response["error"]["code"], response["error"]["message"])
        if returncode == 0:
            result = response["result"]
            if operation in {
                "prepare_blueprint", "finalize_workflow_design",
                "prepare_workflow_submission",
            }:
                design_preflight(result, workspace)
            if operation in {"get", "status"}:
                stage = result.get("design_progress", {}).get("stage")
                proposal = result.get("blueprint_proposal") or {}
                if stage in {"final_review_required", "workflow_review_required"} or (
                    stage in {"draft_review_required", "decisions_required"} and not proposal.get("workflow_submission")
                ):
                    design_preflight(proposal, workspace)
            return result
    except subprocess.TimeoutExpired as exc:
        raise FlowError(
            "STUDIO_TIMEOUT", "Studio 回覆逾時；請先查詢目前版本，再重送相同請求。"
        ) from exc
    except (ValueError, KeyError, TypeError):
        pass
    raise FlowError("STUDIO_UNAVAILABLE", "Studio 未能回報結果，請檢查本機安裝。")


def studio_terminal(workspace, params, *, operation="stream"):
    args = [
        str(studio_python()),
        "-I",
        "-X",
        "utf8",
        "-m",
        "workflow_studio",
        "--workspace",
        str(workspace),
        "interview",
        operation,
        "--payload",
        json.dumps(params),
    ]
    return subprocess.run(args, env=worker_environment(), check=False).returncode
