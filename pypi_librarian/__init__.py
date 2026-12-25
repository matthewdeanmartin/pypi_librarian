# coding=utf-8
"""
pypi_librarian — a library for querying and downloading PyPI package metadata.

Quick start::

    from pypi_librarian import Repository

    repo = Repository()
    project = repo.get_project("requests")
    print(project.info.version)
"""

from pypi_librarian._version import __version__ as __version__
from pypi_librarian.class_repo import Repository as Repository
from pypi_librarian.config import HttpConfig as HttpConfig
from pypi_librarian.core_metadata import CoreMetadata as CoreMetadata
from pypi_librarian.download import Downloader as Downloader
from pypi_librarian.download import DownloadPolicy as DownloadPolicy
from pypi_librarian.download import DownloadResult as DownloadResult
from pypi_librarian.errors import BotChallengeError as BotChallengeError
from pypi_librarian.errors import ChecksumMismatchError as ChecksumMismatchError
from pypi_librarian.errors import NotFoundError as NotFoundError
from pypi_librarian.errors import PypiLibrarianError as PypiLibrarianError
from pypi_librarian.errors import RateLimitedError as RateLimitedError
from pypi_librarian.errors import RemovedApiError as RemovedApiError
from pypi_librarian.errors import SourceUnavailableError as SourceUnavailableError
from pypi_librarian.github import GitHubInfo as GitHubInfo
from pypi_librarian.health import HealthScore as HealthScore
from pypi_librarian.local_cache import LocalCacheSource as LocalCacheSource
from pypi_librarian.models import NewPackage as NewPackage
from pypi_librarian.models import NewRelease as NewRelease
from pypi_librarian.models import Ownership as Ownership
from pypi_librarian.models import Package as Package
from pypi_librarian.models import Project as Project
from pypi_librarian.models import ProjectInfo as ProjectInfo
from pypi_librarian.models import Release as Release
from pypi_librarian.models import ReleaseFile as ReleaseFile
from pypi_librarian.models import User as User
from pypi_librarian.pypistats import DownloadStats as DownloadStats
from pypi_librarian.simple_endpoints import IndexSnapshot as IndexSnapshot
from pypi_librarian.simple_endpoints import SimpleProject as SimpleProject
from pypi_librarian.warehouses import BigQuerySource as BigQuerySource
from pypi_librarian.warehouses import ClickHouseSource as ClickHouseSource
from pypi_librarian.warehouses import WarehouseHit as WarehouseHit
from pypi_librarian.xmlrpc_compat import XmlRpcCompat as XmlRpcCompat
from pypi_librarian.xmlrpc_endpoints import ChangeEvent as ChangeEvent

__all__ = [
    "__version__",
    "HttpConfig",
    "CoreMetadata",
    "BotChallengeError",
    "ChecksumMismatchError",
    "NotFoundError",
    "PypiLibrarianError",
    "RateLimitedError",
    "RemovedApiError",
    "SourceUnavailableError",
    "LocalCacheSource",
    "Ownership",
    "IndexSnapshot",
    "SimpleProject",
    "BigQuerySource",
    "ClickHouseSource",
    "WarehouseHit",
    "XmlRpcCompat",
    "ChangeEvent",
    "DownloadPolicy",
    "DownloadResult",
    "DownloadStats",
    "Downloader",
    "GitHubInfo",
    "HealthScore",
    "NewPackage",
    "NewRelease",
    "Package",
    "Project",
    "ProjectInfo",
    "Release",
    "ReleaseFile",
    "Repository",
    "User",
]
