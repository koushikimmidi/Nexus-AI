"""Live market-data service (its own container: ``python -m app.market_data.stream``).

Kite WebSocket (official ``KiteTicker``, FULL mode for exchange timestamps) → raw ticks (7-day retention) +
1-minute bars (source ``kite_ws``) → ``candle_closed`` events. On reconnect, the disconnected window is published as a
``ws_gap`` event and the worker backfills it from Kite's historical API (those bars replace live-built ones).

Runs fine without a Kite session: it waits, reporting ``waiting_for_login`` in its heartbeat.
"""

from __future__ import annotations

import json
import signal
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

from kiteconnect import KiteTicker
from redis import Redis
from sqlalchemy.dialects.postgresql import insert

from app.brokers.kite.session import TOKEN_PURPOSE, active_session
from app.core.bus import EventBus
from app.core.clock import get_clock, to_ist
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.core.security import decrypt
from app.db.models import ticks
from app.db.session import new_session
from app.market_data import candles as cdl
from app.market_data.bars import MinuteBarBuilder
from app.market_data.universe import index_tokens, members_on

log = get_logger("marketdata")
HEARTBEAT_KEY = "nexus:heartbeat:marketdata"  # read by app.api.system.check_feed


@dataclass
class FeedState:
    # starting | waiting_for_login | no_universe | connecting | connected | reconnecting | down
    status: str = "starting"
    subscribed: int = 0
    connected_at: str | None = None
    last_tick_at: str | None = None
    disconnected_since: str | None = None
    reconnects: int = 0
    ticks_received: int = 0
    bars_written: int = 0
    detail: str = ""
    updated_at: str = field(default_factory=lambda: get_clock().now().isoformat())


def tick_time(tick: dict[str, Any], received: datetime) -> datetime:
    """Exchange timestamp if present. The SDK decodes epoch seconds with the *local* zone, which we pin to UTC."""
    ts = tick.get("exchange_timestamp") or tick.get("last_trade_time")
    if isinstance(ts, datetime):
        return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)
    return received


class Feed:
    def __init__(self, redis: Redis) -> None:
        self.settings = get_settings()
        self.r = redis
        self.bus = EventBus(redis, producer="marketdata")
        self.state = FeedState()
        self.builder = MinuteBarBuilder()
        self._tick_buf: list[dict[str, Any]] = []
        self._bar_buf: list[tuple[int, cdl.Candle]] = []
        self._buf_lock = threading.Lock()
        self._seq = 0
        self._stop = threading.Event()
        self.ticker: KiteTicker | None = None
        self.tokens: list[int] = []

    # ---------------- heartbeat
    def beat(self) -> None:
        self.state.updated_at = get_clock().now().isoformat()
        self.r.set(HEARTBEAT_KEY, json.dumps(asdict(self.state)), ex=180)

    # ---------------- callbacks (run on the KiteTicker thread)
    def on_ticks(self, _ws: Any, tks: list[dict[str, Any]]) -> None:
        now = get_clock().now()
        closed = []
        rows = []
        for t in tks:
            token = int(t["instrument_token"])
            ltp = float(t.get("last_price") or 0)
            ts = tick_time(t, now)
            vol = t.get("volume_traded")
            closed += self.builder.on_tick(token, ts, ltp, int(vol) if vol is not None else None)
            self._seq = (self._seq + 1) % 2_000_000_000
            depth = t.get("depth")
            rows.append({"instrument_token": token, "ts": ts, "seq": self._seq, "ltp": ltp,
                         "volume": int(vol) if vol is not None else None, "oi": t.get("oi"),
                         "depth": json.loads(json.dumps(depth, default=str)) if depth else None, "received_at": now})
        with self._buf_lock:
            self._tick_buf.extend(rows)
            self._bar_buf.extend(closed)
        self.state.ticks_received += len(tks)
        self.state.last_tick_at = now.isoformat()

    def on_connect(self, ws: Any, _resp: Any) -> None:
        now = get_clock().now()
        ws.subscribe(self.tokens)
        ws.set_mode(ws.MODE_FULL, self.tokens)
        if self.state.disconnected_since:
            self.bus.publish("system", "ws_gap", {"from": self.state.disconnected_since, "to": now.isoformat(),
                                                  "tokens": len(self.tokens)})
            log.warning("feed.gap", since=self.state.disconnected_since, until=now.isoformat())
        self.state.status, self.state.connected_at, self.state.disconnected_since = "connected", now.isoformat(), None
        self.state.subscribed = len(self.tokens)
        log.info("feed.connected", subscribed=len(self.tokens))

    def on_close(self, _ws: Any, code: Any, reason: Any) -> None:
        if self.state.disconnected_since is None:
            self.state.disconnected_since = get_clock().now().isoformat()
        self.state.status = "reconnecting"
        self.state.detail = f"closed: {code} {reason}"
        log.warning("feed.closed", code=code, reason=str(reason))

    def on_error(self, _ws: Any, code: Any, reason: Any) -> None:
        self.state.detail = f"error: {code} {reason}"
        log.warning("feed.error", code=code, reason=str(reason))

    def on_reconnect(self, _ws: Any, attempts: int) -> None:
        self.state.reconnects += 1
        self.state.status = "reconnecting"
        log.info("feed.reconnecting", attempt=attempts)

    def on_noreconnect(self, _ws: Any) -> None:
        self.state.status, self.state.detail = "down", "gave up reconnecting (token expired or network down)"
        log.error("feed.noreconnect")
        self._stop.set()

    # ---------------- persistence (main thread)
    def _write_bars(self, closed: list[tuple[int, cdl.Candle]]) -> None:
        with new_session() as db:
            for token, c in closed:
                if cdl.validate(c) is None:
                    cdl.upsert(db, token, "minute", [c], source="kite_ws")
            db.commit()
        for token, c in closed:
            self.bus.publish("candle_closed", "minute", {"instrument_token": token, "ts": c.ts.isoformat(),
                                                         "close": c.close, "volume": c.volume, "source": "kite_ws"})
        self.state.bars_written += len(closed)

    def flush(self) -> None:
        due = self.builder.flush_due(get_clock().now())
        with self._buf_lock:
            buf, self._tick_buf = self._tick_buf, []
            bars, self._bar_buf = self._bar_buf + due, []
        if bars:
            self._write_bars(bars)
        if buf:
            with new_session() as db:
                for i in range(0, len(buf), 1000):
                    db.execute(insert(ticks).values(buf[i : i + 1000]).on_conflict_do_nothing())
                db.commit()

    # ---------------- lifecycle
    def resolve_universe(self) -> list[int]:
        today = to_ist(get_clock().now()).date()
        with new_session() as db:
            members = [t for _, t in members_on(db, self.settings.stream_index, today)]
            extra = list(index_tokens(db, self.settings.stream_extra_symbols).values())
        tokens = sorted(set(members + extra))
        return tokens[:3000]  # one connection holds 3,000 instruments (Kite docs)

    def access_token(self) -> str | None:
        with new_session() as db:
            s = active_session(db)
            if s is None:
                return None
            return decrypt(self.settings.secret_key.get_secret_value(), s.access_token_enc, TOKEN_PURPOSE)

    def run(self) -> int:
        while not self._stop.is_set():
            if not self.settings.kite_configured:
                self.state.status, self.state.detail = "waiting_for_login", "Kite API key/secret not configured"
            else:
                token = self.access_token()
                if token is None:
                    self.state.status, self.state.detail = "waiting_for_login", "log in to Kite from Settings"
                else:
                    self.tokens = self.resolve_universe()
                    if not self.tokens:
                        self.state.status = "no_universe"
                        self.state.detail = f"import {self.settings.stream_index} constituents and sync instruments"
                    else:
                        return self._stream(token)
            self.beat()
            self._stop.wait(30)
        return 0

    def _stream(self, access_token: str) -> int:
        self.state.status = "connecting"
        kt = KiteTicker(self.settings.kite_api_key, access_token, reconnect=True, reconnect_max_tries=50,
                        reconnect_max_delay=60)
        kt.on_ticks, kt.on_connect, kt.on_close = self.on_ticks, self.on_connect, self.on_close
        kt.on_error, kt.on_reconnect, kt.on_noreconnect = self.on_error, self.on_reconnect, self.on_noreconnect
        self.ticker = kt
        kt.connect(threaded=True)
        while not self._stop.is_set():
            try:
                self.flush()
            except Exception:
                log.exception("feed.flush_failed")
            self.beat()
            self._stop.wait(1.0)
        self.flush()
        self.beat()
        return 1 if self.state.status == "down" else 0  # non-zero → docker restarts us

    def stop(self) -> None:
        self._stop.set()
        if self.ticker is not None:
            try:
                self.ticker.close()
            except Exception:
                log.warning("feed.close_failed")


def main() -> int:
    s = get_settings()
    configure_logging(s.log_level, s.log_json)
    if time.timezone != 0 or time.daylight:
        log.error("marketdata.tz_not_utc", hint="set TZ=UTC; KiteTicker decodes timestamps in the local zone")
        return 2
    feed = Feed(Redis.from_url(s.redis_url))

    def _sig(signum: int, _f: Any) -> None:
        log.info("marketdata.stopping", signal=signum)
        feed.stop()

    signal.signal(signal.SIGTERM, _sig)
    signal.signal(signal.SIGINT, _sig)
    log.info("marketdata.start")
    return feed.run()


if __name__ == "__main__":
    sys.exit(main())
