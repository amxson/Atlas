"""A small per-address request limit for the hosted version."""

from __future__ import annotations

from collections import OrderedDict, deque
import time
from typing import Callable

from starlette.requests import Request


class RateLimiter:
    """Allow `limit` events per key in a sliding window. Counts live in this process only."""

    def __init__(
        self,
        limit: int,
        window_seconds: float,
        max_keys: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.limit = limit
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._clock = clock
        self._events: OrderedDict[str, deque[float]] = OrderedDict()

    def allow(self, key: str) -> bool:
        now = self._clock()
        events = self._events.setdefault(key, deque())
        self._events.move_to_end(key)
        while len(self._events) > self.max_keys:
            self._events.popitem(last=False)
        while events and events[0] <= now - self.window_seconds:
            events.popleft()
        if len(events) >= self.limit:
            return False
        events.append(now)
        return True


def client_address(request: Request) -> str:
    """The visitor's address. The hosting proxy sets `x-real-ip` and overwrites forgeries."""
    forwarded = request.headers.get("x-real-ip")
    if forwarded:
        return forwarded
    return request.client.host if request.client else "unknown"
