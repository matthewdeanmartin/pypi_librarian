"""Metadata already on this machine, in the caches uv and pip keep.

It works offline and costs nobody anything, but it only knows packages you have
installed or resolved. Neither tool promises to keep its cache layout, so anything
unrecognised is skipped. The caches are only read, never changed.
"""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Iterator
from pathlib import Path

from packaging.utils import canonicalize_name

from pypi_librarian.core_metadata import CoreMetadata, parse_metadata
from pypi_librarian.errors import SourceUnavailableError
from pypi_librarian.simple_endpoints import sort_versions

__all__ = ["LocalCacheSource", "pip_cache_dir", "uv_cache_dir"]

logger = logging.getLogger(__name__)

_MAGIC = b"Metadata-Version:"


def _user_cache(windows: str, other: str) -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
        return root / windows
    base = os.environ.get("XDG_CACHE_HOME")
    return (Path(base) if base else Path.home() / ".cache") / other


def uv_cache_dir() -> Path:
    """Return uv's cache directory (``UV_CACHE_DIR`` or the platform default)."""
    override = os.environ.get("UV_CACHE_DIR")
    return Path(override) if override else _user_cache("uv/cache", "uv")


def pip_cache_dir() -> Path:
    """Return pip's cache directory (``PIP_CACHE_DIR`` or the platform default)."""
    override = os.environ.get("PIP_CACHE_DIR")
    if override:
        return Path(override)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "pip"
    return _user_cache("pip/cache", "pip")


class LocalCacheSource:
    """Looks up core metadata in the uv and pip caches.

    The caches are scanned once, on first use. pip's needs every file opened, which
    can take a few seconds. Pass ``pip_dir=None`` to skip it.
    """

    def __init__(
        self,
        uv_dir: Path | None = None,
        pip_dir: Path | None = None,
        *,
        use_uv: bool = True,
        use_pip: bool = True,
    ) -> None:
        self.uv_dir = (uv_dir or uv_cache_dir()) if use_uv else None
        self.pip_dir = (pip_dir or pip_cache_dir()) if use_pip else None
        self._found: dict[str, dict[str, tuple[Path, str]]] | None = None

    def projects(self) -> list[str]:
        """Return the normalized names of every cached project."""
        return sorted(self._index())

    def versions(self, name: str) -> list[str]:
        """Return the cached versions of *name*, oldest first."""
        return sort_versions(self._index().get(canonicalize_name(name), {}))

    def get(self, name: str, version: str | None = None) -> CoreMetadata | None:
        """Return cached metadata, for the newest cached version by default."""
        cached = self._index().get(canonicalize_name(name), {})
        if version is None and cached:
            version = sort_versions(cached)[-1]
        if version is None or version not in cached:
            return None
        path, source = cached[version]
        try:
            return parse_metadata(path.read_bytes(), source)
        except (OSError, ValueError, SourceUnavailableError) as exc:
            logger.debug("Cannot use %s: %s", path, exc)
            return None

    def _index(self) -> dict[str, dict[str, tuple[Path, str]]]:
        if self._found is None:
            self._found = {}
            for name, version, path, source in self._scan():
                versions = self._found.setdefault(canonicalize_name(name), {})
                versions.setdefault(version, (path, source))
        return self._found

    def _scan(self) -> Iterator[tuple[str, str, Path, str]]:
        if self.uv_dir and self.uv_dir.is_dir():
            # Unpacked wheels: archive-v0/<id>/<name>-<version>.dist-info/METADATA
            for info in self.uv_dir.glob("archive-v*/*/*.dist-info"):
                name, _, version = info.name.removesuffix(".dist-info").partition("-")
                if version:
                    yield name, version, info / "METADATA", "uv-cache"
        if self.pip_dir and self.pip_dir.is_dir():
            # PEP 658 responses, stored as bare bodies.
            for path in self.pip_dir.glob("http-v2/**/*.body"):
                fields = _name_and_version(path)
                if fields:
                    yield *fields, path, "pip-cache"


def _name_and_version(path: Path) -> tuple[str, str] | None:
    try:
        with open(path, "rb") as stream:
            if stream.read(len(_MAGIC)) != _MAGIC:
                return None
            head = stream.read(1024).decode("utf-8", "replace")
    except OSError:
        return None
    fields: dict[str, str] = {}
    for line in head.splitlines():
        key, _, value = line.partition(":")
        fields.setdefault(key, value.strip())
    if fields.get("Name") and fields.get("Version"):
        return fields["Name"], fields["Version"]
    return None
