"""PyPI Index ("Simple") API, JSON flavour.

Everything: ``GET /simple/``. One project: ``GET /simple/<name>/``.
Docs: https://docs.pypi.org/api/index-api/

PyPI adds a serial number to every project, which goes up whenever the project
changes. Comparing serials finds what changed since last time with one request.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import httpx2
from packaging.utils import (
    InvalidSdistFilename,
    InvalidWheelFilename,
    canonicalize_name,
    parse_sdist_filename,
    parse_wheel_filename,
)
from packaging.version import InvalidVersion, Version

from pypi_librarian.errors import (
    ChecksumMismatchError,
    NotFoundError,
    SourceUnavailableError,
)
from pypi_librarian.models import Release, ReleaseFile, metadata_hash
from pypi_librarian.transport import AsyncTransport, SyncTransport

__all__ = [
    "AsyncSimpleEndpoints",
    "IndexSnapshot",
    "SimpleEndpoints",
    "SimpleProject",
    "sort_versions",
]

logger = logging.getLogger(__name__)

_ACCEPT = {"Accept": "application/vnd.pypi.simple.v1+json"}
_LEGACY_TYPES = {
    ".whl": "bdist_wheel",
    ".egg": "bdist_egg",
    ".exe": "bdist_wininst",
    ".msi": "bdist_msi",
    ".rpm": "bdist_rpm",
    ".dmg": "bdist_dmg",
    ".deb": "bdist_dumb",
}


def _version_key(version: str) -> tuple[int, Version, str]:
    try:
        return 1, Version(version), version
    except InvalidVersion:
        return 0, Version("0"), version


def sort_versions(versions: Iterable[str]) -> list[str]:
    """Sort oldest first. Versions that predate PEP 440 come before the rest."""
    return sorted(versions, key=_version_key)


@dataclass(frozen=True)
class IndexSnapshot:
    """Every project name on the index with the serial of its last change."""

    last_serial: int
    projects: dict[str, int]

    def changed_since(self, serial: int) -> dict[str, int]:
        """Return projects changed after *serial*, oldest change first.

        Deleted projects are simply absent. To notice them, compare
        :attr:`projects` with the names you already have.
        """
        changed = [(s, name) for name, s in self.projects.items() if s > serial]
        return {name: s for s, name in sorted(changed)}


@dataclass(frozen=True)
class SimpleProject:
    """One project's files and versions."""

    name: str
    files: list[ReleaseFile]
    versions: list[str]  # oldest first; versions with no files are not listed
    status: str = "active"  # active, archived, quarantined or deprecated
    status_reason: str | None = None
    last_serial: int | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    def releases(self) -> list[Release]:
        """Group the files by version, oldest first."""
        by_version: dict[str, list[ReleaseFile]] = {v: [] for v in self.versions}
        parsed = {_version_key(v)[:2]: v for v in self.versions}
        # Longest first, so 1.0.1 is tried before 1.0.
        by_length = sorted(self.versions, key=len, reverse=True)
        for file in self.files:
            version = _file_version(file.filename, parsed, by_length)
            if version is None:
                logger.warning("Cannot tell the version of %s", file.filename)
                continue
            by_version[version].append(file)
        return [
            Release(version=v, files=files, raw={"files": [f.raw for f in files]})
            for v, files in by_version.items()
        ]

    def latest_version(self) -> str | None:
        """Newest version, skipping yanked and pre-releases if anything else exists."""
        releases = self.releases()
        live = [r for r in releases if any(not f.yanked for f in r.files)] or releases
        stable = [r for r in live if not _is_prerelease(r.version)]
        chosen = stable or live
        return chosen[-1].version if chosen else None


def _is_prerelease(version: str) -> bool:
    try:
        return Version(version).is_prerelease
    except InvalidVersion:
        return False


def _file_version(
    filename: str, parsed: dict[tuple[int, Version], str], by_length: list[str]
) -> str | None:
    """Return which of the project's versions *filename* belongs to."""
    try:
        if filename.endswith(".whl"):
            found = parsed.get((1, parse_wheel_filename(filename)[1]))
        else:
            found = parsed.get((1, parse_sdist_filename(filename)[1]))
        if found:
            return found
    except (InvalidWheelFilename, InvalidSdistFilename, InvalidVersion):
        pass
    # Eggs, installers and names from before the filename rules.
    for version in by_length:
        spelled = re.escape(version).replace(r"\-", "[-_]")
        if re.search(rf"-{spelled}(?![0-9])", filename, re.IGNORECASE):
            return version
    return None


def _file_from_simple(entry: dict[str, Any]) -> ReleaseFile:
    filename = entry["filename"]
    suffix = "." + filename.rpartition(".")[2].lower()
    packagetype = _LEGACY_TYPES.get(suffix, "sdist")
    yanked = entry.get("yanked", False)
    if packagetype == "sdist":
        tag = "source"
    elif packagetype == "bdist_wheel":
        tag = filename.split("-")[-3]
    else:
        match = re.search(r"-py(\d\.\d+)", filename)
        tag = match.group(1) if match else "any"
    hashes = entry.get("hashes") or {}
    return ReleaseFile(
        filename=filename,
        url=entry["url"],
        size=entry.get("size") or 0,
        md5_digest=hashes.get("md5", ""),
        sha256_digest=hashes.get("sha256", ""),
        packagetype=packagetype,
        python_version=tag,
        requires_python=entry.get("requires-python"),
        upload_time=entry.get("upload-time") or "",
        yanked=bool(yanked),
        yanked_reason=yanked if isinstance(yanked, str) else None,
        raw=entry,
        core_metadata_sha256=metadata_hash(entry.get("core-metadata")),
        provenance_url=entry.get("provenance"),
    )


def _json(response: httpx2.Response) -> dict[str, Any]:
    response.raise_for_status()
    if "json" not in response.headers.get("content-type", ""):
        raise SourceUnavailableError(
            f"{response.request.url.host} does not offer the JSON Index API (PEP 691)"
        )
    data: dict[str, Any] = response.json()
    return data


def _snapshot(data: dict[str, Any]) -> IndexSnapshot:
    # Serials are a PyPI extension. Other indexes leave them out, giving 0.
    return IndexSnapshot(
        last_serial=data["meta"].get("_last-serial", 0),
        projects={p["name"]: p.get("_last-serial", 0) for p in data["projects"]},
    )


def _project(name: str, data: dict[str, Any]) -> SimpleProject:
    status = data.get("project-status") or {}
    files = [_file_from_simple(f) for f in data["files"]]
    return SimpleProject(
        name=data.get("name", name),
        files=files,
        versions=sort_versions(data.get("versions") or []),
        status=status.get("status", "active"),
        status_reason=status.get("reason"),
        last_serial=data["meta"].get("_last-serial"),
        raw=data,
    )


class SimpleEndpoints:
    """Synchronous Index API client."""

    def __init__(
        self,
        base_url: str = "https://pypi.org",
        transport: SyncTransport | None = None,
    ) -> None:
        self.simple_url = base_url.rstrip("/") + "/simple/"
        self._transport = transport or SyncTransport()

    def index(self) -> IndexSnapshot:
        """Fetch every project name. About 10 MB compressed on PyPI."""
        return _snapshot(_json(self._transport.get(self.simple_url, headers=_ACCEPT)))

    def project(self, name: str) -> SimpleProject:
        """Fetch one project's files and versions."""
        normal = canonicalize_name(name, validate=True)
        response = self._transport.get(f"{self.simple_url}{normal}/", headers=_ACCEPT)
        if response.status_code == 404:
            raise NotFoundError(f"Package {name!r} not found on {self.simple_url}")
        return _project(name, _json(response))

    def metadata(self, file: ReleaseFile) -> bytes | None:
        """Fetch and verify the ``METADATA`` published beside *file* (PEP 658).

        Returns ``None`` if there is none. PyPI has it for wheels, not for sdists.
        """
        if file.metadata_url is None:
            return None
        response = self._transport.get(file.metadata_url)
        response.raise_for_status()
        actual = hashlib.sha256(response.content).hexdigest()
        if actual != file.core_metadata_sha256:
            raise ChecksumMismatchError(f"Bad SHA256 for {file.metadata_url}")
        return response.content


class AsyncSimpleEndpoints:
    """Async Index API client."""

    def __init__(
        self, transport: AsyncTransport, base_url: str = "https://pypi.org"
    ) -> None:
        self.simple_url = base_url.rstrip("/") + "/simple/"
        self._transport = transport

    async def index(self) -> IndexSnapshot:
        """Fetch every project name. About 10 MB compressed on PyPI."""
        return _snapshot(
            _json(await self._transport.get(self.simple_url, headers=_ACCEPT))
        )
