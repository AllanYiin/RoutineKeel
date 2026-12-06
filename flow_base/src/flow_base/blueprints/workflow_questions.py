"""Host-neutral questions and scope proofs for workflow finalization."""

from ..runtime import FlowError, digest
from . import binding_options
from .completion_cases import case_review, case_rows
from .source import require


def preview_tools(workspace, graph, readiness, *, tool_snapshot=None):
    decisions = {row["node"]: row for row in readiness.get("portable_decisions", [])}
    gaps = []
    if readiness["gaps"]:
        from .completion import _capability_gap

        gaps = [_capability_gap(item, decisions.get(item["node"], {}), {}, {}, [])
                for item in readiness["gaps"]]
        for gap in gaps:
            gap["scope_hash"] = digest(gap)
        binding_options.describe(workspace, graph, {"offline": False}, gaps, tool_snapshot=tool_snapshot)
    plan = binding_options.binding_plan(gaps, {}, decisions.values())
    return {
        "tool_selection": plan["tool_selection"],
        "research_required": plan["research_required"],
        "automatic_work": plan["automatic_work"],
        **({"optional_review": plan["optional_review"]} if "optional_review" in plan else {}),
        "available_bindings": {
            node: {key: binding[key] for key in ("provider", "tool", "version", "resources") if key in binding}
            for node, binding in readiness.get("bindings", {}).items()
        },
    }


def _question(work_id, key, kind, prompt, facts, **presentation):
    scope_hash = digest([key, facts])
    return {
        "question_id": f"{key}:{digest([work_id, scope_hash])[:24]}",
        "key": key, "kind": kind, "scope_hash": scope_hash, "prompt": prompt, **presentation,
    }


def tool_option_scope(choice):
    selectable = [option for option in choice["options"] if option.get("selectable", True)]
    return [choice["contract"], selectable]


def reviewed_questions(workspace, state, proposal):
    work_id = state["work_id"]
    tools = proposal["build_preflight"]["tools"]
    questions = []
    for choice in tools["tool_selection"]:
        contract, selectable = tool_option_scope(choice)
        if not selectable:
            continue
        node = choice["node"]
        questions.append(_question(
            work_id, f"tool:{node}", "choice", f"請選擇「{node}」的工具方案。",
            [contract, selectable], contract=contract, options=selectable,
            recommended_id=choice.get("recommended_option_id"),
        ))
    rows = case_rows(proposal["graph"], {})
    if state["intent"] == "install" and any(row["intent"] is not None for row in rows):
        installed = workspace.discover(read_only=True)
        options = [{"id": "synthetic_trial", "label": "先用合成案例試做再安裝"}]
        if proposal["graph"]["workflow"]["id"] not in installed:
            options.append({"id": "observe_runtime", "label": "先安裝，於實際執行時驗收"})
        cases = [row["intent"] for row in rows]
        questions.append(_question(
            work_id, "case_strategy", "choice", "這些案例要在何時驗收？", [cases, options],
            options=options, recommended_id=options[-1]["id"], cases=case_review(rows, [])["cases"],
            cases_hash=digest(cases), required=len(options) == 1,
        ))
    questions.append(_question(
        work_id, "submit_for_finalization", "yes_no", "是否將這一版流程送交工作流定稿？",
        [proposal["proposal_id"], proposal["review_hash"], state["intent"]],
    ))
    return questions


def collect_answers(state, previous, answers):
    require(isinstance(answers, list) and 0 < len(answers) <= len(state["questions"]),
            "請提供這次實際回答的題目。")
    questions = {row["question_id"]: row for row in state["questions"]}
    recorded = dict(previous)
    seen = set()
    for answer in answers:
        require(isinstance(answer, dict) and set(answer) <= {
            "question_id", "scope_hash", "user_text", "value", "message_ref",
        } and isinstance(answer.get("question_id"), str),
                "請提供有效的題目識別碼。")
        question = questions.get(answer["question_id"])
        if question is None or question["scope_hash"] != answer.get("scope_hash"):
            raise FlowError("REVISION_CONFLICT", "這一題或其範圍已變更，請先重讀目前題目。")
        require(question["key"] not in seen, "同一題只可回覆一次。")
        seen.add(question["key"])
        user_text = answer.get("user_text")
        require(isinstance(user_text, str) and 0 < len(user_text.strip()) <= 4000,
                "請轉交使用者實際回覆。")
        message_ref = answer.get("message_ref")
        require(message_ref is None or isinstance(message_ref, str) and 0 < len(message_ref.strip()) <= 300,
                "對話訊息參照無效。")
        value = answer.get("value")
        if question["kind"] == "yes_no":
            require(type(value) is bool, "請以是或否回覆。")
        elif question["kind"] == "choice":
            require(any(item["id"] == value for item in question["options"]), "請使用目前提供的選項。")
        else:
            require(isinstance(value, str) and value.strip(), "請填入文字內容。")
        recorded[question["key"]] = {
            "question_id": question["question_id"], "scope_hash": question["scope_hash"],
            "value": value, "user_text": user_text,
            **({"message_ref": message_ref} if message_ref else {}),
        }
    return recorded


def confirmed_choices(questions, recorded):
    choices = []
    for row in questions:
        if row.get("required") is False and row["key"] not in recorded:
            continue
        answer = recorded[row["key"]]
        choice = {**answer, "key": row["key"]}
        if "cases_hash" in row:
            choice["cases_hash"] = row["cases_hash"]
        else:
            selected = next(option for option in row["options"] if option["id"] == answer["value"])
            choice["selection_hash"] = digest([row["contract"], selected])
            choice["title"] = selected["title"]
        choices.append(choice)
    return choices
