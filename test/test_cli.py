"""The command line, run against mocked HTTP."""

from __future__ import annotations

import json

import pytest

from pypi_librarian.__main__ import main
from pypi_librarian.models import User

JSON = "https://pypi.org/pypi/test-pkg/json"
SIMPLE = "https://pypi.org/simple/test-pkg/"


def test_info(httpx2_mock, sample_project_json, capsys):
    sample_project_json["info"]["license_expression"] = "Apache-2.0"
    httpx2_mock.add_response(url=JSON, json=sample_project_json)
    assert main(["info", "test-pkg"]) == 0
    out = capsys.readouterr().out
    assert "Name:            test-pkg" in out
    assert "License:         Apache-2.0" in out
    assert "  requests>=2.0" in out


def test_info_not_found(httpx2_mock, capsys):
    httpx2_mock.add_response(status_code=404)
    assert main(["info", "test-pkg"]) == 1
    assert "not found" in capsys.readouterr().err


def test_server_failure_exits_2(httpx2_mock, capsys):
    httpx2_mock.add_response(status_code=500, is_reusable=True)
    assert main(["info", "test-pkg"]) == 2
    assert "HTTPStatusError" in capsys.readouterr().err


def test_versions(httpx2_mock, sample_simple_json, capsys):
    sample_simple_json["project-status"] = {"status": "archived"}
    httpx2_mock.add_response(url=SIMPLE, json=sample_simple_json)
    assert main(["versions", "test-pkg"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Project is archived",
        "0.9  (1 file)  yanked",
        "1.0.0  (2 files)",
        "2.0.0b1  (1 file)",
    ]


def test_owners(httpx2_mock, sample_project_json, capsys):
    sample_project_json["ownership"]["organization"] = "acme"
    httpx2_mock.add_response(url=JSON, json=sample_project_json)
    assert main(["owners", "test-pkg"]) == 0
    assert capsys.readouterr().out == "Organization: acme\nOwner: alice\n"


def test_metadata_is_json(httpx2_mock, sample_simple_json, sample_project_json, capsys):
    httpx2_mock.add_response(url=SIMPLE, json=sample_simple_json)
    httpx2_mock.add_response(
        url="https://pypi.org/pypi/test-pkg/1.0.0/json", json=sample_project_json
    )
    assert main(["metadata", "test-pkg"]) == 0
    assert json.loads(capsys.readouterr().out)["source"] == "json"


def test_user(monkeypatch, capsys):
    monkeypatch.setattr(
        "pypi_librarian.__main__.Repository.get_user",
        lambda self, name, source: User(name, ["b", "A"], roles={"A": "Owner"}),
    )
    assert main(["user", "me", "--source", "ecosystems"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "A  (Owner)\nb  (role unknown)\n"
    assert "CC BY-SA" in captured.err


def test_user_with_no_packages(monkeypatch):
    monkeypatch.setattr(
        "pypi_librarian.__main__.Repository.get_user",
        lambda self, name, source: User(name, []),
    )
    assert main(["user", "me"]) == 1


def test_feeds(httpx2_mock, sample_rss_packages_xml, sample_rss_updates_xml, capsys):
    httpx2_mock.add_response(text=sample_rss_packages_xml)
    assert main(["latest"]) == 0
    httpx2_mock.add_response(text=sample_rss_updates_xml)
    assert main(["updates"]) == 0
    httpx2_mock.add_response(text=sample_rss_updates_xml)
    assert main(["updates", "requests"]) == 0
    out = capsys.readouterr().out
    assert "A shiny new package" in out
    assert "requests 2.32.0" in out


def test_changed(httpx2_mock, capsys):
    httpx2_mock.add_response(
        json={
            "meta": {"_last-serial": 9},
            "projects": [{"name": "a", "_last-serial": 9}, {"name": "b"}],
        }
    )
    assert main(["changed", "--since", "3"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "9  a\n"
    assert "9" in captured.err


@pytest.mark.parametrize(
    "args", [["browse", "Framework :: Flask"], ["search", "flask"]]
)
def test_finding_packages(httpx2_mock, capsys, args):
    with pytest.raises(SystemExit):  # the outside source must be named
        main(args)
    row = {"name": "a", "newest": "1", "about": "x"}
    httpx2_mock.add_response(json={"data": [row]})
    assert main([*args, "--source", "clickhouse"]) == 0
    assert "a 1  x\n" in capsys.readouterr().out


def test_download_many(httpx2_mock, tmp_path, capsys):
    names = tmp_path / "names.txt"
    names.write_text("# comment\n\ntest-pkg\nghost\n")
    httpx2_mock.add_response(url=JSON, json={"info": {"version": "1"}, "urls": []})
    httpx2_mock.add_response(url="https://pypi.org/pypi/ghost/json", status_code=404)
    command = ["download-many", "--from-file", str(names), "--dest", str(tmp_path)]
    assert main([*command, "--resume"]) == 1
    assert "2 packages, 0 files downloaded, 1 errors" in capsys.readouterr().out


def test_download_one(httpx2_mock, tmp_path, capsys):
    httpx2_mock.add_response(url=JSON, json={"info": {"version": "1"}, "urls": []})
    assert main(["download", "test-pkg", "--dest", str(tmp_path)]) == 0
    assert "test-pkg 1: 0 downloaded" in capsys.readouterr().out


def test_missing_or_empty_name_file(tmp_path):
    assert main(["download-many", "--from-file", str(tmp_path / "no.txt")]) == 1
    (tmp_path / "empty.txt").write_text("# nothing\n")
    assert main(["fetch-metadata", "--from-file", str(tmp_path / "empty.txt")]) == 1


def test_fetch_metadata(httpx2_mock, tmp_path, capsys):
    names = tmp_path / "names.txt"
    names.write_text("test-pkg\n")
    httpx2_mock.add_response(url=JSON, json={})
    dest = tmp_path / "out"
    assert main(["fetch-metadata", "--from-file", str(names), "--dest", str(dest)]) == 0
    assert (dest / "test-pkg.json").exists()
    assert main(["fetch-metadata", "--dest", str(dest)]) == 1
    assert "every project" in capsys.readouterr().err


def test_enrich_scores_with_the_data_it_fetched(
    httpx2_mock, sample_project_json, sample_simple_json, capsys
):
    """Health used to ignore download counts when both were asked for."""
    httpx2_mock.add_response(url=JSON, json=sample_project_json, is_reusable=True)
    httpx2_mock.add_response(url=SIMPLE, json=sample_simple_json)
    httpx2_mock.add_response(
        url="https://pypistats.org/api/packages/test-pkg/recent",
        json={"data": {"last_day": 0, "last_week": 0, "last_month": 0}},
    )
    assert main(["enrich", "test-pkg"]) == 0
    out = capsys.readouterr().out
    assert "GitHub: no repository found" in out
    assert "Zero downloads last month" in out


def test_enrich_rejects_unknown_source():
    assert main(["enrich", "x", "--with", "astrology"]) == 1


def test_global_options_reach_the_request(httpx2_mock):
    httpx2_mock.add_response(url="https://mirror.example/pypi/x/json", status_code=404)
    options = ["--index-url", "https://mirror.example", "--contact", "me@example.com"]
    main([*options, "info", "x"])
    assert "me@example.com" in httpx2_mock.get_requests()[0].headers["user-agent"]


def test_unlimited_rate_is_refused(capsys):
    assert main(["--rate", "0", "info", "x"]) == 1
    assert "no unlimited mode" in capsys.readouterr().err


def test_cache(httpx2_mock, sample_project_json, capsys):
    httpx2_mock.add_response(json=sample_project_json)
    main(["info", "test-pkg"])
    assert main(["cache", "info"]) == 0
    assert main(["cache", "clear"]) == 0
    out = capsys.readouterr().out
    assert "1 entries" in out
    assert "Removed 1 entries" in out
