# BkitEvsim Performance Evaluation — Phase 2 Rework Checklist

**Course:** CO3007 — System Performance Evaluation (HCMUT / VNU-HCM)  
**Target Mechanisms:** Concurrency & I/O Waiting Mechanisms — **EL** (Event Loop, $c = 1$), **KT** (Multi Kernel Thread, $c = 4, T = 200$), **VT** (Multi Virtual Thread, $c = 4$, unpinned Java 24+ model)  
**Design & Review Authority:** `docs/design/main.pdf`, `docs/review_feedback.md`, `PROMPT.md`, and `AGENTS.md`  
**Branch Policy:** Single local branch `main` — commit per milestone using `[TOPIC] - [DESCRIPTION]` (local commits only; **never run `git push`**)

---

## 1. Project Overview & Milestone Summary Table

This checklist tracks the **Phase 2 Rework** across all 6 milestones (`[DOCS]`, `[CORE]`, `[MODELS]`, `[TEST]`, `[REPORT]`, `[VERIFY]`), replacing the Phase 1 product-specific runtime stubs (`bkitevsim/runtimes/`) with the 3-LP / 6-event DES architecture (`Client`, `Server`, `IO`) specified in `docs/design/main.pdf` and `docs/review_feedback.md`.

| Milestone | Topic Tag | Assigned Agent(s) | Primary Deliverables | Status | Local Commit Status (`main`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | `[DOCS]` | Orchestrator Agent, Documentation Agent | `AGENTS.md`, `CHECKLIST.md`, `.gitignore` (`[Tt]emp/` verified) | Done | Committed (`[DOCS]`) |
| **2** | `[CORE]` | Coder Orchestration Agent | Hot-path optimizations & causality guard in `event.py`, `ladder_queue.py`, `sequential_eventdispatcher.py` | Done | Committed (`[CORE]`) |
| **3** | `[MODELS]` | Coder Orchestration Agent, EL Worker Agent, KT Worker Agent, VT Worker Agent | Cleanup of legacy product files; 3-LP/6-event `bkitevsim/models/` (`config.py`, `metrics.py`, `client.py`, `io_lp.py`, `server.py`, `runner.py`, `__init__.py`); fixed `scenarios/queuing_network_async.py` (`pe5` p. 4 Jackson topology) | In Progress | Pending (`[MODELS]`) |
| **4** | `[TEST]` | E2E Testing Agent | `tests/test_verification_design.py`, `tests/test_jackson_pe5.py`, updated `tests/test_coroutine_asyncio.py`, retained `tests/test_ladder_queue.py` & `tests/test_core_dispatchers.py` | Pending | Pending (`[TEST]`) |
| **5** | `[REPORT]` | Performance Evaluation Agent, Documentation Agent | `benchmarks/run_phase2_experiments.py` (pilot + 1,440-run G14 grid + Table 22 + V1–V5 + 5 SVG charts), new English `report/REPORT.md`, updated `report/README.md` | Pending | Pending (`[REPORT]`) |
| **6** | `[VERIFY]` | Fact-Check Agent, Orchestrator Agent, Documentation Agent | `benchmarks/fact_check_report.py`, `report/FACT_CHECK.md`, finalized `README.md`, `Makefile`, `CHANGELOG.md`, `CHECKLIST.md`, `temp/HANDOFF_DESIGN_TEAM.md`, `temp/HANDOFF_EXAMINERS_TEAM.md` | Pending | Pending (`[VERIFY]`) |

---

## 2. Detailed Milestone Checklists

### Milestone 1: `[DOCS]` — Phase 2 Rules, Design Alignment & Project Tracking

- **Assigned Agents:** Orchestrator Agent, Documentation Agent
- **Status:** **Done**
- **Objective:** Align `AGENTS.md`, `CHECKLIST.md`, and `.gitignore` with `docs/design/main.pdf`, `docs/review_feedback.md`, and `PROMPT.md` before Phase 2 code execution begins.

#### Deliverables
- [x] `AGENTS.md` — Synthesize Phase 2 architecture (3 mechanisms EL/KT/VT, 3-LP/6-event model, `docs/design/main.pdf` parameters & verification criteria, `docs/review_feedback.md` fixes, copyright rules per `LICENSE`, and agent charter).
- [x] `CHECKLIST.md` — Rewrite master 6-milestone Phase 2 Rework checklist (`[DOCS]`, `[CORE]`, `[MODELS]`, `[TEST]`, `[REPORT]`, `[VERIFY]`) with exact deliverables, verification gates, and risk notes.
- [x] `.gitignore` — Verify `[Tt]emp/` (alongside `[Dd]ocs/review_feedback.md`, `PROMPT.md`, and scratch directories) is excluded from git tracking so temporary Vietnamese handoff reports stay local-only.

#### Verification Gate
- [x] `AGENTS.md`, `CHECKLIST.md`, and `.gitignore` match `docs/design/main.pdf`, `docs/review_feedback.md`, and `PROMPT.md`.
- [x] Commit Milestone 1 changes locally on `main` using `[DOCS] - <description>` (do **not** run `git push`).

---

### Milestone 2: `[CORE]` — Simulator Hot-Path Optimizations & Causality Guard

- **Assigned Agents:** Coder Orchestration Agent
- **Status:** **Done**
- **Objective:** Optimize core DES event dispatch and queue performance to handle the 1,440-run G14 grid (`end_time = 800,000 ms`) while strictly preserving non-decreasing timestamp causality and all original copyright headers (`LICENSE` RESTRICTIONS §(c) / `docs/review_feedback.md` §3.9).

#### Deliverables
- [x] `bkitevsim/core/event.py` — Hot-path optimizations (`slots=True`, monotonic `itertools.count` ID replacing `uuid.uuid4()`) while keeping `Event` ordering and non-negative validation invariants with original copyright header intact.
- [x] `bkitevsim/queues/ladder_queue.py` — Hot-path optimizations (`thread_safe` flag, $O(1)$ bucket-boundary check, single-item pop fast-path) preserving `floor(timestamp / bucket_width)` and FIFO tie-breaking (G9), with original copyright header intact.
- [x] `bkitevsim/dispatchers/sequential_eventdispatcher.py` — Hot-path dispatch optimizations (`thread_safe=False`, guarded `logger.debug`, cached locals) and explicit **monotonic causality guard** (`event.timestamp >= self.current_time`) across `SequentialEventDispatcher` and `DistributedEventDispatcher`, with original copyright header intact.

#### Verification Gate
- [x] All existing core unit tests (`tests/test_ladder_queue.py`, `tests/test_core_dispatchers.py`) pass (`11 passed in 0.26s`, ~8.6x speedup) with 0 regressions.
- [x] Copyright headers in every modified core file remain untouched (`LICENSE` §(c) / `docs/review_feedback.md` §3.9), and modifications are documented for `CHANGELOG.md`.
- [x] Commit Milestone 2 changes locally on `main` using `[CORE] - <description>`.

---

### Milestone 3: `[MODELS]` — Legacy Cleanup, 3-LP / 6-Event Models & Jackson `pe5` Fix

- **Assigned Agents:** Coder Orchestration Agent, EL Worker Agent, KT Worker Agent, VT Worker Agent
- **Status:** **Pending**
- **Objective:** Remove Phase 1 product-biased runtime code, implement the clean 3-LP (`Client`, `Server`, `IO`) / 6-event (`REQUEST`, `REJECT`, `CPU_DONE`, `IO_REQ`, `IO_DONE`, `RESPONSE`) mechanism models (`EL`, `KT`, `VT`) in `bkitevsim/models/`, and align `scenarios/queuing_network_async.py` with slide `pe5` p. 4.

#### Deliverables
- [ ] **Legacy Product Cleanup:**
  - [ ] Remove legacy product runtime package `bkitevsim/runtimes/` (`models.py`, `base.py`, `nodejs.py`, `bun.py`, `java_loom.py`, `__init__.py`).
  - [ ] Remove legacy product benchmark scenario `scenarios/async_benchmarks.py`.
  - [ ] Remove obsolete legacy tests and runner (`tests/test_runtimes_e2e.py`, `tests/test_analytical_validation.py`, `benchmarks/run_experiments.py` and stale Phase 1 `report/data/` or `report/figures/` artifacts as superseded).
- [ ] **New 3-LP / 6-Event Package (`bkitevsim/models/`):**
  - [ ] `bkitevsim/models/__init__.py` — Clean public exports for configs, LPs, metrics, and runner.
  - [ ] `bkitevsim/models/config.py` — Unified mechanism configuration (`mechanism` in `{"EL", "KT", "VT"}`, `c`, `T`, `K`, `mean_s1`, `mean_s2`, `mean_d`, `arrival_rate`, `end_time`, `warmup_time`, `service_dist`, optional deterministic trace input for hand-trace testing, CRN `SeedSequence` configuration).
  - [ ] `bkitevsim/models/metrics.py` — Steady-state time-averaged collector (`[warmup_time, end_time]`): completion-window `X`, `E[r]`, `r_95`, `P_rej`, `U`, time-averaged `E[n]`, `E[n_q_core]`, `E[n_q_thread]`, `E[n_io]`, and per-request `E[w_core]`, `E[w_thread]` verifying `r == w_thread + w_core + s1 + d + s2`.
  - [ ] `bkitevsim/models/client.py` — `ClientLP`: Poisson arrival generation (`GENERATE_ARRIVAL` / fixed trace support), sends `REQUEST` (with `s1`, `d`, `s2`), receives `RESPONSE` / `REJECT`, computes response time `r = t_response - t_send`.
  - [ ] `bkitevsim/models/io_lp.py` — `IOLP`: receives `IO_REQ`, schedules `IO_DONE` back to `Server` at `now + d` without queueing or concurrency caps.
  - [ ] `bkitevsim/models/server.py` — `ServerLP` verified independently by **EL**, **KT**, and **VT** worker agents:
    - [ ] **EL:** `c = 1`, single FIFO `core_queue`, phase-2 (`on_io_done`) appended to back of `core_queue` (no microtask priority, no `libuv` pool).
    - [ ] **KT:** `c` cores + `T` kernel threads, FIFO `thread_queue` and FIFO `core_queue`, holds thread across I/O wait (`u` held until phase-2 `RESPONSE`), waiting-for-thread requests counted in `n <= K`.
    - [ ] **VT:** `c` cores, unpinned virtual threads (Java 24+ / JEP 491, no pinning, no artificial overheads), releases core during I/O wait, phase-2 appended to `core_queue`.
  - [ ] `bkitevsim/models/runner.py` — Single-run and multi-seed parallel execution helper returning structured metrics and 95% $t$-distribution confidence intervals.
- [ ] **Simulator Validation Scenario Fix:**
  - [ ] `scenarios/queuing_network_async.py` — Fix topology, routing probabilities, and service means to match slide `pe5` p. 4 Jackson network ($\lambda = 4\text{ job/s}$ entering `I/O` at $0.05\text{ s}$ $\to$ `CPU` $0.04\text{ s}$ $\to$ `Printer` $0.5$ / `Disk` $0.5$; `Printer` $0.03\text{ s}$ $\to$ `CPU`; `Disk` $0.06\text{ s}$ $\to$ `CPU` $0.6$ / exit $0.4$; expected $\rho_{\text{CPU}}=0.8, \rho_{\text{Printer}}=0.3, \rho_{\text{Disk}}=0.6, \rho_{\text{IO}}=0.2$, $E[R] \approx 1.545\text{ s}$).

#### Verification Gate
- [ ] Runtime invariant `n == b + len(core_queue) + len(thread_queue) + n_io`, `n <= K`, `b <= c`, `u <= T` holds at every event boundary for EL, KT, and VT.
- [ ] Smoke check against `docs/review_feedback.md` Table 30 ($c = 4, T = 32, E[d] = 190\text{ ms}$, overload) confirms KT gives $X \approx 0.16\text{ req/ms}$ and $U \approx 0.4$.
- [ ] Commit Milestone 3 changes locally on `main` using `[MODELS] - <description>`.

---

### Milestone 4: `[TEST]` — Phase 2 Verification & Validation Test Suite

- **Assigned Agents:** E2E Testing Agent
- **Status:** **Pending**
- **Objective:** Implement and pass all mandatory Phase 2 verification checks (per `docs/design/main.pdf` §10 & `docs/review_feedback.md` §5), `pe5` p. 4 Jackson validation, and retained core/coroutine tests.

#### Deliverables
- [ ] `tests/test_verification_design.py` — Comprehensive design verification suite:
  - [ ] **6 Queueing Reductions (`C1–C6c`):** 30 replications per case; expected closed-form metrics lie inside 95% CIs (`C1` M/M/1/K, `C2` M/M/c/K, `C3` Erlang B, `C4` M/M/c, `C5` M/M/$\infty$, `C6a` EL open network, `C6b` VT, `C6c` KT with large $T$).
  - [ ] **Max Saturation Rate (Table 30):** $c=4, E[s_1]=E[s_2]=5\text{ ms}, K=200, \lambda=1\text{ req/ms}, T=32$ across $E[d] \in \{10, 40, 190\}\text{ ms}$ within $< 2\%$ of analytical ceiling (`0.1 / 0.4 / 0.4`, and `0.16 (U=0.4)` for KT at $E[d]=190\text{ ms}$).
  - [ ] **Hand-Trace Verification (Table 11):** Deterministic 4-request trace ($t = 0, 1, 2.5, 3\text{ ms}$; $s_1=s_2=2\text{ ms}, d=5\text{ ms}, K=3$) confirming exact `E[r]`, `E[w_core]`, `E[w_thread]`, and request 4 `REJECT` for EL (`9.8333`, `0.8333`, `0`), VT (`9.0`, `0`, `0`), and KT (`11.1667`, `0`, `2.1667`).
  - [ ] **Exact Conservation & Per-Request Identity:** `sent == completed + rejected + in_server` and `n == b + |core_queue| + |thread_queue| + n_io` at all times (light, medium, overload for EL/KT/VT from $t = 0$), plus `r == w_thread + w_core + s1 + d + s2` on every completed request.
  - [ ] **Little's Law:** $E[n] / (X \cdot E[r]) \in [0.999, 1.001]$ across EL light load, VT medium load, and KT medium load (large $K$).
  - [ ] **Mechanism Equivalences:** Bit-for-bit / rounding-precision match under same seed for `EL == VT (c=1)` and `KT == VT (T >= K)`.
  - [ ] **2-Dispatcher Parity:** `sequential` and `distributed_sequential` produce identical results under the same seed.
- [ ] `tests/test_jackson_pe5.py` — Validates fixed `scenarios/queuing_network_async.py` against slide `pe5` p. 4 analytical Jackson values ($\rho_{\text{CPU}}=0.8, \rho_{\text{Printer}}=0.3, \rho_{\text{Disk}}=0.6, \rho_{\text{IO}}=0.2, E[R] \approx 1.545\text{ s}$).
- [ ] `tests/test_coroutine_asyncio.py` — Updated coroutine LP / `BkSysCoEventLoop` tests (aligned with Phase 2 cleanup, run on native Windows/Ubuntu outside restricted sandbox).
- [ ] `tests/test_ladder_queue.py` & `tests/test_core_dispatchers.py` — Retained and passing after Milestone 2 core hot-path optimizations.

#### Verification Gate
- [ ] All non-asyncio tests and native/un-sandboxed `test_coroutine_asyncio.py` pass with 0 failures and no skipped/relaxed assertions.
- [ ] Commit Milestone 4 changes locally on `main` using `[TEST] - <description>`.

---

### Milestone 5: `[REPORT]` — Full Experiment Grid, Validation Runs, Charts & English `REPORT.md`

- **Assigned Agents:** Performance Evaluation Agent, Documentation Agent
- **Status:** **Pending**
- **Objective:** Execute the pilot benchmark, full 48×30 = 1,440-run G14 factorial grid, Table 22 $T$-sensitivity sweep, and V1–V5 validation runs; export datasets and 5 SVG figures; author the new English `report/REPORT.md` and update `report/README.md`.

#### Deliverables
- [ ] `benchmarks/run_phase2_experiments.py` — Parallel, checkpointed Phase 2 experiment runner executing:
  - [ ] **Pilot benchmark:** Heavy-load configuration (`KT`, $f_{\text{IO}}=0.99$, $\rho_1=3.0$) to measure throughput/runtime and finalize `end_time`, `warmup_time`, and worker count.
  - [ ] **Full G14 Factorial Grid:** $3\text{ mechanisms (EL, KT, VT)} \times 4\ f_{\text{IO}} \in \{0.2, 0.5, 0.9, 0.99\} \times 4\ \rho_1 \in \{0.5, 0.9, 1.5, 3.0\} = 48\text{ configs} \times 30\text{ replications} = 1,440\text{ runs}$ at `end_time = 800,000 ms`, `warmup = 80,000 ms`, $c = 4$ (EL: $c=1$), $T = 200$, $K = 1000$, $E[s_1] = E[s_2] = 5\text{ ms}$.
  - [ ] **Table 22 $T$-Sensitivity Sweep:** Varying kernel-thread pool cap $T$ under I/O-heavy load to quantify KT thread-exhaustion cliff.
  - [ ] **`V1–V5` Validation Scenarios:** Experimental validation runs matching `docs/design/main.pdf` §11.5 Table 34 (including near-pure I/O wait, large $T/K$, small-$T$ V3, and $\lambda \in \{50\%, 80\%, 100\%, 110\%\}$ of per-mechanism capacity in V4, using shorter `end_time` where $\lambda \sim 100\text{ req/ms}$).
  - [ ] **`report/data/`:** Exported raw and aggregated CSV/JSON datasets with sample means, 95% $t$-CIs, and zero NaNs.
  - [ ] **`report/figures/`:** **5 pure-Python SVG charts** visualizing G14 factorial throughput/response/utilization/rejection, Table 22 $T$-sensitivity, and V1–V5 validation results.
- [ ] `report/REPORT.md` — New comprehensive English evaluation report following CO3007 10-step methodology, documenting BkitEvsim core/model changes (including `LICENSE`-compliant file attribution), C1–C6c & Table 30 verification, G14 factorial analysis, Table 22, V1–V5 validation, and honest methodological critique (referencing M. Choubey 2025 HackerNoon article per `docs/review_feedback.md` §6).
- [ ] `report/README.md` — Updated reproduction guide, CLI instructions for `benchmarks/run_phase2_experiments.py`, dataset schemas, and figure manifest.

#### Verification Gate
- [ ] All 1,440 G14 runs, Table 22 runs, and V1–V5 validation runs complete cleanly with checkpoint recovery verified and 0 NaNs.
- [ ] All 5 SVG charts validate as well-formed XML and render clean data/legends.
- [ ] Commit Milestone 5 changes locally on `main` using `[REPORT] - <description>`.

---

### Milestone 6: `[VERIFY]` — Fact-Check Audit, Repo Finalization & Vietnamese Handoff Reports

- **Assigned Agents:** Fact-Check Agent, Orchestrator Agent, Documentation Agent
- **Status:** **Pending**
- **Objective:** Perform an automated and manual fact-check of the implementation and `report/REPORT.md` against `docs/design/main.pdf` and raw outputs, finalize root repo docs/tooling, and produce gitignored Vietnamese handoff reports for the Design Team and Examiners Team.

#### Deliverables
- [ ] `benchmarks/fact_check_report.py` — Automated fact-checking script verifying every table, CI, equation, parameter, verification criterion (`C1–C6c`, Table 30, Table 11, Little's Law, equivalences, dispatchers), and numeric claim in `report/REPORT.md` against raw `report/data/` outputs and `docs/design/main.pdf`.
- [ ] `report/FACT_CHECK.md` — Structured Fact-Check Agent audit report documenting checks executed, pass/fail counts, and any resolved discrepancies.
- [ ] **Finalized Repository Files:**
  - [ ] `README.md` — Updated for Phase 2 (`bkitevsim/models/`, `benchmarks/run_phase2_experiments.py`, `tests/test_verification_design.py`, `tests/test_jackson_pe5.py`, cross-platform commands).
  - [ ] `Makefile` — Cross-platform targets updated for Phase 2 test suite and experiment runner.
  - [ ] `CHANGELOG.md` — Complete Phase 2 record, explicitly listing every modified instructor file (`event.py`, `ladder_queue.py`, `sequential_eventdispatcher.py`, `logical_coProcess.py`, `coroutine_network_sim.py`, `queuing_network_async.py`), what changed, why, and which tests verify it (`docs/review_feedback.md` §3.9).
  - [ ] `CHECKLIST.md` — Mark all 6 milestones complete and reconciled with final commit hashes/summaries.
- [ ] **Gitignored Temporary Vietnamese Handoff Reports (`temp/`):**
  - [ ] `temp/HANDOFF_DESIGN_TEAM.md` — Vietnamese handoff report for the Design Team covering §7 items from `docs/review_feedback.md` (LadderQueue `floor` fix removing G17 `1024 * bucket_width >= end_time` constraint, `distributed_sequential` parity, RNG `SeedSequence` choice vs. G8, finalized G14 `end_time`/`warmup`/replications, and any deviations + justifications).
  - [ ] `temp/HANDOFF_EXAMINERS_TEAM.md` — Vietnamese handoff report for the Examiners Team summarizing Phase 2 conformance, file inventory (newly authored vs. modified instructor files per `LICENSE`), verification/validation evidence, and reproducibility steps.

#### Verification Gate
- [ ] `benchmarks/fact_check_report.py` passes 100% of checks; `report/FACT_CHECK.md` records zero unresolved discrepancies.
- [ ] Full test suite passes after final edits; `git status` confirms `temp/HANDOFF_DESIGN_TEAM.md` and `temp/HANDOFF_EXAMINERS_TEAM.md` are ignored by `.gitignore`.
- [ ] Commit Milestone 6 tracked changes locally on `main` using `[VERIFY] - <description>` (do **not** run `git push`).

---

## 3. Environment, License & Risk Notes

1. **`LICENSE` §(c) / `docs/review_feedback.md` §3.9 — Copyright Header Preservation:**
   - **Never remove or alter** existing copyright, trademark, or proprietary headers in any instructor or project file (including newly created files if headers are used).
   - Instructor files may be modified for CO3007 bug fixes/optimizations (`LICENSE` GRANT OF LICENSE), and **every modification** to instructor files must be documented in `CHANGELOG.md` and `report/REPORT.md` (file, change, rationale, verifying test) rather than inside copyright headers.
2. **12-Core Parallel Execution & Checkpointing (1,440-Run G14 Grid):**
   - With `end_time = 800,000 ms`, `warmup = 80,000 ms`, 48 configurations × 30 seeds = 1,440 runs (plus Table 22 and V1–V5), single-process execution could take hours (`docs/review_feedback.md` §4.3).
   - `benchmarks/run_phase2_experiments.py` must run a pilot timing check first, leverage 12-core `multiprocessing` / `ProcessPoolExecutor` safely with deterministic per-run seeds, and implement incremental checkpointing (e.g., per-config or per-seed flush/resume) to prevent lost work on interruption.
3. **Windows `python` vs. `python3` Alias:**
   - On Windows, `python3` resolves to a broken Microsoft Store alias. Always invoke `python` (and keep `PYTHON ?= python` in `Makefile`).
4. **`asyncio` Loopback `socketpair` Sandbox Constraint:**
   - `BkSysCoEventLoop` calls `asyncio.run(...)`, which opens a loopback TCP `socketpair()` on Windows and fails with `PermissionError` inside restricted sandboxes. Run `tests/test_coroutine_asyncio.py`, `apps.distributed_sequential_app`, and `scenarios.coroutine_network_sim` on **native Windows** (outside restricted sandbox) or **Ubuntu 24.04 LTS**. All `bkitevsim/models/` (`SequentialEventDispatcher` / `DistributedEventDispatcher`) runs require no sockets and work anywhere.
5. **Local-Only `main` Commits:**
   - Work exclusively on local branch `main` using `[TOPIC] - [DESCRIPTION]` commits at each milestone. **NEVER run `git push`.**
