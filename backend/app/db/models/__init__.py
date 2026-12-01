"""ORM models. Phase 1 covers users, system mode, audit log, trading calendar and system health.

Append-only tables (``audit_log``, ``system_mode_changes``) are protected by database triggers created in the
initial migration, so even a bug in application code cannot rewrite history.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    Integer,
    Numeric,
    String,
    Table,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    totp_secret_enc: Mapped[str] = mapped_column(Text)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_login_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class SystemModeChange(Base):
    __tablename__ = "system_mode_changes"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    mode: Mapped[str] = mapped_column(String(16))
    changed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    changed_by: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    entity: Mapped[str] = mapped_column(String(64))
    entity_id: Mapped[str | None] = mapped_column(String(128))
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    mode: Mapped[str] = mapped_column(String(16))
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)


class TradingCalendarDay(Base):
    __tablename__ = "trading_calendar"

    exchange: Mapped[str] = mapped_column(String(8), primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    is_trading_day: Mapped[bool] = mapped_column(Boolean)
    session_type: Mapped[str | None] = mapped_column(String(16))
    open_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    close_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text)
    verified_on: Mapped[dt.date] = mapped_column(Date)


class SystemHealth(Base):
    """Timescale hypertable on ``ts``."""

    __tablename__ = "system_health"

    component: Mapped[str] = mapped_column(String(64), primary_key=True)
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    status: Mapped[str] = mapped_column(String(16))
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


# ------------------------------------------------------------------ Phase 2: market data


class KiteSession(Base):
    __tablename__ = "kite_sessions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kite_user_id: Mapped[str] = mapped_column(String(32))
    access_token_enc: Mapped[str] = mapped_column(Text)
    login_time: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    invalidated_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    invalidated_reason: Mapped[str | None] = mapped_column(Text)


class Instrument(Base):
    __tablename__ = "instruments"

    instrument_token: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    exchange_token: Mapped[int] = mapped_column(BigInteger)
    tradingsymbol: Mapped[str] = mapped_column(String(64))
    name: Mapped[str | None] = mapped_column(Text)
    exchange: Mapped[str] = mapped_column(String(8))
    segment: Mapped[str] = mapped_column(String(16))
    instrument_type: Mapped[str] = mapped_column(String(8))
    lot_size: Mapped[int] = mapped_column(Integer)
    tick_size: Mapped[Decimal] = mapped_column(Numeric(12, 4))
    expiry: Mapped[dt.date | None] = mapped_column(Date)
    strike: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    first_seen_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    delisted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class InstrumentHistory(Base):
    __tablename__ = "instrument_history"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    instrument_token: Mapped[int] = mapped_column(BigInteger)
    field: Mapped[str] = mapped_column(String(32))
    old: Mapped[str | None] = mapped_column(Text)
    new: Mapped[str | None] = mapped_column(Text)
    effective_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(32))


class IndexConstituent(Base):
    __tablename__ = "index_constituents"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    index_name: Mapped[str] = mapped_column(String(64))
    tradingsymbol: Mapped[str] = mapped_column(String(64))
    isin: Mapped[str | None] = mapped_column(String(16))
    company_name: Mapped[str | None] = mapped_column(Text)
    industry: Mapped[str | None] = mapped_column(Text)
    instrument_token: Mapped[int | None] = mapped_column(BigInteger)
    valid_from: Mapped[dt.date] = mapped_column(Date)
    valid_to: Mapped[dt.date | None] = mapped_column(Date)
    source: Mapped[str] = mapped_column(Text)
    published_at: Mapped[dt.date] = mapped_column(Date)
    ingested_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BackfillJob(Base):
    __tablename__ = "backfill_jobs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    instrument_token: Mapped[int] = mapped_column(BigInteger)
    interval: Mapped[str] = mapped_column(String(12))
    range_from: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    range_to: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16))
    rows: Mapped[int] = mapped_column(Integer, default=0)
    reason: Mapped[str] = mapped_column(String(32))
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class KiteIntervalLimit(Base):
    __tablename__ = "kite_interval_limits"

    interval: Mapped[str] = mapped_column(String(12), primary_key=True)
    max_days: Mapped[int] = mapped_column(Integer)
    measured_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)


class BrokerSnapshot(Base):
    __tablename__ = "broker_snapshots"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    payload: Mapped[Any] = mapped_column(JSONB)


def _candle_table(name: str, with_interval: bool) -> Table:
    cols: list[Column[Any]] = [Column("instrument_token", BigInteger, primary_key=True)]
    if with_interval:
        cols.append(Column("interval", String(12), primary_key=True))
    cols += [
        Column("ts", DateTime(timezone=True), primary_key=True),  # bar START, UTC
        Column("open", Float(53), nullable=False),
        Column("high", Float(53), nullable=False),
        Column("low", Float(53), nullable=False),
        Column("close", Float(53), nullable=False),
        Column("volume", BigInteger, nullable=False),
        Column("oi", BigInteger),
        Column("source", String(16), nullable=False),  # kite_hist | kite_ws
        Column("ingested_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    ]
    return Table(name, Base.metadata, *cols)


candles_1d = _candle_table("candles_1d", with_interval=False)
candles_intraday = _candle_table("candles_intraday", with_interval=True)

ticks = Table(
    "ticks",
    Base.metadata,
    Column("instrument_token", BigInteger, primary_key=True),
    Column("ts", DateTime(timezone=True), primary_key=True),
    Column("seq", Integer, primary_key=True),
    Column("ltp", Float(53), nullable=False),
    Column("volume", BigInteger),
    Column("oi", BigInteger),
    Column("depth", JSONB),
    Column("received_at", DateTime(timezone=True), nullable=False),
)


# ------------------------------------------------------------------ Phase 3: data quality, corporate actions, macro


class DqRun(Base):
    __tablename__ = "dq_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    started_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    scope: Mapped[str] = mapped_column(String(64))
    instruments: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[Any] = mapped_column(JSONB, nullable=True)
    notes: Mapped[Any] = mapped_column(JSONB, nullable=True)


class DataQualityIncident(Base):
    __tablename__ = "data_quality_incidents"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    check_name: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(8))
    instrument_token: Mapped[int | None] = mapped_column(BigInteger)
    subject: Mapped[str] = mapped_column(String(64))
    details: Mapped[Any] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open")
    first_seen_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_id: Mapped[int | None] = mapped_column(BigInteger)


class CorporateAction(Base):
    __tablename__ = "corporate_actions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    instrument_token: Mapped[int] = mapped_column(BigInteger)
    ex_date: Mapped[dt.date] = mapped_column(Date)
    action_type: Mapped[str] = mapped_column(String(16))
    price_factor: Mapped[Decimal] = mapped_column(Numeric(18, 10))
    ratio_label: Mapped[str | None] = mapped_column(String(32))
    source: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))
    evidence: Mapped[Any] = mapped_column(JSONB, nullable=True)
    published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[str | None] = mapped_column(String(64))
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MarketBreadth(Base):
    __tablename__ = "market_breadth"

    universe: Mapped[str] = mapped_column(String(64), primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    members_used: Mapped[int] = mapped_column(Integer)
    advances: Mapped[int] = mapped_column(Integer)
    declines: Mapped[int] = mapped_column(Integer)
    unchanged: Mapped[int] = mapped_column(Integer)
    pct_above_20dma: Mapped[float | None] = mapped_column(Float(53))
    pct_above_50dma: Mapped[float | None] = mapped_column(Float(53))
    pct_above_200dma: Mapped[float | None] = mapped_column(Float(53))
    new_52w_highs: Mapped[int | None] = mapped_column(Integer)
    new_52w_lows: Mapped[int | None] = mapped_column(Integer)
    membership_point_in_time: Mapped[bool] = mapped_column(Boolean)
    published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    method_version: Mapped[str] = mapped_column(String(16))


class MacroSeries(Base):
    __tablename__ = "macro_series"

    series_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source: Mapped[str] = mapped_column(String(16))
    title: Mapped[str | None] = mapped_column(Text)
    units: Mapped[str | None] = mapped_column(Text)
    frequency: Mapped[str | None] = mapped_column(String(16))
    pit_method: Mapped[str] = mapped_column(String(16))
    lag_days: Mapped[int] = mapped_column(Integer)
    category: Mapped[str | None] = mapped_column(String(32))
    last_fetched_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)


class MacroObservation(Base):
    __tablename__ = "macro_observations"

    series_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    obs_date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    vintage_start: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    value: Mapped[float | None] = mapped_column(Float(53))
    published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    ingested_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ------------------------------------------------------------------ Phase 4: technical, regime, sectors


class Regime(Base):
    __tablename__ = "regimes"

    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    trend: Mapped[str] = mapped_column(String(16))
    volatility: Mapped[str] = mapped_column(String(16))
    breadth: Mapped[str] = mapped_column(String(16))
    overlay: Mapped[str] = mapped_column(String(16))
    risk_multiplier: Mapped[float] = mapped_column(Float(53))
    inputs: Mapped[Any] = mapped_column(JSONB)
    narrative: Mapped[str] = mapped_column(Text)
    rule_version: Mapped[str] = mapped_column(String(16))
    published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class SectorMetric(Base):
    __tablename__ = "sector_metrics"

    sector: Mapped[str] = mapped_column(String(64), primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    close: Mapped[float] = mapped_column(Float(53))
    ret_1: Mapped[float | None] = mapped_column(Float(53))
    ret_5: Mapped[float | None] = mapped_column(Float(53))
    ret_10: Mapped[float | None] = mapped_column(Float(53))
    ret_20: Mapped[float | None] = mapped_column(Float(53))
    ret_60: Mapped[float | None] = mapped_column(Float(53))
    ret_120: Mapped[float | None] = mapped_column(Float(53))
    rs: Mapped[float | None] = mapped_column(Float(53))
    rs_ratio: Mapped[float | None] = mapped_column(Float(53))
    rs_momentum: Mapped[float | None] = mapped_column(Float(53))
    quadrant: Mapped[str | None] = mapped_column(String(16))
    method_version: Mapped[str] = mapped_column(String(16))
    published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class IndustryBreadth(Base):
    __tablename__ = "industry_breadth"

    industry: Mapped[str] = mapped_column(String(128), primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    members: Mapped[int] = mapped_column(Integer)
    pct_above_50dma: Mapped[float | None] = mapped_column(Float(53))
    avg_ret_20_pct: Mapped[float | None] = mapped_column(Float(53))
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class TechnicalSnapshot(Base):
    __tablename__ = "technical_snapshots"

    instrument_token: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    values: Mapped[Any] = mapped_column(JSONB)
    flags: Mapped[Any] = mapped_column(JSONB)
    setups: Mapped[Any] = mapped_column(JSONB)
    score_c1: Mapped[float | None] = mapped_column(Float(53))
    c1_components: Mapped[Any] = mapped_column(JSONB, nullable=True)
    rs_rank: Mapped[float | None] = mapped_column(Float(53))
    engine_version: Mapped[str] = mapped_column(String(16))
    indicator_version: Mapped[str] = mapped_column(String(16))
    published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


# ------------------------------------------------------------------ Phase 5: strategies and backtests


class StrategyVersion(Base):
    __tablename__ = "strategy_versions"

    strategy_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    version: Mapped[str] = mapped_column(String(16), primary_key=True)
    spec: Mapped[Any] = mapped_column(JSONB)
    code_hash: Mapped[str] = mapped_column(String(64))
    registered_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class StrategyState(Base):
    __tablename__ = "strategy_states"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    strategy_id: Mapped[str] = mapped_column(String(64))
    version: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(20))
    changed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    changed_by: Mapped[str] = mapped_column(String(64))
    evidence: Mapped[Any] = mapped_column(JSONB, nullable=True)


class Backtest(Base):
    __tablename__ = "backtests"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(String(16))
    strategy_id: Mapped[str] = mapped_column(String(64))
    strategy_version: Mapped[str] = mapped_column(String(16))
    params: Mapped[Any] = mapped_column(JSONB)
    config: Mapped[Any] = mapped_column(JSONB)
    universe: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    metrics: Mapped[Any] = mapped_column(JSONB, nullable=True)
    bias_flags: Mapped[Any] = mapped_column(JSONB, nullable=True)
    skipped: Mapped[Any] = mapped_column(JSONB, nullable=True)
    equity: Mapped[Any] = mapped_column(JSONB, nullable=True)
    data_hash: Mapped[str | None] = mapped_column(String(64))
    result_hash: Mapped[str | None] = mapped_column(String(64))
    code_commit: Mapped[str] = mapped_column(String(64))
    engine_version: Mapped[str | None] = mapped_column(String(16))
    seed: Mapped[int] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    requested_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class BacktestTrade(Base):
    __tablename__ = "backtest_trades"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    backtest_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    instrument_token: Mapped[int] = mapped_column(BigInteger)
    symbol: Mapped[str] = mapped_column(String(64))
    entry_date: Mapped[dt.date] = mapped_column(Date)
    entry_price: Mapped[float] = mapped_column(Float(53))
    exit_date: Mapped[dt.date] = mapped_column(Date)
    exit_price: Mapped[float] = mapped_column(Float(53))
    qty: Mapped[int] = mapped_column(Integer)
    initial_stop: Mapped[float] = mapped_column(Float(53))
    target: Mapped[float | None] = mapped_column(Float(53))
    exit_reason: Mapped[str] = mapped_column(String(32))
    gross_pnl: Mapped[float] = mapped_column(Float(53))
    charges: Mapped[float] = mapped_column(Float(53))
    net_pnl: Mapped[float] = mapped_column(Float(53))
    r_multiple: Mapped[float] = mapped_column(Float(53))
    mae_r: Mapped[float] = mapped_column(Float(53))
    mfe_r: Mapped[float] = mapped_column(Float(53))
    bars_held: Mapped[int] = mapped_column(Integer)


# ------------------------------------------------------------------ Phase 6: risk


class RiskConfigVersion(Base):
    __tablename__ = "risk_configs"

    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    config: Mapped[Any] = mapped_column(JSONB)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text)


class RiskDecisionRecord(Base):
    __tablename__ = "risk_decisions"

    decision_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    instrument_token: Mapped[int] = mapped_column(BigInteger)
    symbol: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(24))
    mode: Mapped[str] = mapped_column(String(16))
    approved: Mapped[bool] = mapped_column(Boolean)
    approved_qty: Mapped[int] = mapped_column(Integer)
    risk_config_version: Mapped[int] = mapped_column(Integer)
    engine_version: Mapped[str] = mapped_column(String(16))
    record: Mapped[Any] = mapped_column(JSONB)
    signature: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(32))


class FactorSensitivity(Base):
    __tablename__ = "factor_sensitivities"

    instrument_token: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    factor: Mapped[str] = mapped_column(String(32), primary_key=True)
    window_days: Mapped[int] = mapped_column(Integer, primary_key=True)
    as_of: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    beta: Mapped[float | None] = mapped_column(Float(53))
    se: Mapped[float | None] = mapped_column(Float(53))
    r2: Mapped[float | None] = mapped_column(Float(53))
    n: Mapped[int] = mapped_column(Integer)
    method: Mapped[str] = mapped_column(String(32))
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


# ------------------------------------------------------------------ Phase 7: paper trading & execution


class PaperAccount(Base):
    __tablename__ = "paper_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(32), unique=True)
    starting_capital: Mapped[float] = mapped_column(Float(53))
    cash: Mapped[float] = mapped_column(Float(53))
    unsettled_cash: Mapped[float] = mapped_column(Float(53), default=0.0)
    equity_peak: Mapped[float] = mapped_column(Float(53))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    last_processed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class EquitySnapshot(Base):
    __tablename__ = "equity_snapshots"

    account_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    cash: Mapped[float] = mapped_column(Float(53))
    positions_value: Mapped[float] = mapped_column(Float(53))
    equity: Mapped[float] = mapped_column(Float(53))
    realized_pnl: Mapped[float] = mapped_column(Float(53))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class Signal(Base):
    __tablename__ = "signals"

    signal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    signal_date: Mapped[dt.date] = mapped_column(Date)
    instrument_token: Mapped[int] = mapped_column(BigInteger)
    symbol: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(24))
    strategy_id: Mapped[str] = mapped_column(String(64))
    strategy_version: Mapped[str] = mapped_column(String(16))
    plan: Mapped[Any] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16))
    decision_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    mode: Mapped[str] = mapped_column(String(16))


class OrderIntent(Base):
    __tablename__ = "order_intents"

    intent_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    decision_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), unique=True)
    tag: Mapped[str] = mapped_column(String(20), unique=True)
    signal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    account_id: Mapped[int] = mapped_column(Integer)
    broker: Mapped[str] = mapped_column(String(16))
    instrument_token: Mapped[int] = mapped_column(BigInteger)
    symbol: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(24))
    side: Mapped[str] = mapped_column(String(4))
    qty: Mapped[int] = mapped_column(Integer)
    order_type: Mapped[str] = mapped_column(String(8))
    limit_price: Mapped[float | None] = mapped_column(Float(53))
    trigger_price: Mapped[float | None] = mapped_column(Float(53))
    stop: Mapped[float | None] = mapped_column(Float(53))
    target: Mapped[float | None] = mapped_column(Float(53))
    strategy_id: Mapped[str | None] = mapped_column(String(64))
    valid_for_date: Mapped[dt.date] = mapped_column(Date)
    state: Mapped[str] = mapped_column(String(16))
    filled_qty: Mapped[int] = mapped_column(Integer, default=0)
    avg_price: Mapped[float | None] = mapped_column(Float(53))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    broker_order_id: Mapped[str | None] = mapped_column(String(32), nullable=True)  # Zerodha order id (live)


class OrderEvent(Base):
    __tablename__ = "order_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    intent_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    from_state: Mapped[str | None] = mapped_column(String(16))
    to_state: Mapped[str] = mapped_column(String(16))
    detail: Mapped[Any] = mapped_column(JSONB, nullable=True)


class Fill(Base):
    __tablename__ = "fills"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    intent_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    account_id: Mapped[int] = mapped_column(Integer)
    instrument_token: Mapped[int] = mapped_column(BigInteger)
    side: Mapped[str] = mapped_column(String(4))
    qty: Mapped[int] = mapped_column(Integer)
    price: Mapped[float] = mapped_column(Float(53))
    charges: Mapped[float] = mapped_column(Float(53))
    charges_detail: Mapped[Any] = mapped_column(JSONB)
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    bar_ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    fill_model: Mapped[str] = mapped_column(String(32))


class PaperPosition(Base):
    __tablename__ = "paper_positions"

    account_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_token: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(64))
    qty: Mapped[int] = mapped_column(Integer)
    avg_price: Mapped[float] = mapped_column(Float(53))
    stop: Mapped[float | None] = mapped_column(Float(53))
    initial_stop: Mapped[float | None] = mapped_column(Float(53))
    target: Mapped[float | None] = mapped_column(Float(53))
    strategy_id: Mapped[str | None] = mapped_column(String(64))
    signal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    opened_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    bars_held: Mapped[int] = mapped_column(Integer, default=0)
    high_watermark: Mapped[float] = mapped_column(Float(53))
    low_watermark: Mapped[float] = mapped_column(Float(53))
    entry_charges: Mapped[float] = mapped_column(Float(53))
    last_price: Mapped[float | None] = mapped_column(Float(53))
    pending_exit: Mapped[str | None] = mapped_column(String(32))


class JournalEntry(Base):
    __tablename__ = "journal_entries"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    account_id: Mapped[int] = mapped_column(Integer)
    instrument_token: Mapped[int] = mapped_column(BigInteger)
    symbol: Mapped[str] = mapped_column(String(64))
    strategy_id: Mapped[str | None] = mapped_column(String(64))
    signal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    opened_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    qty: Mapped[int] = mapped_column(Integer)
    entry_price: Mapped[float] = mapped_column(Float(53))
    exit_price: Mapped[float] = mapped_column(Float(53))
    initial_stop: Mapped[float | None] = mapped_column(Float(53))
    exit_reason: Mapped[str] = mapped_column(String(32))
    gross_pnl: Mapped[float] = mapped_column(Float(53))
    charges: Mapped[float] = mapped_column(Float(53))
    net_pnl: Mapped[float] = mapped_column(Float(53))
    r_multiple: Mapped[float | None] = mapped_column(Float(53))
    mae_r: Mapped[float | None] = mapped_column(Float(53))
    mfe_r: Mapped[float | None] = mapped_column(Float(53))
    bars_held: Mapped[int] = mapped_column(Integer)
    context: Mapped[Any] = mapped_column(JSONB, nullable=True)


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    kind: Mapped[str] = mapped_column(String(32))
    priority: Mapped[str] = mapped_column(String(8))
    dedup_key: Mapped[str] = mapped_column(String(128))
    text: Mapped[str] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class KillSwitchEvent(Base):
    __tablename__ = "kill_switch_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    action: Mapped[str] = mapped_column(String(8))
    source: Mapped[str] = mapped_column(String(32))
    actor: Mapped[str] = mapped_column(String(64))
    policy: Mapped[str | None] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(Text)


# ------------------------------------------------------------------ Phase 8: watchlist


class WatchlistItem(Base):
    __tablename__ = "watchlist"

    instrument_token: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(Text)
    added_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    added_by: Mapped[str] = mapped_column(String(64))


# ------------------------------------------------------------------ Phase 9: fundamentals, ownership, events


class ImportedFile(Base):
    __tablename__ = "imported_files"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    file_name: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64), unique=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    source_note: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    imported_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    imported_by: Mapped[str] = mapped_column(String(64))
    result: Mapped[Any] = mapped_column(JSONB)


class FinancialStatement(Base):
    __tablename__ = "financial_statements"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    instrument_token: Mapped[int] = mapped_column(BigInteger)
    period_start: Mapped[dt.date | None] = mapped_column(Date)
    period_end: Mapped[dt.date] = mapped_column(Date)
    period_type: Mapped[str] = mapped_column(String(4))
    consolidated: Mapped[bool] = mapped_column(Boolean)
    line_item: Mapped[str] = mapped_column(String(48))
    value: Mapped[Decimal] = mapped_column(Numeric(24, 4))
    currency: Mapped[str] = mapped_column(String(8), default="INR")
    version: Mapped[int] = mapped_column(Integer)
    published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    source_file_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class Shareholding(Base):
    __tablename__ = "shareholding"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    instrument_token: Mapped[int] = mapped_column(BigInteger)
    quarter_end: Mapped[dt.date] = mapped_column(Date)
    category: Mapped[str] = mapped_column(String(32))
    pct: Mapped[Decimal] = mapped_column(Numeric(8, 4))
    pledged_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    source_file_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))


class InstitutionalFlow(Base):
    __tablename__ = "institutional_flows"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date)
    category: Mapped[str] = mapped_column(String(8))
    segment: Mapped[str] = mapped_column(String(16))
    buy_cr: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    sell_cr: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    net_cr: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    status: Mapped[str] = mapped_column(String(12))
    published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    source_file_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))


class BulkBlockDeal(Base):
    __tablename__ = "bulk_block_deals"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date)
    instrument_token: Mapped[int | None] = mapped_column(BigInteger)
    symbol: Mapped[str] = mapped_column(String(64))
    deal_type: Mapped[str] = mapped_column(String(8))
    client: Mapped[str] = mapped_column(Text)
    side: Mapped[str] = mapped_column(String(4))
    qty: Mapped[int] = mapped_column(BigInteger)
    price: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    source_file_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))


class SurveillanceEntry(Base):
    __tablename__ = "surveillance_lists"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    instrument_token: Mapped[int | None] = mapped_column(BigInteger)
    symbol: Mapped[str] = mapped_column(String(64))
    list_name: Mapped[str] = mapped_column(String(16))
    stage: Mapped[str | None] = mapped_column(String(32))
    valid_from: Mapped[dt.date] = mapped_column(Date)
    valid_to: Mapped[dt.date | None] = mapped_column(Date)
    published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    source_file_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))


class CorporateEvent(Base):
    __tablename__ = "corporate_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    instrument_token: Mapped[int | None] = mapped_column(BigInteger)
    symbol: Mapped[str] = mapped_column(String(64))
    event_type: Mapped[str] = mapped_column(String(24))
    event_date: Mapped[dt.date] = mapped_column(Date)
    purpose: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    source_file_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))


class FundamentalSnapshot(Base):
    __tablename__ = "fundamental_snapshots"

    instrument_token: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    as_of: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    formula_version: Mapped[str] = mapped_column(String(16), primary_key=True)
    basis: Mapped[str | None] = mapped_column(String(16))
    ratios: Mapped[Any] = mapped_column(JSONB)
    forensic: Mapped[Any] = mapped_column(JSONB)
    inputs: Mapped[Any] = mapped_column(JSONB)
    score_c5: Mapped[float | None] = mapped_column(Float(53))
    c5_components: Mapped[Any] = mapped_column(JSONB, nullable=True)
    score_c7: Mapped[float | None] = mapped_column(Float(53))
    c7_components: Mapped[Any] = mapped_column(JSONB, nullable=True)
    notes: Mapped[Any] = mapped_column(JSONB)
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


# ------------------------------------------------------------------ Phase 10: news, LLM governance


class NewsCluster(Base):
    __tablename__ = "news_clusters"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    first_published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    last_published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    headline: Mapped[str] = mapped_column(Text)
    first_doc_id: Mapped[int | None] = mapped_column(BigInteger)
    size: Mapped[int] = mapped_column(Integer)
    domains: Mapped[Any] = mapped_column(JSONB)
    top_credibility: Mapped[str] = mapped_column(String(12))
    verification: Mapped[str] = mapped_column(String(12))
    simhash: Mapped[int] = mapped_column(BigInteger)
    tokens: Mapped[Any] = mapped_column(JSONB)
    relevant: Mapped[bool] = mapped_column(Boolean)
    status: Mapped[str] = mapped_column(String(16))
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[str] = mapped_column(String(48))
    source_kind: Mapped[str] = mapped_column(String(12))
    url: Mapped[str] = mapped_column(Text)
    domain: Mapped[str | None] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(16))
    published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    published_estimated: Mapped[bool] = mapped_column(Boolean)
    ingested_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    content_hash: Mapped[str] = mapped_column(String(64), unique=True)
    simhash: Mapped[int] = mapped_column(BigInteger)
    credibility: Mapped[str] = mapped_column(String(12))
    licence_class: Mapped[str] = mapped_column(String(16))
    injection_flags: Mapped[Any] = mapped_column(JSONB)
    cluster_id: Mapped[int] = mapped_column(BigInteger)


class DocumentEntity(Base):
    __tablename__ = "document_entities"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    doc_id: Mapped[int] = mapped_column(BigInteger)
    cluster_id: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(16))
    ref: Mapped[str] = mapped_column(String(64))
    instrument_token: Mapped[int | None] = mapped_column(BigInteger)
    mention: Mapped[str] = mapped_column(Text)
    method: Mapped[str] = mapped_column(String(12))
    score: Mapped[float] = mapped_column(Float(53))


class LlmCall(Base):
    __tablename__ = "llm_calls"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    agent: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(48))
    prompt_version: Mapped[str] = mapped_column(String(32))
    params: Mapped[Any] = mapped_column(JSONB)
    input_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)
    cache_read_tokens: Mapped[int] = mapped_column(Integer)
    cache_write_tokens: Mapped[int] = mapped_column(Integer)
    cost_inr: Mapped[Decimal] = mapped_column(Numeric(12, 4))
    status: Mapped[str] = mapped_column(String(16))
    error: Mapped[str | None] = mapped_column(Text)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    request_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class EventClassification(Base):
    __tablename__ = "event_classifications"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    cluster_id: Mapped[int] = mapped_column(BigInteger)
    content_hash: Mapped[str] = mapped_column(String(64))
    classifier_version: Mapped[str] = mapped_column(String(16))
    prompt_version: Mapped[str] = mapped_column(String(32))
    taxonomy_version: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(48))
    event_type: Mapped[str] = mapped_column(String(64))
    sentiment: Mapped[str] = mapped_column(String(12))
    novelty: Mapped[str] = mapped_column(String(12))
    scope: Mapped[str] = mapped_column(String(12))
    duration: Mapped[str] = mapped_column(String(12))
    confidence: Mapped[float] = mapped_column(Float(53))
    injection_suspected: Mapped[bool] = mapped_column(Boolean)
    entities: Mapped[Any] = mapped_column(JSONB)
    dropped: Mapped[Any] = mapped_column(JSONB)
    credibility_note: Mapped[str | None] = mapped_column(Text)
    llm_call_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class EvalLabel(Base):
    __tablename__ = "eval_labels"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    cluster_id: Mapped[int] = mapped_column(BigInteger)
    event_type: Mapped[str] = mapped_column(String(64))
    direction: Mapped[str] = mapped_column(String(12))
    entities: Mapped[Any] = mapped_column(JSONB)
    note: Mapped[str | None] = mapped_column(Text)
    labelled_by: Mapped[str] = mapped_column(String(64))
    labelled_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class NewsFetchRun(Base):
    __tablename__ = "news_fetch_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[str] = mapped_column(String(48))
    started_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16))
    fetched: Mapped[int] = mapped_column(Integer)
    inserted: Mapped[int] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)


# ------------------------------------------------------------------ Phase 11: knowledge graph and event impact


class KgEntity(Base):
    __tablename__ = "kg_entities"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    type: Mapped[str] = mapped_column(String(24))
    key: Mapped[str] = mapped_column(String(128))
    name: Mapped[str] = mapped_column(Text)
    aliases: Mapped[Any] = mapped_column(JSONB)
    instrument_token: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class KgRelationship(Base):
    __tablename__ = "kg_relationships"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    from_id: Mapped[int] = mapped_column(BigInteger)
    to_id: Mapped[int] = mapped_column(BigInteger)
    type: Mapped[str] = mapped_column(String(32))
    weight: Mapped[float | None] = mapped_column(Float(53))
    unit: Mapped[str | None] = mapped_column(String(24))
    valid_from: Mapped[dt.date | None] = mapped_column(Date)
    valid_to: Mapped[dt.date | None] = mapped_column(Date)
    confidence: Mapped[float] = mapped_column(Float(53))
    verified: Mapped[bool] = mapped_column(Boolean)
    source_kind: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class KgClaim(Base):
    __tablename__ = "kg_claims"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    rel_id: Mapped[int] = mapped_column(BigInteger)
    source_kind: Mapped[str] = mapped_column(String(16))
    source_ref: Mapped[str] = mapped_column(Text)
    page: Mapped[int | None] = mapped_column(Integer)
    quote: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float(53))
    status: Mapped[str] = mapped_column(String(12))
    extractor_version: Mapped[str | None] = mapped_column(String(32))
    extracted_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    reviewed_by: Mapped[str | None] = mapped_column(String(64))
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class TransmissionRule(Base):
    __tablename__ = "transmission_rules"

    rule_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    version: Mapped[str] = mapped_column(String(16), primary_key=True)
    trigger: Mapped[Any] = mapped_column(JSONB)
    affected: Mapped[Any] = mapped_column(JSONB)
    horizon_days: Mapped[int] = mapped_column(Integer)
    rationale: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12))
    status_reason: Mapped[str | None] = mapped_column(Text)
    status_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class EventStudyResult(Base):
    __tablename__ = "event_study_results"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    study_id: Mapped[str] = mapped_column(String(64))
    version: Mapped[str] = mapped_column(String(16))
    rule_id: Mapped[str | None] = mapped_column(String(48))
    group_key: Mapped[str] = mapped_column(String(96))
    window: Mapped[str] = mapped_column(String(12))
    n: Mapped[int] = mapped_column(Integer)
    mean: Mapped[float | None] = mapped_column(Float(53))
    median: Mapped[float | None] = mapped_column(Float(53))
    hit_rate: Mapped[float | None] = mapped_column(Float(53))
    std: Mapped[float | None] = mapped_column(Float(53))
    p_raw: Mapped[float | None] = mapped_column(Float(53))
    p_adj: Mapped[float | None] = mapped_column(Float(53))
    date_from: Mapped[dt.date | None] = mapped_column(Date)
    date_to: Mapped[dt.date | None] = mapped_column(Date)
    regime_breakdown: Mapped[Any] = mapped_column(JSONB)
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class RulePerformance(Base):
    __tablename__ = "transmission_rule_performance"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    rule_id: Mapped[str] = mapped_column(String(48))
    version: Mapped[str] = mapped_column(String(16))
    as_of: Mapped[dt.date] = mapped_column(Date)
    n: Mapped[int] = mapped_column(Integer)
    hit_rate: Mapped[float | None] = mapped_column(Float(53))
    mean_ar: Mapped[float | None] = mapped_column(Float(53))
    p_adj: Mapped[float | None] = mapped_column(Float(53))
    status: Mapped[str] = mapped_column(String(12))
    reason: Mapped[str | None] = mapped_column(Text)
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class MarketEvent(Base):
    __tablename__ = "market_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    source_ref: Mapped[str] = mapped_column(String(64))
    event_type: Mapped[str] = mapped_column(String(64))
    headline: Mapped[str] = mapped_column(Text)
    first_published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    detected_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    verification: Mapped[str] = mapped_column(String(12))
    scope: Mapped[str | None] = mapped_column(String(12))
    payload: Mapped[Any] = mapped_column(JSONB)
    model_versions: Mapped[Any] = mapped_column(JSONB)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class EventImpact(Base):
    __tablename__ = "event_impacts"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_id: Mapped[int] = mapped_column(BigInteger)
    instrument_token: Mapped[int] = mapped_column(BigInteger)
    symbol: Mapped[str] = mapped_column(String(64))
    order: Mapped[int] = mapped_column(Integer)
    relationship_path: Mapped[Any] = mapped_column(JSONB)
    expected_direction: Mapped[str] = mapped_column(String(10))
    move_lo: Mapped[float | None] = mapped_column(Float(53))
    move_hi: Mapped[float | None] = mapped_column(Float(53))
    horizon_days: Mapped[int] = mapped_column(Integer)
    evidence: Mapped[Any] = mapped_column(JSONB)
    priced_in_status: Mapped[str] = mapped_column(String(24))
    abnormal_return: Mapped[float | None] = mapped_column(Float(53))
    confidence: Mapped[str] = mapped_column(String(8))
    rule_id: Mapped[str | None] = mapped_column(String(48))
    rule_status: Mapped[str | None] = mapped_column(String(12))
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


# ------------------------------------------------------------------ Phase 12: scoring, research runs, reports


class OpportunityScore(Base):
    __tablename__ = "opportunity_scores"

    instrument_token: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    score_version: Mapped[str] = mapped_column(String(16), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(64))
    score: Mapped[float | None] = mapped_column(Float(53))
    classification: Mapped[str] = mapped_column(String(16))
    coverage: Mapped[float] = mapped_column(Float(53))
    components: Mapped[Any] = mapped_column(JSONB)
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class ResearchRun(Base):
    __tablename__ = "research_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(12))
    as_of: Mapped[dt.date] = mapped_column(Date)
    started_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    steps: Mapped[Any] = mapped_column(JSONB)
    budget_inr: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    spent_inr: Mapped[Decimal] = mapped_column(Numeric(10, 4))
    data_as_of: Mapped[Any] = mapped_column(JSONB)
    versions: Mapped[Any] = mapped_column(JSONB)
    summary: Mapped[Any] = mapped_column(JSONB)
    triggered_by: Mapped[str] = mapped_column(String(64))


class AgentOutput(Base):
    __tablename__ = "agent_outputs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int | None] = mapped_column(BigInteger)
    agent: Mapped[str] = mapped_column(String(32))
    agent_version: Mapped[str] = mapped_column(String(16))
    prompt_version: Mapped[str | None] = mapped_column(String(32))
    symbol: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12))
    evidence_hash: Mapped[str] = mapped_column(String(64))
    evidence: Mapped[Any] = mapped_column(JSONB)
    output: Mapped[Any] = mapped_column(JSONB)
    dropped_claims: Mapped[Any] = mapped_column(JSONB)
    reason: Mapped[str | None] = mapped_column(Text)
    llm_call_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class TradePlan(Base):
    __tablename__ = "trade_plans"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int | None] = mapped_column(BigInteger)
    signal_id: Mapped[str] = mapped_column(String(36))
    symbol: Mapped[str] = mapped_column(String(64))
    instrument_token: Mapped[int] = mapped_column(BigInteger)
    plan: Mapped[Any] = mapped_column(JSONB)
    red_team_output_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class ResearchReport(Base):
    __tablename__ = "research_reports"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int | None] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(Text)
    as_of: Mapped[dt.date] = mapped_column(Date)
    sections: Mapped[Any] = mapped_column(JSONB)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


# ------------------------------------------------------------------ Phase 13: learning loop


class SignalOutcome(Base):
    __tablename__ = "signal_outcomes"

    signal_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(64))
    instrument_token: Mapped[int] = mapped_column(BigInteger)
    strategy_id: Mapped[str] = mapped_column(String(64))
    strategy_version: Mapped[str] = mapped_column(String(16))
    signal_date: Mapped[dt.date] = mapped_column(Date)
    accepted: Mapped[bool] = mapped_column(Boolean)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(12))
    hit: Mapped[bool | None] = mapped_column(Boolean)
    r_multiple: Mapped[float | None] = mapped_column(Float(53))
    exit_reason: Mapped[str | None] = mapped_column(String(24))
    bars_held: Mapped[int | None] = mapped_column(Integer)
    mae_r: Mapped[float | None] = mapped_column(Float(53))
    mfe_r: Mapped[float | None] = mapped_column(Float(53))
    entry_price: Mapped[float | None] = mapped_column(Float(53))
    exit_price: Mapped[float | None] = mapped_column(Float(53))
    slippage_pct: Mapped[float | None] = mapped_column(Float(53))
    p_hat: Mapped[float | None] = mapped_column(Float(53))
    context: Mapped[Any] = mapped_column(JSONB)
    evaluated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class CalibrationMetric(Base):
    __tablename__ = "calibration_metrics"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    as_of: Mapped[dt.date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(32))
    key: Mapped[str] = mapped_column(String(96))
    n: Mapped[int] = mapped_column(Integer)
    brier: Mapped[float | None] = mapped_column(Float(53))
    mean_pred: Mapped[float | None] = mapped_column(Float(53))
    hit_rate: Mapped[float | None] = mapped_column(Float(53))
    details: Mapped[Any] = mapped_column(JSONB)
    method: Mapped[str] = mapped_column(String(16))
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class StrategyHealth(Base):
    __tablename__ = "strategy_health"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    as_of: Mapped[dt.date] = mapped_column(Date)
    strategy_id: Mapped[str] = mapped_column(String(64))
    version: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(20))
    n_live: Mapped[int] = mapped_column(Integer)
    mean_r_live: Mapped[float | None] = mapped_column(Float(53))
    n_backtest: Mapped[int] = mapped_column(Integer)
    mean_r_backtest: Mapped[float | None] = mapped_column(Float(53))
    z: Mapped[float | None] = mapped_column(Float(53))
    p_degraded: Mapped[float | None] = mapped_column(Float(53))
    consecutive_losses: Mapped[int] = mapped_column(Integer)
    slippage: Mapped[Any] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(12))
    reasons: Mapped[Any] = mapped_column(JSONB)
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class ImprovementProposal(Base):
    __tablename__ = "improvement_proposals"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    kind: Mapped[str] = mapped_column(String(24))
    target: Mapped[str] = mapped_column(String(96))
    proposal: Mapped[Any] = mapped_column(JSONB)
    evidence: Mapped[Any] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(12))
    decided_by: Mapped[str | None] = mapped_column(String(64))
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)


# ------------------------------------------------------------------ Phase 15: assisted live execution
class Approval(Base):
    __tablename__ = "approvals"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    active_from: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    kind: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(12))
    signal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    instrument_token: Mapped[int] = mapped_column(BigInteger)
    symbol: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(24))
    strategy_id: Mapped[str | None] = mapped_column(String(64))
    limit_price: Mapped[float] = mapped_column(Float(53))
    stop: Mapped[float | None] = mapped_column(Float(53))
    target: Mapped[float | None] = mapped_column(Float(53))
    zone_low: Mapped[float | None] = mapped_column(Float(53))
    zone_high: Mapped[float | None] = mapped_column(Float(53))
    qty_preview: Mapped[int | None] = mapped_column(Integer)
    card: Mapped[Any] = mapped_column(JSONB)
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[str | None] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(Text)
    decision_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    intent_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class LivePosition(Base):
    __tablename__ = "live_positions"

    instrument_token: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(64))
    qty: Mapped[int] = mapped_column(Integer)
    avg_price: Mapped[float] = mapped_column(Float(53))
    stop: Mapped[float | None] = mapped_column(Float(53))
    initial_stop: Mapped[float | None] = mapped_column(Float(53))
    target: Mapped[float | None] = mapped_column(Float(53))
    strategy_id: Mapped[str | None] = mapped_column(String(64))
    signal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    opened_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    entry_charges: Mapped[float] = mapped_column(Float(53), default=0.0)
    gtt_trigger_id: Mapped[int | None] = mapped_column(BigInteger)
    gtt_qty: Mapped[int | None] = mapped_column(Integer)
    gtt_stop: Mapped[float | None] = mapped_column(Float(53))
    gtt_target: Mapped[float | None] = mapped_column(Float(53))
    pending_exit: Mapped[str | None] = mapped_column(String(32))
    bars_held: Mapped[int] = mapped_column(Integer, default=0)
    high_watermark: Mapped[float | None] = mapped_column(Float(53))
    low_watermark: Mapped[float | None] = mapped_column(Float(53))
    last_price: Mapped[float | None] = mapped_column(Float(53))
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class LiveFill(Base):
    __tablename__ = "live_fills"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    trade_id: Mapped[str] = mapped_column(String(32), unique=True)
    broker_order_id: Mapped[str] = mapped_column(String(32))
    intent_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    instrument_token: Mapped[int] = mapped_column(BigInteger)
    symbol: Mapped[str] = mapped_column(String(64))
    side: Mapped[str] = mapped_column(String(4))
    qty: Mapped[int] = mapped_column(Integer)
    price: Mapped[float] = mapped_column(Float(53))
    charges: Mapped[float] = mapped_column(Float(53))
    source: Mapped[str] = mapped_column(String(8))
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class LiveTrade(Base):
    __tablename__ = "live_trades"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    instrument_token: Mapped[int] = mapped_column(BigInteger)
    symbol: Mapped[str] = mapped_column(String(64))
    strategy_id: Mapped[str | None] = mapped_column(String(64))
    signal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    opened_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    qty: Mapped[int] = mapped_column(Integer)
    entry_price: Mapped[float] = mapped_column(Float(53))
    exit_price: Mapped[float] = mapped_column(Float(53))
    initial_stop: Mapped[float | None] = mapped_column(Float(53))
    exit_reason: Mapped[str] = mapped_column(String(32))
    gross_pnl: Mapped[float] = mapped_column(Float(53))
    charges: Mapped[float] = mapped_column(Float(53))
    net_pnl: Mapped[float] = mapped_column(Float(53))
    r_multiple: Mapped[float | None] = mapped_column(Float(53))


class LiveEquitySnapshot(Base):
    __tablename__ = "live_equity_snapshots"

    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    equity: Mapped[float] = mapped_column(Float(53))
    realized: Mapped[float] = mapped_column(Float(53))
    unrealized: Mapped[float] = mapped_column(Float(53))
    cap: Mapped[float] = mapped_column(Float(53))
    taken_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class ReconciliationRun(Base):
    __tablename__ = "reconciliation_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    ok: Mapped[bool] = mapped_column(Boolean)
    issues: Mapped[Any] = mapped_column(JSONB)
    summary: Mapped[Any] = mapped_column(JSONB)


class LiveAcknowledgement(Base):
    __tablename__ = "live_acknowledgements"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    kind: Mapped[str] = mapped_column(String(24))
    value: Mapped[str] = mapped_column(String(128))
    actor: Mapped[str] = mapped_column(String(64))
