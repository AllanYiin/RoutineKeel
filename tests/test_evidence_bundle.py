"""Portable evidence is minimal, stable, and verified with explicit local inputs."""

import asyncio
import gc
import hashlib
import json
import sqlite3
import subprocess
import zipfile
from contextlib import closing

import pytest
from flow_base.core.lifecycle import RunStore
from flow_base.core.service import WorkflowService
from flow_base.observability import evidence_bundle
from flow_base.runtime import FlowError, atomic_json, digest
from flow_base.storage.delivery import write_version_manifest
from test_readonly_state import file_evidence
from test_workspace import cli


@pytest.fixture
def complete_run(tmp_path):
    service = WorkflowService(tmp_path)
    runtime = service.workspace.runtime
    work = tmp_path / 'private-named-output'
    work.mkdir()
    flow = runtime.register_flow('sample', '1.0.0', '1' * 64, 'Private workspace description')
    run_id = runtime.start_run(flow, tmp_path / 'private-input-path', work, spec_hash='2' * 64)
    store = RunStore(runtime)
    store.transition(run_id, 'created', 'queued')
    store.claim(run_id, token='test', pid=123, started_at=1.0)
    for before, after in [('preparing', 'running'), ('running', 'publishing')]:
        store.transition(run_id, before, after)
    external = work / 'personally-named-artifact.txt'
    external.write_text('PRIVATE_ARTIFACT_BODY', encoding='utf-8')
    atomic_json(work / 'report.json', {
        'run_id': run_id, 'runtime': '0.4.6', 'output': str(work),
        'snapshot': {'run_id': run_id, 'task': 'sample', 'task_version': '1.0.0', 'task_hash': '1' * 64,
                     'package_sha256': '3' * 64, 'input_hash': '4' * 64,
                     'workflow': {'prompt': 'PRIVATE_CONVERSATION'},
                     'prepared': {'python': '3.12.11', 'model': 'test-model', 'model_revision': '1',
                                  'credentials': 'PRIVATE_API_KEY', 'python_executable': str(work)}},
    })
    store.record_delivery(run_id, write_version_manifest(work, run_id))
    store.transition(run_id, 'publishing', 'succeeded', result_status='accepted', delivery_status='published')
    gc.collect()  # Finalize fixture-only SQLite handles before capturing file evidence.
    return service, run_id, external


def test_preview_and_json_export_preserve_run_and_share_only_minimum(tmp_path, complete_run):
    service, run_id, artifact = complete_run
    before = file_evidence(tmp_path)
    review = service.evidence_bundle('preview', run_id=run_id, destination='evidence.json')
    assert file_evidence(tmp_path) == before
    assert review == service.evidence_bundle('preview', run_id=run_id, destination='evidence.json')
    data = review['content']
    assert data['run_evidence_status'] == 'complete' and data['missing'] == []
    assert data['workflow']['package_sha256'] == '3' * 64
    assert data['capabilities'] == {'tools': {'runtime': '0.4.6', 'python': '3.12.11'}, 'models': {'test-model': '1'}}
    assert data['receipts'][0]['stage'] == 'run.reserve'
    target = tmp_path / 'evidence.json'
    assert not target.exists()
    with pytest.raises(FlowError, match='先預覽'):
        service.evidence_bundle('export', run_id=run_id, destination=target, scope_sha256='0' * 64)
    assert file_evidence(tmp_path) == before
    exported = service.evidence_bundle('export', run_id=run_id, destination=target,
                                       scope_sha256=review['scope_sha256'])
    assert exported['content_sha256'] == review['content_sha256']
    raw = target.read_text(encoding='utf-8')
    assert all(key not in raw for key in ('PRIVATE_', 'private-input-path', 'personally-named-artifact'))
    assert json.loads(raw)['approval']['scope_sha256'] == review['scope_sha256']
    assert {key: value for key, value in file_evidence(tmp_path).items() if key != 'evidence.json'} == before
    receipt = service.evidence_bundle('verify', bundle=target.name, expected_sha256=review['content_sha256'])
    artifact_id, = receipt['artifacts']
    assert receipt['artifacts'][artifact_id] == 'missing_file' and receipt['provenance'] == 'missing_proof'
    verified = service.evidence_bundle('verify', bundle=target.name, artifacts={artifact_id: artifact})
    assert verified['artifacts'][artifact_id] == 'digest_match'
    artifact.write_text('updated bytes', encoding='utf-8')
    assert service.evidence_bundle('verify', bundle=target.name, artifacts={artifact_id: artifact})['artifacts'][
        artifact_id] == 'digest_mismatch'
    tampered = json.loads(raw)
    tampered['content']['execution']['status'] = 'failed'
    target.write_text(json.dumps(tampered), encoding='utf-8')
    with pytest.raises(FlowError, match='指紋不符'):
        service.evidence_bundle('verify', bundle=target.name)


def test_legacy_and_withheld_fields_stay_explicit(tmp_path):
    service = WorkflowService(tmp_path)
    runtime = service.workspace.runtime
    runtime.home.mkdir()
    run_id = 'run_legacy_fixture'
    with closing(sqlite3.connect(runtime.home / 'state.sqlite3')) as database, database:
        database.execute('CREATE TABLE flows(flow_id TEXT, task_id TEXT)')
        database.execute('CREATE TABLE runs(run_id TEXT, flow_id TEXT, status TEXT)')
        database.execute('INSERT INTO flows VALUES(?,?)', ('legacy_flow', 'legacy_fixture'))
        database.execute('INSERT INTO runs VALUES(?,?,?)', (run_id, 'legacy_flow', 'complete'))
    before = file_evidence(tmp_path)
    review = service.evidence_bundle('preview', run_id=run_id, omit=['identifiers', 'inputs'], destination='legacy.json')
    assert review['content']['run_evidence_status'] == 'partial'
    assert review['content']['identifiers'] == review['content']['inputs'] == {'status': 'withheld'}
    assert run_id not in json.dumps(review['content'])
    assert 'delivery_evidence_missing' in review['content']['missing']
    assert 'identifiers' not in review['share_fields']
    assert review['content']['execution']['status'] == 'succeeded'
    assert file_evidence(tmp_path) == before


def test_cancel_and_output_permission_do_not_modify_existing_files(tmp_path, complete_run, monkeypatch):
    service, run_id, _ = complete_run
    destination = tmp_path / 'evidence.json'
    destination.write_text('keep previous artifact', encoding='utf-8')
    other_staging = tmp_path / '.rk-evidence-observer'
    other_staging.write_text('leave another operation intact', encoding='utf-8')
    review = service.evidence_bundle('preview', run_id=run_id, destination=destination)
    before = file_evidence(tmp_path)
    assert service.evidence_bundle('cancel', scope_sha256=review['scope_sha256'])['status'] == 'cancelled'
    with pytest.raises(FlowError) as forbidden:
        service.evidence_bundle('preview', run_id=run_id, destination=tmp_path.parent / 'out.json')
    assert forbidden.value.code == 'PERMISSION_DENIED'
    with pytest.raises(FlowError) as exists:
        service.evidence_bundle('export', run_id=run_id, destination=destination, scope_sha256=review['scope_sha256'])
    assert exists.value.code == 'OUTPUT_EXISTS'
    assert file_evidence(tmp_path) == before
    interrupted = service.evidence_bundle('preview', run_id=run_id, destination='interrupted.json')

    def stop(_descriptor):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(evidence_bundle.os, 'fsync', stop)
        with pytest.raises(KeyboardInterrupt):
            service.evidence_bundle('export', run_id=run_id, destination='interrupted.json',
                                    scope_sha256=interrupted['scope_sha256'])
    assert file_evidence(tmp_path) == before


def test_zip_proof_distinguishes_missing_digest_and_independent_verifier(tmp_path, complete_run, monkeypatch):
    service, run_id, _ = complete_run
    selected = tmp_path / 'release.zip'
    selected.write_bytes(b'synthetic release bytes')
    bundled = tmp_path / 'signature.jsonl'
    bundled.write_text('{"mediaType":"application/vnd.dev.sigstore.bundle.v0.3+json"}', encoding='utf-8')
    root = tmp_path / 'independent-root.json'
    root.write_text('{}', encoding='utf-8')
    checksum = hashlib.sha256(selected.read_bytes()).hexdigest()
    proof = {'bundle': bundled.name, 'commit': 'a' * 40, 'asset_sha256': checksum}
    preview = service.evidence_bundle('preview', run_id=run_id, format='zip', destination='evidence.zip', proof=proof)
    assert preview['includes_signed_proof']
    assert preview['content']['provenance']['status'] == 'verification_required'
    service.evidence_bundle('export', run_id=run_id, format='zip', destination='evidence.zip', proof=proof,
                            scope_sha256=preview['scope_sha256'])
    output = tmp_path / 'evidence.zip'
    with zipfile.ZipFile(output) as archive:
        assert set(archive.namelist()) == {'evidence.json', 'provenance.jsonl'}
    assert service.evidence_bundle('verify', bundle=output.name)['provenance'] == 'missing_release_asset'
    assert service.evidence_bundle('verify', bundle=output.name, release_asset=selected.name)['provenance'] == 'missing_trusted_root'
    monkeypatch.setattr(evidence_bundle.shutil, 'which', lambda name: None)
    kwargs = {'bundle': output.name, 'release_asset': selected.name, 'trusted_root': root.name}
    assert service.evidence_bundle('verify', **kwargs)['provenance'] == 'verifier_unavailable'
    monkeypatch.setattr(evidence_bundle.shutil, 'which', lambda name: 'fixture-gh')

    def fake_verifier(command, **options):
        assert {'--bundle', '--custom-trusted-root', '--signer-workflow', '--source-digest', '--signer-digest'} <= set(command)
        statement = {'verificationResult': {'statement': {'subject': [{'digest': {'sha256': checksum}}]}}}
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps([statement]).encode())

    monkeypatch.setattr(evidence_bundle.subprocess, 'run', fake_verifier)
    assert service.evidence_bundle('verify', **kwargs)['provenance'] == 'verified'
    selected.write_bytes(b'changed synthetic asset')
    assert service.evidence_bundle('verify', **kwargs)['provenance'] == 'release_asset_digest_mismatch'


def test_actual_cli_uses_the_same_scope_and_content(tmp_path, complete_run):
    service, run_id, _ = complete_run
    local = cli(tmp_path, 'evidence-bundle', 'preview', '--run-id', run_id, '--output', 'portable.json')['result']
    assert local == service.evidence_bundle('preview', run_id=run_id, destination='portable.json')
    cli(tmp_path, 'evidence-bundle', 'export', '--run-id', run_id, '--output', 'portable.json',
        '--scope-sha256', local['scope_sha256'])
    offline = cli(tmp_path, 'evidence-bundle', 'verify', '--bundle', 'portable.json')['result']
    assert offline['content_sha256'] == digest(local['content'])


def test_mcp_produces_same_preview_and_offline_verification(tmp_path, complete_run):
    from test_mcp_stdio import call, client_for

    service, run_id, _ = complete_run
    expected = service.evidence_bundle('preview', run_id=run_id, destination='share.json')

    async def exchange(before):
        async with client_for(tmp_path) as client:
            review = await call(client, 'evidence_bundle', operation='preview', run_id=run_id, destination='share.json')
            assert review['result'] == expected and file_evidence(tmp_path) == before
            saved = await call(client, 'evidence_bundle', operation='export', run_id=run_id, destination='share.json',
                               scope_sha256=expected['scope_sha256'])
            assert saved['ok']
            result = await call(client, 'evidence_bundle', operation='verify', bundle='share.json')
            assert result['result'] == service.evidence_bundle('verify', bundle='share.json')

    with closing(service.workspace.runtime.connect()) as live:
        live.execute('BEGIN')
        live.execute('SELECT count(*) FROM run_executions').fetchone()
        asyncio.run(exchange(file_evidence(tmp_path)))
