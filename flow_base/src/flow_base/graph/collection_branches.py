"""Durable branch identity and ordered dispatch within a single collection item."""

from ..blueprints.source import require
from ..runtime import digest


def prepare_branches(item, aliases):
    branches = {}
    for alias in aliases:
        identity = digest([item["id"], alias])
        branches[alias] = {
            "id": identity,
            "child_session": "job_" + identity[:32],
            "attempt": 0,
            "status": "pending",
        }
    item["branches"] = branches


def active_work(item):
    alias = item.get("active_branch")
    return item["branches"][alias] if alias is not None else item


def next_branch(item, aliases):
    return next(
        (
            alias
            for alias in aliases
            if item["branches"][alias]["status"] == "pending"
            or "retry_at" in item["branches"][alias]
        ),
        None,
    )


def branch_for_retry(item, alias):
    choices = [
        (name, branch)
        for name, branch in item["branches"].items()
        if branch["status"] == "failed" and (alias is None or alias == name)
    ]
    require(len(choices) == 1, "請指定一個已失敗的集合分支")
    return choices[0][1]


def update_branch_item(item, aliases, stopped):
    next_alias = next_branch(item, aliases)
    if next_alias is not None and not stopped:
        item["status"] = "ready"
        return
    branches = item["branches"]
    outputs = {
        alias: branches[alias]["result"]
        for alias in aliases
        if branches[alias]["status"] == "complete"
    }
    item.update(
        result=outputs,
        result_hash=digest(outputs),
        status="complete" if len(outputs) == len(aliases) else "failed",
    )
    if item["status"] == "failed":
        item["error"] = "CHILD_FAILED"
