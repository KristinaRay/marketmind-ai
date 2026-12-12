"""Throttled live LLM stream snapshots for the desk."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

PublishFn = Callable[[dict[str, Any]], Awaitable[None]]


class AgentStreamEmitter:
    """Accumulates thinking text and publishes throttled snapshots to the run event log."""

    def __init__(
        self,
        publish: PublishFn,
        *,
        interval_s: float = 0.28,
        max_chars: int = 12_000,
    ) -> None:
        self._publish = publish
        self._interval_s = interval_s
        self._max_chars = max_chars
        self._thinking = ""
        self._last_flush = 0.0
        self._lock = asyncio.Lock()

    async def status(self, text: str) -> None:
        line = " ".join(str(text or "").split())
        if not line:
            return
        await self._publish({"channel": "status", "text": line, "done": False})

    async def thinking_delta(self, delta: str) -> None:
        piece = str(delta or "")
        if not piece:
            return
        async with self._lock:
            self._thinking += piece
            if len(self._thinking) > self._max_chars:
                self._thinking = self._thinking[-self._max_chars :]
            now = time.monotonic()
            if now - self._last_flush < self._interval_s:
                return
            self._last_flush = now
            await self._publish(
                {
                    "channel": "thinking",
                    "text": self._thinking,
                    "done": False,
                }
            )

    async def flush(self, *, done: bool = False) -> None:
        async with self._lock:
            self._last_flush = time.monotonic()
            if self._thinking or done:
                await self._publish(
                    {
                        "channel": "thinking",
                        "text": self._thinking,
                        "done": done,
                    }
                )
            if done:
                self._thinking = ""
