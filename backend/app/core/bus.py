"""Internal event bus on Redis Streams (ADR-0002).

Delivery is at-least-once: a message is acknowledged only after its handler succeeds, so a crash causes
redelivery. Handlers must therefore be idempotent; the bus additionally skips events whose ``event_id`` a consumer
group has already processed.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any, Literal, cast

from pydantic import BaseModel, Field
from redis import Redis
from redis.exceptions import ResponseError

from app.core.clock import get_clock
from app.core.logging import get_logger

log = get_logger(__name__)

Stream = Literal[
    "tick",
    "candle_closed",
    "news_ingested",
    "event_classified",
    "signal_proposed",
    "risk_decision",
    "order_update",
    "position_update",
    "alert",
    "system",
]

_PROCESSED_TTL_SECONDS = 7 * 24 * 3600


class EventEnvelope(BaseModel):
    event_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    stream: Stream
    type: str
    ts: datetime
    producer: str
    schema_version: int = 1
    payload: dict[str, Any]


Handler = Callable[[EventEnvelope], None]


class EventBus:
    def __init__(self, redis: Redis, producer: str, prefix: str = "nexus", maxlen: int = 100_000) -> None:
        self._r = redis
        self._producer = producer
        self._prefix = prefix
        self._maxlen = maxlen

    def key(self, stream: Stream) -> str:
        return f"{self._prefix}:stream:{stream}"

    def publish(self, stream: Stream, type_: str, payload: dict[str, Any]) -> str:
        env = EventEnvelope(
            stream=stream, type=type_, ts=get_clock().now(), producer=self._producer, payload=payload
        )
        self._r.xadd(self.key(stream), {"data": env.model_dump_json()}, maxlen=self._maxlen, approximate=True)
        return env.event_id

    def ensure_group(self, stream: Stream, group: str) -> None:
        try:
            self._r.xgroup_create(self.key(stream), group, id="0", mkstream=True)
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    def consume(
        self, stream: Stream, group: str, consumer: str, handler: Handler, count: int = 10, block_ms: int = 1000
    ) -> int:
        """Read and handle up to ``count`` new messages. Returns the number handled successfully."""
        self.ensure_group(stream, group)
        resp = cast(
            list[tuple[bytes, list[tuple[bytes, dict[bytes, bytes]]]]] | None,
            self._r.xreadgroup(group, consumer, {self.key(stream): ">"}, count=count, block=block_ms),
        )
        handled = 0
        for _key, messages in resp or []:
            for msg_id, fields in messages:
                raw = fields[b"data"]
                env = EventEnvelope.model_validate_json(raw)
                done_key = f"{self._prefix}:processed:{group}:{env.event_id}"
                if self._r.exists(done_key):
                    self._r.xack(self.key(stream), group, msg_id)
                    continue
                try:
                    handler(env)
                except Exception:
                    log.exception("bus.handler_failed", stream=stream, group=group, event_id=env.event_id)
                    continue  # left pending → redelivered / inspected later
                self._r.set(done_key, "1", ex=_PROCESSED_TTL_SECONDS)
                self._r.xack(self.key(stream), group, msg_id)
                handled += 1
        return handled

    def length(self, stream: Stream) -> int:
        return int(self._r.xlen(self.key(stream)))
