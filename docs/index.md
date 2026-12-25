# pypi-librarian

A Python library and command line tool for reading PyPI: metadata, files, owners, changes and search.

It uses PyPI's official APIs wherever they have the answer. Where PyPI has removed a feature, it offers other sources, and you choose whether to use them.

```bash
pypi-librarian info requests
pypi-librarian browse "Framework :: Flask" --source clickhouse
```

```python
from pypi_librarian import Repository

repo = Repository()
project = repo.get_project("requests")
print(project.info.version)
```

## Where to look

| Page | What it covers |
|---|---|
| [Getting Started](getting-started.md) | Installing and first steps |
| [Data Sources](data-sources.md) | Where each answer comes from, and the fallbacks |
| [Good Manners](good-manners.md) | Rate limits, caching and identifying yourself |
| [Moving from XML-RPC](xmlrpc.md) | What replaced each old method |
| [CLI Reference](cli.md) | Every command and option |
| [Python API](api.md) | `Repository` and the classes behind it |
| [Data Models](models.md) | The dataclasses you get back |
| [Bulk Operations](bulk.md) | Downloading files and keeping metadata in sync |
| [Enrichment](enrichment.md) | Download counts, GitHub data and health scores |
| [Configuration](configuration.md) | Every setting |
| [Releasing](releasing.md) | For maintainers |
