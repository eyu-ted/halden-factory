"""A small MCP client for the Sim Hours world (world.mcp_url), speaking JSON-RPC over streamable HTTP.

We do not use the SDK client here on purpose: plain httpx gives us exact control over timeouts,
retries (the help desk sometimes answers 503) and logging. Answers may come back as JSON or as an
SSE stream; both are handled.

The token (factory token for the builder, app token for the live app) goes in
``Authorization: Bearer``. Every call is logged without the token.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import time
from pathlib import Path
from typing import Any

import httpx

from refund_desk.chassis import logs

PROTOCOL_VERSION = "2025-06-18"
RETRY_STATUSES = {429, 500, 502, 503, 504}


class WorldError(Exception):
    """A world tool answered with an error (isError) or the world could not be reached."""

    def __init__(self, message: str, *, retryable: bool = False, data: Any = None) -> None:
        super().__init__(message)
        self.retryable, self.data = retryable, data


def _parse_body(resp: httpx.Response, want_id: int) -> dict[str, Any]:
    ctype = resp.headers.get("content-type", "")
    if "text/event-stream" in ctype:
        for block in resp.text.split("\n\n"):
            data = "".join(line[5:].strip() for line in block.splitlines() if line.startswith("data:"))
            if not data:
                continue
            msg = json.loads(data)
            if msg.get("id") == want_id:
                return msg
        raise WorldError("no answer for our request in the event stream", retryable=True)
    return resp.json()


def tool_result(result: dict[str, Any]) -> Any:
    """The useful value of a tools/call result: structuredContent, else the JSON (or text) of its content."""
    if result.get("structuredContent") is not None:
        return result["structuredContent"]
    texts = [c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"]
    joined = "\n".join(texts)
    try:
        return json.loads(joined)
    except ValueError:
        return joined


def _looks_retryable(text: str) -> bool:
    t = text.lower()
    return any(s in t for s in ("503", "unavailable", "timeout", "timed out", "try again", "temporarily"))


class WorldClient:
    def __init__(self, mcp_url: str, token: str, *, log_path: Path | None = None, who: str = "factory",
                 timeout: float = 30.0, attempts: int = 5, base_delay: float = 0.5,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.url, self.token, self.who = mcp_url, token, who
        self.log_path, self.attempts, self.base_delay = log_path, attempts, base_delay
        self.http = httpx.AsyncClient(timeout=timeout, transport=transport)
        self.session_id: str | None = None
        self.protocol = PROTOCOL_VERSION
        self.ids = itertools.count(1)
        self.ready = False
        self._init_lock = asyncio.Lock()

    async def aclose(self) -> None:
        await self.http.aclose()

    def _headers(self) -> dict[str, str]:
        h = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
             "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": self.protocol}
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
        return h

    async def _rpc(self, method: str, params: dict[str, Any] | None = None, *, notify: bool = False) -> Any:
        msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        rid = None
        if not notify:
            rid = next(self.ids)
            msg["id"] = rid
        resp = await self.http.post(self.url, json=msg, headers=self._headers())
        if sid := resp.headers.get("mcp-session-id"):
            self.session_id = sid
        if resp.status_code in RETRY_STATUSES:
            raise WorldError(f"HTTP {resp.status_code}", retryable=True)
        if resp.status_code == 404 and self.session_id and method != "initialize":
            raise WorldError("HTTP 404: session expired", retryable=True)  # the caller logs in again
        if resp.status_code >= 400:
            raise WorldError(f"HTTP {resp.status_code}: {resp.text[:300]}")
        if notify:
            return None
        body = _parse_body(resp, rid)
        if "error" in body:
            err = body["error"]
            raise WorldError(f"{method}: {err.get('message')}", retryable=_looks_retryable(str(err)), data=err)
        return body.get("result")

    async def initialize(self) -> dict[str, Any]:
        async with self._init_lock:
            if self.ready:
                return {}
            result = await self._rpc("initialize", {
                "protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                "clientInfo": {"name": "halden-factory", "version": "0.1.0"},
            })
            self.protocol = (result or {}).get("protocolVersion", PROTOCOL_VERSION)
            try:
                await self._rpc("notifications/initialized", notify=True)
            except WorldError:
                pass
            self.ready = True
            return result or {}

    async def list_tools(self) -> list[dict[str, Any]]:
        await self.initialize()
        tools, cursor = [], None
        while True:
            result = await self._rpc("tools/list", {"cursor": cursor} if cursor else {})
            tools.extend(result.get("tools", []))
            cursor = result.get("nextCursor")
            if not cursor:
                return tools

    async def call(self, name: str, arguments: dict[str, Any] | None = None, *, retry: bool = True) -> Any:
        """Call one world tool. Retries 503-style failures with backoff; the caller supplies the
        idempotency_key for anything that changes the world, so a retry can never act twice."""
        await self.initialize()
        arguments = arguments or {}
        attempts = self.attempts if retry else 1
        last: WorldError | None = None
        for attempt in range(1, attempts + 1):
            started = time.time()
            try:
                result = await self._rpc("tools/call", {"name": name, "arguments": arguments})
                if result.get("isError"):
                    text = json.dumps(tool_result(result), default=str)
                    raise WorldError(f"{name}: {text[:500]}", retryable=_looks_retryable(text),
                                     data=tool_result(result))
                value = tool_result(result)
                self._log(name, arguments, attempt, started, ok=True, result=value)
                return value
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last = WorldError(f"{name}: {type(exc).__name__}", retryable=True)
            except WorldError as exc:
                last = exc
            self._log(name, arguments, attempt, started, ok=False, result=str(last))
            if not last.retryable or attempt == attempts:
                break
            if "session" in str(last).lower():
                self.ready, self.session_id = False, None
                await self.initialize()
            await asyncio.sleep(min(8.0, self.base_delay * 2 ** (attempt - 1)))
        assert last is not None
        raise last

    def _log(self, name: str, args: dict[str, Any], attempt: int, started: float, *, ok: bool, result: Any) -> None:
        if self.log_path is None:
            return
        logs.append(self.log_path, {"who": self.who, "tool": name, "args": logs.redact(args), "attempt": attempt,
                                    "ok": ok, "ms": round((time.time() - started) * 1000),
                                    "result": logs.redact(result) if not isinstance(result, str) else result[:2000]})
