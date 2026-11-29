PYTHON ?= python3
SRC := src
TESTS := tests
TOOLS := tools
DIST := dist

.PHONY: help install-dev lint format format-check typecheck test project-check \
        doc-check build package-check check pre-commit clean \
        build-env-check iso-static-check iso-config-check iso-build iso-clean \
        iso-validate iso-manifest iso-test iso-runtime-test artifact-bind repro-check \
        identity-freeze identity-verify ci-stage apt-provenance-verify chinese-e2e

.DEFAULT_GOAL := help

help:
	@echo "LX OS 0.2 development targets:"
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
	@echo ""
	@echo "ISO targets (require live-build / QEMU; never part of 'make check'):"
	@echo "  make build-env-check  Read-only ISO build environment check"
	@echo "  make iso-static-check Static config check only (no lb, no build)"
	@echo "  make iso-config-check Real lb config check (BLOCKED without lb)"
	@echo "  make iso-build        Build the Debian 13 live ISO (root or sudo required)"
	@echo "  make iso-clean        Safely clean live-build state under config/live-build"
	@echo "  make iso-validate     Validate an existing ISO and its metadata"
	@echo "  make iso-manifest     Generate package manifest from a real chroot (DPKG_STATUS=...)"
	@echo "  make iso-test         QEMU/UEFI boot test (BLOCKED when QEMU/OVMF are absent)"
	@echo "  make iso-runtime-test Live desktop/Chinese/network probe (RUNTIME_ARGS=...)"
	@echo "  make artifact-bind    Strong fail-closed ISO/identity/CI association"
	@echo "  make repro-check      Compare two independent ISO builds (REPRO_ARGS=...)"
	@echo "  make identity-freeze  Freeze source/build identity before a build (BUILD_ID=...)"
	@echo "  make identity-verify  Re-verify a frozen identity against the current tree"
	@echo "  make ci-stage         CI lifecycle state machine (CI_STAGE_ARGS=...)"
	@echo "  make apt-provenance-verify  Read-only S0-S4 evidence integrity audit"
	@echo "  make chinese-e2e      Real IME E2E probe (CHINESE_E2E_ARGS=...)"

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

# ---- ISO / Live Build targets -------------------------------------------------
# Deliberately excluded from `check`: they need live-build, root privileges and
# QEMU, and must never be reported as PASS by the pure-Python quality gate.

build-env-check:
	./scripts/build/lxos-check-build-env

iso-static-check:
	./config/live-build/auto/config --check

iso-config-check:
	./scripts/build/lxos-check-live-build-config

iso-build:
	./scripts/build/lxos-build-iso $(ISO_BUILD_ARGS)

iso-clean:
	./scripts/build/lxos-clean-build

iso-validate:
	./scripts/build/lxos-validate-iso

iso-manifest:
	./scripts/build/lxos-generate-manifest --dpkg-status "$(DPKG_STATUS)"

iso-test:
	./scripts/test/lxos-test-iso

iso-runtime-test:
	$(PYTHON) $(TOOLS)/qemu_runtime_probe.py $(RUNTIME_ARGS)

artifact-bind:
	$(PYTHON) $(TOOLS)/artifact_binding.py

repro-check:
	$(PYTHON) $(TOOLS)/reproducibility_check.py $(REPRO_ARGS)

identity-freeze:
	$(PYTHON) $(TOOLS)/build_identity.py freeze --build-id "$(BUILD_ID)" $(IDENTITY_ARGS)

identity-verify:
	$(PYTHON) $(TOOLS)/build_identity.py verify $(IDENTITY_ARGS)

ci-stage:
	$(PYTHON) $(TOOLS)/ci_stage_status.py $(CI_STAGE_ARGS)

apt-provenance-verify:
	$(PYTHON) $(TOOLS)/apt_provenance_verify.py $(PROVENANCE_ARGS)

chinese-e2e:
	$(PYTHON) $(TOOLS)/chinese_e2e_probe.py $(CHINESE_E2E_ARGS)

pre-commit:
	$(PYTHON) -m pre_commit run --all-files

clean:
	rm -rf $(DIST) .pytest_cache .mypy_cache .ruff_cache
	find $(SRC) $(TESTS) $(TOOLS) -type d -name __pycache__ -prune -exec rm -rf {} +
