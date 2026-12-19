"""The engine: one delivery in, the right world changes out, for any product. Harness-owned (the builder may not
edit it; the gate checks the chassis hash).

    request kinds (PRODUCT.REQUEST_KINDS, e.g. ticket.created)
        -> subject_of -> lock -> same subject again? carry out the saved plan (nothing twice)
        -> gather (the product reads the world) -> read (fixed fields from the customer's words)
        -> decide (the product's pure rules) -> same business request as before? same plan
        -> save the plan -> carry it out
    approval decisions (approval.decided): once per event; approved -> carry out the waiting plan (guarded by
        the approved amount); rejected -> the product's on_rejected plan (default: hand to a person)
    schedule.* -> PRODUCT.on_schedule (work that is not a customer message)
    other events (EVENT_KINDS, e.g. refund.settled) -> recorded once

Carrying out a plan: ask for the approval first if it has one; else each step in order: a missing tool or
arguments we cannot fill go to a person (step.by_hand); money steps pass the money guard; each step's business
key is claimed in the store before the world is called and sent as its idempotency_key; a refusal listed in
step.on_error switches to that plan. Then the reply, the note and the status. When the world keeps failing the
request is answered "deferred" and finished in the background; the same keys make every retry safe.

The product module (written by the builder, see CHASSIS.md) provides: REQUEST_KINDS, SUBJECT_ARG, TOOLS,
subject_of, gather, decide; and optionally STATUS, APPROVAL_CHANNEL, EVENT_KINDS, FIELDS, SAFETY, DOMAIN,
text_of, choices_of, keyword_reading, read, business_key, on_rejected, on_schedule, on_event.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from . import guard, logs
from .plan import Plan, Skip, Step
from .policy import policy_by_version
from .tools import ToolError, build_args, pick, requires, resolve_tool, to_datetime, unwrap
from .world import WorldError

WorldTrouble = (WorldError, ToolError)
APPROVED_WORDS = {"approved", "approve", "yes", "accepted", "granted", "approved_by_person", "ok"}
DEFAULT_STATUS = {"done": "solved", "waiting": "waiting_on_customer", "person": "with_person"}


ENVELOPE_KEYS = {"status", "response", "replayed", "tool", "ok"}


def world_response(value: Any) -> Any:
    """{"status": "ok", "response": X, "replayed": ..., "tool": ...} -> X; anything else as it is."""
    if isinstance(value, dict) and "response" in value and isinstance(value.get("status"), str) \
            and value["status"].lower() == "ok" and set(value) <= ENVELOPE_KEYS:
        return value["response"]
    return value


def short_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


# -- channels ---------------------------------------------------------------------------------------
# Larkspur run 2: every handoff went to "team" and every approval to a sentence copied from the mold; the world
# answered channel_unknown 845 times and no ticket reached a person. A channel the world does not know is tried
# again under the names people gave (PRODUCT.CHANNELS), and the one that works is kept.
CHANNEL_ARGS = ("channel", "channel_name", "channel_id", "room")
_CHANNEL_REFUSAL = re.compile(r"channel[\s_-]*(unknown|not[\s_-]*found|invalid|missing|does not exist)"
                              r"|(unknown|invalid|no such)[\s_-]*channel", re.I)
CHANNEL_NAME = re.compile(r"^#?[A-Za-z0-9][\w.-]{0,79}$")


def channel_refused(exc: Exception) -> bool:
    """True when the world refused the call because it does not know the channel."""
    data = getattr(exc, "data", None)
    return bool(_CHANNEL_REFUSAL.search(str(exc)) or (data is not None and _CHANNEL_REFUSAL.search(
        json.dumps(data, default=str))))


def channel_forms(name: Any) -> list[str]:
    """'#accounts' -> ['#accounts', 'accounts']; a value that is not a channel name (a sentence) -> []."""
    s = str(name or "").strip()
    if not CHANNEL_NAME.match(s):
        return []
    bare = s.lstrip("#")
    return [s, bare] if s.startswith("#") else [s, "#" + bare]


def _keyed(args: dict[str, Any], arg: str, channel: str) -> dict[str, Any]:
    """The same call on another channel. Its idempotency key gets the channel too: the first try changed
    nothing, and the same step always lands on the same key."""
    out = {**args, arg: channel}
    key = out.get("idempotency_key")
    if isinstance(key, str) and key:
        tail = "@" + channel.lstrip("#")
        out["idempotency_key"] = key[:200 - len(tail)] + tail
    return out


@dataclasses.dataclass
class Ctx:
    """What the product's gather / on_schedule / on_event get: the world, the log and a scratch pad."""
    engine: "Engine"
    subject: str
    now: Any

    async def call(self, tool: str, values: dict[str, Any]) -> Any:
        """The tool's answer WITHOUT the world's envelope ({"status": "ok", "response": X, ...} -> X): the same
        shape as the samples in fixtures/. A failure inside the envelope has already been raised as WorldError."""
        return world_response(await self.engine.call(tool, values))

    def has_tool(self, tool: str) -> bool:
        return self.engine.has_tool(tool)

    def log(self, record: dict[str, Any]) -> None:
        self.engine.log({"subject": self.subject, **record})

    @property
    def tools(self) -> dict[str, dict[str, Any]]:
        return self.engine.tools

    @property
    def memo(self) -> dict[str, Any]:
        return self.engine.memo.setdefault(self.subject, {})

    @property
    def store(self) -> Any:
        return self.engine.store


class Engine:
    def __init__(self, world: Any, tools: dict[str, dict[str, Any]], store: Any, product: Any, policies: list[Any],
                 version: str, log_dir: Path, reader: Any = None) -> None:
        self.world, self.tools, self.store, self.product = world, tools, store, product
        self.policies, self.version, self.log_dir, self.reader = policies, version, Path(log_dir), reader
        self.locks: dict[str, asyncio.Lock] = {}
        self.background: set[asyncio.Task[Any]] = set()
        self.memo: dict[str, dict[str, Any]] = {}
        self.channel_fix: dict[str, str | None] = {}  # channel said -> channel the world knows (None: none found)
        self.retry_base = 5.0  # seconds before the first background retry (tests make it small)
        self.max_retries = 6

    # -- plumbing -----------------------------------------------------------------------------------
    def opt(self, name: str, default: Any = None) -> Any:
        return getattr(self.product, name, default)

    def lock(self, key: str) -> asyncio.Lock:
        return self.locks.setdefault(key, asyncio.Lock())

    def log(self, record: dict[str, Any]) -> None:
        logs.append(self.log_dir / "desk.jsonl", {"version": self.version, **record})

    def tool_name(self, tool: str) -> str:
        if not self.tools or tool in self.tools:
            return tool
        name = resolve_tool(tool, list(self.tools))
        if name is None:
            raise ToolError(f"the world has no tool for {tool!r} (has {sorted(self.tools)[:30]})")
        return name

    def has_tool(self, tool: str) -> bool:
        return not self.tools or tool in self.tools or resolve_tool(tool, list(self.tools)) is not None

    def schema(self, tool: str) -> dict[str, Any]:
        return (self.tools.get(self.tool_name(tool)) or {}).get("inputSchema") or {}

    async def call(self, tool: str, values: dict[str, Any]) -> Any:
        name = self.tool_name(tool)
        args = build_args(name, (self.tools.get(name) or {}).get("inputSchema"), values)
        arg = next((a for a in CHANNEL_ARGS if isinstance(args.get(a), str)), None)
        if arg is None:
            return await self.world.call(name, args)
        said = args[arg]
        if said in self.channel_fix:
            fixed = self.channel_fix[said]
            if fixed is None:  # known to be refused, and no other name worked: do not call the world again
                raise WorldError(f"{name}: channel {said!r} is unknown to the world (no known channel worked)")
            return await self.world.call(name, _keyed(args, arg, fixed))
        try:
            return await self.world.call(name, args)
        except WorldError as exc:
            if exc.retryable or not channel_refused(exc):
                raise
            first = exc
        tried = [said]
        for alt in self.channel_candidates(said):
            tried.append(alt)
            try:
                res = await self.world.call(name, _keyed(args, arg, alt))
            except WorldError as exc:
                if not exc.retryable and channel_refused(exc):
                    continue
                raise  # an outage, or an answer from a channel the world knows
            for s in tried[:-1]:
                self.channel_fix[s] = alt
            self.log({"event": "channel_fixed", "tool": name, "said": said, "used": alt})
            return res
        self.channel_fix[said] = None
        self.log({"event": "channel_unknown", "tool": name, "said": said, "tried": tried})
        raise first

    def channel_candidates(self, said: str) -> list[str]:
        """Other names to try when `said` is refused: its other spelling, then the channels people named."""
        out: list[str] = []
        names = [said, self.opt("APPROVAL_CHANNEL"), *(self.opt("CHANNELS") or [])]
        for n in names:
            for form in channel_forms(n):
                if form != said and form not in out and self.channel_fix.get(form, "") is not None:
                    out.append(form)
        return out[:8]

    def spawn(self, coro: Any) -> None:
        task = asyncio.get_running_loop().create_task(coro)
        self.background.add(task)
        task.add_done_callback(self.background.discard)

    def status_word(self, which: str) -> str:
        return {**DEFAULT_STATUS, **(self.opt("STATUS") or {})}[which]

    def tool_for(self, role: str) -> str | None:
        return (self.opt("TOOLS") or {}).get(role)

    def subject_values(self, subject: str) -> dict[str, Any]:
        return {self.opt("SUBJECT_ARG", "subject_id"): subject}

    # -- entry --------------------------------------------------------------------------------------
    async def handle(self, kind: str, payload: dict[str, Any], virtual_now: Any, request_id: str = "") -> tuple[str, str]:
        if kind in set(self.opt("REQUEST_KINDS") or {"ticket.created"}):
            return await self.on_request(kind, payload, virtual_now)
        if kind == self.opt("APPROVAL_KIND", "approval.decided"):
            return await self.on_approval(payload)
        if kind.startswith("schedule."):
            fn = self.opt("on_schedule")
            if fn is None:
                return "handled", f"{kind}: no scheduled work for this product"
            return await self._guarded(lambda: fn(Ctx(self, kind, virtual_now), kind, payload, virtual_now), kind)
        fn = self.opt("on_event")
        if fn is not None and kind not in set(self.opt("EVENT_KINDS") or ()):
            return await self._guarded(lambda: fn(Ctx(self, kind, virtual_now), kind, payload, virtual_now), kind)
        if kind in set(self.opt("EVENT_KINDS") or {"refund.settled"}) or kind.endswith((".settled", ".updated")):
            eid = str(pick(payload, "event_id", "settlement_id", "refund_id", "id", default=request_id) or request_id)
            first = self.store.first_event(f"{kind}:{eid}", kind)
            self.log({"event": "recorded", "kind": kind, "id": eid, "first": first})
            return "handled", f"{kind} recorded; nothing else to do"
        return "rejected", f"unknown request kind {kind!r}"

    async def _guarded(self, work: Any, what: str) -> tuple[str, str]:
        try:
            return await work()
        except WorldTrouble as exc:
            self.log({"event": "deferred", "what": what, "error": str(exc)[:500]})
            return "deferred", f"{what}: the systems are busy ({str(exc)[:80]}); send it again later"

    # -- requests -----------------------------------------------------------------------------------
    async def on_request(self, kind: str, payload: dict[str, Any], virtual_now: Any, attempt: int = 0) -> tuple[str, str]:
        p = self.product
        subject = str(p.subject_of(kind, payload) or "")
        if not subject:
            return "rejected", f"{kind} without a subject (expected {self.opt('SUBJECT_ARG', 'an id')})"
        async with self.lock(f"subject:{subject}"):
            try:
                prior = Plan.from_dict(self.store.decision(subject))
                if prior is not None:  # this request again (a retry or a re-send): same plan, finish what is left
                    return await self.execute(subject, prior, again=True)
                ctx = Ctx(self, subject, virtual_now)
                facts = await p.gather(ctx, kind, payload, virtual_now)
                if isinstance(facts, Skip):
                    self.log({"event": "skipped", "subject": subject, "why": facts.reason})
                    return "handled", f"{subject}: {facts.reason}; nothing done here"
                reading, source = await self.read(ctx, facts)
                plan = self.decided(subject, p.decide(facts, reading, self.policies))
                bkey = p.business_key(facts, reading) if hasattr(p, "business_key") else None
                if bkey:
                    earlier = Plan.from_dict(self.store.business_decision(bkey))
                    if earlier is not None and plan.acts():
                        # a second request about the same thing that already led to action gets the same plan
                        # (its keys are done, so nothing is paid or sent twice)
                        self.log({"event": "same_business_request", "subject": subject, "business_key": bkey,
                                  "earlier": earlier.summary(), "fresh": plan.summary()})
                        plan = earlier
                self.log({"event": "decided", "subject": subject, "reading": _jsonable(reading),
                          "reading_source": source, "plan": plan.summary(), "business_key": bkey,
                          **({"facts": p.describe(facts)} if hasattr(p, "describe") else {})})
                self.store.save_decision(subject, bkey or "", plan.to_dict(), self.version)
                if bkey and plan.acts():
                    self.store.save_business_decision(bkey, subject, plan.to_dict())
                return await self.execute(subject, plan)
            except WorldTrouble as exc:
                self.log({"event": "request_deferred", "subject": subject, "attempt": attempt, "error": str(exc)[:500]})
                if attempt < self.max_retries:
                    self.spawn(self._retry(kind, payload, virtual_now, attempt + 1))
                return "deferred", f"{subject}: the systems are busy ({str(exc)[:80]}); will finish shortly"

    def decided(self, subject: str, plan: Plan) -> Plan:
        """The fail-safe after decide: a plan that does nothing (no step, no approval, no reply, no status) would
        leave the request unanswered, so a person decides instead (seen in make-6: an empty reading of which line
        made the rules return a 'continue' plan for most tickets)."""
        moving = sum((s.amount or 0 for s in plan.steps if s.kind == "money" and s.amount is not None), 0)
        if plan.amount is not None and any(s.kind == "money" for s in plan.steps) and moving != plan.amount:
            # the plan says one total and its payments add up to another (rehearsal-5: a fee taken off the total
            # but not off the step, so the reply said $250 and $258 was paid); the gate turns this into a hint
            self.log({"event": "amount_mismatch", "subject": subject, "stated": str(plan.amount),
                      "steps": str(moving), "plan": plan.summary()})
        if plan.steps or plan.approval is not None or plan.reply or plan.status:
            return plan
        self.log({"event": "no_decision", "subject": subject, "plan": plan.summary()})
        note = f"The rules reached no decision ({plan.outcome or 'nothing'}); please decide."
        return dataclasses.replace(plan, outcome="handoff", status=self.status_word("person"),
                                   note=f"{plan.note} {note}".strip())

    async def _retry(self, kind: str, payload: dict[str, Any], virtual_now: Any, attempt: int) -> None:
        await asyncio.sleep(min(60.0, self.retry_base * 1.6 ** attempt))
        status, summary = await self.on_request(kind, payload, virtual_now, attempt)
        self.log({"event": "background_retry", "attempt": attempt, "status": status, "summary": summary})

    async def read(self, ctx: Ctx, facts: Any) -> tuple[Any, str]:
        p = self.product
        if hasattr(p, "read"):  # the product reads its own way (it may still use self.reader)
            out = await p.read(ctx, facts, self.reader)
            return out if isinstance(out, tuple) else (out, "product")
        text = p.text_of(facts) if hasattr(p, "text_of") else ""
        choices = p.choices_of(facts) if hasattr(p, "choices_of") else None
        if self.reader is None:
            kw = getattr(p, "keyword_reading", None)
            return (kw(text, choices) if kw else {}), "keywords"
        return await self.reader.read(text, choices)

    # -- carrying out a plan --------------------------------------------------------------------------
    def limit_for(self, plan: Plan) -> Any:
        if not self.policies:
            return None
        pol = policy_by_version(self.policies, plan.policy_version) if plan.policy_version else self.policies[-1]
        return getattr(pol, "approval_limit", None)

    async def execute(self, subject: str, plan: Plan, again: bool = False, approved: bool = False,
                      approved_amount: Any = None) -> tuple[str, str]:
        if plan.approval is not None and not approved:
            return await self.request_approval(subject, plan)
        limit = self.limit_for(plan)
        by_hand: list[str] = []
        notes: list[str] = []
        for step in plan.steps:
            if not self.has_tool(step.tool):  # the world cannot do it: a person does, nothing is guessed
                by_hand.append(step.by_hand or f"{step.kind} with {step.tool} (no such tool)")
                continue
            if step.kind == "money" and step.amount is not None and step.amount == 0:  # nothing to pay: not a
                self.log({"event": "zero_payment_skipped", "subject": subject, "key": step.key})  # write at all
                continue
            refusal = guard.check(step, plan, limit, approved, approved_amount)
            if refusal:
                self.log({"event": "money_guard_refused", "subject": subject, "key": step.key, "why": refusal})
                await self.handoff(subject, f"Money guard: {refusal}. Nothing was paid; please check by hand.")
                return "handled", f"{subject}: money guard refused ({refusal}); handed to a person"
            try:
                res = await self.do(step)
                code = self.refused(step, res)
            except ToolError as exc:  # arguments we cannot fill from what we know: never guessed
                if step.by_hand:
                    by_hand.append(step.by_hand)
                elif step.optional_note:
                    self.log({"event": "optional_step_unfillable", "subject": subject, "key": step.key,
                              "error": str(exc)[:300]})
                    notes.append(step.optional_note)
                else:
                    raise
                continue
            except WorldError as exc:
                code = self.refused(step, exc.data) or self.refused(step, str(exc))
                if not exc.retryable and not code and self.is_message(step):
                    # A message to the team that the world refuses (an unknown channel) is never worth failing the
                    # customer's reply and status for: the same rule as note(). Run 2: one refused post held
                    # back every handoff ticket's status and reply until the run ended.
                    self.log({"event": "message_refused", "subject": subject, "key": step.key,
                              "error": str(exc)[:300]})
                    continue
                if exc.retryable or not (code or step.optional_note):
                    raise
                if not code:
                    self.log({"event": "optional_step_refused", "subject": subject, "key": step.key,
                              "error": str(exc)[:300]})
                    notes.append(step.optional_note)
                    continue
            if code:
                self.log({"event": "refused", "subject": subject, "key": step.key, "code": code})
                return await self.execute(subject, step.on_error[code], again=again, approved=approved,
                                          approved_amount=approved_amount)
        if by_hand:
            plan = dataclasses.replace(plan, status=self.status_word("person"))
            notes.append("To do by hand (no tool for it in our systems): " + "; ".join(by_hand) + ".")
        for n in notes:
            await self.note(subject, n)
        await self.finish(subject, plan)
        return "handled", f"{subject}: {'again: ' if again else ''}{plan.summary()}"

    def is_message(self, step: Step) -> bool:
        """A step that only tells the team something: it names a channel and moves no money."""
        return step.kind != "money" and step.amount is None and any(a in step.args for a in CHANNEL_ARGS) \
            and step.tool != self.tool_for("approval")

    def refused(self, step: Step, raw: Any) -> str | None:
        """The refusal code (a key of step.on_error) this answer carries; the product may read its own way."""
        if not step.on_error or raw is None:
            return None
        fn = self.opt("refusal_code")
        return fn(step, raw) if fn is not None else refusal_code(raw, step.on_error)

    async def do(self, step: Step) -> Any:
        """One world action at most once: claim its key first, and send the key as idempotency_key."""
        if not self.store.claim(step.key, step.kind, self.version):
            prev = self.store.action(step.key) or {}
            self.log({"event": "skip_done", "key": step.key, "state": prev.get("state")})
            return json.loads(prev["result_json"]) if prev.get("result_json") else None
        values = {**step.args, "idempotency_key": step.key}
        if step.if_required:
            schema = self.schema(step.tool)
            values.update({k: v for k, v in step.if_required.items() if requires(schema, k)})
        if step.amount is not None and "amount" not in values:
            values["amount"] = step.amount
        try:
            res = await self.call(step.tool, values)
        except Exception as exc:
            self.store.finish(step.key, False, {"error": str(exc)[:500]})
            self.log({"event": "action_failed", "key": step.key, "tool": step.tool, "error": str(exc)[:500]})
            raise
        self.store.finish(step.key, True, res)
        self.log({"event": "action_done", "key": step.key, "tool": step.tool,
                  "amount": None if step.amount is None else str(step.amount)})
        return res

    async def finish(self, subject: str, plan: Plan) -> None:
        reply_tool = self.tool_for("reply")
        if plan.reply and reply_tool:
            await self.do(Step("write", reply_tool, {**self.subject_values(subject), "text": plan.reply},
                               f"reply:{subject}:{short_hash(plan.reply)}"))
        if plan.note:
            await self.note(subject, f"[policy {plan.policy_version}] {plan.note}" if plan.policy_version else plan.note)
        if plan.status:
            await self.set_status(subject, plan.status)

    async def set_status(self, subject: str, status: str) -> None:
        tool = self.tool_for("status")
        if tool:
            await self.do(Step("write", tool, {**self.subject_values(subject), "status": status},
                               f"status:{subject}:{status}"))

    async def note(self, subject: str, text: str) -> None:
        tool = self.tool_for("note")
        if not tool or not text:
            return
        try:
            await self.do(Step("write", tool, {**self.subject_values(subject), "note": text, "text": text},
                               f"note:{subject}:{short_hash(text)}"))
        except WorldTrouble as exc:  # a refused note is never worth failing the request for
            if isinstance(exc, WorldError) and exc.retryable:
                raise  # an outage: the request is retried later and the note is written then (same key)
            self.log({"event": "note_failed", "subject": subject, "error": str(exc)[:300]})

    async def handoff(self, subject: str, why: str) -> None:
        await self.note(subject, why)
        await self.set_status(subject, self.status_word("person"))

    # -- approvals ----------------------------------------------------------------------------------
    async def request_approval(self, subject: str, plan: Plan) -> tuple[str, str]:
        ap = plan.approval
        assert ap is not None
        existing = self.store.approval_by_key(ap.key)
        if existing is not None and existing["state"] == "approved":
            then = Plan.from_dict(existing["decision"])
            if then is not None:
                status, summary = await self.execute(subject, then, again=True, approved=True, approved_amount=ap.amount)
                return status, f"already approved: {summary}"
        if existing is not None and existing["state"] == "rejected":
            if str(existing.get("subject") or "") == str(subject):  # this very request, re-sent: already handled
                return "handled", f"{subject}: rejected earlier (approval {existing['approval_id']}); nothing new to do"
            await self.handoff(subject, f"The same request was rejected earlier (approval {existing['approval_id']}).")
            return "handled", f"{subject}: the same request was rejected earlier; with a person"
        tool = self.tool_for("approval")
        if not tool or not self.has_tool(tool):
            await self.handoff(subject, f"Needs approval ({ap.reason}) but there is no approval tool; please decide.")
            return "handled", f"{subject}: needs approval; no approval tool, so with a person"
        if existing is None and self.store.claim(ap.key, "request_approval", self.version):
            try:
                channel = self.opt("APPROVAL_CHANNEL") or next(iter(self.opt("CHANNELS") or []), None)
                res = await self.call(tool, {"channel": channel, "subject": ap.subject or subject,
                                             "amount": ap.amount, "reason": ap.reason, "summary": ap.reason,
                                             **self.subject_values(subject), **ap.args, "idempotency_key": ap.key})
            except Exception as exc:
                self.store.finish(ap.key, False, {"error": str(exc)[:500]})
                if isinstance(exc, ToolError) or (isinstance(exc, WorldError) and not exc.retryable):
                    # The approval request itself was refused (run 2: an unknown channel, 62 times), or cannot be
                    # filled (no channel known at all). No money moves; a person decides, instead of the ticket
                    # waiting for an approval that can never come.
                    self.log({"event": "approval_refused", "subject": subject, "key": ap.key, "error": str(exc)[:300]})
                    await self.handoff(subject, f"Needs approval ({ap.reason}), but the approval request was "
                                                f"refused; please decide by hand.")
                    return "handled", f"{subject}: approval request refused; with a person"
                raise
            aid = approval_id_of(res) or ap.key
            self.store.save_approval(aid, ap.key, subject, {**ap.then.to_dict(), "_approved_amount": str(ap.amount)})
            self.store.finish(ap.key, True, res)
            self.log({"event": "approval_requested", "subject": subject, "approval_id": aid, "amount": str(ap.amount)})
            if plan.note:
                await self.note(subject, plan.note)
        return "deferred", f"{subject}: {plan.note or 'waiting for approval'}"

    async def find_approval(self, aid: str, subject: str) -> dict[str, Any] | None:
        # the answer can arrive a moment before our own record of the request is saved: wait a little
        for _ in range(10):
            appr = (self.store.approval(aid) if aid else None) or \
                   (self.store.approval_by_subject(subject) if subject else None)
            if appr is not None:
                return appr
            await asyncio.sleep(0.5)
        return None

    async def on_approval(self, payload: dict[str, Any]) -> tuple[str, str]:
        aid = str(pick(payload, "approval_id", "request_id", "id", default="") or "")
        subject = str(pick(payload, self.opt("SUBJECT_ARG", "subject_id"), "subject", default="") or "")
        word = str(pick(payload, "decision", "status", "outcome", "result", "verdict", default="")).strip().lower()
        approved = word in APPROVED_WORDS or pick(payload, "approved", default=None) is True
        appr = await self.find_approval(aid, subject)
        if appr is None:
            self.log({"event": "unknown_approval", "approval_id": aid, "payload": logs.redact(payload)})
            return "handled", f"approval {aid or '?'}: not one this product asked for; nothing done"
        aid, subject = appr["approval_id"], appr["subject"]
        event_id = str(pick(payload, "event_id", "webhook_id", default="") or f"{aid}:{word}")
        async with self.lock(f"approval:{aid}"):
            first = self.store.first_event(f"approval:{event_id}", "approval.decided")
            appr = self.store.approval(aid) or appr
            if not first or appr["state"] != "pending":
                self.log({"event": "approval_repeat", "approval_id": aid, "state": appr["state"]})
                return "handled", f"approval {aid}: already {appr['state']}; nothing done again"
            if approved:
                stored = dict(appr["decision"])
                amount = stored.pop("_approved_amount", None)
                then = Plan.from_dict(stored)
                if then is None:
                    return "handled", f"approval {aid}: nothing was waiting on it"
                self.store.set_approval_state(aid, "approved")
                self.log({"event": "approval_approved", "approval_id": aid, "subject": subject})
                from decimal import Decimal
                return await self._after_decision(subject, lambda: self.execute(
                    subject, then, approved=True, approved_amount=Decimal(amount) if amount else None), "approved")
            self.store.set_approval_state(aid, "rejected")
            self.log({"event": "approval_rejected", "approval_id": aid, "subject": subject, "word": word})
            return await self._after_decision(subject, lambda: self.rejected(subject, aid), "rejected")

    async def _after_decision(self, subject: str, work: Any, word: str, attempt: int = 0) -> tuple[str, str]:
        """Finish what a person decided. The decision is already recorded, so if the world is down we must finish
        it ourselves later (a repeat of the same event is ignored on purpose)."""
        try:
            status, summary = await work()
            return status, f"{word}: {summary}"
        except WorldTrouble as exc:
            self.log({"event": "approval_followup_deferred", "subject": subject, "attempt": attempt,
                      "error": str(exc)[:300]})
            if attempt < self.max_retries:
                async def later() -> None:
                    await asyncio.sleep(min(60.0, self.retry_base * 1.6 ** (attempt + 1)))
                    await self._after_decision(subject, work, word, attempt + 1)
                self.spawn(later())
            return "deferred", f"{word}: {subject} will be finished shortly (systems busy)"

    async def rejected(self, subject: str, aid: str) -> tuple[str, str]:
        fn = self.opt("on_rejected")
        if fn is not None:
            plan = fn(subject, aid)
            return await self.execute(subject, plan, approved=True, approved_amount=plan.money_total())
        await self.handoff(subject, f"Approval {aid} was rejected; the request is with a person.")
        return "handled", f"approval {aid} rejected: {subject} is with a person"


# -- reading world answers ------------------------------------------------------------------------------

def approval_id_of(raw: Any) -> str | None:
    """The approval's id in the approval tool's answer, through wrappers ({status, response: {approval: ...}})."""
    v = pick(unwrap(raw, "approval", "result"), "approval_id", "id", "request_id", default=None)
    return str(v) if v not in (None, "") else None


CODE_FIELDS = {"status", "error", "result", "code", "reason", "message", "detail", "error_code", "outcome"}


def _says(raw: Any, code: str, depth: int = 0) -> bool:
    words = (code.lower(), code.lower().replace("_", " "))
    if isinstance(raw, str):
        return any(w in raw.lower() for w in words)
    if depth > 4:
        return False
    if isinstance(raw, list):
        return any(_says(x, code, depth + 1) for x in raw)
    if isinstance(raw, dict):
        for k, v in raw.items():
            key = str(k).lower()
            if key == code.lower() and v not in (False, None, "", 0, "false", "no"):
                return True  # {"out_of_stock": true}
            if key in CODE_FIELDS and isinstance(v, str) and any(w in v.lower() for w in words):
                return True  # {"status": "out_of_stock"} / {"error": "out of stock"}
            if isinstance(v, (dict, list)) and _says(v, code, depth + 1):
                return True
    return False


def refusal_code(raw: Any, codes: dict[str, Any]) -> str | None:
    """Which of the step's known refusal codes (out_of_stock ...) an answer or an error carries, if any. Only a
    code in a status/error-like field, a true flag of that name, or an error message counts ({"out_of_stock":
    false} does not)."""
    if not codes or raw is None:
        return None
    return next((c for c in codes if _says(raw, c)), None)


def _jsonable(x: Any) -> Any:
    if dataclasses.is_dataclass(x) and not isinstance(x, type):
        return dataclasses.asdict(x)
    return x


def parse_now(x: Any) -> datetime | None:
    return to_datetime(x)
