"""Check that PyPI serves exactly the files in dist/. Run after an upload.

Usage: uv run python scripts/confirm_release.py v1.2.3 dist
"""

from __future__ import annotations

import hashlib
import sys
import time
from pathlib import Path

from pypi_librarian import HttpConfig, NotFoundError, Repository

PROJECT = "pypi-librarian"
DELAYS = (0, 15, 30, 60, 120)  # a new release takes a moment to reach the CDN


def main(tag: str, dist: str) -> int:
    """Return 0 once every file and hash matches."""
    built = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in Path(dist).iterdir()
        if path.suffix in {".whl", ".gz"}
    }
    if not built:
        print(f"No distributions in {dist}")
        return 1
    repo = Repository(config=HttpConfig(use_cache=False))
    for delay in DELAYS:
        time.sleep(delay)
        try:
            files = repo.get_package(PROJECT, tag.removeprefix("v")).files
        except NotFoundError:
            print("Not on PyPI yet")
            continue
        published = {file.filename: file.sha256_digest for file in files}
        if published == built:
            print(f"PyPI serves the {len(built)} files we built")
            return 0
        print(f"Mismatch.\n  built:     {built}\n  published: {published}")
    return 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
