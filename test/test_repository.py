"""Repository, the main entry point, and the XML-RPC stand-in."""

from __future__ import annotations

import hashlib

import pytest

from pypi_librarian import HttpConfig, Repository, XmlRpcCompat
from pypi_librarian.errors import NotFoundError, RemovedApiError
from pypi_librarian.local_cache import LocalCacheSource
from pypi_librarian.models import Ownership
from pypi_librarian.warehouses import WarehouseHit

JSON = "https://pypi.org/pypi/test-pkg/json"
RELEASE = "https://pypi.org/pypi/test-pkg/1.0.0/json"
SIMPLE = "https://pypi.org/simple/test-pkg/"
METADATA = b"Metadata-Version: 2.1\nName: test-pkg\nVersion: 1.0.0\n"


class FakeWarehouse:
    def browse(self, classifiers):
        return [WarehouseHit("a", "1", "about " + classifiers[0])]

    def search(self, text, limit=100):
        return [WarehouseHit(text, "1", "s")]

    def freshness(self):
        return "now"


@pytest.fixture()
def repo(tmp_path) -> Repository:
    nowhere = tmp_path / "none"
    return Repository(local_cache=LocalCacheSource(nowhere, nowhere))


class TestProjects:
    def test_releases_cost_nothing_until_used(
        self, repo, httpx2_mock, sample_project_json, sample_simple_json
    ):
        httpx2_mock.add_response(url=JSON, json=sample_project_json)
        project = repo.get_project("test-pkg")
        assert project.info.version == "1.0.0"
        assert len(httpx2_mock.get_requests()) == 1
        httpx2_mock.add_response(url=SIMPLE, json=sample_simple_json)
        assert [r.version for r in project.releases] == ["0.9", "1.0.0", "2.0.0b1"]

    def test_not_found(self, repo, httpx2_mock):
        httpx2_mock.add_response(status_code=404, is_reusable=True)
        with pytest.raises(NotFoundError):
            repo.get_project("test-pkg")
        with pytest.raises(ValueError):  # what callers caught before
            repo.get_package("test-pkg", "1")

    def test_empty_arguments(self, repo):
        for call in (
            lambda: repo.get_project(""),
            lambda: repo.get_package("x", ""),
            lambda: repo.get_user(""),
        ):
            with pytest.raises(ValueError):
                call()

    def test_ownership(self, repo, httpx2_mock, sample_project_json):
        httpx2_mock.add_response(url=JSON, json=sample_project_json)
        assert repo.get_ownership("test-pkg") == Ownership(None, (("Owner", "alice"),))

    def test_many_keeps_order_and_drops_unknown(
        self, repo, httpx2_mock, sample_project_json
    ):
        httpx2_mock.add_response(url=JSON, json=sample_project_json)
        httpx2_mock.add_response(url="https://pypi.org/pypi/no/json", status_code=404)
        assert [p.name for p in repo.get_many_projects(["no", "test-pkg"])] == [
            "test-pkg"
        ]

    def test_many_packages(self, repo, httpx2_mock, sample_project_json):
        httpx2_mock.add_response(url=RELEASE, json=sample_project_json)
        (package,) = repo.get_many_packages([("test-pkg", "1.0.0")])
        assert package.version == "1.0.0"


class TestCoreMetadata:
    def test_wheel_metadata_file_is_preferred(
        self, repo, httpx2_mock, sample_simple_json
    ):
        wheel = sample_simple_json["files"][1]
        wheel["core-metadata"] = {"sha256": hashlib.sha256(METADATA).hexdigest()}
        httpx2_mock.add_response(url=SIMPLE, json=sample_simple_json)
        httpx2_mock.add_response(url=wheel["url"] + ".metadata", content=METADATA)
        found = repo.get_core_metadata("test-pkg")
        assert (found.version, found.source) == ("1.0.0", "pep658")

    def test_sdist_only_release_falls_back_to_json(
        self, repo, httpx2_mock, sample_simple_json, sample_project_json
    ):
        httpx2_mock.add_response(url=SIMPLE, json=sample_simple_json)
        httpx2_mock.add_response(url=RELEASE, json=sample_project_json)
        found = repo.get_core_metadata("test-pkg", "1.0.0")
        assert found.source == "json"
        assert found.requires_dist == ("requests>=2.0",)

    def test_local_cache_needs_no_network(self, tmp_path, httpx2_mock):
        info = tmp_path / "uv/archive-v0/x/test_pkg-1.0.0.dist-info"
        info.mkdir(parents=True)
        (info / "METADATA").write_bytes(METADATA)
        cache = LocalCacheSource(tmp_path / "uv", tmp_path / "none")
        found = Repository(local_cache=cache).get_core_metadata(
            "test-pkg", "1.0.0", use_local_cache=True
        )
        assert found.source == "uv-cache"
        assert httpx2_mock.get_requests() == []

    def test_no_releases(self, repo, httpx2_mock):
        httpx2_mock.add_response(json={"meta": {}, "files": [], "versions": []})
        with pytest.raises(NotFoundError):
            repo.get_core_metadata("test-pkg")


class TestMirror:
    def test_every_official_api_uses_the_base_url(
        self, httpx2_mock, sample_rss_packages_xml
    ):
        base = "https://mirror.example"
        index = {"meta": {}, "projects": [{"name": "a"}]}
        httpx2_mock.add_response(url=f"{base}/simple/", json=index)
        httpx2_mock.add_response(
            url=f"{base}/rss/packages.xml", text=sample_rss_packages_xml
        )
        repo = Repository(base_url=base + "/")
        assert list(repo.get_all_package_names()) == ["a"]
        assert len(repo.newest_packages(count=1)) == 1
        assert repo.xmlrpc.rpc_url == f"{base}/pypi"

    async def test_async_names(self, httpx2_mock):
        httpx2_mock.add_response(json={"meta": {}, "projects": [{"name": "a"}]})
        names = [n async for n in Repository().get_all_package_names_async()]
        assert names == ["a"]


class TestUsers:
    def test_pypi_is_the_default(self, repo, monkeypatch):
        monkeypatch.setattr(
            repo.xmlrpc, "user_packages", lambda _: [("Owner", "a"), ("Owner", "b")]
        )
        user = repo.get_user("me")
        assert user.packages == ["a", "b"]
        assert user.roles["a"] == "Owner"

    def test_ecosystems(self, repo, httpx2_mock):
        httpx2_mock.add_response(json=[{"name": "a", "maintainers": []}])
        assert repo.project_names_by_user("me", source="ecosystems") == ["a"]
        assert httpx2_mock.get_requests()[0].url.host == "packages.ecosyste.ms"

    def test_unknown_source(self, repo):
        with pytest.raises(ValueError):
            repo.get_user("me", source="tea leaves")


class TestSearch:
    def test_outside_source_must_be_named(self, repo):
        with pytest.raises(TypeError):
            repo.browse(["x"])
        with pytest.raises(ValueError):
            repo.search("x", source="nope")

    def test_custom_warehouse(self, repo):
        assert repo.browse(["x"], source=FakeWarehouse())[0].summary == "about x"

    def test_clickhouse(self, repo, httpx2_mock):
        httpx2_mock.add_response(json={"data": []})
        assert repo.search("x", source="clickhouse") == []


class TestHealth:
    def test_score_uses_every_source(
        self, repo, httpx2_mock, sample_project_json, sample_simple_json
    ):
        sample_project_json["info"]["project_urls"] = {
            "Source": "https://github.com/a/b"
        }
        httpx2_mock.add_response(url=JSON, json=sample_project_json)
        httpx2_mock.add_response(url=SIMPLE, json=sample_simple_json)
        httpx2_mock.add_response(
            url="https://pypistats.org/api/packages/test-pkg/recent",
            json={"data": {"last_day": 1, "last_week": 2, "last_month": 3}},
        )
        httpx2_mock.add_response(
            url="https://api.github.com/repos/a/b", json={"pushed_at": "2099-01-01"}
        )
        parts = repo.health_score("test-pkg").components
        assert parts["download_trend"] > 0
        assert parts["github_active"] > 0


class TestCompat:
    def test_removed_methods_are_answered(
        self, repo, httpx2_mock, sample_simple_json, sample_project_json
    ):
        old = XmlRpcCompat(repo)
        httpx2_mock.add_response(url=SIMPLE, json=sample_simple_json, is_reusable=True)
        httpx2_mock.add_response(
            url=RELEASE, json=sample_project_json, is_reusable=True
        )
        assert old.package_releases("test-pkg") == ["2.0.0b1", "1.0.0"]
        assert old.package_releases("test-pkg", True)[-1] == "0.9"
        assert old.release_data("test-pkg", "1.0.0")["license"] == "MIT"
        assert old.release_urls("test-pkg", "1.0.0")[0]["packagetype"] == "bdist_wheel"

    def test_unknown_releases_are_empty_like_before(self, repo, httpx2_mock):
        httpx2_mock.add_response(status_code=404, is_reusable=True)
        old = XmlRpcCompat(repo)
        assert old.package_releases("x") == []
        assert old.release_urls("x", "1") == []
        assert old.release_data("x", "1") == {}

    def test_lists(self, repo, httpx2_mock):
        index = {"meta": {}, "projects": [{"name": "a", "_last-serial": 3}]}
        httpx2_mock.add_response(json=index, is_reusable=True)
        old = XmlRpcCompat(repo)
        assert old.list_packages() == ["a"]
        assert old.list_packages_with_serial() == {"a": 3}

    def test_live_methods_are_passed_through(self, repo, monkeypatch):
        monkeypatch.setattr(repo.xmlrpc, "_call", lambda name, *a: [["Owner", name]])
        old = XmlRpcCompat(repo)
        assert old.user_packages("me") == [["Owner", "user_packages"]]
        assert old.package_roles("x") == [["Owner", "package_roles"]]
        row = ["x", "1", 5, "create", 6]
        monkeypatch.setattr(repo.xmlrpc, "_call", lambda name, *a: [row])
        assert old.changelog_since_serial(1) == [row]
        monkeypatch.setattr(repo.xmlrpc, "_call", lambda name, *a: 8)
        assert old.changelog_last_serial() == 8

    def test_browse_and_search_need_a_chosen_warehouse(self, repo):
        with pytest.raises(RemovedApiError, match="clickhouse"):
            XmlRpcCompat(repo).browse(["x"])
        old = XmlRpcCompat(repo, FakeWarehouse())
        assert old.browse(["x"]) == [["a", "1"]]
        assert old.search({"name": "q"})[0]["name"] == "q"
        assert old.search({"name": "q", "summary": "q"}, "or")
        for spec in ({"author": "x"}, {"name": "a", "summary": "b"}, {}):
            with pytest.raises(RemovedApiError):
                old.search(spec, "or")
        with pytest.raises(RemovedApiError):
            old.search({"name": "q", "summary": "q"})

    @pytest.mark.parametrize(
        "name", ["changelog", "updated_releases", "top_packages", "release_downloads"]
    )
    def test_dead_methods_say_what_to_use(self, repo, name):
        with pytest.raises(NotImplementedError, match="use "):
            getattr(XmlRpcCompat(repo), name)(1)


def test_defaults_are_serial():
    repo = Repository()
    assert repo.max_concurrency == 1
    assert repo.config == HttpConfig()
    assert Repository(max_concurrency=99).max_concurrency == 4
