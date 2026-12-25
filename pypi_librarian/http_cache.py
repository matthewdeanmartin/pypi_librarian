"""Small on-disk HTTP cache with ``max-age`` and ``ETag`` support.

Each entry is one file: a line of JSON describing the response, then the compressed
body. Unreadable entries count as misses.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
import time
import zlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

__all__ = ["CacheEntry", "HttpCache"]

logger = logging.getLogger(__name__)

_KEPT_HEADERS = ("content-type", "etag", "x-pypi-last-serial", "link")
_SUFFIX = ".httpcache"
_KEEP_SECONDS = 30 * 24 * 3600


def _max_age(headers: Mapping[str, str]) -> float | None:
    """Return remaining freshness in seconds, or ``None`` if storing is forbidden."""
    control = headers.get("cache-control", "").lower()
    if "no-store" in control:
        return None
    match = re.search(r"(?<![\w-])max-age=(\d+)", control)
    if not match or "no-cache" in control:
        return 0.0
    try:
        age = float(headers.get("age", "0"))
    except ValueError:
        age = 0.0
    return max(0.0, float(match.group(1)) - age)


@dataclass(frozen=True)
class CacheEntry:
    """A stored 200 response."""

    url: str
    headers: dict[str, str]
    content: bytes
    stored_at: float
    fresh_for: float

    def is_fresh(self) -> bool:
        """True while the server said the response may be reused without asking."""
        return 0 <= time.time() - self.stored_at < self.fresh_for

    @property
    def etag(self) -> str | None:
        """Validator to send in ``If-None-Match``."""
        return self.headers.get("etag")


class HttpCache:
    """Stores responses under *directory*."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._pruned = False

    def _path(self, url: str, accept: str) -> Path:
        digest = hashlib.sha256(f"{accept}\n{url}".encode()).hexdigest()
        return self.directory / f"{digest}{_SUFFIX}"

    def load(self, url: str, accept: str) -> CacheEntry | None:
        """Return the entry for *url*, or ``None``."""
        path = self._path(url, accept)
        try:
            head, _, body = path.read_bytes().partition(b"\n")
            meta = json.loads(head)
            if meta["url"] != url:
                return None
            return CacheEntry(
                url=url,
                headers=dict(meta["headers"]),
                content=zlib.decompress(body),
                stored_at=float(meta["stored_at"]),
                fresh_for=float(meta["fresh_for"]),
            )
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError, zlib.error) as exc:
            logger.debug("Ignoring unreadable cache entry %s: %s", path, exc)
            return None

    def store(
        self,
        url: str,
        accept: str,
        headers: Mapping[str, str],
        content: bytes,
        min_ttl: float = 0.0,
    ) -> None:
        """Save a 200 response, unless the server forbids it.

        *min_ttl* extends freshness for services that ask clients to cache but do
        not send the headers for it.
        """
        max_age = _max_age(headers)
        if max_age is None:
            return
        meta = {
            "url": url,
            "headers": {k: headers[k] for k in _KEPT_HEADERS if k in headers},
            "stored_at": time.time(),
            "fresh_for": max(max_age, min_ttl),
        }
        data = json.dumps(meta).encode() + b"\n" + zlib.compress(content, 6)
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            if not self._pruned:
                self._pruned = True
                self.prune()
            handle, temp = tempfile.mkstemp(dir=self.directory, suffix=".tmp")
            try:
                with os.fdopen(handle, "wb") as stream:
                    stream.write(data)
                os.replace(temp, self._path(url, accept))
            except OSError:
                Path(temp).unlink(missing_ok=True)
                raise
        except OSError as exc:
            logger.warning("Could not write the HTTP cache: %s", exc)

    def _entries(self) -> list[Path]:
        if not self.directory.is_dir():
            return []
        return list(self.directory.glob(f"*{_SUFFIX}"))

    def prune(self, older_than: float = _KEEP_SECONDS) -> int:
        """Delete entries not refreshed for *older_than* seconds."""
        return self._delete(before=time.time() - older_than)

    def clear(self) -> int:
        """Delete every entry and return how many there were."""
        return self._delete(before=float("inf"))

    def _delete(self, before: float) -> int:
        removed = 0
        for path in self._entries():
            try:
                if path.stat().st_mtime < before:
                    path.unlink()
                    removed += 1
            except OSError as exc:
                logger.debug("Could not remove %s: %s", path, exc)
        return removed

    def size(self) -> tuple[int, int]:
        """Return ``(entries, bytes on disk)``."""
        sizes = [path.stat().st_size for path in self._entries()]
        return len(sizes), sum(sizes)
