# Good Manners

PyPI's [API guidance](https://docs.pypi.org/api/) asks clients to behave in a few ways. PyPI may block those that do not. This is how the defaults follow it:

| PyPI asks clients to | pypi-librarian |
|---|---|
| Make requests serially, spread over time | Makes one request at a time, at most one a second to each host |
| Send a unique `User-Agent` | Sends `pypi-librarian/<version>` and the project URL |
| Include a contact | Adds yours, if you set one |
| Respect `ETag` and caching | Reuses responses while they are fresh, then revalidates them |
| Poll RSS for new releases | Offers `latest`, `updates` and `project_updates` |
| Avoid new uses of XML-RPC | Uses it only where PyPI has nothing else, or when you ask |

It also waits when a server sends `Retry-After`, retries failures at growing intervals, and gives up after three retries. If the server asks for more than two minutes, it raises `RateLimitedError` instead of waiting.

The limit covers the whole process. Several `Repository` objects, or sync and async calls together, share it. Separate processes do not, so avoid running many at once.

## Add your contact

```bash
export PYPI_LIBRARIAN_CONTACT=you@example.com
```

or `HttpConfig(contact=...)`, or `--contact`. It goes to every service you query, so use an address you are happy to share. Nothing personal is sent unless you set it.

## Going faster

```python
from pypi_librarian import HttpConfig, Repository

repo = Repository(config=HttpConfig(rate=3), max_concurrency=2)
```

Public hosts have ceilings: 5 requests a second and 4 at once for PyPI, and less for the smaller services. A higher setting is reduced to the ceiling. There is no unlimited setting. For a private mirror your numbers are used as given.

## Large jobs

- To see what changed, use `get_index().changed_since(serial)`. It is one request, however many projects changed.
- To analyse all of PyPI, use [BigQuery](data-sources.md#finding-packages-clickhouse-and-bigquery) instead of requesting every project.
- To copy PyPI, use [bandersnatch](https://bandersnatch.readthedocs.io).

`fetch-metadata` can request every project, but only if you add `--everything`. At one request a second that takes more than a week.

## Other services

| Service | Rule it sets | What happens here |
|---|---|---|
| pypistats.org | At most one request per endpoint per day | Answers are kept for a day |
| ClickHouse playground | Shared quota | Answers are kept for a day, with at least 1.2 s between queries |
| ecosyste.ms | Contact address for its "polite pool" | Your contact is sent if you set one |
| GitHub | 60 requests an hour without a token | `RateLimitedError` when used up |
