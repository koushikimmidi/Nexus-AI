"""Governed access to Claude (spec §22.3, COSTS.md).

Every call goes through :func:`call_json`, which
- refuses to run without a key (the deterministic pipeline keeps going; callers mark AI parts UNAVAILABLE),
- enforces the daily hard cap, the soft cap (non-critical agents stop at 80%) and per-agent caps, *before* calling,
- asks for schema-constrained JSON (structured outputs) at low effort,
- records model, prompt version, parameters, tokens, cost and outcome in the append-only ``llm_calls`` ledger,
- never logs or stores the API key or the prompt text.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from datetime import datetime
from datetime import time as dtime
from decimal import Decimal
from typing import Any

import anthropic
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import IST, get_clock, to_ist
from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.db.models import LlmCall

log = get_logger("agents.llm")


class LlmUnavailable(RuntimeError):
    """AI enrichment cannot run (no key, budget exhausted, outage, refusal, invalid output)."""

    def __init__(self, reason: str, status: str = "error") -> None:
        super().__init__(reason)
        self.status = status


@dataclass
class LlmResult:
    data: dict[str, Any]
    call_id: int
    cost_inr: float
    model: str


def content_hash(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def cost_inr(settings: Settings, model: str, input_tokens: int, output_tokens: int, cache_read: int = 0,
             cache_write: int = 0) -> float:
    p_in, p_out, p_cache = settings.llm_prices_usd_per_mtok.get(model, (4.0, 20.0, 0.4))  # unknown → assume Opus
    usd = (input_tokens * p_in + output_tokens * p_out + cache_read * p_cache + cache_write * p_in * 1.25) / 1e6
    return round(usd * settings.usd_inr, 4)


def _day_start(now: datetime) -> datetime:
    return datetime.combine(to_ist(now).date(), dtime(0), IST)


def spent_today(db: Session, agent: str | None = None) -> float:
    q = select(func.coalesce(func.sum(LlmCall.cost_inr), 0)).where(LlmCall.created_at >= _day_start(get_clock().now()))
    if agent:
        q = q.where(LlmCall.agent == agent)
    return float(db.scalar(q) or 0)


def spent_on_run(db: Session, run_id: int) -> float:
    q = select(func.coalesce(func.sum(LlmCall.cost_inr), 0)).where(LlmCall.params["run_id"].astext == str(run_id))
    return float(db.scalar(q) or 0)


def budget_check(db: Session, settings: Settings, agent: str, estimate_inr: float, critical: bool) -> str | None:
    """Return a reason to skip, or None if the call may proceed."""
    total = spent_today(db)
    cap = settings.llm_daily_cap_inr
    if total + estimate_inr > cap:
        return f"daily cap reached (₹{total:.2f} of ₹{cap:.0f})"
    if not critical and total >= cap * settings.llm_soft_cap_pct / 100:
        return f"soft cap reached (₹{total:.2f} ≥ {settings.llm_soft_cap_pct:.0f}% of ₹{cap:.0f}); non-critical agent"
    agent_cap = settings.llm_agent_caps_inr.get(agent)
    if agent_cap is not None and spent_today(db, agent) + estimate_inr > agent_cap:
        return f"{agent} cap reached (₹{agent_cap:.0f}/day)"
    return None


def _record(db: Session, **kw: Any) -> LlmCall:
    """Insert one ledger row (append-only: everything is known before the write)."""
    base: dict[str, Any] = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0,
                            "cost_inr": Decimal("0")}
    row = LlmCall(created_at=get_clock().now(), **(base | kw))
    db.add(row)
    db.flush()
    return row


_client: anthropic.Anthropic | None = None


def client(settings: Settings) -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(api_key=settings.anthropic_api_key.get_secret_value(), max_retries=1,
                                      timeout=60.0)
    return _client


def call_json(db: Session, *, agent: str, prompt_version: str, system: str, user: str, schema: dict[str, Any],
              max_tokens: int = 2048, critical: bool = False, chash: str | None = None,
              settings: Settings | None = None, api: Any = None, model: str | None = None, effort: str = "low",
              run_id: int | None = None, run_budget_inr: float | None = None) -> LlmResult:
    """One schema-constrained call. Raises :class:`LlmUnavailable` (after recording why) instead of guessing."""
    s = settings or get_settings()
    model = model or s.llm_classifier_model
    params: dict[str, Any] = {"max_tokens": max_tokens, "effort": effort, "format": "json_schema"}
    if run_id is not None:
        params["run_id"] = run_id
    if not s.llm_configured and api is None:
        raise LlmUnavailable("no Anthropic API key configured", "not_configured")
    est_in = (len(system) + len(user)) // 3 + 200
    estimate = cost_inr(s, model, est_in, max_tokens)
    reason = budget_check(db, s, agent, estimate, critical)
    if reason is None and run_id is not None and run_budget_inr is not None:
        spent = spent_on_run(db, run_id)
        if spent + estimate > run_budget_inr:
            reason = f"research-run budget reached (₹{spent:.2f} of ₹{run_budget_inr:.2f})"
    if reason:
        _record(db, agent=agent, model=model, prompt_version=prompt_version, params=params, status="budget_skipped",
                error=reason, content_hash=chash)
        raise LlmUnavailable(reason, "budget_skipped")
    api = api or client(s)
    started = time.monotonic()
    attempts = 0
    while True:
        attempts += 1
        try:
            resp = api.messages.create(
                model=model, max_tokens=max_tokens,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user}],
                output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            )
        except anthropic.AuthenticationError:
            _record(db, agent=agent, model=model, prompt_version=prompt_version, params=params, status="error",
                    error="authentication failed (check NEXUS_ANTHROPIC_API_KEY)", content_hash=chash)
            raise LlmUnavailable("authentication failed") from None
        except anthropic.RateLimitError:
            _record(db, agent=agent, model=model, prompt_version=prompt_version, params=params, status="error",
                    error="rate limited", content_hash=chash)
            raise LlmUnavailable("rate limited") from None
        except (anthropic.APIStatusError, anthropic.APIConnectionError) as e:
            _record(db, agent=agent, model=model, prompt_version=prompt_version, params=params, status="error",
                    error=type(e).__name__, content_hash=chash)
            raise LlmUnavailable(f"API error: {type(e).__name__}") from None
        u = resp.usage
        cr = getattr(u, "cache_read_input_tokens", 0) or 0
        cw = getattr(u, "cache_creation_input_tokens", 0) or 0
        cost = cost_inr(s, model, u.input_tokens, u.output_tokens, cr, cw)
        common: dict[str, Any] = dict(
            agent=agent, model=model, prompt_version=prompt_version, params=params,
            latency_ms=int((time.monotonic() - started) * 1000), content_hash=chash,
            request_id=str(getattr(resp, "_request_id", "") or "")[:64] or None, input_tokens=u.input_tokens,
            output_tokens=u.output_tokens, cache_read_tokens=cr, cache_write_tokens=cw,
            cost_inr=Decimal(str(cost)))
        if resp.stop_reason == "refusal":
            _record(db, status="refusal", error="model declined", **common)
            raise LlmUnavailable("model declined the request", "refusal")
        text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "")
        try:
            data = json.loads(text)
            if not isinstance(data, dict):
                raise ValueError("not an object")
        except ValueError as e:
            _record(db, status="schema_error", error=f"{resp.stop_reason}: {e}"[:300], **common)
            if attempts < 2 and resp.stop_reason != "max_tokens":
                continue  # one repair attempt (AGENTS.md)
            raise LlmUnavailable("invalid structured output", "schema_error") from None
        row = _record(db, status="ok", **common)
        return LlmResult(data=data, call_id=row.id, cost_inr=cost, model=model)

