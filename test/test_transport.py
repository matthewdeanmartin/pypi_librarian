"""The politeness rules every request goes through."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx2
import pytest

from pypi_librarian import _version
from pypi_librarian.config import HttpConfig, clamp_workers
from pypi_librarian.errors import (
    BotChallengeError,
    ChecksumMismatchError,
    RateLimitedError,
)
from pypi_librarian.rate_limit import Throttle, throttle_for
from pypi_librarian.transport import AsyncTransport, SyncTransport

URL = "https://pypi.org/pypi/x/json"

# Trimmed from a real reply to https://pypi.org/user/<name>/. The status is 200.
CHALLENGE = """<!DOCTYPE html><html lang="en"><head>
<link href="/_fs-ch-1T1wmsGaOgGaSxcX/assets/styles.css" rel="stylesheet" />
<title>Client Challenge</title></head><body></body></html>"""


class TestConfig:
    def test_defaults_are_one_serial_request_a_second(self):
        config = HttpConfig()
        assert config.rate == 1.0
        assert config.interval_for("pypi.org") == 1.0
        assert config.use_cache

    def test_user_agent_identifies_us_without_personal_data(self):
        agent = HttpConfig().user_agent
        assert agent.startswith(f"pypi-librarian/{_version.__version__} (+https://")
        assert "mailto" not in agent

    @pytest.mark.parametrize(
        "contact, expected",
        [
            ("me@example.com", "; mailto:me@example.com)"),
            ("mailto:me@example.com", "; mailto:me@example.com)"),
            ("https://example.com/bot", "; https://example.com/bot)"),
        ],
    )
    def test_contact_is_added(self, contact, expected):
        assert HttpConfig(contact=contact).user_agent.endswith(expected)

    def test_contact_from_environment(self, monkeypatch):
        monkeypatch.setenv("PYPI_LIBRARIAN_CONTACT", "me@example.com")
        assert "me@example.com" in HttpConfig().user_agent

    def test_contact_cannot_inject_headers(self):
        with pytest.raises(ValueError):
            HttpConfig(contact="a\r\nX-Evil: 1")

    @pytest.mark.parametrize("rate", [0, -1, float("nan")])
    def test_there_is_no_unlimited_mode(self, rate):
        with pytest.raises(ValueError):
            HttpConfig(rate=rate)

    def test_public_hosts_have_a_ceiling_but_mirrors_do_not(self):
        config = HttpConfig(rate=1000)
        assert config.interval_for("pypi.org") == 0.2
        assert config.interval_for("mirror.example") == 0.001

    def test_concurrency_is_clamped_for_public_hosts(self):
        assert clamp_workers(50, "pypi.org") == 4
        assert clamp_workers(50, "mirror.example") == 50
        with pytest.raises(ValueError):
            clamp_workers(0, "pypi.org")


class TestThrottle:
    def test_slots_are_evenly_spaced_with_no_burst(self):
        throttle = Throttle(clock=lambda: 100.0)
        assert [throttle.reserve(2) for _ in range(3)] == [0, 2, 4]

    def test_pause_delays_later_slots(self):
        throttle = Throttle(clock=lambda: 100.0)
        throttle.pause(30)
        assert throttle.reserve(1) == 30

    def test_shared_by_the_process(self):
        assert throttle_for("a.example") is throttle_for("a.example")
        assert throttle_for("a.example") is not throttle_for("b.example")


class TestSpacing:
    def test_separate_transports_share_one_limit(self, httpx2_mock, fast, sleeps):
        httpx2_mock.add_response(is_reusable=True)
        SyncTransport(fast).get(URL)
        SyncTransport(fast).get(URL)
        assert sleeps == [pytest.approx(1.0, abs=0.2)]

    async def test_async_uses_the_same_limit(self, httpx2_mock, fast, sleeps):
        httpx2_mock.add_response(is_reusable=True)
        SyncTransport(fast).get(URL)
        async with AsyncTransport(fast) as transport:
            await transport.get(URL)
        assert sleeps == [pytest.approx(1.0, abs=0.2)]

    def test_user_agent_is_sent(self, httpx2_mock, fast):
        httpx2_mock.add_response(match_headers={"User-Agent": fast.user_agent})
        SyncTransport(fast).get(URL)


class TestCaching:
    def test_fresh_response_is_reused_without_a_request(self, httpx2_mock):
        httpx2_mock.add_response(json={"a": 1}, headers={"cache-control": "max-age=9"})
        assert SyncTransport().get(URL).json() == {"a": 1}
        assert SyncTransport().get(URL).json() == {"a": 1}
        assert len(httpx2_mock.get_requests()) == 1

    def test_stale_response_is_revalidated(self, httpx2_mock):
        httpx2_mock.add_response(json={"a": 1}, headers={"etag": '"v1"'})
        httpx2_mock.add_response(
            status_code=304, match_headers={"If-None-Match": '"v1"'}, is_reusable=True
        )
        transport = SyncTransport()
        replies = [transport.get(URL) for _ in range(3)]
        assert [r.status_code for r in replies] == [200, 200, 200]
        assert replies[2].json() == {"a": 1}

    def test_changed_response_replaces_the_old_one(self, httpx2_mock):
        httpx2_mock.add_response(text="old", headers={"etag": '"v1"'})
        httpx2_mock.add_response(
            text="new", headers={"etag": '"v2"', "cache-control": "max-age=9"}
        )
        transport = SyncTransport()
        assert [transport.get(URL).text for _ in range(3)] == ["old", "new", "new"]

    def test_time_spent_in_the_cdn_counts(self, httpx2_mock):
        httpx2_mock.add_response(
            headers={"cache-control": "max-age=600", "age": "600"}, is_reusable=True
        )
        transport = SyncTransport()
        transport.get(URL)
        transport.get(URL)
        assert len(httpx2_mock.get_requests()) == 2

    @pytest.mark.parametrize(
        "reply",
        [
            {"headers": {"cache-control": "private, no-store, max-age=9"}},
            {"status_code": 404, "headers": {"cache-control": "max-age=9"}},
        ],
    )
    def test_not_stored(self, httpx2_mock, reply):
        httpx2_mock.add_response(**reply, is_reusable=True)
        transport = SyncTransport()
        transport.get(URL)
        transport.get(URL)
        assert len(httpx2_mock.get_requests()) == 2

    def test_formats_are_cached_apart(self, httpx2_mock):
        httpx2_mock.add_response(text="one", headers={"cache-control": "max-age=9"})
        httpx2_mock.add_response(text="two", headers={"cache-control": "max-age=9"})
        transport = SyncTransport()
        assert transport.get(URL, headers={"Accept": "a/a"}).text == "one"
        assert transport.get(URL, headers={"Accept": "b/b"}).text == "two"

    def test_damaged_entry_is_a_miss(self, httpx2_mock):
        httpx2_mock.add_response(
            text="ok", headers={"cache-control": "max-age=9"}, is_reusable=True
        )
        transport = SyncTransport()
        transport.get(URL)
        (entry,) = transport.cache.directory.glob("*.httpcache")
        entry.write_bytes(b"{broken")
        assert transport.get(URL).text == "ok"

    def test_size_and_clear(self, httpx2_mock):
        httpx2_mock.add_response(text="ok")
        transport = SyncTransport()
        transport.get(URL)
        assert transport.cache.size()[0] == 1
        assert transport.cache.prune() == 0
        assert transport.cache.clear() == 1
        assert transport.cache.size() == (0, 0)


class TestBackingOff:
    def test_retry_after_is_obeyed(self, httpx2_mock, fast, sleeps):
        httpx2_mock.add_response(status_code=429, headers={"Retry-After": "17"})
        httpx2_mock.add_response(text="ok")
        assert SyncTransport(fast).get(URL).text == "ok"
        assert sleeps == [pytest.approx(17, abs=0.5)]

    def test_retry_after_as_a_date(self, httpx2_mock, fast, sleeps):
        when = datetime.now(timezone.utc) + timedelta(seconds=40)
        httpx2_mock.add_response(
            status_code=503,
            headers={"Retry-After": format_datetime(when, usegmt=True)},
        )
        httpx2_mock.add_response(text="ok")
        SyncTransport(fast).get(URL)
        assert 37 < sleeps[0] < 41

    def test_long_pause_is_reported_not_slept(self, httpx2_mock, fast, sleeps):
        httpx2_mock.add_response(status_code=429, headers={"Retry-After": "3600"})
        with pytest.raises(RateLimitedError) as caught:
            SyncTransport(fast).get(URL)
        assert caught.value.retry_after == 3600
        assert sleeps == []

    def test_gives_up_after_max_retries(self, httpx2_mock, fast, sleeps):
        httpx2_mock.add_response(status_code=429, is_reusable=True)
        with pytest.raises(RateLimitedError):
            SyncTransport(fast).get(URL)
        assert len(httpx2_mock.get_requests()) == 4
        assert sleeps == sorted(sleeps)  # each wait is longer than the last

    def test_server_error_is_returned_in_the_end(self, httpx2_mock, fast):
        httpx2_mock.add_response(status_code=502, is_reusable=True)
        assert SyncTransport(fast).get(URL).status_code == 502

    def test_dropped_connection_is_retried(self, httpx2_mock, fast):
        httpx2_mock.add_exception(httpx2.ConnectError("down"))
        httpx2_mock.add_response(text="ok")
        assert SyncTransport(fast).get(URL).text == "ok"

    def test_connection_error_is_raised_in_the_end(self, httpx2_mock, fast):
        httpx2_mock.add_exception(httpx2.ConnectError("down"), is_reusable=True)
        with pytest.raises(httpx2.ConnectError):
            SyncTransport(fast).get(URL)

    def test_client_errors_are_not_retried(self, httpx2_mock, fast):
        httpx2_mock.add_response(status_code=403)
        assert SyncTransport(fast).get(URL).status_code == 403


class TestBotChallenge:
    def test_challenge_is_an_error_and_not_retried(self, httpx2_mock):
        httpx2_mock.add_response(html=CHALLENGE)
        with pytest.raises(BotChallengeError):
            SyncTransport().get("https://pypi.org/user/x/")
        assert len(httpx2_mock.get_requests()) == 1

    def test_json_mentioning_the_challenge_is_fine(self, httpx2_mock, fast):
        httpx2_mock.add_response(json={"summary": "<title>Client Challenge</title>"})
        assert SyncTransport(fast).get(URL).status_code == 200


class TestDownload:
    async def test_verified_file_is_written(self, httpx2_mock, fast, tmp_path):
        httpx2_mock.add_response(content=b"data")
        dest = tmp_path / "f.whl"
        async with AsyncTransport(fast) as transport:
            await transport.download(URL, dest, hashlib.sha256(b"data").hexdigest())
        assert dest.read_bytes() == b"data"
        assert list(tmp_path.iterdir()) == [dest]

    async def test_mismatch_leaves_nothing(self, httpx2_mock, fast, tmp_path):
        httpx2_mock.add_response(content=b"tampered")
        async with AsyncTransport(fast) as transport:
            with pytest.raises(ChecksumMismatchError):
                await transport.download(URL, tmp_path / "f.whl", "0" * 64)
        assert list(tmp_path.iterdir()) == []

    async def test_retry_starts_the_file_again(self, httpx2_mock, fast, tmp_path):
        httpx2_mock.add_response(status_code=503)
        httpx2_mock.add_response(content=b"data")
        async with AsyncTransport(fast) as transport:
            await transport.download(
                URL, tmp_path / "f", hashlib.sha256(b"data").hexdigest()
            )
        assert (tmp_path / "f").read_bytes() == b"data"

    async def test_missing_file_raises(self, httpx2_mock, fast, tmp_path):
        httpx2_mock.add_response(status_code=404)
        async with AsyncTransport(fast) as transport:
            with pytest.raises(httpx2.HTTPStatusError):
                await transport.download(URL, tmp_path / "f", None)
