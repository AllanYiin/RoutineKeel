"""Local, revisioned records for work deriving from an immutable blueprint."""

import json
import sqlite3
from contextlib import closing

from ..runtime import FlowError, canonical, digest
from ..storage.handoff_receipts import append_receipt, receipt


def _capture_build(db, previous, state):
    trial = state.get("trial", {})
    build_id, input_sha256 = trial.get("build_id"), trial.get("key")
    if not build_id or not input_sha256:
        return
    origin = state.get("origin") or {}
    work_id = origin.get("workflow_design_id") or state["work_id"]
    scope = {"issuer": "runtime", "stage": "blueprint.build", "operation_key": build_id}
    evidence = {"build_id": build_id, "draft_id": state["draft_id"], "completion_id": state["work_id"]}
    if state["status"] == "trial_queued" and build_id != previous.get("trial", {}).get("build_id"):
        state.pop("build_receipt_id", None)
        approval = origin.get("finalization_receipt_id")
        append_receipt(db, **scope, work_id=work_id, input_sha256=input_sha256, status="intent",
                       parent_receipt_ids=[approval] if approval else (), evidence=evidence)
    candidate = state.get("candidate")
    if not candidate or candidate.get("status") != "verified" or candidate == previous.get("candidate"):
        return
    if candidate.get("build_id") != build_id:
        raise FlowError("STATE_CONFLICT", "候選建置與原試做識別碼不符。")
    intent = receipt(db, **scope, status="intent")
    scope_hashes = {item["request_hash"] for item in state.get("qualification", {}).values()
                    if (item.get("report") or {}).get("verdict") == "PASS" and item.get("request_hash")}
    qualification = [] if not scope_hashes else [row[0] for row in db.execute(
        """SELECT receipt_id FROM handoff_receipts WHERE work_id=? AND stage='binding.qualify'
           AND status='committed' AND json_extract(evidence_json,'$.result_status')='succeeded'
           AND json_extract(evidence_json,'$.scope_hash') IN (SELECT value FROM json_each(?))
           ORDER BY created_at, receipt_id""",
        (state["work_id"], canonical(sorted(scope_hashes))),
    )]
    state["build_receipt_id"] = append_receipt(
        db, **scope, work_id=work_id, input_sha256=input_sha256, status="committed",
        parent_receipt_ids=([intent["receipt_id"]] if intent else []) + qualification,
        evidence={**evidence, "package_sha256": candidate["archive_sha256"],
                  "qualification_sha256": digest(candidate.get("capability_evidence"))},
    )


def _events(previous, state):
    known = {item["scope_hash"] for item in previous.get("gaps", [])}
    events = []
    if state["work_id"].startswith("design_") and state["status"] != previous.get("status"):
        events.append({"type": "design_status", "status": state["status"]})
    job = state.get("finalization_job") or {}
    previous_job = previous.get("finalization_job") or {}
    if job.get("id") != previous_job.get("id"):
        tracked_job = job or previous_job
        events.append({"type": "finalization_job_queued" if job else "finalization_job_finished",
                       "job_id": tracked_job["id"], "operation": tracked_job["operation"]})
    if job.get("failure") and job.get("failure") != previous_job.get("failure"):
        events.append({"type": "finalization_job_blocked", "job_id": job["id"], "code": job["failure"]["code"]})
    for gap in state.get("gaps", []):
        if gap["scope_hash"] not in known:
            events.append(
                {"type": "gap_detected", "gap_id": gap["id"], "code": gap["code"]}
            )
            if state["status"] in {"needs_source", "needs_input"}:
                events.append(
                    {
                        "type": "input_requested",
                        "gap_id": gap["id"],
                        "actions": gap["actions"],
                    }
                )
    if state["status"] in {"preparing", "qualifying", "trial_queued"}:
        events.append({"type": "action_started", "phase": state["status"]})
    for key, outcome in state.get("qualification", {}).items():
        report = outcome.get("report") or {}
        if report.get("verdict") == "PASS" and outcome != previous.get(
            "qualification", {}
        ).get(key):
            events.append(
                {
                    "type": "action_verified",
                    "node": key,
                    "request_hash": outcome["request_hash"],
                }
            )
    for key, preparation in state.get("preparations", {}).items():
        if preparation.get("status") == "prepared" and preparation != previous.get("preparations", {}).get(key):
            events.append({"type": "action_verified", "node": key, "operation_id": preparation["operation_id"]})
    for key, operation in state.get("host_operations", {}).items():
        status = operation["status"]
        if status != previous.get("host_operations", {}).get(key, {}).get("status"):
            events.append({"type": "host_preparation", "operation_id": key, "status": status})
    trial = state.get("trial", {})
    old_trial = previous.get("trial", {})
    if trial.get("outcome") and (trial.get("build_id"), trial["outcome"]) != (
        old_trial.get("build_id"),
        old_trial.get("outcome"),
    ):
        events.append(
            {
                "type": "trial_finished",
                "build_id": trial["build_id"],
                "outcome": trial["outcome"],
            }
        )
    if state["status"] in {"installed", "needs_update"} and state[
        "status"
    ] != previous.get("status"):
        events.append({"type": "install_rechecked", "status": state["status"]})
    return [
        {
            **event,
            "work_id": state["work_id"],
            "revision": state["revision"],
            "timestamp": state["updated_at"],
        }
        for event in events
    ]


class CompletionStore:
    def __init__(self, runtime):
        self.runtime = runtime

    def find(self, work_id):
        self.runtime.initialize()
        with closing(self.runtime.connect()) as db:
            return self._latest(db, work_id)

    @staticmethod
    def _latest(db, work_id):
        row = db.execute(
            "SELECT body FROM blueprint_completion_revisions "
            "WHERE work_id=? ORDER BY revision DESC LIMIT 1",
            (work_id,),
        ).fetchone()
        return json.loads(row[0]) if row else None

    def observe(self, work_id):
        """Read committed progress without migrating the database or recovering unrelated runs."""
        database = self.runtime.home / "state.sqlite3"
        if not database.is_file():
            return None
        try:
            with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)) as db:
                return self._latest(db, work_id)
        except sqlite3.OperationalError as exc:
            if str(exc) != "no such table: blueprint_completion_revisions":
                raise
            return None

    def read(self, work_id, *, read_only=False):
        state = self.observe(work_id) if read_only else self.find(work_id)
        if state is None:
            raise FlowError("INVALID_CONFIGURATION", "找不到這項藍圖補強工作。")
        return state

    def for_draft(self, draft_id, intent):
        """Return the latest non-retired work per identity, including revised drafts."""
        database = self.runtime.home / "state.sqlite3"
        if not database.is_file():
            return []
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)) as db:
            db.row_factory = sqlite3.Row
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='blueprint_completion_revisions' AND type='table'").fetchone() is None:
                return []
            rows = db.execute(
                """SELECT r.body FROM blueprint_completion_revisions r
                   JOIN (SELECT work_id, MAX(revision) AS revision
                         FROM blueprint_completion_revisions GROUP BY work_id) latest
                   USING (work_id, revision)
                   WHERE (json_extract(r.body, '$.draft_id') = ?
                          OR json_extract(r.body, '$.source_draft_id') = ?)
                     AND json_extract(r.body, '$.intent') = ?
                     AND json_extract(r.body, '$.status') NOT IN ('archived', 'cancelled')
                   ORDER BY json_extract(r.body, '$.updated_at') DESC, r.work_id
                   LIMIT 20""",
                (draft_id, draft_id, intent),
            ).fetchall()
        fields = ("work_id", "draft_id", "source_draft_id", "workflow_id",
                  "status", "revision", "intent", "updated_at")
        return [
            {**{field: state.get(field) for field in fields},
             "selected_tools": sorted(state.get("binding_selections", {})),
             "case_strategy": state.get("case_strategy", {}).get("mode")}
            for state in (json.loads(row["body"]) for row in rows)
        ]

    def replay(self, work_id, request_id, request_hash):
        with closing(self.runtime.connect()) as db:
            row = db.execute(
                "SELECT request_hash, body FROM blueprint_completion_revisions "
                "WHERE work_id=? AND request_id=?",
                (work_id, request_id),
            ).fetchone()
        if row and row["request_hash"] != request_hash:
            raise FlowError("REVISION_CONFLICT", "同一補強請求識別碼已用於其他內容。")
        return json.loads(row["body"]) if row else None

    def begin_handoff(
        self, work_id, request_id, request_hash, *, stage, evidence, accepted_at=None
    ):
        self.runtime.initialize(recover_runs=False)
        scope = {
            "issuer": "runtime",
            "stage": stage,
            "operation_key": digest([work_id, request_id]),
            "input_sha256": request_hash,
            "work_id": work_id,
        }
        with closing(self.runtime.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if accepted_at is not None:
                previous = db.execute(
                    "SELECT created_at,evidence_json FROM handoff_receipts "
                    "WHERE issuer=? AND stage=? AND operation_key=? AND status='intent'",
                    (scope["issuer"], scope["stage"], scope["operation_key"]),
                ).fetchone()
                if previous is None:
                    evidence = {**evidence, "accepted_at": accepted_at}
                else:
                    recorded = json.loads(previous["evidence_json"]).get("accepted_at")
                    accepted_at = recorded or previous["created_at"]
                    if recorded is not None:
                        evidence = {**evidence, "accepted_at": recorded}
            intent = append_receipt(db, **scope, status="intent", evidence=evidence)
        return scope, intent, accepted_at

    def save(self, state, request_id, request_hash, *, handoff=None, receipt_slot=None):
        with closing(self.runtime.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT body FROM blueprint_completion_revisions WHERE work_id=? AND revision=?",
                (state["work_id"], state["revision"] - 1),
            ).fetchone()
            previous = json.loads(row["body"]) if row else {}
            state = {**state, "events": _events(previous, state)}
            if state["work_id"].startswith("completion_"):
                _capture_build(db, previous, state)
            if handoff is not None:
                scope, parents, evidence = handoff
                state["handoff_receipt_id"] = append_receipt(
                    db, **scope, status="committed", parent_receipt_ids=parents,
                    evidence={**evidence, "design_revision": state["revision"], "design_sha256": digest(state)},
                )
                if receipt_slot:
                    state["approval_receipts"] = {
                        **state.get("approval_receipts", {}), receipt_slot: state["handoff_receipt_id"],
                    }
            db.execute(
                "INSERT INTO blueprint_completion_revisions VALUES(?,?,?,?,?)",
                (
                    state["work_id"],
                    state["revision"],
                    request_id,
                    request_hash,
                    canonical(state),
                ),
            )
        return state

    def history(self, work_id):
        self.read(work_id)
        with closing(self.runtime.connect()) as db:
            rows = db.execute(
                "SELECT body FROM blueprint_completion_revisions WHERE work_id=? ORDER BY revision",
                (work_id,),
            ).fetchall()
        return [json.loads(row["body"]) for row in rows]

    def observe_revision(self, work_id, revision):
        database = self.runtime.home / "state.sqlite3"
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)) as db:
            row = db.execute(
                "SELECT body FROM blueprint_completion_revisions WHERE work_id=? AND revision=?", (work_id, revision),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def history_revisions(self, work_id, after, through, limit):
        database = self.runtime.home / "state.sqlite3"
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                """SELECT revision, json_extract(body, '$.status') AS status,
                          json_extract(body, '$.updated_at') AS updated_at,
                          json_extract(body, '$.proposal.review_hash') AS review_hash
                   FROM blueprint_completion_revisions
                   WHERE work_id=? AND revision>? AND revision<=?
                   ORDER BY revision LIMIT ?""", (work_id, after, through, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def designs(self, workflow_id, *, archived=False):
        self.runtime.initialize()
        with closing(self.runtime.connect()) as db:
            rows = db.execute(
                """SELECT body
                   FROM blueprint_completion_revisions AS r
                   JOIN (
                       SELECT work_id, MAX(revision) AS revision
                       FROM blueprint_completion_revisions
                       WHERE substr(work_id, 1, 7) = 'design_'
                       GROUP BY work_id
                   ) latest USING (work_id, revision)
                   WHERE (? IS NULL OR json_extract(body, '$.workflow_id') = ?)
                     AND (? OR json_extract(body, '$.status') != 'archived')
                   ORDER BY json_extract(body, '$.updated_at') DESC, r.work_id
                   LIMIT 30""",
                (workflow_id, workflow_id, archived),
            ).fetchall()
        return [json.loads(row["body"]) for row in rows]
