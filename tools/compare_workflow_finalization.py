"""Interleave the same workflow benchmark in two independently installed source trees."""

import argparse
import json
import os
import statistics
import subprocess
import sys
from contextlib import ExitStack, suppress
from math import ceil
from pathlib import Path
from tempfile import mkdtemp

from benchmark_workflow_finalization import _source, _unified
from flow_base.runtime import atomic_json

PROFILES = ('text', 'equipment-fixture')
TEMPERATURES = ('cold', 'warm')
MEASURES = {'first_draft_seconds': 20, 'redraft_seconds': 25, 'qualification_and_install_seconds': 20,
            'ready_seconds': None, 'run_seconds': 15}


def worker(root, trial_root):
    sys.path.insert(0, str(root / 'tests'))
    from conftest import workflow_design_review
    from flow_base.core.service import WorkflowService
    from flow_base.studio import StudioBridge, studio_request
    from test_graph_builder import data_graph

    with ExitStack() as lifetime:
        warm_bridges = {}
        for line in sys.stdin:
            request = json.loads(line)
            profile, temperature, index = (request[key] for key in ('profile', 'temperature', 'index'))
            trial = trial_root / profile / temperature
            try:
                with ExitStack() as sample:
                    if temperature == 'warm':
                        bridge = warm_bridges.get(profile)
                        if bridge is None:
                            trial.mkdir(parents=True)
                            bridge = warm_bridges[profile] = StudioBridge(trial)
                            lifetime.callback(bridge.close)
                            with bridge.activate():
                                item = studio_request(trial, 'create', {'name': '預熱', 'task': '預熱'})
                                studio_request(trial, 'get', {'project_id': item['project_id']})
                            WorkflowService(trial).workspace.initialize()
                    else:
                        trial /= str(index)
                        trial.mkdir(parents=True)
                        bridge = StudioBridge(trial)
                        sample.callback(bridge.close)
                    sample.enter_context(bridge.activate())
                    graph = _source(profile, f'benchmark_{index}', data_graph)
                    review = workflow_design_review.__wrapped__(trial)
                    result = _unified(trial, graph, studio_request, review, WorkflowService(trial), 90, measure_redraft=True)
            except Exception as error:  # noqa: BLE001 -- incomplete pairs remain durable evidence
                result = {'error': str(error)}
            print(json.dumps(result, ensure_ascii=False), flush=True)


def _percentile95(values):
    return sorted(values)[ceil(len(values) * 0.95) - 1]


def _close_input(stream):
    with suppress(BrokenPipeError):
        stream.close()


def _summarize(pairs, noise):
    valid = [row for row in pairs if all('error' not in row[key] for key in ('baseline', 'candidate'))]
    summary = {'valid_pairs': len(valid), 'attempted_pairs': len(pairs), 'measures': {}}
    equivalent = bool(valid) and all(
        all(row['baseline'][key] == row['candidate'][key] for key in ('cases', 'design_confirmations', 'handoff_exports', 'handoff_imports'))
        for row in valid
    )
    summary['same_observed_case_and_approval_counts'] = equivalent
    for key, target in MEASURES.items():
        if not valid:
            continue
        left = [row['baseline'][key] for row in valid]
        right = [row['candidate'][key] for row in valid]
        left95, right95 = _percentile95(left), _percentile95(right)
        gain = 100 * (1 - statistics.median(right) / statistics.median(left)) if statistics.median(left) else None
        calibration = noise.get('dimensions', {}).get(key, {})
        noise_ok = calibration.get('status') == 'PASS'
        p95_ok = right95 <= left95 + max(0.020, left95 * 0.05)
        status = ('UNDETERMINED' if len(valid) < 40 or not noise_ok else
                  'PASS' if equivalent and p95_ok and (target is None or gain is not None and gain >= target) else 'FAIL')
        summary['measures'][key] = {'baseline_p50': statistics.median(left), 'candidate_p50': statistics.median(right),
                                    'baseline_p95': left95, 'candidate_p95': right95, 'p50_gain_pct': gain,
                                    'target_gain_pct': target, 'noise_gate': calibration.get('status'),
                                    'p95_guard_passed': p95_ok, 'status': status}
    return summary


def compare(args):
    base_root, base_python, base_studio = map(Path, args.baseline)
    candidate_root, candidate_python, candidate_studio = map(Path, args.candidate)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    evidence = Path(mkdtemp(prefix='rk-cross-design-', dir=args.trial_root)).resolve()
    calibration = json.loads(args.aa.read_bytes())['comparison']
    report = {'platform': sys.platform, 'requested_pairs_per_lane': args.samples,
              'adopt_default': False, 'adoption_scope': 'paired design fixtures and separately recorded quality gates',
              'lanes': {}, 'trial_root': str(evidence)}
    with ExitStack() as lifetime:
        children = {}
        for key, (root, python, studio) in {'baseline': (base_root, base_python, base_studio),
                                             'candidate': (candidate_root, candidate_python, candidate_studio)}.items():
            logfile = lifetime.enter_context((args.output.parent / f'{args.output.stem}-{key}.log').open('w', encoding='utf-8'))
            command = [str(python.absolute()), '-X', 'utf8', str(Path(__file__).resolve()), 'worker', str(root.resolve()),
                       str(evidence / key)]
            env = {**os.environ, 'ROUTINEKEEL_STUDIO_PYTHON': str(studio.absolute())}
            process = subprocess.Popen(command, cwd=root.resolve(), text=True, encoding='utf-8', env=env,
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=logfile)
            children[key] = lifetime.enter_context(process)
            lifetime.callback(_close_input, process.stdin)
        with args.output.with_suffix('.jsonl').open('w', encoding='utf-8') as progress:
            for profile in PROFILES:
                for temperature in TEMPERATURES:
                    lane = f'{profile}/{temperature}'
                    pairs = []
                    for index in range(args.samples):
                        prompt = {'profile': profile, 'temperature': temperature, 'index': index}
                        order = tuple(children) if index % 2 == 0 else tuple(reversed(children))
                        pair = {**prompt, 'order': order}
                        for key in order:
                            child = children[key]
                            try:
                                child.stdin.write(json.dumps(prompt) + '\n')
                                child.stdin.flush()
                                reply = child.stdout.readline()
                                pair[key] = json.loads(reply) if reply else {'error': 'Benchmark worker returned no receipt.'}
                            except (OSError, ValueError) as error:
                                pair[key] = {'error': str(error), 'worker_exit_code': child.poll()}
                        pairs.append(pair)
                        progress.write(json.dumps(pair, ensure_ascii=False) + '\n')
                        progress.flush()
                        report['lanes'][lane] = _summarize(pairs, calibration.get(lane, {}))
                        atomic_json(args.output, report)
    return int(any(value['valid_pairs'] != args.samples for value in report['lanes'].values()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    operations = parser.add_subparsers(dest='action', required=True)
    child = operations.add_parser('worker')
    child.add_argument('root', type=Path)
    child.add_argument('trial_root', type=Path)
    paired = operations.add_parser('compare')
    paired.add_argument('--baseline', nargs=3, required=True, metavar=('ROOT', 'PYTHON', 'STUDIO'))
    paired.add_argument('--candidate', nargs=3, required=True, metavar=('ROOT', 'PYTHON', 'STUDIO'))
    paired.add_argument('--aa', type=Path, required=True)
    paired.add_argument('--output', type=Path, required=True)
    paired.add_argument('--trial-root', type=Path, required=True)
    paired.add_argument('--samples', type=int, default=40)
    options = parser.parse_args()
    if options.action == 'worker':
        worker(options.root, options.trial_root)
    elif options.samples < 1:
        parser.error('--samples must be positive')
    else:
        sys.exit(compare(options))
