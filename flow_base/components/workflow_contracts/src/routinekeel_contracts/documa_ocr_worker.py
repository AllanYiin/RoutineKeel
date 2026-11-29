"""Run the supported Documa page OCR API in Documa's own Python environment."""

import hashlib
import json
import sys
from importlib.metadata import distribution
from importlib.util import find_spec
from pathlib import Path


def installation_fingerprint(executable, expected_version):
    installed = distribution("documa")
    if installed.version != expected_version or installed.version != "0.9.0":
        raise ValueError("Unsupported Documa version for page OCR")
    launcher = Path(executable).resolve(strict=True)
    if not any(installed.locate_file(entry).resolve() == launcher for entry in installed.files or ()
               if entry.name == launcher.name):
        raise ValueError("Documa launcher belongs to a different Python installation")
    package = find_spec("documa")
    if not package or not package.origin or Path(package.origin).resolve() != installed.locate_file(
        "documa/__init__.py",
    ).resolve():
        raise ValueError("Documa import does not belong to the launcher installation")
    return hashlib.sha256(json.dumps([
        installed.version,
        sys.version_info[:3],
        distribution("rapidocr-onnxruntime").version,
        distribution("pymupdf").version,
        [hashlib.sha256(installed.locate_file(f"documa/pipeline/{name}.py").read_bytes()).hexdigest()
         for name in ("ocr", "runner", "block_tree", "chunking")],
    ]).encode("utf-8")).hexdigest()


def recognize(source, native_ir, output, page_numbers):
    from documa.core.ir import to_plain_data
    from documa.interfaces.tools import load_document
    from documa.pipeline.base import PipelineContext
    from documa.pipeline.ocr import OcrStage
    from documa.pipeline.runner import run_default_pipeline

    document = load_document(native_ir)
    if not Path(source).is_absolute() or Path(document.source_name) != Path(source):
        raise ValueError("The native IR belongs to a different PDF")
    original_pages = document.pages
    selected = [page for page in original_pages if page.page_number in page_numbers]
    if not selected or len(selected) != len(page_numbers):
        raise ValueError("The selected pages do not match the native IR")

    document.pages = selected
    result = OcrStage().run(document, PipelineContext(settings={"ocr": True, "source_path": source}))
    document.pages = original_pages
    pages = result.report.get("pages", ())
    read_pages = {row["page"] for row in pages if row["mode"] == "full-page" and row["blocks_created"] > 0}
    if read_pages == page_numbers and not any(page.metadata.get("ocr_low_confidence") for page in selected):
        document = run_default_pipeline(document, PipelineContext(settings={
            "source_path": source, "force_rebuild_blocks": True, "force_rechunk": True,
        })).document
    Path(output).write_text(json.dumps(to_plain_data(document), ensure_ascii=False), encoding="utf-8")
    return {"document_id": document.id, "parser": document.parser, "ocr": result.report}


if __name__ == "__main__":
    action, launcher, version, *args = sys.argv[1:]
    fingerprint = installation_fingerprint(launcher, version)
    if action == "probe":
        print(json.dumps({"fingerprint": fingerprint}))
    elif action == "recognize":
        expected, source, native, output, selected = args
        if expected != fingerprint:
            raise ValueError("Documa OCR installation changed after verification")
        print(json.dumps(recognize(source, native, output, set(json.loads(selected)))))
    else:
        raise ValueError("Unknown Documa OCR action")
