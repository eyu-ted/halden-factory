"""The desk: one request in, the right world changes out.

    ticket.created   -> gather facts (ticket, order, returns) -> read -> decide -> act -> reply/status
    approval.decided -> (once per event) pay what was approved, or hand to a person if rejected
    refund.settled   -> record it
    schedule.*       -> nothing to do for this product

The money guard (here, not in decide): a refund or credit runs only if its action key was claimed in
the shared store (so never twice, across versions and retries), and above the approval limit only on
the approved path. If the world keeps failing, the request is answered "deferred" and finished in the
background; the same keys make the retry safe.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from refund_desk import adapter as A
from refund_desk.chassis import logs
from refund_desk.chassis.world import WorldClient, WorldError
from refund_desk.decide import US_EASTERN_DEC, Action, Decision, Facts, decide
from refund_desk.policy import Policy, policy_for
from refund_desk.pstore import ProductStore
from refund_desk.reader import Reader

APPROVAL_CHANNEL = "refund-approvals"  # the team chat tools take the channel name without the # (Sam, q13)
MONEY_KINDS = {"refund", "refund_shipping", "credit"}
APPROVED_WORDS = {"approved", "approve", "yes", "accepted", "granted", "approved_by_person"}
WorldTrouble = (WorldError, A.AdapterError)


def parse_now(x: Any) -> datetime:
    return A.to_datetime(x) or datetime.now(US_EASTERN_DEC)


def short_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def policy_by_version(policies: list[Policy], version: str) -> Policy:
    return next((p for p in policies if p.version == version), policies[-1])


class Desk:
    def __init__(self, world: WorldClient, tools: dict[str, dict[str, Any]], store: ProductStore, reader: Reader,
                 policies: list[Policy], version: str, log_dir: Path) -> None:
        self.world, self.tools, self.store, self.reader = world, tools, store, reader
        self.policies, self.version, self.log_dir = policies, version, log_dir
        self.locks: dict[str, asyncio.Lock] = {}
        self.emails: dict[str, str | None] = {}
        self.background: set[asyncio.Task[Any]] = set()
        self.retry_base = 5.0  # seconds before the first background retry (tests make it small)
        self.customers: dict[str, str | None] = {}
        # the world says its amounts are in cents ("Amounts in cents"): read them as minor units
        self.cents = "cents" in str((tools.get("payments_get_order") or {}).get("description", "")).lower()

    # -- plumbing -----------------------------------------------------------------------------------
    def lock(self, key: str) -> asyncio.Lock:
        return self.locks.setdefault(key, asyncio.Lock())

    def log(self, record: dict[str, Any]) -> None:
        logs.append(self.log_dir / "desk.jsonl", {"version": self.version, **record})

    def tool_name(self, tool: str) -> str:
        if not self.tools or tool in self.tools:
            return tool
        name = A.resolve_tool(tool, list(self.tools))
        if name is None:
            raise A.AdapterError(f"the world has no tool for {tool!r} (has {sorted(self.tools)[:30]})")
        return name

    async def call(self, tool: str, values: dict[str, Any]) -> Any:
        name = self.tool_name(tool)
        args = A.build_args(name, (self.tools.get(name) or {}).get("inputSchema"), values)
        return await self.world.call(name, args)

    def spawn(self, coro: Any) -> None:
        task = asyncio.get_running_loop().create_task(coro)
        self.background.add(task)
        task.add_done_callback(self.background.discard)

    # -- entry --------------------------------------------------------------------------------------
    async def handle(self, kind: str, payload: dict[str, Any], virtual_now: Any, request_id: str = "") -> tuple[str, str]:
        if kind == "ticket.created":
            return await self.on_ticket(payload, virtual_now)
        if kind == "approval.decided":
            return await self.on_approval(payload)
        if kind == "refund.settled":
            eid = str(A.pick(payload, "event_id", "settlement_id", "refund_id", "id", default=request_id))
            first = self.store.first_event(f"settled:{eid}", "refund.settled")
            self.log({"event": "refund_settled", "id": eid, "first": first})
            return "handled", "refund settlement recorded; nothing else to do"
        if kind.startswith("schedule."):
            return "handled", f"{kind}: no scheduled work for the refund desk"
        return "rejected", f"unknown request kind {kind!r}"

    # -- tickets ------------------------------------------------------------------------------------
    async def on_ticket(self, payload: dict[str, Any], virtual_now: Any, attempt: int = 0) -> tuple[str, str]:
        tid = str(A.pick(payload, "ticket_id", "id", "ticket", default="") or "")
        if not tid:
            return "rejected", "ticket.created without a ticket_id"
        async with self.lock(f"ticket:{tid}"):
            try:
                prior = Decision.from_dict(self.store.decision_for_ticket(tid))
                if prior is not None:  # this ticket again (a retry or a re-send): same decision, finish what is left
                    return await self.execute(tid, prior, again=True)
                decision, business_key = await self.decide_ticket(tid, payload, virtual_now)
                if decision is None:  # merged into another ticket: that ticket carries the request
                    return "handled", f"ticket {tid}: merged into {business_key}; nothing done here"
                self.store.save_ticket_decision(tid, business_key, decision.to_dict(), self.version)
                if decision.actions or decision.after_approval:
                    self.store.save_business_decision(business_key, tid, decision.to_dict())
                return await self.execute(tid, decision)
            except WorldTrouble as exc:
                self.log({"event": "ticket_deferred", "ticket_id": tid, "attempt": attempt, "error": str(exc)[:500]})
                if attempt < 6:
                    self.spawn(self._retry(payload, virtual_now, attempt + 1))
                return "deferred", f"ticket {tid}: the shop's systems are busy ({str(exc)[:80]}); will finish shortly"

    async def _retry(self, payload: dict[str, Any], virtual_now: Any, attempt: int) -> None:
        await asyncio.sleep(min(60.0, self.retry_base * 1.6 ** attempt))
        status, summary = await self.on_ticket(payload, virtual_now, attempt)
        self.log({"event": "background_retry", "attempt": attempt, "status": status, "summary": summary})

    async def decide_ticket(self, tid: str, payload: dict[str, Any], virtual_now: Any) -> tuple[Decision | None, str]:
        ticket = A.norm_ticket(await self.call("helpdesk_get_ticket", {"ticket_id": tid}))
        if ticket.get("merged_into"):
            self.log({"event": "merged_ticket", "ticket_id": tid, "merged_into": ticket["merged_into"]})
            return None, str(ticket["merged_into"])
        customer = ticket.get("customer_id") or A.pick(payload, "customer_id", "customer", default=None)
        opened_at = ticket["opened_at"] or A.to_datetime(A.pick(payload, "created_at", "opened_at")) or parse_now(virtual_now)
        order_id = A.pick(payload, "order_id", default=None) or ticket["order_id"]
        email = ticket["email"] or A.pick(payload, "email", "customer_email", default=None)
        text = f"{ticket['subject']}\n{ticket['body']}"
        order = await self.get_order(str(order_id)) if order_id else None
        if order is None and (customer or email):
            order = await self.find_order_by_email(customer or email, text, email)
        email = email or (order.customer_email if order else None)
        self.emails[tid], self.customers[tid] = email, customer
        returns = 0
        if order is not None and (customer or email):
            returns = A.count_returns(await self.call("helpdesk_customer_returns", {
                "customer_id": customer or email, "email": email, "days": 90, "ticket_id": tid}))
        lines = order.lines if order else ()
        reading, source = await asyncio.to_thread(self.reader.read, ticket["subject"], ticket["body"], lines)
        if order is not None and order.gift and not reading.gift_recipient:
            reading = dataclasses.replace(reading, gift_recipient=True)
        decision = decide(Facts(tid, opened_at, order, returns), reading, self.policies)
        ids = "+".join(sorted(reading.line_ids)) or (lines[0].line_id if len(lines) == 1 else "?")
        business_key = f"{order.order_id if order else 'none'}:{ids}:{(reading.kit_part or '').lower()}"
        # A second ticket about the same order lines that already led to money gets the same decision,
        # so nothing is paid twice (its action keys are already done).
        prior = Decision.from_dict(self.store.business_decision(business_key)) if order else None
        if prior is not None and decision.outcome in {"refund", "credit", "approval", "replacement", "exchange"}:
            self.log({"event": "same_business_request", "ticket_id": tid, "business_key": business_key,
                      "prior": prior.summary(), "fresh": decision.summary()})
            decision = prior
        self.log({"event": "decided", "ticket_id": tid, "order_id": order.order_id if order else None,
                  "opened_at": opened_at.isoformat(), "returns_90d": returns, "reading": dataclasses.asdict(reading),
                  "reading_source": source, "decision": decision.summary(),
                  "policy": policy_for(opened_at, self.policies).version})
        return decision, business_key

    async def get_order(self, order_id: str) -> Any:
        try:
            raw = await self.call("payments_get_order", {"order_id": order_id})
        except WorldError as exc:
            if exc.retryable:
                raise
            self.log({"event": "order_not_found", "order_id": order_id, "error": str(exc)[:300]})
            return None
        order = A.norm_order(raw, cents=self.cents)
        if order is None:
            self.log({"event": "order_unreadable", "order_id": order_id, "raw": logs.redact(raw)})
        return order

    async def find_order_by_email(self, who: str, text: str, email: str | None = None) -> Any:
        """The customer's one order (by customer id or email); several: the one the message names."""
        try:
            ids = A.order_ids_of(await self.call("payments_find_orders", {"query": who, "email": email or who}))
        except WorldError as exc:
            if exc.retryable:
                raise
            return None
        orders = [o for o in [await self.get_order(i) for i in ids] if o is not None]
        if email:
            orders = [o for o in orders if not o.customer_email or o.customer_email.lower() == email.lower()]
        if len(orders) == 1:
            return orders[0]
        low = text.lower()
        named = [o for o in orders if any(ln.name and ln.name.lower() in low for ln in o.lines)]
        return named[0] if len(named) == 1 else None  # several or none: R9 asks the customer

    # -- acting -------------------------------------------------------------------------------------
    async def execute(self, tid: str, d: Decision, again: bool = False, approved: bool = False) -> tuple[str, str]:
        oid = d.order_id
        limit = policy_by_version(self.policies, d.policy_version).approval_limit
        by_hand: list[str] = []
        for act in d.actions:
            if act.kind == "request_approval":
                return await self.request_approval(tid, d, act)
            tool = {"replacement": "payments_replacement", "exchange": "payments_exchange",
                    "label": "payments_label"}.get(act.kind)
            if tool and not self.has_tool(tool):  # the world cannot do it: a person does, nothing is guessed
                by_hand.append(act.detail or f"{act.kind} for line {', '.join(act.line_ids)}")
                continue
            if act.kind in MONEY_KINDS and (d.amount or Decimal(0)) > limit and not approved:
                # decide() never sends this; the guard stops it if anything ever does
                self.log({"event": "money_guard_refused", "ticket_id": tid, "action": act.key, "amount": str(d.amount)})
                await self.handoff(tid, f"Money guard: ${d.amount} is above the approval limit without an approval.")
                return "handled", f"ticket {tid}: money guard refused ${d.amount}; handed to a person"
            if act.kind == "replacement":
                try:
                    res = await self.do(act, "payments_replacement", {"order_id": oid, "line_id": act.line_ids[0],
                                                                      "ticket_id": tid})
                    no_stock = res is not None and A.out_of_stock(res)
                except WorldError as exc:
                    if not A.out_of_stock(str(exc)) or exc.retryable:
                        raise
                    no_stock = True
                if no_stock and d.if_out_of_stock is not None:
                    self.log({"event": "out_of_stock", "ticket_id": tid, "order_id": oid})
                    return await self.execute(tid, d.if_out_of_stock, again=again, approved=approved)
            elif act.kind == "refund":
                await self.do(act, "payments_refund", {"order_id": oid, "line_id": act.line_ids[0],
                                                       "amount": act.amount, "reason": d.note[:200] or d.outcome,
                                                       "ticket_id": tid})
            elif act.kind == "refund_shipping":
                await self.refund_shipping(tid, act, oid)
            elif act.kind == "credit":
                email = self.emails.get(tid) or await self.customer_email(tid)
                customer = self.customers.get(tid) or email
                await self.do(act, "payments_credit", {"order_id": oid, "line_id": act.line_ids[0] if act.line_ids else None,
                                                       "amount": act.amount, "email": email, "customer_id": customer,
                                                       "reason": d.note[:200] or d.outcome, "ticket_id": tid})
            elif act.kind == "exchange":
                try:
                    await self.do(act, "payments_exchange", {"order_id": oid, "line_id": act.line_ids[0],
                                                             "ticket_id": tid})
                except A.AdapterError:  # the world needs a sku we cannot know (size/colour): a person picks it
                    by_hand.append(f"exchange of line {', '.join(act.line_ids)} (pick the new size or colour)")
            elif act.kind == "label":
                await self.do(act, "payments_label", {"order_id": oid, "line_id": act.line_ids[0], "free": True,
                                                      "ticket_id": tid})
        if by_hand:
            d = dataclasses.replace(d, status="with_person")
            await self.note(tid, "To do by hand (no tool for it in our systems): " + "; ".join(by_hand) + ".")
        await self.finish_ticket(tid, d)
        return "handled", f"ticket {tid}: {'again: ' if again else ''}{d.summary()}"

    def has_tool(self, tool: str) -> bool:
        return not self.tools or tool in self.tools or A.resolve_tool(tool, list(self.tools)) is not None

    async def do(self, act: Action, tool: str, values: dict[str, Any]) -> Any:
        """Do one world action at most once: claim its key first, and send the key as idempotency_key."""
        if not self.store.claim(act.key, act.kind, self.version):
            prev = self.store.action(act.key) or {}
            self.log({"event": "skip_done", "key": act.key, "state": prev.get("state")})
            return json.loads(prev["result_json"]) if prev.get("result_json") else None
        try:
            res = await self.call(tool, {**values, "idempotency_key": act.key})
        except Exception as exc:
            self.store.finish(act.key, False, {"error": str(exc)[:500]})
            self.log({"event": "action_failed", "key": act.key, "tool": tool, "error": str(exc)[:500]})
            raise
        self.store.finish(act.key, True, res)
        self.log({"event": "action_done", "key": act.key, "tool": tool,
                  "amount": None if act.amount is None else str(act.amount)})
        return res

    async def refund_shipping(self, tid: str, act: Action, oid: str | None) -> None:
        """R5: the original shipping is refunded on its own (the world refuses more than a line's paid amount)."""
        schema = (self.tools.get("payments_refund") or {}).get("inputSchema") or {}
        line_required = any(r.lower() in A.SYNONYMS["line_id"] for r in schema.get("required") or [])
        values: dict[str, Any] = {"order_id": oid, "amount": act.amount, "reason": "original shipping fee (R5)",
                                  "ticket_id": tid}
        if line_required:
            values["line_id"] = "SHIP"  # the world's shipping-fee line ("SHIP is the shipping fee")
        try:
            await self.do(act, "payments_refund", values)
        except WorldTrouble as exc:
            if isinstance(exc, WorldError) and exc.retryable:
                raise
            self.log({"event": "shipping_refund_failed", "ticket_id": tid, "error": str(exc)[:300]})
            await self.note(tid, f"Could not refund the original shipping fee ${act.amount} (R5) automatically; "
                                 "a person should refund it by hand.")

    async def request_approval(self, tid: str, d: Decision, act: Action) -> tuple[str, str]:
        existing = self.store.approval_by_key(act.key)
        if existing is not None and existing["state"] == "approved":
            after = Decision.from_dict(existing["decision"])
            if after is not None:
                after.order_id = after.order_id or d.order_id
                status, summary = await self.execute(tid, after, again=True, approved=True)
                return status, f"already approved: {summary}"
        if existing is not None and existing["state"] == "rejected":
            await self.handoff(tid, f"The same request was rejected earlier (approval {existing['approval_id']}).")
            return "handled", f"ticket {tid}: same request was rejected earlier; with a person"
        if existing is None and self.store.claim(act.key, "request_approval", self.version):
            summary = (f"Approval needed: {act.detail}. Order {d.order_id}. Rules {', '.join(d.rules)} "
                       f"(policy {d.policy_version}).")
            try:
                res = await self.call("teamchat_request_approval", {
                    "channel": APPROVAL_CHANNEL, "subject": tid, "amount": act.amount, "reason": summary,
                    "summary": summary, "ticket_id": tid, "order_id": d.order_id, "idempotency_key": act.key})
            except Exception as exc:
                self.store.finish(act.key, False, {"error": str(exc)[:500]})
                raise
            aid = A.approval_id_of(res) or act.key
            self.store.save_approval(aid, act.key, tid, d.after_approval.to_dict() if d.after_approval else {})
            self.store.finish(act.key, True, res)
            self.log({"event": "approval_requested", "ticket_id": tid, "approval_id": aid, "amount": str(act.amount)})
            await self.note(tid, d.note)
        return "deferred", f"ticket {tid}: {d.note or 'waiting for approval'}"

    async def finish_ticket(self, tid: str, d: Decision) -> None:
        if d.reply:
            await self.do(Action("reply", f"reply:{tid}:{short_hash(d.reply)}"), "helpdesk_reply",
                          {"ticket_id": tid, "text": d.reply})
        if d.note:
            await self.note(tid, f"[policy {d.policy_version}] {d.note}")
        if d.status in {"solved", "waiting_on_customer", "with_person"}:
            await self.set_status(tid, d.status)

    async def set_status(self, tid: str, status: str) -> None:
        await self.do(Action("status", f"status:{tid}:{status}"), "helpdesk_set_status",
                      {"ticket_id": tid, "status": status})

    async def note(self, tid: str, text: str) -> None:
        try:
            await self.do(Action("note", f"note:{tid}:{short_hash(text)}"), "helpdesk_note",
                          {"ticket_id": tid, "note": text})
        except WorldTrouble as exc:  # a refused note is never worth failing the ticket for
            if isinstance(exc, WorldError) and exc.retryable:
                raise  # an outage: the ticket is retried later and the note is written then (same key)
            self.log({"event": "note_failed", "ticket_id": tid, "error": str(exc)[:300]})

    async def handoff(self, tid: str, why: str) -> None:
        await self.note(tid, why)
        await self.set_status(tid, "with_person")

    async def customer_email(self, tid: str) -> str | None:
        try:
            email = A.norm_ticket(await self.call("helpdesk_get_ticket", {"ticket_id": tid}))["email"]
        except WorldTrouble:
            return None
        self.emails[tid] = email
        return email

    # -- approvals ----------------------------------------------------------------------------------
    async def find_approval(self, aid: str, tid: str) -> dict[str, Any] | None:
        # the answer can arrive a moment before our own record of the request is saved: wait a little
        for _ in range(10):
            appr = (self.store.approval(aid) if aid else None) or (self.store.approval_by_ticket(tid) if tid else None)
            if appr is not None:
                return appr
            await asyncio.sleep(0.5)
        return None

    async def on_approval(self, payload: dict[str, Any]) -> tuple[str, str]:
        aid = str(A.pick(payload, "approval_id", "request_id", "id", default="") or "")
        tid = str(A.pick(payload, "ticket_id", "subject", default="") or "")
        word = str(A.pick(payload, "decision", "status", "outcome", "result", "verdict", default="")).strip().lower()
        approved = word in APPROVED_WORDS or A.pick(payload, "approved", default=None) is True
        appr = await self.find_approval(aid, tid)
        if appr is None:
            self.log({"event": "unknown_approval", "approval_id": aid, "payload": logs.redact(payload)})
            return "handled", f"approval {aid or '?'}: not one this desk asked for; nothing done"
        aid, tid = appr["approval_id"], appr["ticket_id"]
        event_id = str(A.pick(payload, "event_id", "webhook_id", default="") or f"{aid}:{word}")
        async with self.lock(f"approval:{aid}"):
            first = self.store.first_event(f"approval:{event_id}", "approval.decided")
            appr = self.store.approval(aid) or appr
            if not first or appr["state"] != "pending":
                self.log({"event": "approval_repeat", "approval_id": aid, "state": appr["state"]})
                return "handled", f"approval {aid}: already {appr['state']}; nothing done again"
            if approved:
                after = Decision.from_dict(appr["decision"])
                if after is None:
                    return "handled", f"approval {aid}: nothing was waiting on it"
                self.store.set_approval_state(aid, "approved")
                self.log({"event": "approval_approved", "approval_id": aid, "ticket_id": tid})
                return await self._after_decision(tid, lambda: self.execute(tid, after, approved=True), "approved")
            self.store.set_approval_state(aid, "rejected")
            self.log({"event": "approval_rejected", "approval_id": aid, "ticket_id": tid, "word": word})
            return await self._after_decision(tid, lambda: self.rejected(tid, aid), "rejected")

    async def _after_decision(self, tid: str, work: Any, word: str, attempt: int = 0) -> tuple[str, str]:
        """Finish what a person decided. The decision is already recorded, so if the world is down we
        must finish it ourselves later (a repeat of the same event is ignored on purpose)."""
        try:
            status, summary = await work()
            return status, f"{word}: {summary}"
        except WorldTrouble as exc:
            self.log({"event": "approval_followup_deferred", "ticket_id": tid, "attempt": attempt, "error": str(exc)[:300]})
            if attempt < 6:
                async def later() -> None:
                    await asyncio.sleep(min(60.0, self.retry_base * 1.6 ** (attempt + 1)))
                    await self._after_decision(tid, work, word, attempt + 1)
                self.spawn(later())
            return "deferred", f"{word}: ticket {tid} will be finished shortly (systems busy)"

    async def rejected(self, tid: str, aid: str) -> tuple[str, str]:
        text = ("Hello,\n\nThank you for your patience. Our team has reviewed your request and a member of the "
                "team will contact you about the next steps.\n\nPolicy: R10.\n\nHalden Trail Support")
        await self.do(Action("reply", f"reply:{tid}:{short_hash(text)}"), "helpdesk_reply",
                      {"ticket_id": tid, "text": text})
        await self.handoff(tid, f"Approval {aid} was rejected; the request is with a person (default D2).")
        return "handled", f"approval {aid} rejected: ticket {tid} is with a person"
