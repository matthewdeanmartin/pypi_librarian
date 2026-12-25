"""PyPI JSON API.

Project: ``GET /pypi/<name>/json``. Release: ``GET /pypi/<name>/<version>/json``.
Docs: https://docs.pypi.org/api/json/
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx2
from packaging.utils import canonicalize_name

from pypi_librarian.transport import AsyncTransport, SyncTransport

__all__ = ["AsyncJsonEndpoints", "JsonEndpoints"]


def _path(package: str, version: str | None = None) -> str:
    parts: list[str] = [canonicalize_name(package, validate=True)]
    if version:
        parts.append(quote(version, safe=""))
    return "/".join([*parts, "json"])


def _parse(response: httpx2.Response) -> dict[str, Any] | None:
    if response.status_code == 404:
        return None
    response.raise_for_status()
    data: dict[str, Any] = response.json()
    return data


class JsonEndpoints:
    """Synchronous JSON API client. Unknown projects and versions give ``None``."""

    def __init__(
        self,
        repo_url: str = "https://pypi.org/pypi",
        transport: SyncTransport | None = None,
    ) -> None:
        self.index_url = repo_url.rstrip("/")
        self._transport = transport or SyncTransport()

    def package_json(self, package: str) -> dict[str, Any] | None:
        """Return the latest release's metadata."""
        return _parse(self._transport.get(f"{self.index_url}/{_path(package)}"))

    def package_version_json(self, package: str, version: str) -> dict[str, Any] | None:
        """Return one release's metadata."""
        url = f"{self.index_url}/{_path(package, version)}"
        return _parse(self._transport.get(url))


class AsyncJsonEndpoints:
    """Async JSON API client. Unknown projects and versions give ``None``."""

    def __init__(
        self, transport: AsyncTransport, repo_url: str = "https://pypi.org/pypi"
    ) -> None:
        self.index_url = repo_url.rstrip("/")
        self._transport = transport

    async def package_json(self, package: str) -> dict[str, Any] | None:
        """Return the latest release's metadata."""
        return _parse(await self._transport.get(f"{self.index_url}/{_path(package)}"))

    async def package_version_json(
        self, package: str, version: str
    ) -> dict[str, Any] | None:
        """Return one release's metadata."""
        url = f"{self.index_url}/{_path(package, version)}"
        return _parse(await self._transport.get(url))

    async def package_response(
        self, package: str, etag: str | None = None
    ) -> httpx2.Response:
        """Return the raw response, which is a 304 when *etag* is still current."""
        headers = {"If-None-Match": etag} if etag else None
        url = f"{self.index_url}/{_path(package)}"
        return await self._transport.get(url, headers=headers)
