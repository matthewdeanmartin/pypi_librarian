# Configuration

There is no configuration file. Settings are arguments, command line options or environment variables.

## `HttpConfig`

```python
from pypi_librarian import HttpConfig, Repository

repo = Repository(config=HttpConfig(contact="you@example.com", rate=2))
```

| Setting | Default | Description |
|---|---|---|
| `contact` | `PYPI_LIBRARIAN_CONTACT` | Email or URL added to the `User-Agent` |
| `rate` | `1.0` | Requests per second to each host. [Public hosts have a ceiling](good-manners.md#going-faster) |
| `use_cache` | `True` | Keep responses on disk |
| `cache_dir` | See below | Where to keep them |
| `max_retries` | `3` | Extra attempts after a 429, a 5xx or a lost connection |
| `max_wait` | `120` | Longest pause, in seconds, to accept from a server |
| `timeout` | `60` | Seconds before a request fails |

## Environment variables

| Variable | Used for |
|---|---|
| `PYPI_LIBRARIAN_CONTACT` | Default `contact` |
| `PYPI_LIBRARIAN_CACHE_DIR` | Default `cache_dir` |
| `GITHUB_TOKEN` | GitHub requests in [Enrichment](enrichment.md) |
| `UV_CACHE_DIR`, `PIP_CACHE_DIR` | Finding [local caches](data-sources.md#your-own-uv-and-pip-caches) |

## HTTP cache

| System | Location |
|---|---|
| Windows | `%LOCALAPPDATA%\pypi-librarian\cache` |
| macOS | `~/Library/Caches/pypi-librarian` |
| Linux | `$XDG_CACHE_HOME/pypi-librarian`, or `~/.cache/pypi-librarian` |

Entries are deleted about 30 days after they were last fetched or revalidated. Requests with a token are never cached. See it with `pypi-librarian cache info`, and empty it with `pypi-librarian cache clear`.

## Another index

```python
repo = Repository(base_url="https://pypi.example.com")
```

The index needs PyPI's URL layout. Name listing and versions need the JSON form of the Index API ([PEP 691](https://peps.python.org/pep-0691/)). An index without serials reports every project as serial 0, so `changed_since` finds nothing there.

`browse`, `search`, download counts and ecosyste.ms always describe pypi.org.

## Logging

The logger is `pypi_librarian`. At `WARNING` it reports pauses and retries.
