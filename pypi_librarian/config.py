"""Settings that decide how politely this library talks to servers.

The defaults follow https://docs.pypi.org/api/: identify yourself, reuse cached
responses, and make requests serially instead of in bursts.
"""

from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from pypi_librarian._version import __version__

__all__ = [
    "DEFAULT_RATE",
    "DEFAULT_WORKERS",
    "MAX_PUBLIC_WORKERS",
    "HttpConfig",
    "clamp_workers",
    "default_cache_dir",
]

logger = logging.getLogger(__name__)

DEFAULT_RATE = 1.0
"""Requests per second, per host."""

DEFAULT_WORKERS = 1
"""Concurrent requests. PyPI asks for serial requests where possible."""

MAX_PUBLIC_WORKERS = 4
"""Most concurrent requests allowed against a public host, whatever is asked for."""

PROJECT_URL = "https://github.com/matthewdeanmartin/pypi_librarian"

# Shortest gap, in seconds, between requests to shared public services. A faster
# configured rate is slowed to this. Private mirrors are not listed, so the
# configured rate applies to them unchanged.
_MIN_INTERVALS = {
    "pypi.org": 0.2,
    "test.pypi.org": 0.2,
    "files.pythonhosted.org": 0.2,
    "test-files.pythonhosted.org": 0.2,
    "packages.ecosyste.ms": 1.0,
    "pypistats.org": 1.0,
    "play.clickhouse.com": 1.2,  # its quota is 3000 queries an hour
    "api.github.com": 0.2,
}


def default_cache_dir() -> Path:
    """Return the per-user cache directory (``PYPI_LIBRARIAN_CACHE_DIR`` wins)."""
    override = os.environ.get("PYPI_LIBRARIAN_CACHE_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
        return root / "pypi-librarian" / "cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "pypi-librarian"
    base = os.environ.get("XDG_CACHE_HOME")
    return (Path(base) if base else Path.home() / ".cache") / "pypi-librarian"


@dataclass(frozen=True)
class HttpConfig:
    """HTTP behaviour shared by every request.

    Args:
        contact: Email or URL added to the ``User-Agent`` so an operator can reach
            you. Read from ``PYPI_LIBRARIAN_CONTACT`` when omitted. Nothing personal
            is sent unless you set it.
        rate: Requests per second to each host. Public services have a ceiling that
            this cannot exceed.
        use_cache: Keep responses on disk and revalidate them with ``ETag``.
        cache_dir: Where to keep them.
        max_retries: Extra attempts after a 429, a 5xx or a dropped connection.
        max_wait: Longest ``Retry-After``, in seconds, to sit through. A longer one
            raises :class:`~pypi_librarian.errors.RateLimitedError`.
        timeout: Seconds before an unresponsive request fails.
    """

    contact: str | None = field(
        default_factory=lambda: os.environ.get("PYPI_LIBRARIAN_CONTACT") or None
    )
    rate: float = DEFAULT_RATE
    use_cache: bool = True
    cache_dir: Path = field(default_factory=default_cache_dir)
    max_retries: int = 3
    max_wait: float = 120.0
    timeout: float = 60.0

    def __post_init__(self) -> None:
        if not self.rate > 0:
            raise ValueError("rate must be greater than 0; there is no unlimited mode")
        if self.contact and not self.contact.isprintable():
            raise ValueError("contact must be a single printable line")

    @property
    def user_agent(self) -> str:
        """The ``User-Agent`` header sent with every request."""
        contact = ""
        if self.contact:
            is_email = "@" in self.contact and "/" not in self.contact
            prefixed = self.contact.startswith("mailto:") or not is_email
            contact = f"; {self.contact if prefixed else 'mailto:' + self.contact}"
        return f"pypi-librarian/{__version__} (+{PROJECT_URL}{contact})"

    def interval_for(self, host: str) -> float:
        """Return the seconds to leave between requests to *host*."""
        return max(1.0 / self.rate, _MIN_INTERVALS.get(host, 0.0))


def clamp_workers(workers: int, host: str) -> int:
    """Limit concurrency against public hosts to :data:`MAX_PUBLIC_WORKERS`."""
    if workers < 1:
        raise ValueError("concurrency must be at least 1")
    if host in _MIN_INTERVALS and workers > MAX_PUBLIC_WORKERS:
        logger.warning(
            "Using %d workers for %s instead of %d", MAX_PUBLIC_WORKERS, host, workers
        )
        return MAX_PUBLIC_WORKERS
    return workers
