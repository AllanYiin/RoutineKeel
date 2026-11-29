import hashlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from time import monotonic, sleep
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from flow_base.core.service import WorkflowService
from flow_base.runtime import FlowError, sha256
from workflow_studio.service import StudioService


class WorkflowManagementTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"ROUTINEKEEL_STUDIO_PYTHON": sys.executable}))

    def workspace(self):
        folder = Path(
            self.enterContext(
                tempfile.TemporaryDirectory(
                    prefix="rk-life-",
                    dir=os.environ.get("ROUTINEKEEL_TEST_WORK_ROOT"),
                    ignore_cleanup_errors=True,
                )
            )
        )
        (folder / "workflows").mkdir()
        return WorkflowService(folder)

    def change(self, app, operation, work=None, **values):
        request = {"request_id": uuid4().hex, **values}
        if work:
            request["expected_revision"] = work["revision"]
        return app.workflow_design(operation, work["work_id"] if work else None, request)

    def prepare(self, app, work, workflow_id, *, version="1.0.0", graph_revision=1):
        contract = app.workflow_design("host_contract")
        example = contract["prepare_example"]
        graph = example["graph"]
        graph["workflow"].update(id=workflow_id, version=version, revision=graph_revision)
        graph["inputs"]["note"] = {"type": "string"}
        graph["quality_contract"]["golden_cases"][0]["inputs"]["note"] = "baseline"
        return self.change(app, "prepare", work, graph=graph, design=example["design"])

    def draft(self, app, workflow_id, *, intent="build", version="1.0.0", graph_revision=1):
        work = self.change(
            app,
            "start",
            name=workflow_id,
            task="保留原始文字",
            intent=intent,
            presentation="conversation",
        )
        return self.prepare(app, work, workflow_id, version=version, graph_revision=graph_revision)

    def finalize(self, app, work):
        contract = app.workflow_design("host_contract")
        proposal = work["proposal"]
        work = self.change(
            app,
            "confirm_draft",
            work,
            proposal_id=proposal["proposal_id"],
            shown_diagram_sha256=proposal["draft_diagram_sha256"],
            shown_sections={
                key: item["sha256"] for key, item in proposal["review_sections"].items()
            },
            user_text="確認這一版流程",
        )
        review = contract["review_fields"]
        review["variables"] = {
            name: {"kind": item["suggested_kind"]}
            for name, item in work["proposal"]["draft_design"]["variables"].items()
        }
        work = self.change(app, "review", work, review=review)
        proposal = work["proposal"]
        answers = []
        for question in app.workflow_design("questions", work["work_id"])["questions"]:
            yes_no = question["kind"] == "yes_no"
            selected = True if yes_no else question["options"][0]["id"]
            answers.append(
                {
                    "question_id": question["question_id"],
                    "scope_hash": question["scope_hash"],
                    "value": selected,
                    "user_text": "確認送交工作流定稿" if yes_no else "採用第一個方案",
                }
            )
        return self.wait_final(
            app,
            self.change(
                app,
                "submit_for_finalization",
                work,
                decision="approve",
                proposal_id=proposal["proposal_id"],
                review_hash=proposal["review_hash"],
                shown_diagram_sha256=proposal["final_diagram_sha256"],
                shown_sections={
                    key: item["sha256"] for key, item in proposal["review_sections"].items()
                },
                user_text="確認送交工作流定稿",
                answers=answers,
            ),
        )

    def wait_final(self, app, work):
        deadline = monotonic() + 120
        while work["status"] == "finalizing" and monotonic() < deadline:
            if work.get("next_action") == "advance":
                work = self.change(app, "advance", work)
            elif work.get("finalization", {}).get("status") in {
                "building",
                "trial_queued",
                "trialing",
                "verified",
                "installing",
            }:
                sleep(0.25)
                work = app.workflow_design("status", work["work_id"])
            else:
                break
        self.assertEqual(work["status"], "finalized", work.get("finalization"))
        return work

    def transfer(self, sender, work, receiver, *, intent="build"):
        preview = sender.workflow_design(
            "preview_share", work["work_id"], {"destination": "share.zip"}
        )
        self.change(
            sender,
            "export_share",
            work,
            destination="share.zip",
            scope_hash=preview["scope_hash"],
            approved_skills=list(preview["skills"]),
            user_text="確認匯出分享",
        )
        package = sender.workspace.root / "share.zip"
        with ZipFile(package) as archive:
            self.assertEqual(
                set(archive.namelist()), {"portable-workflow.json", "source.blueprint"}
            )
        (receiver.workspace.root / "incoming.zip").write_bytes(package.read_bytes())
        imported = self.change(receiver, "import_share", archive="incoming.zip", intent=intent)
        self.assertEqual(imported["status"], "needs_binding_confirmation")
        self.assertNotIn("finalization", receiver.workflow_design("status", imported["work_id"]))
        binding = receiver.workflow_design("preview_import_bindings", imported["work_id"])
        self.assertIn("copy", binding["tools"]["available_bindings"])
        with self.assertRaisesRegex(FlowError, "重新預覽"):
            self.change(
                receiver,
                "confirm_import_bindings",
                imported,
                scope_hash="stale",
                user_text="確認接收端工具綁定",
            )
        answers = [
            {
                "question_id": q["question_id"],
                "scope_hash": q["scope_hash"],
                "value": q["options"][0]["id"],
                "user_text": "採用第一個方案",
            }
            for q in binding["questions"]
        ]
        return self.wait_final(
            receiver,
            self.change(
                receiver,
                "confirm_import_bindings",
                imported,
                scope_hash=binding["scope_hash"],
                user_text="確認接收端工具綁定",
                answers=answers,
            ),
        )

    def purge(self, app, workflow_id):
        args = {"workflow_id": workflow_id}
        plan = app.workflow_design("preview_purge", payload=args)
        with self.assertRaises(FlowError):
            app.workflow_design(
                "purge", payload={**args, "scope_hash": plan["scope_hash"], "user_text": "是"}
            )
        return app.workflow_design(
            "purge",
            payload={**args, "scope_hash": plan["scope_hash"], "user_text": plan["confirmation"]},
        )

    def test_purge_all_design_revisions_preserves_other_project_and_packages(self):
        app = self.workspace()
        target = self.draft(app, "purge-target")
        other = self.draft(app, "keep-target")
        self.prepare(app, target, "purge-target", graph_revision=2)
        with StudioService.open_workspace(app.workspace.root) as studio:
            project = studio.projects.get(target["project_id"])
            source = studio.sources.import_text(
                project.project_id, project.version, "草稿附件", name="sample.txt"
            )
            blob = source.content_hash
            backup = studio.repository.backup()
        package = app.workspace.runtime.home / "packages" / "keep.bin"
        package.parent.mkdir(exist_ok=True)
        package.write_bytes(b"shared package cache")
        runtime_backup = app.workspace.runtime.home / "state.sqlite3.before-v010.sqlite3"
        with (
            closing(app.workspace.runtime.connect()) as current,
            closing(sqlite3.connect(runtime_backup)) as snapshot,
        ):
            current.backup(snapshot)
        checksum_file = runtime_backup.with_name(runtime_backup.name + ".sha256")
        checksum_file.write_text(sha256(runtime_backup), encoding="ascii")
        result = self.purge(app, "purge-target")
        self.assertEqual(result["status"], "purged")
        self.assertEqual(package.read_bytes(), b"shared package cache")
        self.assertEqual(app.workflow_design("status", other["work_id"])["status"], "drafting")
        with self.assertRaises(FlowError):
            app.workflow_design("status", target["work_id"])
        with closing(sqlite3.connect(backup)) as db:
            self.assertIsNone(
                db.execute(
                    "SELECT project_id FROM studio_projects WHERE project_id=?",
                    (target["project_id"],),
                ).fetchone()
            )
            self.assertIsNotNone(
                db.execute(
                    "SELECT project_id FROM studio_projects WHERE project_id=?",
                    (other["project_id"],),
                ).fetchone()
            )
        self.assertEqual(
            json.loads(backup.with_suffix(".json").read_text())["sha256"], sha256(backup)
        )
        with closing(sqlite3.connect(runtime_backup)) as db:
            self.assertIsNone(
                db.execute(
                    "SELECT 1 FROM blueprint_completion_revisions WHERE work_id=?",
                    (target["work_id"],),
                ).fetchone()
            )
            self.assertIsNotNone(
                db.execute(
                    "SELECT 1 FROM blueprint_completion_revisions WHERE work_id=?",
                    (other["work_id"],),
                ).fetchone()
            )
        self.assertEqual(checksum_file.read_text().strip(), sha256(runtime_backup))
        with StudioService.open_workspace(app.workspace.root) as studio:
            self.assertEqual([p.project_id for p in studio.projects.list()], [other["project_id"]])
            self.assertIsNone(
                studio.repository.connection.execute(
                    "SELECT 1 FROM studio_source_blobs WHERE sha256=?",
                    (blob,),
                ).fetchone()
            )

    def test_purge_archived_design_with_explicit_file_and_stale_preview(self):
        app = self.workspace()
        work = self.draft(app, "archived-copy")
        work = self.change(app, "cancel", work)
        work = self.change(app, "archive", work)
        guide = app.workspace.root / "blueprints" / "extra.json"
        guide.parent.mkdir()
        guide.write_text("{}", encoding="utf-8")
        files = {"extra_files": ["blueprints/extra.json"]}
        with self.assertRaises(FlowError):
            app.workflow_design(
                "preview_purge", work["work_id"], {"extra_files": ["flow_base/lib.whl"]}
            )
        plan = app.workflow_design("preview_purge", work["work_id"], files)
        guide.write_text('{"changed": true}', encoding="utf-8")
        with self.assertRaises(FlowError):
            app.workflow_design(
                "purge",
                work["work_id"],
                {
                    **files,
                    "scope_hash": plan["scope_hash"],
                    "user_text": plan["confirmation"],
                },
            )
        self.assertTrue(guide.is_file())
        refreshed = app.workflow_design("preview_purge", work["work_id"], files)
        confirmation = {
            **files,
            "scope_hash": refreshed["scope_hash"],
            "user_text": refreshed["confirmation"],
        }
        with (
            patch(
                "flow_base.blueprints.workflow_purge._delete_rows",
                side_effect=OSError("test interruption"),
            ),
            self.assertRaisesRegex(OSError, "test interruption"),
        ):
            app.workflow_design("purge", work["work_id"], confirmation)
        after_interrupt = app.workflow_design("preview_purge", work["work_id"], files)
        self.assertEqual(after_interrupt["scope_hash"], refreshed["scope_hash"])
        app.workflow_design("purge", work["work_id"], confirmation)
        self.assertFalse(guide.exists())
        self.assertEqual(
            app.workflow_design(
                "find",
                payload={
                    "workflow_id": "archived-copy",
                    "include_archived": True,
                },
            )["works"],
            [],
        )

    def test_portable_receive_then_purge_finalized_and_installed_files(self):
        sender, receiver = self.workspace(), self.workspace()
        work = self.finalize(sender, self.draft(sender, "portable-copy"))
        received = self.transfer(sender, work, receiver, intent="install")
        self.assertEqual(received["version_reference"], "portable-copy@1.0.0")
        self.assertEqual(
            receiver.workflow_design("versions", payload={"workflow_id": "portable-copy"})[
                "installed"
            ],
            "1.0.0",
        )
        self.purge(sender, "portable-copy")
        self.assertFalse((sender.workspace.root / "share.zip").exists())
        self.assertEqual(
            sender.workflow_design("versions", payload={"workflow_id": "portable-copy"})[
                "verified_versions"
            ],
            [],
        )
        self.purge(receiver, "portable-copy")
        self.assertEqual(
            receiver.workflow_design("versions", payload={"workflow_id": "portable-copy"})[
                "installed"
            ],
            None,
        )
        self.assertTrue((receiver.workspace.root / "incoming.zip").is_file())

    def adopt_update(self, app, work):
        self.assertEqual(work["finalization"]["status"], "needs_update")
        state = work["finalization"]
        update = state["update"]
        self.assertEqual(update["action"], "compare_update")

        def case(text):
            return {"inputs": {"text": "範例", "note": text}, "expected": {"result": "範例"}}

        (app.workspace.root / "holdout.json").write_text(
            json.dumps([case("independent")]), encoding="utf-8"
        )
        work = self.change(
            app,
            "resolve",
            work,
            action="compare_update",
            scope_hash=update["scope_hash"],
            finalization_revision=state["revision"],
            comparison={
                "change_cases": [case("change smoke")],
                "holdout_file": "holdout.json",
                "holdout_origin": "independent test fixture",
                "unseen_by_proposer": True,
            },
        )
        state = work["finalization"]
        self.assertEqual(state["update"]["action"], "activate_update", state["update"])
        self.change(
            app,
            "resolve",
            work,
            action="activate_update",
            scope_hash=state["update"]["scope_hash"],
            finalization_revision=state["revision"],
            user_text="確認更新",
        )

    def test_installed_workflow_can_start_a_new_version_and_adopt_it(self):
        app = self.workspace()
        self.finalize(app, self.draft(app, "update-copy", intent="install"))
        work = self.change(
            app, "start_update", workflow_id="update-copy", presentation="conversation"
        )
        self.assertEqual(work["base_version"]["reference"], "update-copy@1.0.0")
        work = self.finalize(
            app, self.prepare(app, work, "update-copy", version="1.0.1", graph_revision=2)
        )
        self.adopt_update(app, work)
        versions = app.workflow_design("versions", payload={"workflow_id": "update-copy"})
        self.assertEqual(versions["installed"], "1.0.1")
        self.assertEqual(
            [row["version"] for row in versions["verified_versions"]], ["1.0.1", "1.0.0"]
        )

    def test_portable_upgrade_is_compared_against_receivers_own_installed_version(self):
        sender, receiver = self.workspace(), self.workspace()
        self.finalize(receiver, self.draft(receiver, "shared-upgrade", intent="install"))
        candidate = self.finalize(
            sender, self.draft(sender, "shared-upgrade", version="1.0.1", graph_revision=2)
        )
        work = self.transfer(sender, candidate, receiver, intent="install")
        self.assertEqual(work["base_version"]["reference"], "shared-upgrade@1.0.0")
        self.assertEqual(
            receiver.workflow_design("versions", payload={"workflow_id": "shared-upgrade"})[
                "installed"
            ],
            "1.0.0",
        )
        self.adopt_update(receiver, work)
        self.assertEqual(
            receiver.workflow_design("versions", payload={"workflow_id": "shared-upgrade"})[
                "installed"
            ],
            "1.0.1",
        )

    def test_two_step_rollback_resumes_and_preserves_settings_and_output(self):
        app = self.workspace()
        root = app.workspace.root
        folder = root / "workflows" / "example"
        folder.mkdir()
        identity = "rollback_test"

        def package(version):
            wheel = io.BytesIO()
            with ZipFile(wheel, "w") as archive:
                archive.writestr(f"{identity}/adapter.py", f"VERSION = {version!r}\n")
            contents = wheel.getvalue()
            name = f"{identity}-{version}-py3-none-any.whl"
            manifest = {
                "id": identity,
                "version": version,
                "package": name,
                "title": "Rollback test",
                "sha256": hashlib.sha256(contents).hexdigest(),
                "description": "test",
                "keywords": ["test"],
            }
            return {
                "flow.json": json.dumps(manifest).encode(),
                name: contents,
                "README.md": version.encode(),
            }

        for filename, data in package("1.0.0").items():
            (folder / filename).write_bytes(data)
        (folder / "settings.json").write_text('{"keep": true}')
        (folder / "outputs").mkdir()
        (folder / "outputs" / "keep.txt").write_text("output")
        for version in ("1.0.1", "1.0.2"):
            update = root / f"update-{version}.zip"
            with ZipFile(update, "w") as archive:
                for filename, data in package(version).items():
                    archive.writestr(f"example/{filename}", data)
            preview = app.preview_workflow_update(update, task=identity)
            self.assertEqual(
                app.update_workflow(update, plan_hash=preview["plan_hash"], task=identity)[
                    "status"
                ],
                "updated",
            )
        target = {"workflow_id": identity, "target_version": "1.0.0"}
        plan = app.workflow_design("preview_rollback", payload=target)
        self.assertEqual([step["to_version"] for step in plan["updates"]], ["1.0.1", "1.0.0"])
        command = {**target, "scope_hash": plan["scope_hash"], "user_text": plan["confirmation"]}
        with self.assertRaises(FlowError):
            app.workflow_design("rollback", payload={**command, "user_text": "確認"})
        from flow_base.blueprints import workflow_rollback

        restore = workflow_rollback._restore

        def interrupt_on_second(workspace, update_id):
            if update_id == plan["updates"][1]["update_id"]:
                raise OSError("test rollback interruption")
            return restore(workspace, update_id)

        with (
            patch.object(workflow_rollback, "_restore", side_effect=interrupt_on_second),
            self.assertRaisesRegex(OSError, "rollback interruption"),
        ):
            app.workflow_design("rollback", payload=command)
        self.assertEqual(json.loads((folder / "flow.json").read_text())["version"], "1.0.1")
        self.assertEqual(
            app.workflow_design("preview_rollback", payload=target)["scope_hash"],
            plan["scope_hash"],
        )
        receipt = app.workflow_design("rollback", payload=command)
        self.assertEqual(receipt["version"], "1.0.0")
        self.assertEqual(
            app.workflow_design("versions", payload={"workflow_id": identity})["installed"], "1.0.0"
        )
        self.assertTrue(json.loads((folder / "settings.json").read_text())["keep"])
        self.assertEqual((folder / "outputs" / "keep.txt").read_text(), "output")


if __name__ == "__main__":
    unittest.main()
