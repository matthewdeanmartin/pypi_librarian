# Python API

```python
from pypi_librarian import Repository

repo = Repository()
```

## `Repository`

| Argument | Default | Description |
|---|---|---|
| `base_url` | `"https://pypi.org"` | Package index |
| `max_concurrency` | `1` | Concurrent requests in bulk methods. At most 4 on public hosts |
| `config` | `HttpConfig()` | [Rate, contact, cache and retries](configuration.md) |
| `local_cache` | `LocalCacheSource()` | uv and pip caches, for `get_core_metadata(use_local_cache=True)` |

### One project

| Method | Returns |
|---|---|
| `get_project(name)` | `Project`, with the latest metadata |
| `get_package(name, version)` | `Package`, one release and its files |
| `get_simple_project(name)` | `SimpleProject`: files, versions and status |
| `get_core_metadata(name, version=None, use_local_cache=False)` | `CoreMetadata`, [from the cheapest source](data-sources.md#core-metadata-from-the-cdn) |
| `get_ownership(name)` | `Ownership`: organization and roles |
| `project_updates(name)` | `list[NewRelease]`, from RSS |

### Across the index

| Method | Returns |
|---|---|
| `get_index()` | `IndexSnapshot` of every project |
| `get_all_package_names()` | Iterator of names |
| `newest_packages(count=40)` | `list[NewPackage]`, from RSS |
| `latest_updates(count=100)` | `list[NewRelease]`, from RSS |
| `iter_changes(serial)` | Iterator of `ChangeEvent`, from XML-RPC |

To follow changes, keep the serial between runs:

```python
index = repo.get_index()
for name in index.changed_since(previous_serial):
    print(repo.get_project(name).info.version)
previous_serial = index.last_serial
```

### Users

| Method | Returns |
|---|---|
| `get_user(name, source="xmlrpc")` | `User`, with package names and roles |
| `project_names_by_user(name, source=...)` | `list[str]` |
| `projects_by_user(name, source=...)` | `list[Project]`, one request each |

`source` is `"xmlrpc"` (PyPI) or [`"ecosystems"`](data-sources.md#packages-by-user-ecosystems). PyPI returns an empty list for a user that does not exist.

### Finding packages

| Method | Returns |
|---|---|
| `browse(classifiers, source=...)` | `list[WarehouseHit]` |
| `search(text, source=..., limit=100)` | `list[WarehouseHit]` |

`source` is required: `"clickhouse"`, `"bigquery"`, or a source object. See [Data Sources](data-sources.md#finding-packages-clickhouse-and-bigquery).

### Several projects at once

| Method | Returns |
|---|---|
| `get_many_projects(names)` | `list[Project]` |
| `get_many_packages([(name, version), ...])` | `list[Package]` |

Results keep the order given. Projects that do not exist are left out.

### Files

| Method | Returns |
|---|---|
| `download(name, version=None, dest_dir=".", policy=None)` | `DownloadResult` |
| `download_many(names, dest_dir=".", policy=None, resume=False)` | `list[DownloadResult]` |
| `fetch_metadata(dest_dir="metadata", names=None, limit=0, everything=False)` | Number of files written |

See [Bulk Operations](bulk.md).

### Enrichment

`get_download_stats(name)`, `get_github_info(name)` and `health_score(name)`. See [Enrichment](enrichment.md).

## Async

`get_many_projects_async`, `get_many_packages_async` and `get_all_package_names_async` are for code that already runs an event loop. `Downloader` and `FetchMetadata` have async methods too.

```python
projects = await repo.get_many_projects_async(["requests", "flask"])
```

`Project.releases` makes a blocking request the first time you read it. In async code, read it in a thread.

The sync methods also work where a loop is already running, such as Jupyter.

## Errors

| Exception | Meaning |
|---|---|
| `NotFoundError` | No such project, release or user. Also a `ValueError` |
| `RateLimitedError` | The server wants a longer pause than `max_wait`. See `retry_after` |
| `BotChallengeError` | The page is only for browsers |
| `RemovedApiError` | PyPI switched the method off. Also a `NotImplementedError` |
| `SourceUnavailableError` | The source cannot answer, for example a missing extra |
| `ChecksumMismatchError` | A file does not match its published hash |

All of them inherit from `PypiLibrarianError`. Other HTTP failures raise `httpx2.HTTPError`. Invalid arguments raise `ValueError`.

```python
from pypi_librarian import NotFoundError

try:
    repo.get_project("no-such-project-xyz")
except NotFoundError as exc:
    print(exc)
```
