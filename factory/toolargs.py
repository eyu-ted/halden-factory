"""Fill a world tool's arguments from its own input schema (names were not published in advance).

The factory's world tools (view, ask_person, mark_build_complete, report_change_live, practice_reset)
are listed by tools/list with their input schemas. We fill each argument by exact name, then by a
synonym of what we mean; an object argument (say `release`) is filled from its own sub-schema.
A required argument we cannot fill raises ToolArgError, so a mismatch is loud, never silent.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

SYNONYMS: dict[str, list[str]] = {
    "order_id": ["order_id", "order", "orderid"],
    "run_id": ["run_id", "run", "runid"],
    "product_id": ["product_id", "product", "productid", "app_id"],
    "person": ["person", "persona", "persona_id", "person_id", "who", "to", "name", "recipient", "role", "stakeholder"],
    "question": ["question", "text", "message", "prompt", "ask", "content", "body", "query"],
    "version": ["version", "app_version", "release_version", "semver"],
    "repo_url": ["repo_url", "repo", "repository", "repository_url", "git_url", "url"],
    "commit_sha": ["commit_sha", "commit", "sha", "git_sha", "revision"],
    "notes": ["notes", "note", "summary", "message", "description", "changelog"],
}


class ToolArgError(Exception):
    pass


def words(name: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", name.lower()) if w]


def ascii_lower(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def resolve(want: str, available: list[str]) -> str | None:
    if want in available:
        return want
    same = [a for a in available if words(a) == words(want)]
    if len(same) == 1:
        return same[0]
    ww = set(words(want))
    cands = sorted((a for a in available if ww <= set(words(a))), key=lambda a: len(words(a)))
    if len(cands) == 1 or (len(cands) > 1 and len(words(cands[0])) < len(words(cands[1]))):
        return cands[0]
    return None


def _type(prop: dict[str, Any]) -> str:
    t = prop.get("type")
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), "string")
    if t is None:
        for alt in prop.get("anyOf") or []:
            if alt.get("type") not in (None, "null"):
                return alt["type"]
    return t or "string"


def _coerce(v: Any, prop: dict[str, Any]) -> Any:
    t = _type(prop)
    if t == "string" and not isinstance(v, str):
        return str(v)
    if t == "integer" and isinstance(v, str) and v.isdigit():
        return int(v)
    if t == "array" and not isinstance(v, list):
        return [v]
    return v


def build_args(schema: dict[str, Any] | None, values: dict[str, Any], tool: str = "") -> dict[str, Any]:
    values = {k: v for k, v in values.items() if v is not None}
    if not schema or not schema.get("properties"):
        return values
    props: dict[str, Any] = schema["properties"]
    args: dict[str, Any] = {}
    used: set[str] = set()
    for p, prop in props.items():
        if p in values:
            args[p] = _coerce(values[p], prop)
            used.add(p)
    for p, prop in props.items():
        if p in args:
            continue
        for meaning, names in SYNONYMS.items():
            if meaning not in used and meaning in values and p.lower() in names:
                args[p] = _coerce(values[meaning], prop)
                used.add(meaning)
                break
        else:
            if _type(prop) == "object" and prop.get("properties"):
                sub = build_args(prop, values, f"{tool}.{p}")
                if sub:
                    args[p] = sub
    missing = [r for r in schema.get("required") or [] if r not in args]
    if missing:
        raise ToolArgError(f"{tool}: cannot fill required {missing} from {sorted(values)}")
    return args


def people_of(view: Any) -> list[dict[str, str]]:
    """Find the people we may ask in the world's `view` answer: [{id, name, role}]."""
    found: list[dict[str, str]] = []

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            name = x.get("name") or x.get("display_name") or x.get("full_name")
            pid = x.get("id") or x.get("person_id") or x.get("persona_id") or x.get("handle") or x.get("slug")
            role = x.get("role") or x.get("title") or x.get("job") or ""
            if isinstance(name, str) and (pid or role):
                found.append({"id": str(pid or name), "name": name, "role": str(role)})
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(view)
    out, seen = [], set()
    for p in found:
        if p["id"] not in seen:
            seen.add(p["id"])
            out.append(p)
    return out


def person_id(people: list[dict[str, str]], first_name: str) -> str:
    """The world's id for a person we know by first name (rosa, tomas, ivy, sam)."""
    want = ascii_lower(first_name)
    for p in people:
        if want in ascii_lower(p["name"]).split() or ascii_lower(p["id"]).startswith(want) or \
                ascii_lower(p["name"]).startswith(want):
            return p["id"]
    return first_name
