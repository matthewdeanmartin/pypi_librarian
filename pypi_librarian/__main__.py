"""
pypi-librarian — CLI for querying PyPI metadata and downloading packages.

Usage examples::

    pypi-librarian info requests
    pypi-librarian metadata requests --version 2.32.3
    pypi-librarian download requests --dest ./packages
    pypi-librarian changed --since 45682026
    pypi-librarian browse "Framework :: Flask" --source clickhouse
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Sequence
from dataclasses import asdict, replace
from pathlib import Path

import httpx2

from pypi_librarian._version import __version__
from pypi_librarian.class_repo import Repository
from pypi_librarian.config import DEFAULT_RATE, DEFAULT_WORKERS, HttpConfig
from pypi_librarian.download import DownloadPolicy, DownloadResult
from pypi_librarian.errors import PypiLibrarianError
from pypi_librarian.http_cache import HttpCache
from pypi_librarian.warehouses import WarehouseHit

__all__ = ["main"]

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pypi-librarian",
        description="Query PyPI package metadata and download distributions.",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    parser.add_argument(
        "--log-level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        default="WARNING",
        metavar="LEVEL",
        help="Logging verbosity (default: WARNING).",
    )
    parser.add_argument(
        "--index-url",
        default="https://pypi.org",
        help="Package index to use (default: https://pypi.org).",
    )
    parser.add_argument(
        "--contact",
        help="Email or URL to send in the User-Agent (or PYPI_LIBRARIAN_CONTACT).",
    )
    parser.add_argument(
        "--rate",
        type=float,
        default=DEFAULT_RATE,
        help=f"Requests per second to each host (default: {DEFAULT_RATE:g}).",
    )
    parser.add_argument(
        "--no-cache", action="store_true", help="Do not use the HTTP cache."
    )

    sub = parser.add_subparsers(dest="command", required=True)

    def command(name: str, help_text: str) -> argparse.ArgumentParser:
        return sub.add_parser(name, help=help_text, description=help_text)

    def package_command(name: str, help_text: str) -> argparse.ArgumentParser:
        found = command(name, help_text)
        found.add_argument("package", help="Package name on PyPI.")
        return found

    package_command("info", "Print metadata for a package.")
    package_command("versions", "List all versions of a package.")
    package_command("owners", "Show who can publish a package.")

    meta = package_command("metadata", "Print a release's core metadata as JSON.")
    meta.add_argument("--version", "-V", dest="pkg_version", help="Default: latest.")
    meta.add_argument(
        "--use-local-cache",
        action="store_true",
        help="Look in this machine's uv and pip caches first.",
    )

    user = command("user", "List the packages a PyPI user maintains.")
    user.add_argument("user", help="PyPI username.")
    user.add_argument(
        "--source",
        choices=["xmlrpc", "ecosystems"],
        default="xmlrpc",
        help="xmlrpc asks PyPI (default); ecosystems asks ecosyste.ms.",
    )

    command("latest", "Show newest packages from the RSS feed.")
    updates = command("updates", "Show recent releases from the RSS feed.")
    updates.add_argument("package", nargs="?", help="Only this package.")

    changed = command("changed", "List projects changed since a serial.")
    changed.add_argument(
        "--since", type=int, help="Omit to print only the current serial."
    )

    for name, argument, help_text in (
        ("browse", "classifier", "Find packages that have all the given classifiers."),
        ("search", "text", "Find packages by text in their name or summary."),
    ):
        find = command(name, help_text + " Uses a dataset outside pypi.org.")
        find.add_argument(argument, nargs="+" if name == "browse" else None)
        find.add_argument(
            "--source",
            choices=["clickhouse", "bigquery"],
            required=True,
            help="clickhouse is free and some days behind; bigquery is PyPI's "
            "official dataset and needs a Google Cloud account.",
        )

    download = package_command("download", "Download files for a package.")
    download.add_argument(
        "--version", "-V", dest="pkg_version", help="Default: latest."
    )
    many = command("download-many", "Download files for multiple packages.")
    many.add_argument(
        "--from-file", required=True, help="Text file with one package per line."
    )
    many.add_argument(
        "--resume", action="store_true", help="Skip packages already completed."
    )
    fetch = command("fetch-metadata", "Save or refresh JSON metadata in a folder.")
    fetch.add_argument("--from-file", help="Text file with one package per line.")
    fetch.add_argument(
        "--limit", type=int, default=0, help="Most packages to request (default: all)."
    )
    fetch.add_argument(
        "--everything",
        action="store_true",
        help="Confirm requesting every project on the index. Takes days.",
    )
    for bulk in (download, many):
        bulk.add_argument("--dest", default=".", help="Folder (default: .).")
        bulk.add_argument(
            "--types",
            default="bdist_wheel,sdist",
            help="Comma-separated file types (default: bdist_wheel,sdist).",
        )
    fetch.add_argument("--dest", default="metadata", help="Folder (default: metadata).")
    for bulk in (many, fetch):
        bulk.add_argument(
            "--workers",
            type=int,
            default=DEFAULT_WORKERS,
            help=f"Concurrent requests (default: {DEFAULT_WORKERS}, public limit: 4).",
        )

    enrich = package_command("enrich", "Show downloads, GitHub data and health.")
    enrich.add_argument(
        "--with",
        dest="sources",
        default="downloads,github,health",
        help="Any of downloads, github, health (default: all). Health counts only "
        "the other sources listed.",
    )
    enrich.add_argument("--github-token", help="Overrides GITHUB_TOKEN.")

    cache = command("cache", "Show or empty the HTTP cache.")
    cache.add_argument("action", choices=["info", "clear"])
    return parser


# ---------------------------------------------------------------------------
# Command handlers
# ---------------------------------------------------------------------------


def _cmd_info(args: argparse.Namespace, repo: Repository) -> int:
    info = repo.get_project(args.package).info
    print(f"Name:            {info.name}")
    print(f"Version:         {info.version}")
    print(f"Summary:         {info.summary or '(none)'}")
    print(f"Author:          {info.author or '(none)'}")
    print(f"Author email:    {info.author_email or '(none)'}")
    print(f"License:         {info.license_expression or info.license or '(none)'}")
    print(f"Requires Python: {info.requires_python or '(none)'}")
    print(f"Project URL:     {info.project_url or info.home_page or '(none)'}")
    for title, values in (
        ("Classifiers", info.classifiers),
        ("Requires", info.requires_dist),
    ):
        if values:
            print(f"{title}:")
            for value in values:
                print(f"  {value}")
    if info.yanked:
        print(f"YANKED: {info.yanked_reason or '(no reason given)'}")
    return 0


def _cmd_versions(args: argparse.Namespace, repo: Repository) -> int:
    project = repo.get_simple_project(args.package)
    if project.status != "active":
        print(
            f"Project is {project.status}: {project.status_reason or ''}".rstrip(": ")
        )
    for release in project.releases():
        count = len(release.files)
        yanked = "  yanked" if count and all(f.yanked for f in release.files) else ""
        print(f"{release.version}  ({count} file{'s' if count != 1 else ''}){yanked}")
    return 0


def _cmd_owners(args: argparse.Namespace, repo: Repository) -> int:
    ownership = repo.get_ownership(args.package)
    if ownership.organization:
        print(f"Organization: {ownership.organization}")
    for role, user in ownership.roles:
        print(f"{role}: {user}")
    return 0


def _cmd_metadata(args: argparse.Namespace, repo: Repository) -> int:
    found = repo.get_core_metadata(
        args.package, args.pkg_version, use_local_cache=args.use_local_cache
    )
    data = asdict(found)
    del data["raw"]
    print(json.dumps(data, indent=2))
    return 0


def _cmd_user(args: argparse.Namespace, repo: Repository) -> int:
    user = repo.get_user(args.user, source=args.source)
    if not user.packages:
        print(f"No packages found for {args.user}", file=sys.stderr)
        return 1
    for name in sorted(user.packages, key=str.lower):
        print(f"{name}  ({user.roles.get(name) or 'role unknown'})")
    if args.source == "ecosystems":
        print("Data from ecosyste.ms, CC BY-SA 4.0", file=sys.stderr)
    return 0


def _cmd_latest(_args: argparse.Namespace, repo: Repository) -> int:
    for package in repo.newest_packages():
        print(package.title)
        print(f"  {package.link}")
        if package.description:
            print(f"  {package.description}")
    return 0


def _cmd_updates(args: argparse.Namespace, repo: Repository) -> int:
    if args.package:
        releases = repo.project_updates(args.package)
    else:
        releases = repo.latest_updates()
    for release in releases:
        print(f"{release.title}  {release.published}")
    return 0


def _cmd_changed(args: argparse.Namespace, repo: Repository) -> int:
    index = repo.get_index()
    if args.since is not None:
        for name, serial in index.changed_since(args.since).items():
            print(f"{serial}  {name}")
    print(f"Current serial: {index.last_serial}", file=sys.stderr)
    return 0


def _print_hits(hits: list[WarehouseHit], source: str) -> int:
    for hit in hits:
        print(f"{hit.name} {hit.version}  {hit.summary}".rstrip())
    print(f"{len(hits)} packages, from {source}", file=sys.stderr)
    return 0


def _cmd_browse(args: argparse.Namespace, repo: Repository) -> int:
    return _print_hits(repo.browse(args.classifier, source=args.source), args.source)


def _cmd_search(args: argparse.Namespace, repo: Repository) -> int:
    return _print_hits(repo.search(args.text, source=args.source), args.source)


def _policy(args: argparse.Namespace, workers: int = DEFAULT_WORKERS) -> DownloadPolicy:
    types = [t.strip() for t in args.types.split(",")]
    return DownloadPolicy(file_types=types, max_workers=workers)


def _print_result(result: DownloadResult) -> None:
    for error in result.errors:
        print(f"  {result.name}: ERROR: {error}", file=sys.stderr)
    for path in result.files:
        print(f"  {result.name}: {path}")
    for skipped in result.skipped:
        print(f"  {result.name}: skipped {skipped}")


def _cmd_download(args: argparse.Namespace, repo: Repository) -> int:
    result = repo.download(args.package, args.pkg_version, args.dest, _policy(args))
    _print_result(result)
    print(
        f"\n{result.name} {result.version}: {len(result.files)} downloaded, "
        f"{len(result.skipped)} skipped, {len(result.errors)} errors"
    )
    return 1 if result.errors else 0


def _read_names(path: str) -> list[str]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    names = [line.strip() for line in lines]
    names = [name for name in names if name and not name.startswith("#")]
    if not names:
        raise ValueError(f"No packages in {path}")
    return names


def _cmd_download_many(args: argparse.Namespace, repo: Repository) -> int:
    results = repo.download_many(
        _read_names(args.from_file),
        args.dest,
        _policy(args, args.workers),
        resume=args.resume,
    )
    for result in results:
        _print_result(result)
    errors = sum(len(r.errors) for r in results)
    print(
        f"\n{len(results)} packages, {sum(len(r.files) for r in results)} files "
        f"downloaded, {errors} errors"
    )
    return 1 if errors else 0


def _cmd_fetch_metadata(args: argparse.Namespace, repo: Repository) -> int:
    names = _read_names(args.from_file) if args.from_file else None
    count = repo.fetch_metadata(args.dest, names, args.limit, args.everything)
    print(f"Wrote metadata for {count} new or changed packages into {args.dest}")
    return 0


def _cmd_enrich(args: argparse.Namespace, repo: Repository) -> int:
    sources = {s.strip() for s in args.sources.split(",")}
    unknown = sources - {"downloads", "github", "health"}
    if unknown:
        raise ValueError(f"Unknown enrichment: {', '.join(sorted(unknown))}")
    project = repo.get_project(args.package)
    print(f"Package: {project.info.name}  {project.info.version}")

    stats = github = None
    if "downloads" in sources:
        stats = repo.get_download_stats(args.package)
        if stats is None:
            print("\nDownload stats: not available on pypistats")
        else:
            print("\nDownload stats (pypistats.org):")
            print(f"  Last day:   {stats.last_day:,}")
            print(f"  Last week:  {stats.last_week:,}")
            print(f"  Last month: {stats.last_month:,}")

    if "github" in sources:
        github = repo.get_github_info(args.package, token=args.github_token)
        if github is None:
            print("\nGitHub: no repository found")
        else:
            print(f"\nGitHub ({github.owner}/{github.repo}):")
            print(f"  Stars:       {github.stars:,}")
            print(f"  Forks:       {github.forks:,}")
            print(f"  Open issues: {github.open_issues:,}")
            print(f"  Last push:   {github.last_push or '(unknown)'}")
            if github.archived:
                print("  ** ARCHIVED **")

    if "health" in sources:
        health = repo.score(project, stats=stats, github=github)
        print(f"\nHealth score: {health.score:.2f} / 1.00")
        if health.notes:
            print("  Issues:")
            for note in health.notes:
                print(f"    - {note}")
    return 0


def _cmd_cache(args: argparse.Namespace, repo: Repository) -> int:
    cache = HttpCache(repo.config.cache_dir)
    if args.action == "clear":
        print(f"Removed {cache.clear()} entries from {cache.directory}")
    else:
        entries, size = cache.size()
        print(f"{cache.directory}: {entries} entries, {size / 1e6:.1f} MB")
    return 0


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

_HANDLERS = {
    "info": _cmd_info,
    "versions": _cmd_versions,
    "owners": _cmd_owners,
    "metadata": _cmd_metadata,
    "user": _cmd_user,
    "latest": _cmd_latest,
    "updates": _cmd_updates,
    "changed": _cmd_changed,
    "browse": _cmd_browse,
    "search": _cmd_search,
    "download": _cmd_download,
    "download-many": _cmd_download_many,
    "fetch-metadata": _cmd_fetch_metadata,
    "enrich": _cmd_enrich,
    "cache": _cmd_cache,
}


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI. Returns 0 on success, 1 for a bad request, 2 for a failure."""
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(levelname)s %(name)s: %(message)s",
    )
    # httpx2 logs every request at INFO, which drowns out our own messages.
    logging.getLogger("httpx2").setLevel(max(logging.WARNING, logging.root.level))
    if isinstance(sys.stdout.encoding, str) and hasattr(sys.stdout, "reconfigure"):
        # Summaries hold any character; a legacy Windows console cannot print them all.
        sys.stdout.reconfigure(errors="replace")

    repo = None
    try:
        config = HttpConfig(rate=args.rate, use_cache=not args.no_cache)
        if args.contact:
            config = replace(config, contact=args.contact)
        repo = Repository(args.index_url, getattr(args, "workers", 1), config)
        return _HANDLERS[args.command](args, repo)
    except (ValueError, FileNotFoundError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (PypiLibrarianError, httpx2.HTTPError, OSError) as exc:
        logger.debug("Command failed", exc_info=True)
        print(f"Error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    finally:
        if repo is not None:
            repo.close()


if __name__ == "__main__":
    sys.exit(main())
