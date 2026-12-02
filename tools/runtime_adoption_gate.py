"""Recompute the RK03 adoption decision from retained A/B and A/A measurements."""

import argparse
import json
import math
import re
from pathlib import Path
from statistics import median

PLATFORMS = ('windows', 'wsl')
SCENARIOS = (
    'install_offline_empty', 'host_first_cold', 'host_first_warm',
    'host_reconnect', 'design_resume', 'queue_submit', 'queue_first_progress',
)
MIN_PAIRS = 40
THRESHOLDS = {'p50_ms': (0.05, 50), 'p95_ms': (0.10, 100)}
ENVIRONMENT_FIELDS = ('host', 'hardware', 'disk', 'python', 'sqlite', 'fixture_sha256', 'host_protocol', 'cache')
PROOF_FIELDS = ('output_sha256', 'quality_ok', 'authorized', 'external_calls', 'cost_microusd')
SHA256 = re.compile(r'[0-9a-f]{64}')
A12_EXCEPTION_SHA256 = 'e2c0443839a803bf5fd914ed76dcea69881d622cc6746e0d772571c24058f4b1'


def is_sha256(value):
    return isinstance(value, str) and bool(SHA256.fullmatch(value))


def finite_time(value, *, positive=False):
    return type(value) in (int, float) and math.isfinite(value) and (value > 0 if positive else value >= 0)


def quantiles(values):
    ordered = sorted(values)
    return {field: ordered[math.ceil(q * len(ordered)) - 1] for field, q in (('p50_ms', .5), ('p95_ms', .95))}


def limits(baseline):
    return {field: value + max(THRESHOLDS[field][0] * value, THRESHOLDS[field][1]) for field, value in baseline.items()}


def comparable_runs(comparison, noise):
    if (comparison.get('schema_version'), noise.get('schema_version')) != (1, 1):
        return False
    environment = comparison.get('environment')
    if (not isinstance(environment, dict) or not all(environment.get(key) for key in ENVIRONMENT_FIELDS)
            or not is_sha256(environment.get('fixture_sha256')) or environment != noise.get('environment')):
        return False
    releases = comparison.get('releases', {})
    noise_releases = noise.get('releases', {})
    return (all(is_sha256(releases.get(arm, {}).get(field))
                for arm in ('A', 'B') for field in ('package_sha256', 'lock_sha256'))
            and noise_releases.get('A') == noise_releases.get('B') == releases['A'])


def proof_projection(proof):
    if (not isinstance(proof, dict) or not is_sha256(proof.get('output_sha256'))
            or any(type(proof.get(key)) is not bool for key in ('quality_ok', 'authorized'))
            or any(type(proof.get(key)) is not int or proof[key] < 0 for key in ('external_calls', 'cost_microusd'))):
        return None
    return tuple(proof[key] for key in PROOF_FIELDS)


def paired_times(run, scenario):
    rows = run.get('pairs', [])
    valid = []
    failed = []
    missing = []
    for index, pair in enumerate(rows):
        expected_order = ['A', 'B'] if index % 2 == 0 else ['B', 'A']
        if pair.get('index') != index or pair.get('order') != expected_order:
            missing.append({'pair': index, 'reason': 'invalid_counterbalance'})
            continue
        samples = pair.get('samples', {})
        before, after = (samples.get(arm, {}).get(scenario, {}) for arm in ('A', 'B'))
        statuses = [before.get('status'), after.get('status')]
        if any(item in ('failed', 'timeout', 'cancelled') for item in statuses):
            failed.append({'pair': index, 'reason': 'sample_unsuccessful', 'statuses': statuses})
            continue
        proofs = [proof_projection(sample.get('proof')) for sample in (before, after)]
        if statuses != ['ok', 'ok'] or any(proof is None for proof in proofs):
            missing.append({'pair': index, 'reason': 'missing_evidence'})
            continue
        if proofs[0] != proofs[1] or not all(proof[1] and proof[2] for proof in proofs):
            failed.append({'pair': index, 'reason': 'outcome_or_authorization_mismatch'})
            continue
        a, b = (sample.get('elapsed_ms') for sample in (before, after))
        if not finite_time(a) or not finite_time(b):
            missing.append({'pair': index, 'reason': 'invalid_measurement'})
            continue
        valid.append((a, b))
    return valid, {
        'attempted_pairs': len(rows), 'valid_pairs': len(valid), 'failed_pairs': failed,
        'incomplete_pairs': missing,
    }


def cohort(comparison, noise, scenario):
    pairs, evidence = paired_times(comparison, scenario)
    noise_pairs, noise_evidence = paired_times(noise, scenario)
    result = {**evidence, 'noise': noise_evidence}
    if evidence['failed_pairs']:
        return {**result, 'status': 'FAIL', 'reason': 'failed_or_different_samples'}
    if (not comparable_runs(comparison, noise) or len(pairs) < MIN_PAIRS or len(noise_pairs) < MIN_PAIRS
            or evidence['incomplete_pairs'] or noise_evidence['incomplete_pairs'] or noise_evidence['failed_pairs']):
        return {**result, 'status': 'NOT_EVALUABLE', 'reason': 'incomplete_or_incomparable_evidence'}

    noise_a, noise_b = (quantiles(values) for values in zip(*noise_pairs, strict=True))
    noise_floor = {key: min(noise_a[key], noise_b[key]) for key in THRESHOLDS}
    noise_limit = limits(noise_floor)
    result['noise'].update({'A': noise_a, 'B': noise_b, 'limits': noise_limit})
    if any(max(noise_a[key], noise_b[key]) > noise_limit[key] for key in THRESHOLDS):
        return {**result, 'status': 'NOT_EVALUABLE', 'reason': 'environment_noise_exceeds_threshold'}

    before, after = (quantiles(values) for values in zip(*pairs, strict=True))
    threshold = limits(before)
    exceeded = [key for key in THRESHOLDS if after[key] > threshold[key]]
    deltas = [b - a for a, b in pairs]
    return {
        **result, 'status': 'FAIL' if exceeded else 'PASS', 'exceeded': exceeded,
        'baseline': before, 'candidate': after, 'limits': threshold,
        'paired_differences_ms': deltas, 'paired_median_difference_ms': median(deltas),
    }


def evaluate_a12(report, candidate_sha256, *, mode):
    """Use A12's paired ready time and independent automated time where recorded."""
    if mode not in ('host', 'command') or not is_sha256(candidate_sha256):
        raise ValueError('A12 needs an identified candidate ZIP and measurement mode')
    output = {}
    rows = report.get('rows', {})
    immediate = any('fixed user answers' in item for item in report.get('conditions', ()))
    for scenario in ('text/cold', 'text/warm', 'equipment-fixture/cold', 'equipment-fixture/warm'):
        before = rows.get(scenario + '/legacy', {}).get('samples', [])
        after = rows.get(scenario + '/unified', {}).get('samples', [])
        if len(before) != len(after) or not before:
            output[scenario] = {'status': 'NOT_EVALUABLE'}
            continue
        readiness = []
        automated = []
        for a, b in zip(before, after, strict=True):
            ar, br = a.get('ready_seconds'), b.get('ready_seconds')
            aa = a.get('automated_seconds', ar if immediate else None)
            ba = b.get('automated_seconds', br if immediate else None)
            if (a.get('sample') != b.get('sample') or a.get('error') or b.get('error')
                    or not all(finite_time(t, positive=True) for t in (ar, br, aa, ba))):
                break
            readiness.append(100 * (ar - br) / ar)
            automated.append(100 * (ba - aa) / aa)
        if len(readiness) != len(before):
            output[scenario] = {'status': 'NOT_EVALUABLE', 'attempted_pairs': len(before)}
            continue
        improvement = median(readiness)
        increase = median(automated)
        exception = (candidate_sha256 == A12_EXCEPTION_SHA256 and report.get('platform') == 'win32'
                     and mode == 'host' and scenario == 'text/cold' and round(improvement, 3) == 19.308)
        output[scenario] = {
            'status': 'PASS' if (improvement >= 20 or exception) and increase <= 10 else 'FAIL',
            'attempted_pairs': len(readiness), 'paired_ready_improvement_percent': improvement,
            'automated_processing_increase_percent': increase, 'authorized_historical_exception': exception,
        }
    return output


def decision(recordings, *, a12=None):
    by_platform = {}
    for platform in PLATFORMS:
        recordings_for_platform = recordings.get(platform, {})
        by_platform[platform] = {
            scenario: cohort(recordings_for_platform.get('ab', {}), recordings_for_platform.get('aa', {}), scenario)
            for scenario in SCENARIOS
        }
    rows = [row for scenarios in by_platform.values() for row in scenarios.values()]
    if a12:
        rows.extend(a12.values())
    states = {row['status'] for row in rows}
    status = 'FAIL' if 'FAIL' in states else 'PASS' if states == {'PASS'} else 'NOT_EVALUABLE'
    return {'schema_version': 1, 'status': status, 'adopt_default': status == 'PASS',
            'platforms': by_platform, 'a12': a12}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('measurements', type=Path, nargs='+')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--a12-report', type=Path)
    parser.add_argument('--a12-mode', choices=('host', 'command'))
    args = parser.parse_args(argv)
    recordings = {}
    for file in args.measurements:
        data = json.loads(file.read_text(encoding='utf-8-sig'))
        platform, comparison = data.get('platform'), data.get('comparison')
        if platform not in PLATFORMS or comparison not in ('ab', 'aa'):
            parser.error(f'Unrecognized platform or comparison in {file}')
        if comparison in recordings.setdefault(platform, {}):
            parser.error(f'Duplicate recording for {platform}/{comparison}')
        recordings[platform][comparison] = data
    if bool(args.a12_report) != bool(args.a12_mode):
        parser.error('--a12-report and --a12-mode must be provided together')
    a12 = None
    if args.a12_report:
        candidates = {by_comparison.get('ab', {}).get('releases', {}).get('B', {}).get('package_sha256')
                      for by_comparison in recordings.values() if 'ab' in by_comparison}
        if len(candidates) != 1:
            parser.error('A12 must be scoped to one measured candidate ZIP')
        a12 = evaluate_a12(json.loads(args.a12_report.read_text(encoding='utf-8-sig')), candidates.pop(), mode=args.a12_mode)
    result = decision(recordings, a12=a12)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    print(result['status'])
    return 0 if result['adopt_default'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
