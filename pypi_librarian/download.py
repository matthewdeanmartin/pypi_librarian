# coding=utf-8
"""
Download distribution files with SHA-256 verification.

Requests are made one at a time and spaced out by default. Interrupted bulk jobs can
resume from a checkpoint file.

Usage::

    from pypi_librarian.download import Downloader

    dl = Downloader(dest_dir="./packages")
    result = dl.download_one_sync("requests")
    results = dl.go_or_resume_sync(["requests", "flask", "django"])
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from packaging.utils import canonicalize_name

from pypi_librarian.config import DEFAULT_WORKERS, HttpConfig, clamp_workers
from pypi_librarian.errors import ChecksumMismatchError
from pypi_librarian.json_endpoints import AsyncJsonEndpoints
from pypi_librarian.transport import AsyncTransport
from pypi_librarian.utils import run_async

__all__ = ["DownloadPolicy", "DownloadResult", "Downloader"]

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DownloadPolicy:
    """What to download, and how many files at once.

    Speed is set by :attr:`HttpConfig.rate <pypi_librarian.config.HttpConfig.rate>`.

    Args:
        file_types: Distribution types to fetch, such as ``"bdist_wheel"`` and
            ``"sdist"``, or ``"all"``.
        max_workers: Packages in progress at once. Public hosts allow at most 4.
        verify_checksums: Whether to verify SHA-256 after download.
    """

    file_types: list[str] = field(default_factory=lambda: ["bdist_wheel", "sdist"])
    max_workers: int = DEFAULT_WORKERS
    verify_checksums: bool = True


@dataclass
class DownloadResult:
    """Outcome of downloading one package (possibly multiple files).

    Attributes:
        name: Package name.
        version: Version that was downloaded.
        files: List of successfully downloaded file paths.
        errors: List of error messages for files that failed.
        skipped: List of filenames skipped (wrong type, already exists, etc.).
        checksum_ok: True if all downloaded files passed SHA256 verification.
    """

    name: str
    version: str
    files: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    checksum_ok: bool = True


# ---------------------------------------------------------------------------
# Checkpoint persistence (NDJSON)
# ---------------------------------------------------------------------------


class _Checkpoint:
    """Track completed downloads in an append-only NDJSON file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._done: set[str] = set()
        self._load()

    def _load(self) -> None:
        if self.path.exists():
            with open(self.path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        record = json.loads(line)
                        key = f"{record['name']}=={record['version']}"
                        self._done.add(key)
                    except (json.JSONDecodeError, KeyError):
                        continue
            logger.info("Checkpoint: %d packages already done", len(self._done))

    def is_done(self, name: str, version: str) -> bool:
        return f"{name}=={version}" in self._done

    def mark_done(self, result: DownloadResult) -> None:
        key = f"{result.name}=={result.version}"
        if key in self._done:
            return
        self._done.add(key)
        record = {
            "name": result.name,
            "version": result.version,
            "files": result.files,
            "errors": result.errors,
        }
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")


# ---------------------------------------------------------------------------
# Downloader
# ---------------------------------------------------------------------------


class Downloader:
    """
    Download distribution files with checksum verification.

    Args:
        dest_dir: Directory to save into, as ``<name>/<version>/<file>``.
        policy: What to download. Defaults to wheels and sdists, one at a time.
        base_url: Package index to use.
        config: HTTP settings, including the request rate.
    """

    def __init__(
        self,
        dest_dir: str | Path = ".",
        policy: DownloadPolicy | None = None,
        base_url: str = "https://pypi.org",
        config: HttpConfig | None = None,
    ) -> None:
        self.dest_dir = Path(dest_dir)
        self.policy = policy or DownloadPolicy()
        self.base_url = base_url.rstrip("/")
        self.config = config or HttpConfig()
        self._checkpoint_path = self.dest_dir / ".pypi_checkpoint.ndjson"

    # ------------------------------------------------------------------
    # Public async API
    # ------------------------------------------------------------------

    async def download_one(
        self, name: str, version: str | None = None
    ) -> DownloadResult:
        """Download one package, at its latest version by default."""
        async with AsyncTransport(self.config) as transport:
            return await self._download_package(transport, name, version)

    async def download_many(
        self, names: list[str], versions: dict[str, str] | None = None
    ) -> list[DownloadResult]:
        """
        Download several packages. One failing does not stop the rest.

        Args:
            names: Package names to download.
            versions: Optional name -> version. Others get their latest version.
        """
        return await self._download_all(names, versions or {}, None)

    async def go_or_resume(
        self, names: list[str], versions: dict[str, str] | None = None
    ) -> list[DownloadResult]:
        """Like :meth:`download_many`, but skip what an earlier run completed.

        Each package is recorded in a checkpoint file in *dest_dir* as it finishes.
        """
        self.dest_dir.mkdir(parents=True, exist_ok=True)
        checkpoint = _Checkpoint(self._checkpoint_path)
        return await self._download_all(names, versions or {}, checkpoint)

    # ------------------------------------------------------------------
    # Sync wrappers
    # ------------------------------------------------------------------

    def download_one_sync(
        self, name: str, version: str | None = None
    ) -> DownloadResult:
        """Sync wrapper for :meth:`download_one`."""
        return run_async(self.download_one(name, version))

    def download_many_sync(
        self, names: list[str], versions: dict[str, str] | None = None
    ) -> list[DownloadResult]:
        """Sync wrapper for :meth:`download_many`."""
        return run_async(self.download_many(names, versions))

    def go_or_resume_sync(
        self, names: list[str], versions: dict[str, str] | None = None
    ) -> list[DownloadResult]:
        """Sync wrapper for :meth:`go_or_resume`."""
        return run_async(self.go_or_resume(names, versions))

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _download_all(
        self,
        names: list[str],
        versions: dict[str, str],
        checkpoint: _Checkpoint | None,
    ) -> list[DownloadResult]:
        host = urlsplit(self.base_url).hostname or ""
        slots = asyncio.Semaphore(clamp_workers(self.policy.max_workers, host))

        async with AsyncTransport(self.config) as transport:

            async def one(name: str) -> DownloadResult:
                version = versions.get(name)
                async with slots:
                    try:
                        return await self._download_package(
                            transport, name, version, checkpoint
                        )
                    except Exception as exc:
                        logger.debug("Failed on %s", name, exc_info=True)
                        return DownloadResult(
                            name=name,
                            version=version or "latest",
                            errors=[f"{type(exc).__name__}: {exc}"],
                        )

            return await asyncio.gather(*[one(name) for name in names])

    async def _download_package(
        self,
        transport: AsyncTransport,
        name: str,
        version: str | None,
        checkpoint: _Checkpoint | None = None,
    ) -> DownloadResult:
        canonicalize_name(name, validate=True)  # the name becomes a directory
        if checkpoint and version and checkpoint.is_done(name, version):
            return DownloadResult(name=name, version=version, skipped=["checkpoint"])

        api = AsyncJsonEndpoints(transport, repo_url=f"{self.base_url}/pypi")
        if version:
            data = await api.package_version_json(name, version)
        else:
            data = await api.package_json(name)
        if data is None:
            wanted = version or "latest"
            return DownloadResult(
                name=name,
                version=wanted,
                errors=[f"Package {name!r} (version {wanted}) not found on PyPI"],
            )

        actual = data["info"]["version"]
        if checkpoint and checkpoint.is_done(name, actual):
            return DownloadResult(name=name, version=actual, skipped=["checkpoint"])
        result = await self._download_files(
            transport, name, actual, data.get("urls") or []
        )
        if checkpoint and not result.errors:
            checkpoint.mark_done(result)
        return result

    async def _download_files(
        self,
        transport: AsyncTransport,
        name: str,
        version: str,
        files_data: list[dict[str, Any]],
    ) -> DownloadResult:
        result = DownloadResult(name=name, version=version)
        folder = self.dest_dir / name / version
        wanted = self.policy.file_types

        for file_info in files_data:
            filename = file_info["filename"]
            if Path(filename).name != filename:
                result.errors.append(f"{filename!r}: unsafe file name")
                continue
            dest = folder / filename
            if (
                "all" not in wanted and file_info.get("packagetype") not in wanted
            ) or dest.exists():
                result.skipped.append(filename)
                continue

            sha256 = (file_info.get("digests") or {}).get("sha256")
            if not self.policy.verify_checksums:
                sha256 = None
            folder.mkdir(parents=True, exist_ok=True)
            try:
                await transport.download(file_info["url"], dest, sha256)
                result.files.append(str(dest))
            except ChecksumMismatchError as exc:
                result.checksum_ok = False
                result.errors.append(f"{filename}: {exc}")
            except Exception as exc:
                result.errors.append(f"{filename}: {type(exc).__name__}: {exc}")

        return result
