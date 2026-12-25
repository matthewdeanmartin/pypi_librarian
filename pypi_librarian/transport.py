"""The only place this package opens a network connection.

Both transports run the same policy: identify the client, answer from cache while the
server allows it, revalidate with ``ETag``, space requests out, obey ``Retry-After``
and refuse to treat a bot challenge as data.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import random
import time
from collections.abc import Awaitable, Callable, Generator, Mapping
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import httpx2

from pypi_librarian.config import HttpConfig
from pypi_librarian.errors import (
    BotChallengeError,
    ChecksumMismatchError,
    RateLimitedError,
)
from pypi_librarian.http_cache import CacheEntry, HttpCache
from pypi_librarian.rate_limit import throttle_for

__all__ = ["AsyncTransport", "SyncTransport"]

logger = logging.getLogger(__name__)

_RETRIED_STATUSES = frozenset({429, 500, 502, 503, 504})
_RETRIED_ERRORS = (
    httpx2.TimeoutException,
    httpx2.NetworkError,
    httpx2.RemoteProtocolError,
)
_FIRST_BACKOFF = 2.0

# Tests replace these.
_sleep = time.sleep
_async_sleep = asyncio.sleep

# A step is either a number of seconds to sleep or the headers to send.
_Flow = Generator[float | dict[str, str], httpx2.Response | None, httpx2.Response]


def _is_challenge(response: httpx2.Response) -> bool:
    if "html" not in response.headers.get("content-type", ""):
        return False
    body = response.content[:8192]
    return b"<title>Client Challenge</title>" in body or b"/_fs-ch-" in body


def _retry_after(response: httpx2.Response) -> float | None:
    value = response.headers.get("retry-after")
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


class _Transport:
    """Policy shared by the sync and async transports."""

    def __init__(self, config: HttpConfig | None = None) -> None:
        self.config = config or HttpConfig()
        self.cache = HttpCache(self.config.cache_dir) if self.config.use_cache else None

    def _client_options(self) -> dict[str, Any]:
        return {
            "timeout": self.config.timeout,
            "follow_redirects": True,
            "headers": {"User-Agent": self.config.user_agent},
        }

    def _cached_get(
        self, url: httpx2.URL, headers: Mapping[str, str] | None, min_ttl: float
    ) -> _Flow:
        sent = {"Accept": "*/*", **(headers or {})}
        names = {name.lower() for name in sent}
        # Authenticated and caller-validated requests manage their own freshness.
        shareable = names.isdisjoint({"authorization", "if-none-match"})
        cache = self.cache if shareable else None
        key, accept = str(url), sent["Accept"]

        entry = cache.load(key, accept) if cache else None
        if entry and entry.is_fresh():
            return self._from_cache(entry)
        if entry and entry.etag:
            sent["If-None-Match"] = entry.etag

        response = yield from self._polite_send(url, sent)
        if cache and entry and response.status_code == 304:
            merged = {**entry.headers, **response.headers}
            cache.store(key, accept, merged, entry.content, min_ttl)
            return self._from_cache(entry)
        if cache and response.status_code == 200:
            cache.store(key, accept, response.headers, response.content, min_ttl)
        return response

    @staticmethod
    def _from_cache(entry: CacheEntry) -> httpx2.Response:
        return httpx2.Response(
            200,
            headers=entry.headers,
            content=entry.content,
            request=httpx2.Request("GET", entry.url),
        )

    def _polite_send(self, url: httpx2.URL, headers: dict[str, str]) -> _Flow:
        throttle = throttle_for(url.host)
        interval = self.config.interval_for(url.host)
        for attempt in range(self.config.max_retries + 1):
            last = attempt == self.config.max_retries
            backoff = _FIRST_BACKOFF * 2**attempt
            backoff += random.uniform(0, 1)  # nosec B311 - jitter, not a secret
            yield throttle.reserve(interval)
            try:
                response = yield headers
            except _RETRIED_ERRORS as exc:
                if last:
                    raise
                logger.warning("%s from %s; retrying", type(exc).__name__, url.host)
                throttle.pause(backoff)
                continue
            if response is None:  # pragma: no cover - driver contract
                raise RuntimeError("transport driver returned no response")
            if _is_challenge(response):
                raise BotChallengeError(
                    f"{url} is behind bot protection and needs a browser"
                )
            if response.status_code not in _RETRIED_STATUSES or (
                "x-clickhouse-exception-code" in response.headers
            ):  # ClickHouse answers 500 to a mistake in the query itself
                return response

            asked = _retry_after(response)
            wait = backoff if asked is None else asked
            throttle.pause(wait)
            if last or wait > self.config.max_wait:
                if response.status_code == 429 or asked is not None:
                    raise RateLimitedError(
                        f"{url.host} answered {response.status_code} and asked for a "
                        f"{wait:.0f}s pause",
                        retry_after=wait,
                    )
                return response
            logger.warning(
                "%s answered %d; waiting %.0fs", url.host, response.status_code, wait
            )
        raise AssertionError("unreachable")  # pragma: no cover


def _url(url: str, params: Mapping[str, str | int] | None) -> httpx2.URL:
    parsed = httpx2.URL(url)
    return parsed.copy_merge_params(dict(params)) if params else parsed


class SyncTransport(_Transport):
    """Blocking transport."""

    def __init__(self, config: HttpConfig | None = None) -> None:
        super().__init__(config)
        self._client: httpx2.Client | None = None

    def get(
        self,
        url: str,
        *,
        params: Mapping[str, str | int] | None = None,
        headers: Mapping[str, str] | None = None,
        min_ttl: float = 0.0,
    ) -> httpx2.Response:
        """GET *url*. Error statuses are returned, not raised."""
        target = _url(url, params)

        def send(sent: dict[str, str]) -> httpx2.Response:
            return self._open().get(target, headers=sent)

        return self._drive(self._cached_get(target, headers, min_ttl), send)

    def post(
        self, url: str, *, content: bytes, headers: Mapping[str, str]
    ) -> httpx2.Response:
        """POST *content*. Never cached; only use it for calls that are safe to repeat."""
        target = _url(url, None)

        def send(sent: dict[str, str]) -> httpx2.Response:
            return self._open().post(target, content=content, headers=sent)

        return self._drive(self._polite_send(target, dict(headers)), send)

    def _drive(
        self, flow: _Flow, send: Callable[[dict[str, str]], httpx2.Response]
    ) -> httpx2.Response:
        try:
            step = next(flow)
            while True:
                if isinstance(step, float):
                    if step > 0:
                        _sleep(step)
                    step = next(flow)
                    continue
                try:
                    response = send(step)
                except httpx2.TransportError as exc:
                    step = flow.throw(exc)
                else:
                    step = flow.send(response)
        except StopIteration as stop:
            result: httpx2.Response = stop.value
            return result

    def _open(self) -> httpx2.Client:
        if self._client is None:
            self._client = httpx2.Client(**self._client_options())
        return self._client

    def close(self) -> None:
        """Close the connection pool. The transport reopens it if used again."""
        if self._client is not None:
            self._client.close()
            self._client = None


class AsyncTransport(_Transport):
    """Async transport. Use one per event loop, as an async context manager."""

    def __init__(self, config: HttpConfig | None = None) -> None:
        super().__init__(config)
        self._client: httpx2.AsyncClient | None = None

    async def __aenter__(self) -> AsyncTransport:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.close()

    async def get(
        self,
        url: str,
        *,
        params: Mapping[str, str | int] | None = None,
        headers: Mapping[str, str] | None = None,
        min_ttl: float = 0.0,
    ) -> httpx2.Response:
        """GET *url*. Error statuses are returned, not raised."""
        target = _url(url, params)

        async def send(sent: dict[str, str]) -> httpx2.Response:
            return await self._open().get(target, headers=sent)

        return await self._drive(self._cached_get(target, headers, min_ttl), send)

    async def download(self, url: str, dest: Path, sha256: str | None) -> None:
        """Stream *url* into *dest*, which appears only once it is complete.

        Raises :class:`ChecksumMismatchError` if *sha256* is given and differs.
        """
        target = _url(url, None)
        partial = dest.with_name(dest.name + ".part")
        digest = hashlib.sha256()

        async def send(sent: dict[str, str]) -> httpx2.Response:
            nonlocal digest
            digest = hashlib.sha256()
            async with self._open().stream("GET", target, headers=sent) as response:
                if response.status_code != 200:
                    await response.aread()
                    return response
                with open(partial, "wb") as stream:
                    async for chunk in response.aiter_bytes(chunk_size=65536):
                        stream.write(chunk)
                        digest.update(chunk)
                return httpx2.Response(200, request=response.request)

        try:
            response = await self._drive(self._polite_send(target, {}), send)
            response.raise_for_status()
            if sha256 and digest.hexdigest() != sha256:
                raise ChecksumMismatchError(
                    f"SHA256 mismatch: expected {sha256}, got {digest.hexdigest()}"
                )
            partial.replace(dest)
        finally:
            partial.unlink(missing_ok=True)

    async def _drive(
        self,
        flow: _Flow,
        send: Callable[[dict[str, str]], Awaitable[httpx2.Response]],
    ) -> httpx2.Response:
        try:
            step = next(flow)
            while True:
                if isinstance(step, float):
                    if step > 0:
                        await _async_sleep(step)
                    step = next(flow)
                    continue
                try:
                    response = await send(step)
                except httpx2.TransportError as exc:
                    step = flow.throw(exc)
                else:
                    step = flow.send(response)
        except StopIteration as stop:
            result: httpx2.Response = stop.value
            return result

    def _open(self) -> httpx2.AsyncClient:
        if self._client is None:
            self._client = httpx2.AsyncClient(**self._client_options())
        return self._client

    async def close(self) -> None:
        """Close the connection pool."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None
