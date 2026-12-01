from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

os.environ.setdefault("NEXUS_SECRET_KEY", "test-secret-key-test-secret-key-0123456789")
os.environ.setdefault("NEXUS_LOG_JSON", "false")

from app.core.clock import SystemClock, set_clock


@pytest.fixture(autouse=True)
def _reset_clock() -> Iterator[None]:
    yield
    set_clock(SystemClock())
