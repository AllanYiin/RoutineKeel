"""Generate synthetic workflows for runtime tests without using product assets."""

import base64
import hashlib
import json
import zipfile

from flow_base.runtime import sha256

ADAPTER = """
from flow_base.contracts import Step, Workflow
from flow_base.engine import Adapter as BaseAdapter, merge
from flow_base.runtime import FlowError, atomic_copy


def copy_file(ctx, step, dependencies, target):
    atomic_copy(ctx.source, target)
    return target


class Adapter(BaseAdapter):
    handlers = {"file.copy": copy_file}
    device_independent_handlers = frozenset(handlers)

    def configuration(self, overrides):
        workflow = Workflow(id="file-copy", steps=[Step(id="copy", handler="file.copy")])
        return Workflow.model_validate(merge(workflow.model_dump(), overrides))

    def demo(self, runtime, output):
        output.mkdir(parents=True, exist_ok=True)
        (output / "result.txt").write_text("synthetic demonstration", encoding="utf-8")
        return {"status": "complete"}

    def invoke_action(self, runtime, name, parameters):
        if name == "fixture-recover":
            raise FlowError("RECOVERY_SELECTION", "Select a synthetic run.")
        return {"status": "complete"}
"""


def write_task(folder, *, media=False):
    module = "fixture_media" if media else "fixture_copy"
    version = "0.1.0"
    wheel_name = f"{module}-{version}-py3-none-any.whl"
    folder.mkdir(parents=True)
    wheel = folder / wheel_name
    metadata = f"{module}-{version}.dist-info"
    files = {
        f"{module}/__init__.py": b"",
        f"{module}/adapter.py": ADAPTER.encode(),
        f"{metadata}/METADATA": (
            f"Metadata-Version: 2.1\nName: {module}\nVersion: {version}\n"
        ).encode(),
        f"{metadata}/WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    record = f"{metadata}/RECORD"
    with zipfile.ZipFile(wheel, "w") as archive:
        rows = []
        for name, data in files.items():
            archive.writestr(name, data)
            digest = (
                base64.urlsafe_b64encode(hashlib.sha256(data).digest())
                .rstrip(b"=")
                .decode()
            )
            rows.append(f"{name},sha256={digest},{len(data)}\n")
        archive.writestr(record, "".join(rows) + f"{record},,\n")

    manifest = {
        "id": module,
        "module": module,
        "version": version,
        "title": "影音路由測具" if media else "檔案處理測具",
        "description": "Synthetic runtime test data",
        "package": wheel_name,
        "sha256": sha256(wheel),
        "keywords": ["字幕", "transcribe"] if media else ["複製", "copy"],
        "input_extensions": [".mp4"]
        if media
        else [
            ".txt",
            ".json",
            ".csv",
            ".md",
            ".pdf",
            ".mp4",
            ".png",
        ],
        "output_layout": "categorized-v1",
    }
    if media:
        manifest.update(
            llm_policy="forbidden",
            actions=["fixture-recover", "fixture-inspect"],
            recovery_action="fixture-recover",
            parameter_paths=["options.language"],
            rules=[{"phrases": ["英文"], "set": {"options.language": "en"}}],
        )
    (folder / "flow.json").write_text(json.dumps(manifest), encoding="utf-8")
