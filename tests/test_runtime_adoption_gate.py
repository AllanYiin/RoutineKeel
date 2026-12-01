"""Regression coverage for the published RK03 adoption thresholds."""

from copy import deepcopy
from pathlib import Path

import pytest


@pytest.fixture
def gate(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'tools'))
    import runtime_adoption_gate

    return runtime_adoption_gate


@pytest.fixture
def recordings(gate):
    proof = {'output_sha256': 'a' * 64, 'quality_ok': True, 'authorized': True,
             'external_calls': 0, 'cost_microusd': 0}
    baseline = {'package_sha256': 'b' * 64, 'lock_sha256': 'c' * 64}
    candidate = {'package_sha256': 'd' * 64, 'lock_sha256': 'e' * 64}

    def record(platform, comparison):
        return {'platform': platform, 'comparison': comparison, 'schema_version': 1,
                'environment': {'host': platform, 'hardware': 'test-machine', 'disk': 'temp-ssd',
                                'python': '3.12.11', 'sqlite': '3.45.3', 'fixture_sha256': 'f' * 64,
                                'host_protocol': 'mcp-stdio', 'cache': 'fixed'},
                'releases': {'A': baseline, 'B': candidate if comparison == 'ab' else baseline},
                'pairs': [{'index': index, 'order': ['A', 'B'] if index % 2 == 0 else ['B', 'A'],
                           'samples': {arm: {phase: {'status': 'ok', 'elapsed_ms': 20 if arm == 'A' else 30,
                                                     'proof': dict(proof)} for phase in gate.SCENARIOS}
                                       for arm in ('A', 'B')}} for index in range(40)]}

    return {platform: {comparison: record(platform, comparison) for comparison in ('ab', 'aa')}
            for platform in gate.PLATFORMS}


def test_nearest_rank_and_threshold_floors(gate, recordings):
    assert gate.quantiles(list(range(1, 41))) == {'p50_ms': 20, 'p95_ms': 38}
    report = gate.decision(recordings)
    assert report['adopt_default']
    assert report['platforms']['windows']['queue_submit']['limits'] == {'p50_ms': 70, 'p95_ms': 120}
    assert report['platforms']['wsl']['design_resume']['paired_median_difference_ms'] == 10


@pytest.mark.parametrize(('fault', 'status'), [
    ('timeout', 'FAIL'), ('different_output', 'FAIL'), ('unapproved', 'FAIL'), ('tail', 'FAIL'),
    ('missing', 'NOT_EVALUABLE'), ('sparse', 'NOT_EVALUABLE'), ('order', 'NOT_EVALUABLE'),
    ('noise', 'NOT_EVALUABLE'), ('different_disk', 'NOT_EVALUABLE'), ('same_arm_changes_package', 'NOT_EVALUABLE'),
])
def test_nonpassing_evidence_blocks_default_adoption(gate, recordings, fault, status):
    measured = recordings['windows']['ab']
    noise = recordings['windows']['aa']
    case = 'host_reconnect'
    sample = measured['pairs'][0]['samples']['B'][case]
    if fault == 'timeout':
        sample.update(status='timeout')
    elif fault == 'different_output':
        sample['proof']['output_sha256'] = '9' * 64
    elif fault == 'unapproved':
        sample['proof']['authorized'] = False
    elif fault == 'tail':
        for row in measured['pairs'][-3:]:
            row['samples']['B'][case]['elapsed_ms'] = 300
    elif fault == 'missing':
        del sample['proof']['cost_microusd']
    elif fault == 'sparse':
        measured['pairs'].pop()
    elif fault == 'order':
        measured['pairs'][0]['order'].reverse()
    elif fault == 'noise':
        for row in noise['pairs']:
            row['samples']['B'][case]['elapsed_ms'] = 170
    elif fault == 'different_disk':
        noise['environment']['disk'] = 'another-volume'
    elif fault == 'same_arm_changes_package':
        noise['releases']['B'] = deepcopy(noise['releases']['B'])
        noise['releases']['B']['package_sha256'] = '9' * 64
    report = gate.decision(recordings)
    assert report['status'] == status
    assert not report['adopt_default']
    row = report['platforms']['windows'][case]
    assert row['attempted_pairs'] == (39 if fault == 'sparse' else 40)
    if fault == 'timeout':
        assert row['valid_pairs'] == 39


def test_a12_exception_applies_to_the_approved_archive_and_mode_only(gate):
    report = {'platform': 'win32', 'conditions': ['fixed user answers'], 'rows': {
        'text/cold/legacy': {'samples': [{'sample': 0, 'ready_seconds': 100}]},
        'text/cold/unified': {'samples': [{'sample': 0, 'ready_seconds': 80.692}]},
    }}
    assert gate.evaluate_a12(report, gate.A12_EXCEPTION_SHA256, mode='host')['text/cold']['status'] == 'PASS'
    assert gate.evaluate_a12(report, '9' * 64, mode='host')['text/cold']['status'] == 'FAIL'
    assert gate.evaluate_a12(report, gate.A12_EXCEPTION_SHA256, mode='command')['text/cold']['status'] == 'FAIL'
    report['rows']['text/cold/unified']['samples'][0]['automated_seconds'] = 111
    assert gate.evaluate_a12(report, gate.A12_EXCEPTION_SHA256, mode='host')['text/cold']['status'] == 'FAIL'
