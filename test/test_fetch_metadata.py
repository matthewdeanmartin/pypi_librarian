"""Incremental metadata folder."""

from __future__ import annotations

import json

import pytest

from pypi_librarian import fetch_metadata
from pypi_librarian.fetch_metadata import FetchMetadata


@pytest.fixture()
def serve(httpx2_mock):
    def add(name: str, serial: int = 1, **extra) -> None:
        httpx2_mock.add_response(
            url=f"https://pypi.org/pypi/{name}/json",
            json={"info": {"name": name}, "last_serial": serial},
            headers={"etag": f'"{name}-{serial}"', "x-pypi-last-serial": str(serial)},
            **extra,
        )

    return add


@pytest.fixture()
def serve_index(httpx2_mock):
    def add(**serials: int) -> None:
        projects = [{"name": n, "_last-serial": s} for n, s in serials.items()]
        httpx2_mock.add_response(
            url="https://pypi.org/simple/",
            json={"meta": {"_last-serial": 9}, "projects": projects},
        )

    return add


def test_names_are_fetched_once_each(tmp_path, serve):
    serve("alpha")
    serve("be-ta")
    assert FetchMetadata(tmp_path).run(["alpha", "Be_Ta", "alpha"]) == 2
    assert json.loads((tmp_path / "be-ta.json").read_text())["last_serial"] == 1


def test_recent_files_make_no_request(tmp_path, serve, httpx2_mock):
    serve("alpha")
    FetchMetadata(tmp_path).run(["alpha"])
    assert FetchMetadata(tmp_path).run(["alpha"]) == 0
    assert len(httpx2_mock.get_requests()) == 1


def test_older_files_are_revalidated(tmp_path, serve, httpx2_mock, monkeypatch):
    serve("alpha")
    FetchMetadata(tmp_path).run(["alpha"])
    monkeypatch.setattr(fetch_metadata, "_FRESH_SECONDS", 0)
    httpx2_mock.add_response(
        status_code=304, match_headers={"If-None-Match": '"alpha-1"'}
    )
    assert FetchMetadata(tmp_path).run(["alpha"]) == 0
    serve("alpha", serial=2)
    assert FetchMetadata(tmp_path).run(["alpha"]) == 1
    assert '"last_serial":2' in (tmp_path / "alpha.json").read_text().replace(" ", "")


def test_whole_index_fetches_only_what_changed(
    tmp_path, serve, serve_index, httpx2_mock
):
    serve_index(alpha=1, beta=2)
    serve("alpha", 1)
    serve("beta", 2)
    assert FetchMetadata(tmp_path).run(everything=True) == 2
    serve_index(alpha=1, beta=5, gamma=6)
    serve("beta", 5)
    serve("gamma", 6)
    before = len(httpx2_mock.get_requests())
    assert FetchMetadata(tmp_path).run(everything=True) == 2
    assert len(httpx2_mock.get_requests()) - before == 3  # index, beta, gamma
    # The later entry for beta supersedes its original serial.
    serve_index(alpha=1, beta=5, gamma=6)
    before = len(httpx2_mock.get_requests())
    assert FetchMetadata(tmp_path).run(everything=True) == 0
    assert len(httpx2_mock.get_requests()) - before == 1  # index only


def test_crawling_everything_must_be_deliberate(tmp_path, httpx2_mock):
    with pytest.raises(ValueError, match="everything=True"):
        FetchMetadata(tmp_path).run()
    assert httpx2_mock.get_requests() == []


def test_limit(tmp_path, serve, serve_index):
    serve_index(alpha=1, beta=1)
    serve("alpha")
    assert FetchMetadata(tmp_path, limit=1).run() == 1


def test_bad_and_missing_names_do_not_stop_the_run(tmp_path, serve, httpx2_mock):
    httpx2_mock.add_response(url="https://pypi.org/pypi/ghost/json", status_code=404)
    httpx2_mock.add_response(url="https://pypi.org/pypi/broken/json", status_code=403)
    serve("alpha")
    assert FetchMetadata(tmp_path).run(["../x", "ghost", "broken", "alpha"]) == 1
    assert [p.name for p in tmp_path.glob("*.json")] == ["alpha.json"]


def test_interrupted_manifest_line_is_ignored(tmp_path, serve):
    (tmp_path / ".pypi_manifest.ndjson").write_text('{"name": "alp\n')
    serve("alpha")
    assert FetchMetadata(tmp_path).run(["alpha"]) == 1


def test_empty(tmp_path):
    assert FetchMetadata(tmp_path).run([]) == 0
