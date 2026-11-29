"""Check progress snapshots and checkpoint directory ownership."""

import hashlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from ai_flow01 import asr_state, worker


def test_legacy_progress_snapshots_on_boundaries_and_catchable_failure(tmp_path):
    path = tmp_path / "asr.progress.json"
    writes = []
    regions = []

    def save(target, payload):
        assert target == path
        assert payload["total"] == 12
        writes.append([item["region_id"] for item in payload["regions"]])

    with pytest.raises(RuntimeError, match="interrupt"):
        with asr_state.legacy_progress(save, path) as update:
            for number in range(7):
                regions.append({"region_id": number, "status": "executed"})
                update(regions, 12)
            raise RuntimeError("interrupt")
    assert writes == [list(range(length)) for length in (1, 2, 4, 7)]


def test_compatible_worker_aliases_require_the_reviewed_candidate_source(tmp_path):
    source = Path(worker.__file__)
    path = tmp_path / source.name
    shutil.copyfile(source, path)
    shutil.copyfile(source.with_name("recovery_compat.json"), path.with_name("recovery_compat.json"))
    primary, *_ = asr_state.checkpoint_workers(path)
    assert primary != hashlib.sha256(path.read_bytes()).hexdigest()
    with path.open("ab") as output:
        output.write(b"\nrecognition_revision = 2\n")
    assert asr_state.checkpoint_workers(path) == (hashlib.sha256(path.read_bytes()).hexdigest(),)


_LOCK_PROBE = """
import sys
import time
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from ai_flow01 import worker

root, tag = Path(sys.argv[2]), sys.argv[3]
def transcribe(*args):
    (root / (tag + '-entered')).write_text('yes')
    if tag == 'owner':
        time.sleep(30)

worker._transcribe_regions = transcribe
(root / (tag + '-ready')).write_text('yes')
worker.transcribe({'output': str(root / (tag + '.json')), 'checkpoints': str(root / 'shared')})
"""


def _await_marker(path):
    deadline = time.monotonic() + 10
    while not path.is_file() and time.monotonic() < deadline:
        time.sleep(0.025)
    assert path.is_file()


def test_checkpoint_directory_waiter_recovers_after_owner_is_terminated(tmp_path):
    source_root = Path(worker.__file__).parents[1]
    command = [sys.executable, "-I", "-B", "-c", _LOCK_PROBE, str(source_root), str(tmp_path)]
    owner = subprocess.Popen([*command, "owner"])
    waiter = None
    try:
        _await_marker(tmp_path / "owner-entered")
        waiter = subprocess.Popen([*command, "waiter"])
        _await_marker(tmp_path / "waiter-ready")
        with pytest.raises(subprocess.TimeoutExpired):
            waiter.wait(timeout=0.15)
        assert not (tmp_path / "waiter-entered").exists()
        owner.terminate()
        owner.wait(timeout=10)
        assert waiter.wait(timeout=10) == 0
        assert (tmp_path / "waiter-entered").is_file()
    finally:
        for child in (owner, waiter):
            if child and child.poll() is None:
                child.terminate()
                child.wait(timeout=10)
