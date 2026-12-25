"""Query the metadata of every PyPI release with SQL.

These replace the XML-RPC ``browse`` and ``search`` methods, which PyPI removed:

* :class:`BigQuerySource` is the dataset PyPI publishes and recommends. It needs a
  Google Cloud project, and queries beyond the free tier cost money.
* :class:`ClickHouseSource` is a public playground run by ClickHouse, Inc. It needs no
  account. It has no guarantees and lags PyPI by some days.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from pypi_librarian.errors import SourceUnavailableError
from pypi_librarian.transport import SyncTransport

__all__ = ["BigQuerySource", "ClickHouseSource", "MetadataWarehouse", "WarehouseHit"]


@dataclass(frozen=True)
class WarehouseHit:
    """A project that matched, with its newest matching release."""

    name: str
    version: str
    summary: str


class MetadataWarehouse(Protocol):
    """What both warehouses can do."""

    def browse(self, classifiers: Sequence[str]) -> list[WarehouseHit]:
        """Return projects with a release that has *all* the classifiers."""

    def search(self, text: str, limit: int = 100) -> list[WarehouseHit]:
        """Return projects whose name or summary contains *text*, ignoring case."""

    def freshness(self) -> str:
        """Return the upload time of the newest release in the dataset."""


def _require(values: Sequence[str]) -> list[str]:
    if isinstance(values, str) or not values or not all(values):
        raise ValueError("Give a non-empty list of classifiers")
    return list(values)


# ---------------------------------------------------------------------------
# ClickHouse
# ---------------------------------------------------------------------------

_DAY = 86400.0


def _tsv(value: str) -> str:
    """Escape a query parameter, which ClickHouse reads as a TSV field."""
    return (
        value.replace("\\", "\\\\")
        .replace("\t", "\\t")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )


def _array(values: Sequence[str]) -> str:
    """Write a ClickHouse array literal. Unlike strings, it is unescaped only once."""
    return "[" + ",".join("'" + _tsv(v).replace("'", "\\'") + "'" for v in values) + "]"


class ClickHouseSource:
    """ClickHouse's documented public playground.

    See https://clickhouse.com/docs/getting-started/playground. Queries are read-only
    and count against a shared quota. The data changes daily at most, so answers are
    cached for a day.
    """

    url = "https://play.clickhouse.com/"
    user = "play"
    _projects = "datasets.clickpy_projects"
    _downloads = "datasets.clickpy_pypi_downloads"

    def __init__(self, transport: SyncTransport | None = None) -> None:
        self._transport = transport or SyncTransport()

    def browse(self, classifiers: Sequence[str]) -> list[WarehouseHit]:
        """Return projects with a release that has *all* the classifiers."""
        return self._hits(
            "hasAll(classifiers, {classifiers:Array(String)})",
            "ORDER BY name",
            param_classifiers=_array(_require(classifiers)),
        )

    def search(self, text: str, limit: int = 100) -> list[WarehouseHit]:
        """Return projects whose name or summary contains *text*, ignoring case."""
        if not text.strip():
            raise ValueError("Search text is empty")
        return self._hits(
            "positionCaseInsensitiveUTF8(name, {text:String}) > 0"
            " OR positionCaseInsensitiveUTF8(summary, {text:String}) > 0",
            "ORDER BY lower(name) != lower({text:String}), name LIMIT {limit:UInt32}",
            param_text=_tsv(text),
            param_limit=limit,
        )

    def freshness(self) -> str:
        """Return the upload time of the newest release in the dataset."""
        rows = self.query(
            f"SELECT max(upload_time) AS t FROM {self._projects}"  # nosec B608 - constant
        )
        return str(rows[0]["t"])

    def top_projects(self, limit: int = 100) -> list[tuple[str, int]]:
        """Return ``(project, all-time downloads)``, most downloaded first."""
        rows = self.query(
            f"SELECT project, sum(count) AS n FROM {self._downloads}"  # nosec B608
            " GROUP BY project ORDER BY n DESC LIMIT {limit:UInt32}",
            param_limit=limit,
        )
        return [(row["project"], int(row["n"])) for row in rows]

    def query(self, sql: str, **params: str | int) -> list[dict[str, Any]]:
        """Run any read-only query. Pass values as ``param_<name>``, never inline."""
        response = self._transport.get(
            self.url,
            params={
                "user": self.user,
                "default_format": "JSON",
                "query": sql,
                **params,
            },
            min_ttl=_DAY,
        )
        try:
            data = response.json()
        except json.JSONDecodeError:
            data = {"exception": response.text[:300]}
        if response.status_code != 200 or "exception" in data:
            raise SourceUnavailableError(f"ClickHouse: {data.get('exception')}")
        rows: list[dict[str, Any]] = data["data"]
        return rows

    def _hits(self, where: str, tail: str, **params: str | int) -> list[WarehouseHit]:
        rows = self.query(
            "SELECT name, argMax(p.version, p.upload_time) AS newest,"  # nosec B608
            " argMax(p.summary, p.upload_time) AS about"
            f" FROM {self._projects} AS p WHERE {where} GROUP BY name {tail}",
            **params,
        )
        return [WarehouseHit(r["name"], r["newest"], r["about"] or "") for r in rows]


# ---------------------------------------------------------------------------
# BigQuery
# ---------------------------------------------------------------------------

_NEWEST = """
SELECT name, newest.version AS version, newest.summary AS summary
FROM (
  SELECT name, ARRAY_AGG(
    STRUCT(version, summary) ORDER BY upload_time DESC LIMIT 1
  )[OFFSET(0)] AS newest
  FROM `bigquery-public-data.pypi.distribution_metadata`
  WHERE {where}
  GROUP BY name
)
ORDER BY {order}
"""


class BigQuerySource:
    """PyPI's official BigQuery dataset. See https://docs.pypi.org/api/bigquery/.

    Install the extra with ``pip install 'pypi_librarian[bigquery]'`` and sign in with
    ``gcloud auth application-default login``.

    Args:
        client: A ``google.cloud.bigquery.Client``. One is created if omitted.
        max_bytes_billed: BigQuery refuses, free of charge, any query that would scan
            more than this. The default is 20 GB; the free tier is 1 TB a month.
    """

    def __init__(
        self, client: Any = None, *, max_bytes_billed: int = 20 * 10**9
    ) -> None:
        try:
            from google.cloud import bigquery
        except ImportError as exc:
            raise SourceUnavailableError(
                "BigQuery needs an extra: pip install 'pypi_librarian[bigquery]'"
            ) from exc
        self._bigquery = bigquery
        self._client = client if client is not None else bigquery.Client()
        self.max_bytes_billed = max_bytes_billed

    def browse(self, classifiers: Sequence[str]) -> list[WarehouseHit]:
        """Return projects with a release that has *all* the classifiers."""
        wanted = sorted(set(_require(classifiers)))
        array = self._bigquery.ArrayQueryParameter("wanted", "STRING", wanted)
        where = (
            "(SELECT COUNT(DISTINCT c) FROM UNNEST(classifiers) AS c"
            " WHERE c IN UNNEST(@wanted)) = ARRAY_LENGTH(@wanted)"
        )
        return self._hits(_NEWEST.format(where=where, order="name"), [array])

    def search(self, text: str, limit: int = 100) -> list[WarehouseHit]:
        """Return projects whose name or summary contains *text*, ignoring case."""
        if not text.strip():
            raise ValueError("Search text is empty")
        where = (
            "STRPOS(LOWER(name), LOWER(@text)) > 0"
            " OR STRPOS(LOWER(summary), LOWER(@text)) > 0"
        )
        order = "LOWER(name) != LOWER(@text), name LIMIT @limit"
        scalar = self._bigquery.ScalarQueryParameter
        return self._hits(
            _NEWEST.format(where=where, order=order),
            [scalar("text", "STRING", text), scalar("limit", "INT64", limit)],
        )

    def freshness(self) -> str:
        """Return the upload time of the newest release in the dataset."""
        rows = self._run(
            "SELECT MAX(upload_time) AS t"
            " FROM `bigquery-public-data.pypi.distribution_metadata`",
            [],
        )
        return str(rows[0]["t"])

    def _hits(self, sql: str, parameters: list[Any]) -> list[WarehouseHit]:
        rows = self._run(sql, parameters)
        return [WarehouseHit(r["name"], r["version"], r["summary"] or "") for r in rows]

    def _run(self, sql: str, parameters: list[Any]) -> list[Any]:
        config = self._bigquery.QueryJobConfig(
            query_parameters=parameters, maximum_bytes_billed=self.max_bytes_billed
        )
        return list(self._client.query(sql, job_config=config).result())
