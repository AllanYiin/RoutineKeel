"""Check A2A discovery and task receipts using isolated synthetic data."""

from dataclasses import dataclass
from urllib.parse import urlsplit

from ..runtime import FlowError, digest

_STATES = {
    "TASK_STATE_SUBMITTED": ("pending", "get_task"),
    "TASK_STATE_WORKING": ("running", "get_task"),
    "TASK_STATE_INPUT_REQUIRED": ("needs_input", "provide_input"),
    "TASK_STATE_AUTH_REQUIRED": ("needs_authorization", "request_authorization"),
    "TASK_STATE_COMPLETED": ("complete", None),
    "TASK_STATE_FAILED": ("failed", None),
    "TASK_STATE_CANCELED": ("cancelled", None),
    "TASK_STATE_REJECTED": ("failed", None),
}


@dataclass(frozen=True)
class SyntheticAgent:
    source_id: str
    endpoint: str
    protocol_version: str
    card_sha256: str
    skills: tuple[str, ...]


def _identifier(value):
    return isinstance(value, str) and 0 < len(value) <= 200 and value.strip() == value


def inspect_fixture_card(card, *, source_id, endpoint, protocol_version):
    """Accept a card against the fixture's pinned source, protocol and endpoint."""
    if not all(_identifier(value) for value in (source_id, endpoint, protocol_version)):
        raise FlowError("INVALID_CONFIGURATION", "合成代理的來源、端點與版本須先固定。")
    try:
        address = urlsplit(endpoint)
    except ValueError as exc:
        raise FlowError(
            "INVALID_CONFIGURATION", "合成代理須提供可核對的 HTTPS 端點。"
        ) from exc
    if (
        address.scheme != "https"
        or not address.hostname
        or address.username
        or address.password
    ):
        raise FlowError("INVALID_CONFIGURATION", "合成代理須提供可核對的 HTTPS 端點。")
    interfaces = card.get("supportedInterfaces") if isinstance(card, dict) else None
    skills = card.get("skills") if isinstance(card, dict) else None
    if not isinstance(interfaces, list) or not any(
        isinstance(interface, dict)
        and interface.get("url") == endpoint
        and interface.get("protocolVersion") == protocol_version
        for interface in interfaces
    ):
        raise FlowError("BINDING_STALE", "合成 Agent Card 的端點或版本與範圍不符。")
    if not isinstance(skills, list) or not 1 <= len(skills) <= 128:
        raise FlowError(
            "INVALID_CONFIGURATION", "合成 Agent Card 沒有可核對的技能清單。"
        )
    names = tuple(
        skill.get("id") if isinstance(skill, dict) else None for skill in skills
    )
    if any(not _identifier(name) for name in names) or len(set(names)) != len(names):
        raise FlowError("INVALID_CONFIGURATION", "合成代理的技能名稱缺少或重複。")
    return SyntheticAgent(source_id, endpoint, protocol_version, digest(card), names)


def fixture_task_scope(agent, *, skill_id, operation_id, permission_scope_hash):
    if (
        skill_id not in agent.skills
        or not _identifier(operation_id)
        or not _identifier(permission_scope_hash)
    ):
        raise FlowError(
            "INVALID_CONFIGURATION", "合成委派需要已觀測的技能及具名的操作授權範圍。"
        )
    return digest(
        [
            agent.source_id,
            agent.endpoint,
            agent.protocol_version,
            agent.card_sha256,
            skill_id,
            operation_id,
            permission_scope_hash,
        ]
    )


def observe_fixture_task(scope_hash, task_id, receipt):
    """Map one scoped observation. A missing reply keeps the original task pending reconciliation."""
    if not _identifier(scope_hash) or not _identifier(task_id):
        raise FlowError("INVALID_CONFIGURATION", "合成委派須保存原任務及操作範圍。")
    base = {"scope_hash": scope_hash, "task_id": task_id, "evidence_kind": "synthetic"}
    if receipt is None:
        return {**base, "status": "reconcile_required", "next_action": "get_task"}
    task = receipt.get("task") if isinstance(receipt, dict) else None
    if (
        not isinstance(task, dict)
        or receipt.get("scope_hash") != scope_hash
        or task.get("id") != task_id
    ):
        raise FlowError("REVISION_CONFLICT", "合成任務回執不屬於原任務或已核對的範圍。")
    details = task.get("status")
    state = details.get("state") if isinstance(details, dict) else None
    if not isinstance(state, str) or state not in _STATES:
        raise FlowError("INVALID_CONFIGURATION", "合成代理回傳的任務狀態未獲支援。")
    status, next_action = _STATES[state]
    observation = {**base, "status": status, "next_action": next_action}
    if status == "complete":
        artifacts = task.get("artifacts")
        if (
            not isinstance(artifacts, list)
            or not artifacts
            or not all(
                isinstance(artifact, dict) and _identifier(artifact.get("artifactId"))
                for artifact in artifacts
            )
        ):
            raise FlowError("INVALID_CONFIGURATION", "已完成的合成任務須有具名成果。")
        names = [artifact["artifactId"] for artifact in artifacts]
        if len(set(names)) != len(names):
            raise FlowError("INVALID_CONFIGURATION", "合成任務的成果識別須唯一。")
        observation["artifacts_sha256"] = digest(artifacts)
    return observation
