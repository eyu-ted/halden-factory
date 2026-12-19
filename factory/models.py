"""One client for every model call: discovery, the builder, the examiner, and (copied into each product's
chassis) the app's message reader.

Where models come from (the first source present wins, so a run never mixes metered and unmetered calls):
  1. the order's ``model_gateway``: Sim Hours' metered model service. Sim Hours then measures our cost itself.
  2. the sandbox: SIMHOURS_MODEL_OPENAI_BASE_URL / SIMHOURS_MODEL_ANTHROPIC_BASE_URL + SIMHOURS_MODEL_API_KEY,
     within SIMHOURS_BUDGET_USD.
  3. local free tiers: GEMINI_API_KEY (Google, through its OpenAI-compatible endpoint) and NVIDIA_API_KEY.
     OPENROUTER_API_KEY joins them only with OPENROUTER_MODELS (a comma list of model ids). Those models are
     opt-in: a role uses one only when MODEL_<ROLE> names it, so a strong-sounding paid model never takes a role
     by itself (unless nothing else is offered). OpenRouter's models think as long as they like unless told
     (Haiku 5.5 spent all 16,000 output tokens of a build step thinking): its calls carry
     ``reasoning: {"effort": ...}``, low unless OPENROUTER_REASONING or the call says otherwise.

Routing is by ROLE, not by model name, so the same code works whatever models a source offers:
  strong    planning, discovery, the mold, the build plan
  cheap     bulk work, the app's message reader
  builder   the coding agent (strong unless MODEL_BUILDER says otherwise)
  planner   the builder's few deciding calls: the build plan and the repairs from the gate's hints (the builder
            unless MODEL_PLANNER names a stronger model; a handful of calls, so a dearer model costs little)
  examiner  the hidden checks: the strongest model of a DIFFERENT family from the builder's
  reader    reading customer messages at run time (cheap)
Roles are filled from what the source offers, by name; MODEL_<ROLE> (a model id) overrides one.

Every call is logged without its prompt text (calls_log): stage-run id, model, family, tokens in and out,
cost at list price (prices.yaml next to this file; unknown models are marked unpriced, never guessed),
latency, outcome. A stage's ledger row is the sum of its calls (usage_of), so the figures add up. Prompts
and answers go to a separate, git-ignored io_log for debugging.

Guiderails: a budget per run (BudgetExceeded once spent) and a kill switch (the file named by kill_file, or
kill()). Both stop every call; callers fail safe (a ticket goes to a person, a build stops).

This file imports nothing from the rest of the factory, so a product's chassis can carry a copy of it.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import os
import re
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

try:  # prices are optional: without PyYAML every model is simply unpriced
    import yaml
except ImportError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]

ROLES = ("strong", "cheap", "builder", "examiner", "reader", "planner")
GEMINI_OPENAI_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
NVIDIA_URL = "https://integrate.api.nvidia.com/v1"
OPENROUTER_URL = "https://openrouter.ai/api/v1"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_NVIDIA_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"
RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 529}
# Anthropic's strict decoding refuses a big schema ("The compiled grammar is too large ... Simplify your tool schema",
# Haiku on the mold, rehearsal-4): that is this schema, not the model, so only this call goes as JSON mode
GRAMMAR_TOO_BIG = re.compile(r"grammar is too large|simplify your (?:tool )?schema|schema is too (?:large|complex)", re.I)
NOT_CHAT = re.compile(r"embed|rerank|tts|whisper|audio|image|dall-?e|moderation|guard|safety|reward|"
                      r"transcri|realtime|search|ocr|clip|vision-only|speech|veo|imagen|lyria", re.I)

# The stage run a call belongs to. Set by the pipeline around each stage (stage_run below); tasks started
# inside a stage inherit it, so every call lands in its stage's ledger row.
STAGE_RUN: contextvars.ContextVar[str | None] = contextvars.ContextVar("stage_run", default=None)


@contextmanager
def stage_run(stage_run_id: str) -> Iterator[str]:
    token = STAGE_RUN.set(stage_run_id)
    try:
        yield stage_run_id
    finally:
        STAGE_RUN.reset(token)


def new_stage_run_id(order_id: str, stage: str, attempt: int = 1) -> str:
    return f"{order_id}:{stage}:{attempt}:{uuid.uuid4().hex[:6]}"


class ModelError(RuntimeError):
    """A model call failed after its retries, or its answer was unusable."""


class BudgetExceeded(ModelError):
    """The run's model budget is spent: no more calls."""


class Killed(ModelError):
    """The kill switch is on: no more calls."""


# -- what a source offers ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Endpoint:
    name: str
    style: str  # "openai" (chat/completions) or "anthropic" (messages)
    base_url: str
    api_key: str = field(repr=False)
    family: str | None = None  # every model here is this family (a local provider); None: infer from the id
    metered: bool = False  # Sim Hours meters it (gateway, sandbox)
    rpm: int = 0  # client-side pace, requests per minute; 0 = none
    models: tuple[str, ...] = ()  # models known up front; empty = ask the endpoint
    opt_in: bool = False  # its models fill a role only when MODEL_<ROLE> names them (paid, our own key)
    reasoning_object: bool = False  # sends reasoning as {"effort": ...} (OpenRouter), not reasoning_effort
    reasoning_default: str | None = None  # the effort a call gets when it names none


@dataclass(frozen=True)
class ModelInfo:
    id: str
    endpoint: str  # Endpoint.name
    family: str
    opt_in: bool = False


@dataclass
class Reply:
    text: str
    data: Any  # the parsed JSON when a schema was asked for, else None
    model: str
    family: str
    endpoint: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    latency_s: float
    priced: bool = True


FAMILIES: list[tuple[str, str]] = [  # first match wins
    ("anthropic", r"claude|anthropic"),
    ("nvidia", r"nemotron|^nvidia/"),
    ("google", r"gemini|gemma|^google/"),
    ("openai", r"(^|/)(gpt|o\d|chatgpt|codex)|^openai/"),
    ("meta", r"llama|^meta/"),
    ("alibaba", r"qwen"),
    ("deepseek", r"deepseek"),
    ("mistral", r"mistral|mixtral|codestral|devstral"),
    ("xai", r"grok"),
    ("moonshot", r"kimi|moonshot"),
]


def family_of(model_id: str) -> str:
    m = model_id.lower()
    for fam, pat in FAMILIES:
        if re.search(pat, m):
            return fam
    return "unknown"


def strength(model_id: str) -> int:
    """A rough rank from the model's name, used only to fill roles when nothing overrides them."""
    m = model_id.lower()
    score = 50
    for pat, val in [(r"opus|ultra", 95), (r"sonnet|gpt-5(?!.*(mini|nano))|-pro\b|pro-|large", 85),
                     (r"fable", 80), (r"flash(?!-lite)", 65), (r"flash-lite|lite", 55), (r"haiku", 60),
                     (r"mini", 45), (r"lightning|small|bolt", 35), (r"nano|tiny|e\d+b", 20)]:
        if re.search(pat, m):
            score = val
            break
    sizes = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)b\b", m)]
    if sizes and score == 50:  # an open model named by size: bigger is stronger
        score = min(90, 30 + int(max(sizes) ** 0.5 * 6))
    return score


# -- where the endpoints come from --------------------------------------------------------------------

def _flatten(value: Any, path: str = "") -> list[tuple[str, Any]]:
    if isinstance(value, dict):
        out: list[tuple[str, Any]] = []
        for k, v in value.items():
            out += _flatten(v, f"{path}.{k}".lower() if path else str(k).lower())
        return out
    return [(path, value)]


def _models_in(value: Any) -> list[str]:
    if isinstance(value, dict):
        value = value.get("models") or value.get("data") or []
    out = []
    for m in value if isinstance(value, list) else []:
        if isinstance(m, str):
            out.append(m)
        elif isinstance(m, dict):
            mid = m.get("id") or m.get("name") or m.get("model")
            if isinstance(mid, str):
                out.append(mid)
    return out


def endpoints_from_gateway(gw: dict[str, Any]) -> tuple[list[Endpoint], float | None]:
    """Sim Hours' model_gateway: "addresses and a key for a metered model service with a budget". Its exact
    field names are not published, so read it by meaning: URLs (OpenAI- or Anthropic-style), a key, a
    budget, maybe a model list."""
    flat = _flatten(gw)
    key = ""
    for path, v in flat:
        if isinstance(v, str) and re.search(r"(^|[._])(api_?key|key|token|secret|authorization)$", path):
            key = re.sub(r"^bearer\s+", "", v.strip(), flags=re.I)
            break
    budget = None
    for path, v in flat:
        if "budget" in path and isinstance(v, (int, float, str)):
            try:
                budget = float(v)
                break
            except ValueError:
                continue
    models = tuple(_models_in(gw.get("models"))) if isinstance(gw.get("models"), (list, dict)) else ()
    eps: list[Endpoint] = []
    for path, v in flat:
        if not (isinstance(v, str) and re.match(r"https?://", v.strip())):
            continue
        style = "anthropic" if ("anthropic" in path or "anthropic" in v.lower()) else "openai"
        if any(e.style == style for e in eps):
            continue
        eps.append(Endpoint(name=f"gateway-{style}", style=style, base_url=v.strip().rstrip("/"), api_key=key,
                            metered=True, models=tuple(m for m in models if (family_of(m) == "anthropic") ==
                                                       (style == "anthropic")) if models else ()))
    eps.sort(key=lambda e: e.style != "openai")
    return eps, budget


def endpoints_from_env(env: dict[str, str] | None = None) -> tuple[list[Endpoint], float | None, str]:
    """The sandbox's variables, else the local free tiers. Returns (endpoints, budget, source name)."""
    env = dict(os.environ if env is None else env)
    budget = None
    if env.get("SIMHOURS_BUDGET_USD"):
        budget = float(env["SIMHOURS_BUDGET_USD"])
    elif env.get("MODEL_BUDGET_USD"):
        budget = float(env["MODEL_BUDGET_USD"])
    key = env.get("SIMHOURS_MODEL_API_KEY", "")
    sandbox = []
    if env.get("SIMHOURS_MODEL_OPENAI_BASE_URL"):
        sandbox.append(Endpoint("sandbox-openai", "openai", env["SIMHOURS_MODEL_OPENAI_BASE_URL"].rstrip("/"), key,
                                metered=True))
    if env.get("SIMHOURS_MODEL_ANTHROPIC_BASE_URL"):
        sandbox.append(Endpoint("sandbox-anthropic", "anthropic", env["SIMHOURS_MODEL_ANTHROPIC_BASE_URL"].rstrip("/"),
                                key, metered=True))
    if sandbox:
        return sandbox, budget, "sandbox"
    local = []
    if env.get("GEMINI_API_KEY"):
        local.append(Endpoint("gemini", "openai", env.get("GEMINI_OPENAI_URL", GEMINI_OPENAI_URL), env["GEMINI_API_KEY"],
                              family="google", rpm=int(env.get("GEMINI_RPM", "14")),
                              models=(env.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL,)))
    if env.get("NVIDIA_API_KEY"):
        local.append(Endpoint("nvidia", "openai", env.get("NVIDIA_URL", NVIDIA_URL), env["NVIDIA_API_KEY"],
                              family="nvidia", rpm=int(env.get("NVIDIA_RPM", "35")),
                              models=(env.get("NVIDIA_MODEL") or DEFAULT_NVIDIA_MODEL,)))
    named = tuple(m.strip() for m in env.get("OPENROUTER_MODELS", "").split(",") if m.strip())
    if env.get("OPENROUTER_API_KEY") and named:
        local.append(Endpoint("openrouter", "openai", env.get("OPENROUTER_URL", OPENROUTER_URL).rstrip("/"),
                              env["OPENROUTER_API_KEY"], rpm=int(env.get("OPENROUTER_RPM", "30")), models=named,
                              opt_in=True, reasoning_object=True,
                              reasoning_default=env.get("OPENROUTER_REASONING", "low") or None))
    return local, budget, "local"


def less_thinking(reasoning: str | None) -> str:
    """The effort for a retry after a model spent all its room thinking: low, then none."""
    return "none" if reasoning in ("low", "minimal", "none") else "low"


def failover_worth(exc: Exception) -> bool:
    """A model that gave up (overloaded, down, rate limited, unusable answers) may be stood in for; a spent
    budget or the kill switch stops every model."""
    return not isinstance(exc, (BudgetExceeded, Killed))


# -- JSON answers -------------------------------------------------------------------------------------

def parse_json(text: str) -> Any:
    """The first JSON value in a model's text (code fences and chatter around it are ignored)."""
    t = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if fence:
        t = fence.group(1).strip()
    for i, ch in enumerate(t):
        if ch in "{[":
            try:
                value, _ = json.JSONDecoder().raw_decode(t[i:])
                return value
            except ValueError:
                continue
    raise ValueError("no JSON value in the answer")


def fit_list(data: Any, schema: dict[str, Any] | None) -> Any:
    """A bare list where the schema wants {"cases": [...]} (its one array field) is that field: DeepSeek and Gemini
    answered the examiner's cases as a plain list (rehearsal-4: "schema: $: missing 'cases'", "expected object,
    got list"), and asking again did not change it."""
    if not isinstance(data, list) or not isinstance(schema, dict) or schema.get("type") != "object":
        return data
    arrays = [k for k, v in (schema.get("properties") or {}).items() if isinstance(v, dict) and v.get("type") == "array"]
    others = [k for k in schema.get("required") or [] if k not in arrays]
    return {arrays[0]: data} if len(arrays) == 1 and not others else data


def schema_errors(value: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    """A small JSON-schema check (type, required, properties, items, enum): enough to refuse a bad answer."""
    errs: list[str] = []
    typ = schema.get("type")
    types = typ if isinstance(typ, list) else [typ] if typ else []
    checks = {"object": lambda v: isinstance(v, dict), "array": lambda v: isinstance(v, list),
              "string": lambda v: isinstance(v, str), "boolean": lambda v: isinstance(v, bool),
              "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
              "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
              "null": lambda v: v is None}
    if types and not any(checks.get(t, lambda v: True)(value) for t in types):
        return [f"{path}: expected {typ}, got {type(value).__name__}"]
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, dict):
        for req in schema.get("required", []):
            if req not in value:
                errs.append(f"{path}: missing {req!r}")
        for k, sub in (schema.get("properties") or {}).items():
            if k in value and isinstance(sub, dict):
                errs += schema_errors(value[k], sub, f"{path}.{k}")
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(value):
            errs += schema_errors(item, schema["items"], f"{path}[{i}]")
    return errs


def _wrap(schema: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """APIs want an object at the top of a JSON schema; wrap anything else as {"value": ...}."""
    if schema.get("type") == "object":
        return schema, False
    return {"type": "object", "properties": {"value": schema}, "required": ["value"]}, True


# -- the hub ------------------------------------------------------------------------------------------

class ModelHub:
    def __init__(self, calls_log: Path | None = None, io_log: Path | None = None, *,
                 kill_file: Path | None = None, prices_path: Path | None = None,
                 env: dict[str, str] | None = None, transport: httpx.AsyncBaseTransport | None = None,
                 max_attempts: int = 6, max_wait_s: float = 240.0) -> None:
        self.calls_log, self.io_log, self.kill_file = calls_log, io_log, kill_file
        self.env = dict(os.environ if env is None else env)
        self.prices = self._load_prices(prices_path or Path(__file__).with_name("prices.yaml"))
        self.http = httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(120.0, connect=15.0))
        self.max_attempts, self.max_wait_s = max_attempts, max_wait_s
        self.endpoints: list[Endpoint] = []
        self.source = "none"
        self.budget: float | None = None
        self.run_id: str | None = None
        self.spent = 0.0
        self.killed_reason: str | None = None
        self.catalog: list[ModelInfo] = []
        self._catalog_ready = False
        self._catalog_lock = asyncio.Lock()
        self._pace: dict[str, list[float]] = {}
        self._pace_locks: dict[str, asyncio.Lock] = {}
        self._quirks: dict[str, set[str]] = {}  # model -> things its API refused (json_schema, temperature ...)
        self._effort: dict[str, str] = {}  # model -> the effort it answers at, learnt from a cut-off while thinking
        self.usage: dict[str, dict[str, Any]] = {}
        self._log_lock = asyncio.Lock()
        self.configure()

    # -- configuration --------------------------------------------------------------------------
    def configure(self, gateway: dict[str, Any] | None = None, run_id: str | None = None,
                  budget: float | None = None) -> None:
        """Pick the source. Called at start (env) and again for each order: an order with a model_gateway
        switches to it; a later order of the same run without one (a change order) keeps it; a new run
        without one goes back to the environment's source."""
        new_run = bool(run_id) and run_id != self.run_id
        gw_eps, gw_budget = endpoints_from_gateway(gateway) if gateway else ([], None)
        if gw_eps:
            if [e.base_url for e in gw_eps] != [e.base_url for e in self.endpoints]:
                self._reset_catalog()
            self.endpoints, self.source = gw_eps, "gateway"
            self.budget = budget if budget is not None else gw_budget
        elif new_run or self.source != "gateway":
            eps, env_budget, source = endpoints_from_env(self.env)
            if source != self.source or [e.name for e in eps] != [e.name for e in self.endpoints]:
                self.endpoints, self.source = eps, source
                self._reset_catalog()
            self.budget = budget if budget is not None else env_budget
        if new_run:
            self.run_id, self.spent = run_id, 0.0

    def _reset_catalog(self) -> None:
        self.catalog, self._catalog_ready = [], False

    def describe_models(self) -> list[str]:
        """For the front door's describe (answers in 5 s, so no network here)."""
        if self.catalog:
            return [m.id for m in self.catalog]
        known = [m for e in self.endpoints for m in e.models]
        return known or [f"{e.name} (models listed when an order arrives)" for e in self.endpoints] or ["none"]

    def _load_prices(self, path: Path) -> list[dict[str, Any]]:
        if yaml is None or not path.is_file():
            return []
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return list(data.get("models") or [])

    def price(self, model_id: str) -> tuple[float, float] | None:
        """USD per 1M tokens (in, out) at list price, or None when we hold no published price for it."""
        for p in self.prices:
            if re.search(p["match"], model_id, re.I):
                return float(p["input"]), float(p["output"])
        return None

    # -- the catalog and roles ------------------------------------------------------------------
    async def ensure_catalog(self) -> list[ModelInfo]:
        async with self._catalog_lock:
            if self._catalog_ready:
                return self.catalog
            seen: set[str] = set()
            cat: list[ModelInfo] = []
            for ep in self.endpoints:
                ids = list(ep.models) or await self._list_models(ep)
                for mid in ids:
                    if mid in seen or NOT_CHAT.search(mid):
                        continue
                    seen.add(mid)
                    cat.append(ModelInfo(mid, ep.name, ep.family or family_of(mid), ep.opt_in))
            self.catalog, self._catalog_ready = cat, True
            await self._log({"event": "catalog", "source": self.source, "models": [m.__dict__ for m in cat]})
            return cat

    async def _list_models(self, ep: Endpoint) -> list[str]:
        try:
            if ep.style == "anthropic":
                url = ep.base_url + ("/models" if ep.base_url.endswith("/v1") else "/v1/models")
                r = await self.http.get(url, headers=self._headers(ep), timeout=15)
            else:
                r = await self.http.get(ep.base_url + "/models", headers=self._headers(ep), timeout=15)
            r.raise_for_status()
            return [re.sub(r"^models/", "", m) for m in _models_in(r.json())]
        except (httpx.HTTPError, ValueError) as exc:
            await self._log({"event": "list_models_failed", "endpoint": ep.name, "error": str(exc)[:300]})
            return []

    async def model_for(self, role: str) -> ModelInfo:
        cat = await self.ensure_catalog()
        if not cat:
            raise ModelError(f"no models available (source {self.source})")
        override = self.env.get(f"MODEL_{role.upper()}")
        if override:
            for m in cat:
                if m.id == override or f"{m.endpoint}:{m.id}" == override:
                    return m
            # not offered by this source (an order's gateway, say): the automatic choice, never a failed run
            self._override_missing = getattr(self, "_override_missing", set()) | {f"MODEL_{role.upper()}={override}"}
        if role == "planner":  # unnamed: the builder itself
            return await self.model_for("builder")
        auto = [m for m in cat if not m.opt_in] or cat  # opt-in models only when named (or alone)
        ranked = sorted(auto, key=lambda m: (-strength(m.id), m.id))
        if role in ("strong", "builder"):
            return ranked[0]
        if role in ("cheap", "reader"):
            usable = [m for m in ranked if strength(m.id) >= 30] or ranked
            return usable[-1]
        if role == "examiner":
            builder = await self.model_for("builder")
            other = [m for m in ranked if m.family != builder.family]
            return other[0] if other else ranked[0]
        raise ModelError(f"unknown role {role!r} (roles: {ROLES})")

    async def roles(self) -> dict[str, str]:
        return {r: (await self.model_for(r)).id for r in ROLES}

    async def _resolve(self, role_or_model: str) -> tuple[ModelInfo, Endpoint]:
        if role_or_model in ROLES:
            info = await self.model_for(role_or_model)
        else:
            cat = await self.ensure_catalog()
            info = next((m for m in cat if m.id == role_or_model or f"{m.endpoint}:{m.id}" == role_or_model), None)
            if info is None:
                raise ModelError(f"model {role_or_model!r} is not offered (have {[m.id for m in cat]})")
        ep = next(e for e in self.endpoints if e.name == info.endpoint)
        return info, ep

    # -- guiderails -----------------------------------------------------------------------------
    def kill(self, reason: str = "kill switch") -> None:
        self.killed_reason = reason

    def _check_guards(self) -> None:
        if self.killed_reason:
            raise Killed(self.killed_reason)
        if self.kill_file is not None and self.kill_file.exists():
            raise Killed(f"kill switch file {self.kill_file.name} is present")
        if self.budget is not None and self.spent >= self.budget:
            raise BudgetExceeded(f"model budget spent: ${self.spent:.4f} of ${self.budget:.2f}")

    async def _pace_wait(self, ep: Endpoint) -> None:
        if ep.rpm <= 0:
            return
        lock = self._pace_locks.setdefault(ep.name, asyncio.Lock())
        async with lock:
            window = self._pace.setdefault(ep.name, [])
            now = time.monotonic()
            window[:] = [t for t in window if now - t < 60]
            if len(window) >= ep.rpm:
                await asyncio.sleep(60 - (now - window[0]) + 0.05)
            window.append(time.monotonic())

    # -- the call -------------------------------------------------------------------------------
    async def chat(self, role_or_model: str, messages: list[dict[str, Any]] | str, *, system: str | None = None,
                   schema: dict[str, Any] | None = None, temperature: float = 0.0, max_tokens: int = 4096,
                   reasoning: str | None = None, purpose: str = "", loose_schema: bool = False) -> Reply:
        """One answer from one model. With ``schema``, the answer is JSON checked against it (Reply.data).

        ``loose_schema``: the schema has open parts (objects whose keys the model chooses). Strict structured output
        writes only declared keys (Gemini answered "money": [{}] for every case, 18 Dec), so an OpenAI-style API
        gets JSON mode with the schema in the prompt instead; the answer is still checked against the schema.

        ``reasoning`` ("none", "low", "medium", "high") is sent as reasoning_effort to OpenAI-style APIs that
        take it (NVIDIA's Nemotron thinks by default and can spend a whole budget before answering: 18 Dec
        test, 400 of 400 tokens reasoning, no answer; with "none" it answered in 20 tokens). An API that
        refuses the field is sent the call again without it.

        An answer cut off before any text (finish_reason "length") is recorded with the tokens it used, then
        asked again with 4x the room (up to 16,384), so cost figures still add up.
        """
        self._check_guards()
        info, ep = await self._resolve(role_or_model)
        kw = dict(system=system, schema=schema, temperature=temperature, max_tokens=max_tokens, reasoning=reasoning,
                  purpose=purpose, loose_schema=loose_schema)
        try:
            return await self._chat_on(info, ep, messages, **kw)
        except ModelError as exc:
            if not failover_worth(exc):
                raise
            last: ModelError = exc
            for alt in await self.fallbacks(role_or_model, info):
                await self._log({"event": "failover", "role": role_or_model, "from": info.id, "to": alt.id,
                                 "purpose": purpose, "error": str(last)[:300]})
                try:
                    return await self._chat_on(alt, self._endpoint(alt), messages, **kw)
                except ModelError as exc2:
                    if not failover_worth(exc2):
                        raise
                    last = exc2
            raise last

    def _endpoint(self, info: ModelInfo) -> Endpoint:
        return next(e for e in self.endpoints if e.name == info.endpoint)

    async def fallbacks(self, role_or_model: str, current: ModelInfo) -> list[ModelInfo]:
        """Who takes over when a model gives up: MODEL_<ROLE>_FALLBACK, then MODEL_FALLBACK (model ids, comma
        separated; opt-in models allowed), then the other automatic models from other endpoints, strongest first.
        The examiner's stand-in keeps to another family than the builder's when it can."""
        cat = await self.ensure_catalog()
        named = []
        for key in (f"MODEL_{role_or_model.upper()}_FALLBACK", "MODEL_FALLBACK"):
            named += [m.strip() for m in self.env.get(key, "").split(",") if m.strip()]
        out: list[ModelInfo] = []
        for mid in named:
            m = next((c for c in cat if c.id == mid or f"{c.endpoint}:{c.id}" == mid), None)
            if m is not None and m.id != current.id and m not in out:
                out.append(m)
        auto = sorted((c for c in cat if not c.opt_in and c.endpoint != current.endpoint),
                      key=lambda c: (-strength(c.id), c.id))
        out += [c for c in auto if c not in out and c.id != current.id]
        if role_or_model == "examiner":
            try:
                fam = (await self.model_for("builder")).family
                out.sort(key=lambda c: c.family == fam)
            except ModelError:
                pass
        return out

    async def _chat_on(self, info: ModelInfo, ep: Endpoint, messages: list[dict[str, Any]] | str, *,
                       system: str | None, schema: dict[str, Any] | None, temperature: float, max_tokens: int,
                       reasoning: str | None, purpose: str, loose_schema: bool = False) -> Reply:
        msgs = [{"role": "user", "content": messages}] if isinstance(messages, str) else list(messages)
        sid = STAGE_RUN.get()
        json_tries, cut_tries = (2 if schema else 1), 2
        if reasoning is None and info.id in self._effort:  # it thought its whole room away before: start lower
            reasoning = self._effort[info.id]
        last: Exception | None = None
        while True:
            started = time.monotonic()
            try:
                raw, text, data, tin, tout, finish = await self._send(ep, info.id, msgs, system, schema, temperature,
                                                                      max_tokens, reasoning, loose_schema)
            except ModelError as exc:
                await self._record(sid, info, ep, purpose, 0, 0, time.monotonic() - started, False, str(exc), msgs, None)
                raise
            latency = time.monotonic() - started
            if finish == "content_filter":
                # the provider's filter refused or cut the answer (Haiku on the referee's prompt, 18 Dec): asking
                # this model the same thing again draws the same refusal, so give up here and let failover try
                # another model
                problem = f"refused by the provider's content filter after {tout} tokens (finish_reason content_filter)"
                await self._record(sid, info, ep, purpose, tin, tout, latency, False, problem, msgs, text or None)
                raise ModelError(f"{info.id}: {problem}")
            if finish == "length" and data is None and (not text.strip() or schema is not None):
                # cut off before any answer, or partway through the JSON: more room and less thinking, not the
                # same call again
                what = "before any answer" if not text.strip() else "partway through the JSON answer"
                await self._record(sid, info, ep, purpose, tin, tout, latency, False,
                                   f"cut off at max_tokens={max_tokens} {what}", msgs, None)
                cut_tries -= 1
                if cut_tries < 0 or max_tokens >= 16384:
                    raise ModelError(f"{info.id}: no answer within {max_tokens} tokens (finish_reason length)")
                max_tokens = min(16384, max_tokens * 4)
                reasoning = less_thinking(reasoning or ep.reasoning_default)  # it spent the room thinking
                self._effort[info.id] = reasoning  # and its next calls start there
                continue
            problem = None
            if schema is not None:
                if data is None:
                    try:
                        data = parse_json(text)
                    except ValueError as exc:
                        problem = f"bad json: {exc}"
                if problem is None:
                    data = fit_list(data, schema)
                    errs = schema_errors(data, schema)
                    problem = f"schema: {'; '.join(errs[:4])}" if errs else None
            reply = await self._record(sid, info, ep, purpose, tin, tout, latency, problem is None, problem, msgs,
                                       text if data is None else data)
            if problem is None:
                return Reply(text=text, data=data, model=info.id, family=info.family, endpoint=ep.name, tokens_in=tin,
                             tokens_out=tout, cost_usd=reply["cost_usd"], latency_s=round(latency, 3),
                             priced=reply["priced"])
            last = ModelError(problem)
            json_tries -= 1
            if json_tries <= 0:
                raise last
            msgs = msgs + [{"role": "assistant", "content": text or json.dumps(data)},
                           {"role": "user", "content": f"That answer was not usable ({problem}). Answer again with only "
                                                       "JSON that matches the schema."}]

    async def _send(self, ep: Endpoint, model: str, msgs: list[dict[str, Any]], system: str | None,
                    schema: dict[str, Any] | None, temperature: float, max_tokens: int, reasoning: str | None = None,
                    loose_schema: bool = False) -> tuple[Any, str, Any, int, int, str | None]:
        quirks = self._quirks.setdefault(model, set())
        deadline = time.monotonic() + self.max_wait_s
        attempt = 0
        while True:
            attempt += 1
            self._check_guards()
            await self._pace_wait(ep)
            sent = set(quirks)  # what this request was built with (another call may learn a quirk meanwhile)
            if ep.style == "anthropic":
                url = ep.base_url + ("/messages" if ep.base_url.endswith("/v1") else "/v1/messages")
                body = self._anthropic_body(model, msgs, system, schema, temperature, max_tokens, quirks)
            else:
                url = ep.base_url + "/chat/completions"
                body = self._openai_body(model, msgs, system, schema, temperature, max_tokens, quirks,
                                         reasoning or ep.reasoning_default, ep.reasoning_object, loose_schema)
            try:
                r = await self.http.post(url, headers=self._headers(ep), json=body)
            except httpx.HTTPError as exc:
                err, retry_after = f"{type(exc).__name__}: {exc}", None
            else:
                if r.status_code == 200:
                    try:
                        return self._parse(ep, r.json(), schema)
                    except (ValueError, KeyError, TypeError, IndexError) as exc:
                        raise ModelError(f"unreadable answer from {ep.name}: {exc}") from exc
                text = r.text[:600]
                if r.status_code == 400 and schema is not None and not loose_schema and ep.style != "anthropic" \
                        and GRAMMAR_TOO_BIG.search(text):
                    loose_schema = True  # the schema goes in the prompt for this call; the model keeps strict mode
                    attempt -= 1
                    continue
                if r.status_code == 400 and self._learn_quirk(text, quirks, schema is not None, sent):
                    attempt -= 1  # the API refused a parameter: send again without it (each quirk is learnt once)
                    continue
                if r.status_code not in RETRY_STATUS:
                    raise ModelError(f"{ep.name} {model}: HTTP {r.status_code}: {text}")
                err = f"HTTP {r.status_code}: {text}"
                retry_after = r.headers.get("retry-after")
            wait = min(60.0, float(retry_after) if retry_after and retry_after.replace(".", "").isdigit()
                       else 1.5 * 2 ** (attempt - 1))
            if attempt >= self.max_attempts or time.monotonic() + wait > deadline:
                raise ModelError(f"{ep.name} {model}: gave up after {attempt} attempts: {err}")
            await asyncio.sleep(wait)

    def _headers(self, ep: Endpoint) -> dict[str, str]:
        if ep.style == "anthropic":
            h = {"x-api-key": ep.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
            if "anthropic.com" not in ep.base_url:  # a proxy may want a bearer token instead
                h["authorization"] = f"Bearer {ep.api_key}"
            return h
        return {"authorization": f"Bearer {ep.api_key}", "content-type": "application/json"}

    @staticmethod
    def _learn_quirk(text: str, quirks: set[str], wants_json: bool, sent: set[str] | None = None) -> bool:
        """True when the refusal names a parameter this request still carried: send again without it. A quirk that
        a concurrent call learned after this request left counts too (the request was built before it)."""
        t = text.lower()
        sent = quirks if sent is None else sent
        for name, pat in [("no_reasoning_effort", r"reasoning_effort|reasoning effort|\"reasoning\"|reasoning\.|"
                                                 r"reasoning (?:is )?not supported|unsupported.{0,30}reasoning"),
                          ("no_temperature", r"temperature"), ("max_completion_tokens", r"max_tokens"),
                          ("no_json_schema", r"json_schema|response_format|response_schema|output_config|"
                                             r"format\.schema|schema.{0,40}not supported"),
                          ("no_json_object", r"json_object")]:
            if name in sent or not re.search(pat, t):
                continue
            if name.startswith("no_json") and not wants_json:
                continue
            if name == "no_json_object" and "no_json_schema" not in sent:
                continue
            quirks.add(name)
            return True
        return False

    def _openai_body(self, model: str, msgs: list[dict[str, Any]], system: str | None, schema: dict[str, Any] | None,
                     temperature: float, max_tokens: int, quirks: set[str], reasoning: str | None = None,
                     reasoning_object: bool = False, loose_schema: bool = False) -> dict[str, Any]:
        sys_text = system or ""
        body: dict[str, Any] = {"model": model}
        if reasoning and "no_reasoning_effort" not in quirks:
            if reasoning_object:
                body["reasoning"] = {"enabled": False} if reasoning == "none" else {"effort": reasoning}
            else:
                body["reasoning_effort"] = reasoning
        if schema is not None:
            wrapped, _ = _wrap(schema)
            if "no_json_schema" not in quirks and not loose_schema:
                body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "schema": wrapped}}
            elif "no_json_object" not in quirks:
                body["response_format"] = {"type": "json_object"}
                sys_text += "\n\nAnswer with only a JSON object matching this schema:\n" + json.dumps(wrapped)
            else:
                sys_text += "\n\nAnswer with only a JSON object matching this schema:\n" + json.dumps(wrapped)
        body["messages"] = ([{"role": "system", "content": sys_text.strip()}] if sys_text.strip() else []) + msgs
        body["max_completion_tokens" if "max_completion_tokens" in quirks else "max_tokens"] = max_tokens
        if "no_temperature" not in quirks:
            body["temperature"] = temperature
        return body

    def _anthropic_body(self, model: str, msgs: list[dict[str, Any]], system: str | None,
                        schema: dict[str, Any] | None, temperature: float, max_tokens: int,
                        quirks: set[str]) -> dict[str, Any]:
        body: dict[str, Any] = {"model": model, "max_tokens": max_tokens,
                                "messages": [m for m in msgs if m["role"] != "system"]}
        sys_parts = [system] if system else []
        sys_parts += [m["content"] for m in msgs if m["role"] == "system" and isinstance(m["content"], str)]
        if sys_parts:
            body["system"] = "\n\n".join(sys_parts)
        if "no_temperature" not in quirks:
            body["temperature"] = temperature
        if schema is not None:  # a forced tool call is the portable way to get JSON from this API
            wrapped, _ = _wrap(schema)
            body["tools"] = [{"name": "answer", "description": "Give the answer.", "input_schema": wrapped}]
            body["tool_choice"] = {"type": "tool", "name": "answer"}
        return body

    def _parse(self, ep: Endpoint, j: dict[str, Any], schema: dict[str, Any] | None
               ) -> tuple[Any, str, Any, int, int, str | None]:
        data: Any = None
        if ep.style == "anthropic":
            text = "".join(b.get("text", "") for b in j.get("content", []) if b.get("type") == "text")
            tool = next((b for b in j.get("content", []) if b.get("type") == "tool_use"), None)
            if tool is not None:
                data = tool.get("input")
            usage = j.get("usage") or {}
            tin = int(usage.get("input_tokens") or 0) + int(usage.get("cache_read_input_tokens") or 0) + \
                int(usage.get("cache_creation_input_tokens") or 0)
            tout = int(usage.get("output_tokens") or 0)
            finish = "length" if j.get("stop_reason") == "max_tokens" else j.get("stop_reason")
        else:
            choice = j["choices"][0]
            msg = choice["message"]
            text = msg.get("content") or ""
            if isinstance(text, list):  # some servers answer content parts
                text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
            usage = j.get("usage") or {}
            tin, tout = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
            finish = choice.get("finish_reason")
        text = re.sub(r"<think>.*?(</think>|$)", "", text, flags=re.S).strip()  # thinking shown inline
        if schema is not None and data is None and text:
            try:
                data = parse_json(text)
            except ValueError:
                data = None
        if schema is not None and data is not None:
            _, wrapped = _wrap(schema)
            if wrapped and isinstance(data, dict) and "value" in data:
                data = data["value"]
        return j, text, data, tin, tout, finish

    # -- records --------------------------------------------------------------------------------
    async def _record(self, sid: str | None, info: ModelInfo, ep: Endpoint, purpose: str, tin: int, tout: int,
                      latency: float, ok: bool, error: str | None, msgs: list[dict[str, Any]], answer: Any
                      ) -> dict[str, Any]:
        price = self.price(info.id)
        cost = round((tin * price[0] + tout * price[1]) / 1_000_000, 6) if price else 0.0
        self.spent += cost
        rec = {"event": "call", "stage_run_id": sid, "run_id": self.run_id, "purpose": purpose, "source": self.source,
               "endpoint": ep.name, "metered": ep.metered, "model": info.id, "family": info.family,
               "tokens_in": tin, "tokens_out": tout, "cost_usd": cost, "priced": price is not None,
               "latency_s": round(latency, 3), "ok": ok, "error": (error or "")[:300] or None}
        if sid:
            u = self.usage.setdefault(sid, {"calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0,
                                            "models": [], "unpriced_calls": 0, "failed_calls": 0})
            u["calls"] += 1
            u["tokens_in"] += tin
            u["tokens_out"] += tout
            u["cost_usd"] = round(u["cost_usd"] + cost, 6)
            u["unpriced_calls"] += 0 if price else 1
            u["failed_calls"] += 0 if ok else 1
            if info.id not in u["models"]:
                u["models"].append(info.id)
        await self._log(rec)
        if self.io_log is not None:
            await self._write(self.io_log, {"stage_run_id": sid, "model": info.id, "purpose": purpose,
                                            "messages": msgs, "answer": answer, "error": error})
        return rec

    def usage_of(self, stage_run_id: str) -> dict[str, Any]:
        """The sum of one stage run's calls: what its ledger row reports."""
        return dict(self.usage.get(stage_run_id) or {"calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0,
                                                    "models": [], "unpriced_calls": 0, "failed_calls": 0})

    async def _log(self, rec: dict[str, Any]) -> None:
        if self.calls_log is not None:
            await self._write(self.calls_log, rec)

    async def _write(self, path: Path, rec: dict[str, Any]) -> None:
        line = json.dumps({"ts": round(time.time(), 3), **rec}, default=str, ensure_ascii=False)
        async with self._log_lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    async def aclose(self) -> None:
        await self.http.aclose()
