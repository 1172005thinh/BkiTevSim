# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BKsyspeEvsim release
# Source Code License Grant: The authors hereby grant to Licensee
# personal permission to use and modify the Licensed Source Code
# for the sole purpose of studying while attending the course CO3007.
#
# Makefile for BkSys - BkiTevSim Simulation Framework
#

PYTHON ?= python
PIP ?= $(PYTHON) -m pip

.PHONY: help samples examples scenario-coroutine app-distributed app-synchronous run-apps test test-sandbox test-verbose benchmarks fact-check report clean

# Default target
help:
	@echo "BkSys - BkiTevSim Simulation Framework"
	@echo ""
	@echo "Usage: make <target> [PYTHON=python3]"
	@echo ""
	@echo "  samples            - Run all sample apps"
	@echo "  examples           - Alias for samples"
	@echo "  scenario-coroutine - Run coroutine network simulation scenario"
	@echo "  app-distributed    - Run distributed sequential dispatcher app"
	@echo "  app-synchronous    - Run simple synchronous app (no asyncio)"
	@echo "  run-apps           - Run a specific app (EXAMPLE=module_name)"
	@echo "  test               - Run full pytest test suite (requires native asyncio socketpair)"
	@echo "  test-sandbox       - Run non-asyncio pytest suite (52 tests)"
	@echo "  test-verbose       - Run pytest test suite with verbose output"
	@echo "  benchmarks         - Run Phase 2 G14, Table 22, and V1-V5 experiment runner"
	@echo "  fact-check         - Run automated Phase 2 fact-check audit on report artifacts"
	@echo "  report             - Generate Phase 2 benchmark datasets, SVGs, and run fact-check"
	@echo "  clean              - Clean build and cache artifacts"

# Run samples
samples: scenario-coroutine app-distributed app-synchronous

# Alias for samples
examples: samples

# Run coroutine event loop example (network simulation)
scenario-coroutine:
	@echo "Running coroutine network simulation example..."
	$(PYTHON) -c "import subprocess, sys; sys.exit(subprocess.run([sys.executable, '-m', 'scenarios.coroutine_network_sim'], timeout=10).returncode)"

# Run distributed sequential dispatcher app
app-distributed:
	@echo "Running distributed sequential dispatcher app..."
	$(PYTHON) -c "import subprocess, sys; sys.exit(subprocess.run([sys.executable, '-m', 'apps.distributed_sequential_app'], timeout=30).returncode)"

# Run simple synchronous app (no asyncio)
app-synchronous:
	@echo "Running simple synchronous app..."
	$(PYTHON) -c "import subprocess, sys; sys.exit(subprocess.run([sys.executable, '-m', 'apps.synchronous_sequential_app'], timeout=10).returncode)"

# Run a specific example by module name (e.g., make run-apps EXAMPLE=apps.synchronous_sequential_app)
run-apps:
	$(PYTHON) -c "import subprocess, sys; mod = '$(EXAMPLE)'; sys.exit(subprocess.run([sys.executable, '-m', mod]).returncode) if mod else sys.exit('Usage: make run-apps EXAMPLE=<module_name> (available: scenarios.coroutine_network_sim, apps.distributed_sequential_app, apps.synchronous_sequential_app)')"

# Run automated test suite (non-asyncio tests only for restricted sandboxes)
test-sandbox:
	$(PYTHON) -m pytest tests/ -v --ignore=tests/test_coroutine_asyncio.py

# Run automated test suite
test:
	$(PYTHON) -m pytest tests/ -v

# Run automated test suite with full output
test-verbose:
	$(PYTHON) -m pytest tests/ -vv -s

# Run reproducible Phase 2 benchmark experiments (G14 grid, Table 22, V1-V5, §10 verification)
benchmarks:
	$(PYTHON) -m benchmarks.run_phase2_experiments --seeds 30

# Run automated Phase 2 fact-check audit
fact-check:
	$(PYTHON) -m benchmarks.fact_check_report

# Generate benchmark datasets, SVG report figures, and verify audit
report: benchmarks fact-check
	@echo "Phase 2 report artifacts generated in report/data/ and report/figures/. See report/REPORT.md and report/FACT_CHECK.md."

# Clean build artifacts
clean:
	$(PYTHON) -c "import pathlib, shutil; [shutil.rmtree(p, ignore_errors=True) for p in [pathlib.Path('.pytest_cache'), *pathlib.Path('.').rglob('__pycache__')]]; [p.unlink(missing_ok=True) for p in pathlib.Path('.').rglob('*.pyc')]"
