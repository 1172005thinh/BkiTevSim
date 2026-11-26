# Changelog — BkitEvsim Asynchronous Concurrency Performance Evaluation

All notable changes and milestone deliverables for CO3007 System Performance Evaluation (`main` branch).

---

## Phase 2 Rework — 3-LP / 6-Event Mechanism Evaluation (`EL`, `KT`, `VT`)

Following `docs/design/main.pdf` and `docs/review_feedback.md`, Phase 2 replaced the Phase 1 product-biased runtime stubs with a unified 3-LP (`ClientLP`, `ServerLP`, `IOLP`), 6-event (`REQUEST`, `REJECT`, `CPU_DONE`, `IO_REQ`, `IO_DONE`, `RESPONSE`) discrete-event simulation model evaluated strictly in virtual milliseconds (`ms`) and `req/ms`.

### `[VERIFY]` — Fact-Check Audit, Repository Finalization & Handoff Reports
- Added [`benchmarks/fact_check_report.py`](benchmarks/fact_check_report.py) executing **`3,365` automated checks** across data integrity (`29`), statistical recomputation (`2,522`), design conformance (`49`), Section 10 verification (`232`), XML/data SVG validation (`77`), report prose/table verification (`416`), and copyright/provenance (`40`) — passing **`3,365 / 3,365`** (`0` failures).
- Published [`report/FACT_CHECK.md`](report/FACT_CHECK.md) documenting the pre-fix audit (`3,360` passed, `3` failed) and resolution of discrepancies caught in [`report/REPORT.md`](report/REPORT.md):
  1. `KT` vs. `VT` exact CRN parity cell count corrected from `15/16` to **`14/16`** (noting `(f_IO=0.99, rho_1=1.5)` has `9/30` seeds briefly exceeding $T=200$, yielding Welch $p = 0.9986$ on $E[r]$ while $X, r_{95}, P_{\text{rej}}, U$ remain $p=1.000$).
  2. Welch $p$-value rounding for $\Delta r_{95}$ at `(f_IO=0.99, rho_1=3.0)` corrected from `2.14e-99` to **`2.13e-99`** (`2.134961e-99`).
  3. Validation `V1` CI half-width attribution corrected from `±0.0384` for all three mechanisms to **`±0.0384` (`EL`)** and **`±0.0382` (`KT`/`VT`)**.
  4. Added explicit modeling/provenance clarifications (`C6a`/`C6b` $K=1000$ vs. $K=5000$ equivalence at $\rho \le 0.80$ where $P(n \ge 1000) < 10^{-95}$, and external benchmark provenance for Kaeten & Lignitz 2026 and M. Choubey 2025).
- Finalized [`README.md`](README.md), [`Makefile`](Makefile), [`CHANGELOG.md`](CHANGELOG.md), [`CHECKLIST.md`](CHECKLIST.md), and [`.gitignore`](.gitignore) (ignoring `report/data/checkpoints/`).
- Authored gitignored Vietnamese handoff reports in `temp/`: `temp/HANDOFF_DESIGN_TEAM.md` and `temp/HANDOFF_EXAMINERS_TEAM.md`.

### `[REPORT]` (`6efb0ff`) — Experiment Grid, Validation, SVG Charts & English `REPORT.md`
- Added [`benchmarks/run_phase2_experiments.py`](benchmarks/run_phase2_experiments.py) with pilot sizing, LPT task ordering, `ProcessPoolExecutor` parallelism (`10` workers, `OMP_NUM_THREADS=1`), incremental JSONL checkpointing, and automated CSV/JSON/SVG generation (`2,405` total replications in `2,374.63s` wall time):
  - **Pilot (`KT, f_IO=0.99, rho_1=3.0, seed=1000`):** `3.794s`, `1,360,378` events, confirming feasibility of full `800,000 ms` horizon.
  - **G14 Factorial Grid (`1,440` runs):** `48` configs (`EL`/`KT`/`VT` $\times$ `f_IO in {0.2, 0.5, 0.9, 0.99}` $\times$ `rho_1 in {0.5, 0.9, 1.5, 3.0}`) $\times$ `30` CRN seeds (`1000..1029`), `end_time=800,000 ms`, `warmup=80,000 ms` (`1,306.2s` wall time).
  - **Table 22 $T$-Sensitivity (`90` runs):** `KT`, `f_IO=0.99`, `rho_1=3.0`, `T in {50, 100, 200}` $\times$ `30` seeds (`133.6s` wall time).
  - **Section 11 Validation `V1–V5` (`560` runs):** `10` CRN seeds (`1000..1009`) including deterministic `d=10 ms` sensitivity checks `V1_det` and `V4_det` (`796.1s` wall time).
  - **Section 10 Verification Exports (`315` runs):** `C1–C6c` (`300` runs, `101.6s`), Table 30 (`9` cases), Table 11 (`3` hand-traces), Little's Law, equivalences, 2-dispatcher parity, and slide `pe5` p. 4 Jackson network (`15` runs, `15.3s`).
- Exported zero-NaN datasets to `report/data/` (`g14_raw_runs.csv`, `g14_summary.csv`, `table22_t_sensitivity.csv`, `validation_v1_v5.csv`, `summary.json`) and generated `5` standalone pure-Python SVG figures in `report/figures/`.
- Published English [`report/REPORT.md`](report/REPORT.md) and updated [`report/README.md`](report/README.md).

### `[TEST]` (`a28d241`) — Section 10 Verification, Jackson `pe5` & Coroutine Adapter Tests
- Added [`tests/test_verification_design.py`](tests/test_verification_design.py) (`39` tests): `C1–C6c` 30-rep 95% Student's-$t$ CI checks, Table 30 overload ceilings (`< 2%` error), Table 11 deterministic hand-traces, exact conservation & per-request identity `r == w_thread + w_core + s1 + d + s2` (open-loop and closed-loop), Little's Law `[0.999, 1.001]`, mechanism equivalences (`EL == VT(c=1)`, `KT(T>=K) == VT`), and `sequential` vs. `distributed_sequential` dispatcher parity.
- Added [`tests/test_jackson_pe5.py`](tests/test_jackson_pe5.py) (`2` tests): analytical Jackson formulas and 15-replication CI verification of `scenarios/queuing_network_async.py`.
- Updated [`tests/test_coroutine_asyncio.py`](tests/test_coroutine_asyncio.py) (`6` tests): migrated from removed `AsyncRuntimeCoAdapter` to `ModelCoAdapter` across `EL`, `KT`, `VT`, plus `BkSysCoEventLoop` and `scenarios.coroutine_network_sim` regressions.
- Retained [`tests/test_ladder_queue.py`](tests/test_ladder_queue.py) (`6` tests) and [`tests/test_core_dispatchers.py`](tests/test_core_dispatchers.py) (`5` tests), totaling **`58` passing tests**.

### `[MODELS]` (`762aa01`) — Unified 3-LP / 6-Event Models & Legacy Cleanup
- Removed Phase 1 product-biased stubs and legacy files: `bkitevsim/runtimes/` (`__init__.py`, `models.py`, `base.py`, `nodejs.py`, `bun.py`, `java_loom.py`), `scenarios/async_benchmarks.py`, `benchmarks/run_experiments.py`, `tests/test_runtimes_e2e.py`, and `tests/test_analytical_validation.py`.
- Created [`bkitevsim/models/`](bkitevsim/models/):
  - `config.py`: `ModelEventType`, `Request`, `SimulationConfig` (Poisson, trace, and closed-loop modes; arbitrary `c, T, K, mean_s1, mean_s2, mean_d, arrival_rate`; deterministic/exponential distributions; arrival-scaled `effective_bucket_width`).
  - `metrics.py`: `Phase2MetricsCollector` computing completion-window `X`, `E[r]`, `r_95`, `r_99`, `P_rej`, `U`, time-weighted `E[n]`, `E[nq_core]`, `E[nq_thread]`, `E[nio]`, `E[w_core]`, `E[w_thread]`, and per-request identity checks.
  - `client.py`: `ClientLP` with 4 independent CRN streams via `np.random.SeedSequence(seed).spawn(4)` (`arrivals`, `s1`, `d`, `s2`, assumption G8).
  - `io_lp.py`: `IOLP` modeling $M/M/\infty$ network I/O delay (`IO_REQ` $\to$ `IO_DONE` at `now + d`, zero queueing, assumption G4).
  - `server.py`: Unified `ServerLP` (`EL`, `KT`, `VT`) enforcing exact continuous state conservation `n == b + len(core_queue) + len(thread_queue) + n_io` (`0 <= n <= K`, `0 <= b <= c`, `0 <= u <= T`).
  - `runner.py` & `__init__.py`: `run_simulation()` and `ModelCoAdapter` coroutine bridge.
- Rewrote [`scenarios/queuing_network_async.py`](scenarios/queuing_network_async.py) to match the 4-station open Jackson network from course slide `pe5` p. 4 (`I/O -> CPU -> Printer/Disk -> Sink`, $\lambda = 4\text{ job/s}$, $E[r] \approx 1.545\text{ s}$).

### `[CORE]` (`fa24551`) — DES Hot-Path Optimizations & Causality Guard
- Optimized [`bkitevsim/core/event.py`](bkitevsim/core/event.py) using `@dataclass(order=True, slots=True)` and monotonic `_EVENT_ID_COUNTER = itertools.count(1)` instead of `uuid.uuid4()`.
- Optimized [`bkitevsim/queues/ladder_queue.py`](bkitevsim/queues/ladder_queue.py) with optional `thread_safe` flag (`contextlib.nullcontext()` when `False`), `not bucket` truthiness checks, $O(1)$ bucket-boundary cleanup in `_peek_min_entry`, and single-item pop fast-path while preserving `math.floor` monotonic indexing and FIFO tie-breaking.
- Optimized [`bkitevsim/dispatchers/sequential_eventdispatcher.py`](bkitevsim/dispatchers/sequential_eventdispatcher.py) (`thread_safe=False`, `logger.isEnabledFor(logging.DEBUG)` guards, cached locals) and added explicit monotonic causality check (`event.timestamp >= self.current_time`) in both `SequentialEventDispatcher` and `DistributedEventDispatcher`.

### `[DOCS]` (`2d6bcc6`) — Phase 2 Design Alignment
- Realigned [`AGENTS.md`](AGENTS.md) and [`CHECKLIST.md`](CHECKLIST.md) with `docs/design/main.pdf`, `docs/review_feedback.md`, `LICENSE`, and `PROMPT.md`.

---

## `LICENSE` §3.9 Modified Instructor Files Register

Per `LICENSE` Restrictions §(c) and `docs/review_feedback.md` §3.9, **no existing copyright headers were removed or altered** in any file. Every instructor-provided file modified for CO3007 Phase 1/Phase 2 coursework is recorded below:

| Instructor File | Exact Modification Summary | Rationale | Copyright Header Preserved | Verifying Test(s) |
| :--- | :--- | :--- | :--- | :--- |
| [`bkitevsim/core/event.py`](bkitevsim/core/event.py) | Added `slots=True` to `Event` dataclass and replaced `uuid.uuid4()` with `itertools.count(1)` (`_EVENT_ID_COUNTER`) | Eliminates per-event UUID generation and `__dict__` allocation overhead across multi-million-event `800,000 ms` runs while preserving timestamp ordering | Yes (`# Copyright (C) 2026 pdnguyen...` intact) | `tests/test_core_dispatchers.py`, `tests/test_verification_design.py` |
| [`bkitevsim/core/logical_coProcess.py`](bkitevsim/core/logical_coProcess.py) | Fixed `EVENT_TIMEOUT_ERROR` $\to$ `TIMEOUT_ERROR`, inverted `if alive_lps:` loop termination check, bound `BkSysFuture(loop=self._asyncio_loop)`, added `context_switches` tracking, and drained `_pending_events` in `wait_for` | Repairs coroutine event-loop termination, timeout error constant, future loop binding, and early-delivered event buffering | Yes (`# Copyright (C) 2026 pdnguyen...` intact) | `tests/test_coroutine_asyncio.py` |
| [`bkitevsim/queues/ladder_queue.py`](bkitevsim/queues/ladder_queue.py) | Replaced `% self.num_buckets` wraparound with monotonic `math.floor(timestamp / bucket_width)`; fixed `pop_events_after` and `peek_timestamp` empty-bucket pruning; added `thread_safe` flag, $O(1)$ `_peek_min_entry` cleanup, and single-item pop fast-path | Fixes modulo wraparound causality inversion (eliminating G17 `1024 * bucket_width >= end_time` constraint) and speeds up hot-path dispatch while preserving FIFO tie-breaking (G9) | Yes (`# Copyright (C) 2026 pdnguyen...` intact) | `tests/test_ladder_queue.py`, `tests/test_verification_design.py` |
| [`bkitevsim/dispatchers/sequential_eventdispatcher.py`](bkitevsim/dispatchers/sequential_eventdispatcher.py) | Passed `thread_safe=False` to internal `LadderQueue`s, added `logger.isEnabledFor(logging.DEBUG)` guards and cached locals, and added explicit `event.timestamp >= self.current_time` causality check in `SequentialEventDispatcher` & `DistributedEventDispatcher` | Prevents silent time-reversal bugs and accelerates both sequential and distributed-sequential dispatchers | Yes (`# Copyright (C) 2026 pdnguyen...` intact) | `tests/test_core_dispatchers.py`, `tests/test_verification_design.py` |
| [`scenarios/coroutine_network_sim.py`](scenarios/coroutine_network_sim.py) | Computed `arrivals_processed = self.state.stats["received"] + self.state.stats["dropped"]` inside the `while` loop of `BkSysCoSocketLP.coroutine_run` | Fixes infinite loop wait when scheduled socket arrivals finish before `end_time` | Yes (`# Copyright (C) 2026 pdnguyen...` intact) | `tests/test_coroutine_asyncio.py` |
| [`scenarios/queuing_network_async.py`](scenarios/queuing_network_async.py) | Replaced mis-specified Phase 1 Figure 1 topology with the exact 4-station open Jackson network from course slide `pe5` p. 4 (`Source -> I/O -> CPU -> Printer/Disk -> Sink`) + `theoretical_jackson_pe5()` & `run_jackson_pe5()` | Aligns simulator validation scenario with `docs/review_feedback.md` §6 and course slide `pe5` p. 4 ($\lambda = 4\text{ job/s}$, $E[r] \approx 1.545\text{ s}$) | Yes (`# Copyright (C) 2026 pdnguyen...` intact) | `tests/test_jackson_pe5.py` |
| [`Makefile`](Makefile) | Replaced POSIX-only `timeout`/`rm`/`find` calls with cross-platform Python subprocess/pathlib commands, set `PYTHON ?= python`, and added `test-sandbox`, `benchmarks`, `fact-check`, and `report` targets | Enables native execution on Windows (`pwsh`) and Ubuntu 24.04 LTS (`PYTHON=python3`) for all Phase 2 tests and experiment pipelines | Yes (`# Copyright (C) 2026 pdnguyen...` intact) | `make test`, `make test-sandbox`, `make fact-check` |

---

## Phase 1 History (Superseded by Phase 2 Rework)

### `[DOCS]` (`b4983b6`) — Architectural & DES Invariant Inline Comments
- Added concise inline architectural and DES invariant comments across `bkitevsim/queues/ladder_queue.py`, `bkitevsim/core/logical_coProcess.py`, and Phase 1 runtime/scenario files (superseded by `[MODELS]`).

### `[VERIFY]` (`e9f1b11`) — Phase 1 Fact-Check Audit
- Ran Phase 1 audit (`3,665` checks) on superseded Phase 1 product-biased report artifacts.

### `[REPORT]` (`1ae4046`) — Phase 1 Experiment Runner & Report
- Published Phase 1 `benchmarks/run_experiments.py` (`660 + 40` runs) and initial `report/REPORT.md` (replaced in Phase 2 `[MODELS]` and `[REPORT]`).

### `[TEST]` (`2032e66`) — Initial Verification & E2E Test Suite
- Added `tests/test_ladder_queue.py` (`6` tests), `tests/test_core_dispatchers.py` (`5` tests), `tests/test_coroutine_asyncio.py` (`6` tests), plus Phase 1 runtime tests (replaced in Phase 2 `[TEST]` by `tests/test_verification_design.py` and `tests/test_jackson_pe5.py`).

### `[SCENARIOS]` (`1e2a048`) — Phase 1 5-Scenario Workload Suite
- Added `scenarios/async_benchmarks.py` and initial `scenarios/queuing_network_async.py` (removed/rewritten in Phase 2 `[MODELS]`).

### `[RUNTIMES]` (`35b36f7`) — Phase 1 Asynchronous Runtime DES Models
- Added `bkitevsim/runtimes/` (`NodeJSRuntimeLP`, `BunRuntimeLP`, `JavaLoomRuntimeLP`; removed in Phase 2 `[MODELS]`).

### `[CORE]` (`f398c04`) — Initial DES Bug Fixes & Cross-Platform Tooling
- Fixed `LadderQueue._get_bucket_index` modulo wraparound, `BkSysCoEventLoop` (`TIMEOUT_ERROR`, `alive_lps`, `create_future`, `context_switches`, `wait_for`), `scenarios/coroutine_network_sim.py` `arrivals_processed`, and cross-platform `Makefile`.

### `[DOCS]` (`b47439a`) — Initial Rules & Project Tracking
- Un-ignored `AGENTS.md` and `CHECKLIST.md`, authored initial project guidelines, and created `CHECKLIST.md`.
