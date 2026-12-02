"""Project lifecycle events, using identifiers and timestamps supplied by each authority."""

from datetime import UTC, datetime


def utc_stamp(value):
    try:
        if isinstance(value, (float, int)) and not isinstance(value, bool):
            return datetime.fromtimestamp(value, UTC).isoformat(timespec='microseconds')
        if isinstance(value, str) and value:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is not None:
                return parsed.astimezone(UTC).isoformat(timespec='microseconds')
    except (ValueError, OverflowError, OSError):
        pass
    return None


def event(source, identity, kind, time, observed, refs, *, status=None, code=None, parents=()):
    return {
        'source': source, 'source_event_id': str(identity), 'kind': kind, 'occurred_at': utc_stamp(time),
        'entity_refs': {key: value for key, value in refs.items() if isinstance(value, (str, int))},
        'parent_refs': list(parents), 'status': status, 'code': code,
        'evidence_ref': {'source': source, 'id': str(identity)}, 'observed_at': observed,
    }


def _refs(row, *fields):
    return {field: row.get(field) for field in fields}


def receipt_event(source, row, observed, evidence, parent_ids):
    refs = _refs(evidence, 'run_id', 'execution_id', 'delivery_id', 'artifact_set_id', 'workflow_id',
                 'build_id', 'project_id', 'studio_revision_id', 'update_id', 'operation_id',
                 'package_sha256', 'qualification_sha256', 'archive_sha256', 'manifest_sha256')
    refs.update(_refs(row, 'work_id', 'receipt_id'))
    return event(source, row['receipt_id'], row['stage'], row.get('created_at'), observed, refs,
                 status=row.get('status') or 'committed', parents=[{'receipt_id': item} for item in parent_ids
                                                                  if isinstance(item, str)])


def runtime_events(facts, observed):
    for row in facts['receipts']:
        yield receipt_event('runtime.handoff', row, observed, row['evidence'], row['parent_ids'])
    for states in facts['revisions'].values():
        for row in states:
            identity = f"{row['work_id']}:{row['revision']}"
            parents = [{'receipt_id': row['handoff_receipt_id']}] if row.get('handoff_receipt_id') else []
            yield event('runtime.design', identity, 'work.revision', row.get('updated_at'), observed,
                        _refs(row, 'work_id', 'revision', 'completion_id', 'project_id', 'workflow_id'),
                        status=row.get('status'), parents=parents)
    for row in facts['version_edges']:
        yield event('runtime.version_links', f"{row['work_id']}:{row['reference']}", 'workflow.version_link',
                    None, observed, _refs(row, 'work_id', 'reference'), status='linked', code='LEGACY_LINK')
    by_run = {}
    for row in facts['queue']:
        refs = _refs(row, 'execution_id', 'run_id', 'workflow_id', 'flow_id')
        if row['run_id']:
            by_run[row['run_id']] = row['execution_id']
        yield event('runtime.queue', f"{row['execution_id']}:submitted", 'queue.submitted',
                    row['submitted_at'], observed, {**refs, 'run_id': None}, status='queued')
        if row['started_at']:
            yield event('runtime.queue', f"{row['execution_id']}:started", 'queue.run_linked', row['started_at'],
                        observed, refs, status='running',
                        parents=[{'execution_id': row['execution_id'], 'phase': 'submitted'}])
        if row['finished_at']:
            yield event('runtime.queue', f"{row['execution_id']}:finished", 'queue.finished', row['finished_at'],
                        observed, refs, status=row['status'], code=row['error_code'])
    modern_ids = {row['run_id'] for row in facts['runs']}
    for row in facts['run_identity']:
        if row['run_id'] not in modern_ids:
            yield event('runtime.runs', row['run_id'], 'run.legacy_link', row['started'], observed,
                        _refs(row, 'run_id', 'flow_id'), status=row['status'], code='LEGACY_LINK')
    for row in facts['runs']:
        refs = _refs(row, 'run_id', 'revision_id')
        parents = [{'execution_id': by_run[row['run_id']]}] if row['run_id'] in by_run else []
        yield event('runtime.runs', f"{row['run_id']}:reserved", 'run.reserved', row['started_at'], observed, refs,
                    status='created', parents=parents)
        if row['ended_at']:
            yield event('runtime.runs', f"{row['run_id']}:finished", 'run.finished', row['ended_at'], observed,
                        {**refs, **_refs(row, 'error_id', 'result_status', 'delivery_status')},
                        status=row['execution_status'], parents=parents)
    for row in facts['events']:
        yield event('runtime.events', row['event_id'], row['event_type'], row['timestamp_utc'],
                    observed, _refs(row, 'run_id', 'step_attempt_id'))
    for row in facts['diagnostics']:
        yield event('runtime.diagnostics', row['error_id'], 'run.diagnostic', row['occurred_at'],
                    observed, _refs(row, 'run_id', 'error_id'), code=row['code'])
    for row in facts['artifacts']:
        yield event('runtime.artifacts', row['artifact_set_id'], 'artifact.recorded', row['created_at'], observed,
                    _refs(row, 'run_id', 'artifact_set_id', 'manifest_sha256'))
    for row in facts['deliveries']:
        parent = [{'artifact_set_id': row['artifact_set_id']}]
        yield event('runtime.delivery', row['delivery_id'], 'delivery.recorded', row['published_at'], observed,
                    _refs(row, 'run_id', 'delivery_id', 'artifact_set_id'), status=row['status'], parents=parent)
    for row in facts['previews']:
        yield event('runtime.previews', row['run_id'], 'delivery.preview', None, observed,
                    _refs(row, 'run_id', 'assessment_id'), status='withheld')
    for row in facts['assessments']:
        yield event('runtime.quality', row['id'], 'quality.assessed', row['created_at'], observed,
                    {'assessment_id': row['id'], 'session_id': row['session_id']}, status=row['result_status'])
    for row in facts['quality']:
        yield event('runtime.quality', row['id'], 'quality.feedback', row['created_at'], observed,
                    _refs(row, 'assessment_id', 'revision'), status=row['result_status'])
    for row in facts['dispatch']:
        yield event('runtime.dispatch', row['sequence'], 'dispatch.' + row['state'], row['recorded_at'],
                    observed, _refs(row, 'request_key', 'evidence_ref'), status=row['state'])


def studio_events(facts, observed):
    sessions = {row['session_id']: row['project_id'] for row in facts['sessions']}
    for row in facts['revisions']:
        refs = {'project_id': sessions[row['session_id']], **_refs(row, 'session_id', 'revision')}
        yield event('studio.interviews', f"{row['session_id']}:{row['revision']}", 'studio.revision',
                    row['created_at'], observed, refs, status=row['phase'])
    for row in facts['receipts']:
        yield receipt_event('studio.handoff', row, observed, row, [row['parent_receipt_id']])
    for row in facts['releases']:
        yield event('studio.releases', row['release_id'], 'studio.release', row['created_at'], observed,
                    _refs(row, 'release_id', 'project_id', 'build_id', 'approval_id'), status=row['status'])
    for row in facts['reconciliations']:
        yield event('studio.recovery', f"{row['release_id']}:{row['observation_hash']}", 'studio.release_reconciled',
                    row['created_at'], observed, _refs(row, 'project_id', 'release_id'), status=row['outcome'],
                    parents=[{'release_id': row['release_id']}])
