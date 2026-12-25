# Data Sources

Requests go to PyPI, or the index you configured, unless you name another source.

## PyPI's own APIs

| Source | Used for |
|---|---|
| [JSON API](https://docs.pypi.org/api/json/) | `get_project`, `get_package`, `get_ownership`, `fetch_metadata` |
| [Index API](https://docs.pypi.org/api/index-api/) | `get_index`, `get_simple_project`, `Project.releases` |
| Metadata files on the file CDN | `get_core_metadata` |
| [RSS](https://docs.pypi.org/api/feeds/) | `newest_packages`, `latest_updates`, `project_updates` |
| [XML-RPC](https://docs.pypi.org/api/xml-rpc/) | `get_user`, `iter_changes`, `Repository.xmlrpc` |

PyPI's user and search pages answer scripts with a bot challenge, so nothing here reads HTML pages.

XML-RPC is due to be retired, with no date set. When PyPI switches a method off, calling it raises `RemovedApiError`, which names the alternative.

## Core metadata from the CDN

PyPI publishes the `METADATA` file of each wheel next to the wheel. It is small and permanently cacheable, so it is the cheapest way to read one release's dependencies:

```python
metadata = repo.get_core_metadata("flask", "3.0.0")
metadata.requires_dist
metadata.source        # "pep658"
```

The file is checked against its published hash. PyPI does not offer it for source distributions, so releases without a wheel fall back to the JSON API and have `source == "json"`.

## Your own uv and pip caches

uv and pip keep metadata for what you have installed. Reading it is fast and works offline:

```python
repo.get_core_metadata("flask", "3.0.0", use_local_cache=True)

from pypi_librarian import LocalCacheSource

cache = LocalCacheSource()
cache.projects()
cache.versions("flask")
cache.get("flask")          # newest cached version, or None
```

With an exact version that is cached, `get_core_metadata` makes no request at all. Without a version it first asks PyPI which is the latest.

This only knows packages you have used. Neither tool documents its cache layout, so a future uv or pip could make it find nothing. The caches are never modified.

## Finding packages: ClickHouse and BigQuery

PyPI has no search API. These two datasets hold the metadata of every release:

| | `clickhouse` | `bigquery` |
|---|---|---|
| Run by | ClickHouse, Inc. | Google, with data published by PyPI |
| Account | None | Google Cloud project |
| Cost | Free, within a shared quota | Free up to 1 TB scanned a month, then billed |
| Freshness | Some days behind (check `freshness()`) | See `freshness()` |
| Promises | None. It is a [public playground](https://clickhouse.com/docs/getting-started/playground) | PyPI's [recommended source](https://docs.pypi.org/api/bigquery/) for this |

Because your query leaves pypi.org, you must name the source:

```python
repo.browse(["Framework :: Flask", "Topic :: Database"], source="clickhouse")
repo.search("static site generator", source="bigquery")
```

`browse` returns projects with a release that has *all* the classifiers. `search` matches text in names and summaries. Both return one `WarehouseHit` per project, with its newest matching release.

For more control, create the source yourself:

```python
from pypi_librarian import BigQuerySource, ClickHouseSource

clickhouse = ClickHouseSource()
clickhouse.freshness()
clickhouse.top_projects(10)
clickhouse.query(
    "SELECT count() AS n FROM datasets.clickpy_projects WHERE lower(name) = {name:String}",
    param_name="flask",
)

bigquery = BigQuerySource(max_bytes_billed=50 * 10**9)
repo.browse(["Framework :: Flask"], source=bigquery)
```

BigQuery needs `pip install 'pypi_librarian[bigquery]'` and `gcloud auth application-default login`. Each query is limited to 20 GB by default. BigQuery rejects a larger one without charging for it.

## Packages by user: ecosyste.ms

`get_user` asks PyPI by default. [ecosyste.ms](https://packages.ecosyste.ms) is an independent index that can answer the same question:

```python
repo.get_user("matthewdeanmartin", source="ecosystems")
```

It can lag behind PyPI. Its data is licensed CC BY-SA 4.0 and must be credited to ecosyste.ms, and its [terms](https://ecosyste.ms/terms) limit use to personal use. Read them before you build on it.

## Considered and left out

- `pypi-data/pypi-json-data` on GitHub, which many articles recommend, was no longer available in December 2026.
- Driving a browser through the bot challenge. PyPI put it there to keep scripts out.
