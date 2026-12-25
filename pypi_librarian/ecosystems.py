"""Projects by maintainer, from https://packages.ecosyste.ms.

A third-party index, used when PyPI's own ``user_packages`` is unavailable. It is
synced separately, so it can miss recent changes.

Their data is CC BY-SA 4.0 and must be credited to ecosyste.ms. Their site terms
limit use to personal use, so read https://ecosyste.ms/terms before building on it.
Setting ``HttpConfig.contact`` puts you in their "polite pool".
"""

from __future__ import annotations

from urllib.parse import quote

from pypi_librarian.errors import NotFoundError
from pypi_librarian.transport import SyncTransport

__all__ = ["EcosystemsSource"]

_API = "https://packages.ecosyste.ms/api/v1/registries/pypi.org"
_PER_PAGE = 100


class EcosystemsSource:
    """Client for the one ecosyste.ms endpoint this library needs."""

    def __init__(self, transport: SyncTransport | None = None) -> None:
        self._transport = transport or SyncTransport()

    def user_packages(self, user: str) -> list[tuple[str, str]]:
        """Return ``(role, project)`` pairs, like the XML-RPC method."""
        url = f"{_API}/maintainers/{quote(user, safe='')}/packages"
        found: list[tuple[str, str]] = []
        page = 1
        while True:
            response = self._transport.get(
                url, params={"per_page": _PER_PAGE, "page": page}
            )
            if response.status_code == 404:
                raise NotFoundError(f"ecosyste.ms does not know PyPI user {user!r}")
            response.raise_for_status()
            rows = response.json()
            for row in rows:
                roles = {
                    m.get("login"): m.get("role") for m in row.get("maintainers") or []
                }
                found.append((roles.get(user) or "", row["name"]))
            if len(rows) < _PER_PAGE:
                return found
            page += 1
