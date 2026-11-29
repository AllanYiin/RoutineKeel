"""Share an observed provider Retry-After window within one workspace."""

import math
import re
import time
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError

from ..runtime import FlowError, atomic_json, digest, read_json


def _rate_scope(settings):
    return digest(["provider-retry-after", settings.endpoint, settings.api_key_env])


def _retry_at(error, observed_at):
    if not isinstance(error, HTTPError) or error.code != 429 or error.headers is None:
        return None
    raw = error.headers.get("Retry-After")
    if not isinstance(raw, str) or not 0 < len(raw) <= 80:
        return None
    raw = raw.strip()
    if re.fullmatch(r"[0-9]{1,9}", raw):
        return observed_at + int(raw)
    try:
        date = parsedate_to_datetime(raw)
        return date.timestamp() if date.tzinfo is not None else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _read_deadline(path):
    try:
        result = read_json(path)
    except FileNotFoundError:
        return None
    except ValueError as error:
        raise FlowError("SCHEMA_MISMATCH", "供應商退避收據內容不符。") from error
    deadline = result.get("retry_at") if isinstance(result, dict) else None
    if type(deadline) not in (int, float) or not math.isfinite(deadline):
        raise FlowError("SCHEMA_MISMATCH", "供應商退避收據內容不符。")
    return deadline


def check_provider_cooldown(runtime, settings):
    scope = _rate_scope(settings)
    deadline = _read_deadline(runtime.home / "provider_cooldowns" / (scope + ".json"))
    if deadline is None:
        return
    remaining = deadline - time.time()
    if remaining > 0:
        raise FlowError("LLM_RATE_LIMITED", "相同供應商範圍仍在 Retry-After 等候期。",
                        scope_fingerprint=scope, retry_after_seconds=math.ceil(remaining))


def record_provider_cooldown(runtime, settings, error):
    observed_at = time.time()
    deadline = _retry_at(error, observed_at)
    if deadline is None or deadline <= observed_at:
        return
    scope = _rate_scope(settings)
    path = runtime.home / "provider_cooldowns" / (scope + ".json")
    with runtime.state_lock("provider-retry-after:" + scope, timeout=5):
        previous = _read_deadline(path)
        if previous is None or deadline > previous:
            atomic_json(path, {"scope_fingerprint": scope, "status_code": 429,
                               "observed_at": observed_at, "retry_at": deadline})
