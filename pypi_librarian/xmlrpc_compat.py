"""Drop-in stand-ins for the XML-RPC methods PyPI has removed.

Code written for ``xmlrpc.client.ServerProxy("https://pypi.org/pypi")`` can use
:class:`XmlRpcCompat` instead. Methods keep their old names and return shapes. Removed
ones are answered by the current APIs; those PyPI still serves are passed through.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NoReturn

from pypi_librarian.errors import NotFoundError, RemovedApiError

if TYPE_CHECKING:
    from pypi_librarian.class_repo import Repository
    from pypi_librarian.warehouses import MetadataWarehouse

__all__ = ["XmlRpcCompat"]


class XmlRpcCompat:
    """The old XML-RPC interface on top of a :class:`Repository`.

    Args:
        repo: Where to send requests.
        warehouse: Source for ``browse`` and ``search``: ``"clickhouse"``,
            ``"bigquery"`` or a warehouse object. Both are outside pypi.org, so
            nothing is sent to them unless you choose one.
    """

    def __init__(
        self, repo: Repository, warehouse: str | MetadataWarehouse | None = None
    ) -> None:
        self._repo = repo
        self._warehouse = warehouse

    # -- still served by PyPI ------------------------------------------------

    def user_packages(self, user: str) -> list[list[str]]:
        """``[[role, project], ...]``"""
        return [list(pair) for pair in self._repo.xmlrpc.user_packages(user)]

    def package_roles(self, name: str) -> list[list[str]]:
        """``[[role, user], ...]``"""
        return [list(pair) for pair in self._repo.xmlrpc.package_roles(name)]

    def changelog_last_serial(self) -> int:
        """Serial of the newest change."""
        return self._repo.xmlrpc.changelog_last_serial()

    def changelog_since_serial(self, serial: int) -> list[list[Any]]:
        """``[[name, version, timestamp, action, serial], ...]``"""
        return [
            [e.name, e.version, e.timestamp, e.action, e.serial]
            for e in self._repo.xmlrpc.changelog_since_serial(serial)
        ]

    # -- removed by PyPI, or better served elsewhere ---------------------------

    def list_packages_with_serial(self) -> dict[str, int]:
        """``{project: serial}``, from the Index API because that can be cached."""
        return self._repo.get_index().projects

    def list_packages(self) -> list[str]:
        """Every project name."""
        return list(self._repo.get_index().projects)

    def package_releases(self, name: str, show_hidden: bool = False) -> list[str]:
        """Versions, newest first. Fully yanked ones only with *show_hidden*."""
        try:
            releases = self._repo.get_simple_project(name).releases()
        except NotFoundError:
            return []
        return [
            r.version
            for r in reversed(releases)
            if show_hidden or any(not f.yanked for f in r.files)
        ]

    def release_urls(self, name: str, version: str) -> list[dict[str, Any]]:
        """File details for one release. An unknown release gives an empty list."""
        try:
            return [f.raw for f in self._repo.get_package(name, version).files]
        except NotFoundError:
            return []

    def release_data(self, name: str, version: str) -> dict[str, Any]:
        """Metadata for one release. An unknown release gives an empty dict."""
        try:
            return self._repo.get_package(name, version).info.raw
        except NotFoundError:
            return {}

    package_urls = release_urls
    package_data = release_data

    def browse(self, classifiers: list[str]) -> list[list[str]]:
        """``[[project, version], ...]`` with all *classifiers*.

        Lists each project once, at its newest matching version. PyPI used to list
        every matching version.
        """
        hits = self._repo.browse(classifiers, source=self._chosen("browse"))
        return [[hit.name, hit.version] for hit in hits]

    def search(self, spec: dict[str, Any], operator: str = "and") -> list[dict]:
        """Search by ``name`` or ``summary`` text. Other fields are not supported."""
        terms = {v if isinstance(v, str) else " ".join(v) for v in spec.values()}
        if set(spec) - {"name", "summary"} or len(terms) != 1:
            raise RemovedApiError(
                "Only one text, matched against name and summary, can be searched"
            )
        if operator == "and" and len(spec) > 1:
            raise RemovedApiError('Matching name AND summary is gone; use "or"')
        hits = self._repo.search(terms.pop(), source=self._chosen("search"))
        return [
            {"name": h.name, "version": h.version, "summary": h.summary} for h in hits
        ]

    def _chosen(self, method: str) -> str | MetadataWarehouse:
        if self._warehouse is None:
            raise RemovedApiError(
                f"PyPI removed XML-RPC {method}. Pass warehouse='clickhouse' or "
                "warehouse='bigquery' to answer it from an outside dataset."
            )
        return self._warehouse

    # -- gone --------------------------------------------------------------------

    def changelog(self, *_args: Any) -> NoReturn:
        """Removed. Use :meth:`changelog_since_serial`."""
        raise RemovedApiError("changelog is gone; use changelog_since_serial")

    def updated_releases(self, *_args: Any) -> NoReturn:
        """Removed. Use :meth:`changelog_since_serial`."""
        raise RemovedApiError("updated_releases is gone; use changelog_since_serial")

    def top_packages(self, *_args: Any) -> NoReturn:
        """Removed. Use :meth:`ClickHouseSource.top_projects`."""
        raise RemovedApiError("top_packages is gone; use ClickHouseSource.top_projects")

    def release_downloads(self, *_args: Any) -> NoReturn:
        """Removed. Use :meth:`Repository.get_download_stats`."""
        raise RemovedApiError("release_downloads is gone; use get_download_stats")
