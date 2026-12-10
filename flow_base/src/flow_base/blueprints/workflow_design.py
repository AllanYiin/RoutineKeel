"""Coordinate Studio review, binding, and executable delivery in one local job."""

import base64
import hashlib
import json
import re
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta

from routinekeel_contracts.approval import is_finalization_approval

from ..runtime import FlowError, digest
from ..studio import design_preflight, studio_request
from . import finalization_worker, installer
from .completion_store import CompletionStore
from .finalized_versions import (
    get_version,
    publish,
    release_reservation,
    reserve,
    version_records,
)
from .source import require
from .workflow_draft_review import (
    DRAFT_SECTIONS,
    confirmed_draft,
    diagram_hash,
    draft_scope,
    projection_page,
    projection_summary,
    require_draft_confirmation,
    saved_projection,
)
from .workflow_questions import collect_answers, confirmed_choices, reviewed_questions
from .workflow_source_import import OPERATIONS as SOURCE_IMPORT_OPERATIONS
from .workflow_source_import import prepare_imported_source, source_import

WORK_ID = re.compile(r"design_[a-f0-9]{32}")
RECOVERY_ID = re.compile(r"completion_[a-f0-9]{32}")
STUDIO_WRITES = {
    "prepare": "prepare_workflow_draft",
    "review": "prepare_workflow_submission",
    "reply": "reply_batch",
    "attach": "attach",
}


def _tool_inventory(snapshot):
    tools, observed = snapshot
    fields = ("source_id", "server", "version", "provider_tool", "host_transport", "input_schema", "output_schema",
              "available", "allowed", "permissions", "side_effect", "receipt_id")
    return {
        "tool_observation": observed,
        "configured_tools": [
            {"name": name, **{key: row[key] for key in fields if key in row}}
            for name, row in sorted(tools.items())
        ],
    }


def _host_contract(workspace):
    from .host_skill import (
        DIAGRAM_NAME,
        DIAGRAM_SECTION,
        DOCUMA_NAME,
        DOCUMA_SECTION,
        LOADER_NAME,
        LOADER_SECTION,
        builtin_skill_index,
        skill_index,
    )

    text = {"type": "string"}
    return {
        "host_skill": skill_index("design"),
        "diagram_skill": builtin_skill_index(DIAGRAM_NAME, DIAGRAM_SECTION),
        "document_skill": builtin_skill_index(DOCUMA_NAME, DOCUMA_SECTION),
        "skill_loader": builtin_skill_index(LOADER_NAME, LOADER_SECTION),
        "server": {
            "name": "routinekeel", "transport": "stdio", "command": sys.executable,
            "args": ["-m", "flow_base", "--workspace", str(workspace.root), "mcp-stdio"],
        },
        "question_types": ["choice", "yes_no", "text"], "fallback": "chat_text",
        "reply_source": "actual_user_message",
        "conversation_presentation": "Pass presentation=conversation when starting a host-guided job.",
        "operations": {
            "skill_section": (
                "Load the current stage through Documa using payload.section from host_skill.sections. "
                "Use diagram_skill.section, document_skill.section or skill_loader.section to load each entry, "
                "and optional payload.member for a relative reference."
            ),
            "start": (
                "name, task, presentation, request_id. intent defaults to install in the current workspace. "
                "Use intent=build when the user asks to stop at a verified candidate."
            ),
            "versions": "workflow_id for the current installed version and verified local candidates",
            "start_update": "workflow_id of the currently installed workflow, optional name/task, and request_id",
            "questions": "work_id, optional domains",
            "reply": "text response with question_id, domain, and the actual user_text",
            "prepare": (
                "Read the design section and the built-in Mermaid skill before drafting or revising. "
                "Before the first display, use diagram_labels.steps (step path) and diagram_labels.ports "
                "(port or field ID) for meaningful names in the user's language, Traditional Chinese by default. "
                "Use product and file-format names as written. Name base tasks when their business action belongs "
                "in the draft. Check the displayed node labels, data links, branch conditions and failure exits "
                "against the graph before showing it. "
                "Declare typed collection inputs and outputs. Translate already stated business facts into "
                "collection_requirements (preview_in_input_order, group_size, named_checks, "
                "total_starts_at_first, item_failure) where applicable. Use the returned draft when a "
                "collection_rewrite is present. Ask only about business rules such as partial delivery. "
                "Prepare the workflow before tool planning. For user revisions, continue the saved Mermaid "
                "in the same work, keep unchanged steps and connections, and set reopen_draft=true. Show the "
                "full current flowchart and all draft sections, highlighting the changes."
            ),
            "confirm_draft": "Record a separate process decision when one is needed before final review.",
            "plan_tools": (
                "Use preview_only=true to read existing local bindings and tool catalog evidence before approval. "
                "Pass argument_mapping={step: path} to see typed sources for one selected tool. "
                "Use the returned scope_hash and choices to propose mappings; the same object in prepare "
                "updates the current draft for review. Never complete a missing field with invented data. "
                "Use collection_advice=true to preview candidate parallelism and its binding evidence."
            ),
            "review": (
                "Prepare final Mermaid with bindings, glossary, base steps, error handling, acceptance "
                "and the delivery scope in review_sections.scope. Use combined_confirmation=true to present "
                "the process, choices and delivery scope for one actual approval."
            ),
            "review_section": "read by work_id, section, offset and optional pinned revision before showing its hash",
            "review_bundle": "Read once by work_id and optional revision. It includes the complete final diagram, "
                             "review summary, section details and the matching submission fields.",
            "review_diagram": "Read a pinned semantic diagram page or request format=mermaid for its full source.",
            "answer": "question_id, scope_hash, value, and actual user_text",
            "submit_for_finalization": "Use submit_for_finalization_example with current review values and the actual reply.",
            "status": "work_id for the current decisions, unresolved work and evidence",
            "revise": "Revise a blocked finalization in the same work; use reopen_draft=true for user feedback.",
            "history": "Use limit and after_revision for a compact revision index. Reuse through_revision across pages. Read one saved snapshot with revision.",
            "resolve": "work_id, finalization_revision, action, and required scoped evidence. Use refresh_environment after repairing a tool or adapter prerequisite.",
            "preview_install": "work_id for a finalized release or a pending build to continue as a first installation",
            "install": "work_id, expected_revision, request_id, preview scope_hash, and actual installation approval",
            "rollback_update": "work_id, expected_revision, request_id, active update scope_hash, and actual rollback approval",
            "preview_rollback": "installed workflow_id and optional target_version reachable through update receipts",
            "rollback": "same workflow_id and target_version, scope_hash and exact rollback confirmation",
            "preview_share": "work_id and destination ZIP inside the selected workspace",
            "export_share": "work_id, work revision, preview scope_hash, approved_skills, and actual user_text",
            "import_share": "archive inside the receiving workspace, intent, and request_id",
            "import_workflow": "older workflow design ZIP inside the workspace, intent, and request_id",
            "preview_import_source": "Read n8n JSON or Paradoxism pseudocode from a workspace-relative path with format and request_id.",
            "apply_import_source": "Open an editable design with import_id, expected_revision, report_sha256 and request_id.",
            "prepare_imported_source": "Prepare the qualified single-item n8n mapping in its linked work. Use work_id, expected_revision, report_sha256 and request_id, then present the draft for ordinary approval.",
            "import_source_status": "Read the saved redacted review and linked work by import_id.",
            "cancel_import_source": "Cancel an unopened review by import_id, expected_revision, report_sha256 and request_id.",
            "preview_import_bindings": "show the receiving workspace's bindings, gaps and questions for the imported work",
            "confirm_import_bindings": "expected_revision, request_id, preview scope_hash, actual user_text and local answers",
            "preview_purge": "workflow_id or design work_id and optional extra_files for the deletion scope",
            "purge": "same selector and extra_files, scope_hash and the exact confirmation from preview_purge",
        },
        "host_only_tools": "The connected host provides its authorized tools and returns evidence.",
        "design_delivery": (
            "For a workflow intended for routine use, keep following the original work_id through installation "
            "or update activation. Report design delivery complete and offer routine execution when status "
            "returns design_stage=ready_to_run. status=finalized records the verified version. "
            "If installation is pending or blocked, report that stage and follow next_action or finalization.update. "
            "For intent=build, design_stage=candidate_verified is the requested candidate delivery."
        ),
        "trial_evidence": (
            "Before requesting new trial material or reporting a design blocker, check the original work's status, "
            "timeline, and any production receipts and outputs already available for this work. Verify the source, "
            "inputs and output integrity. Reuse matching evidence and propose fixtures for isolated replay of "
            "previously generated results. Continue the eligible steps and identify only the unresolved checks "
            "needed to finish the requested installation."
        ),
        "formal_execution": (
            "Use the managed case and bound workflow for formal work. When blocked, follow next_action "
            "on the original work. Report setup while installation is pending, queued only after a submission "
            "receipt, and running only with runtime execution evidence. Never run a substitute directly from "
            "the host or present its output as formal."
        ),
        "prepare_example": {
            "expected_revision": 1, "request_id": "prepare-text-example",
            "diagram_labels": {
                "steps": {"copy": "保留原文"},
                "ports": {"text": "原文", "source": "待處理原文", "result": "交付原文"},
            },
            "graph": {
                "blueprint_schema_version": 2,
                "workflow": {"id": "example_text", "goal": "回傳輸入文字", "revision": 1, "version": "1.0.0"},
                "inputs": {"text": text},
                "nodes": [{
                    "id": "copy", "kind": "task", "capability": "text.copy", "capability_version": "1",
                    "inputs": {"source": {"source": "input://text", "port": text}},
                    "outputs": {"result": text}, "permissions": [], "side_effect": "none",
                }],
                "outputs": {"result": "artifact://copy/result"}, "provenance": {},
                "quality_contract": {
                    "success_criteria": ["回傳輸入文字"],
                    "golden_cases": [{"inputs": {"text": "範例"}, "expected": {"result": "範例"}}],
                },
            },
            "design": {"rules": "保留原文"},
        },
        "confirm_draft_example": {
            "operation": "confirm_draft", "work_id": "<work_id from prepare>",
            "payload": {
                "expected_revision": 2, "request_id": "confirm-draft-example",
                "proposal_id": "<proposal.proposal_id>",
                "shown_diagram_sha256": "<proposal.draft_diagram_sha256>",
                "shown_sections": {name: f"<{name} SHA-256>" for name in DRAFT_SECTIONS},
                "user_text": "<actual approval of the displayed draft process>",
            },
        },
        "review_fields": {
            "policy": {"mode": "deliver_then_refine", "scope": "驗收範圍",
                       "critical_steps": {"copy": {"machine": [{
                           "id": "fixture", "output": "result", "evaluator": "equals", "expected": "範例",
                       }]}}},
            "skills": {}, "glossary": {}, "tool_locations": {"copy": "local_runtime"},
            "step_decisions": {"copy": {"purpose": "回傳文字", "completion": "有具名 result",
                                       "critical": True, "rationale": "驗收原文"}},
            "variables": "依 plan_tools 回傳的 variables 逐項填寫。",
        },
        "submit_for_finalization_example": {
            "operation": "submit_for_finalization",
            "work_id": "<work_id from review>",
            "payload": {
                "expected_revision": 4,
                "request_id": "submit-workflow-example",
                "proposal_id": "<proposal.proposal_id>",
                "review_hash": "<proposal.review_hash>",
                "shown_diagram_sha256": "<proposal.final_diagram_sha256>",
                "shown_sections": {
                    "scope": "<scope SHA-256>", "process": "<process SHA-256>",
                    "implementation": "<implementation SHA-256>", "acceptance": "<acceptance SHA-256>",
                },
                "decision": "approve",
                "user_text": "<actual user reply>",
                "answers": [{
                    "question_id": "<current yes_no question_id>", "scope_hash": "<current question scope_hash>",
                    "value": True, "user_text": "<actual user reply>",
                }],
            },
        },
        "submission_instructions": (
            "Use review_bundle to present the complete diagram, summary and expandable section details in one review. "
            "Submit the returned diagram and section fingerprints. "
            "Collect the actual reply after showing this final review, including the local delivery scope. "
            "Use decision=approve with a true yes_no answer or decision=decline with a false yes_no answer. "
            "Put question_id and scope_hash only inside answers entries. Include actual replies to pending choice questions "
            "using their selected option IDs, or record those replies first with answer. Never treat example text as a reply."
        ),
    }


def _save(store, current, changes, request_id, request_hash, *, handoff=None, receipt_slot=None):
    return store.save({
        **current, **changes,
        "revision": current.get("revision", 0) + 1,
        "updated_at": datetime.now(UTC).isoformat(),
    }, request_id, request_hash, handoff=handoff, receipt_slot=receipt_slot)


def _save_approval(store, state, approval, request_id, request_hash, *, field, changes=None):
    evidence = {"scope_hash": approval["scope_hash"], "user_reply_sha256": digest(approval["user_text"])}
    if "projection_sha256" in approval:
        evidence["projection_sha256"] = approval["projection_sha256"]
    if proof := approval.get("host_approval"):
        evidence["host_approval"] = proof
    if field == "installation_approval":
        evidence.update(build_id=state["finalized"]["build_id"], package_sha256=approval["archive_sha256"])
    if field == "installation_intent_approval":
        evidence.update(workspace=approval["workspace"], source_id=approval["source_id"], intent="install")
    scope, intent, _ = store.begin_handoff(
        state["work_id"], request_id, request_hash, stage="design." + field, evidence=evidence,
    )
    parents = [intent]
    if state.get("handoff_receipt_id"):
        parents.append(state["handoff_receipt_id"])
    return _save(store, state, {**(changes or {}), field: approval}, request_id, request_hash,
                 handoff=(scope, parents, evidence), receipt_slot=field)


def _design_host_approval(service, state, operation, request_hash, user_text):
    if service.user_turn_source is None:
        return {}
    from ..core.conversation_cases import cases_for

    proof = cases_for(service).attest(
        "workflow_design." + operation, state["work_id"],
        {"revision": state["revision"], "request_sha256": request_hash}, user_text,
    )
    return {"host_approval": proof}


def _studio_handoff(service, store, work_id, request_id, request_hash, operation, params, *, accepted_at=None):
    require("_handoff" not in params, "交接收據由底座保存。")
    scope, intent, accepted_at = store.begin_handoff(
        work_id, request_id, request_hash, stage="design.studio",
        evidence={"operation": operation, "studio_request_sha256": digest([operation, params])},
        accepted_at=accepted_at,
    )
    context = {key: scope[key] for key in ("work_id", "operation_key", "input_sha256")}
    result = studio_request(service.workspace.root, operation, {**params, "_handoff": {
        **context, "parent_receipt_id": intent,
    }})
    receipt = result.pop("handoff_receipt", None)
    if not isinstance(receipt, dict) or receipt.get("issuer") != "studio":
        raise FlowError("HANDOFF_RESULT_UNAVAILABLE", "Studio 原結果缺少可核對的交接收據。")
    if (receipt.get("project_id") != (params.get("project_id") or result.get("project_id"))
            or type(receipt.get("studio_revision")) is not int
            or receipt.get("studio_revision_id") != f"{receipt.get('project_id')}:{receipt.get('studio_revision')}"
            or not re.fullmatch(r"[a-f0-9]{64}", str(receipt.get("studio_revision_sha256")))):
        raise FlowError("HANDOFF_RESULT_UNAVAILABLE", "Studio 交接收據的專案或版次不符。")
    evidence = {key: receipt[key] for key in ("project_id", "studio_revision_id", "studio_revision_sha256")}
    if accepted_at is not None:
        evidence["accepted_at"] = accepted_at
    parents = [intent]
    if receipt.get("status") == "committed":
        if (receipt.get("schema_version") != 1 or receipt.get("stage") != "studio." + operation
                or receipt.get("parent_receipt_ids") != parents
                or any(receipt.get(key) != value for key, value in context.items())
                or not re.fullmatch(r"receipt_[a-f0-9]{32}", str(receipt.get("receipt_id")))):
            raise FlowError("HANDOFF_RESULT_UNAVAILABLE", "Studio 收據與原設計交接不符。")
        parents.append(receipt["receipt_id"])
        evidence["studio_receipt_id"] = receipt["receipt_id"]
    elif receipt.get("status") == "legacy_link":
        evidence["studio_evidence"] = "legacy_link"
    else:
        raise FlowError("HANDOFF_RESULT_UNAVAILABLE", "Studio 原結果尚未確認。")
    return result, receipt["studio_revision"], (scope, parents, evidence)


def _finalization_attempt(state, request_id, accepted_at):
    return {
        "request_id": request_id,
        "approved_revision": state["revision"],
        "scope_hash": state["proposal"]["review_hash"],
        "accepted_at": accepted_at,
        "deadline_at": (
            datetime.fromisoformat(accepted_at) + timedelta(minutes=10)
        ).isoformat(),
    }

def _finalization_timing(state, installation=None, *, now=None):
    attempt = state.get("finalization_attempt")
    if attempt is None:
        return {}
    result = {
        **attempt,
        "approval_receipt_id": (state["approval_receipts"].get("finalization_submission")
                                or state["approval_receipts"]["finalization"]),
    }
    deadline = datetime.fromisoformat(attempt["deadline_at"])
    installed_at = ((installation or {}).get("handoff_receipt") or {}).get("created_at")
    if installed_at is not None:
        result["installed_at"] = installed_at
        result["deadline_missed"] = datetime.fromisoformat(installed_at) > deadline
    else:
        result["deadline_missed"] = (now or datetime.now(UTC)) >= deadline
    if result["deadline_missed"]:
        result["deadline_reason"] = "INSTALLATION_DEADLINE_MISSED"
    return {"finalization_attempt": result}


def _public(state):
    public = {key: value for key, value in state.items()
              if key not in {"source_id", "completion_request", "completion_id", "handoff_receipt_id",
                              "approval_receipts", "delivery_review", "finalization_job", "async_finalization",
                              "finalization_job_error", "finalization_host_dispatch", "pending_installation"}}
    if "finalized" in public:
        public["finalized"] = {key: value for key, value in public["finalized"].items() if key != "draft_id"}
    proposal = state.get("proposal")
    preparing = proposal and state["status"] in {"drafting", "needs_review"}
    if preparing:
        is_final_review = "design_review" in proposal
        kind = "final" if is_final_review else "draft"
        diagram = proposal["design_review"]["final_diagram"] if is_final_review else proposal["draft_design"]["diagram"]
        diagram_fields = {f"{kind}_diagram_sha256": diagram_hash(diagram),
                          "mermaid_markdown": f"```mermaid\n{diagram}\n```"}
        projection = saved_projection(proposal, kind)
        if projection is not None:
            diagram_fields["diagram_projection"] = projection_summary(projection)
        paged = (state.get("presentation") == "conversation"
                 and diagram_fields.get("diagram_projection", {}).get("paged_review", False))
        if paged:
            diagram_fields.pop("mermaid_markdown")
        public["design_stage"] = (
            "final_review_required" if is_final_review else
            "tool_selection" if state.get("draft_confirmation") else "draft_review_required"
        )
        public["proposal"] = {**proposal, **diagram_fields}
        if is_final_review:
            public["review_bundle"] = {"operation": "review_bundle", "work_id": state["work_id"],
                                       "payload": {"revision": state["revision"]}}
    if state.get("presentation") == "conversation":
        if preparing:
            sections = {}
            remaining = 16000 if is_final_review else 0
            for name, section in proposal["review_sections"].items():
                if not is_final_review and name not in DRAFT_SECTIONS:
                    continue
                text = section["display_text"]
                length = len(text.encode("utf-8"))
                row = {key: section[key] for key in ("title", "sha256")}
                if length <= remaining:
                    row["display_text"] = text
                    remaining -= length
                else:
                    row["read_operation"] = "review_section"
                sections[name] = row
            public["proposal"] = {
                key: proposal[key] for key in (
                    "proposal_id", "review_hash", "revision", "skill_sources", "open_design_domains",
                    "build_preflight", "build_preflight_guidance", "combined_confirmation",
                ) if key in proposal
            }
            public["proposal"].update(diagram_fields)
            public["proposal"]["review_sections"] = sections
            if is_final_review:
                if not paged:
                    public["proposal"]["final_diagram"] = diagram
            else:
                fields = () if paged else ("diagram",)
                if not paged or state.get("draft_confirmation"):
                    fields += ("steps",)
                if state.get("draft_confirmation"):
                    fields += ("variables", "tools", "research_requests", "next_questions")
                public["proposal"]["draft_design"] = {
                    key: proposal["draft_design"][key] for key in fields
                }
        elif proposal:
            public.pop("proposal")
    return public


def _observed_revision(store, state, revision):
    require(type(revision) is int and 1 <= revision <= state["revision"], "設計版本查詢參數不符。")
    snapshot = store.observe_revision(state["work_id"], revision)
    require(snapshot is not None, "找不到這個設計版本。")
    return snapshot


def _review_bundle(state):
    proposal = state.get("proposal") or {}
    final = proposal.get("design_review") or {}
    sections = proposal.get("review_sections") or {}
    require(final.get("final_diagram") and sections and proposal.get("review_hash"), "此版尚無可校閱的工作流定稿。")
    work_id, revision = state["work_id"], state["revision"]
    diagram = final["final_diagram"]
    scope = json.loads(sections["scope"]["display_text"])
    acceptance = json.loads(sections["acceptance"]["display_text"])
    process = json.loads(sections["process"]["display_text"])
    implementation = json.loads(sections["implementation"]["display_text"])
    return {
        "work_id": work_id, "revision": revision, "mermaid_markdown": f"```mermaid\n{diagram}\n```",
        "summary": {
            "scope": scope,
            "recovery": process.get("失敗或中斷後的處理"),
            "human_review": process.get("人工校閱"),
            "tools_and_permissions": implementation.get("工具配置及權限"),
            "resource_and_cost": acceptance.get("資源與費用"),
            "quality_and_cases": acceptance.get("品質契約及驗收案例"),
        },
        "sections": {
            name: {**details, "read_operation": "review_section",
                   "arguments": {"work_id": work_id, "payload": {"revision": revision, "section": name}}}
            for name, details in sections.items()
        },
        "questions": state.get("questions", []), "answers": state.get("answers", {}),
        "submission": {"expected_revision": revision, "proposal_id": proposal["proposal_id"],
                       "review_hash": proposal["review_hash"], "shown_diagram_sha256": diagram_hash(diagram),
                       "shown_sections": {name: details["sha256"] for name, details in sections.items()}},
    }


def _read_history(store, state, body):
    if body.keys() == {"revision"}:
        return _public(_observed_revision(store, state, body["revision"]))
    after = body.get("after_revision", 0)
    through = body.get("through_revision", state["revision"])
    limit = body.get("limit", 10)
    require(set(body) <= {"after_revision", "through_revision", "limit"}
            and type(after) is int and type(through) is int and 0 <= after <= through <= state["revision"]
            and type(limit) is int and 1 <= limit <= 50, "設計歷史查詢參數不符。")
    rows = store.history_revisions(state["work_id"], after, through, limit + 1)
    page = rows[:limit]
    return {"work_id": state["work_id"], "through_revision": through, "revisions": page,
            "next_after_revision": page[-1]["revision"] if len(rows) > limit else None}


def _start_completion(service, state):
    from ..evolution.proposals import from_design
    from .collection_trial import seal_rewrite
    from .completion import completion

    reserve(service.workspace, state["version_reference"], state["work_id"])
    origin = {"workflow_design_id": state["work_id"], "confirmed_choices": state["confirmed_choices"]}
    if state.get("async_finalization"):
        origin["foreach_binding"] = True
    if pending := state.get("pending_installation"):
        origin["pending_installation_receipt_id"] = pending["handoff_receipt"]["receipt_id"]
    if scope := seal_rewrite(service, state):
        origin["collection_rewrite_scope"] = scope
    if finalization_receipt := state.get("approval_receipts", {}).get("finalization"):
        origin["finalization_receipt_id"] = finalization_receipt
    previous = CompletionStore(service.workspace.runtime).observe(state["completion_id"])
    if previous is not None and previous["draft_id"] == state["source_id"]:
        return service.blueprint_completion("status", state["completion_id"])
    if not pending:
        from_design(service, state)
    if previous is not None:
        preview = service.blueprint_completion("preview_revision", state["completion_id"], {
            "draft_id": state["source_id"],
        })
        return completion(service, "submit", state["completion_id"], {
            "action": "adopt_revision", "draft_id": state["source_id"], "scope_hash": preview["scope_hash"],
            "user_text": state["confirmation_text"], "request_id": digest([state["work_id"], state["source_id"]]),
            "expected_revision": previous["revision"],
        }, origin=origin)
    return completion(service, "start", payload={
        "draft_id": state["source_id"],
        "request_id": state["completion_request"],
        "intent": state["intent"],
    }, origin=origin)


def _studio_submission(service, store, state, body, recorded, choices, host_approval, request_id, request_hash):
    work_id = state["work_id"]
    approved, studio_revision, handoff = _studio_handoff(
        service, store, work_id, request_id, request_hash, "confirm_workflow_submission",
        {**body, "project_id": state["project_id"], "expected_revision": state["studio_revision"],
         "request_id": request_id},
        accepted_at=(state.get("finalization_attempt") or {}).get("accepted_at"),
    )
    if host_approval:
        scope, parents, evidence = handoff
        handoff = (scope, parents, {**evidence, **host_approval})
    if accepted := state.get("approval_receipts", {}).get("finalization_submission"):
        scope, parents, evidence = handoff
        handoff = (scope, [*parents, accepted], evidence)
    if approved["status"] == "declined":
        return {"status": "drafting", "proposal": None, "studio_revision": studio_revision,
                "questions": [], "answers": recorded}, handoff
    source_id = installer.recover_embedded_draft(
        service.workspace, base64.b64decode(approved["archive_data"], validate=True), approved["sha256"],
        graph_hash=approved.get("graph_sha256"),
    )
    completion_request = f"workflow-finalization:{work_id}"
    workflow = state["proposal"]["graph"]["workflow"]
    return {
        "status": "finalizing", "source_id": source_id,
        "completion_request": completion_request,
        "completion_id": "completion_" + digest(completion_request)[:32],
        "version_reference": f"{workflow['id']}@{workflow['version']}",
        "studio_revision": studio_revision,
        "answers": recorded, "confirmed_choices": choices,
        "confirmation_text": body["user_text"],
    }, handoff


def _queue_finalization_job(store, state, operation, payload, request_id, request_hash, **changes):
    require(not state.get("finalization_job"), "請先完成或取消目前的定稿作業。")
    job = {"id": digest([operation, request_hash]), "operation": operation, "payload": payload,
           "request_id": request_id, "request_hash": request_hash, "launches": 0}
    return _save(store, state, {"finalization_job": job, **changes}, request_id, request_hash)


def _launch_finalization(service, store, state):
    job = state["finalization_job"]
    if finalization_worker.alive(job):
        return state
    # The accepted work is durable even if the local process cannot start.
    try:
        process = finalization_worker.launch(service.workspace, state["work_id"], job["id"])
        progress = {**job, **process, "launches": job["launches"] + 1, "failure": None}
    except (FlowError, OSError) as exc:
        progress = {**job, "pid": None, "started_at": None, "launches": job["launches"] + 1,
                    "failure": {"code": getattr(exc, "code", "FINALIZATION_WORKER_UNAVAILABLE"),
                                "message": "本機定稿程序啟動失敗。"}}
    return _save(store, state, {"finalization_job": progress},
                 f"internal:finalization-launch:{job['id']}:{progress['launches']}", job["request_hash"])


def _accept_finalization(service, store, state, body, recorded, choices, host_approval,
                         request_id, request_hash, received_at):
    work_id = state["work_id"]
    evidence = {"scope_hash": state["proposal"]["review_hash"],
                "user_reply_sha256": digest(body["user_text"]), **host_approval}
    scope, parent, accepted_at = store.begin_handoff(
        work_id, request_id, request_hash, stage="design.finalization_submission", evidence=evidence,
        accepted_at=received_at,
    )
    job = {"id": digest(["submit", request_hash]), "operation": "submit", "request_id": request_id,
           "request_hash": request_hash, "launches": 0,
           "payload": {"body": body, "recorded": recorded, "choices": choices, "host_approval": host_approval}}
    state = _save(store, state, {
        "status": "finalizing", "async_finalization": True, "finalization_job": job, "source_id": None,
        "finalization_job_error": None, "finalization_host_dispatch": None, "answers": recorded,
        "confirmation_text": body["user_text"],
        "finalization_attempt": _finalization_attempt(state, request_id, accepted_at),
    }, request_id, request_hash, handoff=(scope, [parent], {**evidence, "accepted_at": accepted_at}),
        receipt_slot="finalization_submission")
    return _view(service, store, _launch_finalization(service, store, state), observing=True)


def _legacy_pending_scope(store, state, request_id):
    """Use the archived approval when an older first-install job is resumed."""
    approval = state.get("approval_receipts", {}).get("finalization")
    if (state.get("async_finalization") or state["status"] != "finalizing" or state["intent"] != "install"
            or state.get("base_version") or not state.get("source_id") or not approval):
        return {}
    completion = store.observe(state["completion_id"])
    if (not completion or completion["draft_id"] != state["source_id"] or completion["status"] != "needs_input"
            or (completion.get("origin") or {}).get("workflow_design_id") != state["work_id"]
            or (completion.get("case_strategy") or {}).get("mode") != "observe_runtime"):
        return {}
    with closing(store.runtime.connect()) as db:
        recorded = db.execute(
            "SELECT created_at FROM handoff_receipts WHERE receipt_id=? AND work_id=? AND status='committed'",
            (approval, state["work_id"]),
        ).fetchone()
    if recorded is None:
        return {}
    attempt = _finalization_attempt(state, request_id, recorded["created_at"])
    return {"async_finalization": True, "finalization_attempt": {**attempt, "timing_source": "legacy_committed_approval"}}


def _publish_completion(service, store, state, completion):
    if state.get("pending_installation") and (completion.get("installation") or {}).get("readiness", {}).get("status") != "ready":
        return state
    if (state["status"] != "finalizing" or completion["draft_id"] != state.get("source_id")
            or completion["status"] not in {"verified", "installed", "needs_update", "install_blocked"}
            and not (completion["status"] == "needs_input" and completion.get("trial", {}).get("phase") == "install"
                     and completion.get("candidate", {}).get("status") == "verified")):
        return state
    version = publish(service.workspace, completion, state["work_id"],
                      check_live=completion["status"] not in {"install_blocked", "needs_input"})
    return _save(store, state, {"status": "finalized", "finalized": version},
                 f"internal:version:{version['build_id']}", digest(version))


def publish_async_finalization(service, completion):
    work_id = (completion.get("origin") or {}).get("workflow_design_id")
    if not work_id:
        return
    store = CompletionStore(service.workspace.runtime)
    state = store.observe(work_id)
    if state and state.get("async_finalization") and state["status"] == "finalizing":
        with service.workspace.runtime.state_lock("workflow-design:" + work_id, timeout=10):
            current = store.read(work_id, read_only=True)
            _publish_completion(service, store, current, completion)


def run_finalization_job(service, work_id, job_id):
    runtime = service.workspace.runtime
    store = CompletionStore(runtime)
    design_lock = "workflow-design:" + work_id

    def current_job():
        state = store.read(work_id, read_only=True)
        job = state.get("finalization_job") or {}
        if job.get("id") == job_id and state["status"] in {"finalizing", "finalized"}:
            return state, job
        return None, None

    with runtime.state_lock("workflow-finalization-job:" + work_id, timeout=0):
        with runtime.state_lock(design_lock, timeout=10):
            state, job = current_job()
        if job is None:
            return
        try:
            if job["operation"] == "submit" and not state.get("source_id"):
                changes, handoff = _studio_submission(
                    service, store, state, **job["payload"], request_id=job["request_id"], request_hash=job["request_hash"],
                )
                require(changes["status"] == "finalizing", "Studio 未接受已核對的定稿答覆。")
                with runtime.state_lock(design_lock, timeout=10):
                    state, job = current_job()
                    if job is None:
                        return
                    state = _save(store, state, changes, f"internal:finalization-source:{job_id}",
                                  job["request_hash"], handoff=handoff, receipt_slot="finalization")
            if job["operation"] in {"submit", "advance"} and state["status"] == "finalizing":
                from .pending_install import (
                    attach_pending_receipt,
                    install_pending,
                    pending_candidate,
                )

                reserve(service.workspace, state["version_reference"], work_id)
                candidate = pending_candidate(service, state)
                if candidate is not None:
                    with runtime.state_lock(design_lock, timeout=10):
                        state, job = current_job()
                        if job is None:
                            return
                        installation = install_pending(service, state, candidate)
                        state = _save(store, state, {"pending_installation": installation},
                                      f"internal:pending-install:{candidate['build_id']}", job["request_hash"])
                if state.get("pending_installation"):
                    attach_pending_receipt(runtime, state)
            if job["operation"] == "resolve":
                payload = job["payload"]
                result = service.blueprint_completion(payload["operation"], state["completion_id"], payload["body"])
            else:
                result = _operate_completion(service, state, work_id, "advance", job["request_id"])
            with runtime.state_lock(design_lock, timeout=10):
                state, job = current_job()
                if job is not None:
                    latest = store.observe(state["completion_id"])
                    if latest:
                        state = _publish_completion(service, store, state, latest)
                    _save(store, state, {"finalization_job": None, "finalization_job_error": None,
                                         "finalization_host_dispatch": (result or {}).get("host_dispatch")},
                          f"internal:finalization-result:{job_id}", job["request_hash"])
        except (FlowError, OSError, ValueError) as exc:
            from ..diagnostics import redact

            with runtime.state_lock(design_lock, timeout=10):
                state, job = current_job()
                if job is not None:
                    failure = {"code": getattr(exc, "code", type(exc).__name__), "message": redact(str(exc))[:1000]}
                    changes = {"finalization_job": {**job, "pid": None, "started_at": None, "failure": failure}}
                    if job["operation"] == "resolve" and failure["code"] != "BUSY":
                        changes = {"finalization_job": None, "finalization_job_error": failure}
                    _save(store, state, changes,
                          f"internal:finalization-error:{job_id}:{job['launches']}", job["request_hash"])


def _view(service, store, state, completion=None, *, observing=False):
    view = _public(state)
    pending = state.get("pending_installation")
    view.update(_finalization_timing(state, pending))
    if (job := state.get("finalization_job")) and state["status"] in {"finalizing", "finalized"}:
        active = finalization_worker.alive(job)
        view["finalization_progress"] = {"operation": job["operation"], "status": "running" if active else "queued"}
        view["finalization"] = {"status": "preparing" if active else "queued", "revision": 0}
        if failure := job.get("failure"):
            view["finalization_progress"].update(status="blocked", **failure)
        if not active and state["status"] in {"finalizing", "finalized"}:
            view["next_action"] = "advance"
    elif failure := state.get("finalization_job_error"):
        view["finalization_progress"] = {"status": "blocked", **failure}
    if pending and state["status"] == "finalizing":
        view["design_stage"] = "installed_awaiting_binding"
        view.setdefault("finalization", {"status": "preparing", "revision": 0})["installation"] = pending
    if state["status"] == "needs_binding_confirmation":
        return {**view, "next_action": "preview_import_bindings"}
    if state.get("imported_archive_sha256") and not state.get("confirmation_text"):
        return view
    if not state.get("source_id"):
        return view
    try:
        if completion is None:
            completion = service.blueprint_completion("status", state["completion_id"])
    except FlowError as exc:
        if store.observe(state["completion_id"]) is None:
            if job and finalization_worker.alive(job):
                return view
            return {**view, "next_action": "advance", "message": str(exc)}
        completion = service.blueprint_completion("status", state["completion_id"])
    if completion["draft_id"] != state["source_id"]:
        return {**view, "next_action": "advance"}
    install_blocked = completion["status"] == "install_blocked" or (
        completion["status"] == "needs_input" and completion.get("trial", {}).get("phase") == "install"
        and completion.get("candidate", {}).get("status") == "verified"
    )
    if state["status"] == "finalizing" and (
        install_blocked or completion["status"] in {"verified", "installed", "needs_update"}
    ):
        if state.get("async_finalization"):
            if not state.get("finalization_job"):
                view["next_action"] = "advance"
        elif observing:
            with service.workspace.runtime.state_lock("workflow-design:" + state["work_id"], timeout=10):
                return _view(service, store, store.read(state["work_id"], read_only=True))
        else:
            state = _publish_completion(service, store, state, completion)
            view = _public(state)
    installation = completion.get("installation")
    view.update(_finalization_timing(state, installation if (installation or {}).get("handoff_receipt") else pending))
    evidence = {
        key: completion[key] for key in (
            "status", "revision", "gaps", "binding_plan", "binding_progress", "case_review",
            "case_strategy", "trial_progress", "installation", "update", "adapter_development", "host_dispatch",
            "basic_verification", "capability_observation", "binding_environment",
        ) if key in completion
    }
    if dispatch := state.get("finalization_host_dispatch"):
        evidence["host_dispatch"] = dispatch
    if pending and (evidence.get("installation") or {}).get("readiness", {}).get("status") != "ready":
        if evidence.get("installation"):
            evidence["activation"] = evidence["installation"]
        evidence["installation"] = pending
    if job and finalization_worker.alive(job) and evidence["status"] == "needs_input":
        evidence["status"] = "preparing"
    elif state.get("async_finalization") and evidence["status"] == "needs_input" and any(
        item["status"] == "pending" for item in evidence.get("binding_progress", [])
    ):
        view["next_action"] = "advance"
    candidate = completion.get("candidate") or {}
    if rewrite := (candidate.get("evidence") or {}).get("collection_rewrite"):
        from ..efficiency.collection_parallel import trial_recommendation

        evidence["collection_rewrite"] = rewrite
        evidence["collection_parallel"] = trial_recommendation(service.workspace, candidate, rewrite)
    if state.get("rollback"):
        evidence.update(status="rolled_back", rollback=state["rollback"])
    elif evidence.get("installation", {}).get("status") == "updated":
        from ..package_updates import rolled_back_receipt

        if rolled_back_receipt(service.workspace, evidence["installation"]["update_id"]):
            evidence["installation"] = {**evidence["installation"], "status": "rolled_back"}
            evidence["status"] = "rolled_back"
            if "update" in evidence:
                evidence["update"] = {**evidence["update"], "phase": "rolled_back", "action": None}
    elif state["status"] == "finalized" and (install_blocked or (
        state.get("installation_approval") and completion["status"] in {"verified", "installing"}
    )):
        view["next_action"] = "advance"
    if completion["status"] == "verified":
        evidence["installation"] = {"status": "pending" if state.get("installation_approval") else "not_requested"}
    if scope := evidence.get("installation", {}).get("capability_acceptance"):
        from ..graph.execution_evidence import progress

        evidence["capability_acceptance"] = progress(
            service.workspace.runtime, scope["plan_sha256"], scope["required_nodes"], scope.get("equivalent_nodes")
        )
    if state["status"] == "finalizing" and evidence.get("trial_progress", {}).get("worker_alive") is False:
        view["next_action"] = "advance"
    if (state["status"] == "finalizing" and state.get("installation_intent_approval")
            and completion.get("intent") == "build"):
        view["next_action"] = "advance"
    if state["status"] in {"finalizing", "finalized"}:
        if evidence["status"] == "installed" and state["status"] == "finalized":
            version = state["finalized"]
            active = service.workspace.discover(read_only=True).get(version["workflow_id"])
            view["design_stage"] = (
                "ready_to_run" if active and active.manifest.version == version["version"]
                else "installation_inactive"
            )
        elif evidence["status"] == "rolled_back":
            view["design_stage"] = "installation_inactive"
        elif pending and state["status"] == "finalizing":
            still_binding = any(
                gap["kind"] == "capability" and gap["code"] not in {"BINDING_NEEDS_QUALIFICATION", "WAITING_FOR_OTHER_BINDINGS"}
                for gap in evidence.get("gaps", [])
            )
            view["design_stage"] = ("installed_awaiting_binding" if still_binding
                                    else "installed_awaiting_verification")
        elif install_blocked:
            view["design_stage"] = "installation_blocked"
        elif completion["status"] == "needs_update":
            view["design_stage"] = "update_pending"
        elif completion["status"] == "installing" or state.get("installation_approval"):
            view["design_stage"] = "installation_pending"
        elif completion["status"] == "verified":
            view["design_stage"] = "candidate_verified"
        else:
            view["design_stage"] = "finalizing"
    return {**view, "finalization": evidence}


def _preview_install(service, state):
    if state["status"] == "finalizing" and state["intent"] == "build":
        completion = CompletionStore(service.workspace.runtime).observe(state["completion_id"])
        require(completion and completion["draft_id"] == state["source_id"]
                and completion["intent"] == "build" and completion["status"] in {"needs_input", "ready_for_trial"},
                "請沿原工作取得可續作的候選補強狀態。")
        require(completion["workflow_id"] not in service.workspace.discover(read_only=True),
                "此操作只接受尚未安裝過的工作流。")
        scope = {
            "mode": "first_install_intent", "workspace": str(service.workspace.root),
            "reference": state["version_reference"], "source_id": state["source_id"],
            "finalization_revision": completion["revision"], "installed": None,
        }
        return {"work_id": state["work_id"], "revision": state["revision"], **scope,
                "scope_hash": digest([state["work_id"], scope])}

    require(state["status"] == "finalized" and not state.get("rollback"), "請先指定要安裝的定稿版本。")
    version = state["finalized"]
    current = service.workspace.discover(read_only=True).get(version["workflow_id"])
    scope = {
        "workspace": str(service.workspace.root), "reference": version["reference"],
        "archive_sha256": version["archive_sha256"],
        "installed": {"version": current.manifest.version, "fingerprint": current.fingerprint} if current else None,
    }
    return {"work_id": state["work_id"], "revision": state["revision"], **scope,
            "scope_hash": digest([state["work_id"], scope])}


def _request_install(service, store, state, body, request_id, request_hash):
    from .completion_delivery import install_workflow_design

    preview = _preview_install(service, state)
    require(set(body) == {"scope_hash", "user_text"} and isinstance(body["user_text"], str)
            and 0 < len(body["user_text"].strip()) <= 4000, "請提交這次安裝的實際核准。")
    answer = body["user_text"].strip().rstrip("。！.!").strip().casefold()
    first_install = preview.get("mode") == "first_install_intent"
    accepted = {"是", "yes", "安裝", "確認安裝", "同意安裝", "請安裝", "是，安裝", "install this version"}
    if first_install:
        accepted.update({"完成安裝", "請完成安裝"})
        named_request = re.fullmatch(r"(?:請|幫我|請幫我)(?:將|把)(.{1,200}?)(?:完成安裝|安裝完畢)", answer)
        if named_request and state.get("project_id"):
            projects = studio_request(service.workspace.root, "list", {})
            name = named_request[1].strip()
            matches = {project["project_id"] for project in projects if name == project["name"].casefold()}
            alias = re.fullmatch(r"(.{3,198}?)(?:這|那)[支隻個]", name)
            if not matches and alias:
                matches = {project["project_id"] for project in projects if alias[1] in project["name"].casefold()}
            if matches == {state["project_id"]}:
                accepted.add(answer)
    require(answer in accepted,
            "請提供使用者明確同意安裝此版本的實際答覆。")
    if body["scope_hash"] != preview["scope_hash"]:
        raise FlowError("REVISION_CONFLICT", "安裝範圍已變更，請重新預覽。")
    if first_install:
        approval = {
            **body, **{key: preview[key] for key in ("workspace", "reference", "source_id", "finalization_revision")},
            **_design_host_approval(service, state, "install", request_hash, body["user_text"]),
        }
        state = _save_approval(store, state, approval, request_id, request_hash,
                               field="installation_intent_approval", changes={"intent": "install"})
        return _view(service, store, state, _continue_install_intent(service, store, state))
    if preview["installed"] and preview["installed"]["version"] != state["finalized"]["version"]:
        from ..evolution.proposals import from_design

        from_design(service, {**state, "intent": "install"})
    approval = {
        **body, "reference": preview["reference"], "archive_sha256": preview["archive_sha256"],
        **_design_host_approval(service, state, "install", request_hash, body["user_text"]),
    }
    state = _save_approval(store, state, approval, request_id, request_hash, field="installation_approval")
    return _view(service, store, state, install_workflow_design(service, store, state))


def _continue_install_intent(service, store, state):
    from .completion import completion as drive_completion

    current = store.read(state["completion_id"], read_only=True)
    if current["intent"] == "install":
        return service.blueprint_completion("status", state["completion_id"])
    approval_id = state["approval_receipts"]["installation_intent_approval"]
    return drive_completion(service, "submit", state["completion_id"], {
        "action": "continue_as_install", "request_id": digest([approval_id, current["revision"]]),
        "expected_revision": current["revision"],
    }, origin={"workflow_design_id": state["work_id"], "installation_intent_receipt_id": approval_id})


def _operate_completion(service, state, work_id, operation, request_id):
    store = CompletionStore(service.workspace.runtime)
    completion = store.find(state["completion_id"])
    if completion is None or completion["draft_id"] != state["source_id"]:
        return _start_completion(service, state) if operation in {"advance", "resume"} else None
    if (operation in {"advance", "resume"} and state.get("installation_intent_approval")
            and completion["intent"] == "build"):
        return _continue_install_intent(service, store, state)
    if operation == "advance":
        if completion["status"] == "install_blocked" or (
            completion["status"] == "needs_input" and completion.get("trial", {}).get("phase") == "install"
        ) or (state.get("installation_approval") and completion["status"] in {"verified", "installing"}):
            from .completion_delivery import install_workflow_design

            return install_workflow_design(service, store, state)
        if completion["status"] in {"installed", "needs_update", "verified"}:
            return service.blueprint_completion("status", state["completion_id"])
    return service.blueprint_completion(operation, state["completion_id"], {
        "request_id": digest([work_id, request_id]), "expected_revision": completion["revision"],
    })


def _manage(service, store, state, operation, request_id, request_hash):
    status = state["status"]
    if operation == "restore":
        require(status == "archived", "只有已封存的工作可以解除封存。")
        return _view(service, store, _save(store, state, {
            "status": state["archived_status"],
        }, request_id, request_hash))
    allowed = {
        "pause": {"drafting", "needs_review", "finalizing"},
        "resume": {"paused"},
        "cancel": {"drafting", "needs_review", "needs_binding_confirmation", "finalizing", "paused"},
        "archive": {"cancelled", "paused", "finalized"},
    }
    require(status in allowed[operation], "目前狀態無法執行這項管理操作。")
    underlying = None
    if operation != "archive" and state.get("source_id") and state["status"] != "needs_binding_confirmation":
        underlying = _operate_completion(service, state, state["work_id"], operation, request_id)
    target = {"pause": "paused", "resume": state.get("resume_status"), "cancel": "cancelled",
              "archive": "archived"}[operation]
    if operation == "cancel" and state.get("version_reference"):
        release_reservation(service.workspace, state["version_reference"], state["work_id"])
    transition = {"status": target}
    if operation == "pause":
        transition["resume_status"] = status
    if operation == "archive":
        transition["archived_status"] = status
    state = _save(store, state, transition, request_id, request_hash)
    return _view(service, store, state, underlying)


def _rollback_update(service, store, state, body, request_id, request_hash):
    from ..evolution import change
    from .completion_update import update_details

    require(state["status"] == "finalized" and not state.get("rollback")
            and set(body) == {"scope_hash", "user_text"} and isinstance(body["user_text"], str)
            and body["user_text"].strip(), "請明確確認這個已採用版本的回退。")
    completion = store.read(state["completion_id"])
    update = update_details(service, completion, completion["update_plan"])
    require(update.get("design_work_id") == state["work_id"] and update["phase"] == "active"
            and update["scope_hash"] == body["scope_hash"], "回退內容或正式版本已變更。")
    rolled_back = change(service, update["proposal_id"], update["revision"], "rollback", {
        "user_text": body["user_text"], "request_id": digest([state["work_id"], request_id]),
    })
    state = _save(store, state, {"rollback": {
        "status": rolled_back["phase"], "update_id": rolled_back["update_id"],
        "reference": state["version_reference"],
    }}, request_id, request_hash)
    return _view(service, store, state, completion)


def _base_design(service, reference):
    existing = get_version(service.workspace, reference)
    if existing:
        graph = service.install_workflow(draft_id=existing["draft_id"])["source"]["graph"]
        base_hash = existing["draft_id"]
    else:
        from ..graph.installed import installed_graph

        original = installed_graph(service.workspace.root, reference)
        graph, base_hash = original["graph"], original["blueprint_sha256"]
    previous_review = graph.get("provenance", {}).get("design_review", {}).get("details")
    graph = {
        **graph, "provenance": {},
        "quality_contract": {
            name: value for name, value in graph["quality_contract"].items() if name != "execution_review"
        },
    }
    return {"reference": reference, "source_sha256": base_hash, "graph": graph,
            **({"previous_review": previous_review} if previous_review else {})}


def _prepare_revision(service, store, state, body, request_id, request_hash):
    completion = store.read(state["completion_id"])
    require(completion["status"] == "needs_input" and completion["draft_id"] == state["source_id"],
            "只有目前受阻的定稿工作可以修訂流程。")
    before = service.install_workflow(draft_id=state["source_id"])["source"]["graph"]
    graph = body.get("graph")
    require(isinstance(graph, dict) and isinstance(graph.get("workflow"), dict), "請提交修改後的流程內容。")
    workflow = graph["workflow"]
    original = before["workflow"]
    require(workflow.get("id") == original["id"] and workflow.get("version") == original["version"]
            and type(workflow.get("revision")) is int and workflow["revision"] > original["revision"],
            "修訂未完成定稿的流程須提高修訂序號，並保留工作流識別及原版本號。")
    changed = [key for key in sorted(graph.keys() | before.keys())
               if key != "provenance" and graph.get(key) != before.get(key)]
    lineage = {"base_source_hash": state["source_id"], "improvement_id": digest([state["work_id"], request_id])}
    return _studio_write(service, store, {
        **state, "status": "drafting", "revision_changes": changed,
    }, "prepare", {**body, "lineage": lineage}, request_id, request_hash)


def _studio_write(service, store, state, operation, body, request_id, request_hash, *, studio_operation=None):
    require(state["status"] in {"drafting", "needs_review"}, "此設計已送交定稿。")
    params = {
        **body,
        "project_id": state["project_id"],
        "expected_revision": state["studio_revision"],
        "request_id": request_id,
    }
    reopen_draft = False
    if operation == "prepare":
        reopen_draft = params.pop("reopen_draft", False)
        require(type(reopen_draft) is bool, "reopen_draft 須為布林值。")
        if "argument_mapping" in params:
            from .argument_mapping import apply_proposed_arguments

            require("graph" not in params, "採用具名欄位對映時沿用原草稿，請勿同時傳另一份流程圖。")
            preview = _plan_draft_tools(service, state, {"preview_only": True,
                                                        "argument_mapping": params.pop("argument_mapping")})
            saved = state["proposal"]
            params["graph"] = apply_proposed_arguments(saved["graph"], preview["argument_mapping"])
            params.setdefault("skills", saved.get("selections", []))
            params.setdefault("design", {key: saved["decisions"][key] for key in
                                         ("actors", "preferences", "recovery", "budget", "rules")
                                         if key in saved["decisions"]})
            reopen_draft = True
    if operation == "review":
        params["draft_id"] = state["proposal"]["proposal_id"]
        # Keep the Studio request identical when replaying a review started by an older release.
        if state.get("delivery_review") or params.get("combined_confirmation"):
            params["delivery_intent"] = state["intent"]
    if operation == "prepare" and state.get("base_version") and not state.get("revision_changes"):
        base = state["base_version"]
        prepared = params.get("graph")
        require(isinstance(prepared, dict) and isinstance(prepared.get("workflow"), dict),
                "改版須提供可校閱的工作流。")
        workflow = prepared["workflow"]
        prior = base["graph"]["workflow"]
        version = workflow.get("version")
        require(workflow.get("id") == prior["id"]
                and type(workflow.get("revision")) is int and workflow["revision"] > prior["revision"]
                and isinstance(version, str) and re.fullmatch(r"\d+\.\d+\.\d+", version)
                and tuple(map(int, version.split("."))) > tuple(map(int, prior["version"].split("."))),
                "從已定稿版本改版時須保留工作流識別並提高版本和修訂。")
        params["lineage"] = {"base_source_hash": base["source_sha256"], "improvement_id": digest(state["work_id"])}
    outcome, studio_revision, handoff = _studio_handoff(
        service, store, state["work_id"], request_id, request_hash, studio_operation or STUDIO_WRITES[operation], params,
    )
    updates = {
        "status": "needs_review" if operation == "review" else "drafting",
        "studio_revision": studio_revision,
        "proposal": outcome if operation in {"prepare", "review"} else None,
    }
    if operation == "prepare":
        updates["workflow_id"] = outcome["graph"]["workflow"]["id"]
        if source := state.get("source_import"):
            if studio_operation in {"prepare_n8n_draft", "prepare_paradoxism_draft"}:
                updates["source_import"] = {
                    **source, "mapping_status": "exact" if studio_operation == "prepare_n8n_draft" else "review_required",
                    "mapped_graph_sha256": digest(outcome["graph"]),
                }
            else:
                updates["source_import"] = {key: value for key, value in source.items() if key != "mapped_graph_sha256"}
                updates["source_import"]["mapping_status"] = "edited"
        confirmation = state.get("draft_confirmation")
        updates["draft_confirmation"] = (
            confirmation
            if not reopen_draft and confirmation and confirmation["scope_hash"] == draft_scope(outcome)
            else None
        )
    if operation == "review":
        questions = reviewed_questions(service.workspace, state, outcome)
        prior = state.get("answers", {})
        updates["questions"] = questions
        updates["answers"] = {
            row["key"]: prior[row["key"]]
            for row in questions
            if row["key"] in prior and prior[row["key"]]["scope_hash"] == row["scope_hash"]
        }
    else:
        updates["questions"] = []
    if operation == "attach":
        updates["latest_attachment"] = outcome
    return _public(_save(store, state, updates, request_id, request_hash, handoff=handoff))


def _import_workflow(service, store, work_id, body, request_id, request_hash, *, shared):
    from pathlib import Path

    from ..outputs import reject_links
    from .workflow_share import audit_import

    require(set(body) <= {"archive", "intent", "archive_sha256"}
            and isinstance(body.get("archive"), str) and body["archive"].strip(), "請指定要移轉的工作流 ZIP。")
    intent = body.get("intent", "build")
    require(intent in ("build", "install"), "移轉意圖無效。")
    supplied = Path(body["archive"]).expanduser()
    supplied = supplied if supplied.is_absolute() else service.workspace.root / supplied
    reject_links(supplied)
    archive = service._path(supplied, allow_external=not shared)
    if shared:
        workflow_id, version, raw, archive_hash = audit_import(service, archive)
    else:
        archive_bytes = installer.read_archive(archive)
        archive_hash = hashlib.sha256(archive_bytes).hexdigest()
        raw, _ = installer.unpack_workflow_source(archive, archive_bytes)
        source = installer._draft_source(raw)
        require("graph" in source, "無法從這份舊來源建立可校閱的工作流定義。")
        workflow_id = source["manifest"]["id"]
        version = source["manifest"]["version"]
    require("archive_sha256" not in body or body["archive_sha256"] == archive_hash,
            "工作流 ZIP 與指定的指紋不符。")
    _version_key(version)
    active = service.workspace.discover(read_only=True).get(workflow_id)
    base = None
    if active is not None:
        require(_version_key(version) > _version_key(active.manifest.version), "可攜更新須高於本機正式版本。")
        base = _base_design(service, f"{workflow_id}@{active.manifest.version}")
    source_id = installer.recover_embedded_draft(service.workspace, raw, hashlib.sha256(raw).hexdigest())
    completion_request = f"workflow-finalization:{work_id}"
    state = _save(store, {"work_id": work_id}, {
        "status": "needs_binding_confirmation", "intent": intent, "presentation": "conversation",
        "workflow_id": workflow_id, "version_reference": f"{workflow_id}@{version}", "source_id": source_id,
        "completion_request": completion_request, "completion_id": "completion_" + digest(completion_request)[:32],
        "confirmed_choices": [], "imported_archive_sha256": archive_hash,
        **({"base_version": base} if base else {}),
    }, request_id, request_hash)
    return _view(service, store, state)


def _version_key(version):
    require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version), "工作流須採三段式數字版本。")
    return tuple(map(int, version.split(".")))


def _versions(service, body):
    workflow_id = body.get("workflow_id")
    require(set(body) == {"workflow_id"} and isinstance(workflow_id, str) and workflow_id.strip(),
            "請指定工作流識別碼。")
    task = service.workspace.discover(read_only=True).get(workflow_id)
    rows = sorted(version_records(service.workspace, workflow_id), key=lambda row: _version_key(row["version"]),
                  reverse=True)
    fields = ("reference", "version", "work_id", "archive_sha256")
    return {"workflow_id": workflow_id, "installed": task.manifest.version if task else None,
            "verified_versions": [{key: row[key] for key in fields} for row in rows]}


def _preview_import_bindings(service, state):
    from ..graph.builder import preflight_graph
    from ..graph.installed import installed_graph
    from .workflow_questions import preview_tools

    require(state["status"] == "needs_binding_confirmation", "此匯入工作目前無待確認的工具。")
    workspace = service.workspace
    active = workspace.discover(read_only=True).get(state["workflow_id"])
    active_ref = f"{active.manifest.id}@{active.manifest.version}" if active else None
    base = state.get("base_version", {})
    require(active_ref == base.get("reference") and (
        active_ref is None or installed_graph(workspace.root, active_ref)["blueprint_sha256"] == base["source_sha256"]
    ), "接收端正式版本已更新，請依目前版本重新匯入。")
    graph = service.install_workflow(draft_id=state["source_id"])["source"]["graph"]
    readiness = preflight_graph(graph, workspace.root)
    tools = preview_tools(workspace.root, graph, readiness)
    questions = reviewed_questions(workspace, state, {
        "graph": graph, "proposal_id": state["source_id"], "review_hash": readiness["fingerprint"],
        "build_preflight": {"tools": tools},
    })
    scope = {
        "workspace": str(workspace.root), "work_id": state["work_id"], "revision": state["revision"],
        "reference": state["version_reference"],
        "archive_sha256": state["imported_archive_sha256"], "intent": state["intent"],
        "binding_fingerprint": readiness["fingerprint"], "binding_environment": readiness["binding_environment"],
        "tools": tools, "gaps": readiness["gaps"],
        "build_gaps": readiness["build_gaps"],
        "installed": {"version": active.manifest.version, "fingerprint": active.fingerprint} if active else None,
        "questions": [question for question in questions if question["kind"] == "choice"],
    }
    return {**scope, "scope_hash": digest(scope)}


def _confirm_import_bindings(service, store, state, body, request_id, request_hash):
    require(set(body) <= {"scope_hash", "answers", "user_text"} and isinstance(body.get("user_text"), str)
            and body["user_text"].strip().rstrip("。！.!").strip() in {
                "確認接收端工具綁定", "Confirm local bindings",
            },
            "請轉交使用者實際回覆「確認接收端工具綁定」。")
    preview = _preview_import_bindings(service, state)
    if body.get("scope_hash") != preview["scope_hash"]:
        raise FlowError("REVISION_CONFLICT", "接收端的環境、版本或工具已變更，請重新預覽。")
    questions = preview["questions"]
    answers = body.get("answers", [])
    recorded = collect_answers({"questions": questions}, {}, answers) if answers else {}
    require(all(row["key"] in recorded for row in questions), "請先確認各待選工具及驗收方式。")
    host_approval = _design_host_approval(service, state, "confirm_import_bindings", request_hash, body["user_text"])
    state = _save(store, state, {
        "status": "finalizing", "confirmation_text": body["user_text"],
        "import_binding_scope": preview["scope_hash"], "confirmed_choices": confirmed_choices(questions, recorded),
        **({"import_binding_host_approval": host_approval["host_approval"]} if host_approval else {}),
    }, request_id, request_hash)
    return _view(service, store, state, _start_completion(service, state))


def _plan_draft_tools(service, state, body):
    preview_only = body.get("preview_only", False)
    require(set(body) <= {"revision", "preview_only", "argument_mapping", "collection_advice"}
            and type(preview_only) is bool and type(body.get("collection_advice", False)) is bool,
            "工具規劃只接受目前設計版次及唯讀預覽選項。")
    if "revision" in body and (type(body["revision"]) is not int or body["revision"] != state["revision"]):
        raise FlowError("REVISION_CONFLICT", "設計已更新，請使用目前版次。")
    require(state["status"] in {"drafting", "needs_review"}, "定稿後請沿原工作補強工具。")
    if preview_only:
        require(state.get("proposal") is not None, "請先準備工作流草稿。")
    else:
        require_draft_confirmation(state)
    from ..graph.capabilities import capability_observation

    proposal = dict(state["proposal"])
    proposal.setdefault("delivery_intent", state["intent"])
    snapshot = capability_observation(service.workspace.root, refresh=False) if preview_only else (
        capability_observation(service.workspace.root)
    )
    readiness = design_preflight(proposal, service.workspace.root, tool_snapshot=snapshot)
    mapping = {}
    if "argument_mapping" in body:
        from .argument_mapping import plan_arguments

        mapping["argument_mapping"] = plan_arguments(proposal["graph"], body["argument_mapping"],
                                                       work=state["work_id"], revision=state["revision"],
                                                       bindings=readiness["bindings"], workspace=service.workspace.root,
                                                       snapshot=snapshot)
    if body.get("collection_advice"):
        from ..graph.collection_policy import collection_advice

        mapping["collection_advice"] = list(collection_advice(proposal["graph"], readiness["bindings"]))
    return {
        "work_id": state["work_id"], "revision": state["revision"],
        "build_preflight": proposal["build_preflight"],
        "variables": proposal["draft_design"]["variables"],
        "research_requests": proposal["draft_design"]["research_requests"],
        **mapping,
        **_tool_inventory(snapshot),
    }


def _resume_existing_work(service, store, operation, work_id, body):
    current = store.observe(work_id)
    require(current is not None, "找不到這項工作流補強。")
    require(not current.get("origin", {}).get("workflow_design_id"),
            "請使用原工作流設計識別碼，以對應正確的校閱與核准。")
    if operation == "resolve":
        require(isinstance(body.get("action"), str), "請指定工作流補強動作。")
        if body["action"] == "refresh_environment":
            body.pop("action")
            operation = "recheck"
        else:
            operation = "submit"
    require(operation in {
        "advance", "cancel", "history", "pause", "preview_revision", "recheck", "resume", "status", "submit",
    }, "這項既有工作請先查詢目前狀態。")
    return service.blueprint_completion(operation, work_id, body)


def workflow_design(service, operation, work_id=None, payload=None):
    """Operate through the same contract for CLI and MCP hosts."""
    received_at = datetime.now(UTC).isoformat() if operation == "submit_for_finalization" else None
    require(isinstance(operation, str), "設計操作名稱無效。")
    require(payload is None or isinstance(payload, dict), "設計請求須為物件。")
    body = dict(payload or {})
    if operation == "host_contract":
        require(work_id is None and not body, "宿主契約查詢不需提供工作或額外參數。")
        return _host_contract(service.workspace)
    if operation == "skill_section":
        from .host_skill import skill_section

        require(work_id is None, "內建技能指引不需提供工作識別碼。")
        return skill_section(body, service.workspace.root)
    runtime = service.workspace.runtime
    store = CompletionStore(runtime)
    if operation == "find":
        require(work_id is None and set(body) <= {"workflow_id", "include_archived"}
                and (body.get("workflow_id") is None or isinstance(body["workflow_id"], str))
                and type(body.get("include_archived", False)) is bool, "工作流設計查詢參數不符。")
        fields = ("work_id", "workflow_id", "status", "revision", "intent", "project_id", "updated_at")
        return {"works": [
            {key: item.get(key) for key in fields}
            for item in store.designs(body.get("workflow_id"), archived=body.get("include_archived", False))
        ]}
    if operation == "versions":
        require(work_id is None, "以工作流識別碼查詢版本。")
        return _versions(service, body)
    if operation in {"preview_purge", "purge"}:
        from .workflow_purge import manage_purge

        return manage_purge(service, operation, work_id, body)
    if (runtime.home / "workflow_purge_pending.json").is_file():
        require(operation in {"history", "questions", "review_section", "review_diagram", "review_bundle", "preview_share", "preview_install",
                              "preview_import_bindings", "import_source_status"}, "請先接續尚未完成的工作流清除。")
    if operation in SOURCE_IMPORT_OPERATIONS:
        require(work_id is None, "請用來源匯入識別碼查詢。")
        return source_import(service, store, operation, body)
    if operation in {"preview_rollback", "rollback"}:
        from .workflow_rollback import manage_rollback

        require(work_id is None, "請以正式工作流識別碼預覽及確認回退。")
        return manage_rollback(service.workspace, operation, body)
    if isinstance(work_id, str) and RECOVERY_ID.fullmatch(work_id):
        return _resume_existing_work(service, store, operation, work_id, body)
    request_id = body.pop("request_id", None)
    expected = body.pop("expected_revision", None)
    observing = operation in {"status", "questions", "history", "review_section", "review_diagram", "review_bundle", "preview_share", "preview_install",
                             "preview_import_bindings", "plan_tools"}
    require(observing or (
        isinstance(request_id, str) and request_id.strip() and len(request_id) <= 96
        and not request_id.startswith("internal:")
    ), "請提供設計請求識別碼。")
    if operation in {"start", "start_update", "import_share", "import_workflow"}:
        require(work_id is None and expected is None, "建立設計工作由底座分配識別碼。")
        work_id = "design_" + digest(request_id)[:32]
    require(isinstance(work_id, str) and WORK_ID.fullmatch(work_id), "設計工作識別碼無效。")
    request_hash = digest([operation, expected, body])

    if operation == "status":
        require(not body, "狀態查詢只接受設計工作識別碼。")
        state = store.observe(work_id)
        require(state is not None, "找不到這項工作流設計。")
        return _view(service, store, state, observing=True)
    if operation == "history" and body:
        state = store.observe(work_id)
        require(state is not None, "找不到這項工作流設計。")
        return _read_history(store, state, body)
    if operation == "review_bundle":
        require(set(body) <= {"revision"}, "定稿校閱只接受原工作及版次。")
        state = store.observe(work_id)
        require(state is not None, "找不到這項工作流設計。")
        if "revision" in body:
            state = _observed_revision(store, state, body["revision"])
        return _review_bundle(state)
    if operation == "review_diagram":
        require(set(body) <= {"view", "revision", "cursor", "limit", "format"}, "流程圖校閱查詢參數不符。")
        state = store.observe(work_id)
        require(state is not None, "找不到這項工作流設計。")
        if "revision" in body:
            state = _observed_revision(store, state, body["revision"])
        return projection_page(state, body)

    with runtime.state_lock("workflow-design:" + work_id, timeout=10):
        state = store.observe(work_id)
        if state is None and operation in {"import_share", "import_workflow"}:
            runtime.initialize()
        if observing:
            require(state is not None, "找不到這項工作流設計。")
            if operation == "plan_tools":
                return _plan_draft_tools(service, state, body)
            if operation == "preview_import_bindings":
                require(not body, "匯入工具預覽只接受原工作識別碼。")
                return _preview_import_bindings(service, state)
            if operation == "preview_install":
                require(not body, "安裝預覽只接受定稿工作識別碼。")
                return _preview_install(service, state)
            if operation == "preview_share":
                from .workflow_share import preview_share

                return preview_share(service, state, body)
            if operation == "review_section":
                name = body.get("section")
                offset = body.get("offset", 0)
                require(set(body) <= {"section", "offset", "revision"} and isinstance(name, str)
                        and type(offset) is int and offset >= 0, "校閱章節查詢參數不符。")
                if "revision" in body:
                    state = _observed_revision(store, state, body["revision"])
                sections = (state.get("proposal") or {}).get("review_sections", {})
                require(name in sections, "找不到本版的校閱章節。")
                record = sections[name]
                text = record["display_text"]
                stop = min(offset + 4000, len(text))
                return {
                    "work_id": work_id, "revision": state["revision"], "section": name,
                    "title": record["title"], "sha256": record["sha256"], "text": text[offset:stop],
                    "next_offset": stop if stop < len(text) else None,
                }
            if operation == "questions":
                require(set(body) <= {"domains"}, "問題查詢參數不符。")
                if state["status"] == "needs_review":
                    return {"work_id": work_id, "revision": state["revision"], "questions": state["questions"],
                            "answers": state["answers"]}
                if not state.get("project_id"):
                    return {"work_id": work_id, "revision": state["revision"], "questions": []}
                questions = studio_request(service.workspace.root, "next_batch", {
                    **body, "project_id": state["project_id"],
                })
                return {**questions, "work_id": work_id, "studio_revision": questions["revision"],
                        "revision": state["revision"],
                        "questions": [{**item, "kind": "text"} for item in questions["questions"]]}
            require(not body, "狀態查詢只接受設計工作識別碼。")
            return [_public(item) for item in store.history(work_id)]

        if state is not None:
            replay = store.replay(work_id, request_id, request_hash)
            if replay is not None:
                if state.get("async_finalization") and operation in {"submit_for_finalization", "resolve", "advance"}:
                    return _view(service, store, state, observing=True)
                if (operation == "install" and state["status"] == "finalizing"
                        and state.get("installation_intent_approval")):
                    return _view(service, store, state, _continue_install_intent(service, store, state))
                return _view(service, store, state) if operation in {
                    "submit_for_finalization", "import_share", "import_workflow", "confirm_import_bindings", "install",
                } else _public(replay)
        if operation in {"import_share", "import_workflow"}:
            require(state is None, "這項移轉工作已存在。")
            return _import_workflow(
                service, store, work_id, body, request_id, request_hash, shared=operation == "import_share",
            )
        if operation in {"start", "start_update"}:
            require(state is None, "設計工作已存在。")
            if operation == "start_update":
                require(set(body) <= {"workflow_id", "name", "task", "presentation"}, "請指定要升版的正式工作流。")
                workflow_id = body.pop("workflow_id", None)
                require(isinstance(workflow_id, str) and workflow_id, "請指定正式工作流識別碼。")
                task = service.workspace.discover(read_only=True).get(workflow_id)
                require(task is not None, "找不到已安裝的工作流。")
                body.update(intent="install", from_version=f"{workflow_id}@{task.manifest.version}")
            require(set(body) <= {"name", "task", "intent", "from_version", "presentation"},
                    "請提供工作流名稱與需求。")
            intent = body.pop("intent", "install")
            require(intent in ("build", "install"), "定稿意圖無效。")
            presentation = body.pop("presentation", "technical")
            require(presentation in ("technical", "conversation"), "設計回覆格式無效。")
            reference = body.pop("from_version", None)
            base = None
            if reference is not None:
                require(isinstance(reference, str) and "@" in reference, "請指定要改版的工作流版本。")
                base = _base_design(service, reference)
                body.setdefault("name", base["graph"]["workflow"]["id"])
                body.setdefault("task", base["graph"]["workflow"]["goal"])
            require({"name", "task"} == set(body), "請提供工作流名稱與需求。")
            project, studio_revision, handoff = _studio_handoff(
                service, store, work_id, request_id, request_hash, "create", {**body, "request_id": work_id},
            )
            return _public(_save(store, {"work_id": work_id}, {
                "intent": intent, "presentation": presentation, "status": "drafting", "project_id": project["project_id"],
                "delivery_review": True,
                "studio_revision": studio_revision,
                **({"base_version": base, "workflow_id": base["graph"]["workflow"]["id"]} if base else {}),
            }, request_id, request_hash, handoff=handoff))

        require(state is not None, "找不到這項工作流設計。")
        if type(expected) is not int or state["revision"] != expected:
            raise FlowError("REVISION_CONFLICT", "設計工作已更新，請先取得目前版次。")
        if operation == "confirm_draft":
            confirmation = confirmed_draft(state, body)
            confirmation.update(_design_host_approval(service, state, operation, request_hash, body["user_text"]))
            return _public(_save_approval(store, state, confirmation, request_id, request_hash, field="draft_confirmation"))
        if operation == "confirm_import_bindings":
            return _confirm_import_bindings(service, store, state, body, request_id, request_hash)
        if operation == "export_share":
            from .workflow_share import export_share

            return export_share(service, state, body, request_id, request_hash)
        if operation == "install":
            return _request_install(service, store, state, body, request_id, request_hash)
        if operation in {"pause", "resume", "cancel", "archive", "restore"}:
            require(not body, "工作管理只接受工作識別碼、請求與版次。")
            return _manage(service, store, state, operation, request_id, request_hash)
        if operation == "rollback_update":
            return _rollback_update(service, store, state, body, request_id, request_hash)
        if operation == "revise":
            require(state["status"] == "finalizing" and state.get("source_id") and state.get("project_id"),
                    "請指定可使用 Studio 修訂的定稿工作。")
            return _prepare_revision(service, store, state, body, request_id, request_hash)
        if operation == "prepare_imported_source":
            return prepare_imported_source(service, store, state, body, request_id, request_hash)
        if operation in STUDIO_WRITES:
            require("project_id" not in body, "設計專案由原工作決定。")
            if operation == "prepare" and isinstance(body.get("graph"), dict):
                provenance = body["graph"].get("provenance")
                require(not isinstance(provenance, dict) or "source_import" not in provenance,
                        "請使用原匯入工作建立具來源對映的草案。")
            if operation == "review":
                combined = body.get("combined_confirmation", False)
                require("review" in body and set(body) <= {"review", "combined_confirmation"}
                        and type(combined) is bool and state.get("proposal"), "請先準備工作流草稿。")
                if not combined:
                    require_draft_confirmation(state)
            return _studio_write(service, store, state, operation, body, request_id, request_hash)
        if operation == "answer":
            require(state["status"] == "needs_review" and set(body) == {"answers"},
                    "請先呈現待確認題目，再提交實際回覆。")
            if not (state.get("proposal") or {}).get("combined_confirmation"):
                require_draft_confirmation(state)
            answers = collect_answers(state, state.get("answers", {}), body["answers"])
            return _public(_save(store, state, {"answers": answers}, request_id, request_hash))
        if operation == "submit_for_finalization":
            answers = body.pop("answers", None)
            require(state["status"] == "needs_review", "請先展示目前的完整流程並保存實際回覆。")
            if not (state.get("proposal") or {}).get("combined_confirmation"):
                require_draft_confirmation(state)
            if set(body) != {
                "decision", "proposal_id", "review_hash", "shown_diagram_sha256", "shown_sections", "user_text",
            }:
                raise FlowError("INVALID_CONFIGURATION", "定稿欄位不符，題目識別碼與範圍須放在 answers。",
                                submission_error="payload_fields")
            if body["decision"] not in ("approve", "decline"):
                raise FlowError("INVALID_CONFIGURATION", "定稿 decision 須為 approve 或 decline。",
                                submission_error="decision")
            if not isinstance(body["user_text"], str) or not body["user_text"].strip():
                raise FlowError("BLUEPRINT_BLOCKED", "請先在對話確認目前顯示的藍圖摘要。")
            if body["decision"] == "approve" and not is_finalization_approval(body["user_text"]):
                raise FlowError("BLUEPRINT_BLOCKED", "請轉交使用者對本版流程明確送交工作流定稿的實際答覆。")
            proposal = state["proposal"]
            if body["proposal_id"] != proposal["proposal_id"]:
                raise FlowError("BLUEPRINT_BLOCKED", "摘要已過期，請重新預覽。")
            if body["decision"] == "approve":
                if proposal.get("status") != "ready_for_confirmation" or body["review_hash"] != proposal.get("review_hash"):
                    raise FlowError("BLUEPRINT_BLOCKED", "須先顯示完整定稿，並確認該版的定稿指紋。")
                sections = proposal.get("review_sections") or {}
                shown = body["shown_sections"]
                expected_sections = {name: details["sha256"] for name, details in sections.items()}
                if not sections or shown != expected_sections:
                    supplied = shown if isinstance(shown, dict) else {}
                    missing = [item["title"] for name, item in sections.items() if supplied.get(name) != item["sha256"]]
                    message = "預填校閱清單含其他章節，請重新取得本版清單。"
                    if missing:
                        message = "請先在對話顯示並請使用者確認本版所有預填內容，缺少：" + "、".join(missing)
                    if not sections:
                        message = "這份設計缺少預填校閱清單，請重新預覽初稿。"
                    raise FlowError("BLUEPRINT_BLOCKED", message)
            final_diagram = state["proposal"]["design_review"]["final_diagram"]
            if body.pop("shown_diagram_sha256") != diagram_hash(final_diagram):
                raise FlowError("REVISION_CONFLICT", "請重新展示這一版定稿的 Mermaid 流程圖。",
                                submission_error="shown_diagram_sha256")
            recorded = state.get("answers", {})
            if answers not in (None, []):
                recorded = collect_answers(state, recorded, answers)
            final_reply = recorded.get("submit_for_finalization")
            if final_reply and final_reply["value"] != (body["decision"] == "approve"):
                raise FlowError("REVISION_CONFLICT", "送交決定與已保存的回覆不同，請先更新答案。")
            questions = [row for row in state["questions"] if row["kind"] == "choice"]
            if body["decision"] == "approve":
                require(all(row["key"] in recorded or row.get("required") is False for row in questions),
                        "請在送交定稿前完成本版工具及驗收方式的選擇。")
            host_approval = _design_host_approval(service, state, operation, request_hash, body["user_text"])
            choices = confirmed_choices(questions, recorded)
            first_install = (
                body["decision"] == "approve" and state["intent"] == "install" and not state.get("base_version")
            )
            if first_install:
                return _accept_finalization(
                    service, store, state, body, recorded, choices, host_approval, request_id, request_hash, received_at,
                )
            changes, handoff = _studio_submission(
                service, store, state, body, recorded, choices, host_approval, request_id, request_hash,
            )
            if changes["status"] == "drafting":
                return _public(_save(store, state, changes, request_id, request_hash, handoff=handoff))
            state = _save(store, state, changes, request_id, request_hash, handoff=handoff, receipt_slot="finalization")
            return _view(service, store, state, _start_completion(service, state))
        if operation == "resolve":
            require(state.get("source_id") and isinstance(body.get("action"), str), "請指定工作定稿的補件動作。")
            revision = body.pop("finalization_revision", None)
            require(type(revision) is int, "請使用目前定稿階段的版次提交補件。")
            completion_operation = "submit"
            if body["action"] == "refresh_environment":
                require(set(body) == {"action", "gap_id", "scope_hash"}, "環境重驗只接受目前缺口與範圍。")
                body.pop("action")
                completion_operation = "recheck"
            continuation = {
                **body, "request_id": digest([work_id, request_id]), "expected_revision": revision,
            }
            if state.get("async_finalization"):
                completion = store.read(state["completion_id"], read_only=True)
                if completion["revision"] != revision:
                    raise FlowError("REVISION_CONFLICT", "補件版次已過期，請先查詢目前狀態。")
                if completion_operation == "recheck" and not any(
                    gap["id"] == body["gap_id"] and gap["scope_hash"] == body["scope_hash"]
                    for gap in completion.get("gaps", [])
                ):
                    raise FlowError("REVISION_CONFLICT", "補件範圍已變更。")
                state = _queue_finalization_job(
                    store, state, "resolve", {"operation": completion_operation, "body": continuation},
                    request_id, request_hash, finalization_job_error=None, finalization_host_dispatch=None,
                )
                return _view(service, store, _launch_finalization(service, store, state), observing=True)
            result = service.blueprint_completion(completion_operation, state["completion_id"], continuation)
            return _view(service, store, state, result)
        if operation == "advance":
            require((state.get("source_id") or state.get("finalization_job")) and state["status"] in {"finalizing", "finalized"},
                    "請先送交工作流定稿或恢復目前工作。")
            require(not body, "定稿續作只接受工作識別碼、請求與版次。")
            legacy = _legacy_pending_scope(store, state, request_id)
            if state.get("async_finalization") or legacy:
                if not state.get("finalization_job"):
                    state = _queue_finalization_job(store, state, "advance", {}, request_id, request_hash, **legacy)
                return _view(service, store, _launch_finalization(service, store, state), observing=True)
            result = _operate_completion(service, state, work_id, operation, request_id)
            return _view(service, store, state, result)
        raise FlowError("INVALID_CONFIGURATION", "未支援的工作流設計操作。")
