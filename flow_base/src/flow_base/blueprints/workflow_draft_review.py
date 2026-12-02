"""Bind an initial process review to its graph, Mermaid diagram, and user reply."""

import hashlib
from itertools import chain, islice

from ..runtime import FlowError, digest
from .source import require

DRAFT_SECTIONS = ("scope", "process", "acceptance")
DRAFT_APPROVALS = {
    "是", "確認流程", "確認初稿", "確認這一版流程", "確認這版流程", "同意這版流程",
    "初稿可進入定稿", "yes", "approve draft", "approve process",
}


def diagram_hash(diagram):
    return hashlib.sha256(diagram.encode("utf-8")).hexdigest()


def saved_projection(proposal, view):
    record_key = {"draft": "draft_design", "final": "design_review"}[view]
    return (proposal or {}).get(record_key, {}).get("projection")


def projection_summary(projection):
    needs_pages = len(projection["nodes"]) > 20 or any(
        node["node_path"].count("/") >= 2 for node in projection["nodes"]
    )
    return {
        **{key: projection[key] for key in ("graph_sha256", "projection_sha256", "projection_version", "view")},
        "node_count": len(projection["nodes"]),
        "edge_count": len(projection["edges"]),
        "subflow_count": len(projection["subflows"]),
        "read_operation": "review_diagram",
        "paged_review": needs_pages,
    }


def projection_page(state, body):
    view = body.get("view", "draft")
    limit = body.get("limit", 20)
    cursor = body.get("cursor")
    output = body.get("format", "projection")
    require(view in ("draft", "final") and output in ("projection", "mermaid")
            and type(limit) is int and 1 <= limit <= 60,
            "流程圖校閱查詢參數不符。")
    projection = saved_projection(state.get("proposal"), view)
    require(projection is not None, "此版沒有結構化流程圖，請先準備新版或查看既有校閱圖。")
    scope = {
        "work_id": state["work_id"], "revision": state["revision"], "view": view,
        "projection_sha256": projection["projection_sha256"],
    }
    if output == "mermaid":
        require(not ({"cursor", "limit"} & body.keys()), "完整 Mermaid 不接受分頁參數。")
        proposal = state["proposal"]
        source = proposal["draft_design"]["diagram"] if view == "draft" else proposal["design_review"]["final_diagram"]
        return {
            **projection_summary(projection), **scope,
            "mermaid_markdown": f"```mermaid\n{source}\n```", "diagram_sha256": diagram_hash(source),
        }
    offset = 0
    if cursor is not None:
        if (not isinstance(cursor, dict) or cursor.keys() != scope.keys() | {"offset"}
                or type(cursor["revision"]) is not int
                or any(cursor[key] != value for key, value in scope.items())):
            raise FlowError("REVISION_CONFLICT", "流程圖游標不屬於目前工作、視圖或版次。")
        offset = cursor["offset"]
    lists = tuple(projection[key] for key in ("nodes", "edges", "subflows"))
    total = sum(map(len, lists))
    require(type(offset) is int and 0 <= offset <= total, "流程圖游標位置無效。")
    stream = chain.from_iterable(
        ({"type": category, "item": row} for row in rows)
        for category, rows in zip(("node", "edge", "subflow"), lists, strict=True)
    )
    items = list(islice(stream, offset, offset + limit))
    page = {**scope, "offset": offset, "items": items}
    end = offset + len(items)
    return {
        **projection_summary(projection), **page, "page_sha256": digest(page),
        "next_cursor": {**scope, "offset": end} if end < total else None,
    }


def draft_scope(proposal):
    graph = proposal["graph"]
    # Attaching implementation sources can increment the draft revision without changing the process.
    workflow = {key: value for key, value in graph["workflow"].items() if key != "revision"}
    projection = saved_projection(proposal, "draft")
    if projection:
        shown = {"projection": {
            key: value for key, value in projection.items()
            if key not in {"graph_sha256", "projection_sha256"}
        }}
    else:
        shown = {"diagram": proposal["draft_design"]["diagram"]}
    return digest({
        "graph": {**graph, "workflow": workflow}, "decisions": proposal["decisions"],
        **shown,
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
    stored = saved_projection(proposal, "draft")
    return {
        **body, "revision": state["revision"], "scope_hash": draft_scope(proposal),
        **({"projection_sha256": stored["projection_sha256"]} if stored else {}),
    }


def require_draft_confirmation(state):
    if not state.get("draft_confirmation") or not state.get("proposal"):
        raise FlowError("INVALID_CONFIGURATION", "請先展示並確認目前初稿的 Mermaid 流程圖。",
                        design_stage="draft_review_required")
