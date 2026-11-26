# BkitEvsim Performance Evaluation — Project Checklist

**Course:** CO3007 — System Performance Evaluation (HCMUT / VNU-HCM)  
**Target Frameworks:** Node.js (libuv single-threaded event loop), Bun (Zig + JavaScriptCore / JSC multi-kernel-thread & native I/O), Java Loom (JVM M:N virtual threads + carrier ForkJoinPool)  
**Branch Policy:** Single local branch `main` — commit per milestone using `[TOPIC] - [DESCRIPTION]` (local commits only; **never run `git push`**)

---

## 1. Project Overview & Status Summary

This checklist tracks all 6 milestones of the **BkitEvsim Asynchronous Runtime Performance Evaluation** project, from documentation and core DES bug fixes through runtime modeling, workload scenarios, automated E2E/analytical testing, and the final empirical evaluation report.

| Milestone | Topic Tag | Lead / Assigned Agent(s) | Primary Deliverables | Status | Commit Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | `[DOCS]` | Orchestrator Agent, Documentation Agent | `.gitignore`, `AGENTS.md`, `CHECKLIST.md` | Done | Committed (`[DOCS]`) |
| **2** | `[CORE]` | Coder Orchestration Agent | `ladder_queue.py`, `logical_coProcess.py`, `coroutine_network_sim.py`, `Makefile`, `README.md` | Done | Committed (`[CORE]`) |
| **3** | `[RUNTIMES]` | Coder Orchestration Agent, Nodejs Worker Agent, Bun Worker Agent, Java Loom Worker Agent | `bkitevsim/runtimes/` (`models.py`, `base.py`, `nodejs.py`, `bun.py`, `java_loom.py`, `__init__.py`) | Done | Committed (`[RUNTIMES]`) |
| **4** | `[SCENARIOS]` | Performance Evaluation Agent, Coder Orchestration Agent | `scenarios/async_benchmarks.py`, `scenarios/queuing_network_async.py` | Done | Committed (`[SCENARIOS]`) |
| **5** | `[TEST]` | E2E Testing Agent | `tests/test_ladder_queue.py`, `test_core_dispatchers.py`, `test_coroutine_asyncio.py`, `test_analytical_validation.py`, `test_runtimes_e2e.py` | Done | Committed (`[TEST]`) |
| **6** | `[REPORT]` | Performance Evaluation Agent, Documentation Agent, Orchestrator Agent | `benchmarks/run_experiments.py`, `report/data/`, `report/figures/`, `report/REPORT.md`, `report/README.md`, `CHANGELOG.md` | Done | Committed (`[REPORT]`) |

---

## 2. Detailed Milestone Checklists

### Milestone 1: `[DOCS]` — Rules, Architecture Summary & Project Tracking

- **Assigned Agents:** Documentation Agent, Orchestrator Agent
- **Objective:** Synthesize `docs/docs.pdf`, `docs/thread.html`, `docs/old_research.txt`, and `PROMPT.md` into project engineering rules (`AGENTS.md`), establish repository tracking (`CHECKLIST.md`), and verify `.gitignore` hygiene.

#### Deliverables
- [x] `.gitignore` — Exclude agent/editor scratch artifacts, `__pycache__/`, build/temp outputs, and internal thread dumps while keeping project source, tests, scenarios, and `report/` deliverables tracked.
- [x] `AGENTS.md` — Summarize BkitEvsim architecture (sync `BkSysLogicalProcess` vs. coroutine `BkSysCoLogicalProcess`, `LadderQueue`, dispatchers), course forum updates (`thread.html`), critique of `old_research.txt` anti-patterns, 8-agent team roles, evaluation criteria, and commit/testing rules *(ready in Milestone 1; commit pending)*.
- [x] `CHECKLIST.md` — Master 6-milestone execution checklist with deliverables, assigned agents, verification gates, and environment risk notes *(commit pending)*.

#### Verification Gate
- [x] Verify `.gitignore`, `AGENTS.md`, and `CHECKLIST.md` accurately reflect `PROMPT.md`, `docs/docs.pdf`, `docs/thread.html`, and the 8-agent team structure.
- [x] Commit Milestone 1 changes locally on `main` using `[DOCS] - <description>`.

---

### Milestone 2: `[CORE]` — Core DES Bug Fixes & Cross-Platform Compatibility

- **Assigned Agents:** Coder Orchestration Agent
- **Objective:** Fix correctness bugs in the core discrete-event simulation engine, queues, and sample scenario, and ensure `Makefile` and `README.md` work cleanly across both Windows and Ubuntu/Unix-like environments.

#### Deliverables
- [x] `bkitevsim/queues/ladder_queue.py` — Fix bucket indexing / modulo wraparound bug so events spanning rung boundaries or wrapped epochs are enqueued and dequeued in strict non-decreasing timestamp order.
- [x] `bkitevsim/core/logical_coProcess.py` — Fix core coroutine LP defects:
  - [x] Fix `TIMEOUT_ERROR` handling/constant behavior.
  - [x] Fix inverted `alive_lps` tracking condition.
  - [x] Fix `create_future` lifecycle / event-loop binding.
  - [x] Fix `context_switches` accounting so coroutine yield/resume transitions are measured accurately.
  - [x] Fix `wait_for` pending buffer so early/concurrent matching events are buffered rather than dropped.
- [x] `scenarios/coroutine_network_sim.py` — Fix `arrivals_processed` tracking/reporting so network simulation metrics match actual processed events.
- [x] `Makefile` — Update targets and commands for cross-platform compatibility (align target names with `README.md`, fix `echo` typo, avoid Unix-only `timeout`/`rm`/`find` failures or provide portable Python invocations).
- [x] `README.md` — Update build targets and execution commands (`python` vs `python3`, `make` targets) to match the fixed `Makefile` and cross-platform workflow.

#### Verification Gate
- [x] Synchronous sample (`apps.synchronous_sequential_app`) runs cleanly; `asyncio` demos (`apps.distributed_sequential_app`, `scenarios.coroutine_network_sim`) scheduled for native/un-sandboxed verification in Milestone 5.
- [x] `LadderQueue` ordering invariants and `BkSysCoLogicalProcess` coroutine primitives pass targeted sanity checks.
- [x] Commit Milestone 2 changes locally on `main` using `[CORE] - <description>`.

---

### Milestone 3: `[RUNTIMES]` — Asynchronous Runtime Simulation Models

- **Assigned Agents:** Coder Orchestration Agent, Nodejs Worker Agent, Bun Worker Agent, Java Loom Worker Agent
- **Objective:** Implement discrete-event models of the three target asynchronous runtimes inside `bkitevsim/runtimes/`, capturing scheduler mechanics, event/task queues, thread-pool/carrier contention, pinning/blocking penalties, and per-task memory footprints.

#### Deliverables
- [x] `bkitevsim/runtimes/__init__.py` — Export runtime model interfaces, configs, metrics, and concrete runtime adapters cleanly.
- [x] `bkitevsim/runtimes/models.py` — Shared workload, task, event, configuration, and telemetry data models (latency quantiles, throughput, CPU utilization, queue depth, pinning/blocking overhead, context switches, memory footprint).
- [x] `bkitevsim/runtimes/base.py` — Abstract/base runtime LP/dispatcher contract defining unified task submission, I/O completion, CPU work, blocking calls, and metric collection hooks.
- [x] `bkitevsim/runtimes/nodejs.py` *(Nodejs Worker Agent)* — Node.js runtime DES model: single-threaded JS event loop phases (timers, poll, check), microtask queue draining, and bounded `libuv` worker pool (`UV_THREADPOOL_SIZE`) contention for blocking FS/crypto/DNS work.
- [x] `bkitevsim/runtimes/bun.py` *(Bun Worker Agent)* — Bun runtime DES model: Zig + JavaScriptCore (JSC) execution profile, low-overhead native I/O dispatch, microtask scheduling, and multi-kernel-thread worker pool behavior.
- [x] `bkitevsim/runtimes/java_loom.py` *(Java Loom Worker Agent)* — Java Loom runtime DES model: M:N virtual thread scheduling onto a bounded `ForkJoinPool` carrier thread pool, lightweight mount/unmount context switching, and carrier-thread pinning under `synchronized` / native blocking sections.

#### Verification Gate
- [x] All three runtime models implement the common `base.py` contract and produce consistent telemetry schemas (`models.py`).
- [x] Smoke simulations confirm expected qualitative mechanics (e.g., Node.js/Bun event-loop stall on sync CPU work, `libuv` pool saturation, Java Loom carrier pinning vs. unpinned virtual-thread scaling).
- [x] Commit Milestone 3 changes locally on `main` using `[RUNTIMES] - <description>`.

---

### Milestone 4: `[SCENARIOS]` — Realistic Workloads & Multi-Stage Queuing Network

- **Assigned Agents:** Performance Evaluation Agent, Coder Orchestration Agent
- **Objective:** Build realistic benchmark scenarios directly addressing the shortcomings identified in `docs/old_research.txt` and matching the course forum architecture (`docs/thread.html` Figure 1).

#### Deliverables
- [x] `scenarios/async_benchmarks.py` — Implement 4 realistic comparative workloads across Node.js, Bun, and Java Loom:
  1. [x] **Workload 1 — High-Concurrency I/O-Bound Gateway:** High arrival rate, shallow CPU per request, fan-out async downstream I/O.
  2. [x] **Workload 2 — Mixed CPU + Async I/O Pipeline:** Interleaved compute bursts and non-blocking I/O exposing single-loop vs. multi-carrier scheduling trade-offs.
  3. [x] **Workload 3 — Blocking & Carrier Pinning Stress:** Contention via blocking syscalls / `libuv` saturation / Java Loom `synchronized` pinning.
  4. [x] **Workload 4 — Bursty Traffic & Tail-Latency Saturation:** Heavy-tailed / bursty arrival process testing queue stability, p95/p99/p999 tail latency, and backpressure recovery.
- [x] `scenarios/queuing_network_async.py` — Implement the **Figure 1 Multi-Stage Queuing Network** (`docs/thread.html`) combining dispatcher/scheduler stages, async service stations, feedback/routing probabilities, and end-to-end sojourn time validation.

#### Verification Gate
- [x] Both scenario modules run deterministically with configurable random seeds, arrival rates ($\lambda$), concurrency levels, and runtime selections.
- [x] Metrics include throughput, mean latency, p50/p95/p99 tail latency, utilization ($\rho$), queue length, context switches, and blocking/pinning rates.
- [x] Commit Milestone 4 changes locally on `main` using `[SCENARIOS] - <description>`.

---

### Milestone 5: `[TEST]` — Unit, Analytical Validation & E2E Test Suite

- **Assigned Agents:** E2E Testing Agent
- **Objective:** Build an automated verification and validation suite covering queue invariants, core sync/coroutine dispatchers, analytical queuing-theory bounds, and full E2E runtime/scenario execution.

#### Deliverables
- [x] `tests/test_ladder_queue.py` — Unit and property tests for `LadderQueue` (strict timestamp ordering, modulo wraparound edge cases, empty/dequeue behavior, large-scale random insert/pop parity against `PriorityQueue`).
- [x] `tests/test_core_dispatchers.py` — Unit/integration tests for `SequentialEventDispatcher`, `BkSysLogicalProcess`, `Simulation`, and event delivery invariants.
- [x] `tests/test_coroutine_asyncio.py` — Tests for `BkSysCoLogicalProcess` (`wait_for` pending buffer, `TIMEOUT_ERROR`, `create_future`, `alive_lps`, `context_switches`, multi-LP coroutine coordination).
- [x] `tests/test_analytical_validation.py` — Analytical validation tests comparing simulation outputs against closed-form queuing theory (Little's Law $L = \lambda W$, M/M/1 and M/M/c utilization/sojourn expectations, and multi-stage Jackson network conservation checks).
- [x] `tests/test_runtimes_e2e.py` — End-to-end tests exercising Node.js, Bun, and Java Loom runtime models across all 4 workloads in `scenarios/async_benchmarks.py` and `scenarios/queuing_network_async.py`.

#### Verification Gate
- [x] Full test suite (`30` sandboxed + `6` coroutine/asyncio = `36/36` tests) and all 3 sample apps (`synchronous_sequential_app`, `distributed_sequential_app`, `coroutine_network_sim`) pass with 0 failures and no skipped/relaxed assertions.
- [x] Analytical validation confirms Little's Law and queuing bounds within defined statistical tolerance.
- [x] Commit Milestone 5 changes locally on `main` using `[TEST] - <description>`.

---

### Milestone 6: `[REPORT]` — Experiment Runner, Visualizations & Final Evaluation Report

- **Assigned Agents:** Performance Evaluation Agent, Documentation Agent, Orchestrator Agent
- **Objective:** Execute reproducible benchmark sweeps across all runtimes and scenarios, export structured datasets and pure-Python SVG figures, and deliver the final comprehensive evaluation report and changelog.

#### Deliverables
- [x] `benchmarks/run_experiments.py` — Reproducible experiment harness running parameterized sweeps across Node.js, Bun, and Java Loom, exporting raw/aggregated metrics to `report/data/` and generating charts in `report/figures/`.
- [x] `report/data/` — Exported CSV and JSON datasets (per-workload sweeps, tail latency distributions, queuing network validation runs, sensitivity analyses).
- [x] `report/figures/` — **5 pure-Python SVG charts** visualizing:
  1. [x] Throughput & p99 Latency vs. Arrival Rate across Node.js, Bun, and Java Loom (`fig1_io_gateway.svg`).
  2. [x] Mixed CPU+I/O Latency & Utilization Degradation curves (`fig2_mixed_cpu_io.svg`).
  3. [x] Blocking & Carrier Pinning Sensitivity Impact (`fig3_blocking_pinning.svg`).
  4. [x] Bursty Saturation Drop Rate & Peak Memory Footprint (`fig4_bursty_saturation.svg`).
  5. [x] Multi-Stage Queuing Network (Figure 1) End-to-End Sojourn Time (`fig5_queuing_network.svg`).
- [x] `report/REPORT.md` — Comprehensive technical report covering methodology, BkitEvsim architecture & core fixes, critique of `docs/old_research.txt`, analytical validation, comparative performance analysis of Node.js vs. Bun vs. Java Loom, and workload selection guidelines.
- [x] `report/README.md` — Guide to reproducing experiments, reading `report/data/` schemas, and regenerating `report/figures/`.
- [x] `CHANGELOG.md` — Structured changelog documenting all milestones (`[DOCS]` through `[REPORT]`).

#### Verification Gate
- [x] Re-running `benchmarks/run_experiments.py --seeds 10` regenerates `report/data/` (`660` runs + `40` analytical runs, zero NaNs) and all 5 SVG charts in `report/figures/` cleanly with valid SVG XML.
- [x] Every numerical claim and table in `report/REPORT.md` matches the generated CSV/JSON outputs and observed test results.
- [x] Final test suite passes after all changes (`30/30` non-asyncio + `6/6` coroutine/asyncio = `36/36`).
- [x] Commit Milestone 6 changes locally on `main` using `[REPORT] - <description>`.
- [x] Post-report Fact-Check Audit (`[VERIFY]`): `benchmarks/fact_check_report.py` (`3,665/3,665` checks passing), `report/FACT_CHECK.md`, and `report/REPORT.md` accuracy & caveat fixes committed.
- [x] Architectural & DES Invariant Comments (`[DOCS]`): AST-verified comments added across all 10 core/runtime/scenario/benchmark modules (`36/36` tests + `3,665/3,665` fact-check passing).

---

## 3. Known Risks & Environment Notes

1. **Windows `python` vs. `python3` Alias:**
   - On Windows, `python3` often resolves to the Microsoft Store stub rather than the installed Python interpreter, whereas `python` invokes the active environment.
   - All scripts, `Makefile` commands, and documentation must avoid hardcoding `python3` (use `$(PYTHON)` / `python`, or check interpreter availability portably) and ensure compatibility with both Windows and Ubuntu 24.04 LTS.
2. **Windows Sandbox `asyncio` Loopback Socketpair Restriction:**
   - Python's default `ProactorEventLoop` (and `SelectorEventLoop` initialization) on Windows uses a loopback TCP `socketpair()` for self-pipe wakeup, which can fail with `PermissionError` / `WinError` in restricted Windows sandbox environments.
   - Tests and DES coroutine dispatchers should be aware of this constraint (e.g., testing pure DES event-loop/coroutine mechanics without requiring OS-level socket creation when possible, or documenting sandbox vs. standard host/Ubuntu execution clearly).
3. **`matplotlib` Absent — Pure-Python SVG Chart Generation:**
   - Assume `matplotlib` (and heavy plotting wheels) are not installed in the default environment.
   - Generate all 5 charts in `report/figures/` using a dependency-free, pure-Python SVG generator inside `benchmarks/run_experiments.py` (or a helper module) so figures are crisp, deterministic, version-controllable, and reproducible without external packages.
4. **Git Workflow — Local-Only Commits on `main`:**
   - All milestone commits must be created on the single local branch `main` using the `[TOPIC] - [DESCRIPTION]` convention.
   - **Do NOT run `git push`**; the user handles pushing to `origin/main`.
5. **Cross-Platform `Makefile` & Shell Utilities:**
   - Unix-specific shell commands in `Makefile` (`timeout`, `rm -rf`, `find ... -delete`, `|| true` syntax differences between `sh` and `pwsh`) can fail on native Windows `make` / PowerShell. Replace or guard them with portable Python one-liners or cross-platform targets in Milestone 2.
