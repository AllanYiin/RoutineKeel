"""Observe host-authorized MCP tools without invoking them."""

import asyncio
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from filelock import FileLock, Timeout

from ..graph.capabilities import unavailable
from ..graph.portable import (
    binding_batch_enabled,
    binding_batch_rollback,
    binding_slots,
)
from ..outputs import reject_links
from ..runtime import FlowError, atomic_json, digest


async def observe_tools(client, grants, *, validity_seconds=300, source_id=None, routes=None,
                        launch_hash=None, deadline=None, allow_partial=False, page_requested=None):
    """grants belong to the embedding host; no blueprint input can add an entry."""
    if not 1 <= validity_seconds <= 3600:
        raise ValueError("invalid observation lifetime")
    server = client.server_info
    if not server or not server.version:
        unavailable("宿主未提供可核對的服務版本。")
    if source_id is not None and (not isinstance(source_id, str) or not 1 <= len(source_id) <= 200):
        raise ValueError("invalid inventory source identifier")
    routes = {} if routes is None else routes
    if not isinstance(routes, dict) or (
        routes
        and (
            source_id is None
            or not routes.keys() <= grants.keys()
            or not all(
                isinstance(route, str) and 1 <= len(route) <= 200 for route in routes.values()
            )
        )
    ):
        raise ValueError("invalid host tool routes")
    tools = {}
    cursor = None
    seen = set()
    partial = False
    while True:
        try:
            if page_requested is not None:
                page_requested()
            async with asyncio.timeout_at(deadline):
                page = await client.list_tools(cursor=cursor, cache_mode="bypass")
        except (ConnectionError, TimeoutError):
            if not allow_partial or cursor is None:
                raise
            partial = True
            break
        for tool in page.tools:
            if tool.name not in grants:
                continue
            facts = tool.model_dump(mode="json", by_alias=True, exclude_none=True)
            observed = {
                "server": server.name,
                "version": server.version,
                "tool": tool.name,
                "input_schema": facts["inputSchema"],
                "output_schema": facts.get("outputSchema"),
            }
            route = routes.get(tool.name, tool.name)
            if route in tools:
                unavailable("宿主能力清冊回傳重複工具：" + route)
            identity = [source_id, route, observed]
            if launch_hash is not None:
                identity.insert(2, launch_hash)
            tools[route] = {
                **grants[tool.name],
                **observed,
                "tool": route,
                "receipt_id": digest(observed if source_id is None else identity),
                "observed": "tools/list",
                "available": True,
            }
            if source_id is not None:
                tools[route].update(source_id=source_id, provider_tool=tool.name)
        cursor = page.next_cursor
        if cursor is None:
            break
        if cursor in seen or len(seen) >= 128:
            unavailable("工具清冊分頁無法收束。")
        seen.add(cursor)
    now = datetime.now(UTC)
    expires = now + timedelta(seconds=min(validity_seconds, 15) if partial else validity_seconds)
    return {
        "version": 1,
        "observed_at": now.isoformat(),
        "expires_at": expires.isoformat(),
        "tools": tools,
        **({"status": "partial"} if partial else {}),
    }


def merge_tool_observations(*catalogs):
    """Combine observations after the host has assigned distinct dispatch routes."""
    now = datetime.now(UTC)
    tools, expiry = {}, None
    for catalog in catalogs:
        expires = datetime.fromisoformat(catalog["expires_at"])
        if catalog["version"] != 1 or expires.tzinfo is None or expires <= now:
            unavailable("請以目前有效的連線觀測合併工具清冊。")
        overlapping = tools.keys() & catalog["tools"].keys()
        if overlapping:
            unavailable("宿主須為同名工具指定不同派送名稱：" + ", ".join(sorted(overlapping)))
        tools.update(catalog["tools"])
        expiry = expires if expiry is None else min(expiry, expires)
    if expiry is None:
        raise ValueError("at least one host inventory is required")
    return {
        "version": 1,
        "observed_at": now.isoformat(),
        "expires_at": expiry.isoformat(),
        "tools": tools,
    }


@asynccontextmanager
async def source_client(source, directory, *, read_timeout_seconds):
    from mcp import Client, StdioServerParameters

    if source.get("transport", "stdio") == "stdio":
        launch = StdioServerParameters(command=source["command"], args=source.get("args", []), cwd=directory)
        async with Client(launch, read_timeout_seconds=read_timeout_seconds) as client:
            yield client
        return

    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared._httpx_utils import create_mcp_http_client

    headers = {}
    for header, variable in source.get("headers_from_env", {}).items():
        value = os.environ.get(variable)
        if not value or "\r" in value or "\n" in value:
            unavailable("已設定的遠端宿主來源缺少有效授權。", observation_status="unauthorized")
        headers[header] = value
    denied = False

    async def observe_authorization(response):
        nonlocal denied
        denied = denied or response.status_code in {401, 403}

    async with create_mcp_http_client(headers=headers) as http:
        http.event_hooks["response"].append(observe_authorization)
        transport = streamable_http_client(source["url"], http_client=http)
        try:
            async with Client(transport, read_timeout_seconds=read_timeout_seconds) as client:
                denied = False
                yield client
        except Exception:
            if denied:
                unavailable("遠端宿主來源拒絕目前授權。", observation_status="unauthorized")
            raise


def _source_error_status(error):
    if isinstance(error, BaseExceptionGroup):
        statuses = (_source_error_status(item) for item in error.exceptions)
        return "unauthorized" if "unauthorized" in statuses else "unavailable"
    if isinstance(error, FlowError) and error.details.get("observation_status") == "unauthorized":
        return "unauthorized"
    response = getattr(error, "response", None)
    return "unauthorized" if getattr(response, "status_code", None) in {401, 403} else "unavailable"


async def _observe_sources(sources, directory, *, reused=None):
    batch = binding_batch_enabled()
    slots = binding_slots() if batch else (1 if binding_batch_rollback() else max(1, len(sources)))
    available = asyncio.Semaphore(slots)
    page_counts = dict.fromkeys(sources, 0)

    async def observe(identifier, source):
        if identifier in (reused or {}):
            catalog = reused[identifier]
            return catalog, {"status": "current", "tool_count": len(catalog["tools"])}

        def count_page():
            page_counts[identifier] += 1

        try:
            async with available:
                # Leave time for the managed client's shutdown after a page times out.
                deadline = asyncio.get_running_loop().time() + 14 if batch else None
                async with asyncio.timeout(15), source_client(source, directory, read_timeout_seconds=8) as client:
                    catalog = await observe_source(client, identifier, source, deadline=deadline,
                                                   allow_partial=batch, page_requested=count_page)
                    return catalog, {"status": catalog.get("status", "current"), "tool_count": len(catalog["tools"])}
        except Exception as error:  # noqa: BLE001 - Isolate failures from independent providers.
            return None, {"status": _source_error_status(error), "tool_count": 0}

    peers = await asyncio.gather(*(observe(key, value) for key, value in sources.items()))
    by_source = dict(zip(sources, peers, strict=True))
    good = [catalog for catalog, _ in peers if catalog is not None]
    observations = {identifier: result for identifier, (_, result) in by_source.items()}
    metrics = {"source_refreshes": len(sources) - len(reused or {}), "list_requests": sum(page_counts.values()),
               "source_reuses": len(reused or {})}
    if not good:
        status = "unauthorized" if all(row["status"] == "unauthorized" for row in observations.values()) else "unavailable"
        return {"version": 1, "tools": {}, "status": status, "source_observations": observations,
                "observation_metrics": metrics,
                "expires_at": (datetime.now(UTC) + timedelta(seconds=15)).isoformat()}
    observation = merge_tool_observations(*good)
    observation["source_observations"] = observations
    observation["observation_metrics"] = metrics
    if batch:
        observation["source_cache"] = {
            identifier: {
                "fingerprint": digest([str(directory), sources[identifier]]),
                "observed_at": catalog["observed_at"],
                "expires_at": catalog["expires_at"],
            }
            for identifier, (catalog, result) in by_source.items()
            if catalog is not None and result["status"] == "current"
        }
    if len(good) != len(peers):
        observation["expires_at"] = (datetime.now(UTC) + timedelta(seconds=15)).isoformat()
    return observation


async def observe_source(client, identifier, source, *, deadline=None, allow_partial=False, page_requested=None):
    if source.get("transport", "stdio") == "stdio":
        launch = [source["command"], source.get("args", [])]
    else:
        launch = [source["transport"], source["url"], source.get("headers_from_env", {}), source.get("account_ref")]
    return await observe_tools(
        client, source["grants"], source_id=identifier, routes=source.get("routes"),
        launch_hash=digest(launch),
        deadline=deadline, allow_partial=allow_partial,
        page_requested=page_requested,
    )


def read_source_configuration(path):
    reject_links(path)
    config = _read_document(path)
    sources = config["sources"]
    if config["version"] != 1 or not isinstance(sources, dict) or not 1 <= len(sources) <= 12:
        raise ValueError("invalid sources")
    for key, source in sources.items():
        if not 1 <= len(key) <= 200 or not isinstance(source["grants"], dict):
            raise ValueError("invalid source")
        transport = source.get("transport", "stdio")
        if transport == "stdio" and Path(source["command"]).is_absolute():
            continue
        if transport != "streamable_http":
            raise ValueError("invalid source transport")
        if any(not isinstance(grant, dict) or grant.get("network") is False for grant in source["grants"].values()):
            raise ValueError("remote tools require network access")
        account = source.get("account_ref")
        if account is not None and (not isinstance(account, str) or not 1 <= len(account) <= 200):
            raise ValueError("invalid remote source account reference")
        url = urlsplit(source["url"])
        if (url.scheme != "https" or not url.hostname or url.username is not None
                or url.password is not None or url.query or url.fragment):
            raise ValueError("invalid remote source URL")
        headers = source.get("headers_from_env", {})
        if not isinstance(headers, dict) or not all(
            re.fullmatch(r"[A-Za-z0-9-]+", header)
            and header.lower() not in {"host", "content-length", "content-type", "accept", "mcp-session-id",
                                       "mcp-protocol-version", "transfer-encoding", "connection", "proxy-authorization"}
            and isinstance(variable, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", variable)
            for header, variable in headers.items()
        ) or len({name.casefold() for name in headers}) != len(headers):
            raise ValueError("invalid remote source header configuration")
    return config


def _read_document(path):
    with path.open("rb") as file:
        body = file.read(2 * 1024**2 + 1)
    if len(body) > 2 * 1024**2:
        raise ValueError("inventory exceeds limit")
    return json.loads(body)


def _reusable_sources(path, directory, sources):
    try:
        previous = _read_document(path)
        metadata = previous.get("source_cache", {})
        tools = previous["tools"]
        if not isinstance(metadata, dict) or not isinstance(tools, dict):
            return {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}

    instant = datetime.now(UTC)
    reusable = {}
    for identifier, source in sources.items():
        # Environment credentials cannot establish a reusable identity across
        # configuration generations.
        if source.get("headers_from_env"):
            continue
        row = metadata.get(identifier)
        try:
            if not isinstance(row, dict) or row["fingerprint"] != digest([str(directory), source]):
                continue
            if datetime.fromisoformat(row["expires_at"]) <= instant:
                continue
            recorded = {
                name: record for name, record in tools.items()
                if isinstance(record, dict) and record.get("source_id") == identifier
            }
            reusable[identifier] = {"version": 1, "tools": recorded, "observed_at": row["observed_at"],
                                    "expires_at": row["expires_at"]}
        except (KeyError, TypeError, ValueError):
            continue
    return reusable


def refresh_configured_inventory(configuration, cache):
    """Resolve a trusted launcher's sources and share the resulting short-lived snapshot."""
    def cached(config_hash):
        try:
            prior = _read_document(cache)
            expires_at = datetime.fromisoformat(prior["expires_at"])
            if prior["source_config_hash"] == config_hash and expires_at > datetime.now(UTC):
                return {**prior, "observation_metrics": {
                    "source_refreshes": 0, "list_requests": 0,
                    "source_reuses": len(prior.get("source_observations", {})),
                }}
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    try:
        config = read_source_configuration(configuration)
        sources = config["sources"]
        config_hash = digest(config)
        lock_path = cache.with_suffix(cache.suffix + ".lock")
        reject_links(cache)
        reject_links(lock_path)
        if prior := cached(config_hash):
            return prior
        with FileLock(lock_path, timeout=18):
            if digest(read_source_configuration(configuration)) != config_hash:
                raise ValueError("sources changed while waiting for inventory")
            if prior := cached(config_hash):
                return prior
            reusable = _reusable_sources(cache, configuration.parent, sources) if binding_batch_enabled() else None
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                observed = asyncio.run(_observe_sources(sources, configuration.parent, reused=reusable))
            else:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    observed = pool.submit(lambda: asyncio.run(
                        _observe_sources(sources, configuration.parent, reused=reusable))).result()
            observed["source_config_hash"] = config_hash
            if digest(read_source_configuration(configuration)) != config_hash:
                raise ValueError("sources changed during observation")
            if len(json.dumps(observed, ensure_ascii=False).encode()) > 2 * 1024**2:
                raise ValueError("inventory exceeds limit")
            atomic_json(cache, observed)
            return observed
    except (OSError, ImportError, ValueError, KeyError, TypeError, Timeout, FlowError):
        unavailable("無法從宿主已設定的 MCP 來源取得工具。", observation_status="unavailable")
