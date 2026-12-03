"""Record comparable provider prompt-cache metrics without storing prompt content."""

from __future__ import annotations

import json
import re
from contextlib import closing
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from time import perf_counter_ns

from ..dynamic_tools.contracts import canonical_json, fingerprint
from ..runtime import FlowError
from ..usage import normalize_usage, number

_SOURCE = {"openai_responses", "anthropic_messages", "opaque_host"}
_STRATEGIES = {"mutable_top_level", "fixed_mcp", "append_only"}
_TOKEN_PROVENANCE = {"provider_reported", "estimated", "unavailable"}
_MAX_COUNT = (1 << 53) - 1
_REF = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
_HASH = re.compile(r"[a-f0-9]{64}")


def _count(value):
    result = number(value)
    return result if result is not None and result <= _MAX_COUNT else None


def normalize_prompt_usage(source, raw):
    if source not in _SOURCE:
        raise FlowError("INVALID_CONFIGURATION", "未支援這種模型用量來源。")
    usage = raw if isinstance(raw, dict) else {}
    created = None
    if source == "openai_responses":
        fields = normalize_usage(
            {
                name: usage[name]
                for name in ("input_tokens", "input_tokens_details", "output_tokens")
                if name in usage
            }
        )
    elif source == "anthropic_messages":
        base = {
            name: _count(usage.get(name))
            for name in (
                "input_tokens",
                "cache_read_input_tokens",
                "cache_creation_input_tokens",
                "output_tokens",
            )
        }
        created = base["cache_creation_input_tokens"]
        fields = normalize_usage(base)
    else:
        fields = normalize_usage(None)
    total, cached, missed = (
        _count(fields[key]) for key in ("input_total", "input_cached", "input_uncached")
    )
    if total is None:
        missed = None
    return {
        "input_tokens": total,
        "cached_input_tokens": cached,
        "uncached_input_tokens": missed,
        "cache_creation_tokens": created,
        "output_tokens": _count(fields["output"]),
        "cache_hit_ratio": cached / total if total and cached is not None else None,
    }


class StreamingTiming:
    """A trusted streamer supplies text deltas or reports a tool event without retaining content."""

    def __init__(self, *, now=perf_counter_ns):
        self._now = now
        self._started = now()
        self._first_text = self._first_tool = None

    def text_delta(self, value):
        if value and self._first_text is None:
            self._first_text = self._now()

    def tool_event(self):
        if self._first_tool is None:
            self._first_tool = self._now()

    def summary(self):
        def elapsed(value):
            return (
                (value - self._started) // 1_000_000
                if value is not None and value >= self._started
                else None
            )

        return {
            "time_to_first_token_ms": elapsed(self._first_text),
            "time_to_first_tool_ms": elapsed(self._first_tool),
            "elapsed_ms": elapsed(self._now()),
        }


def _estimate(source, usage, pricing, observed_at):
    if (
        not isinstance(pricing, dict)
        or not isinstance(pricing.get("version"), str)
        or not pricing["version"]
    ):
        return None, None
    try:
        effective = datetime.fromisoformat(pricing["effective_at"])
    except (KeyError, TypeError, ValueError):
        return None, None
    if effective.tzinfo is None or effective > observed_at:
        return None, None
    regular, read, write = (
        _count(pricing.get(key)) for key in ("regular", "read", "write")
    )
    total = usage["input_tokens"]
    cached = usage["cached_input_tokens"]
    created = usage["cache_creation_tokens"] if source == "anthropic_messages" else 0
    if (
        total is None
        or cached is None
        or created is None
        or regular is None
        or read is None
        or (created and write is None)
    ):
        return None, None
    estimate = (
        Decimal(
            cached * (regular - read)
            + created * (regular - (regular if write is None else write))
        )
        / 1_000_000
    )
    return int(estimate.quantize(Decimal(1), rounding=ROUND_HALF_EVEN)), fingerprint(
        pricing
    )


def _time(value):
    try:
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
        if not isinstance(parsed, datetime) or parsed.tzinfo is None:
            raise ValueError("timezone")
        return parsed.astimezone(UTC)
    except (ValueError, OverflowError) as error:
        raise FlowError(
            "INVALID_CONFIGURATION", "請使用含時區的 ISO 8601 觀測日期。"
        ) from error


class PromptCacheStore:
    def __init__(self, workspace):
        self.runtime = workspace.runtime

    def record(
        self,
        source,
        request_ref,
        strategy,
        *,
        observed_at,
        usage=None,
        timing=None,
        tools=None,
        session_id=None,
        epoch=None,
        pricing=None,
        reported_cost_micro_usd=None,
    ):
        if (
            source not in _SOURCE
            or strategy not in _STRATEGIES
            or not isinstance(request_ref, str)
            or not _REF.fullmatch(request_ref)
        ):
            raise FlowError(
                "INVALID_CONFIGURATION", "需要可識別的用量來源、請求及工具載入方式。"
            )
        timestamp = _time(observed_at)
        now = datetime.now(UTC)
        oldest = now - timedelta(days=30)
        if timestamp < oldest or timestamp > now + timedelta(minutes=5):
            raise FlowError("INVALID_CONFIGURATION", "觀測日期超過目前保存範圍。")
        if (session_id is None) != (epoch is None) or (
            session_id is not None
            and (
                not isinstance(session_id, str)
                or not re.fullmatch(r"[a-f0-9]{32}", session_id)
                or not _count(epoch)
            )
        ):
            raise FlowError("INVALID_CONFIGURATION", "需要相符的工具會話及快照版次。")
        normalized = normalize_prompt_usage(source, usage)
        elapsed = timing or {}
        hints = tools or {}
        provenance = hints.get("tool_schema_provenance", "unavailable")
        if provenance not in _TOKEN_PROVENANCE:
            raise FlowError("INVALID_CONFIGURATION", "缺少可查證的工具定義用量標記。")
        schema_tokens = (
            _count(hints.get("tool_schema_tokens"))
            if provenance != "unavailable"
            else None
        )
        counter = hints.get("tool_schema_counter")
        if provenance == "estimated" and (
            not isinstance(counter, str) or not _REF.fullmatch(counter)
        ):
            raise FlowError(
                "INVALID_CONFIGURATION", "工具定義用量估算需要計數器名稱與版本。"
            )
        cache_savings, price_hash = _estimate(source, normalized, pricing, timestamp)
        hash_value = hints.get("tool_schema_hash")
        evidence = {
            **normalized,
            "time_to_first_token_ms": _count(elapsed.get("time_to_first_token_ms")),
            "time_to_first_tool_ms": _count(elapsed.get("time_to_first_tool_ms")),
            "elapsed_ms": _count(elapsed.get("elapsed_ms")),
            "tool_schema_tokens": schema_tokens,
            "tool_schema_provenance": provenance
            if schema_tokens is not None
            else "unavailable",
            "tool_schema_counter": counter
            if provenance == "estimated" and schema_tokens is not None
            else None,
            "tool_schema_hash": hash_value
            if isinstance(hash_value, str) and _HASH.fullmatch(hash_value)
            else None,
            "tool_schema_mutation_count": _count(
                hints.get("tool_schema_mutation_count")
            ),
            "deferred_tool_load_count": _count(hints.get("deferred_tool_load_count")),
            "estimated_cache_savings_micro_usd": cache_savings,
            "pricing_sha256": price_hash,
            "reported_cost_micro_usd": _count(reported_cost_micro_usd)
            if source != "opaque_host"
            else None,
        }
        encoded = canonical_json(evidence)
        request_hash = fingerprint([source, request_ref])
        self.runtime.initialize(recover_runs=False)
        with closing(self.runtime.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            binding = (session_id, epoch, strategy, timestamp.isoformat(), encoded)
            prior = db.execute(
                """SELECT session_id, epoch, strategy, observed_at, evidence_json FROM prompt_cache_evidence
                WHERE source_scope = ? AND request_sha256 = ?""",
                (source, request_hash),
            ).fetchone()
            if prior is not None:
                if tuple(prior) != binding:
                    raise FlowError(
                        "IDEMPOTENCY_CONFLICT", "原用量收據已綁定不同的模型請求證據。"
                    )
                return {"request_sha256": request_hash, **evidence}
            db.execute(
                """INSERT INTO prompt_cache_evidence (source_scope, request_sha256, session_id, epoch,
                strategy, observed_at, evidence_json) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (source, request_hash, *binding),
            )
            known = int(evidence["cache_hit_ratio"] is not None)
            db.execute(
                """INSERT INTO prompt_cache_daily (day, source_scope, strategy, request_count,
                known_usage_count, input_total, cache_read) VALUES (?, ?, ?, 1, ?, ?, ?)
                ON CONFLICT (day, source_scope, strategy) DO UPDATE SET request_count = request_count + 1,
                known_usage_count = known_usage_count + excluded.known_usage_count,
                input_total = input_total + excluded.input_total, cache_read = cache_read + excluded.cache_read""",
                (
                    timestamp.date().isoformat(),
                    source,
                    strategy,
                    known,
                    evidence["input_tokens"] if known else 0,
                    evidence["cached_input_tokens"] if known else 0,
                ),
            )
            db.execute(
                "DELETE FROM prompt_cache_evidence WHERE observed_at < ?",
                (oldest.isoformat(),),
            )
            db.execute(
                "DELETE FROM prompt_cache_daily WHERE day < ?",
                ((now - timedelta(days=90)).date().isoformat(),),
            )
        return {"request_sha256": request_hash, **evidence}

    def diagnose(self, *, session_id=None, since=None, until=None):
        end = _time(until) if until is not None else datetime.now(UTC)
        start = _time(since) if since is not None else end - timedelta(days=30)
        if end <= start or (
            session_id is not None and not re.fullmatch(r"[a-f0-9]{32}", session_id)
        ):
            raise FlowError("INVALID_CONFIGURATION", "請提供有效的會話及診斷時間區間。")

        def query(db):
            if db.execute("PRAGMA user_version").fetchone()[0] < 13:
                return {"items": [], "daily": []}
            rows = db.execute(
                """SELECT source_scope, request_sha256, session_id, epoch, strategy, observed_at, evidence_json
                FROM prompt_cache_evidence WHERE observed_at >= ? AND observed_at < ? AND (? IS NULL OR session_id = ?)
                ORDER BY observed_at, request_sha256 LIMIT 1001""",
                (start.isoformat(), end.isoformat(), session_id, session_id),
            )
            items = [dict(row) for row in rows]
            for item in items:
                item["measurement"] = json.loads(item.pop("evidence_json"))
            daily = (
                []
                if session_id
                else [
                    dict(row)
                    for row in db.execute(
                        """SELECT * FROM prompt_cache_daily WHERE day >= ?
                AND day <= ? ORDER BY day, source_scope, strategy""",
                        (start.date().isoformat(), end.date().isoformat()),
                    )
                ]
            )
            return {"items": items, "daily": daily}

        observed = self.runtime.read_state(query)
        if observed.code not in {None, "DB_NOT_INITIALIZED"}:
            raise FlowError(observed.code, "目前無法讀取模型快取用量證據。")
        data = observed.value or {"items": [], "daily": []}
        rows = data["items"][:1000]
        count = len(rows)
        known = [
            row["measurement"]
            for row in rows
            if row["measurement"]["cache_hit_ratio"] is not None
        ]
        total = sum(row["input_tokens"] for row in known)
        return {
            "request_count": count,
            "usage_coverage": len(known) / count if count else None,
            "cache_hit_ratio": sum(row["cached_input_tokens"] for row in known) / total
            if total
            else None,
            "items": rows,
            "daily": data["daily"],
            "truncated": len(data["items"]) > 1000,
        }
