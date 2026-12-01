"""Backtest orchestration: registry sync, point-in-time data loading, job execution, persistence, state gates."""

from __future__ import annotations

import hashlib
import inspect
import os
import uuid
from dataclasses import asdict, replace
from datetime import date, datetime, time, timedelta
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import log as audit
from app.backtesting.bias import check_lookahead
from app.backtesting.engine import BacktestConfig, BacktestResult, run_backtest
from app.backtesting.validation import make_runner, split_is_oos, walk_forward
from app.core.clock import IST, get_clock
from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.models import (
    Backtest,
    BacktestTrade,
    IndexConstituent,
    Instrument,
    StrategyState,
    StrategyVersion,
    candles_1d,
)
from app.market_data.breadth import membership_function
from app.quant import stats
from app.risk.charges import latest_schedule
from app.strategies.base import STATES, Strategy, spec_dict
from app.strategies.registry import all_strategies, get
from app.technical.engine import Bars

log = get_logger(__name__)
WARMUP_DAYS = 420


def code_commit() -> str:
    return os.environ.get("NEXUS_GIT_COMMIT", "unknown")[:64]


def code_hash(cls: type[Strategy]) -> str:
    return hashlib.sha256(inspect.getsource(cls).encode()).hexdigest()


def sync_registry(db: Session) -> int:
    """Record every built-in strategy version; new strategies start in DRAFT (never silently promoted)."""
    now = get_clock().now()
    n = 0
    for sid, cls in all_strategies().items():
        v = cls.spec.version
        if db.get(StrategyVersion, (sid, v)) is None:
            db.add(StrategyVersion(strategy_id=sid, version=v, spec=spec_dict(cls.spec), code_hash=code_hash(cls),
                                   registered_at=now))
            db.add(StrategyState(strategy_id=sid, version=v, state="DRAFT", changed_at=now, changed_by="system",
                                 evidence={"reason": "registered"}))
            n += 1
    return n


def current_state(db: Session, sid: str, version: str) -> str:
    s = db.scalar(select(StrategyState.state).where(StrategyState.strategy_id == sid, StrategyState.version == version)
                  .order_by(StrategyState.id.desc()).limit(1))
    return s or "DRAFT"


def load_universe(db: Session, index_name: str, start: date, end: date
                  ) -> tuple[dict[int, Bars], dict[int, str], Any, bool]:
    rows = db.scalars(select(IndexConstituent).where(IndexConstituent.index_name == index_name,
                                                     IndexConstituent.instrument_token.is_not(None))).all()
    tokens = sorted({int(r.instrument_token) for r in rows if r.instrument_token is not None})
    if not tokens:
        raise LookupError(f"no constituents imported for {index_name}")
    members = membership_function(db, index_name)
    first_import = min(r.valid_from for r in rows)
    pit = first_import <= start  # membership is point-in-time only from the first import onward
    symbols = dict(db.execute(select(Instrument.instrument_token, Instrument.tradingsymbol)
                              .where(Instrument.instrument_token.in_(tokens))).all())
    q = select(candles_1d).where(
        candles_1d.c.instrument_token.in_(tokens),
        candles_1d.c.ts >= datetime.combine(start - timedelta(days=WARMUP_DAYS), time(), IST),
        candles_1d.c.ts <= datetime.combine(end, time(23, 59), IST),
    ).order_by(candles_1d.c.instrument_token, candles_1d.c.ts)
    raw: dict[int, list[Any]] = {}
    for r in db.execute(q):
        raw.setdefault(int(r.instrument_token), []).append(r)
    data = {t: Bars([r.ts.astimezone(IST).date() for r in rs], np.array([r.open for r in rs], float),
                    np.array([r.high for r in rs], float), np.array([r.low for r in rs], float),
                    np.array([r.close for r in rs], float), np.array([r.volume for r in rs], float))
            for t, rs in raw.items() if len(rs) >= 60}
    return data, {t: symbols.get(t, str(t)) for t in data}, (lambda d: members(d)[0]), pit


def _persist(db: Session, bt: Backtest, res: BacktestResult) -> None:
    eq = list(zip([d.isoformat() for d in res.equity_dates], res.equity, strict=True))
    step = max(1, len(eq) // 1000)
    bt.metrics, bt.bias_flags, bt.skipped = res.metrics, res.bias_flags, res.skipped
    bt.equity = eq[::step] + ([eq[-1]] if eq and (len(eq) - 1) % step else [])
    bt.data_hash, bt.result_hash, bt.engine_version = res.data_hash, res.result_hash, res.engine_version
    bt.status, bt.finished_at = "done", get_clock().now()
    for t in res.trades:
        db.add(BacktestTrade(backtest_id=bt.id, **asdict(t)))


def _child(parent: Backtest, kind: str, cfg: BacktestConfig, params: dict[str, float]) -> Backtest:
    return Backtest(id=uuid.uuid4(), parent_id=parent.id, kind=kind, strategy_id=parent.strategy_id,
                    strategy_version=parent.strategy_version, params=params,
                    config={k: (v.isoformat() if isinstance(v, date) else v) for k, v in asdict(cfg).items()},
                    universe=parent.universe, status="running", code_commit=code_commit(), seed=cfg.seed,
                    requested_by=parent.requested_by, created_at=get_clock().now())


def execute(db: Session, backtest_id: uuid.UUID, wf_grid: dict[str, list[float]] | None = None) -> None:
    bt = db.get(Backtest, backtest_id)
    if bt is None or bt.status != "queued":
        return
    bt.status = "running"
    db.commit()
    try:
        cls = get(bt.strategy_id)
        if cls.spec.version != bt.strategy_version:
            raise ValueError(f"strategy version changed ({bt.strategy_version} → {cls.spec.version}); re-request")
        c = bt.config
        cfg = BacktestConfig(**{**c, "start": date.fromisoformat(c["start"]), "end": date.fromisoformat(c["end"])})
        data, symbols, members, pit = load_universe(db, bt.universe, cfg.start, cfg.end)
        probe = max(data.values(), key=len)
        leak = check_lookahead(cls(**bt.params), probe, samples=40, seed=cfg.seed)
        if not leak.clean:
            raise RuntimeError(f"look-ahead detected at bars {leak.leaks[:5]}; backtest refused")
        schedule = latest_schedule(get_settings().charges_dir)
        if bt.kind == "single":
            _persist(db, bt, run_backtest(data, symbols, cls(**bt.params), cfg, schedule, members, pit))
        elif bt.kind == "is_oos":
            is_cfg, oos_cfg = split_is_oos(cfg)
            summary = {}
            for kind, sub in (("is", is_cfg), ("oos", oos_cfg)):
                child = _child(bt, kind, sub, bt.params)
                db.add(child)
                res = run_backtest(data, symbols, cls(**bt.params), sub, schedule, members, pit)
                _persist(db, child, res)
                summary[kind] = {"id": str(child.id), **{k: res.metrics.get(k) for k in
                                                         ("trades", "expectancy_r", "win_rate", "sample_status")}}
            bt.metrics, bt.status, bt.finished_at = summary, "done", get_clock().now()
        elif bt.kind == "walk_forward":
            run = make_runner(data, symbols, schedule, members, pit)
            windows = walk_forward(run, cls, bt.params, wf_grid or {}, cfg)
            all_r: list[float] = []
            for w in windows:
                child = _child(bt, "wf_window", replace(cfg, start=w.test[0], end=w.test[1]), w.chosen_params)
                db.add(child)
                _persist(db, child, w.oos)
                all_r += [t.r_multiple for t in w.oos.trades]
            bt.metrics = {"windows": len(windows), "oos_trades": len(all_r),
                          "oos_expectancy_r": {"estimate": None, "lo": None, "hi": None, "n": 0} if not all_r else
                          {k: round(v, 4) if isinstance(v, float) else v for k, v in
                           asdict(stats.bootstrap_mean(all_r, seed=cfg.seed)).items()}}
            bt.status, bt.finished_at = "done", get_clock().now()
        else:
            raise ValueError(f"unknown kind {bt.kind}")
        db.commit()
        log.info("backtest.done", id=str(bt.id), kind=bt.kind, strategy=bt.strategy_id)
    except Exception as exc:
        db.rollback()
        bt = db.get(Backtest, backtest_id)
        if bt is not None:
            bt.status, bt.error, bt.finished_at = "failed", f"{type(exc).__name__}: {exc}"[:2000], get_clock().now()
            db.commit()
        log.warning("backtest.failed", id=str(backtest_id), error=str(exc))


# ---------------------------------------------------------------- state gates


def gate_check(db: Session, sid: str, version: str, target: str) -> tuple[list[str], dict[str, Any]]:
    """Unmet requirements for moving ``sid@version`` to ``target`` (empty = allowed) plus the evidence used."""
    cls = get(sid)
    unmet: list[str] = []
    evidence: dict[str, Any] = {}
    if target not in STATES:
        return [f"unknown state {target}"], evidence
    done = db.scalars(select(Backtest).where(Backtest.strategy_id == sid, Backtest.strategy_version == version,
                                             Backtest.status == "done")).all()
    if target == "RETIRED":
        return [], {"reason": "retirement is always allowed"}
    if target == "DEGRADED":
        # Protective downgrade (Phase 13): only restricts trading — DEGRADED is not an allowed state for signals or
        # the Risk Engine (T12) — so it needs a paper/live state and the latest health evidence, nothing more.
        from app.db.models import StrategyHealth

        if current_state(db, sid, version) not in ("PAPER_TRADING", "PAPER_VALIDATED", "LIVE_ELIGIBLE", "LIVE"):
            unmet.append("DEGRADED applies to strategies in paper or live states")
        h = db.scalar(select(StrategyHealth).where(StrategyHealth.strategy_id == sid, StrategyHealth.version == version)
                      .order_by(StrategyHealth.computed_at.desc()).limit(1))
        evidence["health"] = None if h is None else {"status": h.status, "n_live": h.n_live, "p": h.p_degraded,
                                                     "reasons": h.reasons, "as_of": str(h.as_of)}
        return unmet, evidence
    if target == "BACKTESTED":
        singles = [b for b in done if b.kind in ("single", "is", "oos")]
        if not singles:
            unmet.append("needs at least one completed backtest of this version")
        evidence["backtests"] = [str(b.id) for b in singles][:10]
    elif target == "OOS_VALIDATED":
        oos = [b for b in done if b.kind == "oos" and b.metrics]
        ok = [b for b in oos if b.metrics.get("trades", 0) >= cls.spec.min_sample
              and (b.metrics.get("expectancy_r") or {}).get("lo") is not None
              and b.metrics["expectancy_r"]["lo"] > 0]
        if not ok:
            unmet.append(f"needs an out-of-sample run with ≥ {cls.spec.min_sample} trades and expectancy (R) "
                         "95% lower bound > 0 after costs")
        if current_state(db, sid, version) not in ("BACKTESTED",):
            unmet.append("must be BACKTESTED first")
        evidence["oos_runs"] = [{"id": str(b.id), "trades": b.metrics.get("trades"),
                                 "expectancy_r": b.metrics.get("expectancy_r")} for b in oos][:10]
    elif target == "PAPER_TRADING":
        if current_state(db, sid, version) != "OOS_VALIDATED":
            unmet.append("must be OOS_VALIDATED first")
    elif target == "PAPER_VALIDATED":
        if current_state(db, sid, version) not in ("OOS_VALIDATED", "PAPER_TRADING"):
            unmet.append("must be OOS_VALIDATED or PAPER_TRADING first")
        unmet += paper_evidence(db, sid, version, evidence)
    elif target == "LIVE_ELIGIBLE":
        from app.live.gates import acknowledgement

        if current_state(db, sid, version) != "PAPER_VALIDATED":
            unmet.append("must be PAPER_VALIDATED first")
        unmet += paper_evidence(db, sid, version, evidence)  # still true today (no degradation since)
        if acknowledgement(db, "compliance_review") is None:
            unmet.append("record your compliance-checklist review first (Approvals page)")
    elif target == "LIVE":
        if current_state(db, sid, version) != "LIVE_ELIGIBLE":
            unmet.append("must be LIVE_ELIGIBLE first")
        from app.core.mode import Mode, current_mode

        if current_mode(db) not in (Mode.ASSISTED, Mode.AUTO):
            unmet.append("LIVE marks a strategy actively trading real money: switch to ASSISTED first")
    return unmet, evidence


def paper_evidence(db: Session, sid: str, version: str, evidence: dict[str, Any]) -> list[str]:
    """Spec §27 paper gates: ≥ N paper trading days and ≥ M paper trades for the strategy, paper drawdown within the
    risk limit, and no DEGRADED health verdict (paper performance vs backtest, Phase 13)."""
    from app.db.models import EquitySnapshot, JournalEntry, OrderIntent, StrategyHealth
    from app.risk import config as rcfg

    s = get_settings()
    unmet: list[str] = []
    first = db.scalar(select(OrderIntent.created_at).where(OrderIntent.strategy_id == sid,
                                                           OrderIntent.broker == "PAPER")
                      .order_by(OrderIntent.created_at).limit(1))
    days = 0
    if first is not None:
        days = len(set(db.scalars(select(EquitySnapshot.date).where(EquitySnapshot.date >= first.date()))))
    trades = list(db.scalars(select(JournalEntry).where(JournalEntry.strategy_id == sid)
                             .order_by(JournalEntry.closed_at)))
    cum, peak, worst = 0.0, 0.0, 0.0
    for t in trades:
        cum += t.net_pnl
        peak = max(peak, cum)
        worst = max(worst, peak - cum)
    dd_pct = 100 * worst / s.paper_capital
    _, cfg = rcfg.active(db)
    health = db.scalar(select(StrategyHealth).where(StrategyHealth.strategy_id == sid,
                                                    StrategyHealth.version == version)
                       .order_by(StrategyHealth.computed_at.desc()).limit(1))
    evidence["paper"] = {"trading_days": days, "trades": len(trades), "net_pnl": round(cum, 2),
                         "max_drawdown_pct": round(dd_pct, 3), "health": health.status if health else None}
    if days < s.paper_gate_min_days:
        unmet.append(f"needs ≥ {s.paper_gate_min_days} paper trading days (has {days})")
    if len(trades) < s.paper_gate_min_trades:
        unmet.append(f"needs ≥ {s.paper_gate_min_trades} closed paper trades (has {len(trades)})")
    if dd_pct > cfg.max_drawdown_pct:
        unmet.append(f"paper drawdown {dd_pct:.2f}% exceeds the {cfg.max_drawdown_pct}% limit")
    if health is None:
        unmet.append("no strategy-health evaluation yet (runs post-market, Phase 13)")
    elif health.status == "DEGRADED":
        unmet.append("paper results are significantly worse than the backtest (DEGRADED)")
    return unmet


def change_state(db: Session, sid: str, version: str, target: str, actor: str, mode: str) -> str:
    unmet, evidence = gate_check(db, sid, version, target)
    if unmet:
        raise PermissionError("; ".join(unmet))
    before = current_state(db, sid, version)
    db.add(StrategyState(strategy_id=sid, version=version, state=target, changed_at=get_clock().now(),
                         changed_by=actor, evidence=evidence))
    audit.append(db, actor=actor, action="strategy_state_changed", entity="strategy", entity_id=f"{sid}@{version}",
                 mode=mode, before={"state": before}, after={"state": target, "evidence": evidence})
    return target
