"""Materialize file outputs from trusted MCP media endpoints."""

import re
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from httpx2 import AsyncClient, HTTPError

from ..blueprints.sessions import MAX_ASSET_BYTES, Assets
from ..blueprints.source import require
from ..runtime import FlowError
from ..workspace import Workspace

MEDIA_TYPES = {
    "jpeg": {"image/jpeg"}, "jpg": {"image/jpeg"}, "png": {"image/png"}, "webp": {"image/webp"},
    "mp3": {"audio/mpeg", "audio/mp3"}, "mp4": {"video/mp4"}, "wav": {"audio/wav", "audio/x-wav"},
}
DNS_HOST = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+")


def asset_downloads(record, ports):
    settings = record.get("asset_downloads", {})
    require(isinstance(settings, dict) and settings.keys() <= ports.keys(), "MCP 素材下載設定須對應具名輸出。")
    require(not settings or record.get("network") is True, "MCP 素材下載須宣告網路權限。")
    for name, rule in settings.items():
        port = ports[name]
        require(port["type"] == "file" and port.get("format") in MEDIA_TYPES and isinstance(rule, dict)
                and set(rule) == {"hosts", "max_bytes"}, "MCP 素材設定須對應已知媒體格式及下載上限。")
        hosts, limit = rule["hosts"], rule["max_bytes"]
        require(isinstance(hosts, list) and 1 <= len(hosts) <= 12
                and all(isinstance(host, str) and DNS_HOST.fullmatch(host) and not host.rsplit(".", 1)[-1].isdigit()
                        for host in hosts)
                and type(limit) is int and 1 <= limit <= MAX_ASSET_BYTES, "MCP 素材下載範圍無效。")
    return settings


async def _save_media(client, url, target, rule, format_name):
    require(isinstance(url, str) and 1 <= len(url) <= 8192 and "\\" not in url
            and all(ord(char) > 32 and ord(char) != 127 for char in url), "MCP 回執缺少有效素材網址。")
    try:
        address = urlsplit(url)
        trusted = (address.scheme == "https" and address.hostname in rule["hosts"]
                   and address.port in {None, 443} and address.username is None and not address.fragment)
    except ValueError:
        trusted = False
    require(trusted, "MCP 素材網址超出已核准的來源。")
    limit = rule["max_bytes"]
    try:
        async with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as result:
            result.raise_for_status()
            media_type = result.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            require(media_type in MEDIA_TYPES[format_name] | {"application/octet-stream"}, "回傳媒體格式不相符。")
            require(result.headers.get("content-encoding", "identity").lower() == "identity", "回傳媒體使用未啟用的編碼。")
            size = 0
            with target.open("xb") as stream:
                async for block in result.aiter_raw(chunk_size=64 * 1024):
                    size += len(block)
                    require(size <= limit, "回傳媒體超過已核准的大小。")
                    stream.write(block)
            require(size > 0, "MCP 回傳的素材為空。")
    except (HTTPError, OSError):
        raise FlowError("HOST_MEDIA_PENDING", "尚未取得原供應商的素材，請沿同一任務重查。") from None


async def materialize_media(workspace, outputs, ports, settings):
    if not settings:
        return outputs
    store = Assets(Workspace(workspace).runtime)
    values = dict(outputs)
    with TemporaryDirectory(prefix="rk-mcp-media-") as directory:
        async with AsyncClient(follow_redirects=False, trust_env=False, timeout=20) as client:
            for index, (name, rule) in enumerate(settings.items()):
                format_name = ports[name]["format"]
                path = Path(directory) / f"asset-{index}.{format_name}"
                await _save_media(client, values[name], path, rule, format_name)
                values[name] = store.store(path)
    return values
