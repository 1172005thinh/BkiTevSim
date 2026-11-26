# AGENTS.md — BkitEvsim Project Engineering Guide

**Course**: CO3007 — System Performance Evaluation (VNU-HCM)  
**Authoritative Specs**: `docs/design/main.pdf` (Phase 1 Design), `docs/review_feedback.md` (Design Review), `LICENSE`, `PROMPT.md`

---

## 1. Three Distinct Roles (Never Conflate)

1. **Real Systems** (`Node.js` / `Python asyncio`, `Tomcat` / `Python 3.13` free-threaded, `Java 24+` virtual threads JEP 491): Background reference and §11 validation targets only.
2. **Simulation Tool** (`bkitevsim` DES core: `Event`, `BkSysLogicalProcess`, `SequentialEventDispatcher`, `DistributedEventDispatcher`, `LadderQueue`, `BkSysCoEventLoop`): Provided Python DES framework. `BkSysCoEventLoop` uses `asyncio` internally as a tool implementation detail — **NOT** the `EL` model under evaluation.
3. **DES Models** (target `bkitevsim/models/`, replacing product-named `bkitevsim/runtimes/`): Our 3-LP, 6-event model implementing mechanisms `EL`, `KT`, and `VT` in virtual milliseconds (`ms`) and `request/ms`.

---

## 2. Codebase Map

- `bkitevsim/core/` — `event.py`, `logical_process.py`, `logical_coProcess.py`, `simulation.py`.
- `bkitevsim/dispatchers/` — `sequential_eventdispatcher.py` (`SequentialEventDispatcher`, `DistributedEventDispatcher`).
- `bkitevsim/queues/` — `ladder_queue.py`, `priority_queue.py`.
- `bkitevsim/models/` *(Phase 2 target)* — Unified 3-LP model (`ClientLP`, `ServerLP`, `IOLP`), 6 events, metrics collector.
- `benchmarks/` & `scenarios/` — Experiment runner, verification/validation drivers, and `scenarios/queuing_network_async.py`.
- `tests/` & `report/` — Unit/V&V test suites, `report/REPORT.md`, `report/FACT_CHECK.md`, CSV/JSON/SVG outputs.

---

## 3. 3-LP, 6-Event Architecture & Mechanism Rules (Table 8, Feedback §4.1–4.2)

### Logical Processes & Events
| LP | Responsibility | Receives | Sends |
| :--- | :--- | :--- | :--- |
| `ClientLP` | Generates arrivals (open-loop Poisson, deterministic trace, or optional closed-loop `(N, Z)`) via 4 independent RNG streams `np.random.SeedSequence(seed).spawn(4)` (`arrivals`, `s1`, `d`, `s2`, G8); computes `r = t_RESPONSE - t_REQUEST` | `RESPONSE`, `REJECT` (+ internal `GENERATE_ARRIVAL`) | `REQUEST` |
| `ServerLP` | Unified class (`mechanism in {"EL", "KT", "VT"}`, `K=1000`); enforces admission, thread/core queues, and CPU execution | `REQUEST`, `CPU_DONE` (self-event), `IO_DONE` | `CPU_DONE`, `IO_REQ`, `RESPONSE`, `REJECT` |
| `IOLP` | $M/M/\infty$ network I/O delay `d` (`at = now + d`), zero queueing (G4) | `IO_REQ` | `IO_DONE` |

### Mechanism Comparison (Table 8 — Only Difference Is What Is Held During I/O)
| Mechanism | Cores `c` | Threads `T` | Queues (All FIFO, G3) | Held During I/O | Phase 2 CPU Placement |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **EL** | `1` | N/A | Single `core_queue` | Neither core nor thread (no `libuv` pool, G18) | Back of `core_queue` (no microtask priority, G3) |
| **KT** | `4` | `200` | `thread_queue` + `core_queue` | **1 OS thread** (`REQUEST` to `RESPONSE`); releases core | Back of `core_queue` (keeps held thread `u`) |
| **VT** | `4` | N/A | Single `core_queue` | Neither carrier nor thread (zero pinning, JEP 491, G10) | Back of `core_queue` |

- **Zero Invented Constants (G11, G20)**: No `cpu_speed_factor`, no dispatch/context-switch overheads, no memory footprint metrics. CPU phases are non-preemptive (G3); equal-timestamp ties preserve FIFO insertion order (G9).
- **Exact State Invariant (every instant)**:
  `n == b + |core_queue| + |thread_queue| + n_io`, with `0 <= n <= K`, `0 <= b <= c`, `0 <= u <= T` (`thread_queue` waiters count inside `n <= K`, G1).

---

## 4. DES Invariants, Metrics (§5.3) & Experimental Grid (Tables 15, 16, 19, 22)

### DES Invariants
1. **Strict Causality**: Dispatch events in non-decreasing `timestamp` order; raise on negative deltas or backward scheduling.
2. **Virtual vs. Wall-Clock Time**: All system metrics use virtual time (`ms`); host `time.perf_counter()` measures simulator cost only.
3. **Deterministic CRN Seeding**: Per-replication `SeedSequence(seed).spawn(4)` gives identical `(arrival, s1, d, s2)` streams across `EL`, `KT`, `VT`.
4. **Warmup Trimming**: Discard transient `[0, warmup)` observations before computing steady-state metrics and 95% Student's-t CIs.

### Metrics (§5.3)
- **Primary**:
  - `X` = requests **completed** in `[warmup, end_time]` / `window` (fixes overload undercounting).
  - `E[r]`, `r_95` over the same completed set (`r = t_RESPONSE - t_REQUEST`).
  - `P_rej` = `rejected / arrivals` within `[warmup, end_time]`.
  - `U` = `busy_core_area / (c * window)`.
- **Explanatory**: Time-weighted `E[n]`, `E[n_q_core]`, `E[n_q_thread]`, `E[n_io]`; completed-request `E[w_core]` (sum of phase 1 + phase 2 waits, G21) and `E[w_thread]` (`0` if unqueued).

### Constants & Experimental Grid
- **Table 15 Constants**: `c = 4` (`EL: c = 1`), `T = 200` (`KT`), `K = 1000`, `E[s1] = E[s2] = 5 ms`, exponential distributions (G6), FIFO queues (G3).
- **Table 19 Factors** (Baseline: `KT`, `f_IO = 0.5`, `rho_1 = 0.5`):
  - `F1` mechanism: `EL`, `KT`, `VT`.
  - `F2` `f_IO in {0.2, 0.5, 0.9, 0.99}` $\Rightarrow$ `E[d] in {2.5, 10, 90, 990} ms`.
  - `F3` `rho_1 in {0.5, 0.9, 1.5, 3.0}` $\Rightarrow$ `lambda in {0.05, 0.09, 0.15, 0.30} req/ms` (`50, 90, 150, 300 req/s`).
- **Full G14 Grid**: `48` configs $\times$ `30` replications = `1,440` runs (`end_time = 800,000 ms`, `warmup = 80,000 ms`), plus Table 22 `T`-sensitivity (`KT`, `f_IO = 0.99`, `rho_1 = 3.0`, `T in {50, 100, 200}`).

---

## 5. Mandatory Verification (§10) & Validation (§11)

- **Section 10 Verification**:
  - `C1–C6c` (Tables 26–29, 30 reps): analytical expectations (`M/M/1/K`, `M/M/c/K`, Erlang B, `M/M/c`, `M/M/∞`, open-network `C6a–C6c`) inside 95% CI.
  - Table 30 overload ceilings (`< 2%` error; `c=4, T=32, K=200, lambda=1 req/ms`): `EL -> X=0.1, U=1`; `VT -> X=0.4, U=1`; `KT -> X=0.4, U=1` (`E[d]=10, 40`) and **`X=0.16, U=0.4`** (`E[d]=190`).
  - Exact conservation (`sent == completed + rejected + in_server`), `r == w_thread + w_core + s1 + d + s2` per request, and Little's Law `E[n] / (X * E[r]) in 1 ± 0.001`.
  - Mechanism equivalences (same seed): `EL == VT(c=1)` and `KT(T >= K) == VT`.
  - Table 11 deterministic hand-trace (`s1=s2=2, d=5, K=3`, arrivals `0, 1, 2.5, 3 ms`, req 4 `REJECT`): `EL` (`E[r]=9.8333, E[w_core]=0.8333`), `VT` (`9, 0`), `KT` (`11.1667, E[w_thread]=2.1667`).
  - 2-dispatcher parity (`sequential` vs. `distributed_sequential`), monotonic `LadderQueue` timestamps, and slide `pe5` p. 4 Jackson network (`scenarios/queuing_network_async.py`: `I/O -> CPU -> Printer/Disk`, `lambda=4 job/s`, `E[r] ≈ 1.545 s`).
- **Section 11 Validation (`V1–V5`, Table 34)**: Directional comparison against Kaeten & Lignitz (2026) and Choubey (2025) HackerNoon context. `ServerLP` and runner must support arbitrary `(c, T, K, E[s1], E[s2], E[d], lambda)` and deterministic `d` without code edits. Exclude out-of-design scenarios (`blocking_and_pinning`, `bursty_saturation`) and unsupported metrics from Phase 2 main results.

---

## 6. Copyright (`LICENSE` §3.9), Team Charter, Environment & Git

- **Copyright Protection (`LICENSE` Restrictions (c))**: **NEVER remove or modify existing copyright headers** in any file (including new files). Document all professor-file modifications (`bkitevsim/queues/ladder_queue.py`, `bkitevsim/core/logical_coProcess.py`) in `CHANGELOG.md`, `report/REPORT.md`, and `temp/HANDOFF_*.md`.
- **8-Agent Team + Fact-Check Agent (`PROMPT.md` Task 5)**:
  - **Orchestrator**: Plans milestones, updates `CHECKLIST.md`, manages user approval gates.
  - **Documentation**: Maintains `AGENTS.md`, `README.md`, `CHANGELOG.md`, and `temp/HANDOFF_*.md`.
  - **Coder Orchestration**: Owns shared `bkitevsim/models/` interfaces, DES invariants, and reviews worker code.
  - **EL Worker / KT Worker / VT Worker**: Implement and unit-test `EL`, `KT`, and `VT` behavior inside `ServerLP`.
  - **E2E Testing**: Owns §10 verification (`C1–C6c`, Table 30, Table 11, Little's Law, equivalences, dispatchers) and `LadderQueue` tests.
  - **Performance Evaluation**: Runs the 1,440-run grid, Table 22 `T`-sensitivity, §11 `V1–V5` validation, statistical analysis, and `report/REPORT.md`.
  - **Fact-Check Agent**: Independently audits code, CSV/JSON/SVG artifacts, and `report/REPORT.md` against `docs/design/main.pdf`.
- **Environment & Git**:
  - Always use `python` on Windows (`python3` is a broken Store stub). `asyncio` (`BkSysCoEventLoop`) tests require native Windows (`BypassSandbox: true`) or Ubuntu 24.04 LTS.
  - Commit locally on `main` at each milestone using `[TOPIC] - [DESCRIPTION]`; **NEVER** run `git push`. Put temporary handoff reports in gitignored `temp/`.
