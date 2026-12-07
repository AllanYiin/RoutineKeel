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
from ..outputs import reject_links
from ..runtime import FlowError, atomic_json, digest


async def observe_tools(client, grants, *, validity_seconds=300, source_id=None, routes=None, launch_hash=None):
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
    while True:
        page = await client.list_tools(cursor=cursor, cache_mode="bypass")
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
    expires = now + timedelta(seconds=validity_seconds)
    return {
        "version": 1,
        "observed_at": now.isoformat(),
        "expires_at": expires.isoformat(),
        "tools": tools,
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


async def _observe_sources(sources, directory):
    async def observe(identifier, source):
        try:
            async with asyncio.timeout(15), source_client(source, directory, read_timeout_seconds=8) as client:
                catalog = await observe_source(client, identifier, source)
                return catalog, {"status": "current", "tool_count": len(catalog["tools"])}
        except Exception as error:  # noqa: BLE001 - Isolate failures from independent providers.
            return None, {"status": _source_error_status(error), "tool_count": 0}

    peers = await asyncio.gather(*(observe(key, value) for key, value in sources.items()))
    good = [catalog for catalog, _ in peers if catalog is not None]
    observations = {identifier: result for identifier, (_, result) in zip(sources, peers, strict=True)}
    if not good:
        status = "unauthorized" if all(row["status"] == "unauthorized" for row in observations.values()) else "unavailable"
        return {"version": 1, "tools": {}, "status": status, "source_observations": observations,
                "expires_at": (datetime.now(UTC) + timedelta(seconds=15)).isoformat()}
    observation = merge_tool_observations(*good)
    observation["source_observations"] = observations
    if len(good) != len(peers):
        observation["expires_at"] = (datetime.now(UTC) + timedelta(seconds=15)).isoformat()
    return observation


async def observe_source(client, identifier, source):
    if source.get("transport", "stdio") == "stdio":
        launch = [source["command"], source.get("args", [])]
    else:
        launch = [source["transport"], source["url"], source.get("headers_from_env", {}), source.get("account_ref")]
    return await observe_tools(
        client, source["grants"], source_id=identifier, routes=source.get("routes"),
        launch_hash=digest(launch),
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


def refresh_configured_inventory(configuration, cache):
    """Resolve a trusted launcher's sources and share the resulting short-lived snapshot."""
    def cached(config_hash):
        try:
            prior = _read_document(cache)
            expires_at = datetime.fromisoformat(prior["expires_at"])
            if prior["source_config_hash"] == config_hash and expires_at > datetime.now(UTC):
                return prior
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
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                observed = asyncio.run(_observe_sources(sources, configuration.parent))
            else:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    observed = pool.submit(lambda: asyncio.run(
                        _observe_sources(sources, configuration.parent))).result()
            observed["source_config_hash"] = config_hash
            if digest(read_source_configuration(configuration)) != config_hash:
                raise ValueError("sources changed during observation")
            if len(json.dumps(observed, ensure_ascii=False).encode()) > 2 * 1024**2:
                raise ValueError("inventory exceeds limit")
            atomic_json(cache, observed)
            return observed
    except (OSError, ImportError, ValueError, KeyError, TypeError, Timeout, FlowError):
        unavailable("無法從宿主已設定的 MCP 來源取得工具。", observation_status="unavailable")
