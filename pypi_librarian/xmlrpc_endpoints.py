"""PyPI XML-RPC methods that still answer.

PyPI has announced that XML-RPC will go away but has not said when. These methods stay
here until it does. When one is switched off it raises
:class:`~pypi_librarian.errors.RemovedApiError`, naming the alternative.

Docs: https://docs.pypi.org/api/xml-rpc/

``list_packages_with_serial`` and the ``changelog`` methods are supported by PyPI for
mirroring. ``user_packages`` and ``package_roles`` work but are deprecated. For methods
PyPI has already removed, see :mod:`pypi_librarian.xmlrpc_compat`.
"""

from __future__ import annotations

import logging
import re
import xmlrpc.client  # nosec B411 - talks only to the configured index
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from pypi_librarian.errors import RateLimitedError, RemovedApiError
from pypi_librarian.rate_limit import throttle_for
from pypi_librarian.transport import SyncTransport

__all__ = ["ChangeEvent", "XmlRpcEndpoints"]

logger = logging.getLogger(__name__)

_ALTERNATIVES = {
    "user_packages": 'Repository.get_user(name, source="ecosystems")',
    "package_roles": "Repository.get_ownership(name)",
    "list_packages_with_serial": "Repository.get_index()",
    "changelog_last_serial": "Repository.get_index().last_serial",
    "changelog_since_serial": "Repository.get_index().changed_since(serial)",
}
_DEFAULT_PAUSE = 5.0


@dataclass(frozen=True)
class ChangeEvent:
    """One entry of PyPI's change journal."""

    name: str
    version: str | None  # None for project-wide events
    timestamp: int  # seconds since the epoch, UTC
    action: str  # e.g. "new release", "add py3 file example-1.0-py3-none-any.whl"
    serial: int


class XmlRpcEndpoints:
    """Client for the live XML-RPC methods.

    Replies cannot be cached and PyPI limits this API tightly, so prefer the other
    endpoints whenever they have what you need.
    """

    def __init__(
        self,
        base_url: str = "https://pypi.org",
        transport: SyncTransport | None = None,
    ) -> None:
        self.rpc_url = base_url.rstrip("/") + "/pypi"
        self._transport = transport or SyncTransport()

    def user_packages(self, user: str) -> list[tuple[str, str]]:
        """Return ``(role, project)`` pairs. An unknown user gives an empty list."""
        return [(role, name) for role, name in self._call("user_packages", user)]

    def package_roles(self, name: str) -> list[tuple[str, str]]:
        """Return ``(role, username)`` pairs for a project."""
        return [(role, user) for role, user in self._call("package_roles", name)]

    def list_packages_with_serial(self) -> dict[str, int]:
        """Return the last serial of every project. Large and never cached."""
        return dict(self._call("list_packages_with_serial"))

    def changelog_last_serial(self) -> int:
        """Return the serial of the newest change on PyPI."""
        return int(self._call("changelog_last_serial"))

    def changelog_since_serial(self, serial: int) -> list[ChangeEvent]:
        """Return one page of events after *serial*, oldest first."""
        return [
            ChangeEvent(*row) for row in self._call("changelog_since_serial", serial)
        ]

    def iter_changes(self, serial: int) -> Iterator[ChangeEvent]:
        """Yield every event after *serial*, asking for more pages as needed."""
        while page := self.changelog_since_serial(serial):
            yield from page
            newest = max(event.serial for event in page)
            if newest <= serial:
                return
            serial = newest

    def _call(self, method: str, *args: Any) -> Any:
        body = xmlrpc.client.dumps(args, method, allow_none=True).encode()
        retries = self._transport.config.max_retries
        for attempt in range(retries + 1):
            response = self._transport.post(
                self.rpc_url, content=body, headers={"Content-Type": "text/xml"}
            )
            response.raise_for_status()
            try:
                return xmlrpc.client.loads(response.content, use_builtin_types=True)[0][
                    0
                ]
            except xmlrpc.client.Fault as fault:
                wait = self._handle(method, fault)
                throttle_for(urlsplit(self.rpc_url).hostname or "").pause(wait)
                if attempt == retries or wait > self._transport.config.max_wait:
                    raise RateLimitedError(fault.faultString, wait) from fault
                logger.warning("XML-RPC rate limit; waiting %.0fs", wait)
        raise AssertionError("unreachable")  # pragma: no cover

    @staticmethod
    def _handle(method: str, fault: xmlrpc.client.Fault) -> float:
        """Return how long to wait if *fault* is a rate limit, otherwise raise."""
        text = fault.faultString
        if "TooManyRequests" in text:
            match = re.search(r"reset in (\d+) second", text)
            return float(match.group(1)) if match else _DEFAULT_PAUSE
        if "no longer supports" in text or "method not found" in text:
            raise RemovedApiError(
                f"PyPI has switched off XML-RPC {method}. "
                f"Use {_ALTERNATIVES[method]} instead."
            ) from fault
        raise fault
