"""Design, capability qualification and continuation behind WorkflowService."""
from __future__ import annotations

import json
from contextlib import closing

from ..runtime import atomic_json, digest, read_json
from .types import (
    StartRequest,
)


def agent_workflow(service, **identifiers):
    from .agent import conversation
    return conversation(service,**identifiers)


def blueprint_completion(service, operation, work_id=None, payload=None):
    from ..blueprints.completion import completion

    return completion(service, operation, work_id, payload)


def workflow_design(service, operation, work_id=None, payload=None):
    from ..blueprints.host_skill import OPERATIONS as HOST_GUIDANCE_OPERATIONS
    from ..blueprints.workflow_design import workflow_design

    if operation in HOST_GUIDANCE_OPERATIONS:
        return workflow_design(service, operation, work_id, payload)
    with service.workspace.runtime.state_lock("workflow-design-management", timeout=10):
        return workflow_design(service, operation, work_id, payload)


def resolve_blueprint_capabilities(service, draft_id, *, offline=False, planning_search=None):
    report, _ = service._blueprint_readiness(draft_id, offline=offline, planning_search=planning_search)
    return report


def _blueprint_readiness(service, draft_id, *, offline=False, planning_search=None, tool_snapshot=None,
                         defer_case_acceptance=False):
    from ..blueprints.installer import draft_dir, read_archive
    from ..blueprints.source import inspect_blueprint, require
    from ..graph.capabilities import resolve_graph
    src,_ = inspect_blueprint(read_archive(draft_dir(service.workspace,draft_id)/"source.zip"))
    require(src["source_hash"] == draft_id, "草稿指紋不符")
    if "graph" not in src:
        from ..graph.source import convert_linear
        src["graph"],_ = convert_linear(src)
    if src.get("blueprint_schema_version") == 2:
        from ..graph.builder import preflight_graph

        report = preflight_graph(
            src["graph"], service.workspace.root, offline=offline, planning_search=planning_search,
            tool_snapshot=tool_snapshot, defer_case_acceptance=defer_case_acceptance,
        )
        findings = [finding for finding in src["findings"] if finding["kind"] == "skill"]
        return {**report, **({"skill_source_findings": findings} if findings else {})}, src["graph"]
    return resolve_graph(src["graph"], service.workspace.root, offline=offline), src["graph"]


def preview_binding_qualification(service, draft_id, selections):
    from ..graph.qualification import describe_qualification

    return describe_qualification(service.workspace, draft_id, selections)


def qualify_blueprint_bindings(service, draft_id, selections, review):
    from ..graph.qualification import qualify_bindings

    return qualify_bindings(service.workspace, draft_id, selections, review)


def preview_blueprint_degradation(service, source_draft_id, draft_id):
    from ..graph.degradation import describe_degradation

    return describe_degradation(service.workspace, source_draft_id, draft_id)


def approve_blueprint_degradation(service, source_draft_id, draft_id, review):
    from ..graph.degradation import approve_degradation

    return approve_degradation(service.workspace, source_draft_id, draft_id, review)


def workflow_evolution(service, session_id, operation, payload=None):
    from .. import evolution
    from ..blueprints.source import require
    require(payload is None or isinstance(payload,dict),"修訂參數須為物件")
    params = dict(payload or {})
    if operation == "propose":
        return evolution.proposed(service, session_id, **params)
    if operation == "prepare_efficiency":
        from ..efficiency.repair import prepare

        return prepare(service, session_id, **params)
    if operation == "efficiency_waiver":
        from ..efficiency.waivers import manage

        return manage(service, session_id, **params)
    identity = params.pop("proposal_id", None)
    state = evolution.current(evolution.root(service.workspace.runtime, identity))
    if state.get("efficiency_repair"):
        from ..efficiency.repair import graph_origin

        session_id = graph_origin(session_id)
    if operation == "preview_cases":
        from ..evolution.case_sets import preview

        require(session_id == (state.get("session_id") or state.get("design_work_id")), "提案與工作識別碼不符")
        return preview(service, state, params.get("case_set_file"))[0]
    require(state["session_id"] == session_id, "提案與工作識別碼不符")
    if operation == "get":
        return state
    return evolution.change(service, identity, params.pop("expected_revision", None), operation, params)


def workflow_quality(service,session_id,operation="preview",payload=None):
    from ..blueprints.source import require
    from ..graph.session import GraphSession
    from ..quality import feedback, preview, save_profile
    runtime=service.workspace.runtime
    session=GraphSession(runtime,session_id)
    require(session.path.is_file(),"找不到工作")
    state=read_json(session.path)
    require(not state.get("owner_session") and state["plan"].get("format")==2,"請使用 Graph 主工作")
    params=dict(payload or {})
    if operation=="save_profile":
        return save_profile(runtime,state["plan"]["graph"],**params)
    if operation=="profiles":
        with closing(runtime.connect()) as db:
            return [json.loads(row[0]) for row in db.execute(
                "SELECT body FROM graph_profiles WHERE workflow=? ORDER BY profile_id,revision",
                (state["plan"]["workflow"],))]
    identity=state.get("assessment_id")
    require(identity,"尚未形成可評估成果")
    if operation=="preview":
        return preview(runtime,identity)
    if operation=="feedback":
        params.pop("host_review", None)
        if service.user_turn_source is not None or state["plan"]["graph"]["quality_contract"].get("production_provenance"):
            from .conversation_cases import cases_for, require_session_case
            require_session_case(service, state)
            params["host_review"] = cases_for(service).attest(
                "quality.feedback", identity, params, params.get("user_text"), affirmative=params.get("decision") == "accept",
            )
        with runtime.lock("blueprint:"+session_id):
            require(read_json(session.path).get("assessment_id")==identity,"工作成果已有新版，請重新預覽")
            return feedback(runtime,identity,**params)
    if operation=="history":
        with closing(runtime.connect()) as db:
            return [json.loads(r[0]) for r in db.execute("SELECT body FROM graph_feedback WHERE assessment_id=? ORDER BY revision",(identity,))]
    require(False,"不支援的品質操作")


def blueprint_task(service, session_id, operation='next', payload=None):
    from ..blueprints.sessions import Session
    from ..blueprints.source import require
    from ..package_updates import ensure_no_pending, package_lock
    session = Session(service.workspace.runtime, session_id)
    snapshot = read_json(session.path) if session.path.is_file() else {}
    if snapshot.get("plan",{}).get("format")==2:
        from ..graph.session import GraphSession, graph_progress_page
        require(not snapshot.get("owner_session"),"請透過父工作處理迭代待辦")
        session=GraphSession(service.workspace.runtime,session_id)
        if service.user_turn_source is not None or snapshot["plan"]["graph"]["quality_contract"].get("production_provenance"):
            attention = (payload or {}).get("task_id")
            pending = snapshot.get("pending_tasks", {}).get(attention, {})
            human = pending.get("kind") in {"human", "route_review", "iteration_review"}
            if service.user_turn_source is not None and operation in {"claim", "reconcile"}:
                from .conversation_cases import require_session_case

                require_session_case(service, snapshot)
            if operation in {"authorize", "authorize_batch", "decline"} or (operation == "complete" and human):
                from .conversation_cases import cases_for, require_session_case
                require_session_case(service, snapshot)
                payload = dict(payload or {})
                evidence = dict(payload.get("evidence") or {})
                evidence.pop("host_review", None)
                payload.pop("host_approval", None)
                if "evidence" in payload:
                    payload["evidence"] = evidence
                text = evidence.get("user_text") if human else payload.get("user_text")
                proof = cases_for(service).attest("workflow_task." + operation, session_id, payload, text,
                                                  affirmative=operation in {"authorize", "authorize_batch", "complete"})
                if human:
                    payload["evidence"] = {**evidence, "host_review": proof}
                else:
                    payload["host_approval"] = proof
        if snapshot.get("rebind") or snapshot.get("lineage"):
            from ..blueprints.completion_store import CompletionStore
            from ..graph import continuation

            payload = payload or {}
            session, snapshot = continuation.follow(
                service.workspace.runtime, session, snapshot, stop_for_launch=operation == "next",
                stop_for_scope=payload.get("scope_hash") if operation == "activate_rebind" else None,
            )
            handoff = snapshot.get("handoff", {}).get("scope")
            resume_launch = operation == "next" and continuation.launch_pending(service.workspace.runtime, snapshot)
            explicit_replay = operation == "activate_rebind" and handoff and payload.get("scope_hash") == handoff["scope_hash"]
            if resume_launch or explicit_replay:
                with package_lock(service.workspace):
                    ensure_no_pending(service.workspace)
                    return continuation.activate(service, session, {"scope_hash": handoff["scope_hash"]})
            if operation == "preview_rebind":
                return continuation.preview(service, snapshot)
            if operation == "activate_rebind":
                with package_lock(service.workspace):
                    ensure_no_pending(service.workspace)
                    return continuation.activate(service, session, payload)
            repair = snapshot.get("rebind", {})
            if operation == "next" and repair.get("status") == "needed" and repair.get("work_id") and not repair.get("pending_operations"):
                work = CompletionStore(service.workspace.runtime).read(repair["work_id"])
                if work["status"] == "verified":
                    from ..graph.capabilities import resolve_graph

                    original = resolve_graph(snapshot["plan"]["graph"], service.workspace.root,
                                             admission=snapshot["bindings"], offline=snapshot["offline"])
                    if original["fingerprint"] != snapshot["plan"]["capability_fingerprint"]:
                        with package_lock(service.workspace):
                            ensure_no_pending(service.workspace)
                            scope = continuation.preview(service, snapshot)
                            if not scope["needs_approval"]:
                                return continuation.activate(service, session, {
                                    "scope_hash": scope["scope_hash"], "revision": digest(snapshot),
                                })
                            return {**session.interact("status", {}), "rebind_approval": scope}
        if operation == "progress":
            return graph_progress_page(session.id, snapshot, payload or {})
        if operation in {"status", "cancel", "preview_authorizations"}:
            return session.interact(operation,payload or {})
    with package_lock(service.workspace):
        ensure_no_pending(service.workspace)
        if operation == 'claim':
            from .queue import QueueStore

            pending = snapshot.get('pending_tasks', {}).get((payload or {}).get('task_id'), {})
            if not pending.get('claimed'):
                root = (snapshot.get('lineage') or {}).get('root_run_id') or snapshot.get('run_id')
                QueueStore(service.workspace.runtime).check_workflow_tool_for_run(root)
        result = session.interact(operation, payload or {})
        if result['status'] == 'complete' and operation != 'status':
            task = service.workspace.task(result['workflow_id'], read_only=True)
            continuation_state = read_json(session.path) if snapshot.get("lineage") else None
            if result.get("delivery_status")=="published":
                with closing(service.workspace.runtime.connect()) as db:
                    prior=db.execute("""SELECT p.run_id,r.output FROM graph_published p JOIN runs r USING(run_id)
                            JOIN deliveries d USING(run_id) WHERE p.assessment_id=? AND p.revision=? AND d.status='published'
                            ORDER BY d.published_at DESC LIMIT 1""",(result["assessment_id"],result["quality_revision"])).fetchone()
                if prior:
                    service.list_run_artifacts(prior["run_id"])
                    return {**result,"output":prior["output"],"run_id":prior["run_id"]}
            token = digest([result['revision'],result['quality_revision']]) if 'quality_revision' in result else result['revision']
            output = task.folder / 'outputs' / session.id / token
            from ..outputs import reject_links
            reject_links(output / 'report.json')
            saved_report=output / 'report.json'
            if 'quality_revision' in result and not saved_report.is_file():
                with closing(service.workspace.runtime.connect()) as db:
                    paths=db.execute("SELECT path FROM graph_previews WHERE assessment_id=?",(result["assessment_id"],)).fetchall()
                from .lifecycle import resolve_manifest_reference
                for row in paths:
                    candidate=resolve_manifest_reference(service.workspace.runtime,row[0]).parent/"report.json"
                    if candidate.is_file() and read_json(candidate)["blueprint"].get("quality_revision")==result["quality_revision"]:
                        saved_report=candidate
                        break
            if saved_report.is_file():
                report = read_json(saved_report)
                require(report['blueprint']['revision'] == result['revision'], '成果版本已變更')
                service.list_run_artifacts(report['run_id'])
            else:
                if continuation_state is not None:
                    from ..graph import continuation

                    report = continuation.deliver(service, session, continuation_state, output, token)
                else:
                    ticket = session.folder / 'delivery.json'
                    atomic_json(ticket, {'session_id': session.id})
                    request = StartRequest(task=task.manifest.id, source=ticket, output=output)
                    if service.user_turn_source is not None:
                        from .conversation_cases import require_session_case
                        from .service_execution import run_registered_workflow

                        require_session_case(service, snapshot)
                        report = run_registered_workflow(service, request)
                    else:
                        report = service._run_workflow_sync(request)
            require(report['blueprint']['status'] == 'complete', '正式成果未交付')
            result.update(output=str(report["output"]), run_id=report['run_id'])
            if report.get("delivery_status"):
                result["delivery_status"] = report["delivery_status"]
            if "result_delivery" in report:
                result["result_delivery"] = report["result_delivery"]
    return result
