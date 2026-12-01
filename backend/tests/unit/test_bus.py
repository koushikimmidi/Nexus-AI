import fakeredis
import pytest

from app.core.bus import EventBus, EventEnvelope


@pytest.fixture
def bus() -> EventBus:
    return EventBus(fakeredis.FakeRedis(), producer="test")


def test_publish_and_consume_once(bus: EventBus) -> None:
    seen: list[EventEnvelope] = []
    eid = bus.publish("system", "ping", {"x": 1})
    assert bus.consume("system", "g1", "c1", seen.append, block_ms=10) == 1
    assert seen[0].event_id == eid and seen[0].payload == {"x": 1} and seen[0].producer == "test"
    assert bus.consume("system", "g1", "c1", seen.append, block_ms=10) == 0


def test_failed_handler_leaves_message_pending(bus: EventBus) -> None:
    bus.publish("alert", "a", {})

    def boom(_: EventEnvelope) -> None:
        raise RuntimeError("fail")

    assert bus.consume("alert", "g", "c", boom, block_ms=10) == 0
    assert bus._r.xpending(bus.key("alert"), "g")["pending"] == 1


def test_consumer_groups_are_independent(bus: EventBus) -> None:
    bus.publish("tick", "t", {})
    a: list[EventEnvelope] = []
    b: list[EventEnvelope] = []
    bus.consume("tick", "ga", "c", a.append, block_ms=10)
    bus.consume("tick", "gb", "c", b.append, block_ms=10)
    assert len(a) == len(b) == 1
