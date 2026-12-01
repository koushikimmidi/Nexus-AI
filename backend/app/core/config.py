"""Typed application settings, loaded from environment variables (prefix ``NEXUS_``) or ``.env``.

Secrets are ``SecretStr`` so they never appear in reprs or logs.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repository root (…/nexus-ai locally, /app in the container): config defaults resolve from here, not the CWD.
REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NEXUS_", env_file=".env", extra="ignore")

    env: Literal["dev", "paper", "prod"] = "dev"
    database_url: str = "postgresql+psycopg://nexus:nexus@127.0.0.1:5432/nexus"
    redis_url: str = "redis://localhost:6379/0"
    secret_key: SecretStr = Field(..., description="≥32 chars; signs sessions and derives encryption keys")
    session_ttl_minutes: int = Field(720, ge=5, le=24 * 60)
    cookie_secure: bool = False
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:8088"]
    calendar_dir: Path = REPO_ROOT / "config" / "calendar"
    log_level: str = "INFO"
    log_json: bool = True
    worker_heartbeat_seconds: int = Field(30, ge=5)
    # Phase 14: backups and monitoring
    backups_dir: Path = REPO_ROOT / "backups"
    backup_max_age_hours: int = 36
    restore_drill_max_age_days: int = 35
    metrics_token: SecretStr = SecretStr("")  # /api/metrics answers 404 until this is set
    watchdog_down_checks: int = Field(2, ge=1)  # consecutive "down" checks before a Telegram alert
    login_max_failures: int = 5
    login_lockout_minutes: int = 15
    # Phase 7: Telegram alerts (your own bot; notify-only plus /kill and /status from this chat id)
    telegram_bot_token: SecretStr = SecretStr("")
    telegram_chat_id: str = ""
    # Paper account starting capital (decision D3)
    paper_capital: float = 200_000.0
    # Exits are marketable limit orders (no market orders, compliance item 6): limit = reference price −/+ this band;
    # an unfilled stop/scheduled exit is re-priced from the latest bar up to exit_max_reprices times, then alerts.
    exit_limit_band_pct: float = Field(2.0, gt=0, le=10)
    exit_max_reprices: int = Field(3, ge=0, le=10)
    # Phase 15 (assisted live): approval window, reconciliation freshness, paper evidence for PAPER_VALIDATED
    approval_ttl_minutes: int = Field(5, ge=1, le=375)
    live_reconcile_max_age_minutes: int = Field(15, ge=5, le=120)
    paper_gate_min_days: int = Field(60, ge=1)
    paper_gate_min_trades: int = Field(50, ge=1)
    # Phase 16 (AUTO, your decisions 2026-12-01): track record before AUTO mode, reconciliation window, review age
    auto_gate_min_days: int = Field(60, ge=1)
    auto_gate_min_trades: int = Field(30, ge=1)
    auto_recon_clean_days: int = Field(28, ge=1)  # ≈ 20 trading days
    compliance_review_max_age_days: int = Field(30, ge=1)
    # Optional dedicated key for signing RiskDecisions (falls back to a key derived from secret_key)
    risk_signing_key: SecretStr = SecretStr("")

    # Zerodha Kite Connect (Phase 2). Leave empty until you have a paid Kite Connect app.
    kite_api_key: str = ""
    kite_api_secret: SecretStr = SecretStr("")
    # Dashboard address. The Kite redirect URL in the developer console must be <public_base_url>/api/kite/callback
    public_base_url: str = "http://localhost:8088"
    # Live feed universe: index whose constituents are streamed, plus these index symbols
    stream_index: str = "NIFTY 500"
    stream_extra_symbols: list[str] = ["NIFTY 50", "NIFTY BANK", "NIFTY 500", "INDIA VIX"]
    # Post-market backfill targets (decision D3): daily bars for stream_index, intraday bars for this index
    backfill_daily_years: float = 5
    backfill_intraday_index: str = "NIFTY 100"
    backfill_intraday_interval: str = "15minute"
    backfill_intraday_years: float = 2

    # Phase 3
    fred_api_key: SecretStr = SecretStr("")
    fred_series_file: Path = REPO_ROOT / "config" / "macro" / "fred_series.yaml"
    charges_dir: Path = REPO_ROOT / "config" / "charges"
    # Are Kite historical candles already adjusted for splits/bonuses? "unknown" blocks adjusted reads (no guessing).
    kite_candles_adjusted: Literal["unknown", "yes", "no"] = "unknown"
    # Front-month futures tracked as macro inputs: (exchange, underlying name in Kite's instrument master)
    macro_contracts: list[tuple[str, str]] = [
        ("CDS", "USDINR"), ("MCX", "CRUDEOIL"), ("MCX", "NATURALGAS"), ("MCX", "GOLD"), ("MCX", "SILVER"),
        ("MCX", "COPPER"), ("MCX", "ALUMINIUM"), ("MCX", "ZINC"),
    ]

    # Phase 4: NSE sectoral/thematic indices tracked for relative strength (Kite tradingsymbols; unresolved names are
    # reported, not guessed).
    sector_indices: list[str] = [
        "NIFTY BANK", "NIFTY IT", "NIFTY AUTO", "NIFTY PHARMA", "NIFTY FMCG", "NIFTY METAL", "NIFTY REALTY",
        "NIFTY ENERGY", "NIFTY MEDIA", "NIFTY PSU BANK", "NIFTY PVT BANK", "NIFTY FIN SERVICE", "NIFTY INFRA",
        "NIFTY CONSUMPTION", "NIFTY COMMODITIES", "NIFTY PSE", "NIFTY MNC", "NIFTY MIDCAP 100", "NIFTY SMLCAP 100",
    ]

    # Phase 10: Claude (news classification). Empty key = AI enrichment off; the deterministic pipeline still runs.
    anthropic_api_key: SecretStr = SecretStr("")
    llm_classifier_model: str = "claude-haiku-5-5"   # AGENTS.md routing "H" (volume work), approved in Phase 0
    llm_daily_cap_inr: float = 70.0                  # decision D5: hard daily cap
    llm_soft_cap_pct: float = 80.0                   # above this only critical agents run
    llm_agent_caps_inr: dict[str, float] = {"news_classifier": 40.0, "exposure_extractor": 20.0,
                                            "research_analyst": 25.0, "devils_advocate": 8.0,
                                            "market_narrative": 6.0}
    llm_reasoning_model: str = "claude-sonnet-5-5"   # AGENTS.md routing "S" (research, red team, narratives)
    research_run_budget_inr: float = 25.0            # per research run, on top of the daily caps
    research_shortlist_size: int = 10
    usd_inr: float = 88.0                            # cost accounting rate (COSTS.md)
    # USD per million tokens: (input, output, cache read). First-party Claude API prices, cached 2026-11-03.
    llm_prices_usd_per_mtok: dict[str, tuple[float, float, float]] = {
        "claude-haiku-5-5": (0.10, 0.50, 0.01), "claude-sonnet-5-5": (2.0, 10.0, 0.10),
        "claude-opus-5-5": (4.0, 20.0, 0.20),
    }
    news_fetch_enabled: bool = True

    @property
    def llm_configured(self) -> bool:
        return bool(self.anthropic_api_key.get_secret_value())

    @property
    def fred_configured(self) -> bool:
        return bool(self.fred_api_key.get_secret_value())

    @property
    def kite_configured(self) -> bool:
        return bool(self.kite_api_key and self.kite_api_secret.get_secret_value())

    @field_validator("secret_key")
    @classmethod
    def _long_enough(cls, v: SecretStr) -> SecretStr:
        if len(v.get_secret_value()) < 32:
            raise ValueError("NEXUS_SECRET_KEY must be at least 32 characters")
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()  # secret_key comes from the environment
