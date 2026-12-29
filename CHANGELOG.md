# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]
### Changed
- Repeated `fetch-metadata` runs use less memory when loading a long manifest.

## [1.0.0] - 2026-12-25
### Changed
- Replace direct HTTPX clients with HTTPX2; HTTPS now uses the operating system trust store.
- Requests are made one at a time, at most one per second per host, instead of ten at once and ten per second. Raise `HttpConfig.rate` if you need to; public hosts have a ceiling.
- Every request identifies this library in the User-Agent. Add your own contact with `HttpConfig.contact` or `PYPI_LIBRARIAN_CONTACT`.
- Responses are cached on disk and revalidated with ETag.
- `Project.releases` comes from the Index API on first use, because PyPI deprecated the JSON key it used. Versions that have no files are no longer listed.
- `fetch-metadata` refreshes packages that changed instead of skipping every file it already has. Fetching the whole index now needs `--everything`.
- `download` and `download-many` exit with 1 if any file failed.
- `--rate` is a global option, given before the command, and there is no unlimited setting.

### Added
- Python 3.15 support.
- Async support
- Look up what changed on PyPI since a serial with `get_index().changed_since()` or the `changed` command, using one cacheable request.
- Read a release's core metadata without downloading it: `get_core_metadata()` and the `metadata` command use the small metadata file PyPI serves for each wheel, and fall back to the JSON API.
- Reuse metadata already in this machine's uv and pip caches with `LocalCacheSource` or `metadata --use-local-cache`.
- Find packages by classifier or text with `browse` and `search`, from ClickHouse's public playground or PyPI's BigQuery dataset (`bigquery` extra).
- See who can publish a package with `get_ownership()` and the `owners` command.
- List a user's packages from ecosyste.ms with `source="ecosystems"`, for when PyPI's own method is unavailable.
- `XmlRpcCompat` keeps code written for PyPI's XML-RPC methods working, including most of the methods PyPI has removed.
- `Repository.xmlrpc` and `iter_changes()` cover the XML-RPC methods PyPI still serves.
- Commands `user`, `updates` and `cache`, and global options `--index-url`, `--contact`, `--rate` and `--no-cache`.

### Security
- Fix urllib3 vulnerability (SNYK-PYTHON-URLLIB3-14192442, SNYK-PYTHON-URLLIB3-14192443) by pinning transitive dependencies

### Removed
- Scraping of PyPI's HTML pages, which are now behind a bot challenge, along with the `lxml` and `tenacity` dependencies.
- `Repository.search_projects()`, which always failed. Use `search()`.

### Fixed
- Download statistics and `health_score()` no longer crash on pypistats' reply.
- `get_user()` raises on errors and rate limits instead of reporting a user with no packages.
- A bot challenge raises `BotChallengeError` instead of being returned as page content.
- Package names, feeds and user lookups use the configured index instead of always pypi.org.
- GitHub repositories are found through any project link, such as Source, and not only Homepage.
- Health scores count SPDX license expressions, and `enrich` includes the download and GitHub data it shows.
- Server errors and `Retry-After` are honoured with a pause and retry.

## [0.1.9] - 2019-02-05
### Added
- Metadata fetching in bulk
- Initial minimal client implementation

[Unreleased]: https://github.com/matthewdeanmartin/pypi_librarian/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/matthewdeanmartin/pypi_librarian/compare/v0.1.9...v1.0.0
[0.1.9]: https://github.com/matthewdeanmartin/pypi_librarian/releases/tag/v0.1.9
