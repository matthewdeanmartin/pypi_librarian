"""Keep a folder of JSON metadata, one ``<name>.json`` per project, up to date.

Runs are incremental. A manifest records each project's serial and ``ETag``, so a
repeat run asks PyPI only about projects that changed.

Usage::

    from pypi_librarian.fetch_metadata import FetchMetadata

    fm = FetchMetadata(dest_dir="./metadata")
    fm.run(["requests", "flask"])
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from packaging.utils import InvalidName, canonicalize_name

from pypi_librarian.config import DEFAULT_WORKERS, HttpConfig, clamp_workers
from pypi_librarian.json_endpoints import AsyncJsonEndpoints
from pypi_librarian.simple_endpoints import AsyncSimpleEndpoints
from pypi_librarian.transport import AsyncTransport
from pypi_librarian.utils import run_async

__all__ = ["FetchMetadata"]

logger = logging.getLogger(__name__)

# PyPI marks JSON API responses as fresh for this long.
_FRESH_SECONDS = 900


class _Manifest:
    """Append-only record of what has been fetched. The last line for a name wins."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._rows: dict[str, dict[str, Any]] = {}
        if path.exists():
            with open(path, encoding="utf-8") as stream:
                for line in stream:
                    try:
                        row = json.loads(line)
                        self._rows[row["name"]] = row
                    except (json.JSONDecodeError, KeyError, TypeError):
                        continue  # a run was interrupted while writing this line

    def get(self, name: str) -> dict[str, Any]:
        return self._rows.get(name, {})

    def record(self, name: str, serial: int, etag: str | None) -> None:
        row = {"name": name, "serial": serial, "etag": etag, "checked": time.time()}
        self._rows[name] = row
        with open(self._path, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(row) + "\n")


class FetchMetadata:
    """
    Fetch and refresh JSON metadata for PyPI projects.

    Args:
        dest_dir: Directory to write into.
        limit: Most projects to request in one run (0 = no limit).
        max_workers: Concurrent requests. Public hosts allow at most 4.
        base_url: Package index to use.
        config: HTTP settings, including the request rate.
    """

    def __init__(
        self,
        dest_dir: str | Path = "metadata",
        limit: int = 0,
        max_workers: int = DEFAULT_WORKERS,
        base_url: str = "https://pypi.org",
        config: HttpConfig | None = None,
    ) -> None:
        self.dest_dir = Path(dest_dir)
        self.limit = limit
        self.max_workers = max_workers
        self.base_url = base_url.rstrip("/")
        self.config = config or HttpConfig()

    def run(
        self, names: Iterable[str] | None = None, *, everything: bool = False
    ) -> int:
        """Sync version of :meth:`run_async`."""
        return run_async(self.run_async(names, everything=everything))

    async def run_async(
        self, names: Iterable[str] | None = None, *, everything: bool = False
    ) -> int:
        """
        Fetch new and changed metadata, and return how many files were written.

        Args:
            names: Projects to fetch. ``None`` means the whole index.
            everything: Confirms that you want the whole index. It takes one request
                per project, which is days of traffic. Needed when *names* is
                ``None`` and there is no ``limit``.
        """
        if names is None and not everything and self.limit <= 0:
            raise ValueError(
                "This would request every project on the index. Pass names or a limit, "
                "or use a bulk source such as BigQuery. To do it anyway, pass "
                "everything=True."
            )
        self.dest_dir.mkdir(parents=True, exist_ok=True)
        manifest = _Manifest(self.dest_dir / ".pypi_manifest.ndjson")

        async with AsyncTransport(self.config) as transport:
            if names is None:
                index = await AsyncSimpleEndpoints(transport, self.base_url).index()
                todo = self._changed(index.projects, manifest)
            else:
                todo = self._stale(names, manifest)
            if self.limit > 0:
                todo = todo[: self.limit]
            logger.info("%d projects to check", len(todo))

            api = AsyncJsonEndpoints(transport, repo_url=f"{self.base_url}/pypi")
            queue = iter(todo)
            host = urlsplit(self.base_url).hostname or ""
            workers = clamp_workers(self.max_workers, host)
            counts = await asyncio.gather(
                *[self._work(queue, api, manifest) for _ in range(workers)]
            )
        return sum(counts)

    def _file(self, name: str) -> Path:
        return self.dest_dir / f"{name}.json"

    def _changed(self, projects: dict[str, int], manifest: _Manifest) -> list[str]:
        """Names whose serial moved since we last fetched them."""
        return [
            name
            for name, serial in (
                (canonicalize_name(raw), serial) for raw, serial in projects.items()
            )
            if not self._file(name).exists()
            or serial == 0  # this index has no serials to compare
            or serial > manifest.get(name).get("serial", -1)
        ]

    def _stale(self, names: Iterable[str], manifest: _Manifest) -> list[str]:
        """Names not checked within PyPI's own freshness window."""
        todo = []
        for raw in dict.fromkeys(names):
            try:
                name = str(canonicalize_name(raw, validate=True))
            except InvalidName:
                logger.warning("Skipping %r: not a valid project name", raw)
                continue
            age = time.time() - manifest.get(name).get("checked", 0)
            if age >= _FRESH_SECONDS or not self._file(name).exists():
                todo.append(name)
        return todo

    async def _work(
        self, queue: Iterator[str], api: AsyncJsonEndpoints, manifest: _Manifest
    ) -> int:
        written = 0
        for name in queue:
            try:
                written += await self._fetch(name, api, manifest)
            except Exception as exc:
                logger.warning("Failed to fetch %s: %s", name, exc)
        return written

    async def _fetch(
        self, name: str, api: AsyncJsonEndpoints, manifest: _Manifest
    ) -> bool:
        path = self._file(name)
        known = manifest.get(name)
        etag = known.get("etag") if path.exists() else None
        response = await api.package_response(name, etag)
        if response.status_code == 404:
            logger.info("%s is not on the index", name)
            return False
        if response.status_code != 304:
            response.raise_for_status()
            partial = path.with_suffix(".part")
            partial.write_bytes(response.content)
            partial.replace(path)
        serial = response.headers.get("x-pypi-last-serial", known.get("serial", 0))
        manifest.record(name, int(serial), response.headers.get("etag", etag))
        return response.status_code != 304
