"""Qualify an installed example wheel in a user-selected sample workspace."""

import argparse
import io
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo

from flow_base.core.service import WorkflowService
from routinekeel_contracts.adapter_sdk import BindingReview


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--scope-sha256")
    parser.add_argument("--operator-reply")
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    archive = workspace / "adapter-sdk-sample.zip"
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as output:
        output.writestr(ZipInfo("sample/blueprint.json"), Path(__file__).with_name("blueprint.json").read_bytes())
    data = buffer.getvalue()
    if not archive.exists():
        with archive.open("xb") as output:
            output.write(data)
    elif archive.read_bytes() != data:
        parser.error("Select a workspace with a matching or absent sample blueprint")
    service = WorkflowService(workspace)
    draft = service.install_workflow(archive=archive)["draft_id"]
    selected = {"clean": "example.clean_text@1.0.0"}
    preview = service.preview_binding_qualification(draft, selected)
    if args.scope_sha256 is None:
        print(json.dumps(preview, ensure_ascii=False, indent=2))
        return
    if args.scope_sha256 != preview["request_hash"] or not (args.operator_reply or "").strip():
        parser.error("Confirm the displayed scope using its request hash and your reply")
    checked = service.qualify_blueprint_bindings(draft, selected, BindingReview(args.scope_sha256, args.operator_reply))
    if checked["status"] != "qualified":
        print(json.dumps(checked, ensure_ascii=False, indent=2))
        raise SystemExit(1)
    readiness = service.resolve_blueprint_capabilities(draft, offline=True)
    candidate = service.install_workflow(draft_id=draft, resolution={"capability_fingerprint": readiness["fingerprint"]})
    installation = service.install_workflow(draft_id=draft, build_id=candidate["build_id"],
                                            install_hash=candidate["install_hash"])
    source = workspace / "adapter-sdk-input.json"
    if not source.exists():
        with source.open("x", encoding="utf-8") as output:
            json.dump({"inputs": {"text": " independent   adapter "}}, output)
    report = service.run_workflow_sync({"task": "sdk_text_example", "source": source, "offline": True})
    print(json.dumps({"qualification": checked["reports"]["clean"], "installation_status": installation["status"],
                      "outputs": report["blueprint"]["outputs"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
