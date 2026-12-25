"""Request spacing, shared by the whole process.

Every client asks the same per-host :class:`Throttle` for a slot, so opening several
repositories or mixing sync and async calls does not multiply the load on a server.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

__all__ = ["Throttle", "throttle_for"]


class Throttle:
    """Hands out evenly spaced start times. There is no burst allowance."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._next_at = 0.0
        self._lock = threading.Lock()

    def reserve(self, interval: float) -> float:
        """Claim the next slot and return how many seconds to wait for it."""
        with self._lock:
            now = self._clock()
            start = max(now, self._next_at)
            self._next_at = start + interval
            return start - now

    def pause(self, seconds: float) -> None:
        """Hold back every later slot, for example after ``Retry-After``."""
        with self._lock:
            self._next_at = max(self._next_at, self._clock() + seconds)


_throttles: dict[str, Throttle] = {}
_registry_lock = threading.Lock()


def throttle_for(host: str) -> Throttle:
    """Return the process-wide throttle for *host*."""
    with _registry_lock:
        return _throttles.setdefault(host, Throttle())
