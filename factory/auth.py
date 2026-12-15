"""The front door's lock: every call to /mcp must prove it came from Sim Hours and is fresh.

The brief describes ``Authorization: Bearer <secret>`` plus
``X-SimHours-Signature: t=<unix>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">``. Sim Hours' registration
page calls the secret a "Standard Webhooks signing secret", so we also accept the Standard Webhooks
headers (``webhook-id``, ``webhook-timestamp``, ``webhook-signature: v1,<base64>``). Whichever scheme
arrives is logged, so the first contract check tells us which one is real.

Rules:
- a Bearer header, when present, must equal the secret;
- at least one signature must verify, and its timestamp must be within ``max_skew`` seconds;
- signatures are compared in constant time.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import time
from collections.abc import Awaitable, Callable, MutableMapping
from dataclasses import dataclass
from typing import Any, Protocol

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


@dataclass(frozen=True)
class Verdict:
    ok: bool
    scheme: str | None  # "simhours" | "standard-webhooks" | None
    reason: str  # "ok" or why it failed


def _keys(secret: str) -> list[bytes]:
    """The secret as raw bytes, and, for a ``whsec_`` secret, its base64-decoded key too."""
    keys = [secret.encode()]
    if secret.startswith("whsec_"):
        try:
            keys.append(base64.b64decode(secret[len("whsec_"):]))
        except (binascii.Error, ValueError):
            pass
    return keys


def _fresh(ts: str, now: float, max_skew: int) -> bool:
    try:
        return abs(now - int(ts)) <= max_skew
    except ValueError:
        return False


def _check_simhours(header: str, body: bytes, keys: list[bytes], now: float, max_skew: int) -> str:
    parts: dict[str, list[str]] = {}
    for item in header.split(","):
        k, _, v = item.strip().partition("=")
        parts.setdefault(k, []).append(v)
    ts = (parts.get("t") or [""])[0]
    if not _fresh(ts, now, max_skew):
        return "stale_or_bad_timestamp"
    given = parts.get("v1", [])
    for key in keys:
        mac = hmac.new(key, f"{ts}.".encode() + body, hashlib.sha256).digest()
        for candidate in (mac.hex(), base64.b64encode(mac).decode()):
            if any(hmac.compare_digest(candidate, g) for g in given):
                return "ok"
    return "bad_signature"


def _check_standard(headers: dict[str, str], body: bytes, keys: list[bytes], now: float, max_skew: int) -> str:
    msg_id, ts = headers.get("webhook-id", ""), headers.get("webhook-timestamp", "")
    if not _fresh(ts, now, max_skew):
        return "stale_or_bad_timestamp"
    given = [s.partition(",")[2] for s in headers.get("webhook-signature", "").split() if s.startswith("v1,")]
    for key in keys:
        mac = hmac.new(key, f"{msg_id}.{ts}.".encode() + body, hashlib.sha256).digest()
        candidate = base64.b64encode(mac).decode()
        if any(hmac.compare_digest(candidate, g) for g in given):
            return "ok"
    return "bad_signature"


def verify(secret: str, headers: dict[str, str], body: bytes, now: float, max_skew: int = 300) -> Verdict:
    if not secret:
        return Verdict(False, None, "no_secret_configured")
    auth = headers.get("authorization")
    if auth is not None:
        token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if not hmac.compare_digest(token.encode(), secret.encode()):
            return Verdict(False, None, "bad_bearer")
    keys = _keys(secret)
    reasons = []
    if "x-simhours-signature" in headers:
        r = _check_simhours(headers["x-simhours-signature"], body, keys, now, max_skew)
        if r == "ok":
            return Verdict(True, "simhours", "ok")
        reasons.append(f"simhours:{r}")
    if "webhook-signature" in headers:
        r = _check_standard(headers, body, keys, now, max_skew)
        if r == "ok":
            return Verdict(True, "standard-webhooks", "ok")
        reasons.append(f"standard-webhooks:{r}")
    return Verdict(False, None, ";".join(reasons) or "no_signature")


def sign_simhours(secret: str, body: bytes, ts: int | None = None) -> dict[str, str]:
    """Headers as Sim Hours sends them (used by our local fake caller and tests)."""
    ts = int(time.time()) if ts is None else ts
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return {"Authorization": f"Bearer {secret}", "X-SimHours-Signature": f"t={ts},v1={mac}"}


class ReplyCache(Protocol):
    def get_reply(self, webhook_id: str) -> tuple[int, list[tuple[str, str]], bytes] | None: ...
    def put_reply(self, webhook_id: str, status: int, headers: list[tuple[str, str]], body: bytes) -> None: ...


class SignatureGuard:
    """ASGI middleware: reads the whole body, verifies it, logs the verdict, then replays the body.

    With a ``replies`` cache, a repeated ``webhook-id`` is answered with the first reply, byte for
    byte, and the request never reaches the app again (Sim Hours' duplicate_message rule). A repeat
    that arrives while the first is still running waits for that first reply.
    """

    def __init__(
        self,
        app: ASGIApp,
        secret: str,
        prefix: str = "/mcp",
        max_skew: int = 300,
        on_request: Callable[[dict[str, Any]], None] | None = None,
        clock: Callable[[], float] = time.time,
        replies: ReplyCache | None = None,
    ) -> None:
        self.app, self.secret, self.prefix, self.max_skew = app, secret, prefix, max_skew
        self.on_request, self.clock, self.replies = on_request, clock, replies
        self.inflight: dict[str, asyncio.Future[tuple[int, list[tuple[str, str]], bytes]]] = {}

    @staticmethod
    async def _send_reply(send: Send, reply: tuple[int, list[tuple[str, str]], bytes]) -> None:
        status, headers, body = reply
        await send({"type": "http.response.start", "status": status,
                    "headers": [(k.encode("latin-1"), v.encode("latin-1")) for k, v in headers]})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith(self.prefix):
            await self.app(scope, receive, send)
            return
        body, more = b"", True
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body += message.get("body", b"")
            more = message.get("more_body", False)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        verdict = verify(self.secret, headers, body, self.clock(), self.max_skew)
        if self.on_request is not None:
            self.on_request({
                "method": scope["method"], "path": scope["path"], "headers": headers, "body": body,
                "verdict": verdict,
            })
        if not verdict.ok:
            payload = json.dumps({"error": "unauthorized", "reason": verdict.reason}).encode()
            await send({"type": "http.response.start", "status": 401,
                        "headers": [(b"content-type", b"application/json")]})
            await send({"type": "http.response.body", "body": payload})
            return

        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        webhook_id = headers.get("webhook-id") if verdict.scheme == "standard-webhooks" else None
        if webhook_id is None or self.replies is None:
            await self.app(scope, replay, send)
            return

        first = self.replies.get_reply(webhook_id)
        if first is not None:
            await self._send_reply(send, first)
            return
        running = self.inflight.get(webhook_id)
        if running is not None:
            await self._send_reply(send, await asyncio.shield(running))
            return

        fut: asyncio.Future[tuple[int, list[tuple[str, str]], bytes]] = asyncio.get_running_loop().create_future()
        self.inflight[webhook_id] = fut
        captured: dict[str, Any] = {"status": 500, "headers": [], "body": b""}

        async def capture(message: Message) -> None:
            if message["type"] == "http.response.start":
                captured["status"] = message["status"]
                captured["headers"] = [(k.decode("latin-1"), v.decode("latin-1"))
                                       for k, v in message.get("headers", [])]
            elif message["type"] == "http.response.body":
                captured["body"] += message.get("body", b"")
            await send(message)

        try:
            await self.app(scope, replay, capture)
            reply = (captured["status"], captured["headers"], captured["body"])
            if captured["status"] < 500:  # keep real answers; a crash may be retried
                self.replies.put_reply(webhook_id, *reply)
            fut.set_result(reply)
        except BaseException as exc:
            fut.set_exception(exc)
            fut.exception()
            raise
        finally:
            self.inflight.pop(webhook_id, None)
