# Releasing

For maintainers. Releases are driven by `CHANGELOG.md`, using [keepachangelog-manager](https://pypi.org/project/keepachangelog-manager-fork/) (`kaclm`).

## Day to day

Add an entry with each user-visible change:

```bash
uv run kaclm add -t fixed -m "What was wrong, as a user would say it."
make check
```

`make check` runs formatting, lint, types, unit tests, changelog validation and the build. `make test-live` checks the real services, and is worth running before a release.

## Making a release

1. Run the **Prepare Release** workflow. It picks the next version from the changelog, tests and builds it, and opens a pull request.
2. Merge the pull request. **Create Draft Release** drafts a GitHub release.
3. Publish the draft. That creates the tag, and **Release** builds from it, uploads to PyPI and checks that PyPI serves the same files.

Preview step 1 without changing anything:

```bash
uv run kaclm release-bump --version auto --base master --dry-run
```

## One-time setup

- On PyPI, add a [trusted publisher](https://docs.pypi.org/trusted-publishers/) to `pypi-librarian`: owner `matthewdeanmartin`, repository `pypi_librarian`, workflow `release.yml`, environment `pypi`.
- On GitHub, create the `pypi` environment. Requiring a reviewer there adds a last manual check.
- In the repository's Actions settings, allow GitHub Actions to create pull requests.

## If a release fails

The version is still good, so do not bump it again.

- **A temporary problem at PyPI or GitHub:** use "Re-run failed jobs".
- **A problem in the code or workflow:** fix it on `master`, run `uv run kaclm release-rollback --tag vX.Y.Z --retry --yes`, then run **Create Draft Release**.
- **The files are already on PyPI:** that version is finished. Prepare a new one.

## GitHub Actions

Actions are pinned by `.github/workflows/actions.lock`. After editing a workflow:

```bash
gh actions-lock --no-interactive
make actions-check
```
