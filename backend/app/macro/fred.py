"""FRED connector (https://fred.stlouisfed.org/docs/api/fred/, terms checked 2026-11-26).

Terms that shape this code: a free API key is required; personal, non-commercial use only; **no scraping**;
**no use of FRED data to train ML/LLM models**; attribution required ("This product uses the FRED® API but is not
endorsed or certified by the Federal Reserve Bank of St. Louis."). NEXUS uses the API only, for personal analytics.

Point-in-time stamping (``published_at``):
* ``obs_lag``  (market series: yields, FX, prices): value is known after that day's close; published =
  observation date + ``lag_days`` at 14:00 UTC (conservative vs FRED's next-morning posting).
* ``vintage``  (macro releases that get revised, e.g. CPI): every vintage is stored with FRED/ALFRED's
  ``realtime_start``; published = that date at 14:00 UTC. As-of queries pick the latest vintage known at the time.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Literal

import httpx
import yaml
from pydantic import BaseModel, Field

from app.core.ratelimit import TokenBucket

BASE = "https://api.stlouisfed.org/fred"
ATTRIBUTION = (
    "This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis."
)
PUBLISH_TIME_UTC = time(14, 0)
logging.getLogger("httpx").setLevel(logging.WARNING)  # httpx logs full URLs at INFO, which include the API key


class SeriesConfig(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_]+$")
    category: str
    pit_method: Literal["obs_lag", "vintage"]
    lag_days: int = Field(1, ge=0, le=120)
    start: date = date(2010, 1, 1)


class FredError(Exception):
    pass


def load_series_config(path: Path) -> list[SeriesConfig]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [SeriesConfig.model_validate(s) for s in raw.get("series", [])]


def parse_value(v: str) -> float | None:
    return None if v.strip() in (".", "") else float(v)


def published_at_for(obs_date: date, vintage_start: date, method: str, lag_days: int) -> datetime:
    if method == "vintage":
        return datetime.combine(vintage_start, PUBLISH_TIME_UTC, UTC)
    return datetime.combine(obs_date + timedelta(days=lag_days), PUBLISH_TIME_UTC, UTC)


@dataclass(frozen=True)
class Obs:
    obs_date: date
    vintage_start: date
    value: float | None
    published_at: datetime


class FredClient:
    def __init__(self, api_key: str, http: httpx.Client | None = None, rate_per_sec: float = 2.0) -> None:
        if not api_key:
            raise FredError("FRED API key not configured")
        self._key = api_key
        self._http = http or httpx.Client(timeout=20)
        self._bucket = TokenBucket(rate_per_sec)

    def _get(self, path: str, **params: Any) -> dict[str, Any]:
        self._bucket.acquire()
        try:
            r = self._http.get(f"{BASE}/{path}", params={**params, "api_key": self._key, "file_type": "json"})
        except httpx.HTTPError as exc:
            raise FredError(f"{path}: network error {type(exc).__name__}") from None
        if r.status_code != 200:
            msg = r.text[:300].replace(self._key, "***")
            raise FredError(f"{path}: HTTP {r.status_code} {msg}")
        data: dict[str, Any] = r.json()
        return data

    def series_info(self, series_id: str) -> dict[str, Any]:
        seriess = self._get("series", series_id=series_id).get("seriess") or []
        if not seriess:
            raise FredError(f"series {series_id} not found")
        info: dict[str, Any] = seriess[0]
        return info

    def observations(self, cfg: SeriesConfig, start: date) -> list[Obs]:
        params: dict[str, Any] = {"series_id": cfg.id, "observation_start": start.isoformat()}
        if cfg.pit_method == "vintage":
            params.update(realtime_start="1776-07-04", realtime_end="9999-12-31")
        rows = self._get("series/observations", **params).get("observations") or []
        out = []
        for row in rows:
            d = date.fromisoformat(row["date"])
            vs = date.fromisoformat(row["realtime_start"]) if cfg.pit_method == "vintage" else d
            out.append(Obs(d, vs, parse_value(row["value"]), published_at_for(d, vs, cfg.pit_method, cfg.lag_days)))
        return out
