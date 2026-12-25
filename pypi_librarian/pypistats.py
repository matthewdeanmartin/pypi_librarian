"""Download counts from https://pypistats.org, a third-party service.

It asks clients to cache results and not to fetch an endpoint more than once a day, so
answers are kept for a day. For counts across many packages it asks you to query
BigQuery instead of this API.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from packaging.utils import canonicalize_name

from pypi_librarian.transport import SyncTransport

__all__ = ["DownloadStats", "fetch_download_stats"]

_BASE = "https://pypistats.org/api"
_DAY = 86400.0


@dataclass(frozen=True)
class DownloadStats:
    """Download counts for a package from pypistats.org."""

    package: str
    last_day: int
    last_week: int
    last_month: int
    raw: dict[str, Any] = field(default_factory=dict)


def fetch_download_stats(
    name: str, *, transport: SyncTransport | None = None
) -> DownloadStats | None:
    """Fetch recent download counts, or ``None`` if pypistats does not know *name*."""
    transport = transport or SyncTransport()
    normal = canonicalize_name(name, validate=True)
    response = transport.get(f"{_BASE}/packages/{normal}/recent", min_ttl=_DAY)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    data: dict[str, Any] = response.json()
    counts: dict[str, int] = data["data"]
    return DownloadStats(
        package=name,
        last_day=counts["last_day"],
        last_week=counts["last_week"],
        last_month=counts["last_month"],
        raw=data,
    )
