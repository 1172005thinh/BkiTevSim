# BkitEvsim Performance Evaluation Report: Event Loop, Multi-Kernel-Thread, and Multi-Virtual-Thread Concurrency Mechanisms

**Course:** CO3007 — System Performance Evaluation (Ho Chi Minh City University of Technology, VNU-HCM)  
**Design Authority:** Phase 1 Specification (`docs/design/main.pdf`) and Design Review (`docs/review_feedback.md`)  
**Environment:** Python `3.14.2`, `numpy 2.4.5`, `scipy 1.17.1`, `pandas 3.0.3` (`10` parallel worker processes, `OMP_NUM_THREADS=1`)  
**Dataset Scope:** `1,440` G14 factorial runs (`48` configs $\times$ `30` CRN seeds `[1000..1029]`) + `90` Table 22 $T$-sensitivity runs (`3` configs $\times$ `30` seeds) + `560` Section 11 validation runs (`V1–V5` + deterministic I/O checks, `10` seeds `[1000..1009]`) + `300` Section 10 reduction runs (`C1–C6c`) + `15` Jackson `pe5` runs (`2,405` checkpointed replications + deterministic/analytical checks in `2374.63s` wall time).

---

## 1. Executive Summary

Using the **BkitEvsim** discrete-event simulation (DES) framework, we evaluated three asynchronous server concurrency mechanisms across the 10-step CO3007 methodology: **EL** (Event Loop, $c = 1$ CPU core, non-blocking I/O), **KT** (Multi-Kernel-Thread, $c = 4$ CPU cores, $T = 200$ OS threads held across I/O wait), and **VT** (Multi-Virtual-Thread, $c = 4$ carrier cores, unpinned Java 24+ JEP 491 model releasing carriers during I/O wait).

1. **Answer to Research Question Q1 (Throughput $X$, Tail Latency $r_{95}$, and I/O Retention):**
   - At **light and moderate offered load** ($\rho_1 \in \{0.5, 0.9\}$, $\lambda \in \{0.05, 0.09\}\text{ req/ms}$), all three mechanisms sustain full offered throughput ($X \approx \lambda$, $P_{\text{rej}} = 0.0000$) across every I/O ratio $f_{\text{IO}} \in \{0.2, 0.5, 0.9, 0.99\}$. However, **KT and VT deliver substantially lower $r_{95}$ than EL** ($26.88\text{ ms}$ vs. $297.34\text{ ms}$ at $f_{\text{IO}}=0.2, \rho_1=0.9$, Welch $p = 4.94 \times 10^{-30}$) because EL multiplexes all CPU phases onto $c=1$ core ($U = 0.8993$, $E[w_{\text{core}}] = 89.83\text{ ms}$), whereas KT and VT spread work across $c=4$ cores ($U = 0.2248$, $E[w_{\text{core}}] = 0.05\text{ ms}$).
   - At **EL saturation** ($\rho_1 = 1.5$, $\lambda = 0.15\text{ req/ms}$), EL hits its single-core ceiling $X \approx 0.1000\text{ req/ms}$ ($U = 1.0000$, $P_{\text{rej}} \approx 0.3324\text{–}0.3333$, $E[r] \approx 9971\text{–}9982\text{ ms} \approx K/X$), while **KT and VT tie identically** at $X = 0.14994\text{ req/ms}$ ($P_{\text{rej}} = 0$, $U = 0.3748$) because mean concurrency remains below $T = 200$ ($E[n] \le 150.10$).
   - At **high load and extreme I/O** ($f_{\text{IO}} = 0.99$, $\rho_1 = 3.0$, $E[d] = 990\text{ ms}$, $\lambda = 0.30\text{ req/ms}$), **KT and VT separate decisively**: offered concurrency ($\lambda(E[s_1]+E[d]+E[s_2]) = 300 > T = 200$) exhausts KT's OS thread pool. **VT wins** with $X = 0.30000 \pm 0.00026\text{ req/ms}$, $E[r] = 1005.40 \pm 0.75\text{ ms}$, $r_{95} = 2980.27 \pm 3.48\text{ ms}$, $P_{\text{rej}} = 0.0000$, and $U = 0.7500$; **KT drops to** $X = 0.19970 \pm 0.00015\text{ req/ms}$, $E[r] = 4997.91 \pm 3.81\text{ ms}$, $r_{95} = 6981.82 \pm 6.58\text{ ms}$, $P_{\text{rej}} = 0.3343 \pm 0.0008$, and **$U = 0.4994 \pm 0.0005$** (Welch $p = 2.42 \times 10^{-94}$ on $X$). Under zero-cost thread switching (G11), this single difference arises strictly from **KT holding an OS thread across I/O wait**.
2. **Answer to Research Question Q2 (Overload Onset & Bottleneck Queue):**
   - **EL** saturates at $\rho_1 = 1.0$ ($\lambda = 0.10\text{ req/ms}$); **`core_queue` grows first** ($E[n_{q,\text{core}}] = 8.08\text{–}8.10$ at $\rho_1=0.9 \to 897.98\text{–}998.20$ for $\rho_1 \ge 1.5$).
   - **KT** exhibits two ceilings: its **thread ceiling** $X_{\max}^{\text{thread}} = T / (E[s_1]+E[d]+E[s_2])$ triggers first when $f_{\text{IO}} = 0.99$ ($\rho_1 = 2.0$, $X_{\max}^{\text{thread}} = 0.20\text{ req/ms}$), causing **`thread_queue` to saturate** ($E[n_{q,\text{thread}}] = 798.06$, $E[w_{\text{thread}}] = 3996.40\text{ ms}$) while `core_queue` stays nearly empty ($E[n_{q,\text{core}}] = 0.16$) and CPU cores sit **50% idle** ($U = 0.4994$). For $f_{\text{IO}} \le 0.9$, CPU saturates before threads ($\rho_1 = 4.0$).
   - **VT** has no thread limit ($T = \infty$ in effect) and only saturates at the 4-core CPU ceiling $\rho_1 = 4.0$ ($\lambda = 0.40\text{ req/ms}$), where `core_queue` grows first. Across all 16 G14 cells ($\rho_1 \le 3.0$), VT experiences zero rejections.

---

## 2. System Goals, Boundaries & Three-Role Distinction

Following the CO3007 Phase 1 specification (`docs/design/main.pdf` §1, Table 1–3), this evaluation strictly separates three distinct roles:

1. **Real Systems (Validation Targets & Parameter References Only):** Single-threaded event loops (`Node.js`, `Python asyncio`), thread-per-request kernel pools (`Apache Tomcat` `maxThreads = 200`, `Python 3.13` free-threaded), and unpinned virtual-thread schedulers (`Java 24+` with JEP 491).
2. **Simulation Tool (`bkitevsim` DES Core):** The instructor-provided framework (`Event`, `BkSysLogicalProcess`, `SequentialEventDispatcher`, `DistributedEventDispatcher`, `LadderQueue`, `BkSysCoEventLoop`). Although `BkSysCoEventLoop` uses Python `asyncio` internally to coordinate coroutine LPs, that internal loop is a **simulator implementation detail**, not the `EL` mechanism under study.
3. **DES Models (`bkitevsim/models/`):** Our 3-LP, 6-event model executing strictly in **virtual milliseconds (`ms`)** and **`request/ms`** (`ClientLP`, `ServerLP`, `IOLP`), where cores $c$ and threads $T$ are integer state counters and service/I/O durations $s_1, d, s_2$ are pure event timestamp offsets (assumption G2).

**System Boundary:** Inside the boundary lie the server admission buffer ($K = 1000$), FIFO `thread_queue` (KT only, $T = 200$), FIFO `core_queue` ($c = 4$, or $c = 1$ for EL), and mechanism rules. Outside the boundary lie the open-loop Poisson `ClientLP`, the $M/M/\infty$ `IOLP` (zero queueing, zero network failures, G4/G18), client-server network RTT (G19), thread memory footprint (G20), and OS context-switch/pinning overheads (G10/G11).

---

## 3. 3-LP / 6-Event Model Architecture & Software Provenance

### 3.1 Logical Processes, Events, and Mechanism State Machine

```mermaid
flowchart LR
    C["ClientLP (4 CRN RNG Streams)"] -->|"REQUEST (s1, d, s2)"| S["ServerLP (Unified EL / KT / VT, K=1000)"]
    S -->|"RESPONSE / REJECT"| C
    S -->|"CPU_DONE (self, t + s1 or s2)"| S
    S -->|"IO_REQ (t)"| IO["IOLP (M/M/inf, zero queue)"]
    IO -->|"IO_DONE (t + d)"| S
    C -.->|"Arrival, Completion, Rejection"| MC["Phase2MetricsCollector [warmup, end_time]"]
    S -.->|"Time-Weighted State (n, b, nq_core, nq_thread, n_io)"| MC
```

```mermaid
classDiagram
    class BkSysLogicalProcess {
        +int lp_id
        +float local_virt_time
        +initialize()
        +handle_event(event)
        +send_event(event)
    }
    class ClientLP {
        +SimulationConfig config
        +Phase2MetricsCollector metrics
        -_rng_arr, _rng_s1, _rng_d, _rng_s2
        +initialize()
        +handle_event(event)
    }
    class ServerLP {
        +str mechanism
        +int c, T, K
        +int n, b, u, n_io
        +Deque core_queue
        +Deque thread_queue
        +handle_event(event)
        -_assert_invariants()
    }
    class IOLP {
        +int io_events_handled
        +handle_event(event)
    }
    BkSysLogicalProcess <|-- ClientLP
    BkSysLogicalProcess <|-- ServerLP
    BkSysLogicalProcess <|-- IOLP
```

All three mechanisms share the single `ServerLP` implementation (`bkitevsim/models/server.py`), enforcing the exact continuous conservation invariant $n = b + |\text{core\_queue}| + |\text{thread\_queue}| + n_{\text{io}}$ with $0 \le n \le K$, $0 \le b \le c$, and (for KT) $0 \le u \le T$ and $u = b + |\text{core\_queue}| + n_{\text{io}}$:

| Mechanism | Cores $c$ | Threads $T$ | Queues (All FIFO, G3) | Held During I/O Wait | Phase-2 (`IO_DONE`) CPU Placement |
| :--- | :---: | :---: | :--- | :--- | :--- |
| **EL** | `1` | N/A | Single `core_queue` | Neither core nor thread (no `libuv` pool, G18) | Back of `core_queue` (no microtask priority, G3) |
| **KT** | `4` | `200` | `thread_queue` + `core_queue` | **1 OS thread** (`REQUEST` to `RESPONSE`); releases core | Back of `core_queue` (keeps held thread `u`) |
| **VT** | `4` | N/A | Single `core_queue` | Neither carrier nor thread (JEP 491 unpinned, G10) | Back of `core_queue` |

### 3.2 Software Architecture & File Provenance (`LICENSE` §3.9)

Per `LICENSE` Restrictions §(c) and `docs/review_feedback.md` §3.9, **no original copyright headers were removed or altered** in any instructor or team file. Legacy Phase 1 product-biased stubs (`bkitevsim/runtimes/`, `scenarios/async_benchmarks.py`, `benchmarks/run_experiments.py`, `tests/test_runtimes_e2e.py`, `tests/test_analytical_validation.py`) were completely removed.

#### Newly Authored Team Files

| File Path | Role | Verified By |
| :--- | :--- | :--- |
| `bkitevsim/models/__init__.py` | Public package exports for 3-LP Phase 2 models | `tests/test_verification_design.py` |
| `bkitevsim/models/config.py` | `ModelEventType`, `Request`, `SimulationConfig` (Poisson, deterministic trace, closed-loop) | `tests/test_verification_design.py` |
| `bkitevsim/models/client.py` | `ClientLP` with 4 independent CRN RNG streams (`SeedSequence(seed).spawn(4)`, G8) | `tests/test_verification_design.py` |
| `bkitevsim/models/server.py` | Unified `ServerLP` (`EL`, `KT`, `VT`) + exact state-invariant checks | `tests/test_verification_design.py` |
| `bkitevsim/models/io_lp.py` | $M/M/\infty$ `IOLP` (`IO_REQ` $\to$ `IO_DONE` at `now + d`) | `tests/test_verification_design.py` |
| `bkitevsim/models/metrics.py` | `Phase2MetricsCollector` (§5.3 completion-window & time-weighted metrics) | `tests/test_verification_design.py` |
| `bkitevsim/models/runner.py` | `run_simulation()` and `ModelCoAdapter` (`BkSysCoEventLoop` bridge) | `tests/test_verification_design.py`, `tests/test_coroutine_asyncio.py` |
| `scenarios/queuing_network_async.py` | Corrected 4-station open Jackson network matching course slide `pe5` p. 4 | `tests/test_jackson_pe5.py` |
| `benchmarks/run_phase2_experiments.py` | Checkpointed parallel runner (`ProcessPoolExecutor`, LPT ordering, SVGs, CSV/JSON export) | Execution of all 2,405 runs + XML SVG validation |
| `tests/test_verification_design.py` | Mandatory §10 verification suite (`C1–C6c`, Table 30, Table 11, conservation, Little's Law, equivalences, dispatchers) | `pytest` |
| `tests/test_jackson_pe5.py` | Multi-replication CI validation of slide `pe5` p. 4 Jackson network | `pytest` |
| `tests/test_ladder_queue.py`, `tests/test_core_dispatchers.py` | Unit/regression tests for modified core DES queue & dispatchers | `pytest` |

#### Modified Instructor Files (`LICENSE` Grant of License)

| Instructor File | Exact Modification | Rationale | Verifying Test(s) |
| :--- | :--- | :--- | :--- |
| `bkitevsim/queues/ladder_queue.py` | Replaced `% self.num_buckets` wraparound with monotonic `math.floor(timestamp / bucket_width)`; added `thread_safe` flag, $O(1)$ bucket boundary pruning in `_peek_min_entry`, single-item pop fast-path, and fixed `pop_events_after`/`peek_timestamp` | Eliminates modulo wraparound causality inversion (removing Phase 1 G17 $1024 \times \text{bucket\_width} \ge \text{end\_time}$ constraint) and speeds up hot-path dispatch while keeping FIFO tie-breaking (G9) | `tests/test_ladder_queue.py`, `tests/test_verification_design.py` |
| `bkitevsim/core/event.py` | Added `slots=True` on `Event` and replaced `uuid.uuid4()` with `itertools.count(1)` event IDs | Reduces per-event allocation/CPU cost across multi-million-event 800,000 ms runs while preserving timestamp ordering | `tests/test_core_dispatchers.py`, `tests/test_verification_design.py` |
| `bkitevsim/dispatchers/sequential_eventdispatcher.py` | Added `thread_safe=False` on internal queues, `logger.isEnabledFor(logging.DEBUG)` guards, local method caching, and explicit `event.timestamp >= self.current_time` causality check in both dispatchers | Prevents silent time-reversal bugs and accelerates `SequentialEventDispatcher` & `DistributedEventDispatcher` | `tests/test_core_dispatchers.py`, `tests/test_verification_design.py` |
| `bkitevsim/core/logical_coProcess.py` | Fixed `EVENT_TIMEOUT_ERROR` $\to$ `TIMEOUT_ERROR`, inverted `if alive_lps:` termination check, `BkSysFuture(loop=...)` binding, `context_switches` counter, and `_pending_events` drain in `wait_for` | Repairs broken coroutine event-loop termination, timeout handling, and early-event buffering | `tests/test_coroutine_asyncio.py` |
| `scenarios/coroutine_network_sim.py` | Updated `arrivals_processed` inside the loop from `received + dropped` | Fixes infinite wait when socket arrivals finish before `end_time` | `tests/test_coroutine_asyncio.py` |
| `Makefile` | Replaced POSIX-only `timeout`/`rm`/`find` with cross-platform Python subprocess/pathlib commands and `PYTHON ?= python` | Enables native execution on Windows (`pwsh`) and Ubuntu 24.04 LTS | `make test` |

---

## 4. Metrics, Parameters, Experimental Grid & Pilot Sizing

### 4.1 Steady-State Metrics (§5.3)

All metrics are computed strictly over the steady-state window $[t_{\text{warmup}}, t_{\text{end}}]$ (`W = end_time - warmup_time`):
- **Throughput $X$ (`req/ms`):** Requests **completed** (`RESPONSE` received) inside $[t_{\text{warmup}}, t_{\text{end}}]$ divided by $W$. Counting completions inside the window avoids overload undercounting that occurs if only post-warmup arrivals are tracked.
- **Response Time $E[r]$, $r_{95}$, $r_{99}$ (`ms`):** Sample mean and empirical 95th/99th percentiles over the same completed-request set, where $r = t_{\text{RESPONSE}} - t_{\text{REQUEST}} = w_{\text{thread}} + w_{\text{core}} + s_1 + d + s_2$.
- **Rejection Probability $P_{\text{rej}}$:** `rejected_in_window / arrivals_in_window`.
- **Core Utilization $U$:** Time-weighted busy core area divided by $(c \cdot W)$.
- **Explanatory Metrics:** Time-weighted occupancies $E[n]$, $E[n_{q,\text{core}}]$, $E[n_{q,\text{thread}}]$, $E[n_{\text{io}}]$; completed-request waiting times $E[w_{\text{core}}]$ (sum of phase-1 and phase-2 waits, G21) and $E[w_{\text{thread}}]$ ($0$ when unqueued); and Little's Law diagnostic $E[n] / (X \cdot E[r])$.

### 4.2 Factors, Constants (Tables 15, 16, 19, 22) & Pilot Benchmark

- **Table 15 Constants:** $c = 4$ (`EL`: $c = 1$), $T = 200$ (`KT`), $K = 1000$, $E[s_1] = E[s_2] = 5.0\text{ ms}$, exponential interarrival/service/I/O distributions (G6), FIFO queues (G3).
- **Table 19 Factorial Grid (G14):**
  - `F1` Mechanism: `EL`, `KT` (baseline), `VT`.
  - `F2` I/O Ratio $f_{\text{IO}} \in \{0.2, 0.5\text{ (baseline)}, 0.9, 0.99\} \implies E[d] = \frac{f_{\text{IO}}}{1 - f_{\text{IO}}}(E[s_1]+E[s_2]) \in \{2.5, 10.0, 90.0, 990.0\}\text{ ms}$.
  - `F3` Single-Core Load $\rho_1 = \lambda(E[s_1]+E[s_2]) \in \{0.5\text{ (baseline)}, 0.9, 1.5, 3.0\} \implies \lambda \in \{0.05, 0.09, 0.15, 0.30\}\text{ req/ms}$.
  - **Horizon & Replications:** `end_time = 800,000.0 ms`, `warmup_time = 80,000.0 ms` ($W = 720,000.0\text{ ms}$), $n = 30$ CRN seeds (`1000..1029`) $\implies 48 \times 30 = 1,440$ runs.
- **Pilot Benchmark (`KT, f_IO=0.99, rho_1=3.0, seed=1000`):** Single-process execution finished in **`3.794s`** (`1,360,378` events, $X = 0.199706\text{ req/ms}$, $E[r] = 4997.03\text{ ms}$, $P_{\text{rej}} = 0.3358$, $U = 0.5010$), projecting `~268.6s` load-scaled (`546.3s` upper bound) across `10` workers. In full multi-process execution across 10 workers (sharing memory/L3 bandwidth), all `1,440` G14 runs completed in **`1306.2s` (`21.77 min`)**, Table 22 (`90` runs) in **`133.6s`**, `V1–V5` (`560` runs) in **`796.1s`**, `C1–C6c` (`300` runs) in **`101.6s`**, and Jackson `pe5` (`15` runs) in **`15.3s`** (`2374.63s` total suite wall time, with JSONL checkpointing).

---

## 5. Verification Results (Section 10 & Slide `pe5` p. 4)

Every mandatory Section 10 check passes cleanly on the `bkitevsim/models/` implementation:

1. **Queueing Reductions `C1–C6c` (`30` reps each at `end_time=250,000 ms`, `warmup=25,000 ms`):** All `10/10` test configurations (`C1_EL_MM1_5`, `C1_KT_MM1_5`, `C2_VT_MM2_6`, `C3_VT_ErlangB`, `C4_VT_MM4`, `C5_VT_MMinf`, `C5_KT_MMinf`, `C6a_EL_OpenNet`, `C6b_VT_OpenNet`, `C6c_KT_OpenNet`) pass `conservation_ok = True` on all 300 runs, and **100% of analytical closed-form expectations lie inside the empirical 95% Student's-$t$ confidence intervals**. Representative cases:
   - `C1_KT_MM1_5`: $P_{\text{rej}} = 0.08944 \in [0.08801, 0.09086]$ (exp. `0.08882`), $X = 0.07292 \in [0.07279, 0.07306]$ (exp. `0.07289`), $E[r] = 25.641 \in [25.500, 25.782]$ (exp. `25.631`).
   - `C4_VT_MM4`: $E[n] = 5.5815 \in [5.5292, 5.6338]$ (exp. `5.5857`), $E[r] = 17.437 \in [17.284, 17.589]$ (exp. `17.455`), $U = 0.8005 \in [0.7990, 0.8020]$ (exp. `0.8000`).
   - `C6b_VT_OpenNet` / `C6c_KT_OpenNet` (exp. $U=0.75, E[n]=16.5283, E[r]=55.0943, E[n_{q,\text{core}}]=1.5283, E[n_{\text{io}}]=12.0$): `C6b` gives $U=0.7497$, $E[n]=16.5020$, $E[r]=55.0245$; `C6c` gives $U=0.7497$, $E[n]=16.5165$, $E[r]=55.0587$ — all inside 95% CIs. *(Note: `C6a`/`C6b` used $K=1000$ and `C6c` used $K=5000$, matching `tests/test_verification_design.py`; at $\rho \le 0.80$, $P(n \ge 1000) < 10^{-95}$, so $P_{\text{rej}} = 0$ identically as in `docs/review_feedback.md` §5.1.)*
2. **Table 30 Overload Saturation Ceilings (`c=4, T=32, K=200, lambda=1.0 req/ms, seed=2026`):** All `9/9` cases match analytical ceilings within `< 1.05%` relative error (threshold `< 2%`):
   - `EL` ($E[d] \in \{10, 40, 190\}\text{ ms}$): $X = 0.1007, 0.1002, 0.0990\text{ req/ms}$ (exp. `0.1000`, max err `1.04%`), $U = 1.0000$.
   - `VT` ($E[d] \in \{10, 40, 190\}\text{ ms}$): $X = 0.3999, 0.4031, 0.4010\text{ req/ms}$ (exp. `0.4000`, max err `0.78%`), $U = 1.0000$.
   - `KT` ($E[d] \in \{10, 40\}\text{ ms}$): $X = 0.4001, 0.4006\text{ req/ms}$, $U = 1.0000, 0.9991$. Crucially, at **$E[d] = 190\text{ ms}$**, `KT` achieves **$X = 0.158486\text{ req/ms}$** (exp. `0.16`, err `0.95%`) and **$U = 0.397031$** (exp. `0.40`, err `0.74%`), confirming thread-hold behavior under I/O wait.
3. **Table 11 Deterministic Hand-Traces (`s1=s2=2, d=5, K=3`, arrivals `0, 1, 2.5, 3 ms`):** Exact match to analytical hand-traces (`3` completed, request 4 `REJECT`): `EL` ($E[r] = 9.833333$, $E[w_{\text{core}}] = 0.833333$, $E[w_{\text{thread}}] = 0.0$), `VT` ($9.0$, $0.0$, $0.0$), `KT` ($11.166667$, $0.0$, $2.166667$).
4. **Conservation, Little's Law, Equivalences & Dispatcher Parity:**
   - **Conservation:** `100%` (`conservation_ok = True`) across all `2,405` simulation runs, plus exact per-request identity $r = w_{\text{thread}} + w_{\text{core}} + s_1 + d + s_2$ (`max_identity_err < 1e-11` in invariant-checked runs).
   - **Little's Law 3-Case Verification (`400k/40k`):** `EL` (`0.999975`), `VT` (`1.000046`), `KT` (`1.000046`), and across all `48` G14 groups the mean Little's Law ratio spans `[0.999463, 1.000088]`.
   - **Mechanism Equivalences (CRN):** `EL` vs. `VT(c=1)` max diff = `0.0`; `KT(T >= K)` vs. `VT` max diff = `0.0`.
   - **2-Dispatcher Parity:** `sequential` vs. `distributed_sequential` max absolute diff = `0.0` across `EL`, `KT`, and `VT`.
5. **Slide `pe5` p. 4 Open Jackson Network (`scenarios/queuing_network_async.py`, `15` reps at $\lambda = 4.0\text{ job/s}$):** `15/15` replications preserve exact job flow conservation (`flow_conserved = True`), and every metric's 95% CI covers its exact Jackson value: $\rho_{\text{IO}} = 0.1993 \pm 0.0012$ (`0.20`), $\rho_{\text{CPU}} = 0.7982 \pm 0.0049$ (`0.80`), $\rho_{\text{Printer}} = 0.2996 \pm 0.0018$ (`0.30`), $\rho_{\text{Disk}} = 0.5988 \pm 0.0036$ (`0.60`), $E[N] = 6.0808 \pm 0.1614$ (`6.1786`), $E[R] = 1.5235 \pm 0.0373\text{ s}$ (`1.5446 s`), and $X = 3.9916 \pm 0.0152\text{ job/s}$ (`4.0`).

---

## 6. Empirical Results: G14 Factorial Grid (`48` Configs $\times$ `30` Replications)

### 6.1 Throughput, Rejection Rate, Latency, and Queue Diagnostics

![G14 Throughput and Rejection Probability](figures/fig1_g14_throughput_rejection.svg)

![G14 Mean and 95th Percentile Response Time](figures/fig2_g14_latency_io.svg)

![G14 Utilization and Queue Occupancies](figures/fig3_g14_queues_utilization.svg)

Table 1 below extracts key regimes from the full 48-group dataset (`report/data/g14_summary.csv`), reporting sample mean $\pm$ 95% Student's-$t$ CI half-width ($n = 30$, $\text{df} = 29$).

| $f_{\text{IO}}$ ($E[d]$) | $\rho_1$ ($\lambda$) | Mech | $X$ (`req/ms`) | $E[r]$ (`ms`) | $r_{95}$ (`ms`) | $P_{\text{rej}}$ | $U$ | $E[n_{q,\text{core}}]$ | $E[n_{q,\text{thread}}]$ |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `0.2` (`2.5 ms`) | `0.5` (`0.05`) | **EL** | $0.04995 \pm 0.00011$ | $22.40 \pm 0.09$ | $56.16 \pm 0.33$ | $0.0000$ | $0.4989$ | $0.49$ | $0.00$ |
| `0.2` (`2.5 ms`) | `0.5` (`0.05`) | **KT / VT** | $0.04995 \pm 0.00011$ | $12.50 \pm 0.02$ | $26.80 \pm 0.04$ | $0.0000$ | $0.1247$ | $0.00$ | $0.00$ |
| `0.2` (`2.5 ms`) | `0.9` (`0.09`) | **EL** | $0.08997 \pm 0.00014$ | $102.33 \pm 2.41$ | $297.34 \pm 10.77$ | $0.0000$ | $0.8993$ | $8.08$ | $0.00$ |
| `0.2` (`2.5 ms`) | `0.9` (`0.09`) | **KT / VT** | $0.08997 \pm 0.00014$ | $12.55 \pm 0.01$ | $26.88 \pm 0.03$ | $0.0000$ | $0.2248$ | $0.00$ | $0.00$ |
| `0.5` (`10 ms`) | `0.9` (`0.09`) | **EL** | $0.08997 \pm 0.00014$ | $109.85 \pm 2.37$ | $305.21 \pm 10.62$ | $0.0000$ | $0.8993$ | $8.08$ | $0.00$ |
| `0.5` (`10 ms`) | `0.9` (`0.09`) | **KT / VT** | $0.08997 \pm 0.00014$ | $20.06 \pm 0.01$ | $43.49 \pm 0.07$ | $0.0000$ | $0.2248$ | $0.00$ | $0.00$ |
| `0.5` (`10 ms`) | `1.5` (`0.15`) | **EL** | $0.10004 \pm 0.00010$ | $9976.46 \pm 10.02$ | $10347.72 \pm 14.41$ | $0.3328$ | $1.0000$ | $995.84$ | $0.00$ |
| `0.5` (`10 ms`) | `1.5` (`0.15`) | **KT / VT** | $0.14994 \pm 0.00018$ | $20.30 \pm 0.01$ | $43.82 \pm 0.05$ | $0.0000$ | $0.3748$ | $0.04$ | $0.00$ |
| `0.9` (`90 ms`) | `3.0` (`0.30`) | **EL** | $0.10002 \pm 0.00011$ | $9996.93 \pm 9.59$ | $10396.33 \pm 12.76$ | $0.6666$ | $1.0000$ | $989.46$ | $0.00$ |
| `0.9` (`90 ms`) | `3.0` (`0.30`) | **KT / VT** | $0.29999 \pm 0.00026$ | $105.12 \pm 0.08$ | $285.21 \pm 0.27$ | $0.0000$ | $0.7499$ | $1.53$ | $0.00$ |
| `0.99` (`990 ms`) | `1.5` (`0.15`) | **EL** | $0.09997 \pm 0.00010$ | $9982.15 \pm 9.86$ | $11985.86 \pm 8.45$ | $0.3333$ | $1.0000$ | $897.98$ | $0.00$ |
| `0.99` (`990 ms`) | `1.5` (`0.15`) | **KT / VT** | $0.14994 \pm 0.00018$ | $1001.06 \pm 0.97$ | $2977.76 \pm 5.05$ | $0.0000$ | $0.3748$ | $0.04$ | $0.00$ |
| **`0.99` (`990 ms`)** | **`3.0` (`0.30`)** | **EL** | $0.09998 \pm 0.00010$ | $9996.87 \pm 10.12$ | $11996.99 \pm 11.32$ | $0.6667$ | $1.0000$ | $899.44$ | $0.00$ |
| **`0.99` (`990 ms`)** | **`3.0` (`0.30`)** | **KT** | **$0.19970 \pm 0.00015$** | **$4997.91 \pm 3.81$** | **$6981.82 \pm 6.58$** | **$0.3343$** | **$0.4994$** | **$0.16$** | **$798.06$** |
| **`0.99` (`990 ms`)** | **`3.0` (`0.30`)** | **VT** | **$0.30000 \pm 0.00026$** | **$1005.40 \pm 0.75$** | **$2980.27 \pm 3.48$** | **$0.0000$** | **$0.7500$** | **$1.52$** | **$0.00$** |

### 6.2 Pairwise Welch's $t$-Test Synthesis & Overload Behavior

- **KT vs. VT (`16` cells):** In `14/16` cells ($f_{\text{IO}} \le 0.9$, or $f_{\text{IO}} = 0.99$ with $\rho_1 \le 0.9$), `KT` never reaches $T = 200$ threads ($E[n_{q,\text{thread}}] = 0$), so `KT` and `VT` produce **exact CRN parity** ($p = 1.000$ across $X$, $E[r]$, $r_{95}$, $P_{\text{rej}}$, $U$). In `(f_IO=0.99, rho_1=1.5)` (offered concurrency $150$), `9/30` seeds experience brief excursions above $T = 200$ ($E[n_{q,\text{thread}}] = 0.00017$, $E[r] = 1001.0571$ vs. $1001.0560\text{ ms}$, Welch $p = 0.9986$) while $X$, $r_{95}$, $P_{\text{rej}}$, and $U$ stay identical ($p = 1.000$), leaving `KT` and `VT` statistically indistinguishable across `15/16` cells ($p \ge 0.9986$). In cell `(f_IO=0.99, rho_1=3.0)`, **VT outperforms KT** by $\Delta X = +0.10030\text{ req/ms}$ ($p = 2.42 \times 10^{-94}$), $\Delta r_{95} = -4001.55\text{ ms}$ ($p = 2.13 \times 10^{-99}$), and $\Delta P_{\text{rej}} = -0.3343$ ($p = 5.27 \times 10^{-66}$).
- **EL vs. KT/VT (`16` cells):** At $\rho_1 = 0.5$ and $0.9$, $X$ differences are null ($p \ge 0.97$), while $r_{95}$ is significantly higher on EL across `7/8` sub-saturation cells (e.g., $+270.46\text{ ms}$ at $f_{\text{IO}}=0.2, \rho_1=0.9$, $p = 4.94 \times 10^{-30}$; at $f_{\text{IO}}=0.99, \rho_1=0.5$, the $+10.63\text{ ms}$ difference is masked by $2.98\text{ s}$ exponential I/O tail variance, $p = 0.0875$). For $\rho_1 \ge 1.5$, EL trails both KT and VT on $X$, $r_{95}$, and $P_{\text{rej}}$ with $p < 10^{-62}$.
- **Why Overloaded $E[r] \approx K/X$:** When EL saturates ($X = 0.1\text{ req/ms}$) or KT saturates on threads ($X = 0.2\text{ req/ms}$), the $K = 1000$ buffer fills completely ($E[n] \approx 997.8\text{–}999.5$). By Little's Law, $E[r] = E[n]/X \approx 1000 / 0.1 = 10,000\text{ ms}$ for EL and $1000 / 0.2 = 5,000\text{ ms}$ for KT. This latency floor is an **artifact of buffer size $K$**, not CPU execution speed, and must always be interpreted alongside $P_{\text{rej}}$.

### 6.3 Table 22 $T$-Sensitivity Sweep (`KT, f_IO=0.99, rho_1=3.0`)

![Table 22 Thread-Pool Cap Sensitivity](figures/fig4_t_sensitivity_table22.svg)

To quantify how sensitive KT is to thread-pool sizing $T$ under I/O-heavy overload ($E[s_1]+E[d]+E[s_2] = 1000\text{ ms}$, $\lambda = 0.30\text{ req/ms}$, $K = 1000$, $n=30$), we swept $T \in \{50, 100, 200\}$:

| $T$ | Analytical $X_{\max} = \frac{T}{1000}$ | Measured $X$ (`req/ms`) | $E[r]$ (`ms`) | $r_{95}$ (`ms`) | $P_{\text{rej}}$ | $U$ | $E[n_{q,\text{thread}}]$ | $E[w_{\text{thread}}]$ (`ms`) |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `50` | `0.0500` | $0.049930 \pm 0.000091$ | $20024.99 \pm 35.32$ | $22178.85 \pm 40.52$ | $0.83356 \pm 0.00036$ | $0.12487 \pm 0.00029$ | $949.80$ | $19023.55$ |
| `100` | `0.1000` | $0.099883 \pm 0.000132$ | $10006.46 \pm 13.12$ | $12027.45 \pm 16.78$ | $0.66705 \pm 0.00052$ | $0.24967 \pm 0.00041$ | $899.50$ | $9005.25$ |
| `200` | `0.2000` | $0.199696 \pm 0.000151$ | $4997.91 \pm 3.81$ | $6981.82 \pm 6.58$ | $0.33432 \pm 0.00076$ | $0.49944 \pm 0.00054$ | $798.06$ | $3996.40$ |

Every halving of $T$ **halves maximum throughput** (`0.1997` $\to$ `0.0999` $\to$ `0.0499 req/ms`), **halves CPU utilization** (`49.94%` $\to$ `24.97%` $\to$ `12.49%`), and **doubles response time** (`4,998` $\to$ `10,006` $\to$ `20,025 ms`), matching the analytical ceiling $T / (E[s_1] + E[d] + E[s_2])$ within `< 0.14%`.

---

## 7. Empirical Validation (`V1–V5`, Section 11 & Table 34)

Following `docs/design/main.pdf` §11.4–11.6, we evaluated directional agreement against **Kaeten & Lignitz (2026)** [9] (`V1–V4`: network benchmark with $E[s_1]=E[s_2]=0.015\text{ ms}$, $E[d]=10.0\text{ ms}$, $f_{\text{IO}} \approx 0.9970$, `end_time = 3,000 ms`, `warmup = 1,200 ms`, $n=10$; `V5`: mixed CPU+I/O at $f_{\text{IO}}=0.5, \rho_1=3.0$, `200,000/20,000 ms`, $n=10$). Because real systems run fixed $10\text{ ms}$ sleeps in `V1–V4`, we also ran deterministic I/O (`io_dist="deterministic"`) sensitivity checks on `V1` and `V4`.

![Section 11 Validation V1 to V5](figures/fig5_validation_v1_v5.svg)

| Scenario | Model Output (`n=10`, 95% t-CI) | Table 34 Verdict | Explanation / Modeling Assumption |
| :--- | :--- | :--- | :--- |
| **V1. Low load, I/O-heavy** ($\lambda=9.0$, $K=T=10^5$) | All 3 give $X = 8.9601\text{ req/ms}$ ($\pm 0.0384$ EL, $\pm 0.0382$ KT/VT); Exp $E[r] = 10.037\text{–}10.048\text{ ms}$ ($r_{95} \approx 30.05\text{ ms}$); Det $E[r] = 10.030\text{–}10.041\text{ ms}$ ($r_{95} = 10.07\text{–}10.10\text{ ms}$). | **Match** | All three sustain $\lambda$ with $E[r] \approx E[s_1]+E[d]+E[s_2] = 10.03\text{ ms}$; deterministic $d$ tightens $r_{95}$ close to $10.07\text{ ms}$, matching Kaeten & Lignitz's median $10.4\text{–}11.3\text{ ms}$. |
| **V2. EL hits ceiling first** ($\lambda \in [10, 100]$, $K=T=10^5$) | EL peaks at $X = 33.285 \pm 0.043\text{ req/ms}$ ($\lambda = 33.3333$, $U = 0.9989$, $E[n_{q,\text{core}}] = 347.28$), then drops to $26.641$ ($\lambda=60$) and $24.296$ ($\lambda=100$) during the 3,000 ms window while `KT`/`VT` scale linearly to $X = 99.979\text{ req/ms}$. | **Directional Match** | EL has lowest ceiling and hits $U = 1.0000$ with $E[n_{q,\text{core}}] = 99,485$. At $\lambda = 60, 100$ with $K=10^5$, the 3,000 ms horizon captures the **transient phase-1 FIFO crowding** ($60\%$ new phase-1 arrivals vs. $40\%$ phase-2 completions competing in `core_queue`, yielding $0.4 \times 66.67 \approx 26.67\text{ req/ms}$ while $K$ fills). |
| **V3. KT below VT under $T$ cap** ($T=1000$, $\lambda \in [30, 130]$) | At $\lambda = 130$: KT caps at $X = 99.541 \pm 0.147\text{ req/ms}$ ($E[n_{q,\text{thread}}] = 63,525.77$, $U = 0.7473$), while VT reaches $129.893 \pm 0.235\text{ req/ms}$ ($U = 0.9744$). | **Directional Match (Weak Evidence)** | Matches direction when `thread_queue` activates ($T = 1000$). Per §11.5, this is weak validation evidence because the real benchmark gave each connection a thread and degraded KT via OS scheduling/cache-miss overhead (excluded by G11). |
| **V4. Load ramp `50%..110%`** ($K = 2500$, per-mech $X_{\max}$) | Exp $r_{95}$: `50%` ($30.10 / 29.96\text{ ms}$) $\to$ `80%` ($30.14 / 30.01\text{ ms}$) $\to$ `100%` ($41.07 / 34.13\text{ ms}$) $\to$ `110%` ($94.70 / 38.64\text{ ms}$). Det $r_{95}$: `50%` ($10.14 / 10.08$) $\to$ `100%` ($26.46 / 16.72$). At `110%`, $X$ caps at $33.321$ (`EL`) and $133.242$ (`KT/VT`) with $P_{\text{rej}} = 9.12\%$ (`EL`) and $9.04\%$ (`KT/VT`). | **Partial Match (Expected)** | Confirms $r_{95}$ surge near/above $100\%$ and $P_{\text{rej}} > 0$ at $110\%$. Two expected G11/shared-$K$ mismatches documented in §11.5: (i) the DES does not replicate real-world *throughput degradation* at $110\%$ (`KT` 101.8$\to$94.3k, `Node.js` 32.5$\to$29.1k) because G11 omits thread-switching/accept overheads; (ii) shared $K=2500$ gives $\sim 9\%$ drops on all 3, whereas real Node.js drops connections while Java buffers them. |
| **V5. Mixed CPU + I/O** ($f_{\text{IO}}=0.5, \rho_1=3.0, T=1000$) | `EL`: $X = 0.1000$, $U = 1.0000$, $P_{\text{rej}} = 0.6667$; `KT` & `VT`: $X = 0.2999 \pm 0.0008\text{ req/ms}$, $E[r] = 25.149\text{ ms}$, $U = 0.7499$, $P_{\text{rej}} = 0.0000$. | **Expected G11 Divergence** | EL is core-limited ($1$ core vs. $4$), leaving $75\%$ of 4-core capacity unused. KT ties VT because $T = 1000$ is unexhausted and G11 omits OS thread-management/cache-miss overhead that slows real platform threads relative to virtual threads in [9]. |

### External Benchmark Provenance Note (M. Choubey 2025 [13] & Kaeten & Lignitz 2026 [9])

Per `docs/review_feedback.md` §6 and `docs/design/main.pdf` §11.2, Phase 1 validation relies primarily on Kaeten & Lignitz (2026) [9] and references M. Choubey (*"Node.js vs Go vs SpringBoot: Performance comparison for I/O bound app"*, HackerNoon, 2025-09-19 [13]) strictly as a secondary sanity check—not as a simulation scenario. In Choubey's PostgreSQL URL-shortener benchmark (`100` concurrent connections), a 4-process `Node.js` cluster (`Express`) achieved `~25.1k req/s` (`E[r] = 3.98 ms`) versus `~11.3k req/s` (`E[r] = 8.81 ms`) on `Spring Boot` virtual threads—which both satisfy Little's Law ($100 / 3.98\text{ ms} \approx 25.1\text{k}$ and $100 / 8.81\text{ ms} \approx 11.35\text{k}$). As documented in §11.2, framework weight (`Spring Boot` vs. `Express`) and multi-process clustering (`4` loops vs. `1`) can dominate raw concurrency mechanism differences; hence Section 11 evaluates **directional ordering**, not absolute product throughput.

---

## 8. Engineering & Capacity Planning Recommendations

1. **Avoid Event Loop (`EL`) Once CPU Demand Exceeds One Core ($\rho_1 \ge 0.9$):** Single-core `EL` loses sub-millisecond responsiveness well before full saturation ($r_{95} \approx 297\text{–}445\text{ ms}$ at $\rho_1 = 0.9$ for $f_{\text{IO}} \le 0.9$) and drops $33.3\%$ to $66.7\%$ of traffic once $\rho_1 \ge 1.5$. Multi-process clustering (scaling $c$ loops) or switching to $c$-core `KT`/`VT` is mandatory whenever $\lambda(E[s_1]+E[s_2]) \ge 0.9$.
2. **Size Kernel Thread Pools (`KT`) via Little's Law, or Migrate to Virtual Threads (`VT`):** Under `KT`, CPU utilization is upper-bounded by $\min(1, \frac{T}{c} \cdot \frac{E[s_1]+E[s_2]}{E[s_1]+E[d]+E[s_2]})$. At $f_{\text{IO}} = 0.99$ ($E[d] = 990\text{ ms}$), Tomcat's default `T = 200` wastes `50%` of a 4-core CPU ($U = 0.4994$) and forces `33.4%` rejections at $\lambda = 0.30\text{ req/ms}$. Either provision $T > \lambda_{\text{peak}}(E[s_1]+E[d]+E[s_2])$ (subject to OS RAM limits, G20) or adopt unpinned `VT` (Java 24+ JEP 491), which sustains full 4-core capacity with zero thread-pool tuning.
3. **Never Evaluate Saturation Latency Without $P_{\text{rej}}$:** Under `K=1000` overload, bounded-buffer queueing caps $E[r] \approx K / X$ (`~10,000 ms` for `EL`, `~5,000 ms` for `KT`). Capacity dashboards must always pair $r_{95}$ with $X$ and $P_{\text{rej}}$ so admission drops are never mistaken for bounded service latency.
