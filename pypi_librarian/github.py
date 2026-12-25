"""Optional GitHub metadata for a project.

The repository is found from the links in the project's metadata. A token, passed in or
read from ``GITHUB_TOKEN``, raises GitHub's limit from 60 to 5000 requests an hour.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from pypi_librarian.errors import RateLimitedError
from pypi_librarian.models import ProjectInfo
from pypi_librarian.transport import SyncTransport

__all__ = [
    "GitHubInfo",
    "extract_github_repo",
    "fetch_github_info",
    "fetch_github_info_for_project",
]

_GITHUB_API = "https://api.github.com"
_GITHUB_RE = re.compile(
    r"https?://(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:[/?#].*)?$",
    re.IGNORECASE,
)
_NOT_OWNERS = {"sponsors", "orgs", "topics", "marketplace", "apps", "features"}
# Labels most likely to be the project's own repository, best first.
_LABELS = ("source", "source code", "repository", "github", "code", "homepage")


@dataclass(frozen=True)
class GitHubInfo:
    """Public repository metadata fetched from the GitHub REST API."""

    owner: str
    repo: str
    stars: int
    forks: int
    open_issues: int
    last_push: str | None  # ISO 8601, e.g. "2024-03-15T12:00:00Z"
    description: str | None
    archived: bool
    raw: dict[str, Any] = field(default_factory=dict)


def extract_github_repo(urls: Iterable[str | None]) -> tuple[str, str] | None:
    """Return ``(owner, repo)`` from the first URL that is inside a GitHub repository."""
    for url in urls:
        match = _GITHUB_RE.match(url.strip()) if url else None
        if match and match.group(1).lower() not in _NOT_OWNERS:
            return match.group(1), match.group(2)
    return None


def _candidate_urls(info: ProjectInfo) -> list[str | None]:
    def rank(label: str) -> int:
        label = label.lower()
        return _LABELS.index(label) if label in _LABELS else len(_LABELS)

    labelled = sorted(info.project_urls.items(), key=lambda item: rank(item[0]))
    return [info.project_url, *(url for _, url in labelled), info.home_page]


def fetch_github_info(
    owner: str,
    repo: str,
    *,
    token: str | None = None,
    transport: SyncTransport | None = None,
) -> GitHubInfo | None:
    """Fetch repository metadata, or ``None`` if the repository does not exist.

    Raises :class:`~pypi_librarian.errors.RateLimitedError` when GitHub's hourly limit
    is used up.
    """
    transport = transport or SyncTransport()
    headers = {"Accept": "application/vnd.github+json"}
    token = token or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    response = transport.get(f"{_GITHUB_API}/repos/{owner}/{repo}", headers=headers)
    if response.status_code == 404:
        return None
    if (
        response.status_code == 403
        and response.headers.get("x-ratelimit-remaining") == "0"
    ):
        raise RateLimitedError("GitHub rate limit used up; set GITHUB_TOKEN for more")
    response.raise_for_status()
    data: dict[str, Any] = response.json()
    return GitHubInfo(
        owner=owner,
        repo=repo,
        stars=int(data.get("stargazers_count", 0)),
        forks=int(data.get("forks_count", 0)),
        open_issues=int(data.get("open_issues_count", 0)),
        last_push=data.get("pushed_at"),
        description=data.get("description"),
        archived=bool(data.get("archived", False)),
        raw=data,
    )


def fetch_github_info_for_project(
    info: ProjectInfo,
    *,
    token: str | None = None,
    transport: SyncTransport | None = None,
) -> GitHubInfo | None:
    """Find the project's GitHub repository and fetch it. ``None`` if it has none."""
    found = extract_github_repo(_candidate_urls(info))
    if found is None:
        return None
    return fetch_github_info(*found, token=token, transport=transport)
