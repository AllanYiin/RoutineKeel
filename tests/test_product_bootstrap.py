import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from routinekeel_contracts.runtime_environment import python_in, workspace_environment

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def product_bootstrap(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    import product_bootstrap

    return product_bootstrap


def test_release_check_distinguishes_a_managed_venv_from_its_base_python(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    from verify_product_release import ACTIVE, verify_shared_environment

    generation = "0123456789abcdef"
    root = tmp_path.resolve()
    environment = root / ACTIVE.parent / "venvs" / generation / ".venv"
    executable = python_in(environment)
    executable.parent.mkdir(parents=True)
    base_python = root / "base-python"
    base_python.touch()
    if os.name == "nt":
        executable.touch()
    else:
        executable.symlink_to(base_python)

    receipt = {"ready": True, "python": str(executable), "generation": generation, "fingerprint": {"python": "3.12"}}
    assert verify_shared_environment(root, receipt, receipt.copy()) == executable
    with pytest.raises(RuntimeError, match="did not reuse"):
        verify_shared_environment(root, receipt, receipt | {"generation": "fedcba9876543210"})
    outside = receipt | {"python": str(base_python)}
    with pytest.raises(RuntimeError, match="managed product environment"):
        verify_shared_environment(root, outside, outside.copy())


def test_activation_reuses_the_valid_environment_and_preserves_it_on_failed_preparation(
    product_bootstrap, tmp_path, monkeypatch,
):
    commands = []
    fail_probe = False

    def run(arguments, **kwargs):
        commands.append(arguments)
        if "venv" in arguments:
            interpreter = python_in(Path(arguments[-1]))
            interpreter.parent.mkdir(parents=True)
            interpreter.touch()
        if "flow_base.product_probe" in arguments and fail_probe:
            raise subprocess.CalledProcessError(1, arguments)
        return subprocess.CompletedProcess(arguments, 0)

    monkeypatch.setattr(product_bootstrap, "subprocess", SimpleNamespace(run=run, PIPE=subprocess.PIPE))
    monkeypatch.setattr(product_bootstrap, "matches_environment", lambda python, versions: python.is_file())
    manifest = {"components": {"flow-base": "1", "workflow-studio": "1"},
                "version": "1", "requirements": "product/locks/runtime.txt", "wheels": ["product.whl"],
                "runtime_targets": [product_bootstrap.runtime_target()],
                "documa": {"version": "0.9.0", "platform_wheels": {}}}
    (tmp_path / "product").mkdir()
    (tmp_path / product_bootstrap.MANIFEST).touch()
    (tmp_path / ".venv").mkdir()

    executable, receipt = product_bootstrap.prepare(tmp_path, "uv", manifest, "original", offline=True)
    assert receipt["ready"]
    assert python_in(workspace_environment(tmp_path)) == executable


    assert all("--offline" in args for args in commands if args[0] == "uv")
    assert any("--require-hashes" in args for args in commands)
    steps = len(commands)
    assert product_bootstrap.prepare(tmp_path, "uv", manifest, "original", offline=True) == (executable, receipt)
    assert len(commands) == steps

    fail_probe = True
    with pytest.raises(subprocess.CalledProcessError):
        product_bootstrap.prepare(tmp_path, "uv", manifest, "candidate", offline=True)
    active = tmp_path / product_bootstrap.STATE / "active.json"
    assert json.loads(active.read_text(encoding="utf-8")) == receipt
    assert python_in(workspace_environment(tmp_path)) == executable


def test_offline_cache_failure_reports_missing_dependency_without_activation(
    product_bootstrap, tmp_path, monkeypatch, capsys,
):
    manifest = {"components": {"flow-base": "1", "workflow-studio": "1"},
                "version": "1", "requirements": "product/locks/runtime.txt", "wheels": ["product.whl"],
                "runtime_targets": [product_bootstrap.runtime_target()],
                "documa": {"version": "0.9.0", "platform_wheels": {}}}
    monkeypatch.setattr(product_bootstrap, "__file__", str(tmp_path / "product/bootstrap.py"))
    monkeypatch.setattr(product_bootstrap, "bundle", lambda root: (manifest, "candidate"))
    monkeypatch.setattr(sys, "argv", ["product-bootstrap.py", "--uv", "uv", "--", "--prepare-only", "--offline"])
    diagnostic = "Because annotated-types was not found in the cache and you require annotated-types==0.8.0"

    def run(arguments, **kwargs):
        if "--require-hashes" in arguments:
            assert "--offline" in arguments
            return subprocess.CompletedProcess(arguments, 1, stderr=diagnostic)
        assert "venv" in arguments
        return subprocess.CompletedProcess(arguments, 0)

    monkeypatch.setattr(product_bootstrap, "subprocess", SimpleNamespace(run=run, PIPE=subprocess.PIPE))
    assert product_bootstrap.main() == 1
    captured = capsys.readouterr()
    report = json.loads(captured.out)
    assert report["ok"] is False
    assert report["error"]["code"] == "PRODUCT_OFFLINE_DEPENDENCIES_UNAVAILABLE"
    assert report["error"]["missing_dependencies"] == ["annotated-types"]
    assert report["error"]["next_action"]
    assert diagnostic in captured.err
    assert not (tmp_path / product_bootstrap.STATE / "active.json").exists()
