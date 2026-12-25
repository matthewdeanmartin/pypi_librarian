"""Checks against the real services, to notice when one changes.

Run with ``make test-live``. Requests are spaced out, so this takes a minute.
"""

from __future__ import annotations

import pytest

from pypi_librarian import (
    BotChallengeError,
    ClickHouseSource,
    NotFoundError,
    Repository,
)

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def shared(tmp_path_factory):
    from pypi_librarian import HttpConfig

    config = HttpConfig(cache_dir=tmp_path_factory.mktemp("live-cache"))
    repo = Repository(config=config)
    yield repo
    repo.close()


def test_project(shared):
    project = shared.get_project("requests")
    assert project.name == "requests"
    assert len(project.releases) > 100
    assert project.ownership.roles


def test_missing_project(shared):
    with pytest.raises(NotFoundError):
        shared.get_project("this-package-absolutely-does-not-exist-xyz-abc-123")


@pytest.mark.parametrize(
    "name, version, source", [("six", "1.17.0", "pep658"), ("docopt", "0.6.2", "json")]
)
def test_core_metadata(shared, name, version, source):
    found = shared.get_core_metadata(name, version)
    assert (found.version, found.source) == (version, source)


def test_index(shared):
    index = shared.get_index()
    assert len(index.projects) > 500_000
    assert index.changed_since(index.last_serial - 500)


def test_feeds(shared):
    assert shared.newest_packages()[0].link
    assert shared.latest_updates()[0].title
    assert shared.project_updates("requests")


def test_xmlrpc_until_pypi_switches_it_off(shared):
    last = shared.xmlrpc.changelog_last_serial()
    assert next(shared.iter_changes(last - 100)).serial > last - 100
    assert shared.get_user("matthewdeanmartin").packages


def test_ecosystems(shared):
    assert shared.get_user("matthewdeanmartin", source="ecosystems").packages


def test_clickhouse(shared):
    source = ClickHouseSource(shared._transport)
    assert source.freshness() > "2026"
    assert len(source.browse(["Framework :: Flask", "Topic :: Database"])) > 20
    assert source.search("requests", limit=1)[0].name.lower() == "requests"
    tricky = "it's \\ a\ttab]"
    sql = "SELECT {a:Array(String)} AS a"
    from pypi_librarian.warehouses import _array

    assert source.query(sql, param_a=_array([tricky])) == [{"a": [tricky]}]


def test_enrichment(shared):
    assert shared.get_download_stats("requests").last_month > 1_000_000
    assert shared.get_github_info("requests").repo == "requests"


def test_user_pages_are_still_challenged(shared):
    """If this fails, PyPI may have dropped the bot protection."""
    with pytest.raises(BotChallengeError):
        shared._transport.get("https://pypi.org/user/matthewdeanmartin/")
