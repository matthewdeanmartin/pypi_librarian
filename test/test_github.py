# coding=utf-8
"""
Unit tests for pypi_librarian.github.

All tests mock HTTP via pytest-httpx2 — no network access required.
"""

from __future__ import annotations

import pytest
from pytest_httpx2 import HTTPXMock

from pypi_librarian.errors import RateLimitedError
from pypi_librarian.github import (
    GitHubInfo,
    extract_github_repo,
    fetch_github_info,
    fetch_github_info_for_project,
)
from pypi_librarian.models import _project_info_from_dict

_REPO_RESPONSE = {
    "id": 12345,
    "name": "requests",
    "full_name": "psf/requests",
    "owner": {"login": "psf"},
    "description": "A simple, yet elegant HTTP library.",
    "stargazers_count": 51000,
    "forks_count": 9000,
    "open_issues_count": 300,
    "pushed_at": "2024-03-01T10:00:00Z",
    "archived": False,
}


# ---------------------------------------------------------------------------
# extract_github_repo
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "urls, expected",
    [
        (["https://github.com/psf/requests"], ("psf", "requests")),
        (["https://github.com/psf/requests/"], ("psf", "requests")),
        (["https://github.com/psf/requests.git"], ("psf", "requests")),
        (["https://github.com/psf/requests/issues"], ("psf", "requests")),
        (["https://www.github.com/psf/requests#readme"], ("psf", "requests")),
        ([None, "https://github.com/psf/requests"], ("psf", "requests")),
        (["https://example.com", "https://github.com/a/b.c"], ("a", "b.c")),
        (["https://github.com/sponsors/alice"], None),
        (["https://github.com/alice"], None),
        ([None, None], None),
        (["https://gitlab.com/psf/requests"], None),
    ],
)
def test_extract_github_repo(urls, expected) -> None:
    assert extract_github_repo(urls) == expected


# ---------------------------------------------------------------------------
# fetch_github_info
# ---------------------------------------------------------------------------


def test_fetch_github_info_success(httpx2_mock: HTTPXMock) -> None:
    httpx2_mock.add_response(
        url="https://api.github.com/repos/psf/requests",
        json=_REPO_RESPONSE,
    )
    info = fetch_github_info("psf", "requests")
    assert isinstance(info, GitHubInfo)
    assert info.owner == "psf"
    assert info.repo == "requests"
    assert info.stars == 51000
    assert info.forks == 9000
    assert info.open_issues == 300
    assert info.last_push == "2024-03-01T10:00:00Z"
    assert info.description == "A simple, yet elegant HTTP library."
    assert info.archived is False


def test_fetch_github_info_not_found(httpx2_mock: HTTPXMock) -> None:
    httpx2_mock.add_response(
        url="https://api.github.com/repos/nobody/no-such-repo",
        status_code=404,
    )
    result = fetch_github_info("nobody", "no-such-repo")
    assert result is None


def test_fetch_github_info_rate_limited(httpx2_mock: HTTPXMock) -> None:
    """Being out of quota must not look like "no such repository"."""
    httpx2_mock.add_response(status_code=403, headers={"x-ratelimit-remaining": "0"})
    with pytest.raises(RateLimitedError, match="GITHUB_TOKEN"):
        fetch_github_info("psf", "requests")


def test_token_is_sent_and_reply_not_cached(httpx2_mock: HTTPXMock) -> None:
    httpx2_mock.add_response(
        json=_REPO_RESPONSE,
        headers={"cache-control": "max-age=60"},
        match_headers={"Authorization": "Bearer example"},
        is_reusable=True,
    )
    fetch_github_info("psf", "requests", token="example")
    fetch_github_info("psf", "requests", token="example")
    assert len(httpx2_mock.get_requests()) == 2


def test_fetch_github_info_archived(httpx2_mock: HTTPXMock) -> None:
    httpx2_mock.add_response(
        url="https://api.github.com/repos/owner/old-lib",
        json={
            **_REPO_RESPONSE,
            "archived": True,
            "name": "old-lib",
            "full_name": "owner/old-lib",
        },
    )
    info = fetch_github_info("owner", "old-lib")
    assert info is not None
    assert info.archived is True


def test_fetch_github_info_raw_preserved(httpx2_mock: HTTPXMock) -> None:
    httpx2_mock.add_response(
        url="https://api.github.com/repos/psf/requests",
        json=_REPO_RESPONSE,
    )
    info = fetch_github_info("psf", "requests")
    assert info is not None
    assert info.raw["id"] == 12345


# ---------------------------------------------------------------------------
# fetch_github_info_for_project
# ---------------------------------------------------------------------------


def _info(**extra):
    return _project_info_from_dict({"name": "x", "version": "1", **extra})


def test_project_without_a_repository() -> None:
    assert fetch_github_info_for_project(_info()) is None
    assert fetch_github_info_for_project(_info(home_page="https://a.example")) is None


def test_project_found_through_source_link(httpx2_mock: HTTPXMock) -> None:
    """requests has no Homepage, only a Source link."""
    httpx2_mock.add_response(
        url="https://api.github.com/repos/psf/requests", json=_REPO_RESPONSE
    )
    urls = {
        "Funding": "https://github.com/other/thing",
        "Source": "https://github.com/psf/requests",
    }
    info = fetch_github_info_for_project(_info(project_urls=urls))
    assert info is not None
    assert info.stars == 51000
