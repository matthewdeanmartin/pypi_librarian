# Bulk Operations

Before a large job, read [Good Manners](good-manners.md). One request may answer your question.

## Downloading files

```python
from pypi_librarian import DownloadPolicy, Repository

repo = Repository()
result = repo.download("requests", dest_dir="./dist")

results = repo.download_many(
    ["requests", "flask"],
    dest_dir="./dist",
    policy=DownloadPolicy(file_types=["bdist_wheel"]),
    resume=True,
)
for result in results:
    print(result.name, result.files, result.errors)
```

- Files are saved as `<dest_dir>/<name>/<version>/<file>`. One that is already there is skipped.
- Each is checked against its published SHA-256. A file that fails is deleted and listed in `errors`.
- A file appears under its real name only once it is complete.
- One package failing does not stop the others.

With `resume=True`, finished packages are recorded in `.pypi_checkpoint.ndjson` as they complete, and later runs with `resume=True` skip them.

`Downloader` offers the same as a class, with async methods `download_one`, `download_many` and `go_or_resume`.

## Keeping metadata in sync

```python
repo.fetch_metadata("./metadata", names=["requests", "flask"])
```

This writes `<name>.json` for each project, using its normalized name, and records serials and ETags in `.pypi_manifest.ndjson`. Run it again to refresh:

- With `names`, projects checked in the last 15 minutes are skipped. For the rest, PyPI is asked whether they changed.
- Without `names`, one request for the index shows what changed, and only those projects are fetched.

A project deleted from PyPI keeps its file.

Fetching the whole index needs `everything=True`, or a `limit`:

```python
repo.fetch_metadata("./metadata", limit=500)
```

With a limit, each run continues where the last one stopped.

## Speed

Both follow the rate in [`HttpConfig`](configuration.md). Bulk jobs are slow by default, on purpose. `max_concurrency` on `Repository`, or `max_workers` on `DownloadPolicy`, lets slow responses overlap, but does not raise the rate.
