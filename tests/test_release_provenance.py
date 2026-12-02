"""Check the policy around GitHub CLI verification, using an isolated verifier stub."""

import hashlib
import importlib
import json
from pathlib import Path
from subprocess import CompletedProcess

import pytest
from package_paths import ROOT

COMMIT = '1' * 40


@pytest.fixture
def provenance(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / 'tools'))
    module = importlib.import_module('verify_release_provenance')
    artifact = tmp_path / 'workflow.zip'
    artifact.write_bytes(b'test release bytes')
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    (tmp_path / 'SHA256SUMS').write_text(f'{digest}  {artifact.name}\n', encoding='utf-8')
    (tmp_path / 'versions.json').write_text('[]', encoding='utf-8')
    monkeypatch.setattr(module.shutil, 'which', lambda command: '/fixture/gh')
    monkeypatch.setattr(module, 'verify_release_manifest',
                        lambda directory, *, expected_channel, allow_provenance: None)
    return module


@pytest.mark.parametrize(('scenario', 'status'), [
    ('valid', 'verified'), ('wrong_signer', 'SIGNER_MISMATCH'), ('wrong_commit', 'COMMIT_MISMATCH'),
    ('missing', 'ATTESTATION_MISSING'), ('wrong_digest', 'DIGEST_MISMATCH'),
    ('invalid_verification', 'ATTESTATION_INVALID'),
])
def test_release_verification_does_not_promote_failed_or_relaxed_checks(provenance, tmp_path, monkeypatch,
                                                               scenario, status):
    calls = []

    def verify(args, **_kwargs):
        calls.append(args)
        assert args[args.index('--repo') + 1] == provenance.REPOSITORY
        assert '--deny-self-hosted-runners' in args
        path = Path(args[3])
        if scenario == 'missing':
            return CompletedProcess(args, 1, '', 'no attestations found')
        if scenario == 'wrong_signer' and '--signer-workflow' in args:
            return CompletedProcess(args, 1, '', 'verification failed')
        if scenario == 'wrong_commit' and '--source-digest' in args:
            return CompletedProcess(args, 1, '', 'verification failed')
        if scenario == 'invalid_verification':
            return CompletedProcess(args, 0, '[] incomplete', '')
        observed = hashlib.sha256(path.read_bytes()).hexdigest()
        if scenario == 'wrong_digest':
            observed = '0' * 64
        proof = [{'verificationResult': {'statement': {'subject': [{'digest': {'sha256': observed}}]}}}]
        return CompletedProcess(args, 0, json.dumps(proof), '')

    monkeypatch.setattr(provenance.subprocess, 'run', verify)
    result = provenance.verify_provenance(tmp_path, commit=COMMIT)
    assert result['ok'] == (scenario == 'valid')
    assert set(result['assets']) == {'workflow.zip', 'SHA256SUMS', 'versions.json'}
    assert {entry['status'] for entry in result['assets'].values()} == {status}
    first = calls[0]
    assert first[first.index('--source-digest') + 1] == first[first.index('--signer-digest') + 1] == COMMIT
    assert first[first.index('--signer-workflow') + 1] == provenance.WORKFLOW


def test_offline_missing_proof_and_historical_release_have_separate_status(provenance, tmp_path, monkeypatch):
    def no_verifier(*args, **kwargs):
        pytest.fail('This policy should not run a verifier')

    monkeypatch.setattr(provenance.subprocess, 'run', no_verifier)
    offline = provenance.verify_provenance(tmp_path, commit=COMMIT, offline=True)
    assert not offline['ok'] and offline['assets']['workflow.zip']['status'] == 'ATTESTATION_MISSING'
    bundle = tmp_path / 'bundle.json'
    bundle.write_text('{}', encoding='utf-8')
    root_missing = provenance.verify_provenance(tmp_path, commit=COMMIT, offline=True, bundle=bundle)
    assert not root_missing['ok'] and root_missing['assets']['workflow.zip']['status'] == 'TRUST_ROOT_UNAVAILABLE'
    historical = provenance.verify_provenance(tmp_path, historical=True)
    assert historical['ok'] and historical['status'] == 'provenance_unavailable'
    (tmp_path / 'workflow.zip').write_bytes(b'changed')
    corrupted = provenance.verify_provenance(tmp_path, historical=True)
    assert not corrupted['ok'] and corrupted['assets']['workflow.zip']['status'] == 'DIGEST_MISMATCH'
