"""Project measured installation stages from committed lifecycle receipts."""

from datetime import datetime


def _parent(events, child, kind, status):
    parents = {ref.get("receipt_id") for ref in child["parent_refs"]}
    refs = child["entity_refs"]
    matches = [event for event in events
               if event["kind"] == kind and event["status"] == status
               and event["source_event_id"] in parents
               and event["entity_refs"].get("work_id") == refs.get("work_id")
               and event["entity_refs"].get("build_id") == refs.get("build_id")]
    return matches[0] if len(matches) == 1 else None


def _period(name, start, finish):
    if not start or not finish or not start["occurred_at"] or not finish["occurred_at"]:
        return None
    begin, end = (datetime.fromisoformat(item["occurred_at"]) for item in (start, finish))
    if end < begin:
        return None
    return {
        "stage": name, "seconds": round((end - begin).total_seconds(), 3),
        "started_at": start["occurred_at"], "finished_at": finish["occurred_at"],
        "start_evidence": start["evidence_ref"], "finish_evidence": finish["evidence_ref"],
    }


def installation_timing(events, work_id):
    """Use the pinned timeline snapshot, without treating unobserved time as build time."""
    own = [item for item in events if item["entity_refs"].get("work_id") == work_id]
    files = [item for item in own if item["source"] == "files.installation"]
    handoffs = [item for item in own if item["source"] == "runtime.handoff"]
    committed = [item for item in files if item["kind"] == "package.install" and item["status"] == "committed"]
    requests = [item for item in handoffs if item["kind"] == "design.installation_intent_approval"
                and item["status"] == "committed"]
    timing = []
    for finish in sorted(committed, key=lambda item: item["occurred_at"] or ""):
        install = _parent(files, finish, "package.install", "intent")
        build = _parent(handoffs, install, "blueprint.build", "committed") if install else None
        build_start = _parent(handoffs, build, "blueprint.build", "intent") if build else None
        periods = [_period("build_and_verification", build_start, build), _period("installation", install, finish)]
        if (len(committed) == 1 and len(requests) == 1 and build_start and requests[0]["occurred_at"]
                and build_start["occurred_at"]
                and requests[0]["occurred_at"] <= build_start["occurred_at"]):
            periods.append(_period("recorded_install_request_to_receipt", requests[0], finish))
        if measured := [period for period in periods if period is not None]:
            timing.append({"build_id": finish["entity_refs"]["build_id"], "installation_evidence": finish["evidence_ref"],
                           "periods": measured})
    return timing
