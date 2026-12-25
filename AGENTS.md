# AGENTS.md — Notes for AI agents working on this project

## Build & Run Commands

- **Always use `uv run`** to execute commands. Never use bare `python`, `pip install`, or `python -m pytest`. Examples:
  ```bash
  uv run pytest -m "not integration" -x -v
  uv run mypy pypi_librarian
  uv run ruff check .
  uv run python -m pypi_librarian info requests
  ```
- Dependencies are managed in `pyproject.toml` under `[project.dependencies]` and `[dependency-groups]`. `uv` resolves and installs them automatically — do not run `pip install` separately.
- `make check` runs everything CI runs. `make test-live` calls the real services.

## Rules that must hold

- **Be a good citizen of PyPI.** Follow https://docs.pypi.org/api/: serial requests, an
  identifying `User-Agent`, `ETag` caching, `Retry-After`. Do not raise the defaults in
  `config.py`, add an unlimited mode, or work around the bot challenge.
- **All network traffic goes through `transport.py`.** Never create an `httpx2` client or
  `ServerProxy` elsewhere; a test enforces this. It is what applies the rules above.
- **XML-RPC stays until PyPI turns it off.** Owner's decision. Do not drop a method because
  it is deprecated. When PyPI removes one, move it to `xmlrpc_compat.py`.
- **Services outside pypi.org are opt-in.** The caller names them (`source="clickhouse"`).
  Never fall back to one silently.
- **Failures are not empty results.** Raise. Do not return `[]` or `None` for a rate limit,
  a challenge or a changed format.

## Testing

- **Unit vs integration**: integration tests are marked `@pytest.mark.integration` and live
  in `test/test_live.py`. Run unit tests with `-m "not integration"`.
- `asyncio_mode = "auto"`: async tests need no marker.
- **Mock HTTP, not our classes.** Use the `httpx2_mock` fixture (from `httpx2-pytest`) with
  payloads copied from real replies. An invented payload once hid a crash for months.
- `conftest.py` gives every test its own HTTP cache and records sleeps in the `sleeps`
  fixture instead of waiting. The `fast` fixture is a config with the cache off.

## Architecture

| Module | Role |
|---|---|
| `class_repo.py` | `Repository`, the public entry point |
| `config.py`, `rate_limit.py`, `http_cache.py`, `transport.py` | How requests are made |
| `json_endpoints.py`, `simple_endpoints.py`, `rss_endpoints.py`, `xmlrpc_endpoints.py` | PyPI's APIs |
| `local_cache.py`, `warehouses.py`, `ecosystems.py` | Fallback sources |
| `core_metadata.py`, `models.py`, `errors.py` | Types |
| `download.py`, `fetch_metadata.py` | Bulk jobs, async inside with sync wrappers |
| `pypistats.py`, `github.py`, `health.py` | Enrichment |
| `xmlrpc_compat.py` | Old XML-RPC method names |

- The request policy is written once, as a generator (`_Transport._cached_get`) that the
  sync and async transports both drive.
- The throttle is per host and shared by the whole process.
- `Project.releases` is loaded on first use from the Index API. Do not go back to the JSON
  API's `releases` key; PyPI deprecated it.
- Dependencies are `httpx2` and `packaging`. Do not add `requests`, `lxml` or `tenacity`.
  Note that it is `httpx2`, not `httpx`.

## Docs and releases

- User documentation is in `docs/`, listed in `zensical.toml`. `docs/changelog.md` is a
  copy: run `make docs-changelog`.
- Add changelog entries with `uv run kaclm add -t fixed -m "..."`, written for users. Do not
  put work logs or verification notes in the README.
- Releases run in CI. See `docs/releasing.md`. Do not bump versions by hand.
- After editing a workflow, run `gh actions-lock --no-interactive` and `make actions-check`.
- `spec/` is history, not a description of the current code.
