# Moving from XML-RPC

`XmlRpcCompat` offers the methods of PyPI's XML-RPC API with their original names and return shapes, so older scripts need few changes:

```python
# before
import xmlrpc.client
client = xmlrpc.client.ServerProxy("https://pypi.org/pypi")

# after
from pypi_librarian import Repository, XmlRpcCompat
client = XmlRpcCompat(Repository(), warehouse="clickhouse")

client.package_releases("requests")
```

`warehouse` is needed only for `browse` and `search`. See [Data Sources](data-sources.md#finding-packages-clickhouse-and-bigquery) for the choices.

| Method | PyPI today | `XmlRpcCompat` | For new code |
|---|---|---|---|
| `list_packages()` | Removed | Index API | `repo.get_index().projects` |
| `list_packages_with_serial()` | Works | Index API, which can be cached | `repo.get_index().projects` |
| `package_releases(name, show_hidden)` | Removed | Index API | `repo.get_simple_project(name).versions` |
| `release_urls(name, version)` | Removed | JSON API | `repo.get_package(name, version).files` |
| `release_data(name, version)` | Removed | JSON API | `repo.get_package(name, version).info` |
| `package_roles(name)` | Deprecated | Passed through | `repo.get_ownership(name)` |
| `user_packages(user)` | Deprecated | Passed through | `repo.get_user(user)` |
| `changelog_last_serial()` | Works | Passed through | `repo.get_index().last_serial` |
| `changelog_since_serial(serial)` | Works | Passed through | `repo.iter_changes(serial)` |
| `browse(classifiers)` | Removed | Warehouse | `repo.browse(classifiers, source=...)` |
| `search(spec, operator)` | Removed | Warehouse, name and summary only | `repo.search(text, source=...)` |
| `changelog`, `updated_releases` | Removed | Raises | `repo.iter_changes(serial)` |
| `top_packages` | Removed | Raises | `ClickHouseSource().top_projects()` |
| `release_downloads` | Removed | Raises | `repo.get_download_stats(name)` |

## Differences to know about

- `browse` returns each project once, at its newest matching version. PyPI listed every matching version.
- `package_releases` leaves out versions whose files are all yanked, unless `show_hidden` is true.
- Methods that raise use `RemovedApiError`, which is also a `NotImplementedError`.

## The methods that still work

`Repository.xmlrpc` calls PyPI directly:

```python
last = repo.xmlrpc.changelog_last_serial()
for event in repo.iter_changes(last - 100):
    print(event.serial, event.name, event.version, event.action)
```

They follow the same rate limit as everything else, and wait when PyPI says there were too many requests. PyPI has said XML-RPC will go, without a date. This library supports each method until then.
