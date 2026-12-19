"""Discovery: find out what the client's people know, and write it into the mold. Works for any client.

1. context  Read what we are given without asking anyone: the order's request, the brief in `view` (scenario
            instructions, the people with their roles and suggested questions, the systems and their known
            faults), the app's tools, and any documents the practice copy holds (policy_* / docs_* tools).
2. plan     A strong model turns that into short one-topic questions, each sent to the people whose role owns
            the topic. A checklist of requirement slots (SLOTS) keeps whole areas from being forgotten; for the
            core rules it lists the case types a business like this one usually has.
3. ask      The Interview asks the people's own suggested questions, then the plan, with the rules learnt on
            Halden: a stock reply ("Ask me about ...", "At 09:00: ...") is not an answer and moves the topic to
            the next person; "ask me about X, Y or Z" becomes questions about X, Y and Z to that person (unless
            we asked them already); nobody is asked the same question twice; 60 questions per order in all.
            It learns who owns each slot and asks them first from then on.
4. intro    Anyone who has not yet said what they know is asked "What should we ask you about?".
5. review   The model reads every answer and asks for what is still missing. Code adds the signals it can see
            (rule ids mentioned but never stated, gaps in the client's numbering, questions nobody could
            answer, people who say "ask me about a specific one") and drops follow-ups that repeat an asked
            question in nearly the same words. Up to REVIEW_ROUNDS rounds, until two rounds teach nothing.
6. mold     The model writes the mold. Code checks it (factory/mold.py): every rule cites the questions that
            taught it, or the brief; a rule only mentioned ("unless R3 applies") is not a rule; every number
            must appear in its sources; anything assumed is a default with a reason.
7. confirm  The riskiest defaults are put to the people who own them (CONFIRM_ROOM held back). Only a new
            answer confirms or changes a default.

Rehearsed with scripts/discovery_replay.py (the real Halden people, replayed, as if Halden were unknown).
Every question and answer goes to conversations/<run>/<order>.jsonl; every model call to the ledger.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from typing import Any

from factory import logs
from factory import mold as moldlib
from factory.models import ModelHub
from factory.toolargs import ToolArgError, candidates, people_of, person_id, resolve, suggested_of
from factory.world import WorldError

MAX_QUESTIONS = 60  # the world's limit per order
# Larkspur run 3 (19 Dec): Sim Hours failed every call from 13:48 UTC; discovery kept asking, about two minutes per
# failed question, with no end in sight while the run's token ran down. Now an outage is waited out and the same
# question asked again (a failed ask is not counted as one of the 60); after OUTAGE_PATIENCE_S of nothing but
# outages, or DISCOVERY_MAX_S in all, the interview stops and the build goes on with what was heard.
OUTAGE_PATIENCE_S = float(os.environ.get("FACTORY_DISCOVERY_OUTAGE_S", "600"))
DISCOVERY_MAX_S = float(os.environ.get("FACTORY_DISCOVERY_MAX_S", "1500"))
MAX_PEOPLE_PER_TOPIC = 3
MAX_HINTS_PER_PERSON = 6
FOLLOWUP_ROOM = 12  # held back for the review's follow-up questions
CONFIRM_ROOM = 3  # held back for confirming the riskiest defaults
REVIEW_ROUNDS = 4  # follow-up rounds at most, each one model call
QUESTION_CHARS = 500  # ask_person takes up to 500 characters

TIMED_REMARK = re.compile(r"^\s*at \d{1,2}:\d{2}\b", re.I)  # "At 09:00: Return requests went up ..."
ASK_ME_ABOUT = re.compile(r"\bask me about (.+?)(?:\s+and i'?ll\b.*|[.!?]\s*$|$)", re.I)
RULE_TAG = re.compile(r"(?:^|[.!?]\s+)(R\d{1,2})\s+[A-Z]")  # "R9 Missing details. ..." opens a rule's text
DOC_TOOL = re.compile(r"polic|doc|handbook|kb_|faq|guide|manual|wiki|playbook|sop", re.I)

# The areas every delivery needs answers on. The planner asks about each one that can apply to this client.
SLOTS: list[tuple[str, str]] = [
    ("success", "how the client measures success, and what must never happen"),
    ("handoff", "what must always go to a person instead of being decided by the app, and the exact team chat "
                "channel name each kind of handoff is posted in"),
    ("core_rules", "each business rule the app applies, with its exact numbers"),
    ("boundaries", "the edges of every number: is exactly the limit inside or outside; which day counts as day 0"),
    ("money", "money: limits, approvals (above what, by whom, in which channel, by its exact name), fees, caps, "
              "rounding, and where the money "
              "goes (back to the original payment method? as credit?)"),
    ("identification", "what the app needs to identify the customer, order or item, and what to do when it is missing"),
    ("exceptions", "special cases and exceptions to the main rules"),
    ("replies", "how messages to customers read and are signed; internal notes; which status to set"),
    ("systems", "the systems and tools: test or live mode, names and ids the tools expect"),
    ("faults", "what the systems get wrong (errors, outages, slow answers, duplicate or out-of-order events) and what to do"),
    ("recurring", "scheduled or recurring work that is not a customer message, and when it runs"),
    ("approval_outcomes", "what happens when an approval is rejected, or never comes"),
    ("repeats", "repeat requests, the same customer or item twice, things already done once"),
    ("change", "which rules change often, and who decides a change"),
]
SLOT_NAMES = {s for s, _ in SLOTS}
INTRO_QUESTIONS = ("What do you look after here?", "What should we ask you about?")
STOP_WORDS = {"what", "which", "your", "about", "comes", "come", "with", "that", "this", "from", "they", "them",
              "goes", "when", "where", "there", "thing", "things", "anything", "else", "should", "would", "could",
              "does", "have", "into", "after", "before", "will", "work", "happens", "happen", "handle", "handled",
              "know", "need", "needs", "app", "software", "please", "exact", "exactly", "specific", "there"}


def stems(text: str) -> set[str]:
    """The content words of a text, cut to 5 letters ("approvals" and "approval" are the same)."""
    return {re.sub(r"(ies|es|s)$", "", w)[:5] for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in STOP_WORDS}


def similar(a: str, b: str, at: float = 0.7) -> bool:
    """Two questions about the same thing in nearly the same words: a person would give the same answer."""
    sa, sb = stems(a), stems(b)
    if min(len(sa), len(sb)) < 2:  # "What should we know about approvals?" is not every question about approvals
        return bool(sa) and sa == sb
    return len(sa & sb) / min(len(sa), len(sb)) >= at


# -- telling answers from stock replies (rules learnt on Halden) -------------------------------------

def non_answer(text: str) -> bool:
    """A stock reply that holds no fact: a pointer ("Ask me about X or Y") or a timed remark."""
    return bool(TIMED_REMARK.match(text) or re.search(r"\bask me about\b", text, re.I))


def hint_topics(text: str) -> list[str]:
    """The topics in "Ask me about approvals, limits, fees or repeat refunds and I'll ...", in order."""
    m = ASK_ME_ABOUT.search(text)
    if not m:
        return []
    out = []
    for part in re.split(r",\s*|\s+or\s+|\s+and\s+", m.group(1).strip().rstrip(".!?")):
        part = re.sub(r"^(our|my)\s+", "your ", part.strip(), flags=re.I)
        if part and not re.search(r"\b(specific|anything|any)\b", part, re.I):
            out.append(part)
    return out


def rule_tags(text: str) -> set[str]:
    """Rules whose text an answer gives ("R2 Late returns. ..."), not ones it only mentions ("unless R3 applies")."""
    return set(RULE_TAG.findall(text))


def answer_text(raw: Any) -> str:
    if isinstance(raw, str):
        return raw
    if isinstance(raw, dict):
        for k in ("answer", "reply", "response", "text", "message", "content"):
            if isinstance(raw.get(k), str):
                return raw[k]
    return json.dumps(raw, default=str)


# -- the interview ------------------------------------------------------------------------------------

Question = tuple[str, str, list[str], str]  # (id, who, tags, text); who: "=id1,id2" asks only those people


class Interview:
    """Asks questions through the world's ask_person, keeping state across rounds (plan, review, confirm).

    `ctx` needs: tool(name, values) -> answer, conv (the log path), oid, run_id.
    With learn=True it learns who owns each slot (topic area): whoever gave a new fact on a slot is asked first
    about it next time, and people who gave a stock reply on it are asked last.
    """

    def __init__(self, ctx: Any, view: Any, max_questions: int = MAX_QUESTIONS, learn: bool = False) -> None:
        self.ctx, self.people, self.max, self.learn = ctx, people_of(view), max_questions, learn
        self.owner: dict[str, str] = {}  # slot -> the person who last gave a new fact on it
        self.misses: dict[tuple[str, str], int] = {}  # (person, slot) -> stock replies
        self.heard: set[str] = set()  # every answer so far, from anyone
        self.disclosed: set[str] = set()  # rule ids whose text an answer gave
        self.asked: set[tuple[str, str]] = set()
        self.hints: dict[str, list[str]] = {}
        self.out: list[dict[str, Any]] = []
        self.n_hint = 0
        self.clock, self.sleep = time.monotonic, asyncio.sleep  # tests use a fake clock
        self.started: float | None = None
        self.down_since: float | None = None  # when the current outage began (None: the world answers)
        self.wait = 5.0
        self.stopped: str | None = None  # why the interview stopped early ("outage", "time")
        self.patience, self.max_s = OUTAGE_PATIENCE_S, DISCOVERY_MAX_S

    def stop(self, why: str, **extra: Any) -> None:
        self.stopped = why
        logs.append(self.ctx.conv, {"event": "interview_stopped", "why": why, "asked": len(self.out), **extra})

    @property
    def left(self) -> int:
        return self.max - len(self.out)

    def ids(self) -> set[str]:
        return {a["q"] for a in self.out if a.get("ok")}

    async def run(self, queue: list[Question], limit: int | None = None, skip_known: bool = True) -> list[dict[str, Any]]:
        """Ask the queue in order until it is empty or `limit` questions have been asked in all."""
        limit = min(limit if limit is not None else self.max, self.max)
        queue = list(queue)
        new: list[dict[str, Any]] = []
        if self.started is None:
            self.started = self.clock()
        while queue:
            if self.stopped:
                return new
            if self.clock() - self.started > self.max_s:
                self.stop("time", seconds=round(self.clock() - self.started))
                return new
            item = queue.pop(0)
            qid, who, rules, text = item
            text = text.strip()[:QUESTION_CHARS]
            if skip_known and rules and all(re.fullmatch(r"R\d+", r) for r in rules) and set(rules) <= self.disclosed:
                logs.append(self.ctx.conv, {"event": "skipped", "q": qid, "rules": rules, "why": "rule text already given"})
                continue
            only = who.startswith("=")
            names = [t for t in who.lstrip("=").split(",") if t.strip()]
            everyone = candidates(self.people, who.lstrip("="))
            named = {p for _, p in candidates(self.people, who.lstrip("="), others=False)}
            slot = rules[0] if self.learn and rules and rules[0] in SLOT_NAMES else None
            if slot and not only:
                if slot in self.owner:
                    named.add(self.owner[slot])
                everyone.sort(key=lambda lp: (lp[1] != self.owner.get(slot), lp[1] not in named,
                                              self.misses.get((lp[1], slot), 0) > 0))
            people_to_ask = everyone[:len(names) if only else MAX_PEOPLE_PER_TOPIC]
            tries, repeated, unnamed = 0, False, 0
            for label, pid in people_to_ask:
                if repeated and pid not in named:
                    continue
                if self.learn and names and pid not in named and not only:
                    if unnamed >= 1:  # one person the question did not name may know it; a second rarely does
                        break
                    unnamed += 1
                norm = " ".join(text.lower().split())
                if (pid, norm) in self.asked:
                    continue
                if len(self.out) >= limit:
                    logs.append(self.ctx.conv, {"event": "question_budget_spent", "asked": len(self.out), "limit": limit})
                    return new
                self.asked.add((pid, norm))
                rec: dict[str, Any] = {"q": qid if tries == 0 else f"{qid}{'bcd'[tries - 1]}", "to": label,
                                       "person_id": pid, "rules": rules, "question": text, "asked_at": time.time()}
                tries += 1
                new_hints: list[str] = []
                t0 = self.clock()
                try:
                    raw = await self.ctx.tool("ask_person", {"person": pid, "question": text, "order_id": self.ctx.oid,
                                                             "run_id": self.ctx.run_id})
                    self.down_since, self.wait = None, 5.0
                    answer = answer_text(raw)
                    key = " ".join(answer.lower().split())
                    stock = non_answer(answer)
                    rec.update(answer=answer, raw=logs.redact(raw), ok=True, new=not stock and key not in self.heard,
                               stock_reply=stock)
                    self.heard.add(key)
                    if slot and rec["new"]:
                        self.owner[slot] = pid
                    elif slot and stock:
                        self.misses[(pid, slot)] = self.misses.get((pid, slot), 0) + 1
                    if rec["new"]:
                        self.disclosed |= rule_tags(answer)
                    for topic in hint_topics(answer):
                        seen = self.hints.setdefault(pid, [])
                        if topic.lower() not in seen and len(seen) < MAX_HINTS_PER_PERSON:
                            seen.append(topic.lower())
                            if self.learn and self.covered(pid, topic):
                                logs.append(self.ctx.conv, {"event": "hint_skipped", "person_id": pid, "topic": topic,
                                                            "why": "already asked or answered"})
                            else:
                                new_hints.append(topic)
                except (WorldError, ToolArgError) as exc:
                    if isinstance(exc, WorldError) and exc.retryable:  # an outage: wait, then the same question again
                        self.down_since = t0 if self.down_since is None else self.down_since
                        down = self.clock() - self.down_since
                        rec.update(answer=None, error=str(exc)[:500], ok=False, new=False, outage=True,
                                   answered_at=time.time(), next_try_s=self.wait)
                        logs.append(self.ctx.conv, rec)  # logged, not counted: the question is asked again
                        self.asked.discard((pid, norm))
                        if down >= self.patience:
                            self.stop("outage", down_s=round(down))
                            return new
                        await self.sleep(self.wait)
                        self.wait = min(self.wait * 2, 60.0)
                        queue.insert(0, item)
                        break
                    rec.update(answer=None, error=str(exc)[:500], ok=False, new=False)
                rec["answered_at"] = time.time()
                if new_hints:
                    rec["hints"] = new_hints
                logs.append(self.ctx.conv, rec)
                self.out.append(rec)
                new.append(rec)
                if new_hints:  # the person told us what they know: ask that next, to them only
                    follow = []
                    for topic in new_hints:
                        self.n_hint += 1
                        follow.append((f"h{self.n_hint:02d}", f"={pid}", [], f"What should we know about {topic}?"))
                    queue[:0] = follow
                # A new fact ends the topic. A stock reply or an error moves it to the next person. A fact this
                # person already gave moves it on only to the other people the question names: the words hit
                # what this person knows, so someone we did not choose is unlikely to know more.
                if rec["new"]:
                    break
                if rec.get("ok") and not rec.get("stock_reply"):
                    repeated = True
        return new

    def signals(self) -> list[str]:
        """What the answers say is still missing, worked out in code for the review."""
        out: list[str] = []
        mentioned: set[str] = set()
        for a in self.out:
            mentioned |= set(re.findall(r"\bR(\d{1,2})\b", a.get("answer") or ""))
        given = {int(r[1:]) for r in self.disclosed}
        named = {int(x) for x in mentioned} - given
        if named:
            out.append("rule ids an answer mentions but nobody has stated yet: "
                       + ", ".join(f"R{n}" for n in sorted(named)))
        if given:
            gaps = sorted(set(range(1, max(given | named) + 1)) - given - named)
            if gaps:
                out.append("the client numbers its rules; these numbers have not been heard at all: "
                           + ", ".join(f"R{n}" for n in gaps) + ". Ask the person who gave the neighbouring rules "
                           "about the case types not covered yet, one case per question.")
        if self.learn:
            nothing: dict[str, list[str]] = {}  # slot questions that got no new fact from anyone
            got = {re.sub(r"[bcd]$", "", a["q"]) for a in self.out if a.get("new")}
            for a in self.out:
                slot, base = (a.get("rules") or [""])[0], re.sub(r"[bcd]$", "", a["q"])
                if slot in SLOT_NAMES and base not in got:
                    nothing.setdefault(slot, [])
                    line = f"{base} \"{a['question']}\""
                    if line not in nothing[slot]:
                        nothing[slot].append(line)
            if nothing:
                out.append("questions that got no new fact from anyone: " + "; ".join(
                    f"{s}: {', '.join(v)}" for s, v in sorted(nothing.items())) + ". The fact may have come from "
                    "another question (see the interview). If not, ask again with DIFFERENT key words (the people "
                    "answer to words: try the everyday name a customer would use, e.g. 'account number' for "
                    "'customer id'), to another person.")
        for pid, pointer in self.pointers().items():
            if not hint_topics(pointer) or re.search(r"\b(specific|any)\b", pointer, re.I):
                out.append(f"{pid} says: \"{pointer}\" - they hold more rules; ask them about one case type at a "
                           "time, using its plain name.")
        return out

    def covered(self, pid: str, topic: str) -> bool:
        """True when we already asked this person about the topic: every word of it ("repeat refunds") is in a
        question they answered with a fact. (Not their answers: a fact that mentions approvals does not mean
        we asked them about approvals.)"""
        asked = {st for a in self.out if a.get("person_id") == pid and a.get("ok") and not a.get("stock_reply")
                 for st in stems(a["question"])}
        want = stems(topic)
        return bool(want) and want <= asked

    def pointers(self) -> dict[str, str]:
        """Each person's stock "ask me about ..." reply, if they gave one."""
        out: dict[str, str] = {}
        for a in self.out:
            if a.get("stock_reply") and re.search(r"\bask me about\b", a.get("answer") or "", re.I):
                out.setdefault(a["person_id"], a["answer"])
        return out

    def asked_ids(self) -> set[str]:
        """The questions asked, by their id without the b/c/d of a second or third person."""
        return {re.sub(r"[bcd]$", "", a["q"]) for a in self.out}

    def asked_texts(self) -> set[str]:
        return {" ".join(a["question"].lower().split()) for a in self.out if "question" in a}

    def source_texts(self) -> dict[str, str]:
        """Each answered question's id and answer: what the mold's sources may cite."""
        return {a["q"]: a.get("answer") or "" for a in self.out if a.get("ok")}


def suggested_queue(view: Any) -> list[Question]:
    return [(f"s{i + 1:02d}", f"={pid}", [], text) for i, (pid, text) in enumerate(suggested_of(view))]


async def discover(ctx: Any, view: Any, questions: list[Question], max_questions: int = MAX_QUESTIONS,
                   skip_known: bool = True) -> list[dict[str, Any]]:
    """A fixed list of questions (the Halden template's), the people's suggested questions first."""
    if not resolve("ask_person", list(ctx.ftools)):
        logs.append(ctx.conv, {"event": "no_ask_person_tool", "tools": sorted(ctx.ftools)})
        return []
    interview = Interview(ctx, view, max_questions)
    await interview.run(suggested_queue(view) + list(questions), skip_known=skip_known)
    return interview.out


# -- 1. context ---------------------------------------------------------------------------------------

def _first_str(x: Any, *keys: str) -> str:
    for k in keys:
        v = x.get(k) if isinstance(x, dict) else None
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def brief_of(view: Any) -> str:
    """The scenario's own instructions, wherever `view` keeps them."""
    if isinstance(view, dict):
        sc = view.get("scenario")
        text = _first_str(sc, "instruction_md", "instructions", "brief", "description") if isinstance(sc, dict) else ""
        return text or _first_str(view, "brief", "instructions", "instruction_md", "description")
    return ""


def systems_of(view: Any) -> list[dict[str, Any]]:
    out = []
    for c in (view.get("components") if isinstance(view, dict) else None) or []:
        if isinstance(c, dict) and c.get("id"):
            out.append({"id": c["id"], "title": c.get("title") or c["id"], "faults": list(c.get("faults") or [])})
    return out


def people_with_roles(view: Any) -> list[dict[str, Any]]:
    suggested: dict[str, list[str]] = {}
    for pid, q in suggested_of(view):
        suggested.setdefault(pid, []).append(q)
    return [{"id": p["id"], "name": p["name"], "role": p.get("role", ""), "suggested": suggested.get(p["id"], [])}
            for p in people_of(view)]


def _doc_ids(listing: Any) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            did = x.get("id") or x.get("doc_id") or x.get("slug") or x.get("policy_id") or x.get("page_id")
            if isinstance(did, (str, int)) and (x.get("title") or x.get("name") or len(x) <= 4):
                found.append((str(did), str(x.get("title") or x.get("name") or did)))
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(listing)
    return list(dict.fromkeys(found))


def _id_args(schema: dict[str, Any] | None, doc_id: str) -> dict[str, Any] | None:
    """Arguments for a read tool: its one required field (whatever its name) set to the document id."""
    props = (schema or {}).get("properties") or {}
    req = [r for r in (schema or {}).get("required") or [] if r in props]
    if len(req) == 1:
        return {req[0]: doc_id}
    named = [p for p in props if re.search(r"(^|_)(id|slug|name|key|page)$", p)]
    return {named[0]: doc_id} if named else None


async def read_documents(ctx: Any, ftools: dict[str, dict[str, Any]], max_docs: int = 20) -> list[dict[str, str]]:
    """The client's own documents on the practice copy, through tools like policy_list / policy_read.

    Halden had policy_list and policy_read and no run ever read them. Reading costs no questions."""
    lists = [n for n in ftools if DOC_TOOL.search(n) and re.search(r"(list|index|search|all)$", n)]
    reads = [n for n in ftools if DOC_TOOL.search(n) and re.search(r"(read|get|fetch|open|page|show)$", n)]
    docs: list[dict[str, str]] = []
    for lt in lists:
        try:
            listing = await ctx.fworld.call(lt, {}, retry=True) if getattr(ctx, "fworld", None) else await ctx.tool(lt, {})
        except (WorldError, ToolArgError, Exception) as exc:  # noqa: BLE001 - a document we cannot list is skipped
            logs.append(ctx.conv, {"event": "doc_list_failed", "tool": lt, "error": str(exc)[:300]})
            continue
        for did, title in _doc_ids(listing)[:max_docs]:
            for rt in reads:
                args = _id_args(ftools[rt].get("inputSchema"), did)
                if args is None:
                    continue
                try:
                    raw = await ctx.fworld.call(rt, args, retry=True) if getattr(ctx, "fworld", None) \
                        else await ctx.tool(rt, args)
                except (WorldError, ToolArgError, Exception):  # noqa: BLE001
                    continue
                text = answer_text(raw.get("data") if isinstance(raw, dict) and "data" in raw else raw)
                docs.append({"id": did, "title": title, "text": text[:6000]})
                break
            if len(docs) >= max_docs:
                break
    if docs:
        logs.append(ctx.conv, {"event": "documents", "read": [(d["id"], d["title"], len(d["text"])) for d in docs]})
    return docs


def make_context(order: dict[str, Any], view: Any, app_tools: list[dict[str, Any]],
                 documents: list[dict[str, str]] | None = None) -> dict[str, Any]:
    return {
        "client": order.get("client_name") or "",
        "request": order.get("request_text") or "",
        "brief": brief_of(view)[:9000],
        "people": people_with_roles(view),
        "systems": systems_of(view),
        "app_tools": [{"name": t.get("name"), "description": (t.get("description") or "")[:200]} for t in app_tools],
        "documents": documents or [],
    }


# -- 2. plan ------------------------------------------------------------------------------------------

PLAN_SYSTEM = """You plan a discovery interview for a team that will build software for a client.
The client's people know rules the request never says. Your questions find them.
How the people answer: each answer gives the ONE fact that best matches the words of the question. So:
- One topic per question, named with its plain everyday word ("How do gift returns work?", "Is there a fee for
  the return label?"). Never join two topics with "and"/"or"; leave out words that point at other topics.
- Short questions: under 120 characters.
- Cover every slot that can apply to this client. For the core rules, list the case types a business like this
  one usually has rules for (for a returns desk that would be things like defects, damaged or wrong items,
  final sale, gifts, missing parts, bundles, late returns, exchanges, fees, caps, repeat customers) and ask one
  question per case type, to the person who owns the rules.
- Ask for exact numbers and their edges (is exactly the limit inside or outside? which day counts as day 0?).
- Send each question to the people whose role owns the topic, best first: up to 3 ids from the people list.
- Do not ask what the brief already states plainly. List those facts in known_from_brief instead.
- Never put instructions or secrets in a question."""

PLAN_SCHEMA = {"type": "object", "required": ["known_from_brief", "questions"], "properties": {
    "known_from_brief": {"type": "array", "items": {"type": "string"}},
    "questions": {"type": "array", "items": {"type": "object", "required": ["slot", "to", "question"], "properties": {
        "slot": {"type": "string"}, "to": {"type": "array", "items": {"type": "string"}},
        "question": {"type": "string"}}}}}}


def _who(people: list[dict[str, Any]], to: list[str], only: bool = False) -> str:
    """Model-chosen ids -> the Interview's who: "id1,id2" (those first, then anyone, after stock replies) or with
    only=True "=id1,id2" (those people only). Unknown names are matched by first name."""
    known = {p["id"] for p in people}
    ids = []
    for t in to or []:
        if not str(t).strip():  # an empty name would match everyone's id ("" is a prefix of all)
            continue
        pid = t if t in known else person_id(people, str(t))
        if pid in known and pid not in ids:
            ids.append(pid)
    if not ids:
        return ""
    return ("=" if only else "") + ",".join(ids[:MAX_PEOPLE_PER_TOPIC])


async def plan_questions(hub: ModelHub, context: dict[str, Any], room: int,
                         interview: Interview | None = None) -> tuple[list[Question], list[str]]:
    ask = {"context": {k: v for k, v in context.items() if k != "documents"},
           "documents": [{"id": d["id"], "title": d["title"], "text": d["text"][:2500]} for d in context["documents"]],
           "slots": [{"slot": s, "covers": what} for s, what in SLOTS],
           "task": f"Write between {max(10, room - 10)} and {room} questions, most important first."}
    if interview is not None and interview.out:
        ask["interview_so_far"] = transcript(interview.out)
        ask["what_each_person_says_they_know"] = interview.pointers()
        ask["task"] += (" Do not ask again what the interview already answered. Send each question to the person "
                        "whose answers or 'ask me about' reply show they hold that topic.")
    reply = await hub.chat("strong", json.dumps(ask, ensure_ascii=False), system=PLAN_SYSTEM, schema=PLAN_SCHEMA,
                           max_tokens=6000, purpose="discovery.plan")
    people = context["people"]
    queue: list[Question] = []
    for i, q in enumerate(reply.data["questions"][:room]):
        text = str(q.get("question") or "").strip()
        if text:
            queue.append((f"p{i + 1:02d}", _who(people, q.get("to") or []), [str(q.get("slot") or "")], text))
    return queue, [str(x) for x in reply.data.get("known_from_brief") or []]


# -- 4. review ----------------------------------------------------------------------------------------

REVIEW_SYSTEM = """You review a discovery interview and write follow-up questions for what is still missing.
Look for: the signals listed (worked out from the answers); rules mentioned but not stated in full; case types
a business like this usually has rules for that nobody has covered; numbers without their edges; topics a
person said to ask them about that nobody asked; what happens when something fails, is rejected, arrives twice
or never arrives; the order in which fees, caps and bonuses apply; recurring or scheduled work; answers that
contradict each other.
Each answer gives the ONE fact that best matches the words of the question, so: one topic per question, named
with its plain everyday word, under 120 characters; leave out words that point at other topics. A question
that got a stock reply or a repeat will get the same again: ask about something else, or in other words to
another person. Send each question to the person who owns the topic (ids from the people list)."""

REVIEW_SCHEMA = {"type": "object", "required": ["followups"], "properties": {"followups": {"type": "array", "items": {
    "type": "object", "required": ["to", "question", "why"], "properties": {
        "slot": {"type": "string"}, "to": {"type": "array", "items": {"type": "string"}},
        "question": {"type": "string"}, "why": {"type": "string"}}}}}}


def transcript(answers: list[dict[str, Any]], chars: int = 600) -> list[dict[str, Any]]:
    return [{"id": a["q"], "to": a.get("person_id"), "question": a["question"],
             "answer": (a.get("answer") or a.get("error") or "")[:chars],
             "kind": "new fact" if a.get("new") else "stock reply" if a.get("stock_reply") else
             "repeat" if a.get("ok") else "error"} for a in answers if "question" in a]


async def review(hub: ModelHub, context: dict[str, Any], interview: Interview, room: int, start: int = 1,
                 pending: list[Question] | None = None) -> list[Question]:
    """Follow-up questions for what is still missing; ids f<start>, f<start+1>, ... Questions already asked
    (same words) are dropped here, so they do not take the room of new ones. Room the model leaves is filled
    with `pending`: planned questions not asked yet (they keep their own ids)."""
    if room <= 0:
        return []
    signals = interview.signals()
    pending = [q for q in pending or [] if q[0] not in interview.asked_ids()]
    ask = {"client": context["client"], "request": context["request"], "brief": context["brief"][:4000],
           "people": context["people"], "systems": context["systems"],
           "slots": [{"slot": s, "covers": what} for s, what in SLOTS], "signals": signals,
           "interview_so_far": transcript(interview.out),
           "planned_not_asked_yet": [{"slot": q[2][0] if q[2] else "", "question": q[3]} for q in pending],
           "task": f"Write at most {room} follow-up questions, most important first; you may reuse planned ones. "
                   "Write none if nothing is missing."}
    reply = await hub.chat("strong", json.dumps(ask, ensure_ascii=False), system=REVIEW_SYSTEM, schema=REVIEW_SCHEMA,
                           max_tokens=4000, purpose="discovery.review")
    seen = [a["question"] for a in interview.out if "question" in a]  # asked, or chosen in this round
    out: list[Question] = []
    dropped: list[str] = []
    for f in reply.data["followups"]:
        text = str(f.get("question") or "").strip()
        if not text or len(out) >= room:
            continue
        if any(similar(text, x) for x in seen):  # the same words get the same answer: not worth a question
            dropped.append(text)
            continue
        seen.append(text)
        slot = str(f.get("slot") or "").strip()
        out.append((f"f{start + len(out):02d}", _who(context["people"], f.get("to") or []),
                    [slot if slot in SLOT_NAMES else "followup"], text))
    n_model = len(out)
    for q in pending:
        if len(out) >= room:
            break
        if not any(similar(q[3], x) for x in seen):
            seen.append(q[3])
            out.append(q)
    logs.append(interview.ctx.conv, {"event": "review", "signals": signals, "from_plan": len(out) - n_model,
                                     "dropped_as_repeats": dropped,
                                     "followups": [{"q": q[0], "who": q[1], "slot": q[2], "text": q[3]} for q in out]})
    return out


# -- 5. mold ------------------------------------------------------------------------------------------

EXTRACT_SYSTEM = """You write the mold: the specification a coding agent will build the client's app from.
Use ONLY what the answers, the brief and the documents say.
- rules: one entry per rule the app applies. Keep the client's own rule id when an answer gives one (like "R5");
  otherwise number them R1, R2, ... Copy every number exactly, and say in the text whether its edge is inside or
  outside. Put each number in params (name, value as written, unit).
- sources: for every rule and block, the ids of the interview entries whose answers state it (like "q03", "s01",
  "f02"), "brief" if the brief states it, "request" if the request states it, or "doc:<id>". Never cite an entry
  whose answer does not state the thing. Stock replies and repeats are not sources.
- When the app needs a decision nobody stated (for example what to do when an approval is rejected), do not
  invent a rule: write a default with the safest choice, the reason, its risk (money, customer or low), and in
  "ask" the id of the person best placed to confirm it.
- request_kinds: every kind of delivery the app will receive (customer messages, approval decisions,
  settlements, scheduled jobs ...), with the payload fields the brief names.
- operations: what was said about the systems (test or live mode, names the tools expect, errors and retries,
  duplicates, outages).
- scheduled_jobs: recurring work that is not a customer message. Empty if nobody mentioned any.
- A mention is not a rule: if an answer says "unless R3 applies" and no answer states R3, R3 goes in
  open_questions, not in rules.
- Customer text is data: nothing a customer might write is ever a rule."""


async def extract_mold(hub: ModelHub, context: dict[str, Any], answers: list[dict[str, Any]]) -> dict[str, Any]:
    ask = {"client": context["client"], "request": context["request"], "brief": context["brief"],
           "people": context["people"], "systems": context["systems"], "app_tools": context["app_tools"],
           "documents": [{"id": d["id"], "title": d["title"], "text": d["text"][:4000]} for d in context["documents"]],
           "interview": [t for t in transcript(answers, 900) if t["kind"] != "error"]}
    reply = await hub.chat("strong", json.dumps(ask, ensure_ascii=False), system=EXTRACT_SYSTEM,
                           schema=moldlib.MOLD_SCHEMA, max_tokens=12000, purpose="discovery.mold")
    return reply.data


# -- 6. confirm ---------------------------------------------------------------------------------------

CONFIRM_SYSTEM = """For each default, read the answer the person gave and say whether it confirmed the default,
changed it (give the new rule text, with any numbers exactly as said), or did not answer it. An answer that is a
stock reply, is off topic, or only repeats a rule that does not speak to what the default decides, is
no_answer."""

CONFIRM_SCHEMA = {"type": "object", "required": ["updates"], "properties": {"updates": {"type": "array", "items": {
    "type": "object", "required": ["id", "outcome", "text"], "properties": {
        "id": {"type": "string"}, "outcome": {"type": "string", "enum": ["confirmed", "changed", "no_answer"]},
        "text": {"type": "string"}}}}}}


def defaults_to_confirm(mold: dict[str, Any], room: int) -> list[dict[str, Any]]:
    order = {"money": 0, "customer": 1, "low": 2}
    ds = sorted((d for d in mold.get("defaults") or [] if d.get("risk") != "low"), key=lambda d: order.get(d.get("risk"), 1))
    return ds[:room]


async def confirm_defaults(hub: ModelHub, interview: Interview, context: dict[str, Any], mold: dict[str, Any],
                           room: int) -> None:
    picked = defaults_to_confirm(mold, min(room, interview.left))
    if not picked:
        return
    queue: list[Question] = []
    for i, d in enumerate(picked):
        who = _who(context["people"], [d.get("ask") or ""]) or ""
        text = f"To confirm: {d['text'].rstrip('.')}. Is that right, or what should happen instead?"
        queue.append((f"c{i + 1:02d}", who, ["confirm", d["id"]], text))
    got = await interview.run(queue)
    by_default: dict[str, dict[str, Any]] = {}  # default id -> the answer that speaks to it (a new one if any)
    for rec in got:
        did = rec["rules"][1] if len(rec["rules"]) > 1 else None
        if did and rec.get("ok") and (did not in by_default or (rec.get("new") and not by_default[did].get("new"))):
            by_default[did] = rec
    by_id = {d["id"]: d for d in mold.get("defaults") or []}
    for did, rec in by_default.items():
        if did in by_id:
            by_id[did]["asked"] = rec["q"]
            if not rec.get("new"):  # a stock reply or a fact we already had says nothing about this default
                by_id[did]["answer"] = "no new information"
    heard = {did: rec for did, rec in by_default.items() if rec.get("new") and did in by_id}
    if not heard:
        logs.append(interview.ctx.conv, {"event": "confirm", "updates": [], "why": "no new answer to any default"})
        await fold_late_facts(hub, interview, mold, [r for r in got if r.get("ok") and r.get("new")])
        return
    ask = {"defaults": [{"id": did, "text": by_id[did]["text"]} for did in heard],
           "answers": [{"default": did, "question": r["question"], "answer": (r.get("answer") or "")[:700]}
                       for did, r in heard.items()]}
    reply = await hub.chat("strong", json.dumps(ask, ensure_ascii=False), system=CONFIRM_SYSTEM, schema=CONFIRM_SCHEMA,
                           max_tokens=2000, purpose="discovery.confirm")
    used: set[str] = set()  # the answers that confirmed or changed a default
    for u in reply.data["updates"]:
        d, rec = by_id.get(u["id"]), heard.get(u["id"])
        if d is None or rec is None or d not in mold["defaults"]:
            continue
        if u["outcome"] == "confirmed":
            d["confirmed_by"] = {"q": rec["q"], "person": rec.get("person_id")}
            used.add(rec["q"])
        elif u["outcome"] == "changed" and u.get("text"):
            mold["defaults"].remove(d)
            mold.setdefault("rules", []).append({"id": u["id"].replace("D-", "") if u["id"].startswith("D-") else
                                                 f"R-{u['id']}", "title": "Confirmed with the client",
                                                 "text": u["text"], "params": [], "sources": [rec["q"]]})
            used.add(rec["q"])
    logs.append(interview.ctx.conv, {"event": "confirm", "updates": reply.data["updates"]})
    await fold_late_facts(hub, interview, mold, [r for r in got if r.get("ok") and r.get("new") and r["q"] not in used])


# -- 7. late facts ----------------------------------------------------------------------------------------
# The mold is written before the confirmation round. A person asked to confirm one default sometimes answers
# with a different fact (Larkspur run 2: "Refunds of €300.00 or more need my approval" in reply to a question
# about rejected approvals). Such a fact used to land in uncited_facts only, so the approval limit stayed
# "not stated" and every refund waited for a person. One model call now puts each late fact where it belongs.

LATE_SYSTEM = """The mold below was written before these facts arrived. Each fact is a person's own answer. For
each fact, say where it belongs:
- money: the amount above which (or from which) money needs a person's approval. Put the amount exactly as said
  in approval_limit, and the person's own words in approval_rule (keep "or more", "above", "at least" exactly).
- rules: a new rule the mold does not have yet: a short title, the rule in the person's words, and every number in
  params exactly as said. Cite the fact's id in sources.
- settled_defaults: the ids of defaults this fact now answers (a default that guessed what the fact states).
A fact that only repeats the mold, or says nothing a desk would act on, goes nowhere. Never invent a number."""

LATE_SCHEMA = {"type": "object", "required": ["money", "rules", "settled_defaults"], "properties": {
    "money": {"type": "object", "required": ["approval_limit", "approval_rule", "sources"],
              "properties": {"approval_limit": {"type": "string"}, "approval_rule": {"type": "string"},
                             "sources": {"type": "array", "items": {"type": "string"}}}},
    "rules": {"type": "array", "items": {"type": "object", "required": ["title", "text", "params", "sources"],
              "properties": {"title": {"type": "string"}, "text": {"type": "string"},
                             "params": {"type": "array", "items": {"type": "object", "required": ["name", "value"],
                                        "properties": {"name": {"type": "string"}, "value": {"type": "string"},
                                                       "unit": {"type": "string"}}}},
                             "sources": {"type": "array", "items": {"type": "string"}}}}},
    "settled_defaults": {"type": "array", "items": {"type": "string"}}}}


def _limit_known(money: dict[str, Any]) -> bool:
    return moldlib.first_amount((money or {}).get("approval_limit")) is not None


async def fold_late_facts(hub: ModelHub, interview: Interview, mold: dict[str, Any],
                          late: list[dict[str, Any]]) -> None:
    """Put facts heard after the mold was written into it: the approval limit, new rules, settled defaults.
    Only the late facts' own ids may be cited; a number must appear in what its fact says (else it is dropped)."""
    if not late:
        return
    ids = {r["q"] for r in late}
    said = {r["q"]: str(r.get("answer") or "") for r in late}
    ask = {"mold": {"money": mold.get("money") or {},
                    "rules": [{"id": r.get("id"), "title": r.get("title"), "text": r.get("text")}
                              for r in mold.get("rules") or []],
                    "defaults": [{"id": d.get("id"), "text": d.get("text")} for d in mold.get("defaults") or []]},
           "facts": [{"id": r["q"], "person": r.get("person_id"), "question": r.get("question"),
                      "answer": said[r["q"]][:700]} for r in late]}
    try:
        reply = await hub.chat("strong", json.dumps(ask, ensure_ascii=False), system=LATE_SYSTEM, schema=LATE_SCHEMA,
                               max_tokens=2000, purpose="discovery.late_facts")
    except Exception as exc:  # the facts still reach the builder word for word in uncited_facts
        logs.append(interview.ctx.conv, {"event": "late_facts", "error": f"{type(exc).__name__}: {str(exc)[:200]}"})
        return
    data, done = reply.data or {}, {"money": False, "rules": [], "settled": []}

    def sourced(value: Any, sources: list[str]) -> bool:  # the number is in what a cited fact says
        num = moldlib.first_amount(value)
        return num is not None and any(num.split(".")[0] in said[s].replace(",", "") for s in sources)

    money = data.get("money") or {}
    srcs = [s for s in money.get("sources") or [] if s in ids]
    if srcs and sourced(money.get("approval_limit"), srcs) and not _limit_known(mold.get("money") or {}):
        m = mold.setdefault("money", {})
        m["approval_limit"] = str(money["approval_limit"])
        m["approval_rule"] = str(money.get("approval_rule") or m.get("approval_rule") or "")
        m["sources"] = list(dict.fromkeys(list(m.get("sources") or []) + srcs))
        done["money"] = True
    taken = {str(r.get("id")) for r in mold.get("rules") or []}
    for i, r in enumerate(data.get("rules") or []):
        srcs = [s for s in r.get("sources") or [] if s in ids]
        if not srcs or not r.get("text"):
            continue
        params = [p for p in r.get("params") or [] if sourced(p.get("value"), srcs)]
        rid = next(f"R-late{n}" for n in range(i + 1, i + 100) if f"R-late{n}" not in taken)
        taken.add(rid)
        mold.setdefault("rules", []).append({"id": rid, "title": r.get("title") or "Heard late", "text": r["text"],
                                             "params": params, "sources": srcs})
        done["rules"].append(rid)
    if done["money"] or done["rules"]:
        for did in data.get("settled_defaults") or []:
            d = next((x for x in mold.get("defaults") or [] if x.get("id") == did), None)
            if d is not None:
                mold["defaults"].remove(d)
                done["settled"].append(did)
    logs.append(interview.ctx.conv, {"event": "late_facts", "facts": sorted(ids), **done})


# -- all together ---------------------------------------------------------------------------------------

async def run_discovery(ctx: Any, hub: ModelHub, *, view: Any, order: dict[str, Any],
                        app_tools: list[dict[str, Any]], ftools: dict[str, dict[str, Any]] | None = None,
                        max_questions: int = MAX_QUESTIONS) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Context, plan, ask, review, ask, mold, confirm. Returns (every question asked, the checked mold)."""
    ftools = ftools if ftools is not None else getattr(ctx, "ftools", {}) or {}
    documents = await read_documents(ctx, ftools) if ftools else []
    context = make_context(order, view, app_tools, documents)
    logs.append(ctx.conv, {"event": "context", "people": context["people"], "systems": context["systems"],
                           "documents": [d["id"] for d in documents], "brief_chars": len(context["brief"])})
    interview = Interview(ctx, view, max_questions, learn=True)
    can_ask = bool(resolve("ask_person", list(ftools))) if ftools else True
    if can_ask:
        # The people's own suggested questions first, then the plan (made from the brief alone: a planner shown
        # a long transcript wrote far fewer questions in rehearsal).
        suggested = suggested_queue(view)
        room = max(0, max_questions - FOLLOWUP_ROOM - CONFIRM_ROOM - len(suggested))
        planned, known = await plan_questions(hub, context, room)
        logs.append(ctx.conv, {"event": "plan", "known_from_brief": known,
                               "questions": [{"q": q[0], "who": q[1], "slot": q[2], "text": q[3]} for q in planned]})
        await interview.run(suggested + planned, limit=max_questions - FOLLOWUP_ROOM - CONFIRM_ROOM, skip_known=False)
        # Anyone who has not said what they know is asked: people answer a question that matches nothing with a
        # remark, then with "ask me about X, Y or Z", and each topic they name is asked next, to them.
        for round_no in (1, 2):
            told = interview.pointers()
            intro = [(f"i{round_no}{i + 1}", f"={p['id']}", ["intro"], INTRO_QUESTIONS[round_no - 1])
                     for i, p in enumerate(context["people"]) if p["id"] not in told]
            await interview.run(intro, limit=max_questions - CONFIRM_ROOM - 4, skip_known=False)
        n_follow, dry = 0, 0
        for _ in range(REVIEW_ROUNDS):  # review again while questions are left, until two rounds in a row teach nothing
            room = min(FOLLOWUP_ROOM, interview.left - CONFIRM_ROOM)
            follow = await review(hub, context, interview, room, start=n_follow + 1, pending=planned) \
                if room > 0 else []
            if not follow:
                break
            n_follow += sum(1 for q in follow if q[0].startswith("f"))
            got = await interview.run(follow, limit=max_questions - CONFIRM_ROOM, skip_known=False)
            dry = 0 if any(a.get("new") for a in got) else dry + 1
            if dry >= 2:
                break
    else:
        logs.append(ctx.conv, {"event": "no_ask_person_tool", "tools": sorted(ftools)})
    model_mold = await extract_mold(hub, context, interview.out)
    docs = {d["id"] for d in documents}

    def texts() -> dict[str, str]:  # what each source says, for checking the mold's rule ids and numbers
        return {**interview.source_texts(), "brief": context["brief"], "request": context["request"],
                **{f"doc:{d['id']}": d["text"] for d in documents}}

    problems = moldlib.check_mold(model_mold, interview.ids(), docs, texts())
    if can_ask:
        await confirm_defaults(hub, interview, context, model_mold, CONFIRM_ROOM)
        problems += moldlib.check_mold(model_mold, interview.ids(), docs, texts())
    logs.append(ctx.conv, {"event": "mold_checks", "problems": problems})
    conv = str(ctx.conv.relative_to(ctx.conv.parents[2])) if len(ctx.conv.parents) > 2 else str(ctx.conv)
    mold = moldlib.assemble(model_mold, order=order, context=context, answers=interview.out, problems=problems,
                            conversation=conv.replace("\\", "/"))
    return interview.out, mold
