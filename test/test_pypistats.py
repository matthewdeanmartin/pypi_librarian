"""pypistats.org. The payload below is a real reply, recorded 2026-12-24."""

from __future__ import annotations

import pytest

from pypi_librarian.pypistats import DownloadStats, fetch_download_stats

RECORDED = {
    "data": {
        "last_day": 56714089,
        "last_month": 1498876124,
        "last_week": 349056452,
    },
    "package": "requests",
    "type": "recent_downloads",
}
URL = "https://pypistats.org/api/packages/requests/recent"


def test_real_reply(httpx2_mock):
    httpx2_mock.add_response(url=URL, json=RECORDED)
    assert fetch_download_stats("Requests") == DownloadStats(
        "Requests", 56714089, 349056452, 1498876124, RECORDED
    )


def test_asked_at_most_once_a_day(httpx2_mock):
    """pypistats asks for this but sends no caching headers."""
    httpx2_mock.add_response(url=URL, json=RECORDED)
    fetch_download_stats("requests")
    fetch_download_stats("requests")
    assert len(httpx2_mock.get_requests()) == 1


def test_unknown_package(httpx2_mock):
    httpx2_mock.add_response(status_code=404)
    assert fetch_download_stats("nope") is None


def test_changed_format_is_not_reported_as_zero(httpx2_mock):
    httpx2_mock.add_response(json={"data": {}})
    with pytest.raises(KeyError):
        fetch_download_stats("requests")
