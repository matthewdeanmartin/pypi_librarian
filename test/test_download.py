# coding=utf-8
"""
Tests for the Downloader, DownloadResult, DownloadPolicy, and checkpoint logic.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from pypi_librarian.download import (
    Downloader,
    DownloadPolicy,
    DownloadResult,
    _Checkpoint,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _fake_package_json(name: str = "test-pkg", version: str = "1.0.0") -> dict:
    """Minimal PyPI JSON API response for download tests."""
    content = b"fake wheel content for testing"
    sha256 = hashlib.sha256(content).hexdigest()
    return {
        "info": {"name": name, "version": version},
        "urls": [
            {
                "filename": f"{name}-{version}-py3-none-any.whl",
                "url": f"https://files.pythonhosted.org/packages/{name}-{version}-py3-none-any.whl",
                "size": len(content),
                "digests": {"md5": "abc123", "sha256": sha256},
                "packagetype": "bdist_wheel",
                "python_version": "py3",
                "requires_python": ">=3.10",
            },
            {
                "filename": f"{name}-{version}.tar.gz",
                "url": f"https://files.pythonhosted.org/packages/{name}-{version}.tar.gz",
                "size": len(content),
                "digests": {"md5": "def456", "sha256": sha256},
                "packagetype": "sdist",
                "python_version": "source",
                "requires_python": ">=3.10",
            },
        ],
    }


FAKE_CONTENT = b"fake wheel content for testing"


# ---------------------------------------------------------------------------
# DownloadPolicy
# ---------------------------------------------------------------------------


class TestDownloadPolicy:
    def test_defaults(self):
        policy = DownloadPolicy()
        assert policy.file_types == ["bdist_wheel", "sdist"]
        assert policy.max_workers == 1
        assert policy.verify_checksums is True

    def test_custom(self):
        policy = DownloadPolicy(
            file_types=["bdist_wheel"],
            max_workers=5,
            verify_checksums=False,
        )
        assert policy.file_types == ["bdist_wheel"]
        assert policy.max_workers == 5


# ---------------------------------------------------------------------------
# DownloadResult
# ---------------------------------------------------------------------------


class TestDownloadResult:
    def test_defaults(self):
        r = DownloadResult(name="pkg", version="1.0")
        assert r.files == []
        assert r.errors == []
        assert r.skipped == []
        assert r.checksum_ok is True


# ---------------------------------------------------------------------------
# Checkpoint
# ---------------------------------------------------------------------------


class TestCheckpoint:
    def test_new_checkpoint_is_empty(self, tmp_path):
        cp = _Checkpoint(tmp_path / "checkpoint.ndjson")
        assert not cp.is_done("pkg", "1.0")

    def test_mark_done_and_check(self, tmp_path):
        cp = _Checkpoint(tmp_path / "checkpoint.ndjson")
        result = DownloadResult(name="pkg", version="1.0", files=["a.whl"])
        cp.mark_done(result)
        assert cp.is_done("pkg", "1.0")
        assert not cp.is_done("pkg", "2.0")

    def test_persistence_across_instances(self, tmp_path):
        path = tmp_path / "checkpoint.ndjson"
        cp1 = _Checkpoint(path)
        cp1.mark_done(DownloadResult(name="pkg", version="1.0", files=["a.whl"]))

        cp2 = _Checkpoint(path)
        assert cp2.is_done("pkg", "1.0")

    def test_duplicate_mark_no_duplicate_lines(self, tmp_path):
        path = tmp_path / "checkpoint.ndjson"
        cp = _Checkpoint(path)
        result = DownloadResult(name="pkg", version="1.0", files=["a.whl"])
        cp.mark_done(result)
        cp.mark_done(result)  # duplicate
        lines = [line for line in path.read_text().strip().split("\n") if line]
        assert len(lines) == 1


# ---------------------------------------------------------------------------
# Downloader
# ---------------------------------------------------------------------------


@pytest.fixture()
def index(httpx2_mock):
    """Serve one package's JSON and both of its files."""

    def serve(data: dict, name: str = "test-pkg") -> None:
        httpx2_mock.add_response(
            url=f"https://pypi.org/pypi/{name}/json", json=data, is_reusable=True
        )
        for file in data["urls"]:
            httpx2_mock.add_response(
                url=file["url"], content=FAKE_CONTENT, is_optional=True
            )

    return serve


class TestDownloader:
    def test_wheel_and_sdist(self, tmp_path, index):
        index(_fake_package_json())
        result = Downloader(tmp_path).download_one_sync("test-pkg")
        assert result.errors == []
        assert [Path(f).name for f in result.files] == [
            "test-pkg-1.0.0-py3-none-any.whl",
            "test-pkg-1.0.0.tar.gz",
        ]
        assert all(Path(f).read_bytes() == FAKE_CONTENT for f in result.files)

    def test_requests_are_spaced_out(self, tmp_path, index, sleeps):
        index(_fake_package_json())
        Downloader(tmp_path).download_one_sync("test-pkg")
        assert sleeps == [pytest.approx(1, abs=0.3)]  # second file, same host

    def test_filter_by_type(self, tmp_path, index):
        index(_fake_package_json())
        policy = DownloadPolicy(file_types=["bdist_wheel"])
        result = Downloader(tmp_path, policy).download_one_sync("test-pkg")
        assert len(result.files) == 1
        assert result.skipped == ["test-pkg-1.0.0.tar.gz"]

    def test_specific_version(self, tmp_path, httpx2_mock):
        httpx2_mock.add_response(
            url="https://pypi.org/pypi/test-pkg/2.0/json",
            json={"info": {"version": "2.0"}, "urls": []},
        )
        result = Downloader(tmp_path).download_one_sync("test-pkg", "2.0")
        assert result.version == "2.0"

    def test_existing_files_are_kept(self, tmp_path, index):
        index(_fake_package_json())
        Downloader(tmp_path).download_one_sync("test-pkg")
        again = Downloader(tmp_path).download_one_sync("test-pkg")
        assert again.files == []
        assert len(again.skipped) == 2

    def test_not_found(self, tmp_path, httpx2_mock):
        httpx2_mock.add_response(status_code=404)
        result = Downloader(tmp_path).download_one_sync("nope")
        assert "not found" in result.errors[0]

    def test_checksum_mismatch(self, tmp_path, index):
        data = _fake_package_json()
        data["urls"][0]["digests"]["sha256"] = "0" * 64
        index(data)
        result = Downloader(tmp_path).download_one_sync("test-pkg")
        assert result.checksum_ok is False
        assert len(result.errors) == 1
        assert not list(tmp_path.rglob("*.whl*"))

    def test_checksums_can_be_ignored(self, tmp_path, index):
        data = _fake_package_json()
        data["urls"][0]["digests"]["sha256"] = "0" * 64
        index(data)
        policy = DownloadPolicy(verify_checksums=False)
        assert not Downloader(tmp_path, policy).download_one_sync("test-pkg").errors

    def test_file_name_cannot_escape(self, tmp_path, index):
        data = _fake_package_json()
        data["urls"] = [{**data["urls"][0], "filename": "../../evil.whl"}]
        index(data)
        result = Downloader(tmp_path / "in").download_one_sync("test-pkg")
        assert "unsafe" in result.errors[0]

    def test_one_failure_does_not_stop_the_rest(self, tmp_path, index):
        index(_fake_package_json())
        bad, good = Downloader(tmp_path).download_many_sync(["../x", "test-pkg"])
        assert "InvalidName" in bad.errors[0]
        assert len(good.files) == 2


class TestResume:
    def test_finished_packages_are_skipped(self, tmp_path, index):
        index(_fake_package_json())
        first = Downloader(tmp_path).go_or_resume_sync(["test-pkg"])
        assert len(first[0].files) == 2
        second = Downloader(tmp_path).go_or_resume_sync(["test-pkg"])
        assert second[0].skipped == ["checkpoint"]

    def test_known_version_needs_no_request(self, tmp_path, httpx2_mock):
        path = tmp_path / ".pypi_checkpoint.ndjson"
        path.write_text(json.dumps({"name": "x", "version": "1"}) + "\n")
        (result,) = Downloader(tmp_path).go_or_resume_sync(["x"], {"x": "1"})
        assert result.skipped == ["checkpoint"]
        assert httpx2_mock.get_requests() == []

    def test_failures_are_tried_again(self, tmp_path, httpx2_mock):
        httpx2_mock.add_response(status_code=404, is_reusable=True)
        for _ in range(2):
            (result,) = Downloader(tmp_path).go_or_resume_sync(["x"])
            assert result.errors
