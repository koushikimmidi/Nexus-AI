"""Read-only gateway over the official ``kiteconnect`` SDK.

* Per-endpoint token buckets set below Kite's published limits (quote 1/s, historical 3/s, others 10/s —
  https://kite.trade/docs/connect/v3/exceptions/, checked 2026-11-26).
* Retries with exponential backoff **only** for these read calls, and only for network/429/5xx-type failures.
* ``TokenException`` → ``KiteSessionExpired`` immediately (no retry): the daily token is gone, the user must log in.
* There are deliberately **no order methods** here: order/GTT writes live only in ``app.brokers.kite.orders``
  (Phase 15), which never retries a write. A test enforces both.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from typing import Any, TypeVar

from kiteconnect import KiteConnect
from kiteconnect import exceptions as kex

from app.core.clock import IST
from app.core.logging import get_logger
from app.core.ratelimit import TokenBucket

log = get_logger(__name__)
T = TypeVar("T")

# Safety margin below the published limits.
RATES = {"quote": 0.9, "historical": 2.5, "other": 8.0}


class KiteError(Exception):
    pass


class KiteSessionExpired(KiteError):
    pass


class KiteIntervalTooLong(KiteError):
    """The requested date range exceeds Kite's maximum for that candle interval."""


class KiteUnavailable(KiteError):
    pass


class KiteGateway:
    def __init__(
        self,
        api_key: str,
        access_token: str | None,
        client: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 3,
    ) -> None:
        self._kite = client if client is not None else KiteConnect(api_key=api_key, timeout=15)
        if access_token:
            self._kite.set_access_token(access_token)
        self._sleep = sleep
        self._max_retries = max_retries
        self._buckets = {k: TokenBucket(v, sleep=sleep) for k, v in RATES.items()}

    def _call(self, bucket: str, name: str, fn: Callable[[], T]) -> T:
        attempt = 0
        while True:
            self._buckets[bucket].acquire()
            try:
                return fn()
            except kex.TokenException as exc:
                raise KiteSessionExpired(str(exc)) from exc
            except kex.InputException as exc:
                msg = str(exc).lower()
                if "interval" in msg and ("exceed" in msg or "max" in msg or "limit" in msg):
                    raise KiteIntervalTooLong(str(exc)) from exc
                raise KiteError(f"{name}: {exc}") from exc
            except (kex.NetworkException, kex.GeneralException, kex.DataException) as exc:
                attempt += 1
                if attempt > self._max_retries:
                    raise KiteUnavailable(f"{name}: {exc}") from exc
                delay = 0.5 * 2 ** (attempt - 1)
                log.warning("kite.retry", call=name, attempt=attempt, delay=delay, error=type(exc).__name__)
                self._sleep(delay)
            except kex.PermissionException as exc:
                raise KiteError(f"{name}: permission denied ({exc}); check your Kite Connect plan") from exc

    # ---- account
    def generate_session(self, request_token: str, api_secret: str) -> dict[str, Any]:
        return self._call("other", "generate_session", lambda: self._kite.generate_session(request_token, api_secret))

    def profile(self) -> dict[str, Any]:
        return self._call("other", "profile", self._kite.profile)

    def margins(self) -> dict[str, Any]:
        return self._call("other", "margins", self._kite.margins)

    def holdings(self) -> list[dict[str, Any]]:
        return self._call("other", "holdings", self._kite.holdings)

    def positions(self) -> dict[str, Any]:
        return self._call("other", "positions", self._kite.positions)

    # ---- market data
    def ltp(self, instruments: list[str]) -> dict[str, Any]:
        """Last traded prices, e.g. ``["NSE:INFY"]`` → ``{"NSE:INFY": {"last_price": …}}`` (quote bucket, 1/s)."""
        return self._call("quote", "ltp", lambda: self._kite.ltp(instruments))

    def quote(self, instruments: list[str]) -> dict[str, Any]:
        """Full quotes incl. market depth and circuit limits (quote bucket, 1/s)."""
        return self._call("quote", "quote", lambda: self._kite.quote(instruments))

    def instruments(self, exchange: str) -> list[dict[str, Any]]:
        return self._call("other", f"instruments:{exchange}", lambda: self._kite.instruments(exchange))

    def historical(
        self, instrument_token: int, start: datetime, end: datetime, interval: str, oi: bool = False
    ) -> list[dict[str, Any]]:
        # Kite interprets naive datetimes as IST.
        s = start.astimezone(IST).replace(tzinfo=None)
        e = end.astimezone(IST).replace(tzinfo=None)
        return self._call(
            "historical",
            f"historical:{instrument_token}:{interval}",
            lambda: self._kite.historical_data(instrument_token, s, e, interval, continuous=False, oi=oi),
        )
