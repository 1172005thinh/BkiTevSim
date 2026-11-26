# BkitEvsim Performance Evaluation Report: Node.js, Bun, and Java Loom

**Course:** CO3007 — System Performance Evaluation (HCMUT / VNU-HCM)  
**Framework:** `BkitEvsim` Discrete-Event Simulation (Python `3.14.2`, `numpy 2.4.5`, `scipy 1.17.1`, `pandas 3.0.3`)  
**Dataset:** `660` factorial replications (`10` Common Random Numbers seeds `[1000..1009]` $\times$ `3` runtimes $\times$ `22` operating points) + `40` analytical validation runs, executed in `95.99s` wall time.

---

## 1. Executive Summary & Workload Winner Matrix

Using the **BkitEvsim** discrete-event simulator, we evaluated **Node.js** (single JS event loop + `libuv` pool), **Bun** (multi-kernel-thread Zig + JavaScriptCore + native async I/O), and **Java Loom** ($M:N$ virtual threads on `ForkJoinPool` carriers) across five controlled workloads and closed-form queueing baselines.

| Scenario | Primary Stress Mechanism | Winner (Perf / Tail) | Key Quantitative Evidence (`n=10`, 95% t-CI) |
| :--- | :--- | :--- | :--- |
| **1. I/O-Bound Gateway** (`io_bound_gateway`) | High concurrency ($\lambda \in [200, 3500]$ rps), 25 ms non-blocking I/O | **Bun / Java Loom** (tie on tput/p99; Bun lowest RAM) | Parity up to $2000$ rps ($p = 0.217$). At $3500$ rps, Node.js saturates at $2541.5 \pm 8.0$ rps (`p99 = 2049.22 ± 23.68 ms`, `217.17 MiB`); Bun & Loom sustain **$3497.5 \pm 12.0$ rps** (`p99 = 115.73` / `115.76 ms`, $p = 1.5 \times 10^{-17}$). |
| **2. Mixed CPU + Async I/O** (`mixed_cpu_io`) | Interleaved compute ($4.0$ ms/req) exposing HoL blocking | **Bun** (lowest $\rho$ & latency; Loom close 2nd) | Node.js saturates past $200$ rps: at $300$ rps, Node.js drops to $229.0 \pm 2.8$ rps (`p99 = 1935.48 ms`) while Bun (`71.80 ms`, $\rho = 0.252$) and Loom (`72.26 ms`, $\rho = 0.276$) sustain **$301.6 \pm 3.8$ rps** ($p = 1.8 \times 10^{-11}$). |
| **3. Blocking & Carrier Pinning** (`blocking_and_pinning`) | Blocking syscalls (`libuv` / worker retention) & `synchronized` pinning ($p \in [0, 0.5]$ at $300$ rps) | **Node.js** (isolated `libuv` pool protects loop at $p=0.50$) | At $p=0.50$, Node.js keeps `p99 = 110.03 ± 7.25 ms` (loop $\rho=0.265$), whereas shared 4-worker/carrier pools suffer contention: Bun `p99 = 179.44 ± 34.85 ms`, Loom `p99 = 164.60 ± 36.79 ms` (carrier $\rho=0.804$). |
| **4. Bursty Saturation** (`bursty_saturation`) | 2-state MMPP ($350$ rps base, $5\times$ bursts), finite buffer $K \in \{128, 256, 512\}$ | **Bun** (lowest drop rate & peak memory) | At $K=256$: Bun drops **$4.26 \pm 2.18\%$** (`35.92 MiB`), Loom drops $5.49 \pm 1.80\%$ (`80.00 MiB`, $+0.50$ MiB vs $K=128$), Node.js drops $14.50 \pm 5.83\%$ (`53.00 MiB`, Welch $p = 0.00317$ vs Bun). |
| **5. Figure 1 Queuing Network** (`queuing_network_async`) | Multi-stage feedback network (`IO` $\to$ `CPU` $\to$ `Printer`/`Disk`) | **Bun** (Loom statistically tied on throughput/sojourn) | At $\lambda=180$ rps ($3.79$ mean hops on Bun/Loom; $3.35$ on saturated Node.js): Node.js CPU saturates ($\rho=1.000$), capping throughput at $137.2$ rps (`sojourn p99 = 5546.82 ms`). Bun & Loom deliver **$179.4 \pm 3.0$ rps** (`157.69` / `161.01 ms`, $p = 4.7 \times 10^{-10}$). |

---

## 2. Simulation Architecture & Calibrated Parameters

BkitEvsim separates the **target asynchronous runtime models** (`bkitevsim/runtimes/`) from the **discrete-event engine** (`bkitevsim/core/`, `bkitevsim/dispatchers/`, `bkitevsim/queues/`). Every runtime model operates strictly in **simulation virtual time**, enforces monotonic causality, uses isolated per-seed `numpy.random.default_rng(seed)` streams for Common Random Numbers (CRN), and clips telemetry strictly to `[warmup_time, end_time]`.

### System Data & Control Flow

```mermaid
flowchart LR
    WG["WorkloadGeneratorLP / NetworkSourceLP (CRN Seed)"] -->|REQUEST_ARRIVAL| SIM["Simulation (SequentialEventDispatcher / BkSysCoEventLoop)"]
    SIM -->|Push / Pop Min Timestamp| LQ["LadderQueue (Monotonic Bucket Index)"]
    LQ -->|Dispatch Event| RT["Runtime LP (NodeJS / Bun / JavaLoom)"]
    RT -->|CPU_PRE / IO / BLOCKING / CPU_POST| LQ
    RT -->|STAGE_EXIT| NET["Router / Printer / Disk / Sink LPs"]
    RT -->|Time-Weighted Integrals & Samples| MC["MetricsCollector (Warmup-Clipped)"]
```

### Runtime Class Hierarchy

```mermaid
classDiagram
    class BkSysLogicalProcess {
        +int lp_id
        +float local_virt_time
        +initialize()
        +handle_event(event)
        +send_event(event)
        +finalize()
    }
    class AsyncRuntimeLP {
        +RuntimeConfig config
        +MetricsCollector metrics
        +int next_lp_id
        +_check_admission(now, in_system)
        +_emit_completion(now, req)
        +get_statistics()
    }
    class NodeJSRuntimeLP {
        +Deque _macrotask_queue
        +Deque _microtask_queue
        +Deque _libuv_queue
        +int libuv_pool_size
    }
    class BunRuntimeLP {
        +Deque _ready_queue
        +int num_workers
        +int num_cores
    }
    class JavaLoomRuntimeLP {
        +Deque _vthread_ready_queue
        +int num_carriers
        +int _pinned_carriers
    }
    class AsyncRuntimeCoAdapter {
        +BkSysLogicalProcess wrapped_lp
        +coroutine_run()
    }
    BkSysLogicalProcess <|-- AsyncRuntimeLP
    AsyncRuntimeLP <|-- NodeJSRuntimeLP
    AsyncRuntimeLP <|-- BunRuntimeLP
    AsyncRuntimeLP <|-- JavaLoomRuntimeLP
    AsyncRuntimeLP --> AsyncRuntimeCoAdapter : wrapped by
```

### Calibrated Baseline Runtime Parameters (`bkitevsim/runtimes/models.py`)

| Parameter | Node.js (`nodejs_default_config`) | Bun (`bun_default_config`) | Java Loom (`java_loom_default_config`) |
| :--- | :---: | :---: | :---: |
| Logical CPU Cores (`num_cores`) | `4` | `4` | `4` |
| Scheduler / Concurrency Model | `1` JS Event Loop + `libuv_pool_size = 4` | `num_kernel_threads = 4` OS Workers | `num_carriers = 4` `ForkJoinPool` Carriers |
| Dispatch Overhead (`dispatch_overhead_ms`) | `0.035` ms | `0.012` ms | `0.008` ms (mount/unmount) |
| Context-Switch Overhead (`ctx_switch_overhead_ms`) | `0.015` ms (`libuv` offload) | `0.045` ms (OS thread / blocking switch) | `0.005` ms |
| CPU Speed Factor (`cpu_speed_factor`) | `1.00` | `0.82` (Zig + JSC profile) | `0.90` (JVM JIT profile) |
| Base Resident Memory (`base_memory_mb`) | `45.0` MiB | `28.0` MiB | `75.0` MiB |
| Per-Task / Continuation Memory (`per_task_memory_kb`) | `24.0` KiB | `16.0` KiB | `4.0` KiB (heap stack frame) |
| Per-Thread OS Stack (`per_thread_stack_kb`) | `512.0` KiB (`libuv` threads) | `1024.0` KiB (active kernel threads) | `1024.0` KiB (carrier OS threads) |

---

## 3. Methodological Critique of Reference Article (`docs/old_research.txt`)

The HackerNoon reference article (*"Myth vs. Reality: Real-World Runtime Performance of Node.js, Deno, and Bun"*) exemplifies six common benchmarking anti-patterns that our CO3007 BkitEvsim methodology explicitly eliminates. *(Provenance note: [`docs/old_research.txt`](../docs/old_research.txt) stores only the reference URL; the six critique points below reflect secondary summaries and the project methodology framing in `AGENTS.md` rather than a local raw HTML snapshot of the article.)*

| # | Flaw in `docs/old_research.txt` | BkitEvsim Resolution |
| :-: | :--- | :--- |
| **1** | **Trivial "Hello World" HTTP echo workload** fails to exercise async I/O orchestration, backpressure, or CPU/I-O interleaving. | Five multi-phase workloads (`io_bound_gateway`, `mixed_cpu_io`, `blocking_and_pinning`, `bursty_saturation`, and Figure 1 multi-stage network) modeling pre-CPU, I/O wait, blocking/pinning, and post-CPU stages. |
| **2** | **Reports only mean req/s**, hiding tail latency spikes (`p95`, `p99`) caused by queueing and event-loop stalls. | Full latency quantile tracking (`response_mean_ms`, `p50`, `p95`, `p99`, `max`, `event_loop_lag_p99_ms`) per replication. |
| **3** | **Zero statistical rigor**: no warmup isolation, no independent replications, no confidence intervals, and no hypothesis testing. | Warmup clipping (`warmup_time`), $n=10$ CRN replications (`seed = 1000..1009`), 95% Student's-$t$ confidence intervals, and pairwise Welch's $t$-tests. |
| **4** | **Ignores queueing & concurrency mechanics** such as single-loop Head-of-Line (HoL) blocking and `libuv` pool saturation. | Explicit modeling of `_macrotask_queue`, prioritized `_microtask_queue`, `libuv` FIFO offloading, OS core oversubscription penalties, and finite buffer admission control ($K$). |
| **5** | **Omits non-JS virtual-thread runtimes (Java Loom)**, limiting comparisons to JS engines only. | Direct head-to-head architectural evaluation of JVM $M:N$ virtual threads (`JavaLoomRuntimeLP`) including `synchronized` carrier-thread pinning. |
| **6** | **Conflates JIT micro-benchmark speed with runtime architecture**, attributing throughput gaps solely to V8 vs. JSC. | Isolates `cpu_speed_factor` alongside scheduling topology (`1` loop vs. `c` workers vs. `M:N` carriers), proving that single-loop HoL saturation dominates at $\lambda \ge 250$ rps regardless of JIT speed. |

---

## 4. Verification & Validation Summary

### Core Simulator Defect Fixes & Verification (`36/36` Automated Tests)

1. **`LadderQueue._get_bucket_index` Wraparound Causality Fix (`bkitevsim/queues/ladder_queue.py`)**: Replaced modulo indexing `int(timestamp / self.bucket_width) % self.num_buckets` with monotonic bucket indexing `math.floor(timestamp / self.bucket_width)`, eliminating future-event timestamp wraparound into earlier buckets. Verified via `test_wraparound_causality_regression` and 500-op randomized `heapq` parity (`test_random_stress_parity_against_heapq`).
2. **Coroutine Engine Fixes (`bkitevsim/core/logical_coProcess.py`)**: Fixed `TIMEOUT_ERROR` handling, inverted `alive_lps` tracking, `create_future` loop binding, `context_switches` accounting, and `_pending_events` buffering inside `wait_for`, plus `arrivals_processed` in `scenarios/coroutine_network_sim.py`.
3. **Test Suite Verification**:
   - **Non-asyncio core, analytical, & E2E suite**: `30/30` tests passed (`22.23s` during initial benchmark generation; `23.67s` on post-audit re-run inside the sandbox via `python -m pytest tests/ --ignore=tests/test_coroutine_asyncio.py -v`).
   - **Coroutine / `asyncio` suite (`tests/test_coroutine_asyncio.py`)**: `6/6` tests verified outside the loopback-restricted sandbox (`AsyncRuntimeCoAdapter` parity with `SequentialEventDispatcher`, `TIMEOUT_ERROR`, `_pending_events`, and `coroutine_network_sim`), giving **`36/36` passing tests**.

### Analytical Queuing Theory Validation (`summary.json`)

When dispatch/context-switch overheads are zeroed and `cpu_speed_factor = 1.0`, the runtime DES models converge cleanly to closed-form analytical expectations (theoretical values fall inside the 95% Student's-$t$ CI in every case, with $< 0.85\%$ relative error):

| Baseline Model | Runtime | Metric | Theoretical | Simulated Mean ± 95% CI | Rel. Error |
| :--- | :--- | :--- | :---: | :---: | :---: |
| **$M/M/1$** ($\lambda=80, \mu=100, \rho=0.80$) | Node.js | Mean Response $W$ (ms) | `50.000` | `49.769 ± 2.154` | `0.46%` |
| **$M/M/1$** ($\lambda=80, \mu=100, \rho=0.80$) | Node.js | Mean In-System $L$ | `4.000` | `3.979 ± 0.179` | `0.53%` |
| **$M/M/4$ Erlang-C** ($\lambda=300, \mu=100, \rho=0.75$) | Bun | Mean Queue Wait $W_q$ (ms) | `5.094` | `5.109 ± 0.223` | `0.28%` |
| **$M/M/4$ Erlang-C** ($\lambda=300, \mu=100, \rho=0.75$) | Java Loom | Mean Queue Wait $W_q$ (ms) | `5.094` | `5.109 ± 0.223` | `0.28%` |
| **$M/M/1/5$** ($\lambda=90, \mu=100, K=5$) | Node.js | Blocking / Drop Prob. $P_K$ (%) | `12.602` | `12.496 ± 0.272` | `0.84%` |

Little's Law ($L = \lambda_{\text{eff}} W$) holds closely across steady-state runs: `littles_law_ratio` $\in [1.003, 1.007]$ across all unsaturated zero-drop runs in Scenarios 1–3, and `littles_law_ratio` $\in [1.003, 1.036]$ when finite-buffer MMPP burst runs with admission drops in Scenario 4 ($K \in \{128, 256, 512\}$) are included (reaching `1.036` at `K=512` on Node.js due to finite-window transient burst backlog).

---

## 5. Experimental Results Across All 5 Scenarios

### Scenario 1: High-Concurrency I/O-Bound Gateway (`io_bound_gateway`)

Workload: Poisson arrivals $\lambda \in [200, 3500]$ rps, `cpu_before = 0.2 ms`, `io_wait = 25.0 ms` (non-blocking), `cpu_after = 0.1 ms`, `sim_time = 9.0 s`, `warmup = 1.5 s`.

![Scenario 1: I/O-Bound Gateway](figures/fig1_io_gateway.svg)

| $\lambda$ (rps) | Runtime | Throughput (rps) | Mean (ms) | p99 (ms) | Util ($\rho$) | Peak Mem (MiB) |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: |
| `200` | Node.js | `201.2 ± 2.8` | `25.64 ± 0.40` | `116.35 ± 3.60` | `0.075 ± 0.001` | `47.34 ± 0.03` |
| `200` | Bun | `201.2 ± 2.8` | `25.51 ± 0.40` | `116.25 ± 3.60` | `0.014 ± 0.000` | `31.16 ± 0.02` |
| `200` | Java Loom | `201.2 ± 2.8` | `25.52 ± 0.40` | `116.26 ± 3.60` | `0.015 ± 0.000` | `79.06 ± 0.00` |
| `2000` | Node.js | `2000.5 ± 9.4` | `26.13 ± 0.22` | `116.78 ± 1.40` | `0.741 ± 0.004` | `48.93 ± 0.07` |
| `2000` | Bun | `2000.6 ± 9.4` | `25.21 ± 0.23` | `115.62 ± 1.49` | `0.135 ± 0.001` | `33.18 ± 0.03` |
| `2000` | Java Loom | `2000.6 ± 9.4` | `25.23 ± 0.23` | `115.64 ± 1.49` | `0.143 ± 0.001` | `79.30 ± 0.01` |
| `3500` | Node.js | `2541.5 ± 8.0` | `1275.47 ± 20.50` | `2049.22 ± 23.68` | `1.000 ± 0.000` | `217.17 ± 1.98` |
| `3500` | Bun | `3497.5 ± 12.0` | `25.22 ± 0.10` | `115.73 ± 1.65` | `0.236 ± 0.001` | `33.91 ± 0.06` |
| `3500` | Java Loom | `3497.5 ± 12.0` | `25.24 ± 0.10` | `115.76 ± 1.64` | `0.250 ± 0.001` | `79.48 ± 0.01` |

- **Root Cause & Significance**: Non-blocking `epoll`/`kqueue` and unpinned virtual-thread parking keep all three runtimes indistinguishable in throughput ($p = 0.980$) and `p99` ($p = 0.217$) up to $2000$ rps. However, Node.js's single event loop spends $0.37$ ms per request (`0.2 + 0.1 + 2 × 0.035` ms dispatch), hitting $\rho = 1.000$ around $\sim 2700$ rps. At $3500$ rps, Node.js backlog balloons memory to `217.17 MiB` and `p99` to `2049.22 ms`, whereas Bun and Loom remain under `25%` utilization (Welch $t = -184.28, p = 1.51 \times 10^{-17}$ for `p99`).

---

### Scenario 2: Mixed CPU + Async I/O Pipeline (`mixed_cpu_io`)

Workload: `cpu_before = 2.5 ms`, `io_wait = 15.0 ms`, `cpu_after = 1.5 ms` ($4.0$ ms total CPU/req), $\lambda \in [100, 600]$ rps.

![Scenario 2: Mixed CPU + Async I/O](figures/fig2_mixed_cpu_io.svg)

| $\lambda$ (rps) | Runtime | Throughput (rps) | Mean (ms) | p99 (ms) | Util ($\rho$) |
| :---: | :--- | :---: | :---: | :---: | :---: |
| `100` | Node.js | `99.9 ± 1.5` | `21.97 ± 0.54` | `77.75 ± 1.97` | `0.410 ± 0.008` |
| `100` | Bun | `99.9 ± 1.5` | `18.36 ± 0.40` | `74.25 ± 2.17` | `0.083 ± 0.002` |
| `100` | Java Loom | `99.9 ± 1.5` | `18.67 ± 0.40` | `74.51 ± 2.17` | `0.091 ± 0.002` |
| `200` | Node.js | `201.9 ± 3.4` | `35.66 ± 1.82` | `104.33 ± 6.42` | `0.832 ± 0.016` |
| `300` | Node.js | `229.0 ± 2.8` | `1223.16 ± 89.53` | `1935.48 ± 105.24` | `1.000 ± 0.000` |
| `300` | Bun | `301.6 ± 3.8` | `18.30 ± 0.28` | `71.80 ± 2.40` | `0.252 ± 0.003` |
| `300` | Java Loom | `301.6 ± 3.8` | `18.63 ± 0.28` | `72.26 ± 2.33` | `0.276 ± 0.004` |
| `600` | Node.js | `152.9 ± 2.8` | `4468.29 ± 72.41` | `5937.86 ± 54.70` | `1.000 ± 0.000` |
| `600` | Bun | `600.7 ± 5.2` | `18.52 ± 0.18` | `71.77 ± 1.13` | `0.497 ± 0.005` |
| `600` | Java Loom | `600.7 ± 5.2` | `19.00 ± 0.19` | `72.23 ± 0.99` | `0.544 ± 0.006` |

- **Root Cause & Significance**: Node.js's single JS thread reaches its theoretical HoL saturation limit at $1 / 4.07\text{ ms} \approx 245.7$ rps. Above $250$ rps, prioritized `_microtask_queue` draining plus unbounded `_macrotask_queue` growth degrades goodput to `152.9 rps` and pushes `p99` to `5937.86 ms` at $\lambda = 600$. At $\lambda=300$, Bun vs. Node.js `p99` yields Welch $t = -40.05, p = 1.84 \times 10^{-11}$, while Bun vs. Java Loom shows no significant `p99` difference ($p = 0.756$) though Bun uses lower CPU utilization ($0.252$ vs. $0.276$, $p = 2.03 \times 10^{-9}$).

---

### Scenario 3: Blocking Syscall & Carrier-Pinning Stress (`blocking_and_pinning`)

Workload: $\lambda = 300$ rps, `cpu_before = 0.5 ms`, `io_wait = 20.0 ms`, `cpu_after = 0.3 ms`, varying blocking/pinning probability $p \in [0.0, 0.50]$.

![Scenario 3: Blocking & Pinning Stress](figures/fig3_blocking_pinning.svg)

| Prob. $p$ | Runtime | Mean (ms) | p99 (ms) | Util ($\rho$) | Architectural Mechanism |
| :---: | :--- | :---: | :---: | :---: | :--- |
| `0.00` | Node.js | `21.08 ± 0.37` | `91.84 ± 2.96` | `0.265 ± 0.003` | Single JS loop + non-blocking epoll |
| `0.00` | Bun | `20.60 ± 0.36` | `91.50 ± 2.95` | `0.052 ± 0.001` | 4 OS workers + native async I/O |
| `0.00` | Java Loom | `20.66 ± 0.36` | `91.55 ± 2.96` | `0.056 ± 0.001` | 4 carriers + unpinned virtual threads |
| `0.30` | Node.js | `21.49 ± 0.43` | `92.98 ± 3.18` | `0.265 ± 0.003` | Offloaded to `libuv` (`90` rps $\times 20\text{ ms} = 1.8/4$ workers) |
| `0.30` | Bun | `23.25 ± 1.02` | `99.00 ± 6.63` | `0.052 ± 0.001` | Kernel workers retained for blocking I/O |
| `0.30` | Java Loom | `23.02 ± 0.79` | `96.11 ± 2.11` | `0.500 ± 0.022` | Pinned carriers count as busy (`0.500` vs `0.052`, $p=5.1\times 10^{-12}$) |
| `0.50` | Node.js | `26.48 ± 1.43` | `110.03 ± 7.25` | `0.265 ± 0.003` | Event loop remains decoupled; `libuv` at $75\%$ capacity |
| `0.50` | Bun | `43.62 ± 6.29` | `179.44 ± 34.85` | `0.052 ± 0.001` | Blocking calls starve same 4 worker slots used for CPU |
| `0.50` | Java Loom | `42.57 ± 7.38` | `164.60 ± 36.79` | `0.804 ± 0.027` | $50\%$ pinning holds $3.0/4$ carriers, inflating `p99` by $+80\%$ |

- **Key Architectural Insight**: Contrary to naive assumptions, Node.js's dedicated `libuv` thread pool *shields* the JS event loop at $p=0.50$ ($\lambda_{\text{block}}=150$ rps occupies $3.0/4$ `libuv` workers while the event loop stays at $\rho = 0.265$). In contrast, Bun's 4-worker pool and Loom's 4-carrier pool share the *same* $4$ execution slots for both CPU work and blocking/pinned I/O, causing $1.5$–$1.6\times$ higher `p99` latency at $p=0.50$ unless pool/carrier counts expand.
- **Metric-Definition Caveat (`Util (ρ)`)**: `NodeJSRuntimeLP` reports JS event-loop CPU utilization (`0.265`, independent of `libuv` blocking), `BunRuntimeLP` reports physical CPU-core execution utilization (`_cpu_busy_workers`, staying at `0.052` even while kernel worker threads are retained blocked on syscalls), whereas `JavaLoomRuntimeLP` reports carrier-thread occupancy (`_busy_carriers`, counting both CPU execution and pinned carriers, reaching `0.500` at $p=0.30$ and `0.804` at $p=0.50$). Consequently, Bun's `0.052` reflects unblocked CPU core execution rather than worker-slot occupancy.

---

### Scenario 4: MMPP Bursty Saturation & Memory (`bursty_saturation`)

Workload: 2-state MMPP ($\lambda_{\text{low}} = 350$ rps, $5\times$ burst state $= 1750$ rps, mean sojourn $1.0$ s / $0.25$ s), finite capacity $K \in \{128, 256, 512\}$.

![Scenario 4: MMPP Bursty Saturation](figures/fig4_bursty_saturation.svg)

| Capacity $K$ | Runtime | Throughput (rps) | p99 (ms) | Drop Rate (%) | Peak Mem (MiB) |
| :---: | :--- | :---: | :---: | :---: | :---: |
| `128` | Node.js | `511.1 ± 47.5` | `206.71 ± 6.80` | `20.73 ± 5.65%` | `50.00 ± 0.00` |
| `128` | Bun | `605.5 ± 81.9` | `153.05 ± 8.85` | `7.54 ± 2.87%` | `34.00 ± 0.00` |
| `128` | Java Loom | `588.6 ± 78.6` | `174.78 ± 20.07` | `10.04 ± 2.88%` | `79.50 ± 0.00` |
| `256` | Node.js | `548.6 ± 54.3` | `361.35 ± 9.36` | `14.50 ± 5.83%` | `53.00 ± 0.00` |
| `256` | Bun | `628.3 ± 89.3` | `235.96 ± 24.97` | `4.26 ± 2.18%` | `35.92 ± 0.19` |
| `256` | Java Loom | `619.2 ± 91.3` | `270.84 ± 20.28` | `5.49 ± 1.80%` | `80.00 ± 0.00` |
| `512` | Node.js | `578.0 ± 53.7` | `636.86 ± 55.81` | `8.87 ± 6.03%` | `58.59 ± 0.63` |
| `512` | Bun | `651.5 ± 99.8` | `336.71 ± 79.57` | `1.07 ± 1.00%` | `38.58 ± 1.27` |
| `512` | Java Loom | `643.0 ± 95.9` | `424.31 ± 70.91` | `1.62 ± 1.44%` | `80.80 ± 0.23` |

- **Root Cause & Significance**: During $1750$-rps bursts, Node.js drains its queue more slowly on $1$ core, hitting $K=256$ admission rejections at **$3.4\times$** Bun's rate ($14.50\%$ vs. $4.26\%$, Welch $p = 0.00317$). Meanwhile, memory scaling highlights JVM Loom's tiny per-task footprint: expanding $K$ by $4\times$ ($128 \to 512$) adds only **$+1.30$ MiB** on Java Loom (`79.50` $\to$ `80.80 MiB`) versus **$+8.59$ MiB** on Node.js (`50.00` $\to$ `58.59 MiB`).

---

### Scenario 5: Figure 1 Multi-Stage Queuing Network (`queuing_network_async`)

Topology (`scenarios/queuing_network_async.py`): `SourceLP` $\to$ `IODeviceLP` ($\mu_4=500$) $\to$ `CPU` (runtime under test) $\to$ `RouterLP` ($25\%$ `PrinterLP` $\mu_2=200 \to$ `IODeviceLP`; $75\%$ `DiskLP` $\mu_3=400$ with $30\%$ feedback $\to$ `IODeviceLP`, $70\%$ exit $\to$ `SinkLP`). Theoretical feedback factor $= 1/(1 - 0.475) = 1.9048$ CPU visits/job ($\approx 3.81$ total stage hops).

![Scenario 5: Figure 1 Multi-Stage Queuing Network](figures/fig5_queuing_network.svg)

| $\lambda$ (rps) | Runtime | Throughput (rps) | Sojourn Mean (ms) | Sojourn p99 (ms) | CPU $\rho$ | I/O $\rho$ | Disk $\rho$ |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `60` | Node.js | `59.8 ± 2.2` | `33.39 ± 1.19` | `126.48 ± 4.94` | `0.411` | `0.226` | `0.215` |
| `60` | Bun | `59.8 ± 2.2` | `27.28 ± 0.80` | `106.53 ± 4.64` | `0.083` | `0.226` | `0.215` |
| `60` | Java Loom | `59.8 ± 2.2` | `27.80 ± 0.81` | `106.95 ± 4.18` | `0.105` | `0.226` | `0.215` |
| `120` | Node.js | `119.3 ± 2.4` | `59.96 ± 4.12` | `257.16 ± 31.30` | `0.822` | `0.453` | `0.431` |
| `120` | Bun | `119.6 ± 2.4` | `31.40 ± 0.44` | `118.88 ± 4.14` | `0.167` | `0.453` | `0.431` |
| `120` | Java Loom | `119.6 ± 2.4` | `31.91 ± 0.43` | `119.80 ± 5.21` | `0.210` | `0.453` | `0.431` |
| `180` | Node.js | `137.2 ± 2.0` | `1638.13 ± 137.99` | `5546.82 ± 436.51` | `1.000` | `0.621` | `0.527` |
| `180` | Bun | `179.4 ± 3.0` | `40.50 ± 0.98` | `157.69 ± 8.20` | `0.248` | `0.679` | `0.647` |
| `180` | Java Loom | `179.4 ± 3.0` | `41.04 ± 0.97` | `161.01 ± 6.21` | `0.313` | `0.679` | `0.647` |
| `240` | Node.js | `123.1 ± 1.8` | `3236.95 ± 90.10` | `8786.46 ± 199.40` | `1.000` | `0.740` | `0.527` |
| `240` | Bun | `237.9 ± 2.8` | `80.05 ± 8.21` | `333.35 ± 46.52` | `0.328` | `0.902` | `0.852` |
| `240` | Java Loom | `237.9 ± 2.8` | `80.75 ± 8.26` | `337.45 ± 50.35` | `0.416` | `0.902` | `0.852` |

- **Root Cause & Significance**: All `120` network runs satisfy exact flow conservation (`flow_conserved_all = True`), averaging `3.78`–`3.82` completed hops under non-saturated regimes (2 hops per feedback cycle: `IODeviceLP` + `PrinterLP`/`DiskLP`). Under saturated Node.js at $\lambda = 180$ and $240$ rps, finite-horizon survivorship bias lowers completed `mean_hops` to `3.35` and `2.80`, respectively, because slower multi-loop requests remain in flight at `end_time = 15.0` s. Because every external request visits the CPU stage $\sim 1.905$ times, Node.js hits $\rho_{\text{CPU}} = 1.000$ before $\lambda = 180$ rps (offered CPU visit rate $\lambda_{\text{CPU}} \approx 343$ visits/s, exceeding Node.js's $\sim 280$ visits/s single-thread capacity or $\lambda_{\text{ext}} \approx 147.1$ rps), starving downstream `PrinterLP` and `DiskLP` (`sojourn p99 = 5546.82 ms` at $180$ rps; Welch $p = 4.65 \times 10^{-10}$ vs. Bun). Bun and Loom stay under $42\%$ CPU utilization at $\lambda=240$, allowing the network to push $237.9$ rps up to the true peripheral bottlenecks (`IODeviceLP` at $\rho = 0.902$, `DiskLP` at $\rho = 0.852$).

---

## 6. Architectural Trade-Offs & Tuning Recommendations

1. **Node.js (Event Loop + `libuv`)**:
   - **Strength**: Clean separation between non-blocking JS dispatch and blocking `libuv` workers prevents moderate blocking rates ($p \le 0.50$ at $300$ rps) from stalling the main loop.
   - **Bottleneck & Tuning**: Any CPU-intensive work $> 0.4$ ms/req caps single-core throughput ($\sim 245$ rps in Scenario 2; $\sim 2541$ rps in Scenario 1). Offload CPU tasks via `worker_threads` or horizontal cluster processes; raise `UV_THREADPOOL_SIZE` (default `4`, up to `1024`) only when `libuv` queueing dominates blocking FS/crypto/DNS latency.
2. **Bun (Multi-Kernel-Thread Zig/JSC)**:
   - **Strength**: Lowest baseline RAM (`28.0` MiB), fastest per-task CPU scaling (`0.82`), and superior burst absorption ($4.26\%$ drops at $K=256$).
   - **Bottleneck & Tuning**: Blocking syscalls hold kernel threads directly (Scenario 3 `p99 = 179.44 ms` at $p=0.50$). Size worker pool slightly above `num_cores` only when blocking I/O is unavoidable, balancing against $1$ MiB/thread OS stack cost and OS context-switch overhead (`0.045` ms).
3. **Java Loom ($M:N$ Virtual Threads + `ForkJoinPool`)**:
   - **Strength**: Linear multi-core scalability matching Bun in throughput and `p99` across I/O gateways and multi-stage networks, with minimal incremental memory per concurrent task (`4` KiB/vthread, only $+1.30$ MiB from $K=128 \to 512$).
   - **Bottleneck & Tuning**: Higher JVM baseline RAM (`75.0` MiB) and severe carrier exhaustion under `synchronized` / JNI pinning ($\rho = 0.804$ at $p=0.50$). Replace `synchronized` blocks guarding I/O with `java.util.concurrent.locks.ReentrantLock` (or upgrade to JDK 24+ JEP 491 unpinned object monitors) so virtual threads unmount cleanly.
