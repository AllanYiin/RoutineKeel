"""Read-only facts used to project work history across the two databases."""

import json
from collections import defaultdict

from ..runtime import canonical


class Snapshot:
    def __init__(self, db, watermarks):
        self.db = db
        self.tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        self.watermarks = {} if watermarks is None else dict(watermarks)
        self.initial = watermarks is None

    def rows(self, table, columns='*', where='1', parameters=()):
        if table not in self.tables:
            return []
        if self.initial and table not in self.watermarks:
            self.watermarks[table] = self.db.execute(f'SELECT COALESCE(MAX(rowid),0) FROM {table}').fetchone()[0]
        cap = self.watermarks.get(table, 0)
        if not cap:
            return []
        return [dict(row) for row in self.db.execute(
            f'SELECT {columns} FROM {table} WHERE rowid<=? AND ({where})', (cap, *parameters),
        )]

    def matching(self, table, field, values, columns='*'):
        if not values:
            return []
        return self.rows(table, columns, f'{field} IN (SELECT value FROM json_each(?))', (canonical(sorted(values)),))


def values(rows, key):
    return {row[key] for row in rows if isinstance(row.get(key), str)}


def _revisions(view, work_ids):
    if not work_ids:
        return []
    field = "work_id IN (SELECT value FROM json_each(?)) OR json_extract(body,'$.origin.workflow_design_id') IN (SELECT value FROM json_each(?))"
    supplied = canonical(sorted(work_ids))
    return [json.loads(row['body']) for row in view.rows('blueprint_completion_revisions', 'body', field, (supplied, supplied))]


def _work_receipts(view, work_ids, run_ids, execution_ids):
    keys = ('work_id', "json_extract(evidence_json,'$.run_id')", "json_extract(evidence_json,'$.execution_id')")
    parts, params = [], []
    for field, identities in zip(keys, (work_ids, run_ids, execution_ids), strict=True):
        if identities:
            parts.append(f'{field} IN (SELECT value FROM json_each(?))')
            params.append(canonical(sorted(identities)))
    if not parts:
        return []
    rows = view.rows('handoff_receipts', '*', ' OR '.join(parts), params)
    return [{
        **row, 'evidence': json.loads(row['evidence_json']), 'parent_ids': json.loads(row['parent_receipt_ids_json']),
    } for row in rows]


def _versions(states):
    versions = set()
    for state in states:
        record = state.get('finalized') or {}
        reference = record.get('reference')
        if isinstance(reference, str) and '@' in reference:
            versions.add(tuple(reference.rsplit('@', 1)))
    return versions


def _design_refs_for_runs(view, run_ids):
    identities = view.matching('run_executions', 'run_id', run_ids, 'run_id,revision_id')
    revisions = view.matching('workflow_revisions', 'revision_id', values(identities, 'revision_id'),
                              'revision_id,flow_id,contract_version')
    tasks = {row['flow_id']: row['task_id'] for row in view.matching(
        'flows', 'flow_id', values(revisions, 'flow_id'), 'flow_id,task_id',
    )}
    refs = {f"{tasks[row['flow_id']]}@{row['contract_version']}" for row in revisions if row['flow_id'] in tasks}
    return view.matching('blueprint_completion_revisions', "json_extract(body,'$.finalized.reference')",
                         refs, "work_id,json_extract(body,'$.finalized.reference') AS reference")


def runtime_facts(db, selector, watermarks, version_reference=None):
    view = Snapshot(db, watermarks)
    kind, identity = next(iter(selector.items()))
    work_ids = {identity} if kind == 'work_id' else set()
    execution_ids = {identity} if kind == 'execution_id' else set()
    run_ids = {identity} if kind == 'run_id' else set()
    queue = view.matching('execution_queue', 'execution_id', execution_ids)
    run_ids |= values(queue, 'run_id')
    queue += view.matching('execution_queue', 'run_id', run_ids)
    execution_ids |= values(queue, 'execution_id')
    receipts = _work_receipts(view, work_ids, run_ids, execution_ids)
    work_ids |= values(receipts, 'work_id')
    version_edges = _design_refs_for_runs(view, run_ids)
    work_ids |= values(version_edges, 'work_id')
    designs = _revisions(view, work_ids)
    work_ids |= values(designs, 'work_id') | values(designs, 'completion_id')
    work_ids |= values([(state.get('origin') or {}) for state in designs], 'workflow_design_id')
    designs = _revisions(view, work_ids)

    # A finalized reference identifies a workflow version, even if the execution came from an older CLI.
    version_keys = _versions(designs)
    if version_reference is not None:
        version_keys &= {tuple(version_reference.rsplit('@', 1))}
        if not version_keys:
            designs = []
            work_ids = set()
        else:
            designs = [row for row in designs if (row.get('finalized') or {}).get('reference') in (None, version_reference)
                       and row.get('version_reference') in (None, version_reference)]
    selected_builds = values([row.get('finalized') or {} for row in designs], 'build_id')
    flow_workflows = {row['flow_id']: row['task_id'] for row in view.matching(
        'flows', 'task_id', {workflow for workflow, _ in version_keys}, 'flow_id,task_id',
    )}
    revision_ids = {
        row['revision_id'] for row in view.matching(
            'workflow_revisions', 'flow_id', set(flow_workflows), 'revision_id,flow_id,contract_version',
        ) if (flow_workflows[row['flow_id']], row['contract_version']) in version_keys
    }
    if kind == 'work_id':
        run_ids |= values(view.matching('run_executions', 'revision_id', revision_ids, 'run_id'), 'run_id')
        verified_refs = {'@'.join(pair) for pair in version_keys}
        queue += view.matching('execution_queue', 'workflow_id', verified_refs)
    queue += view.matching('execution_queue', 'run_id', run_ids)
    queue = list({row['execution_id']: row for row in queue}.values())
    run_ids |= values(queue, 'run_id')
    execution_ids |= values(queue, 'execution_id')
    runs = view.matching('runs', 'run_id', run_ids, 'run_id,flow_id,status,started,finished,error')
    executions = view.matching('run_executions', 'run_id', run_ids,
                               'run_id,revision_id,execution_status,result_status,delivery_status,started_at,ended_at,error_id')
    stages = _work_receipts(view, work_ids, run_ids, execution_ids)
    if version_reference is not None:
        stages = [row for row in stages if row['evidence'].get('build_id') in ({None} | selected_builds)]
    groups = defaultdict(list)
    for row in designs:
        groups[row['work_id']].append(row)
    scope = {
        'work_ids': sorted(work_ids),
        'run_ids': sorted(values(runs, 'run_id') | values(executions, 'run_id')),
        'execution_ids': sorted(values(queue, 'execution_id')),
        'project_ids': sorted(values(designs, 'project_id') | values([row['evidence'] for row in stages], 'project_id')),
        'build_ids': sorted(values([row['evidence'] for row in stages], 'build_id') | selected_builds),
        'version_references': sorted({'@'.join(pair) for pair in version_keys}),
        'workflow_ids': sorted(values(designs, 'workflow_id')
                               | {row['workflow_id'].split('@', 1)[0] for row in queue}
                               | values(view.matching('flows', 'flow_id', values(runs, 'flow_id'), 'task_id'), 'task_id')),
        'draft_ids': sorted(values(designs, 'draft_id') | values(designs, 'source_id')
                            | values([row['evidence'] for row in stages], 'draft_id')),
    }
    assessment = view.matching('graph_published', 'run_id', run_ids, 'run_id,assessment_id,revision')
    previews = view.matching('graph_previews', 'run_id', run_ids, 'run_id,assessment_id')
    quality = view.matching('graph_feedback', 'assessment_id', values(assessment + previews, 'assessment_id'),
                            "id,assessment_id,revision,created_at,json_extract(body,'$.result_status') AS result_status")
    assessments = view.matching('graph_assessments', 'id', values(assessment + previews, 'assessment_id'),
                                "id,session_id,created_at,json_extract(body,'$.result_status') AS result_status")
    dispatch_scopes = view.matching('dispatch_reservation_scopes', 'scope', {f'run:{item}' for item in run_ids})
    dispatch = view.matching('dispatch_reconciliation', 'request_key', values(dispatch_scopes, 'request_key'),
                             'sequence,request_key,state,evidence_ref,recorded_at')
    return {
        'watermarks': view.watermarks, 'scope': scope, 'revisions': groups, 'queue': queue,
        'run_identity': runs, 'runs': executions, 'receipts': stages, 'quality': quality, 'previews': previews,
        'assessments': assessments,
        'version_edges': version_edges,
        'events': view.matching('event_index', 'run_id', run_ids, 'event_id,run_id,step_attempt_id,event_type,timestamp_utc'),
        'diagnostics': view.matching('diagnostics', 'run_id', run_ids, 'error_id,run_id,code,occurred_at'),
        'artifacts': view.matching('artifact_sets', 'run_id', run_ids, 'artifact_set_id,run_id,manifest_sha256,created_at'),
        'deliveries': view.matching('deliveries', 'run_id', run_ids),
        'dispatch': dispatch,
        'dispatch_pending': [row for row in view.matching(
            'dispatch_reservations', 'request_key', values(dispatch_scopes, 'request_key'),
            'request_key,state,current_receipt',
        ) if row['state'] in {'sent', 'reconcile_required'}],
    }


def studio_facts(db, scope, watermarks):
    view = Snapshot(db, watermarks)
    receipts = view.matching('studio_handoff_receipts', 'work_id', set(scope['work_ids']))
    project_ids = set(scope['project_ids']) | values(receipts, 'project_id')
    sessions = view.matching('studio_interviews', 'project_id', project_ids)
    revisions = view.matching('studio_interview_revisions', 'session_id', values(sessions, 'session_id'),
                              'session_id,revision,created_at,json_extract(snapshot_json,\'$.phase\') AS phase')
    return {
        'watermarks': view.watermarks, 'receipts': receipts, 'sessions': sessions, 'revisions': revisions,
        'releases': view.matching('studio_releases', 'project_id', project_ids,
                                   'release_id,project_id,build_id,approval_id,status,created_at'),
        'reconciliations': view.matching('studio_release_reconciliations', 'project_id', project_ids,
                                         'release_id,observation_hash,outcome,created_at'),
    }
