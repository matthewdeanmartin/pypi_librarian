# CLI Reference

```
pypi-librarian [global options] <command> [options]
```

## Global options

These go before the command.

| Option | Default | Description |
|---|---|---|
| `--index-url URL` | `https://pypi.org` | Package index to use |
| `--contact TEXT` | `PYPI_LIBRARIAN_CONTACT` | Email or URL to send in the `User-Agent` |
| `--rate R` | `1` | Requests per second to each host. [Public hosts have a ceiling](good-manners.md#going-faster) |
| `--no-cache` | off | Do not use the HTTP cache |
| `--log-level LEVEL` | `WARNING` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` |
| `--version` | | Print the version and exit |

## Exit codes

| Code | Meaning |
|---|---|
| `0` | Success |
| `1` | Not found, invalid input, or some downloads failed |
| `2` | Network failure, rate limit or unavailable source |

Results go to standard output. Errors, counts and credits go to standard error.

## Looking at one package

| Command | Shows |
|---|---|
| `info PACKAGE` | Metadata of the latest release |
| `versions PACKAGE` | Every version with files, its file count, and whether it is yanked |
| `owners PACKAGE` | The organization and users who can publish it |
| `updates PACKAGE` | Its recent releases, from RSS |
| `metadata PACKAGE` | Core metadata as JSON |
| `enrich PACKAGE` | [Downloads, GitHub data and a health score](enrichment.md) |

`metadata` takes `--version V` (or `-V`), and `--use-local-cache` to look in your uv and pip caches first:

```bash
pypi-librarian metadata flask --version 3.0.0 --use-local-cache
```

`enrich` takes `--with downloads,github,health` to choose what to fetch, and `--github-token`.

## Looking across PyPI

### `latest` and `updates`

`latest` shows newly created projects. `updates` shows recent releases of any project.

### `changed`

```bash
pypi-librarian changed                    # print the current serial
pypi-librarian changed --since 45682026   # list projects changed after it
```

Each line is a serial and a project name, oldest change first. The current serial goes to standard error; keep it for next time.

### `user`

```bash
pypi-librarian user matthewdeanmartin
pypi-librarian user matthewdeanmartin --source ecosystems
```

Lists the packages a user maintains. `--source` is `xmlrpc` (PyPI, the default) or [`ecosystems`](data-sources.md#packages-by-user-ecosystems).

### `browse` and `search`

```bash
pypi-librarian browse "Framework :: Flask" "Topic :: Database" --source clickhouse
pypi-librarian search "static site" --source clickhouse
```

`browse` finds packages that have all the classifiers. `search` matches names and summaries. PyPI cannot answer these, so `--source` is required: [`clickhouse` or `bigquery`](data-sources.md#finding-packages-clickhouse-and-bigquery).

## Downloading

### `download`

```bash
pypi-librarian download requests --dest ./dist
pypi-librarian download requests --version 2.31.0 --types bdist_wheel
```

### `download-many`

```bash
pypi-librarian download-many --from-file packages.txt --dest ./dist --resume
```

The file has one package name per line. Blank lines and lines starting with `#` are ignored.

| Option | Default | Description |
|---|---|---|
| `--dest DIR` | `.` | Folder to write to, as `<name>/<version>/<file>` |
| `--types TYPES` | `bdist_wheel,sdist` | File types, or `all` |
| `--version V` | latest | `download` only |
| `--workers N` | `1` | `download-many` only. At most 4 on public hosts |
| `--resume` | off | `download-many` only. Skip packages an earlier `--resume` run finished |

### `fetch-metadata`

```bash
pypi-librarian fetch-metadata --from-file packages.txt --dest ./metadata
```

Saves one JSON file per package. Run it again to refresh those that changed.

| Option | Default | Description |
|---|---|---|
| `--dest DIR` | `metadata` | Folder to write to |
| `--from-file FILE` | whole index | Packages to fetch |
| `--limit N` | no limit | Most packages to request in this run |
| `--workers N` | `1` | At most 4 on public hosts |
| `--everything` | off | Needed to request the whole index without a limit. [Takes over a week](good-manners.md#large-jobs) |

## `cache`

`cache info` shows where the HTTP cache is and its size. `cache clear` empties it.
