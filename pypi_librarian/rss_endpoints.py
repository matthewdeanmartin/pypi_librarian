"""PyPI RSS feeds, the recommended way to poll for new projects and releases.

Docs: https://docs.pypi.org/api/feeds/
"""

from __future__ import annotations

import xml.etree.ElementTree as ET  # nosec B405 - feeds come from the chosen index

from packaging.utils import canonicalize_name

from pypi_librarian.errors import NotFoundError
from pypi_librarian.models import (
    NewPackage,
    NewRelease,
    _new_package_from_rss_item,
    _new_release_from_rss_item,
)
from pypi_librarian.transport import SyncTransport

__all__ = ["RssEndpoints"]


class RssEndpoints:
    """Typed wrappers around the feeds."""

    def __init__(
        self,
        base_url: str = "https://pypi.org",
        transport: SyncTransport | None = None,
    ) -> None:
        self.rss_url = base_url.rstrip("/") + "/rss"
        self._transport = transport or SyncTransport()

    def newest_packages(self) -> list[NewPackage]:
        """Projects created recently."""
        return [_new_package_from_rss_item(i) for i in self._items("packages.xml")]

    def latest_updates(self) -> list[NewRelease]:
        """Releases of any project, newest first."""
        return [_new_release_from_rss_item(i) for i in self._items("updates.xml")]

    def project_releases(self, name: str) -> list[NewRelease]:
        """Recent releases of one project."""
        normal = canonicalize_name(name, validate=True)
        items = self._items(f"project/{normal}/releases.xml")
        return [_new_release_from_rss_item(item) for item in items]

    def _items(self, path: str) -> list[ET.Element]:
        response = self._transport.get(f"{self.rss_url}/{path}")
        if response.status_code == 404:
            raise NotFoundError(f"No feed at {self.rss_url}/{path}")
        response.raise_for_status()
        root = ET.fromstring(response.content)  # nosec B314 - see the import
        return root.findall("channel/item")
