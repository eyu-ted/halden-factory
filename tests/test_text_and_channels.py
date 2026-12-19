"""Fixes 8 and 9, from Larkspur run 2's debrief (2 of 42 cases right):

8. The world put a ticket's words BESIDE the record ({"text": "...", "ticket": {"text": ""}}); the app read the
   empty inner field, so 104 tickets read as "unclear" and went to a person.
9. Every team chat call named a channel the world did not know ("team"; a sentence copied from the mold); the world
   answered channel_unknown 845 times, and one refused post held back each ticket's status and reply.
"""

from __future__ import annotations

import types
from decimal import Decimal as D
from pathlib import Path
from typing import Any

from chassis.engine import Engine, channel_forms, channel_refused
from chassis.plan import Approval, Plan, Step
from chassis.policy import Policy
from chassis.store import Store
from chassis.tools import pick, unwrap
from chassis.world import WorldError
from factory import builder

NOW = "2026-12-19T08:21:00+00:00"

# What Larkspur's helpdesk_get_ticket really answered in run 2 (from the run's debrief).
REAL_TICKET = {"merged_into": "", "replies": 0, "text": "One meal was missing from my box.",
               "ticket": {"customer": "cust-LR80", "kind": "missing-item", "order_id": "LRO-80", "status": "open",
                          "text": ""},
               "ticket_id": "LR-80"}


# -- 8: the words beside the record -------------------------------------------------------------------

def test_the_words_beside_the_record_are_read() -> None:
    t = unwrap(REAL_TICKET, "ticket")
    assert pick(t, "text", "message", default="") == "One meal was missing from my box."
    assert t["order_id"] == "LRO-80" and t["kind"] == "missing-item" and t["ticket_id"] == "LR-80"
    assert REAL_TICKET["ticket"]["text"] == ""  # the world's answer itself is not changed


def test_the_records_own_values_win_over_the_ones_beside_it() -> None:
    t = unwrap({"status": "closed", "response": {"ticket": {"status": "open", "text": "hi"}, "status": "x"}}, "ticket")
    assert t == {"status": "open", "text": "hi"}


def test_pick_prefers_a_value_with_something_in_it() -> None:
    assert pick({"text": "", "message": "hi"}, "text", "message") == "hi"
    assert pick({"text": ""}, "text", default="d") == ""  # present but empty, and nothing better: as before
    assert pick({"text": None}, "text", default="d") == "d"
    assert pick({"Text": "A"}, "text") == "A"


# -- 9: channels the world does not know ----------------------------------------------------------------

class Chat:
    """A desk and a team chat that knows only some channels, like Larkspur's. Remembers idempotency keys."""

    def __init__(self, known: tuple[str, ...] = ("accounts",)) -> None:
        self.known = set(known)
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.posts: list[dict[str, Any]] = []
        self.approvals: list[dict[str, Any]] = []
        self.money: list[dict[str, Any]] = []
        self.status: dict[str, str] = {}
        self.replies: dict[str, list[str]] = {}
        self.keys: dict[str, Any] = {}

    async def call(self, name: str, args: dict[str, Any]) -> Any:
        self.calls.append((name, dict(args)))
        k = args.get("idempotency_key")
        if k and k in self.keys:
            return self.keys[k]
        if "channel" in args and args["channel"] not in self.known:
            raise WorldError(f'{name}: {{"error": "channel_unknown"}}')
        out = getattr(self, name)(args)
        if k:
            self.keys[k] = out
        return out

    def chat_post(self, a: dict[str, Any]) -> Any:
        self.posts.append(a)
        return {"ok": True}

    def chat_request_approval(self, a: dict[str, Any]) -> Any:
        self.approvals.append(a)
        return {"approval_id": f"ap{len(self.approvals)}"}

    def pay_refund(self, a: dict[str, Any]) -> Any:
        self.money.append(a)
        return {"refund_id": "r1"}

    def desk_reply(self, a: dict[str, Any]) -> Any:
        self.replies.setdefault(a["ticket_id"], []).append(a["text"])
        return {"ok": True}

    def desk_set_status(self, a: dict[str, Any]) -> Any:
        self.status[a["ticket_id"]] = a["status"]
        return {"ok": True}

    def posts_to(self, tid: str) -> list[dict[str, Any]]:
        return [a for n, a in self.calls if n == "chat_post" and tid in a["text"]]


def handoff(tid: str) -> Plan:
    """What run 2's builder wrote: a post to "team", then the status and a reply."""
    return Plan("handoff", ["D9"], [Step("write", "chat_post", {"channel": "team", "text": f"Ticket {tid}: for a person"},
                                         f"handoff:{tid}")], reply="A person will look at this.", status="with_person")


def refund_after_approval(tid: str) -> Plan:
    pay = Plan("refund", ["R3"], [Step("money", "pay_refund", {"ticket_id": tid, "amount": D("59.00")},
                                       f"refund:{tid}", amount=D("59.00"), cap=D("59.00"))],
               reply="Refunded.", status="solved")
    return Plan("approval", ["R3", "D4"], approval=Approval(D("59.00"), f"refund 59.00 for {tid}",
                                                            f"approval:refund:{tid}", then=pay))


def _schema(*required: str, optional: tuple[str, ...] = ("idempotency_key",)) -> dict[str, Any]:
    props = {k: {"type": "integer" if k == "amount" else "string"} for k in (*required, *optional)}
    return {"inputSchema": {"type": "object", "properties": props, "required": list(required)}}


# As the real tools say: a channel is required (Larkspur's teamchat tools).
SCHEMAS = {"chat_post": _schema("channel", "text", "idempotency_key"),
           "chat_request_approval": _schema("channel", "subject", "amount", "reason", "idempotency_key"),
           "pay_refund": _schema("ticket_id", "amount", "idempotency_key"),
           "desk_reply": _schema("ticket_id", "text", "idempotency_key"),
           "desk_set_status": _schema("ticket_id", "status", "idempotency_key")}


def desk(chat: Chat, tmp: Path, plan_for: Any, channels: tuple[str, ...] = ("accounts",),
         approval_channel: str | None = None) -> Engine:
    async def gather(ctx: Any, kind: str, payload: dict[str, Any], now: Any) -> Any:
        return {"id": ctx.subject}

    product = types.SimpleNamespace(
        REQUEST_KINDS={"ticket.created"}, SUBJECT_ARG="ticket_id", APPROVAL_CHANNEL=approval_channel,
        CHANNELS=list(channels), TOOLS={"reply": "desk_reply", "status": "desk_set_status",
                                        "approval": "chat_request_approval"},
        subject_of=lambda kind, p: p.get("ticket_id"), gather=gather, decide=lambda f, r, p: plan_for(f["id"]),
        keyword_reading=lambda text, choices: {}, text_of=lambda f: "", business_key=lambda f, r: f"ticket:{f['id']}")
    e = Engine(chat, SCHEMAS, Store(tmp / "p.db"), product, [Policy("v1", None, {"approval_limit": "300"})], "1.0.0", tmp)
    e.retry_base = 0.01
    return e


async def test_an_unknown_channel_is_tried_under_a_name_people_gave_and_the_one_that_works_is_kept(tmp_path) -> None:  # noqa: ANN001
    w = Chat(known=("accounts",))
    e = desk(w, tmp_path, handoff)
    status, summary = await e.handle("ticket.created", {"ticket_id": "T1"}, NOW)
    assert status == "handled", summary
    assert [a["channel"] for a in w.posts_to("T1")] == ["team", "#team", "accounts"]
    assert w.posts == [{"channel": "accounts", "text": "Ticket T1: for a person", "idempotency_key": "handoff:T1@accounts"}]
    assert w.status["T1"] == "with_person" and w.replies["T1"] == ["A person will look at this."]
    await e.handle("ticket.created", {"ticket_id": "T2"}, NOW)
    assert [a["channel"] for a in w.posts_to("T2")] == ["accounts"]  # learned: one call, straight to the channel
    assert (tmp_path / "desk.jsonl").read_text(encoding="utf-8").count('"channel_fixed"') == 1


async def test_a_refused_message_never_holds_back_the_status_and_the_reply(tmp_path) -> None:  # noqa: ANN001
    w = Chat(known=())
    e = desk(w, tmp_path, handoff, channels=())
    status, summary = await e.handle("ticket.created", {"ticket_id": "T1"}, NOW)
    assert status == "handled", summary
    assert w.posts == [] and w.status["T1"] == "with_person" and w.replies["T1"] == ["A person will look at this."]
    log = (tmp_path / "desk.jsonl").read_text(encoding="utf-8")
    assert '"channel_unknown"' in log and '"message_refused"' in log
    await e.handle("ticket.created", {"ticket_id": "T2"}, NOW)
    assert w.posts_to("T2") == [] and w.status["T2"] == "with_person"  # no more calls to a channel known to fail


async def test_an_approval_finds_the_channel_people_named(tmp_path) -> None:  # noqa: ANN001
    w = Chat(known=("accounts",))
    e = desk(w, tmp_path, refund_after_approval, approval_channel="approvals")
    status, _ = await e.handle("ticket.created", {"ticket_id": "T3"}, NOW)
    assert status == "deferred" and w.money == []
    assert len(w.approvals) == 1 and w.approvals[0]["channel"] == "accounts"
    assert w.approvals[0]["idempotency_key"] == "approval:refund:T3@accounts"
    status, summary = await e.handle("approval.decided", {"approval_id": "ap1", "decision": "approved"}, NOW)
    assert status == "handled", summary
    assert len(w.money) == 1 and w.status["T3"] == "solved"


async def test_a_refused_approval_request_goes_to_a_person_and_moves_no_money(tmp_path) -> None:  # noqa: ANN001
    w = Chat(known=())
    e = desk(w, tmp_path, refund_after_approval, channels=(), approval_channel=None)
    status, summary = await e.handle("ticket.created", {"ticket_id": "T4"}, NOW)
    assert status == "handled" and "with a person" in summary, summary
    assert w.money == [] and w.approvals == [] and w.status["T4"] == "with_person"


def test_what_counts_as_an_unknown_channel_and_as_a_channel_name() -> None:
    assert channel_refused(WorldError('teamchat_post: {"error": "channel_unknown"}'))
    assert channel_refused(WorldError("refused", data={"error": {"code": "unknown_channel"}}))
    assert not channel_refused(WorldError('payments_refund: {"error": "exceeds_remaining"}'))
    assert channel_forms("#accounts") == ["#accounts", "accounts"] and channel_forms("team") == ["team", "#team"]
    assert channel_forms("teamchat_request_approval; the decision arrives as an approval.decided webhook") == []


# -- 9, in the builder: the names come from what people said ----------------------------------------------

TOOLS = [{"name": "teamchat_request_approval", "inputSchema": {"properties": {"channel": {"type": "string"}}}},
         {"name": "teamchat_post", "inputSchema": {"properties": {"channel": {"type": "string"}}}}]


def test_the_approval_channel_is_one_people_named_not_a_sentence_or_a_tool_name() -> None:
    mold = {"money": {"approval_channel": "teamchat_request_approval; the decision arrives as an approval.decided webhook"},
            "uncited_facts": [{"answer": "Refunds of €300.00 or more need my approval in #accounts before money moves."}],
            "rules": [{"text": "Order #12 is not a channel, and neither is C#."}]}
    assert builder.channels_named(mold) == ["accounts"]
    assert builder.approval_channel_of(mold, TOOLS, ["accounts"]) == "accounts"
    assert builder.approval_channel_of({"money": {"approval_channel": "teamchat_request_approval"}}, TOOLS, []) is None
    assert builder.approval_channel_of({"money": {"approval_channel": "#refund-approvals"}}, TOOLS, []) == "refund-approvals"


def test_the_glue_carries_the_named_channels_for_the_chassis() -> None:
    d = builder.Derived(["ticket.created"], [], "ticket_id", {}, {}, "accounts", "a desk", ["accounts", "kitchen"])
    src = d.product_py()
    assert "APPROVAL_CHANNEL = 'accounts'" in src and "CHANNELS = ['accounts', 'kitchen']" in src
