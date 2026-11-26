# Changelog — BkitEvsim Asynchronous Runtime Performance Evaluation

All notable changes and milestone deliverables for CO3007 System Performance Evaluation (`main` branch).

## [DOCS] — Architectural & DES Invariant Inline Comments
- Added concise, high-signal inline architectural and DES invariant comments (with AST-verified zero behavioral changes) across `bkitevsim/queues/ladder_queue.py`, `bkitevsim/core/logical_coProcess.py`, `bkitevsim/runtimes/` (`models.py`, `base.py`, `nodejs.py`, `bun.py`, `java_loom.py`), `scenarios/` (`async_benchmarks.py`, `queuing_network_async.py`), and `benchmarks/run_experiments.py`.

## [VERIFY] — Fact-Check Audit & Report Discrepancy Fixes
- Added `benchmarks/fact_check_report.py` (`3,665` automated recomputation, parameter, table, prose, and SVG consistency checks) and published `report/FACT_CHECK.md`.
- Corrected Little's Law bounds (`[1.003, 1.007]` zero-drop S1–S3; `[1.003, 1.036]` incl. S4), added Scenario 3 `Util (ρ)` metric-definition caveat (Bun CPU-core utilization vs. Loom carrier occupancy), clarified Scenario 5 `mean_hops` survivorship bias, and added external provenance notes for `docs/old_research.txt` in `report/REPORT.md` and `report/README.md`.

## [REPORT] — Experiment Runner, Visualizations & Evaluation Report
- Added `benchmarks/__init__.py` and `benchmarks/run_experiments.py` executing 10-seed Common Random Numbers (CRN) factorial sweeps (`660` simulation runs + `40` analytical validation runs in `95.99s`), computing 95% Student's-t confidence intervals and pairwise Welch's t-tests via `numpy`/`scipy`/`pandas`.
- Exported reproducible datasets to `report/data/` (`raw_runs.csv`, `summary.csv`, `summary.json`) with zero missing values.
- Generated 5 dependency-free pure-Python SVG figures in `report/figures/` (`fig1_io_gateway.svg` through `fig5_queuing_network.svg`).
- Published `report/REPORT.md` and updated `report/README.md` covering architecture, calibrated runtime parameters, critique of `docs/old_research.txt`, analytical/E2E V&V summary, 5-scenario comparative analysis, and tuning recommendations.

## [TEST] — Verification, Analytical Validation & E2E Test Suite
- Added `tests/test_ladder_queue.py` (6 tests): modulo wraparound causality regression (`0..5000`), FIFO tie-breaking, `peek`/`peek_timestamp`, `pop_events_after`, NaN rejection, and 500-op `heapq` parity.
- Added `tests/test_core_dispatchers.py` (5 tests): `SequentialEventDispatcher`, `DistributedEventDispatcher`, `Simulation`, LVT/GVT sync, and `apps.synchronous_sequential_app`.
- Added `tests/test_coroutine_asyncio.py` (6 tests): `BkSysCoEventLoop` `TIMEOUT_ERROR`, `wait_for` pending-event buffering, `AsyncRuntimeCoAdapter` parity, and `scenarios.coroutine_network_sim`.
- Added `tests/test_analytical_validation.py` (7 tests): closed-form M/M/1, M/M/c (Erlang-C), M/M/1/K finite-buffer blocking, and Little's Law validation across all three runtimes.
- Added `tests/test_runtimes_e2e.py` (12 tests): deterministic reproducibility and architectural behavior assertions across all 3 runtimes × 5 scenarios (`36/36` total tests passing).

## [SCENARIOS] — Extended 5-Scenario Workload Suite
- Added `scenarios/async_benchmarks.py` implementing 4 comparative workloads: `io_bound_gateway`, `mixed_cpu_io`, `blocking_and_pinning`, and `bursty_saturation` (2-state MMPP + finite buffer).
- Added `scenarios/queuing_network_async.py` implementing the Figure 1 multi-stage feedback queuing network (`Source -> I/O-Device -> Runtime CPU -> Printer/Disk -> Sink`) with exact flow conservation.

## [RUNTIMES] — Asynchronous Runtime DES Models
- Added `bkitevsim/runtimes/models.py` (`RequestSpec`, `RuntimeConfig`, `MetricsCollector`, calibrated presets) and `bkitevsim/runtimes/base.py` (`WorkloadGeneratorLP`, `AsyncRuntimeLP`, `AsyncRuntimeCoAdapter`).
- Implemented `NodeJSRuntimeLP` (`bkitevsim/runtimes/nodejs.py`), `BunRuntimeLP` (`bkitevsim/runtimes/bun.py`), and `JavaLoomRuntimeLP` (`bkitevsim/runtimes/java_loom.py`), plus `bkitevsim/runtimes/__init__.py` exports.

## [CORE] — Core DES Bug Fixes & Cross-Platform Tooling
- Fixed `LadderQueue._get_bucket_index` modulo wraparound causality bug, `pop_events_after`, and `peek_timestamp` dead code in `bkitevsim/queues/ladder_queue.py`.
- Fixed `BkSysCoEventLoop` `TIMEOUT_ERROR`, inverted `alive_lps` termination check, `create_future` loop binding, `context_switches` accounting, and `wait_for` pending buffer in `bkitevsim/core/logical_coProcess.py`.
- Fixed `arrivals_processed` termination tracking in `scenarios/coroutine_network_sim.py`.
- Made `Makefile` cross-platform across Windows and Ubuntu 24.04 LTS and updated `README.md`.

## [DOCS] — Rules, Architecture Summary & Project Tracking
- Un-ignored `AGENTS.md` and `CHECKLIST.md` in `.gitignore`.
- Authored `AGENTS.md` synthesizing `docs/docs.pdf`, `docs/thread.html`, `docs/old_research.txt`, DES invariants, and the 8-agent team charter.
- Created `CHECKLIST.md` tracking all 6 milestones.
