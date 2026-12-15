"""Call a front door the way Sim Hours does: signed JSON-RPC over streamable HTTP.

Used by tests (in-process) and by scripts/fake_simhours.py (against a running server).
"""

from __future__ import annotations

import itertools
import json
from typing import Any

import httpx

from factory.auth import sign_simhours

_ids = itertools.count(1)


def rpc_body(method: str, params: dict[str, Any] | None = None) -> bytes:
    msg: dict[str, Any] = {"jsonrpc": "2.0", "id": next(_ids), "method": method}
    if params is not None:
        msg["params"] = params
    return json.dumps(msg).encode()


def headers_for(secret: str, body: bytes) -> dict[str, str]:
    return {**sign_simhours(secret, body), "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}


def parse(resp: httpx.Response) -> dict[str, Any]:
    if "text/event-stream" in resp.headers.get("content-type", ""):
        for block in resp.text.split("\n\n"):
            data = "".join(line[5:].strip() for line in block.splitlines() if line.startswith("data:"))
            if data:
                return json.loads(data)
    return resp.json()


def tool_value(msg: dict[str, Any]) -> Any:
    result = msg.get("result") or {}
    if result.get("structuredContent") is not None:
        return result["structuredContent"]
    texts = [c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"]
    try:
        return json.loads("".join(texts))
    except ValueError:
        return {"_text": "".join(texts), "_raw": msg}


def call_tool_sync(client: httpx.Client, url: str, secret: str, name: str, args: dict[str, Any]) -> tuple[int, Any]:
    body = rpc_body("tools/call", {"name": name, "arguments": args})
    resp = client.post(url, content=body, headers=headers_for(secret, body))
    if resp.status_code != 200:
        return resp.status_code, resp.text
    return 200, tool_value(parse(resp))


async def call_tool(client: httpx.AsyncClient, url: str, secret: str, name: str, args: dict[str, Any]) -> tuple[int, Any]:
    body = rpc_body("tools/call", {"name": name, "arguments": args})
    resp = await client.post(url, content=body, headers=headers_for(secret, body))
    if resp.status_code != 200:
        return resp.status_code, resp.text
    return 200, tool_value(parse(resp))
