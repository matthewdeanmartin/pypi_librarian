"""Exceptions raised by pypi_librarian.

HTTP failures without a more specific meaning are raised as ``httpx2`` exceptions.
"""

from __future__ import annotations

__all__ = [
    "BotChallengeError",
    "ChecksumMismatchError",
    "NotFoundError",
    "PypiLibrarianError",
    "RateLimitedError",
    "RemovedApiError",
    "SourceUnavailableError",
]


class PypiLibrarianError(Exception):
    """Base class for every error defined by this package."""


class NotFoundError(PypiLibrarianError, ValueError):
    """The project, release or user does not exist in the source queried."""


class BotChallengeError(PypiLibrarianError):
    """The server answered with a JavaScript bot challenge instead of data.

    PyPI serves the challenge with status 200, so it looks like success. The page is
    meant for browsers. This library does not try to get around it.
    """


class RateLimitedError(PypiLibrarianError):
    """The server asked us to slow down for longer than we are prepared to wait."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class RemovedApiError(PypiLibrarianError, NotImplementedError):
    """A PyPI XML-RPC method that has no replacement."""


class SourceUnavailableError(PypiLibrarianError):
    """A data source cannot serve the request (missing extra, bad reply, wrong index)."""


class ChecksumMismatchError(PypiLibrarianError):
    """Downloaded bytes do not match the published SHA-256."""
