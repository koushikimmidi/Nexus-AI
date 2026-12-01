"""Kite order and GTT calls (Phase 15). The ONLY module that may call Kite's write endpoints (a test enforces it).

Rules (spec §28, docs/COMPLIANCE_CHECKLIST.md item 6):
* Writes are never retried. A definite broker refusal raises ``KiteOrderRejected``; anything ambiguous (network error,
  timeout, 5xx) raises ``KiteOrderUncertain`` and the caller must resolve it by querying the order book by tag —
  never by resubmitting.
* Only LIMIT and SL (stop-limit) orders, delivery (CNC), regular variety, DAY validity, on NSE. Market and SL-M orders
  are refused here too (defence in depth behind Risk Engine rule M06).
* GTT legs are LIMIT orders (the only order type Kite documents for GTT legs).
* Reads go through ``KiteGateway._call`` (token bucket + retry for safe reads).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

import requests
from kiteconnect import exceptions as kex

from app.brokers.kite.gateway import KiteError, KiteGateway, KiteSessionExpired
from app.core.logging import get_logger

log = get_logger(__name__)
T = TypeVar("T")
ALLOWED_ORDER_TYPES = ("LIMIT", "SL")


class KiteOrderRejected(KiteError):
    """Zerodha definitely refused the request (nothing was placed/changed)."""


class KiteOrderUncertain(KiteError):
    """The outcome is unknown. Query by tag/order id; never resubmit blindly."""


class KiteOrders:
    def __init__(self, gw: KiteGateway, exchange: str = "NSE") -> None:
        self._gw = gw
        self._kite = gw._kite
        self.exchange = exchange

    def _write(self, name: str, fn: Callable[[], T]) -> T:
        self._gw._buckets["other"].acquire()
        try:
            return fn()
        except kex.TokenException as exc:
            raise KiteSessionExpired(str(exc)) from exc
        except (kex.InputException, kex.OrderException, kex.PermissionException) as exc:
            log.warning("kite.write_rejected", call=name, error=type(exc).__name__)
            raise KiteOrderRejected(f"{name}: {exc}") from exc
        except (kex.NetworkException, kex.GeneralException, kex.DataException, requests.RequestException) as exc:
            log.error("kite.write_uncertain", call=name, error=type(exc).__name__)
            raise KiteOrderUncertain(f"{name}: {exc}") from exc

    def _read(self, name: str, fn: Callable[[], T]) -> T:
        return self._gw._call("other", name, fn)

    # ---- orders
    def place(self, *, symbol: str, side: str, qty: int, order_type: str, price: float,
              trigger_price: float | None, tag: str) -> str:
        if order_type not in ALLOWED_ORDER_TYPES:
            raise ValueError(f"order type {order_type} is not allowed (no market orders; LIMIT/SL only)")
        if order_type == "SL" and trigger_price is None:
            raise ValueError("SL orders need a trigger price")
        if side not in ("BUY", "SELL") or qty <= 0 or price <= 0:
            raise ValueError("invalid side/quantity/price")
        return str(self._write("place_order", lambda: self._kite.place_order(
            variety="regular", exchange=self.exchange, tradingsymbol=symbol, transaction_type=side, quantity=qty,
            product="CNC", order_type=order_type, price=price, trigger_price=trigger_price, validity="DAY", tag=tag)))

    def cancel(self, order_id: str) -> None:
        self._write("cancel_order", lambda: self._kite.cancel_order(variety="regular", order_id=order_id))

    def orders(self) -> list[dict[str, Any]]:
        return list(self._read("orders", self._kite.orders))

    def order_trades(self, order_id: str) -> list[dict[str, Any]]:
        return list(self._read("order_trades", lambda: self._kite.order_trades(order_id)))

    # ---- GTT (broker-side protection for CNC holdings)
    @staticmethod
    def _legs(qty: int, prices: list[float]) -> list[dict[str, Any]]:
        return [{"transaction_type": "SELL", "quantity": qty, "order_type": "LIMIT", "product": "CNC", "price": p}
                for p in prices]

    def place_gtt(self, *, symbol: str, qty: int, last_price: float, stop_trigger: float, stop_limit: float,
                  target_trigger: float | None, target_limit: float | None) -> int:
        """Two-leg OCO (stop, target) or single-leg stop. Trigger values go lowest first (Kite GTT docs)."""
        kind, triggers, prices = self._shape(stop_trigger, stop_limit, target_trigger, target_limit)
        res = self._write("place_gtt", lambda: self._kite.place_gtt(
            trigger_type=kind, tradingsymbol=symbol, exchange=self.exchange, trigger_values=triggers,
            last_price=last_price, orders=self._legs(qty, prices)))
        return int(res["trigger_id"])

    def modify_gtt(self, trigger_id: int, *, symbol: str, qty: int, last_price: float, stop_trigger: float,
                   stop_limit: float, target_trigger: float | None, target_limit: float | None) -> None:
        kind, triggers, prices = self._shape(stop_trigger, stop_limit, target_trigger, target_limit)
        self._write("modify_gtt", lambda: self._kite.modify_gtt(
            trigger_id=trigger_id, trigger_type=kind, tradingsymbol=symbol, exchange=self.exchange,
            trigger_values=triggers, last_price=last_price, orders=self._legs(qty, prices)))

    def delete_gtt(self, trigger_id: int) -> None:
        self._write("delete_gtt", lambda: self._kite.delete_gtt(trigger_id))

    def gtt(self, trigger_id: int) -> dict[str, Any]:
        return dict(self._read("get_gtt", lambda: self._kite.get_gtt(trigger_id)))

    def gtts(self) -> list[dict[str, Any]]:
        return list(self._read("get_gtts", self._kite.get_gtts))

    @staticmethod
    def _shape(stop_trigger: float, stop_limit: float, target_trigger: float | None,
               target_limit: float | None) -> tuple[str, list[float], list[float]]:
        if not stop_limit <= stop_trigger:
            raise ValueError("a sell stop's limit must be at or below its trigger")
        if target_trigger is None or target_limit is None:
            return "single", [stop_trigger], [stop_limit]
        if not target_trigger > stop_trigger:
            raise ValueError("target trigger must be above the stop trigger")
        return "two-leg", [stop_trigger, target_trigger], [stop_limit, target_limit]
