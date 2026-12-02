"""Bind an initial process review to its graph, Mermaid diagram, and user reply."""

import hashlib

from ..runtime import FlowError, digest
from .source import require

DRAFT_SECTIONS = ("scope", "process", "acceptance")
DRAFT_APPROVALS = {
    "是", "確認流程", "確認初稿", "確認這一版流程", "確認這版流程", "同意這版流程",
    "初稿可進入定稿", "yes", "approve draft", "approve process",
}


def diagram_hash(diagram):
    return hashlib.sha256(diagram.encode("utf-8")).hexdigest()


def draft_scope(proposal):
    graph = proposal["graph"]
    # Attaching implementation sources can increment the draft revision without changing the process.
    workflow = {key: value for key, value in graph["workflow"].items() if key != "revision"}
    return digest({
        "graph": {**graph, "workflow": workflow}, "decisions": proposal["decisions"],
        "diagram": proposal["draft_design"]["diagram"],
    })


def confirmed_draft(state, body):
    proposal = state.get("proposal")
    require(state["status"] == "drafting" and proposal and "design_review" not in proposal,
            "請先準備並展示目前的 Mermaid 初稿。")
    require(set(body) == {"proposal_id", "shown_diagram_sha256", "shown_sections", "user_text"},
            "初稿確認須提供提案、Mermaid、已展示章節與使用者實際回覆。")
    shown_sections = {name: proposal["review_sections"][name]["sha256"] for name in DRAFT_SECTIONS}
    if (body["proposal_id"] != proposal["proposal_id"]
            or body["shown_diagram_sha256"] != diagram_hash(proposal["draft_design"]["diagram"])
            or body["shown_sections"] != shown_sections):
        raise FlowError("REVISION_CONFLICT", "初稿校閱範圍已更新，請重新展示目前 Mermaid 與校閱章節。")
    user_text = body["user_text"]
    approvals = DRAFT_APPROVALS | {f"確認 studio 第 {state['revision']} 版草稿"}
    require(isinstance(user_text, str) and user_text.strip().rstrip("。！.!").strip().casefold() in approvals,
            "請轉交使用者明確同意本版初稿的回覆，例如「確認流程」。")
    return {**body, "revision": state["revision"], "scope_hash": draft_scope(proposal)}


def require_draft_confirmation(state):
    if not state.get("draft_confirmation") or not state.get("proposal"):
        raise FlowError("INVALID_CONFIGURATION", "請先展示並確認目前初稿的 Mermaid 流程圖。",
                        design_stage="draft_review_required")
