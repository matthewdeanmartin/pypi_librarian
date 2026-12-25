"""Core metadata: the contents of a distribution's ``METADATA`` file."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from packaging.metadata import parse_email

from pypi_librarian.errors import SourceUnavailableError
from pypi_librarian.models import ProjectInfo

__all__ = ["CoreMetadata", "metadata_from_info", "parse_metadata"]


@dataclass(frozen=True)
class CoreMetadata:
    """Metadata for one release.

    ``source`` says where it came from: ``pep658`` (the file PyPI serves beside each
    wheel), ``json`` (the JSON API), ``uv-cache`` or ``pip-cache``.
    """

    name: str
    version: str
    source: str
    summary: str | None = None
    description: str | None = None
    author: str | None = None
    author_email: str | None = None
    maintainer: str | None = None
    maintainer_email: str | None = None
    license: str | None = None
    license_expression: str | None = None
    requires_python: str | None = None
    requires_dist: tuple[str, ...] = ()
    classifiers: tuple[str, ...] = ()
    project_urls: dict[str, str] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict, repr=False)


def parse_metadata(content: bytes, source: str) -> CoreMetadata:
    """Parse a ``METADATA`` or ``PKG-INFO`` file."""
    raw, _unparsed = parse_email(content)
    if "name" not in raw or "version" not in raw:
        raise SourceUnavailableError("Metadata has no Name or Version field")
    return CoreMetadata(
        name=raw["name"],
        version=raw["version"],
        source=source,
        summary=raw.get("summary"),
        description=raw.get("description"),
        author=raw.get("author"),
        author_email=raw.get("author_email"),
        maintainer=raw.get("maintainer"),
        maintainer_email=raw.get("maintainer_email"),
        license=raw.get("license"),
        license_expression=raw.get("license_expression"),
        requires_python=raw.get("requires_python"),
        requires_dist=tuple(raw.get("requires_dist", [])),
        classifiers=tuple(raw.get("classifiers", [])),
        project_urls=dict(raw.get("project_urls", {})),
        raw=dict(raw),
    )


def metadata_from_info(info: ProjectInfo) -> CoreMetadata:
    """Convert the JSON API's ``info`` block, used for releases with no wheel."""
    return CoreMetadata(
        name=info.name,
        version=info.version,
        source="json",
        summary=info.summary,
        description=info.description,
        author=info.author,
        author_email=info.author_email,
        maintainer=info.maintainer,
        maintainer_email=info.maintainer_email,
        license=info.license,
        license_expression=info.license_expression,
        requires_python=info.requires_python,
        requires_dist=info.requires_dist,
        classifiers=info.classifiers,
        project_urls=dict(info.project_urls),
        raw=info.raw,
    )
