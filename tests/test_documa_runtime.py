import hashlib
import io
import urllib.error
from pathlib import Path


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
