"""Read-only lifecycle projection and pagination for CLI and MCP."""

import base64
import json
import re
from datetime import UTC, datetime
from functools import partial

from ..outputs import reject_links
from ..runtime import FlowError, canonical, digest
from ..storage.readonly import read_state
from ..workflow_sources import directory as source_directory
from .installation_timing import installation_timing
from .timeline_events import (
    event,
    receipt_event,
    runtime_events,
    studio_events,
    utc_stamp,
)
from .timeline_sources import runtime_facts, studio_facts

SELECTORS = {
    'work_id': re.compile(r'(?:design|completion)_[a-f0-9]{32}'),
    'execution_id': re.compile(r'execution_[a-f0-9]{32}'),
    'run_id': re.compile(r'run_[a-f0-9]{32}'),
}
MISSING_SCOPE = {'work_ids': (), 'run_ids': (), 'execution_ids': (), 'project_ids': (),
                 'build_ids': (), 'workflow_ids': (), 'draft_ids': (), 'version_references': ()}
VERSION_REFERENCE = re.compile(r'[A-Za-z][A-Za-z0-9_.-]{0,127}@\d+\.\d+\.\d+')


def _decode(cursor, query):
    try:
        if not isinstance(cursor, str) or len(cursor) > 131072:
            raise ValueError('cursor length')
        value = json.loads(base64.b64decode(cursor, altchars=b'-_', validate=True))
        if value['query'] != query or utc_stamp(value['cutoff']) != value['cutoff']:
            raise ValueError('cursor scope')
        last = value['last']
        if not isinstance(last, list) or len(last) != 3 or any(not isinstance(item, str) for item in last):
            raise ValueError('cursor position')
        for source in ('runtime', 'studio'):
            high = value['watermarks'][source]
            if high is not None and (not isinstance(high, dict)
                    or any(type(item) is not int or not 0 <= item <= 2**63 - 1 for item in high.values())):
                raise ValueError('cursor watermark')
        files = value['watermarks']['files']
        if files is not None and (not isinstance(files, list) or any(not isinstance(item, str) for item in files)):
            raise ValueError('cursor file watermark')
        return value
    except (ValueError, KeyError, TypeError, RecursionError):
        raise FlowError('INVALID_CONFIGURATION', '時間軸游標不符；請從原識別碼重新查詢。') from None


def _position(item):
    return item['occurred_at'] or '\uffff', item['source'], item['source_event_id']


def _source(name, observation):
    return {'name': name, 'status': 'unavailable' if observation.code else 'available', **observation.source()}


def _json_file(path):
    reject_links(path)
    with path.open('rb') as stream:
        data = stream.read(1_048_577)
    if len(data) > 1_048_576:
        raise ValueError('receipt too large')
    result = json.loads(data)
    if not isinstance(result, dict):
        raise TypeError('invalid receipt')
    return result


def _file_facts(home, scope, observed):
    rows, pending, problems = [], [], []
    updates = home / 'workflow_updates'
    folders = (home / 'finalized_workflows', updates)
    files = []
    for folder in folders:
        try:
            reject_links(folder)
            pattern = '*.json' if folder.name == 'finalized_workflows' else 'update_*/record.json'
            files.extend((folder.name, path) for path in sorted(folder.glob(pattern)))
        except (FlowError, OSError):
            problems.append('FILE_EVIDENCE_UNAVAILABLE')
    for draft in scope['draft_ids']:
        try:
            directory = source_directory(home, draft) / 'builds'
            for key in scope['build_ids']:
                if re.fullmatch(r'[a-f0-9]{32}', key):
                    for kind, filename in (('installation', 'installation.json'), ('install_intent', 'installation-intent.json')):
                        path = directory / key / filename
                        reject_links(path)
                        if path.is_file():
                            files.append((kind, path))
        except (FlowError, OSError):
            problems.append('FILE_EVIDENCE_UNAVAILABLE')
    for kind, path in files:
        try:
            row = _json_file(path)
            if kind == 'finalized_workflows':
                if row.get('work_id') not in scope['work_ids'] or row.get('reference') not in scope['version_references']:
                    continue
                refs = {key: row.get(key) for key in ('work_id', 'workflow_id', 'reference', 'build_id', 'archive_sha256')}
                rows.append(event('files.finalized', row['reference'], 'workflow.finalized', None,
                                  observed, refs, status='finalized'))
            elif kind == 'installation':
                if row.get('build_id') not in scope['build_ids']:
                    continue
                handoff = row.get('handoff_receipt')
                if handoff:
                    rows.append(receipt_event('files.installation', handoff, observed, handoff,
                                              handoff['parent_receipt_ids']))
                else:
                    rows.append(event('files.installation', row['build_id'], 'installation.legacy_link', None,
                                      observed, {'build_id': row['build_id']}, status=row.get('status'), code='LEGACY_LINK'))
            elif kind == 'install_intent':
                if row.get('build_id') not in scope['build_ids']:
                    continue
                rows.append(receipt_event('files.installation', row, observed, row, row['parent_receipt_ids']))
                if not (path.parent / 'installation.json').is_file():
                    pending.append({'code': 'WORKFLOW_INSTALL_PENDING', 'receipt_id': row['receipt_id'],
                                    'evidence_ref': {'source': 'files.installation', 'id': row['receipt_id']},
                                    'next_action': {'command': 'workflow-design status', 'work_id': row.get('work_id')}})
            elif row.get('workflow_id') in scope['workflow_ids']:
                for field in ('apply_intent', 'applied_receipt', 'rollback_intent', 'rollback_receipt'):
                    if handoff := row.get(field):
                        rows.append(receipt_event('files.updates', handoff, observed, handoff, handoff['parent_receipt_ids']))
                if not row.get('apply_intent'):
                    rows.append(event('files.updates', row['update_id'], 'update.legacy_link', row.get('created_at'),
                                      observed, {'update_id': row['update_id'], 'workflow_id': row['workflow_id']},
                                      status=row.get('status'), code='LEGACY_LINK'))
                if row.get('status') in {'prepared', 'restoring'}:
                    pending.append({'code': 'WORKFLOW_UPDATE_PENDING', 'update_id': row['update_id'],
                                    'evidence_ref': {'source': 'files.updates', 'id': row['update_id']},
                                    'next_action': {'command': 'recover-workflow-update'}})
        except (FlowError, OSError, TypeError, ValueError, KeyError):
            problems.append('FILE_EVIDENCE_UNAVAILABLE')
    return rows, pending, sorted(set(problems))


def _pending(runtime, studio, pending):
    if runtime:
        closed = {(row['issuer'], row['stage'], row['operation_key'])
                  for row in runtime['receipts'] if row['status'] in {'committed', 'superseded'}}
        for row in runtime['receipts']:
            if row['status'] != 'intent' or (row['issuer'], row['stage'], row['operation_key']) in closed:
                continue
            evidence = row['evidence']
            if row['stage'] == 'delivery.publish':
                action = {'command': 'diagnose', 'run_id': evidence['run_id']}
                code = 'DELIVERY_RECOVERY_REQUIRED'
            elif evidence.get('run_id'):
                action = {'command': 'diagnose', 'run_id': evidence['run_id']}
                code = 'HANDOFF_RESULT_UNAVAILABLE'
            elif evidence.get('execution_id'):
                action = {'command': 'execution-status', 'execution_id': evidence['execution_id']}
                code = 'HANDOFF_RESULT_UNAVAILABLE'
            else:
                action = {'command': 'workflow-design status', 'work_id': row['work_id']}
                code = 'HANDOFF_RESULT_UNAVAILABLE'
            pending.append({'code': code, 'receipt_id': row['receipt_id'], 'next_action': action,
                            'evidence_ref': {'source': 'runtime.handoff', 'id': row['receipt_id']}})
        for row in runtime['dispatch_pending']:
            pending.append({'code': 'TOOL_RESULT_UNKNOWN', 'request_key': row['request_key'],
                            'evidence_ref': {'source': 'runtime.dispatch', 'id': row['request_key']},
                            'next_action': {'command': 'efficiency pending-dispatches',
                                            'reason': '先核對原外部操作回執'}})
    if studio:
        for row in studio['releases']:
            if row['status'] == 'prepared':
                pending.append({'code': 'STUDIO_RELEASE_PENDING', 'release_id': row['release_id'],
                                'evidence_ref': {'source': 'studio.releases', 'id': row['release_id']},
                                'next_action': {'operation': 'inspect_release', 'project_id': row['project_id'],
                                                'release_id': row['release_id']}})
    return pending


def workflow_timeline(workspace, *, work_id=None, execution_id=None, run_id=None, version_reference=None,
                      cursor=None, limit=50):
    selector = {key: value for key, value in (('work_id', work_id), ('execution_id', execution_id), ('run_id', run_id))
                if value is not None}
    if (len(selector) != 1 or any(not isinstance(value, str) or not SELECTORS[key].fullmatch(value)
                                 for key, value in selector.items())
            or type(limit) is not int or not 1 <= limit <= 200):
        raise FlowError('INVALID_CONFIGURATION', '請指定一個時間軸識別碼及 1 至 200 筆的頁面大小。')
    if version_reference is not None and (work_id is None or not isinstance(version_reference, str)
                                          or not VERSION_REFERENCE.fullmatch(version_reference)):
        raise FlowError('INVALID_CONFIGURATION', '要縮小到定稿版次，請提供設計工作與 workflow_id@version。')
    query = digest([str(workspace.root), selector, version_reference])
    first = cursor is None
    observed = datetime.now(UTC).isoformat(timespec='microseconds')
    anchor = {'query': query, 'cutoff': observed, 'watermarks': {}} if first else _decode(cursor, query)
    watermarks = anchor['watermarks']
    sources = []
    events = []
    scope = {**MISSING_SCOPE}
    if work_id is not None:
        scope['work_ids'] = [work_id]
    runtime = studio = None
    paging_held = False
    for name in ('runtime', 'studio'):
        high = watermarks.get(name)
        if high is None and not first:
            sources.append({'name': name, 'status': 'unavailable', 'code': 'TIMELINE_SOURCE_NOT_PINNED',
                            'observed_at': observed, 'freshness': 'unavailable'})
            continue
        if name == 'runtime':
            observation = workspace.runtime.read_state(partial(runtime_facts, selector=selector, watermarks=high,
                                                               version_reference=version_reference))
            runtime = observation.value
            if runtime:
                scope = runtime['scope']
                events.extend(runtime_events(runtime, observation.observed_at))
        else:
            observation = read_state(workspace.runtime.home / 'workflow_studio/studio.sqlite3',
                                     partial(studio_facts, scope=scope, watermarks=high))
            studio = observation.value
            if studio:
                events.extend(studio_events(studio, observation.observed_at))
        sources.append(_source(name, observation))
        if first:
            watermarks[name] = observation.value['watermarks'] if observation.value else None
        elif observation.code:
            paging_held = True

    files, pending, problems = _file_facts(workspace.runtime.home, scope, observed)
    sources.append({'name': 'files', 'status': 'partial' if problems else 'available',
                    'code': problems[0] if problems else None, 'observed_at': observed, 'freshness': 'live'})
    if first:
        watermarks['files'] = sorted({f"{item['source']}:{item['source_event_id']}" for item in files})
    allowed_files = set(watermarks['files'] or ())
    if not first and problems and allowed_files - {f"{item['source']}:{item['source_event_id']}" for item in files}:
        paging_held = True
    events.extend(item for item in files if f"{item['source']}:{item['source_event_id']}" in allowed_files)
    selectable = {(item['source'], item['source_event_id']): item for item in events
                  if not item['occurred_at'] or item['occurred_at'] <= anchor['cutoff']}
    tail = tuple(anchor['last']) if not first else ()
    available = sorted((item for item in selectable.values() if _position(item) > tail), key=_position)
    page = available[:limit]
    next_cursor = (base64.urlsafe_b64encode(canonical({**anchor, 'last': list(_position(page[-1]))}).encode()).decode('ascii')
                   if len(available) > limit else None)
    if paging_held:
        next_cursor = cursor
    return {
        'contract_version': '1.0', 'selector': selector, 'version_reference': version_reference,
        'scope': scope, 'observed_at': observed,
        'status': ('unknown' if not selectable else
                   'partial' if any(row['status'] != 'available' for row in sources) else 'available'),
        'events': page, 'next_cursor': next_cursor, 'paging_held': paging_held, 'sources': sources,
        'recovery_pending': _pending(runtime, studio, pending),
        'summary': {
            'execution': [{key: row[key] for key in ('execution_id', 'status', 'run_id')}
                          for row in (runtime or {}).get('queue', [])],
            'runs': [{key: row[key] for key in ('run_id', 'execution_status', 'result_status', 'delivery_status')}
                     for row in (runtime or {}).get('runs', [])],
            'installations': [{'status': item['status'], 'entity_refs': item['entity_refs']}
                              for item in files if item['source'] == 'files.installation' and item['status'] != 'intent'],
            **({'installation_timing': installation_timing(selectable.values(), work_id)} if work_id else {}),
            'quality': [{key: row[key] for key in ('id', 'result_status')}
                        for row in (runtime or {}).get('assessments', [])],
        },
    }
