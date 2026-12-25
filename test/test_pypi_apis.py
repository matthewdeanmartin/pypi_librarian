"""PyPI's own APIs: JSON, Index, RSS and XML-RPC."""

from __future__ import annotations

import hashlib
import xmlrpc.client

import pytest

from pypi_librarian import transport as transport_module
from pypi_librarian.errors import (
    ChecksumMismatchError,
    NotFoundError,
    RateLimitedError,
    RemovedApiError,
    SourceUnavailableError,
)
from pypi_librarian.json_endpoints import JsonEndpoints
from pypi_librarian.rss_endpoints import RssEndpoints
from pypi_librarian.simple_endpoints import IndexSnapshot, SimpleEndpoints
from pypi_librarian.transport import SyncTransport
from pypi_librarian.xmlrpc_endpoints import ChangeEvent, XmlRpcEndpoints

JSON_TYPE = {"content-type": "application/vnd.pypi.simple.v1+json"}


class TestJson:
    def test_name_is_normalized(self, httpx2_mock):
        httpx2_mock.add_response(
            url="https://pypi.org/pypi/zope-interface/json", json={"info": {}}
        )
        assert JsonEndpoints().package_json("Zope.Interface") == {"info": {}}

    def test_version_is_escaped(self, httpx2_mock):
        httpx2_mock.add_response(
            url="https://pypi.org/pypi/x/1%2F..%2F2/json", status_code=404
        )
        assert JsonEndpoints().package_version_json("x", "1/../2") is None

    @pytest.mark.parametrize("name", ["", "../etc", "a b", "-x"])
    def test_bad_names_make_no_request(self, name):
        with pytest.raises(ValueError):
            JsonEndpoints().package_json(name)


class TestSimple:
    @pytest.fixture()
    def project(self, httpx2_mock, sample_simple_json):
        httpx2_mock.add_response(
            url="https://pypi.org/simple/test-pkg/",
            json=sample_simple_json,
            headers=JSON_TYPE,
            match_headers={"Accept": JSON_TYPE["content-type"]},
        )
        return SimpleEndpoints().project("test_pkg")

    def test_versions_are_sorted_and_files_grouped(self, project):
        assert {r.version: len(r.files) for r in project.releases()} == {
            "0.9": 1,
            "1.0.0": 2,
            "2.0.0b1": 1,
        }
        assert project.versions == ["0.9", "1.0.0", "2.0.0b1"]
        assert project.last_serial == 42

    def test_latest_skips_prereleases(self, project):
        assert project.latest_version() == "1.0.0"

    def test_file_details(self, project):
        sdist, wheel, *_ = project.files
        assert (sdist.packagetype, sdist.python_version) == ("sdist", "source")
        assert (sdist.yanked, sdist.yanked_reason) == (True, "broken")
        assert (wheel.packagetype, wheel.python_version) == ("bdist_wheel", "py3")

    @pytest.mark.parametrize(
        "filename, version",
        [
            ("Foo-1.0.win32-py2.7.exe", "1.0"),
            ("foo-1.0.1-py2.5.egg", "1.0.1"),
            ("foo-1.0.1.tar.bz2", "1.0.1"),
            ("foo-1.0-1.src.rpm", "1.0"),
            ("foo-2004d.zip", "2004d"),
        ],
    )
    def test_old_file_names(self, httpx2_mock, filename, version):
        httpx2_mock.add_response(
            json={
                "meta": {},
                "versions": ["1.0", "1.0.1", "2004d"],
                "files": [{"filename": filename, "url": "https://x/f", "hashes": {}}],
            }
        )
        releases = SimpleEndpoints().project("foo").releases()
        assert [r.version for r in releases if r.files] == [version]

    def test_missing_project(self, httpx2_mock):
        httpx2_mock.add_response(status_code=404)
        with pytest.raises(NotFoundError):
            SimpleEndpoints().project("nope")

    def test_html_only_index_is_explained(self, httpx2_mock):
        httpx2_mock.add_response(html="<a href='x'>x</a>")
        with pytest.raises(SourceUnavailableError, match="PEP 691"):
            SimpleEndpoints("https://old.example").index()

    def test_index_and_changes(self, httpx2_mock):
        httpx2_mock.add_response(
            json={
                "meta": {"_last-serial": 9},
                "projects": [
                    {"name": "new", "_last-serial": 9},
                    {"name": "old", "_last-serial": 1},
                    {"name": "mid", "_last-serial": 5},
                ],
            }
        )
        index = SimpleEndpoints().index()
        assert index.last_serial == 9
        assert list(index.changed_since(1).items()) == [("mid", 5), ("new", 9)]
        assert IndexSnapshot(9, {}).changed_since(0) == {}

    def test_metadata_file_is_verified(self, httpx2_mock, sample_simple_json):
        content = b"Metadata-Version: 2.1\nName: test-pkg\nVersion: 1.0.0\n"
        good = {"sha256": hashlib.sha256(content).hexdigest()}
        sample_simple_json["files"][1]["core-metadata"] = good
        sample_simple_json["files"][3]["core-metadata"] = {"sha256": "0" * 64}
        httpx2_mock.add_response(json=sample_simple_json)
        httpx2_mock.add_response(content=content, is_reusable=True)
        simple = SimpleEndpoints()
        sdist, wheel, _, bad = simple.project("test-pkg").files
        assert simple.metadata(sdist) is None
        assert simple.metadata(wheel) == content
        with pytest.raises(ChecksumMismatchError):
            simple.metadata(bad)


class TestRss:
    def test_feeds_follow_the_base_url(self, httpx2_mock, sample_rss_packages_xml):
        httpx2_mock.add_response(
            url="https://test.pypi.org/rss/packages.xml", text=sample_rss_packages_xml
        )
        items = RssEndpoints("https://test.pypi.org").newest_packages()
        assert items[0].title == "mypackage 1.0.0"
        assert items[0].link == "https://pypi.org/project/mypackage/"

    def test_project_feed(self, httpx2_mock, sample_rss_updates_xml):
        httpx2_mock.add_response(
            url="https://pypi.org/rss/project/my-pkg/releases.xml",
            text=sample_rss_updates_xml,
        )
        (release,) = RssEndpoints().project_releases("My_Pkg")
        assert release.title == "requests 2.32.0"

    def test_missing_project_feed(self, httpx2_mock):
        httpx2_mock.add_response(status_code=404)
        with pytest.raises(NotFoundError):
            RssEndpoints().project_releases("nope")


def _reply(value) -> bytes:
    return xmlrpc.client.dumps((value,), methodresponse=True).encode()


def _fault(text: str) -> bytes:
    return xmlrpc.client.dumps(xmlrpc.client.Fault(-32500, text)).encode()


class TestXmlRpc:
    def test_call_is_identified_and_goes_to_the_mirror(self, httpx2_mock, fast):
        httpx2_mock.add_response(
            url="https://test.pypi.org/pypi",
            method="POST",
            match_headers={"User-Agent": fast.user_agent, "Content-Type": "text/xml"},
            content=_reply([["Owner", "a"], ["Maintainer", "b"]]),
        )
        rpc = XmlRpcEndpoints("https://test.pypi.org", SyncTransport(fast))
        assert rpc.user_packages("me") == [("Owner", "a"), ("Maintainer", "b")]
        (request,) = httpx2_mock.get_requests()
        assert b"<methodName>user_packages</methodName>" in request.content

    def test_simple_methods(self, httpx2_mock):
        for value in ({"a": 1}, 7, [["Owner", "me"]]):
            httpx2_mock.add_response(content=_reply(value))
        rpc = XmlRpcEndpoints()
        assert rpc.list_packages_with_serial() == {"a": 1}
        assert rpc.changelog_last_serial() == 7
        assert rpc.package_roles("a") == [("Owner", "me")]

    def test_changes_are_paged(self, httpx2_mock):
        first = [["a", "1.0", 1700000000, "new release", 11]]
        second = [["b", None, 1700000001, "create", 12]]
        for page in (first, second, []):
            httpx2_mock.add_response(
                content=xmlrpc.client.dumps(
                    (page,), methodresponse=True, allow_none=True
                ).encode()
            )
        events = list(XmlRpcEndpoints().iter_changes(10))
        assert events == [ChangeEvent(*first[0]), ChangeEvent(*second[0])]
        assert b"<int>12</int>" in httpx2_mock.get_requests()[-1].content

    def test_rate_limit_fault_waits_then_retries(self, httpx2_mock, sleeps):
        text = "HTTPTooManyRequests: Too many requests. Limit may reset in 9 seconds."
        httpx2_mock.add_response(content=_fault(text))
        httpx2_mock.add_response(content=_reply(5))
        assert XmlRpcEndpoints().changelog_last_serial() == 5
        assert sleeps == [pytest.approx(9, abs=0.5)]

    def test_rate_limit_is_never_an_empty_answer(self, httpx2_mock, sleeps):
        """The old code turned every failure into "this user has no packages"."""
        httpx2_mock.add_response(
            content=_fault("HTTPTooManyRequests: slow down"), is_reusable=True
        )
        with pytest.raises(RateLimitedError):
            XmlRpcEndpoints().user_packages("me")
        assert len(sleeps) == 3

    @pytest.mark.parametrize(
        "text",
        [
            "RuntimeError: PyPI no longer supports the XMLRPC user_packages method.",
            "server error; requested method not found",
        ],
    )
    def test_switched_off_method_names_the_alternative(self, httpx2_mock, text):
        httpx2_mock.add_response(content=_fault(text))
        with pytest.raises(RemovedApiError, match="ecosystems"):
            XmlRpcEndpoints().user_packages("me")

    def test_other_faults_are_passed_on(self, httpx2_mock):
        httpx2_mock.add_response(content=_fault("ValueError: bad"))
        with pytest.raises(xmlrpc.client.Fault):
            XmlRpcEndpoints().user_packages("me")


def test_nothing_else_opens_connections():
    """One transport module is what makes the politeness rules hold everywhere."""
    from pathlib import Path

    package = Path(transport_module.__file__).parent
    for path in package.glob("*.py"):
        if path.name == "transport.py":
            continue
        source = path.read_text(encoding="utf-8")
        for banned in ("httpx2.Client", "httpx2.AsyncClient", "httpx2.get(", "urlopen"):
            assert banned not in source, f"{path.name} bypasses the transport"
        assert "ServerProxy(" not in source.replace('ServerProxy("https', "")
