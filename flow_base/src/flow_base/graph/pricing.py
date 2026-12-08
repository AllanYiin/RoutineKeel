"""Trusted rate observations for workflow review and runtime approval."""

import re
from datetime import UTC, datetime
from urllib.parse import urlsplit, urlunsplit

from ..runtime import FlowError, digest


def is_dispatch_profile_digest(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def pricing_observation(record):
    pricing = record.get("pricing")
    if pricing is None:
        return {"status": "unknown"} if record.get("payment_required") is True else None
    try:
        observed = datetime.fromisoformat(pricing["observed_at"])
        expires = datetime.fromisoformat(pricing["expires_at"])
        source = urlsplit(pricing["source"])
        charge = pricing["unit_amount_microunits"]
        maximum = pricing.get("maximum_charge_microunits")
        dispatch_profile = pricing.get("dispatch_profile_sha256")
        values = {key: pricing[key] for key in ("currency", "unit", "plan")}
        if (
            observed.tzinfo is None
            or expires.tzinfo is None
            or expires <= observed
            or source.scheme != "https"
            or not source.hostname
            or source.username is not None
            or type(charge) is not int
            or charge <= 0
            or (maximum is not None and (type(maximum) is not int or maximum <= 0))
            or (dispatch_profile is not None and not is_dispatch_profile_digest(dispatch_profile))
            or any(
                not isinstance(value, str) or not 0 < len(value) <= 100
                for value in values.values()
            )
        ):
            raise ValueError("invalid pricing observation")
        result = {
            **values,
            "unit_amount_microunits": charge,
            "source": urlunsplit((source.scheme, source.netloc, source.path, "", "")),
            "observed_at": observed.astimezone(UTC).isoformat(),
            "expires_at": expires.astimezone(UTC).isoformat(),
            **({"maximum_charge_microunits": maximum} if maximum is not None else {}),
            **({"dispatch_profile_sha256": dispatch_profile} if dispatch_profile is not None else {}),
        }
        return {**result, "status": "observed", "pricing_sha256": digest(result)}
    except (KeyError, TypeError, ValueError, AttributeError):
        return {"status": "unknown"}


def current_codex_price(workspace, binding):
    """Read the owning tool's current quote independently of the installed binding."""
    from .capabilities import live_tool

    try:
        record = live_tool(workspace, binding["tool"], binding["version"])
    except FlowError:
        return {"status": "unknown"}
    for key in ("source_id", "provider_tool", "host_transport"):
        if record.get(key) != binding.get(key):
            return {"status": "unknown"}
    return pricing_observation(record) or {"status": "unknown"}


def require_current_price(scope):
    pricing = scope.get("pricing")
    if pricing is None:
        return
    cost_limit = _maximum(scope)
    now = datetime.now(UTC)
    if (
        pricing["status"] != "observed"
        or type(cost_limit) is not int
        or cost_limit <= 0
        or not datetime.fromisoformat(pricing["observed_at"])
        <= now
        < datetime.fromisoformat(pricing["expires_at"])
    ):
        raise FlowError(
            "PRICING_CONFIRMATION_REQUIRED",
            "請先更新此步驟的有效費率及本次派送金額上限。",
            node=scope["node_id"],
            tool=scope["tool"],
        )


def _maximum(scope):
    pricing = scope["pricing"]
    maximum = pricing.get("maximum_charge_microunits")
    if maximum is None and pricing.get("currency") == "USD":
        maximum = (scope.get("resources") or {}).get("cost_micro_usd")
    return maximum


def quote_settled(scope, usage):
    pricing = scope.get("pricing")
    if not pricing:
        return True
    actual = usage.get("billing_microunits")
    if actual is None and pricing.get("currency") == "USD":
        actual = usage.get("cost_micro_usd")
    maximum = _maximum(scope)
    if type(actual) is not int or actual < 0 or type(maximum) is not int:
        raise FlowError(
            "PRICING_RECEIPT_REQUIRED", "請核對同一筆工具請求的原始費用回執。"
        )
    return actual <= maximum
