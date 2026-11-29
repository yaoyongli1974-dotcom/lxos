PYTHON ?= python3
SRC := src
TESTS := tests
TOOLS := tools
DIST := dist

.PHONY: help install-dev lint format format-check typecheck test project-check \
        doc-check build package-check check pre-commit clean

.DEFAULT_GOAL := help

help:
	@echo "LX OS 0.1 development targets:"
	@echo "  make help           Show this help"
	@echo "  make install-dev    Install the package and dev dependencies in editable mode"
	@echo "  make lint           Run Ruff lint checks"
	@echo "  make format         Apply Ruff formatting"
	@echo "  make format-check   Verify formatting without modifying files"
	@echo "  make typecheck      Run mypy type checks"
	@echo "  make test           Run pytest unit and integration tests"
	@echo "  make project-check  Run the repository health check"
	@echo "  make doc-check      Run documentation consistency checks"
	@echo "  make build          Build wheel and sdist into dist/"
	@echo "  make package-check  Validate built package metadata"
	@echo "  make check          Run the full local quality gate"
	@echo "  make pre-commit     Run all pre-commit hooks"
	@echo "  make clean          Remove build artifacts and tool caches"

install-dev:
	$(PYTHON) -m pip install -e ".[dev]"

lint:
	$(PYTHON) -m ruff check $(SRC) $(TESTS) $(TOOLS)

format:
	$(PYTHON) -m ruff format $(SRC) $(TESTS) $(TOOLS)

format-check:
	$(PYTHON) -m ruff format --check $(SRC) $(TESTS) $(TOOLS)

typecheck:
	$(PYTHON) -m mypy

test:
	$(PYTHON) -m pytest

project-check:
	$(PYTHON) $(TOOLS)/project_check.py

doc-check:
	$(PYTHON) $(TOOLS)/doc_check.py

build:
	$(PYTHON) -m build --outdir $(DIST)

package-check:
	$(PYTHON) $(TOOLS)/package_check.py $(DIST)

check: lint format-check typecheck test project-check doc-check build package-check

pre-commit:
	$(PYTHON) -m pre_commit run --all-files

clean:
	rm -rf $(DIST) .pytest_cache .mypy_cache .ruff_cache
	find $(SRC) $(TESTS) $(TOOLS) -type d -name __pycache__ -prune -exec rm -rf {} +
