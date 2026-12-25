# coding=utf-8
"""
Shared pytest fixtures and marker registration.

Integration tests (those that require live network access to PyPI) are
decorated with ``@pytest.mark.integration`` and can be excluded with::

    pytest -m "not integration"
"""

from __future__ import annotations

import pytest

from pypi_librarian import rate_limit, transport
from pypi_librarian.config import HttpConfig


@pytest.fixture(autouse=True)
def isolated_http(tmp_path_factory, monkeypatch):
    """Keep tests off the user's cache and settings, and record sleeps.

    Unit tests do not really wait. Integration tests do: they talk to real servers.
    """
    monkeypatch.setenv(
        "PYPI_LIBRARIAN_CACHE_DIR", str(tmp_path_factory.mktemp("http-cache"))
    )
    monkeypatch.delenv("PYPI_LIBRARIAN_CONTACT", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)


@pytest.fixture(autouse=True)
def sleeps(request, monkeypatch) -> list[float]:
    slept: list[float] = []
    if request.node.get_closest_marker("integration"):
        return slept

    async def fake_async_sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(rate_limit, "_throttles", {})
    monkeypatch.setattr(transport, "_sleep", slept.append)
    monkeypatch.setattr(transport, "_async_sleep", fake_async_sleep)
    return slept


@pytest.fixture()
def fast() -> HttpConfig:
    """No cache, so each request reaches the mock."""
    return HttpConfig(use_cache=False)


# ---------------------------------------------------------------------------
# Fixtures — minimal valid PyPI API payloads for unit tests
# ---------------------------------------------------------------------------


@pytest.fixture()
def sample_release_file_dict() -> dict:
    return {
        "filename": "test_pkg-1.0.0-py3-none-any.whl",
        "url": "https://files.pythonhosted.org/packages/test_pkg-1.0.0-py3-none-any.whl",
        "size": 12345,
        "digests": {"md5": "abc123", "sha256": "def456abc789"},
        "packagetype": "bdist_wheel",
        "python_version": "py3",
        "requires_python": ">=3.10",
        "upload_time": "2024-01-01T00:00:00",
        "yanked": False,
        "yanked_reason": None,
    }


@pytest.fixture()
def sample_info_dict() -> dict:
    return {
        "name": "test-pkg",
        "version": "1.0.0",
        "summary": "A test package",
        "author": "Test Author",
        "author_email": "test@example.com",
        "maintainer": None,
        "maintainer_email": None,
        "license": "MIT",
        "home_page": "https://example.com",
        "project_urls": {"Homepage": "https://example.com"},
        "requires_python": ">=3.10",
        "classifiers": ["License :: OSI Approved :: MIT License"],
        "keywords": "test",
        "description": "Long description here.",
        "description_content_type": "text/plain",
        "requires_dist": ["requests>=2.0"],
        "yanked": False,
        "yanked_reason": None,
    }


@pytest.fixture()
def sample_project_json(sample_info_dict, sample_release_file_dict) -> dict:
    return {
        "info": sample_info_dict,
        "ownership": {
            "organization": None,
            "roles": [{"role": "Owner", "user": "alice"}],
        },
        "urls": [sample_release_file_dict],
    }


@pytest.fixture()
def sample_rss_packages_xml() -> str:
    return """\
<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>PyPI newest packages</title>
    <item>
      <title>mypackage 1.0.0</title>
      <link>https://pypi.org/project/mypackage/</link>
      <description>A shiny new package</description>
      <pubDate>Mon, 01 Jan 2024 12:00:00 GMT</pubDate>
      <guid>https://pypi.org/project/mypackage/</guid>
    </item>
    <item>
      <title>otherpackage 2.3.1</title>
      <link>https://pypi.org/project/otherpackage/</link>
      <description>Another package</description>
      <pubDate>Tue, 02 Jan 2024 08:30:00 GMT</pubDate>
      <guid>https://pypi.org/project/otherpackage/</guid>
    </item>
  </channel>
</rss>"""


@pytest.fixture()
def sample_rss_updates_xml() -> str:
    return """\
<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>PyPI latest updates</title>
    <item>
      <title>requests 2.32.0</title>
      <link>https://pypi.org/project/requests/2.32.0/</link>
      <description>HTTP for Humans</description>
      <pubDate>Wed, 03 Jan 2024 10:00:00 GMT</pubDate>
      <guid>https://pypi.org/project/requests/2.32.0/</guid>
    </item>
  </channel>
</rss>"""


@pytest.fixture()
def sample_simple_json() -> dict:
    """Shape recorded from https://pypi.org/simple/<name>/ (API version 1.4)."""

    def entry(filename: str, **extra) -> dict:
        return {
            "filename": filename,
            "url": f"https://files.pythonhosted.org/packages/{filename}",
            "hashes": {"sha256": "0" * 64},
            "size": 10,
            "upload-time": "2024-01-01T00:00:00.000000Z",
            "requires-python": ">=3.10",
            "yanked": False,
            "core-metadata": False,
            "provenance": None,
            **extra,
        }

    return {
        "meta": {"api-version": "1.4", "_last-serial": 42},
        "name": "test-pkg",
        "project-status": {"status": "active"},
        "versions": ["1.0.0", "0.9", "2.0.0b1"],
        "files": [
            entry("test-pkg-0.9.tar.gz", yanked="broken"),
            entry("test_pkg-1.0.0-py3-none-any.whl"),
            entry("test_pkg-1.0.0.tar.gz"),
            entry("test_pkg-2.0.0b1-py3-none-any.whl"),
        ],
    }
