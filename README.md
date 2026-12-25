# pypi-librarian

[Product page](https://matthewdeanmartin.github.io/pypi_librarian/)

A Python library and command line tool for reading [PyPI](https://pypi.org): metadata, files, owners, changes and search.

PyPI's XML-RPC API used to do most of this. Many of its methods are gone, and PyPI's web pages now sit behind a bot challenge. pypi-librarian does each job with whatever works today, prefers PyPI's official APIs, and tells you plainly when an answer comes from somewhere else.

## Install

```bash
pip install pypi_librarian
# to search PyPI's official BigQuery dataset as well
pip install 'pypi_librarian[bigquery]'
```

Needs Python 3.11 or later.

## Use it

```bash
pypi-librarian info requests
pypi-librarian metadata requests --version 2.32.3
pypi-librarian owners requests
pypi-librarian user matthewdeanmartin
pypi-librarian changed --since 45682026
pypi-librarian browse "Framework :: Flask" --source clickhouse
pypi-librarian download flask --dest ./dist
```

```python
from pypi_librarian import Repository

repo = Repository()

project = repo.get_project("requests")
print(project.info.version, project.info.summary)
for release in project.releases:
    print(release.version, len(release.files))

metadata = repo.get_core_metadata("flask")
print(metadata.requires_dist)
```

## Coming from XML-RPC

`XmlRpcCompat` has the old method names and return shapes:

```python
from pypi_librarian import Repository, XmlRpcCompat

client = XmlRpcCompat(Repository(), warehouse="clickhouse")
client.package_releases("requests")
client.browse(["Framework :: Flask"])
```

| XML-RPC method | On PyPI today | Here |
|---|---|---|
| `list_packages` | Removed | `get_index()` |
| `package_releases`, `release_urls`, `release_data` | Removed | `get_simple_project()`, `get_package()` |
| `browse` | Removed | `browse()`, from an outside dataset |
| `search` | Removed | `search()`, from an outside dataset |
| `package_roles` | Deprecated | `get_ownership()` |
| `user_packages` | Deprecated | `get_user()`, with ecosyste.ms as a fallback |
| `list_packages_with_serial` | Works | `get_index()` |
| `changelog_since_serial` | Works | `iter_changes()` or `get_index().changed_since()` |

XML-RPC methods that PyPI still serves stay supported here until PyPI switches them off.

## Good manners

PyPI is a free service that many people share. By default this library follows [PyPI's API guidance](https://docs.pypi.org/api/): it makes one request at a time, at most one a second, identifies itself, caches responses, and stops when told to. If you run it on a schedule or in bulk, add a way to reach you:

```bash
export PYPI_LIBRARIAN_CONTACT=you@example.com
```

## Other tools

- To install packages, use [pip](https://pip.pypa.io) or [uv](https://docs.astral.sh/uv/).
- To mirror PyPI, use [bandersnatch](https://bandersnatch.readthedocs.io).
- To upload, use [twine](https://twine.readthedocs.io).
- To analyse downloads in depth, use [pypistats](https://github.com/hugovk/pypistats) or [BigQuery](https://docs.pypi.org/api/bigquery/).

## Links

[Documentation](https://pypi-librarian.readthedocs.io/) ·
[Changelog](https://github.com/matthewdeanmartin/pypi_librarian/blob/master/CHANGELOG.md) ·
[Issues](https://github.com/matthewdeanmartin/pypi_librarian/issues) ·
[Contributing and releasing](https://github.com/matthewdeanmartin/pypi_librarian/blob/master/docs/releasing.md)

MIT licensed.
