"""Exercise managed OpenAI and Anthropic payloads using re-opened local snapshots."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from flow_base.adapters.prompt_tool_loading import HostToolCapabilities
from flow_base.core.service import WorkflowService
from flow_base.dynamic_tools.session import SessionOwner
from flow_base.runtime import FlowError
from test_graph_builder import data_graph, import_graph
from test_workflow_tool_registry import _copier, _enable


def _fixture(workspace):
    registry = WorkflowService(workspace).workflow_tools
    _, manifest = _copier(workspace)
    copier = _enable(registry, f"ai_flow02@{manifest['version']}")["tool_ref"]
    service, draft, resolution = import_graph(workspace, data_graph())
    build = service.install_workflow(draft_id=draft, resolution=resolution)
    service.install_workflow(
        draft_id=draft, build_id=build["build_id"], install_hash=build["install_hash"]
    )
    graph = _enable(registry, "graph_copy@1.0.0")["tool_ref"]
    return service.prompt_tool_loader, copier, graph


def _host(provider):
    return HostToolCapabilities(
        "controlled-fixture",
        "1.0",
        "captured-request",
        "local-fixture",
        "fixture-model",
        provider,
        True,
        True,
        True,
        "captured-fixture-capability",
    )


def _body(provider):
    if provider == "openai_responses":
        history = "input"
        core = {
            "type": "function",
            "name": "search_workflow_tools",
            "parameters": {"type": "object"},
        }
        setup = {"instructions": "Fixture testing."}
    else:
        history = "messages"
        core = {"name": "search_workflow_tools", "input_schema": {"type": "object"}}
        setup = {"system": "Fixture testing.", "betas": ["inline-tools-2026-09-15"]}
    return history, {
        "model": "fixture-model",
        "tools": [core],
        history: [{"role": "user", "content": "Start."}],
        **setup,
    }


def _ack(identifier, outcome="confirmed"):
    return {"provider_request_ref": identifier, "outcome": outcome}


@pytest.mark.parametrize("provider", ["openai_responses", "anthropic_messages"])
def test_append_preserves_prefix_history_and_reopens_snapshot(workspace, provider):
    loader, copier, graph = _fixture(workspace)
    host = _host(provider)
    owner = SessionOwner("local-session", "a" * 40)
    history, body = _body(provider)
    key = loader.begin(owner, host, body)
    request1 = loader.prepare(owner, key, host, "request1", body, [copier])
    assert request1.body["tools"] == body["tools"] and request1.body["stream"] is True
    assert request1.body[history][:-1] == body[history]
    appended = request1.body[history][-1]
    if provider == "openai_responses":
        assert (
            appended["type"] == "additional_tools"
            and appended["tools"][0]["name"] == copier
        )
    else:
        assert appended["content"][0]["tool"]["definition"]["name"] == copier
    modified = replace(request1, body={**request1.body, "tools": []})
    with pytest.raises(FlowError):
        loader.mark_dispatched(owner, key, host, modified)
    assert loader.mark_dispatched(owner, key, host, request1)
    assert not loader.mark_dispatched(owner, key, host, request1)
    with pytest.raises(FlowError) as unsettled:
        loader.prepare(owner, key, host, "request2", request1.body, [graph])
    assert unsettled.value.code == "TOOL_APPEND_RECONCILE_REQUIRED"
    loader.settle(owner, key, host, "request1", _ack("response1"), accepted=True)
    account = loader.record_cache_usage(
        owner,
        key,
        host,
        "request1",
        _ack("response1"),
        observed_at=datetime.now(UTC) - timedelta(milliseconds=10),
        timing={"time_to_first_token_ms": 11},
    )
    assert account["deferred_tool_load_count"] == 1
    assert account["tool_schema_mutation_count"] == 0
    assert account["cache_hit_ratio"] is None

    reopened = WorkflowService(workspace).prompt_tool_loader
    snapshot = reopened.resume(owner, key, host)
    assert [item["state"] for item in snapshot["appends"]] == ["confirmed"]
    with pytest.raises(FlowError) as foreign:
        reopened.resume(SessionOwner("another-host", "b" * 40), key, host)
    assert foreign.value.code == "TOOL_SESSION_UNVERIFIED"
    next_body = {
        **request1.body,
        history: [*request1.body[history], {"role": "user", "content": "Next tool."}],
    }
    request2 = reopened.prepare(
        owner, key, host, "request2", next_body, [copier, graph]
    )
    assert request2.body[history][:-1] == next_body[history]
    assert (
        reopened.prepare(owner, key, host, "request2", next_body, [copier, graph])
        == request2
    )
    assert reopened.mark_dispatched(owner, key, host, request2)
    reopened.settle(owner, key, host, "request2", _ack("response2"), accepted=True)
    appends = reopened.resume(owner, key, host)["appends"]
    assert [item["tool_ref"] for item in appends] == [copier, graph]
    assert appends[1]["previous_sha256"] == appends[0]["item_sha256"]
    stale = {
        **next_body,
        history: [
            {**next_body[history][0], "content": "Edited history."},
            *next_body[history][1:],
        ],
    }
    assert (
        reopened.prepare(owner, key, host, "edited", stale, []).fallback_reason
        == "TOOL_PREFIX_CHANGED"
    )
    fresh = reopened.begin(owner, host, body, replacing=key)
    assert fresh.session_id == key.session_id and fresh.epoch == key.epoch + 1
    assert reopened.resume(owner, key, host)["closed_at"]
    assert reopened.resume(owner, fresh, host)["appends"] == []


def test_unverified_host_and_rejected_append_preserve_safe_fallback(workspace):
    loader, copier, _ = _fixture(workspace)
    owner = SessionOwner("fallback-fixture", "c" * 40)
    host = _host("openai_responses")
    history, body = _body(host.provider)
    key = loader.begin(owner, host, body)
    unknown = replace(host, owns_request=False, evidence_ref=None)
    fallback = loader.prepare(owner, key, unknown, "opaque", body, [copier])
    assert fallback.mode == "fixed_mcp" and fallback.body is None
    request = loader.prepare(owner, key, host, "request1", body, [copier])
    loader.mark_dispatched(owner, key, host, request)
    with pytest.raises(FlowError):
        loader.settle(
            owner, key, host, "request1", _ack("response1", "timeout"), accepted=False
        )
    loader.settle(
        owner,
        key,
        host,
        "request1",
        _ack("rejection1", "rejected_before_dispatch"),
        accepted=False,
    )
    fresh = loader.prepare(owner, key, host, "request2", body, [copier])
    assert fresh.body[history] == request.body[history]
    assert [item["state"] for item in loader.resume(owner, key, host)["appends"]] == [
        "rejected",
        "pending",
    ]


def test_revocation_before_model_send_rejects_pending_tool_definition(workspace):
    loader, copier, _ = _fixture(workspace)
    registry = WorkflowService(workspace).workflow_tools
    owner = SessionOwner("revocation-fixture", "d" * 40)
    host = _host("openai_responses")
    _, body = _body(host.provider)
    key = loader.begin(owner, host, body)
    prepared = loader.prepare(owner, key, host, "request1", body, [copier])
    activations = registry.list_exposures()["items"]
    record = next(item for item in activations if item["tool_ref"] == copier)
    registry.deactivate(copier, record["record_version"], "local-fixture")
    assert not loader.mark_dispatched(owner, key, host, prepared)
    assert loader.resume(owner, key, host)["appends"][0]["state"] == "rejected"


def test_openai_format_changes_are_not_classified_as_append_only(workspace):
    loader, copier, _ = _fixture(workspace)
    host = _host("openai_responses")
    owner = SessionOwner("format-fixture", "f" * 40)
    _, template = _body(host.provider)
    original = {**template, "text": {"format": {"type": "text"}}}
    changed = {**original, "text": {"format": {"type": "json_object"}}}
    key = loader.begin(owner, host, original)
    fallback = loader.prepare(owner, key, host, "changed-format", changed, [copier])
    assert (fallback.mode, fallback.body, fallback.fallback_reason) == (
        "fixed_mcp",
        None,
        "TOOL_PREFIX_CHANGED",
    )
    prepared = loader.prepare(owner, key, host, "original-format", original, [copier])
    assert prepared.body["text"] == original["text"]
    with pytest.raises(FlowError):
        loader.mark_dispatched(
            owner,
            key,
            host,
            replace(prepared, body={**prepared.body, "text": changed["text"]}),
        )
    assert loader.mark_dispatched(owner, key, host, prepared)


@pytest.mark.parametrize(
    "invalid_tail",
    [
        {"role": "assistant", "content": "Previous answer."},
        {
            "role": "assistant",
            "content": [
                {"type": "tool_use", "id": "toolu_1", "name": "lookup", "input": {}}
            ],
        },
        {
            "role": "assistant",
            "content": [
                {
                    "type": "web_search_tool_result",
                    "tool_use_id": "srvtoolu_1",
                    "content": [],
                }
            ],
        },
    ],
    ids=["completed-assistant", "awaiting-tool-result", "paused-server-tool"],
)
def test_anthropic_checks_append_boundary_without_staging_a_request(
    workspace, invalid_tail
):
    loader, copier, _ = _fixture(workspace)
    host = _host("anthropic_messages")
    owner = SessionOwner("anthropic-placement-fixture", "a" * 40)
    history, body = _body(host.provider)
    key = loader.begin(owner, host, body)
    blocked = {**body, history: [*body[history], invalid_tail]}
    fallback = loader.prepare(owner, key, host, "mid-assistant", blocked, [copier])
    assert (fallback.mode, fallback.body, fallback.fallback_reason) == (
        "fixed_mcp",
        None,
        "TOOL_APPEND_POSITION_UNSUPPORTED",
    )
    assert loader.resume(owner, key, host)["appends"] == []
    boundary = {
        **body,
        history: [
            *body[history],
            {"role": "system", "content": "Trusted host context."},
        ],
    }
    prepared = loader.prepare(owner, key, host, "user-boundary", boundary, [copier])
    assert prepared.body[history][:-1] == boundary[history]
    assert prepared.body[history][-1]["role"] == "system"
    assert loader.mark_dispatched(owner, key, host, prepared)
