"""
Repository — the primary entry point for querying PyPI.

Typical usage::

    from pypi_librarian import Repository

    repo = Repository()
    project = repo.get_project("requests")
    print(project.info.version)

    for release in project.releases:
        print(release.version, len(release.files))
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from urllib.parse import urlsplit

from pypi_librarian.config import DEFAULT_WORKERS, HttpConfig, clamp_workers
from pypi_librarian.core_metadata import (
    CoreMetadata,
    metadata_from_info,
    parse_metadata,
)
from pypi_librarian.download import Downloader, DownloadPolicy, DownloadResult
from pypi_librarian.ecosystems import EcosystemsSource
from pypi_librarian.errors import NotFoundError
from pypi_librarian.fetch_metadata import FetchMetadata
from pypi_librarian.github import GitHubInfo, fetch_github_info_for_project
from pypi_librarian.health import HealthScore, score_project
from pypi_librarian.json_endpoints import AsyncJsonEndpoints, JsonEndpoints
from pypi_librarian.local_cache import LocalCacheSource
from pypi_librarian.models import (
    NewPackage,
    NewRelease,
    Ownership,
    Package,
    Project,
    Release,
    User,
    _package_from_json,
    _project_from_json,
)
from pypi_librarian.pypistats import DownloadStats, fetch_download_stats
from pypi_librarian.rss_endpoints import RssEndpoints
from pypi_librarian.simple_endpoints import (
    AsyncSimpleEndpoints,
    IndexSnapshot,
    SimpleEndpoints,
    SimpleProject,
)
from pypi_librarian.transport import AsyncTransport, SyncTransport
from pypi_librarian.utils import run_async
from pypi_librarian.warehouses import (
    BigQuerySource,
    ClickHouseSource,
    MetadataWarehouse,
    WarehouseHit,
)
from pypi_librarian.xmlrpc_endpoints import ChangeEvent, XmlRpcEndpoints

__all__ = ["Repository"]


class Repository:
    """
    Access PyPI data.

    Requests go only to *base_url* unless a method says otherwise. Methods that use an
    outside service take a ``source`` argument naming it, or say so in their name.

    Args:
        base_url: Root URL of the package index. Can be a compatible mirror.
        max_concurrency: Concurrent requests for bulk operations. The default is 1,
            as PyPI asks. Public hosts allow at most 4.
        config: HTTP settings: contact, rate, cache and retries.
        local_cache: Local uv and pip caches to consult, for the methods that can.
    """

    def __init__(
        self,
        base_url: str = "https://pypi.org",
        max_concurrency: int = DEFAULT_WORKERS,
        config: HttpConfig | None = None,
        local_cache: LocalCacheSource | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        host = urlsplit(self.base_url).hostname or ""
        self.max_concurrency = clamp_workers(max_concurrency, host)
        self.config = config or HttpConfig()
        self.local_cache = local_cache or LocalCacheSource()
        self._transport = SyncTransport(self.config)
        self._json = JsonEndpoints(f"{self.base_url}/pypi", self._transport)
        self._simple = SimpleEndpoints(self.base_url, self._transport)
        self._rss = RssEndpoints(self.base_url, self._transport)
        self.xmlrpc = XmlRpcEndpoints(self.base_url, self._transport)

    def close(self) -> None:
        """Close open connections."""
        self._transport.close()

    # ------------------------------------------------------------------
    # One project
    # ------------------------------------------------------------------

    def get_project(self, name: str) -> Project:
        """
        Fetch a project's latest metadata. Its ``releases`` are fetched on first use.

        Raises:
            NotFoundError: if the project does not exist (also a ``ValueError``).
        """
        data = self._json.package_json(name)
        if data is None:
            raise NotFoundError(f"Package {name!r} not found on PyPI")
        return _project_from_json(data, self._release_loader(name))

    def get_package(self, name: str, version: str) -> Package:
        """
        Fetch metadata and files for one release.

        Raises:
            NotFoundError: if the project or version does not exist.
        """
        if not version:
            raise ValueError("Version required")
        data = self._json.package_version_json(name, version)
        if data is None:
            raise NotFoundError(
                f"Package {name!r} version {version!r} not found on PyPI"
            )
        return _package_from_json(data)

    def get_simple_project(self, name: str) -> SimpleProject:
        """Fetch a project's files, versions and status from the Index API."""
        return self._simple.project(name)

    def get_ownership(self, name: str) -> Ownership:
        """Return the users and organization that can publish *name*."""
        ownership = self.get_project(name).ownership
        if ownership is None:
            raise NotFoundError(f"{self.base_url} does not publish ownership")
        return ownership

    def get_core_metadata(
        self, name: str, version: str | None = None, *, use_local_cache: bool = False
    ) -> CoreMetadata:
        """
        Fetch the core metadata of one release, the cheapest way available.

        For releases with a wheel this is the small ``METADATA`` file on PyPI's file
        CDN, checked against its published hash. Others use the JSON API.

        Args:
            name: Project name.
            version: Version, or ``None`` for the latest.
            use_local_cache: Look in this machine's uv and pip caches first. With a
                *version* they hold, no request is made at all.
        """
        if use_local_cache and version:
            cached = self.local_cache.get(name, version)
            if cached:
                return cached

        project = self._simple.project(name)
        if version is None:
            version = project.latest_version()
        if version and use_local_cache:
            cached = self.local_cache.get(name, version)
            if cached:
                return cached
        for release in project.releases():
            if release.version != version:
                continue
            for file in release.files:
                content = self._simple.metadata(file)
                if content is not None:
                    return parse_metadata(content, "pep658")
        if version is None:
            raise NotFoundError(f"Package {name!r} has no releases")
        return metadata_from_info(self.get_package(name, version).info)

    def _release_loader(self, name: str) -> Callable[[], list[Release]]:
        return lambda: self._simple.project(name).releases()

    # ------------------------------------------------------------------
    # The whole index, and what changed
    # ------------------------------------------------------------------

    def get_index(self) -> IndexSnapshot:
        """
        Fetch every project name and serial in one cacheable request.

        Keep ``last_serial``, and next time ask the new snapshot for
        ``changed_since(last_serial)``.
        """
        return self._simple.index()

    def get_all_package_names(self) -> Iterator[str]:
        """Yield every project name on the index."""
        yield from self._simple.index().projects

    async def get_all_package_names_async(self) -> AsyncIterator[str]:
        """Yield every project name on the index (async)."""
        async with AsyncTransport(self.config) as transport:
            index = await AsyncSimpleEndpoints(transport, self.base_url).index()
        for name in index.projects:
            yield name

    def iter_changes(self, serial: int) -> Iterator[ChangeEvent]:
        """
        Yield every event since *serial* from PyPI's change journal (XML-RPC).

        This has more detail than :meth:`get_index`, such as each file added and each
        role changed, but it cannot be cached. Use it only if you need that detail.
        """
        return self.xmlrpc.iter_changes(serial)

    def newest_packages(self, count: int = 40) -> list[NewPackage]:
        """Return recently created projects from the RSS feed."""
        return self._rss.newest_packages()[:count]

    def latest_updates(self, count: int = 100) -> list[NewRelease]:
        """Return recent releases of any project from the RSS feed."""
        return self._rss.latest_updates()[:count]

    def project_updates(self, name: str) -> list[NewRelease]:
        """Return recent releases of one project from its RSS feed."""
        return self._rss.project_releases(name)

    # ------------------------------------------------------------------
    # Users
    # ------------------------------------------------------------------

    def get_user(self, name: str, *, source: str = "xmlrpc") -> User:
        """
        Fetch the projects a user maintains.

        Args:
            name: PyPI username.
            source: ``"xmlrpc"`` asks PyPI, through a method it plans to retire.
                ``"ecosystems"`` asks the third-party https://ecosyste.ms instead.

        An unknown user gives an empty list from PyPI, which cannot tell the
        difference, and raises :class:`NotFoundError` from ecosyste.ms.
        """
        if not name:
            raise ValueError("User name required")
        if source == "xmlrpc":
            pairs = self.xmlrpc.user_packages(name)
        elif source == "ecosystems":
            pairs = EcosystemsSource(self._transport).user_packages(name)
        else:
            raise ValueError(f"Unknown user source {source!r}")
        roles = {project: role for role, project in pairs}
        return User(name=name, packages=list(roles), roles=roles)

    def project_names_by_user(self, name: str, *, source: str = "xmlrpc") -> list[str]:
        """Return the names of the projects *name* maintains."""
        return self.get_user(name, source=source).packages

    def projects_by_user(self, name: str, *, source: str = "xmlrpc") -> list[Project]:
        """Return full projects for a user. Makes one request per project."""
        return self.get_many_projects(self.project_names_by_user(name, source=source))

    # ------------------------------------------------------------------
    # Search, using datasets outside pypi.org
    # ------------------------------------------------------------------

    def browse(
        self, classifiers: Sequence[str], *, source: str | MetadataWarehouse
    ) -> list[WarehouseHit]:
        """
        Find projects with a release that has *all* the classifiers.

        PyPI removed its own method for this. *source* is required, because your
        query goes to that service: ``"clickhouse"`` (free, no account, days behind),
        ``"bigquery"`` (PyPI's official dataset, needs a Google Cloud account) or a
        configured warehouse object.
        """
        return self._warehouse(source).browse(classifiers)

    def search(
        self, text: str, *, source: str | MetadataWarehouse, limit: int = 100
    ) -> list[WarehouseHit]:
        """Find projects whose name or summary contains *text*. See :meth:`browse`."""
        return self._warehouse(source).search(text, limit)

    def _warehouse(self, source: str | MetadataWarehouse) -> MetadataWarehouse:
        if not isinstance(source, str):
            return source
        if source == "clickhouse":
            return ClickHouseSource(self._transport)
        if source == "bigquery":
            return BigQuerySource()
        raise ValueError(f"Unknown warehouse {source!r}")

    # ------------------------------------------------------------------
    # Bulk queries
    # ------------------------------------------------------------------

    async def get_many_projects_async(self, names: list[str]) -> list[Project]:
        """
        Fetch several projects, in the order given.

        Names not on PyPI are left out, so the result can be shorter than *names*.
        """
        slots = asyncio.Semaphore(self.max_concurrency)
        async with AsyncTransport(self.config) as transport:
            api = AsyncJsonEndpoints(transport, f"{self.base_url}/pypi")

            async def fetch(name: str) -> Project | None:
                async with slots:
                    data = await api.package_json(name)
                if data is None:
                    return None
                return _project_from_json(data, self._release_loader(name))

            found = await asyncio.gather(*[fetch(name) for name in names])
        return [project for project in found if project is not None]

    def get_many_projects(self, names: list[str]) -> list[Project]:
        """Sync wrapper for :meth:`get_many_projects_async`."""
        return run_async(self.get_many_projects_async(names))

    async def get_many_packages_async(
        self, items: list[tuple[str, str]]
    ) -> list[Package]:
        """Fetch several ``(name, version)`` releases. Unknown ones are left out."""
        slots = asyncio.Semaphore(self.max_concurrency)
        async with AsyncTransport(self.config) as transport:
            api = AsyncJsonEndpoints(transport, f"{self.base_url}/pypi")

            async def fetch(name: str, version: str) -> Package | None:
                async with slots:
                    data = await api.package_version_json(name, version)
                return None if data is None else _package_from_json(data)

            found = await asyncio.gather(*[fetch(n, v) for n, v in items])
        return [package for package in found if package is not None]

    def get_many_packages(self, items: list[tuple[str, str]]) -> list[Package]:
        """Sync wrapper for :meth:`get_many_packages_async`."""
        return run_async(self.get_many_packages_async(items))

    # ------------------------------------------------------------------
    # Files on disk
    # ------------------------------------------------------------------

    def download(
        self,
        name: str,
        version: str | None = None,
        dest_dir: str = ".",
        policy: DownloadPolicy | None = None,
    ) -> DownloadResult:
        """Download one release's files, from the latest version by default."""
        return self._downloader(dest_dir, policy).download_one_sync(name, version)

    def download_many(
        self,
        names: list[str],
        dest_dir: str = ".",
        policy: DownloadPolicy | None = None,
        resume: bool = False,
    ) -> list[DownloadResult]:
        """Download several projects. *resume* skips what an earlier run finished."""
        downloader = self._downloader(dest_dir, policy)
        if resume:
            return downloader.go_or_resume_sync(names)
        return downloader.download_many_sync(names)

    def _downloader(self, dest_dir: str, policy: DownloadPolicy | None) -> Downloader:
        policy = policy or DownloadPolicy(max_workers=self.max_concurrency)
        return Downloader(dest_dir, policy, self.base_url, self.config)

    def fetch_metadata(
        self,
        dest_dir: str = "metadata",
        names: list[str] | None = None,
        limit: int = 0,
        everything: bool = False,
    ) -> int:
        """
        Save or refresh one JSON metadata file per project.

        See :class:`~pypi_librarian.fetch_metadata.FetchMetadata`. Returns the number
        of files written.
        """
        fetcher = FetchMetadata(
            dest_dir, limit, self.max_concurrency, self.base_url, self.config
        )
        return fetcher.run(names, everything=everything)

    # ------------------------------------------------------------------
    # Enrichment from pypistats.org and GitHub
    # ------------------------------------------------------------------

    def get_download_stats(self, name: str) -> DownloadStats | None:
        """Fetch recent download counts from pypistats.org, or ``None`` if unknown."""
        return fetch_download_stats(name, transport=self._transport)

    def get_github_info(
        self, name: str, *, token: str | None = None
    ) -> GitHubInfo | None:
        """
        Fetch metadata for the project's GitHub repository.

        Returns ``None`` if the project links to no repository, or a missing one.
        *token* falls back to the ``GITHUB_TOKEN`` environment variable.
        """
        return self._github_info(self.get_project(name), token)

    def _github_info(self, project: Project, token: str | None) -> GitHubInfo | None:
        return fetch_github_info_for_project(
            project.info, token=token, transport=self._transport
        )

    def health_score(
        self,
        name: str,
        *,
        include_downloads: bool = True,
        include_github: bool = True,
        github_token: str | None = None,
    ) -> HealthScore:
        """
        Score a project's health from 0.0 to 1.0.

        Args:
            name: Project name.
            include_downloads: Count downloads, from pypistats.org.
            include_github: Count repository activity, from GitHub.
            github_token: Falls back to ``GITHUB_TOKEN``.
        """
        project = self.get_project(name)
        return self.score(
            project,
            stats=self.get_download_stats(name) if include_downloads else None,
            github=self._github_info(project, github_token) if include_github else None,
        )

    @staticmethod
    def score(
        project: Project,
        stats: DownloadStats | None = None,
        github: GitHubInfo | None = None,
    ) -> HealthScore:
        """Score a project you already fetched, with any enrichment you have."""
        uploads = [
            f.upload_time for r in project.releases for f in r.files if f.upload_time
        ]
        return score_project(project.info, uploads, stats=stats, github=github)
