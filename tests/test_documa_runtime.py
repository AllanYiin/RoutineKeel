import hashlib
import io
import urllib.error
import zipfile
from pathlib import Path

import pytest


def test_cached_asset_retries_transient_download_failure(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "tools"))
    import documa_runtime

    data = b"pinned asset"
    attempts = 0

    def urlopen(url, timeout):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return io.BytesIO(data)

    monkeypatch.setattr(documa_runtime.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(documa_runtime.time, "sleep", lambda _: None)
    cached = tmp_path / "asset"

    assert (
        documa_runtime.cached_asset(
            "https://example.invalid/asset",
            hashlib.sha256(data).hexdigest(),
            cached,
        )
        == cached
    )
    assert cached.read_bytes() == data
    assert attempts == 2
    assert not cached.with_suffix(".download").exists()


def test_arm64_wheel_checks_the_pe_machine_and_wheel_tag(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "tools"))
    import documa_runtime

    def wheel(machine, tag):
        binary = bytearray(66)
        binary[:2] = b"MZ"
        binary[60:64] = (64).to_bytes(4, "little")
        binary.extend(b"\0" * 4)
        binary[64:70] = b"PE\0\0" + machine.to_bytes(2, "little")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            version = documa_runtime.TIKTOKEN_VERSION
            archive.writestr(f"tiktoken-{version}.dist-info/WHEEL", f"Tag: cp312-cp312-{tag}\n")
            archive.writestr("tiktoken/_tiktoken.cp312-win_arm64.pyd", binary)
        return zipfile.ZipFile(buffer)

    with wheel(0xAA64, "win_arm64") as archive:
        documa_runtime.verify_tiktoken_arm64(archive)
    with wheel(0x8664, "win_arm64") as archive, pytest.raises(ValueError, match="native win_arm64"):
        documa_runtime.verify_tiktoken_arm64(archive)
    with wheel(0xAA64, "win_amd64") as archive, pytest.raises(ValueError, match="platform tag"):
        documa_runtime.verify_tiktoken_arm64(archive)
