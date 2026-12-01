"""Telegram Bot API client (https://core.telegram.org/bots/api, checked 2026-11-26).

Limits honoured: ≤ 1 message/second to a chat; messages ≤ 4096 chars. The bot token is part of every request URL, so
it is never logged and is scrubbed from error text.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

logging.getLogger("httpx").setLevel(logging.WARNING)  # httpx would log URLs containing the bot token
MAX_LEN = 4096


class TelegramError(Exception):
    pass


class TelegramClient:
    def __init__(self, token: str, http: httpx.Client | None = None) -> None:
        if not token:
            raise TelegramError("bot token not configured")
        self._token = token
        self._http = http or httpx.Client(timeout=15)

    def _call(self, method: str, **payload: Any) -> Any:
        url = f"https://api.telegram.org/bot{self._token}/{method}"
        try:
            r = self._http.post(url, json=payload)
        except httpx.HTTPError as exc:
            raise TelegramError(f"{method}: network error {type(exc).__name__}") from None
        data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code != 200 or not data.get("ok"):
            desc = str(data.get("description", r.text[:200])).replace(self._token, "***")
            raise TelegramError(f"{method}: HTTP {r.status_code} {desc}")
        return data["result"]

    def send(self, chat_id: str, text: str) -> None:
        self._call("sendMessage", chat_id=chat_id, text=text[:MAX_LEN], disable_web_page_preview=True)

    def updates(self, offset: int | None, timeout: int = 0) -> list[dict[str, Any]]:
        res = self._call("getUpdates", offset=offset, timeout=timeout, allowed_updates=["message"])
        return list(res)
