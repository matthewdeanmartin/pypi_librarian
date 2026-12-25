"""Sources outside PyPI's APIs, and core metadata parsing."""

from __future__ import annotations

import sys
from types import ModuleType, SimpleNamespace

import pytest

from pypi_librarian.core_metadata import parse_metadata
from pypi_librarian.ecosystems import EcosystemsSource
from pypi_librarian.errors import NotFoundError, SourceUnavailableError
from pypi_librarian.local_cache import LocalCacheSource, pip_cache_dir, uv_cache_dir
from pypi_librarian.warehouses import (
    BigQuerySource,
    ClickHouseSource,
    WarehouseHit,
    _array,
    _tsv,
)

METADATA = b"""\
Metadata-Version: 2.4
Name: Demo_Pkg
Version: 1.10
Summary: A demo
License-Expression: MIT
Requires-Python: >=3.9
Classifier: Framework :: Flask
Project-URL: Source, https://example.com/src
Requires-Dist: flask>=2
Requires-Dist: rich; extra == "cli"

Long text.
"""


def test_parse_metadata():
    found = parse_metadata(METADATA, "pep658")
    assert (found.name, found.version, found.source) == ("Demo_Pkg", "1.10", "pep658")
    assert found.license_expression == "MIT"
    assert found.requires_dist == ("flask>=2", 'rich; extra == "cli"')
    assert found.project_urls == {"Source": "https://example.com/src"}
    assert found.description.strip() == "Long text."


def test_parse_rejects_other_files():
    with pytest.raises(SourceUnavailableError):
        parse_metadata(b"hello", "pep658")


class TestLocalCache:
    @pytest.fixture()
    def cache(self, tmp_path) -> LocalCacheSource:
        for version in ("1.9", "1.10"):
            info = tmp_path / f"uv/archive-v0/id{version}/demo_pkg-{version}.dist-info"
            info.mkdir(parents=True)
            (info / "METADATA").write_bytes(METADATA.replace(b"1.10", version.encode()))
        bodies = tmp_path / "pip/http-v2/a/b"
        bodies.mkdir(parents=True)
        (bodies / "1.body").write_bytes(METADATA.replace(b"Demo_Pkg", b"other"))
        (bodies / "2.body").write_bytes(b"PK\x03\x04 a wheel")
        return LocalCacheSource(tmp_path / "uv", tmp_path / "pip")

    def test_uv_and_pip(self, cache):
        assert cache.projects() == ["demo-pkg", "other"]
        assert cache.get("Demo.Pkg", "1.9").source == "uv-cache"
        assert cache.get("other").source == "pip-cache"

    def test_versions_sort_as_versions(self, cache):
        assert cache.versions("demo-pkg") == ["1.9", "1.10"]
        assert cache.get("demo-pkg").version == "1.10"

    def test_misses(self, cache):
        assert cache.get("absent") is None
        assert cache.get("demo-pkg", "9") is None
        assert cache.versions("absent") == []

    def test_unreadable_entry_is_a_miss(self, cache, tmp_path):
        assert cache.versions("demo-pkg")
        (tmp_path / "uv/archive-v0/id1.9/demo_pkg-1.9.dist-info/METADATA").unlink()
        assert cache.get("demo-pkg", "1.9") is None

    def test_absent_or_disabled_caches(self, tmp_path):
        nowhere = tmp_path / "none"
        assert LocalCacheSource(nowhere, nowhere).projects() == []
        assert LocalCacheSource(use_uv=False, use_pip=False).projects() == []

    def test_directories_can_be_overridden(self, monkeypatch, tmp_path):
        monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "u"))
        monkeypatch.setenv("PIP_CACHE_DIR", str(tmp_path / "p"))
        assert uv_cache_dir() == tmp_path / "u"
        assert pip_cache_dir() == tmp_path / "p"


class TestEcosystems:
    def test_pages_are_followed(self, httpx2_mock):
        def row(name):
            return {"name": name, "maintainers": [{"login": "me", "role": "Owner"}]}

        httpx2_mock.add_response(json=[row(f"p{i}") for i in range(100)])
        httpx2_mock.add_response(json=[{"name": "last", "maintainers": []}])
        found = EcosystemsSource().user_packages("me")
        assert len(found) == 101
        assert found[0] == ("Owner", "p0")
        assert found[-1] == ("", "last")
        assert "page=2" in str(httpx2_mock.get_requests()[1].url)

    def test_unknown_user(self, httpx2_mock):
        httpx2_mock.add_response(status_code=404, json={"error": "not found"})
        with pytest.raises(NotFoundError):
            EcosystemsSource().user_packages("nobody")


class TestClickHouse:
    def test_browse_sends_classifiers_as_a_parameter(self, httpx2_mock):
        httpx2_mock.add_response(
            json={"data": [{"name": "a", "newest": "1", "about": "x"}]}
        )
        assert ClickHouseSource().browse(["A :: B"]) == [WarehouseHit("a", "1", "x")]
        params = httpx2_mock.get_requests()[0].url.params
        assert params["param_classifiers"] == "['A :: B']"
        assert "A :: B" not in params["query"]

    def test_values_are_escaped(self):
        assert _tsv("a\\b\tc\nd") == "a\\\\b\\tc\\nd"
        assert _array(["it's", "]"]) == "['it\\'s',']']"

    def test_answers_are_kept_for_a_day(self, httpx2_mock):
        httpx2_mock.add_response(json={"data": [{"t": "2026-12-20"}]})
        assert ClickHouseSource().freshness() == "2026-12-20"
        assert ClickHouseSource().freshness() == "2026-12-20"

    def test_top_projects(self, httpx2_mock):
        httpx2_mock.add_response(json={"data": [{"project": "boto3", "n": "79"}]})
        assert ClickHouseSource().top_projects(1) == [("boto3", 79)]

    def test_query_mistake_is_reported_and_not_retried(self, httpx2_mock):
        httpx2_mock.add_response(
            status_code=500,
            headers={"x-clickhouse-exception-code": "130"},
            json={"data": [], "exception": "Code: 130. Cannot parse"},
        )
        with pytest.raises(SourceUnavailableError, match="Cannot parse"):
            ClickHouseSource().query("SELECT")

    def test_plain_text_error(self, httpx2_mock):
        httpx2_mock.add_response(status_code=404, text="Code: 81. No database")
        with pytest.raises(SourceUnavailableError, match="No database"):
            ClickHouseSource().query("SELECT 1")

    def test_empty_input(self):
        for bad in ([], "Framework :: Flask", [""]):
            with pytest.raises(ValueError):
                ClickHouseSource().browse(bad)
        with pytest.raises(ValueError):
            ClickHouseSource().search("  ")


class FakeBigQueryClient:
    """Records queries. The SQL itself has not been run against BigQuery."""

    def __init__(self):
        self.queries = []

    def query(self, sql, job_config):
        self.queries.append((sql, job_config))
        rows = [{"name": "a", "version": "1", "summary": None, "t": "now"}]
        return SimpleNamespace(result=lambda: rows)


class TestBigQuery:
    @pytest.fixture()
    def client(self, monkeypatch):
        """Stand in for the optional google-cloud-bigquery package."""
        module = ModuleType("google.cloud.bigquery")
        module.ArrayQueryParameter = lambda *a: a
        module.ScalarQueryParameter = lambda *a: a
        module.QueryJobConfig = lambda **k: k
        cloud = ModuleType("google.cloud")
        cloud.bigquery = module
        monkeypatch.setitem(sys.modules, "google", ModuleType("google"))
        monkeypatch.setitem(sys.modules, "google.cloud", cloud)
        monkeypatch.setitem(sys.modules, "google.cloud.bigquery", module)
        return FakeBigQueryClient()

    def test_queries_use_parameters_and_a_cost_cap(self, client):
        source = BigQuerySource(client, max_bytes_billed=5)
        assert source.browse(["B", "A", "A"]) == [WarehouseHit("a", "1", "")]
        assert source.search("it's", 3) == [WarehouseHit("a", "1", "")]
        assert source.freshness() == "now"
        (_, browse), (sql, search), _ = client.queries
        assert browse["query_parameters"] == [("wanted", "STRING", ["A", "B"])]
        assert ("text", "STRING", "it's") in search["query_parameters"]
        assert "it's" not in sql
        assert all(c["maximum_bytes_billed"] == 5 for _, c in client.queries)

    def test_missing_extra_is_explained(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "google.cloud", None)
        with pytest.raises(SourceUnavailableError, match=r"\[bigquery\]"):
            BigQuerySource()
