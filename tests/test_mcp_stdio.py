"""Official SDK clients call stateless queue tools across MCP reconnections."""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import zipfile
from contextlib import closing, suppress
from pathlib import Path

import pytest

pytest.importorskip('mcp')
from flow_base.core.lifecycle import RunStore
from flow_base.core.queue import QueueStore
from flow_base.core.service import WorkflowService
from flow_base.core.types import SubmitRequest
from flow_base.runtime import FlowError, atomic_json
from mcp import Client, StdioServerParameters
from test_readonly_state import file_evidence
from test_workspace import cli


def client_for(root, *, mode='auto'):
    host_env = {name:os.environ[name] for name in ("ROUTINEKEEL_HOST_CATALOG","ROUTINEKEEL_STUDIO_PYTHON") if name in os.environ}
    return Client(StdioServerParameters(command=sys.executable,
        args=['-m', 'flow_base', '--workspace', str(root), 'mcp-stdio'],env=host_env), mode=mode)


def test_workflow_preflight_matches_cli_and_keeps_workspace_read_only(tmp_path):
    from test_blueprint_install import blueprint

    archive = blueprint(tmp_path / 'workflow.zip')
    with zipfile.ZipFile(archive, 'a') as package:
        package.writestr('sample/workflow.preflight.json', '{"network":["example.invalid"]}')
    invalid = tmp_path / 'invalid.zip'
    invalid.write_bytes(b'incomplete archive fixture')
    before = file_evidence(tmp_path)
    local = cli(tmp_path, 'workflow-preflight', '--archive', archive.name)
    invalid_local = cli(tmp_path, 'workflow-preflight', '--archive', invalid.name, ok=False)

    async def do_check():
        async with client_for(tmp_path) as client:
            remote = await call(client, 'workflow_preflight', archive=archive.name)
            assert remote == local
            invalid_remote = await call(client, 'workflow_preflight', archive=invalid.name)
            assert invalid_remote == invalid_local
            outside = await call(client, 'workflow_preflight', archive=str(tmp_path.parent / archive.name))
            assert outside['error']['code'] == 'PERMISSION_DENIED'

    asyncio.run(do_check())
    assert local['result']['requires_confirmation'] is True
    assert file_evidence(tmp_path) == before


def test_stdio_reuses_and_reaps_one_studio_child_per_connection(tmp_path):
    from flow_base.execution.supervisor import process_started_at

    trace = tmp_path / "studio-pids.txt"
    script = """
import sys
from pathlib import Path
from flow_base.cli import main
from flow_base.studio import StudioBridge

trace = Path(sys.argv.pop(1))
start = StudioBridge._start
def record_start(self):
    start(self)
    with trace.open("a", encoding="utf-8") as output:
        print(self._process.pid, file=output)
StudioBridge._start = record_start
raise SystemExit(main())
"""
    environment = {
        name: os.environ[name] for name in ("ROUTINEKEEL_STUDIO_PYTHON",) if name in os.environ
    }
    server = StdioServerParameters(
        command=sys.executable,
        args=["-c", script, str(trace), "--workspace", str(tmp_path), "mcp-stdio"],
        env=environment,
    )

    def pids():
        return [int(pid) for pid in trace.read_text(encoding="utf-8").splitlines()]

    async def exercise():
        async with Client(server) as client:
            assert (await call(client, "list_workflows"))["ok"]
            assert not trace.exists()
            first, second = await asyncio.gather(
                call(client, "studio_create_project", name="甲", task="第一份報表"),
                call(client, "studio_create_project", name="乙", task="第二份報表"),
            )
            assert first['ok'] and second['ok'], (first, second)
            assert first["result"]["project_id"] != second["result"]["project_id"]
            project = first["result"]["project_id"]
            assert (await call(client, "studio_get_project", project_id=project))["ok"]
            pid, = pids()
            assert process_started_at(pid) is not None
        assert process_started_at(pid) is None
        async with Client(server) as client:
            assert (await call(client, "studio_get_project", project_id=project))["ok"]
            previous, current = pids()
            assert previous == pid
            assert process_started_at(current) is not None
        assert process_started_at(current) is None

    asyncio.run(exercise())


def test_real_stdio_interview_resumes_and_keeps_host_answers_unconfirmed(tmp_path):
    async def exercise():
        async with client_for(tmp_path) as client:
            state = (await call(client,'studio_create_project',name='週報',task='整理週報'))['result']
            guidance = (await call(client, "studio_next_questions", project_id=state["project_id"]))["result"]
            assert guidance["questions"] == [] and guidance["next_actions"][0] == "prepare_workflow_draft"
            question = (await call(client,'studio_next_question',project_id=state['project_id'],domain='goal'))['result']
            assert question['text'] and question['free_text']
            params = {'project_id': state['project_id'],'expected_revision': state['revision'],
                          'request_id': 'pilot','domain': 'goal','value': '整理週報','evidence_refs': ['對話草稿'],
                          'confidence': 0.8}
            denied = await call(client,'studio_submit_answer',**params,status='confirmed')
            assert denied['error']['code'] == 'USER_CONFIRMATION_REQUIRED'
            saved = (await call(client,'studio_submit_answer',**params))['result']
            assert saved['coverage']['goal']['status'] == 'inferred'
            shown = (await call(client,'studio_next_question',project_id=state['project_id'],domain='goal'))['result']
            saved = (await call(client,'studio_record_reply',project_id=state['project_id'],domain='goal',
                                question_id=shown['question_id'],expected_revision=shown['revision'],
                                request_id='chat-2',user_text='整理每週的銷售報表'))['result']
        async with client_for(tmp_path) as client:
            reopened = (await call(client,'studio_get_project',project_id=state['project_id']))['result']
            assert reopened.pop("design_progress")["stage"] == "draft_required"
            assert reopened == saved and reopened['coverage']['goal']['origin'] == 'desktop_conversation'
            assert reopened['coverage']['goal']['value'] == '整理每週的銷售報表'
            batch = (await call(client, "studio_next_questions", project_id=state["project_id"],
                                domains=["inputs", "outputs", "review"]))["result"]
            answers = {"inputs": "銷售 CSV", "outputs": "週報 PDF"}
            submitted = (await call(
                client, "studio_record_replies", project_id=state["project_id"],
                expected_revision=batch["revision"], request_id="chat-3",
                user_text="輸入銷售 CSV，交付週報 PDF",
                replies=[
                    {"domain": q["domain"], "question_id": q["question_id"],
                     "answer_text": answers[q["domain"]]}
                    for q in batch["questions"] if q["domain"] in answers
                ],
            ))["result"]
            assert submitted["revision"] == batch["revision"] + 1
            assert submitted["coverage"]["inputs"]["value"] == "銷售 CSV"
            assert submitted["coverage"]["outputs"]["value"] == "週報 PDF"
            assert submitted["coverage"]["review"]["status"] == "unknown"
            skill = tmp_path / "weekly-skill"
            (skill / "scripts").mkdir(parents=True)
            (skill / "SKILL.md").write_text("[整理](scripts/report.py)", encoding="utf-8")
            (skill / "scripts/report.py").write_text("print('sample')", encoding="utf-8")
            parameters = {
                "project_id": state["project_id"], "expected_revision": submitted["revision"],
            }
            denied = await call(client, "studio_attach_skill", **parameters, path="../weekly-skill")
            assert denied["error"]["code"] == "PERMISSION_DENIED"
            attached = await call(client, "studio_attach_skill", **parameters, path="weekly-skill/SKILL.md")
            assert set(attached["result"]["preview"]["skill_members"]) == {
                "SKILL.md", "scripts/report.py",
            }
    asyncio.run(exercise())


def test_stdio_requires_two_review_turns_and_returns_both_diagrams(tmp_path, workflow_design_review):
    from test_graph_builder import data_graph
    from test_workflow_design import _approval, _shown

    async def change(client, state, operation, **payload):
        return await call(client, "workflow_design", operation=operation, work_id=state["work_id"], payload={
            "expected_revision": state["revision"], "request_id": operation, **payload,
        })

    async def exercise():
        graph = data_graph()
        graph["quality_contract"]["success_criteria"] = ["交付原文及大寫"]
        async with client_for(tmp_path) as client:
            created = (await call(client, "workflow_design", operation="start", payload={
                "name": "文字流程", "task": graph["workflow"]["goal"], "request_id": "stdio-draft",
            }))["result"]
            draft = (await change(client, created, "prepare", graph=graph, design={"rules": "保留原文"}))["result"]
            proposal = draft["proposal"]
            draft_diagram = proposal["mermaid_markdown"]
            assert draft_diagram.startswith("```mermaid\nflowchart TD\n")
            assert "底座" not in draft_diagram and ":::baseStep" not in draft_diagram
            assert ":::workflowStep" in draft_diagram
            blocked = await change(client, draft, "review", review=workflow_design_review(proposal))
            assert blocked["ok"] is False
        async with client_for(tmp_path) as client:
            confirmed = (await change(
                client, draft, "confirm_draft", proposal_id=proposal["proposal_id"],
                shown_diagram_sha256=proposal["draft_diagram_sha256"],
                shown_sections=_shown(proposal), user_text="確認這一版流程",
            ))["result"]
            reviewed = (await change(client, confirmed, "review", review=workflow_design_review(proposal)))["result"]
            final = reviewed["proposal"]
            guidance = (await call(client, "studio_next_questions", project_id=reviewed["project_id"]))["result"]
            assert guidance["design_progress"]["stage"] == "workflow_review_required"
            assert guidance["next_actions"][0] == "submit_for_finalization"
            diagram = final["mermaid_markdown"]
            assert diagram.startswith("```mermaid\nflowchart TD\n")
            assert '(["底座 · 檢核輸入"]):::baseStep' in diagram
            assert any('["工作流 · copy' in line and line.endswith(":::workflowStep")
                       for line in diagram.splitlines())
            assert "stroke-dasharray" in diagram and "#dbeafe" in diagram and "#fef3c7" in diagram
            assert "底座 · 檢核輸入" in diagram
            assert "底座 · 檢核輸出" in diagram
            assert "底座 · 整理交付結果" in diagram
            assert "base.delivery.prepare" in final["review_sections"]["process"]["display_text"]
            assert "工作流 · copy" in diagram
            approval = _approval(reviewed)
            wrong = await change(client, reviewed, "submit_for_finalization", **{
                **approval, "user_text": "初稿可進入定稿",
            })
            assert wrong["ok"] is False
            accepted = (await change(client, reviewed, "submit_for_finalization", **approval))["result"]
            assert accepted["work_id"] == draft["work_id"]
            assert accepted["status"] == "finalizing"

    asyncio.run(exercise())


async def call(client, tool_name, **arguments):
    response = await client.call_tool(tool_name, arguments)
    assert not response.is_error, response.content
    return json.loads(response.content[0].text)


def test_mcp_doctor_matches_cli_and_does_not_write_to_live_workspace(tmp_path):
    service = WorkflowService(tmp_path)
    runtime = service.workspace.runtime
    runtime.initialize()

    async def observe():
        async with client_for(tmp_path) as client:
            return (await call(client, 'doctor'))['result']

    with closing(runtime.connect()) as writer:
        writer.execute('PRAGMA wal_autocheckpoint=0')
        writer.execute('CREATE TABLE doctor_probe(value TEXT)')
        writer.commit()
        before = file_evidence(tmp_path)
        mcp = asyncio.run(observe())
        process = subprocess.run([sys.executable, '-B', '-m', 'flow_base', '--workspace', str(tmp_path),
                                  'doctor', '--format=json'], check=False, capture_output=True, text=True,
                                 encoding='utf-8', timeout=30, env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        assert process.returncode == 1 and process.stderr == ''
        cli_result = json.loads(process.stdout)['result']
        assert file_evidence(tmp_path) == before

    def remove_times(result):
        for check in result['checks'] + result['observations']:
            assert check.pop('observed_at')
            if 'source' in check:
                assert check['source'].pop('observed_at')
        return result

    assert remove_times(mcp) == remove_times(cli_result)


def test_product_upgrade_blocks_direct_cli_and_connected_mcp(tmp_path):
    (tmp_path / "workflows").mkdir()
    atomic_json(tmp_path / "routinekeel-product.json", {})
    pending = tmp_path / "flow_base/share_states/product/pending-upgrade.json"

    async def exercise():
        async with client_for(tmp_path) as client:
            assert (await call(client, "list_workflows"))["result"] == []
            atomic_json(pending, {"upgrade_id": "upgrade_fixture"})
            assert cli(tmp_path, "catalog", ok=False)["error"]["code"] == "PRODUCT_UPGRADE_PENDING"
            response = await call(client, "workflow_design", operation="status", work_id="design_fixture")
            assert response["error"]["code"] == "PRODUCT_UPGRADE_PENDING"
            assert not (pending.parent.parent / "state.sqlite3").exists()
            pending.unlink()
            assert (await call(client, "list_workflows"))["result"] == []

    asyncio.run(exercise())


def test_stdio_discloses_bundled_skill_before_starting_work(tmp_path):
    import shutil

    if not shutil.which('documa'):
        pytest.skip('Documa is required for this installed skill-loader integration')

    async def exercise():
        async with client_for(tmp_path) as client:
            assert 'begin with host_contract' in client.instructions
            assert '工具綁定補強操作表' not in client.instructions
            response = await call(client, 'workflow_design', operation='host_contract')
            contract = response['result']
            index = contract['host_skill']
            assert index['first_section'] == 'design'
            assert '工具綁定補強操作表' not in index['entry']
            assert 'reopen_draft=true' in contract['operations']['prepare']
            for key, name in (('diagram_skill', 'mermaid-diagram'), ('document_skill', 'documa-evidence'),
                              ('skill_loader', 'documa-skill-loader')):
                entry = await call(client, 'workflow_design', operation='skill_section',
                                   payload={'section': contract[key]['section']})
                assert 'result' in entry, entry
                assert entry['result']['name'] == name
                assert len(entry['result']['content']) > 100
            for first in ('design', 'delivery'):
                section = await call(client, 'workflow_design', operation='skill_section', payload={'section': first})
                assert section['result']['section'] == first
                assert bool('工具綁定補強操作表' in section['result']['content']) == (first == 'delivery')
                if first == 'design':
                    assert 'Documa 載入同版內建繪圖技能' in section['result']['content']
                    assert '瀏覽器或 Windows 內建語音' in section['result']['content']
            invalid = await call(client, 'workflow_design', operation='skill_section',
                                 payload={'section': 'mermaid', 'member': '../SKILL.md'})
            assert invalid['error']['code'] == 'INVALID_CONFIGURATION'
    asyncio.run(exercise())


def test_imported_workflow_cli_to_mcp_reconnect(tmp_path):
    from test_blueprint_completion import gap_archive

    archive = gap_archive(tmp_path / "design.zip")
    request = tmp_path / "completion.json"
    payload = {"request_id": "cli-completion", "archive": str(archive)}
    atomic_json(request, payload)
    initial = cli(tmp_path, "workflow-design", "import_workflow", "--payload", request)["result"]
    work_id = initial["work_id"]
    atomic_json(request, {"workflow_id": initial["workflow_id"]})
    found = cli(tmp_path, "workflow-design", "find", "--payload", request)["result"]
    assert [item["work_id"] for item in found["works"]] == [work_id]
    retired = cli(tmp_path, "blueprint-completion", "status", "--work-id", work_id, ok=False)
    assert retired["error"]["next_action"] == "workflow-design host_contract"

    async def exercise():
        async with client_for(tmp_path) as client:
            lookup = await call(client, "workflow_design", operation="find",
                                payload={"workflow_id": initial["workflow_id"]})
            assert lookup["result"] == found
            state = (await call(client, "workflow_design", operation="status", work_id=work_id))["result"]
            assert state == initial
            preview = (await call(client, "workflow_design", operation="preview_import_bindings", work_id=work_id))["result"]
            assert preview["work_id"] == work_id and preview["scope_hash"]
        async with client_for(tmp_path) as client:
            replay = (await call(client, "workflow_design", operation="import_workflow", payload=payload))["result"]
            assert replay == initial
            reopened = (await call(client, "workflow_design", operation="preview_import_bindings", work_id=work_id))["result"]
            assert reopened == preview

    asyncio.run(exercise())


def test_n8n_redacted_preview_and_original_draft_survive_cli_mcp_reconnect(tmp_path):
    fixture = Path(__file__).parent / "fixtures/n8n/single-item-if.json"
    source = tmp_path / "source.json"
    shutil.copyfile(fixture, source)
    payload_file = tmp_path / "request.json"
    payload = {"format": "n8n", "path": source.name, "request_id": "preview-first"}
    atomic_json(payload_file, payload)
    first = cli(tmp_path, "workflow-design", "preview_import_source", "--payload", payload_file)["result"]
    assert first["status"] == "review_required" and first["executable"] is False
    assert first["redacted_preview"]["diagram"].startswith("flowchart TD")
    assert "source.json" not in json.dumps(first)
    request = {"import_id": first["import_id"], "expected_revision": first["revision"],
               "report_sha256": first["report_sha256"], "request_id": "apply-first"}

    async def exercise():
        async with client_for(tmp_path) as client:
            replay = await call(client, "workflow_design", operation="preview_import_source", payload=payload)
            assert replay["result"] == first
            source.write_bytes(b"{}")
            stale = await call(client, "workflow_design", operation="apply_import_source", payload=request)
            assert stale["error"]["code"] == "IMPORT_SOURCE_CHANGED"
            shutil.copyfile(fixture, source)
            opened = (await call(client, "workflow_design", operation="apply_import_source", payload=request))["result"]
            assert opened["executable"] is False and opened["design_revision"] == 1
        source.unlink()
        async with client_for(tmp_path) as client:
            work_id = opened["work_id"]
            reopened = await call(client, "workflow_design", operation="status", work_id=work_id)
            assert reopened["result"]["source_import"]["import_id"] == first["import_id"]
            assert reopened["result"]["status"] == "drafting" and not reopened["result"].get("proposal")
            assert (await call(client, "workflow_design", operation="apply_import_source", payload=request))["result"] == opened
        atomic_json(payload_file, {"import_id": first["import_id"]})
        status = cli(tmp_path, "workflow-design", "import_source_status", "--payload", payload_file)["result"]
        assert opened == status

    asyncio.run(exercise())


def test_blocked_n8n_draft_is_inert_and_import_switch_preserves_reports(tmp_path, monkeypatch):
    source = json.loads((Path(__file__).parent / "fixtures/n8n/single-item-if.json").read_bytes())
    source["nodes"][1].update(type="n8n-nodes-base.httpRequest", parameters={"url": "https://unused.invalid/secret"})
    atomic_json(tmp_path / "source.json", source)
    service = WorkflowService(tmp_path)
    payload = {"format": "n8n", "path": "source.json", "request_id": "blocked"}
    preview = service.workflow_design("preview_import_source", payload=payload)
    assert preview["status"] == "blocked" and "unused.invalid" not in json.dumps(preview)

    def review(preview, request):
        return {"import_id": preview["import_id"], "expected_revision": 1, "report_sha256": preview["report_sha256"],
                "request_id": request}

    opened = service.workflow_design("apply_import_source", payload=review(preview, "open"))
    assert opened["status"] == "blocked" and not opened["executable"]
    assert service.workspace.discover(read_only=True) == {}
    replacement = service.workflow_design("preview_import_source", payload={
        **payload, "request_id": "replacement", "previous_import_id": preview["import_id"],
    })
    assert replacement["report_sha256"] == preview["report_sha256"]
    with pytest.raises(FlowError) as rejected:
        service.workflow_design("prepare_imported_source", opened["work_id"], {
            "expected_revision": opened["design_revision"], "report_sha256": opened["report_sha256"], "request_id": "bad-source",
        })
    assert rejected.value.code == "IMPORT_UNSUPPORTED_SEMANTIC"
    monkeypatch.setenv("ROUTINEKEEL_N8N_IMPORT_DISABLED", "1")
    with pytest.raises(FlowError) as disabled:
        service.workflow_design("apply_import_source", payload=review(replacement, "disabled"))
    assert disabled.value.code == "IMPORT_DISABLED"
    cancel_request = review(replacement, "cancel")
    cancelled = service.workflow_design("cancel_import_source", payload=cancel_request)
    assert cancelled["status"] == "cancelled" and cancelled["revision"] == 2
    assert service.workflow_design("cancel_import_source", payload=cancel_request) == cancelled
    existing = service.workflow_design("import_source_status", payload={"import_id": preview["import_id"]})
    assert existing == opened


def test_qualified_n8n_draft_uses_ordinary_review_and_masks_imported_values(tmp_path):
    source = json.loads((Path(__file__).parent / "fixtures/n8n/single-item-if.json").read_bytes())
    secret = "private-import-data-sentinel"
    source["nodes"][1]["parameters"]["assignments"]["assignments"][0]["value"] = secret
    source["nodes"][2]["parameters"]["conditions"]["conditions"][0]["rightValue"] = secret
    atomic_json(tmp_path / "source.json", source)
    service = WorkflowService(tmp_path)
    preview = service.workflow_design("preview_import_source", payload={
        "format": "n8n", "path": "source.json", "request_id": "plan",
    })
    opened = service.workflow_design("apply_import_source", payload={
        "import_id": preview["import_id"], "expected_revision": 1, "report_sha256": preview["report_sha256"], "request_id": "open",
    })
    work_id = opened["work_id"]
    request = {"report_sha256": opened["report_sha256"], "request_id": "prepare", "expected_revision": opened["design_revision"]}
    draft = service.workflow_design("prepare_imported_source", work_id, request)
    assert draft["design_stage"] == "draft_review_required"
    assert secret not in json.dumps(draft) and "flowchart TD" in draft["proposal"]["mermaid_markdown"]
    assert "本機來源判斷值" in draft["proposal"]["mermaid_markdown"]
    process = service.workflow_design("review_section", work_id, {"section": "process"})
    assert secret not in json.dumps(process)
    assert service.workflow_design("prepare_imported_source", work_id, request) == draft
    with pytest.raises(FlowError):
        service.workflow_design("plan_tools", work_id)
    assert service.workspace.discover(read_only=True) == {}


def test_stdio_negotiation_queue_tool_set_and_path_boundary(workspace):
    source = workspace / 'input.txt'
    source.write_text('mcp input', encoding='utf-8')
    outside = workspace.parent / 'PRIVATE_SECRET_MARKER.txt'
    outside.write_text('private', encoding='utf-8')

    async def exercise(mode):
        async with client_for(workspace, mode=mode) as client:
            names = {tool.name for tool in (await client.list_tools()).tools}
            assert names == {'doctor', 'workflow_timeline', 'workflow_preflight', 'evidence_bundle', 'list_workflows',
                             'describe_workflow', 'plan_workflow',
                             'submit_workflow', 'get_workflow_status',
                             'get_workflow_result', 'cancel_workflow', 'preview_workflow_update',
                             'update_workflow', 'rollback_workflow_update', 'recover_workflow_update',
                             'install_workflow', 'workflow_task', 'workflow_design',
                             'efficiency_inspect', 'efficiency_pending_dispatches',
                             'studio_create_project', 'studio_list_projects', 'studio_get_project',
                             'studio_load_skills', 'studio_attach_skill', 'studio_search_document',
                             'studio_update_project', 'studio_archive_project', 'studio_restore_project',
                             'studio_next_question', 'studio_submit_answer', 'studio_pause_interview',
                             'studio_resume_interview', 'studio_preview_source', 'studio_start_interview',
                             'studio_record_reply',
                             'studio_finalize_workflow_design', 'studio_research_parameter_source',
                             'studio_next_questions', 'studio_record_replies',
                             'studio_extract_pattern', 'studio_get_pattern_extraction',
                             'studio_export_pattern_extraction',
                             'studio_qualify_pattern', 'studio_get_pattern_trial',
                             'studio_generalize_patterns',
                             'studio_recommend_patterns', 'studio_decide_pattern',
                             'studio_inspect_pattern', 'studio_configure_patterns',
                             'studio_compose_pattern',
                             'studio_propose_pattern_improvement', 'studio_get_pattern_improvement',
                             'studio_compare_pattern_improvement',
                             'workflow_quality','workflow_evolution','agent_workflow'}
            forbidden = await call(client, 'submit_workflow', workflow_id='fixture_copy',
                                   source=str(outside))
            assert forbidden['error']['code'] == 'PERMISSION_DENIED'
            assert 'PRIVATE_SECRET_MARKER' not in json.dumps(forbidden)
            unknown = await call(client, 'get_workflow_status', execution_id='execution_' + 'a' * 32)
            assert unknown['error']['code'] == 'EXECUTION_UNKNOWN'
            holds = await call(client, 'efficiency_pending_dispatches', limit=1)
            assert holds['result'] == {'coverage': 'unknown', 'dispatches': [], 'next_cursor': None}
            planned = await call(client, 'plan_workflow', workflow_id='fixture_copy',
                                 source=str(source), output=str(workspace / 'result'), offline=True)
            assert planned['ok'] and planned['result']['execution_spec_hash']
            return planned['result']['plan']

    current = asyncio.run(exercise('auto'))
    assert not (workspace / 'share_states').exists()
    assert current['workflow'] == cli(workspace, 'plan', '--task', 'fixture_copy',
        '--input', source, '--output', workspace / 'result', '--offline')['result']['workflow']
    legacy = asyncio.run(exercise('legacy'))
    assert legacy['workflow'] == current['workflow']


def test_client_exit_reconnects_to_independent_worker_by_execution_id(workspace):
    source = workspace / 'input.txt'
    source.write_text('queued result after client exit', encoding='utf-8')
    output = workspace / 'result'
    worker = None
    try:
        async def submit():
            async with client_for(workspace) as client:
                planned = await call(client, 'plan_workflow', workflow_id='fixture_copy',
                                     source=str(source), output=str(output))
                args = {'workflow_id': 'fixture_copy', 'source': str(source), 'output': str(output),
                            'idempotency_key': 'mcp-queued-fixture',
                            'execution_spec_hash': planned['result']['execution_spec_hash']}
                first = await call(client, 'submit_workflow', **args)
                second = await call(client, 'submit_workflow', **args)
                assert first['result']['execution_id'] == second['result']['execution_id']
                assert first['result']['run_id'] is None
                return first['result']['execution_id']

        execution_id = asyncio.run(submit())
        assert execution_id.startswith('execution_')
        # The first client is now gone and the job is durably queued. Start the independent worker here.
        worker = subprocess.Popen([sys.executable, '-m','flow_base','--workspace',str(workspace),
                                   'queue-worker','--once'],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE,text=True)

        async def reconnect():
            async with client_for(workspace) as client:
                first = await call(client,'get_workflow_status',execution_id=execution_id)
                assert first['result']['execution_id'] == execution_id
                # --once exits after recording the terminal queue state. Cold environment
                # preparation is not a 20-second service contract.
                await asyncio.to_thread(worker.wait, timeout=120)
                response = await call(client, 'get_workflow_status', execution_id=execution_id)
                assert response['result']['status'] == 'succeeded'
                result = await call(client, 'get_workflow_result', execution_id=execution_id)
                assert result['result']['result_available']
                assert result['result']['run_id'] == response['result']['run_id']
                assert any(item['path'] == 'artifacts/result.bin'
                           for item in result['result']['artifacts'])
                return response['result']

        status = asyncio.run(reconnect())
        assert status['run_id'] == WorkflowService(workspace).get_workflow_status(execution_id)['run_id']
        assert (output / 'artifacts/result.bin').read_text(encoding='utf-8') == source.read_text(encoding='utf-8')
        stdout, stderr = worker.communicate(timeout=12)
        assert worker.returncode == 0, stdout + stderr
    finally:
        if worker is not None and worker.poll() is None:
            worker.terminate()
            worker.communicate(timeout=5)


def test_queued_cancel_and_active_cancel_request(workspace):
    source = workspace / 'input.txt'
    source.write_text('cancel input', encoding='utf-8')
    service = WorkflowService(workspace)
    queued = service.submit_workflow(SubmitRequest(task='fixture_copy', source=source,
        output=workspace / 'queued-result')).execution_id

    async def cancel_queued():
        async with client_for(workspace) as client:
            response = await call(client, 'cancel_workflow', execution_id=queued)
            assert response['result']['status'] == 'cancelled'
            assert response['result']['confirmed_stopped']
            result = await call(client, 'get_workflow_result', execution_id=queued)
            assert not result['result']['result_available']
    asyncio.run(cancel_queued())

    active = service.submit_workflow(SubmitRequest(task='fixture_copy', source=source,
        output=workspace / 'active-result')).execution_id
    queue = QueueStore(service.workspace.runtime)
    item = queue.get(active)
    token = 'fixture-worker'
    assert queue.claim(active, token)
    service.workspace.task('fixture_copy')
    run_id = service.workspace.runtime.start_run(item['flow_id'], source,
                                                 workspace / 'active-result')
    store = RunStore(service.workspace.runtime)
    store.transition(run_id, 'created', 'queued')
    from flow_base.execution.supervisor import process_started_at
    pid = os.getpid()
    store.claim(run_id, token='fixture-supervisor', pid=pid, started_at=process_started_at(pid))
    queue.mark_running(active, token, run_id)
    atomic_json(service.workspace.runtime.logs / item['flow_id'] / run_id / 'live_progress.json',
                {'step_id': 'copy', 'progress': {'completed': 126, 'total': 391,
                                               'label': 'PRIVATE_PROGRESS_MARKER'}})
    visible = service.get_workflow_status(active)
    assert visible['progress'] == {'completed': 126, 'total': 391}
    assert 'PRIVATE_PROGRESS_MARKER' not in json.dumps(visible)

    async def cancel_active():
        async with client_for(workspace) as client:
            response = await call(client, 'cancel_workflow', execution_id=active)
            assert response['result']['status'] == 'cancel_requested'
            assert response['result']['confirmed_stopped'] is False
    asyncio.run(cancel_active())
    store.transition(run_id, 'cancelling', 'cancelled')
    assert service.get_workflow_status(active)['status'] == 'cancelled'


def test_submit_before_worker_exists_stays_queued_across_client_restart(workspace):
    source = workspace / 'input.txt'
    source.write_text('worker starts later', encoding='utf-8')

    async def submit():
        async with client_for(workspace) as client:
            response = await call(client, 'submit_workflow', workflow_id='fixture_copy',
                                  source=str(source), output=str(workspace / 'result'))
            return response['result']['execution_id']

    execution_id = asyncio.run(submit())
    assert WorkflowService(workspace).get_workflow_status(execution_id)['status'] == 'queued'
    # The worker waits for the cold workflow environment and the terminal Run.
    completed = cli(workspace, 'queue-worker', '--once', '--poll-interval', '0.1', timeout=120)['result']
    assert completed['processed'] == 1

    async def reconnect():
        async with client_for(workspace) as client:
            response = await call(client, 'get_workflow_result', execution_id=execution_id)
            assert response['result']['status'] == 'succeeded'
            assert response['result']['result_available']

    asyncio.run(reconnect())


def _linux_listeners(pid):
    process = Path('/proc') / pid
    sockets = set()
    for descriptor in (process / 'fd').iterdir():
        with suppress(FileNotFoundError):
            target = os.readlink(descriptor)
            if target.startswith('socket:['):
                sockets.add(target[8:-1])
    listeners = []
    for name in ('tcp', 'tcp6'):
        for row in (process / 'net' / name).read_text(encoding='ascii').splitlines()[1:]:
            fields = row.split()
            if fields[3] == '0A' and fields[9] in sockets:
                listeners.append(row)
    return listeners


@pytest.mark.skipif(not (sys.platform.startswith('linux') or (
    os.name == 'nt' and shutil.which('netstat') is not None
)), reason='Linux procfs or Windows netstat is required for process-level port observation')
def test_mcp_stdio_process_has_no_listening_tcp_port(workspace):
    pidfile = workspace / 'mcp-server.pid'
    script = ('import os,sys,pathlib;'
              'pathlib.Path(sys.argv[1]).write_text(str(os.getpid()));'
              'from flow_base.cli import main;'
              'raise SystemExit(main(sys.argv[2:]))')

    async def inspect():
        params = StdioServerParameters(command=sys.executable,
            args=['-c', script, str(pidfile), '--workspace', str(workspace), 'mcp-stdio'])
        async with Client(params) as client:
            await client.list_tools()
            pid = pidfile.read_text(encoding='utf-8').strip()
            if sys.platform.startswith('linux'):
                assert await asyncio.to_thread(_linux_listeners, pid) == []
                return
            observed = await asyncio.to_thread(subprocess.run, ['netstat', '-ano', '-p', 'tcp'],
                                      capture_output=True, text=True, check=True)
            rows = [line for line in observed.stdout.splitlines()
                    if line.strip().split()[-1:] == [pid] and 'LISTEN' in line.upper()]
            assert rows == []

    asyncio.run(inspect())
