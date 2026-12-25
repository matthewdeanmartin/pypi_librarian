UV ?= uv
PACKAGE := pypi_librarian
TESTS := test

.PHONY: help sync format format-check lint typecheck test test-live check build publish-check clean

help:
	@echo Available targets: sync format format-check lint typecheck test test-live check build docs-changelog prerelease-check clean

sync:
	$(UV) sync --group dev

format:
	$(UV) run black $(PACKAGE) $(TESTS)
	$(UV) run ruff check --fix $(PACKAGE) $(TESTS)

format-check:
	$(UV) run black --check $(PACKAGE) $(TESTS)
	$(UV) run ruff check $(PACKAGE) $(TESTS)

lint:
	$(UV) run ruff check $(PACKAGE) $(TESTS)
	$(UV) run bandit -q -r $(PACKAGE)
	$(UV) run vulture
	$(UV) run python -m compileall $(PACKAGE)

typecheck:
	$(UV) run mypy --no-namespace-packages $(PACKAGE)

test:
	$(UV) run pytest -q -m "not integration"

check: format-check lint typecheck test changelog-check build

test-live:
	$(UV) run pytest -q -m integration

build: clean
	$(UV) build --no-sources
	$(UV) run twine check --strict dist/*

publish-check: build

clean:
	$(UV) run python -c "from pathlib import Path; import shutil; [shutil.rmtree(path, ignore_errors=True) for path in ['build', 'dist', 'pypi_librarian.egg-info', '.pytest_cache', '.mypy_cache', '.ruff_cache', 'htmlcov'] if Path(path).exists()]"


# ── Dogfooding targets (independent, not wired into check) ───────────────────

.PHONY: version-check
version-check:
	@$(UV) run jiggle_version check

.PHONY: dev-status
dev-status:
	@$(UV) run troml-dev-status validate .

.PHONY: prerelease-check
prerelease-check: check version-check dev-status
	@echo "Pre-release checks passed."

.PHONY: dont-be-lazy
dont-be-lazy:
	@$(UV) run dont_be_lazy --root . --no-color summary
	@$(UV) run dont_be_lazy --root . --no-color scan pypi_librarian --no-config-suppressions || true

.PHONY: pydoc-docs
pydoc-docs:
	@$(UV) run pydoc_fork pypi_librarian -o ./pydoc/

.PHONY: changelog-check
changelog-check:
	@$(UV) run kaclm validate

# docs/changelog.md is a copy, made for the documentation site.
.PHONY: docs-changelog
docs-changelog:
	@$(UV) run python -c "import shutil; shutil.copyfile('CHANGELOG.md', 'docs/changelog.md')"

# Fails if the workflows and actions.lock disagree.
.PHONY: actions-check
actions-check:
	actionlint
	gh actions-lock --verify
