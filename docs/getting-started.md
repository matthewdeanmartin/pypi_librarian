# Getting Started

## Install

```bash
pip install pypi_librarian      # or: uv add pypi_librarian
pypi-librarian --version
```

Needs Python 3.11 or later, on Linux, macOS or Windows.

## From the command line

```bash
pypi-librarian info httpx            # metadata
pypi-librarian versions httpx        # every version
pypi-librarian metadata httpx        # core metadata as JSON
pypi-librarian owners httpx          # who can publish it
pypi-librarian updates               # recent releases on PyPI
pypi-librarian download httpx --dest ./downloads
```

## From Python

```python
from pypi_librarian import Repository

repo = Repository()
project = repo.get_project("httpx")

print(project.name)
print(project.info.version)
print(project.info.requires_python)

for release in project.releases:      # one more request, on first use
    print(release.version, len(release.files), "file(s)")
```

## Before you automate it

Set a contact, so that PyPI's operators can reach you instead of blocking you:

```bash
export PYPI_LIBRARIAN_CONTACT=you@example.com
```

[Good Manners](good-manners.md) explains the defaults.

## What it does not do

- Install packages. Use `pip` or `uv`.
- Upload packages. Use `twine`.
- Mirror PyPI. Use `bandersnatch`.
- Get past PyPI's bot challenge. Pages behind it raise `BotChallengeError`.
