# AGENTS.md — BkitEvsim Project Rules, Architecture & Evaluation Guide

**Course**: CO3007 — System Performance Evaluation (VNU-HCM)  
**Framework**: `BkitEvsim` (`bkitevsim/`)  
**Target**: Discrete-Event Simulation (DES) & Performance Evaluation of **Node.js**, **Bun**, and **Java Loom**

---

## 1. Project Mission & Scope

Per `PROMPT.md`, `docs/docs.pdf`, and Professor Nguyen Phuong Duy's HK261 forum clarifications (`docs/thread.html`), this project uses the Python-based **BkitEvsim** DES framework to **model, simulate, and evaluate three asynchronous runtime architectures**:

1. **Node.js** — Event-loop architecture: single-threaded JS execution loop + microtask/macrotask queues + `libuv` thread pool for blocking/async I/O.
2. **Bun** — Multi-kernel-thread + low-overhead native I/O architecture (Zig runtime + JavaScriptCore / JSC).
3. **Java Loom** — Multi-virtual-thread (`M:N`) architecture: lightweight virtual threads scheduled onto `ForkJoinPool` carrier threads, including carrier-thread pinning under synchronized/native calls.

> **Critical Distinction**: Distinguish the **real target runtimes** (Node.js, Bun, Java Loom architectural behaviors under study) from the **Python DES simulator** (`bkitevsim`) modeling them via `SequentialEventDispatcher`, `DistributedEventDispatcher`, or `BkSysCoEventLoop`. Queuing network models (e.g., `docs/docs.pdf` Figure 1: `Source -> I/O-Device (mu4) -> CPU (mu1) -> Printer (mu2) / Disk (mu3) -> Sink` with feedback loops, and Reference Design: Arrival Event, Server with `sys_op`/`process_op`, Processing Event) serve as background building blocks and **analytical validation baselines**, not the sole deliverable.

---

## 2. Verified Codebase Architecture

The framework maps to the 4-layer DES architecture in `docs/docs.pdf` (Figure 3: Configuration & Setup, Application Layer, Core Dispatcher + Priority Queue/`LadderQueue`, Infrastructure Services; Figures 4 & 5: Event loop):

- **Core (`bkitevsim/core/`)**:
  - `__init__.py` — Exports core primitives (`Event`, `BkSysLogicalProcess`, `BkSysLogicalProcessState`, `Simulation`, `SimulationOptions`, `BkSysCoLPStatus`, `PriorityQueue`, `BkSysCoEventLoop`, `BkSysCoLogicalProcess`, `BkSysFuture`, `FIRST_COMPLETED`, `FIRST_EXCEPTION`, `ALL_COMPLETED`, `TIMEOUT_ERROR`).
  - `event.py` — `Event` dataclass (ordered by `timestamp`, `sender_id`, `receiver_id`, `event_type`, `payload`, `event_id`) and `create_event(...)`. Validates non-negative `timestamp` and LP IDs.
  - `logical_process.py` — `BkSysLogicalProcess` (abstract `initialize()`, `handle_event(event)`, `send_event(event)`, `elapse_virt_time(delta)`, `set_local_virt_time(...)`, `finalize()`) and `BkSysLogicalProcessState`.
  - `logical_coProcess.py` — Coroutine DES layer: `BkSysCoLogicalProcess`, `BkSysCoEventLoop`, `BkSysCoLPStatus` (`READY`, `WAITING_EVENT`, `WAITING_TIME`, `SUSPENDED`, `TERMINATED`), `BkSysFuture`.
  - `simulation.py` — `Simulation` and `SimulationOptions` (`end_time`, `dispatcher`, `bucket_width`, `model_params`). Auto-selects `BkSysCoEventLoop` when any LP is a `BkSysCoLogicalProcess`; otherwise selects `SequentialEventDispatcher` (`"sequential"`) or `DistributedEventDispatcher` (`"distributed_sequential"`).
- **Dispatchers (`bkitevsim/dispatchers/`)**:
  - `sequential_eventdispatcher.py` — `SequentialEventDispatcher` (central `LadderQueue`) and `DistributedEventDispatcher` (per-LP partitioned `LadderQueue` selecting global minimum timestamp).
- **Queues (`bkitevsim/queues/`)**:
  - `ladder_queue.py` — `LadderQueue` (`push`, `pop`, `peek`, `peek_timestamp`, `pop_events_after`).
  - `priority_queue.py` — `PriorityQueue` wrapper delegating `Event` objects to `LadderQueue` and non-`Event` items to `heapq`.
- **Samples & Scenarios**:
  - `apps/synchronous_sequential_app.py` — Synchronous `BkSysLogicalProcess` + `SequentialEventDispatcher` (no `asyncio`).
  - `apps/distributed_sequential_app.py` — Coroutine `BkSysCoLogicalProcess` + `BkSysCoEventLoop`.
  - `scenarios/coroutine_network_sim.py` — Push-based Socket/App coroutine simulation.

### Approved Framework Bug Fixes
- Professor explicitly approved fixing bugs in `bkitevsim` (`docs/thread.html`, Posts 12–13), specifically the **`LadderQueue._get_bucket_index` modulo wraparound causality bug** (`int(timestamp / self.bucket_width) % self.num_buckets` wraps future timestamps above `num_buckets * bucket_width` into lower bucket indices, causing out-of-order pops and causality violations). Any framework fix must be verified with unit/regression tests.

---

## 3. Core DES Invariants (Mandatory)

Every model, dispatcher, and experiment MUST uphold these invariants:

1. **Monotonic Causality**:
   - Events must be dispatched in strict non-decreasing `timestamp` order.
   - An LP must never schedule an event with `timestamp < current_time` (or `< local_virt_time`). `Event.__post_init__` enforces `timestamp >= 0`, and `elapse_virt_time(delta)` enforces `delta >= 0`.
2. **Virtual Time vs. Wall-Clock Time Separation**:
   - All simulated system metrics (response time, queueing wait, service time, throughput, utilization) MUST use **simulation virtual time** (`event.timestamp`, `local_virt_time`, `current_time`).
   - Python host **wall-clock time** (`time.perf_counter()` stored in `stats["wall_time"]`) measures simulator execution cost only and MUST NOT be mixed into simulated latency/throughput metrics.
   - Note: `BkSysCoLogicalProcess.wait_for(..., timeout=...)` passes `timeout` to `asyncio.wait_for` (wall-clock seconds); use `wait_until(...)` / `advance_time(...)` for virtual-time delays.
3. **Deterministic Seeding**:
   - Use explicit, per-replication `numpy.random.default_rng(seed)` generators (never unseeded global `random` or `np.random`). Record all seeds so runs are 100% reproducible and support Common Random Numbers (CRN) across the 3 architectures.
4. **Steady-State Warmup Trimming**:
   - Discard initial transient (warmup) observations before computing steady-state statistics (mean, p95/p99 tail latency, throughput, utilization).
   - Run multiple independent replications and report sample means alongside confidence intervals (e.g., 95% CI).

---

## 4. 10-Step Evaluation Methodology (`docs/docs.pdf`)

All performance studies in `report/REPORT.md` follow the CO3007 10-step process:

1. **Define system goals** — Compare concurrency/I-O scalability, tail latency, and saturation behavior across Node.js, Bun, and Java Loom under controlled DES workloads.
2. **Identify services and outcomes** — Request arrival -> admission/queueing -> CPU/JS/bytecode execution -> async/blocking I/O -> completion or drop/timeout/pinning degradation.
3. **Select metrics** — Throughput (req/virt-s), mean & tail latency (`p50`, `p95`, `p99`), queueing wait time, resource utilization (`CPU`, `libuv` pool, carrier threads), drop/timeout rate, HoL blocking & pinning overhead.
4. **List parameters** — System parameters (core count, `libuv` pool size, JSC/Zig worker threads, Loom `ForkJoinPool` parallelism, queue capacities, context-switch & pinning overheads) and workload parameters (arrival rate `λ`, service distributions, CPU-vs-I/O mix, blocking ratio).
5. **Identify study factors** — Vary key factors systematically (offered load `ρ`, concurrency level, I/O-bound vs. mixed CPU+I/O vs. blocking/pinning fraction, thread-pool/carrier count).
6. **Choose evaluation technique** — Discrete-Event Simulation via `BkitEvsim`, cross-checked against analytical queueing theory baselines.
7. **Select workload** — Representative synthetic + realistic request traces (Poisson/bursty arrivals, heterogeneous CPU/I-O stages, blocking/synchronized edge cases)—never single-endpoint "Hello World" only.
8. **Design experiments** — Full/fractional factorial designs with fixed CRN seeds, warmup trimming, and sufficient replications for tight confidence intervals.
9. **Analyze data** — Statistical comparison (95% CIs, paired differences / ANOVA / hypothesis tests, saturation knees, tail-latency divergence).
10. **Present results** — Clear tables, charts, and architectural trade-off analysis in `report/REPORT.md`.

---

## 5. Verification vs. Validation

- **Verification ("Are we building the system right?")**:
  - Unit & integration tests for `LadderQueue` (including wraparound > `num_buckets * bucket_width`), `PriorityQueue`, `SequentialEventDispatcher`, `DistributedEventDispatcher`, and `BkSysCoEventLoop`.
  - Event-trace assertions: monotonic timestamps, conservation of jobs (arrivals = completed + in-system + dropped), zero negative virtual-time deltas, state consistency.
- **Validation ("Are we building the right system?")**:
  - Analytical queueing baselines: verify simulator outputs converge to closed-form expectations (e.g., M/M/1, M/M/c, M/M/1/K, Jackson network / `docs/docs.pdf` Figure 1 feedback network) within statistical CIs.
  - Behavioral sanity & sensitivity checks: verify Node.js `libuv` saturation & event-loop HoL blocking, Bun low-overhead native I/O scaling, and Java Loom carrier-thread pinning degradation match documented runtime mechanics.

---

## 6. Critique Points for `docs/old_research.txt`

Reference URL: `https://hackernoon.com/myth-vs-reality-real-world-runtime-performance-of-nodejs-deno-and-bun`  
Use this article strictly as a **counter-example of flawed methodology** to contrast against our BkitEvsim study:

1. **Unrealistic "Hello World" HTTP workload** — Trivial echo endpoints fail to exercise async I/O orchestration, backpressure, or mixed CPU/I/O contention.
2. **Missing tail-latency percentiles** — Relying on averages or raw req/sec hides `p95`/`p99` tail spikes caused by queueing and blocking.
3. **Lack of statistical rigor** — No warmup isolation, no independent replication counts, no confidence intervals, and no hypothesis testing.
4. **Ignores queueing & concurrency mechanics** — Overlooks Head-of-Line (HoL) blocking on single-threaded event loops and `libuv` worker-pool saturation.
5. **Omits Java Loom** — Evaluates JS runtimes only (Node.js, Deno, Bun) without comparing `M:N` virtual-thread architectures.
6. **Conflates JIT micro-speed with architecture** — Attributes throughput differences solely to engine speed rather than scheduling, thread-pool, and I/O models.

---

## 7. Environment & Compatibility Rules

- **Windows Python Invocation**: Use `python` (Python 3.14.2). Do **NOT** use `python3`, which resolves to a broken Windows Store alias.
- **`asyncio` Sandbox Constraint**:
  - Pure-Python `SequentialEventDispatcher` and `DistributedEventDispatcher` (e.g., `apps.synchronous_sequential_app`) require no sockets and run in any environment, including restricted Windows sandboxes.
  - `BkSysCoEventLoop` uses `asyncio.run(...)`, which creates a local loopback `socketpair` on Windows and fails with permission errors inside restricted sandboxes. Run `BkSysCoEventLoop` workloads (`apps.distributed_sequential_app`, `scenarios.coroutine_network_sim`) on **native Windows** (outside restricted sandbox) or **Ubuntu 24.04 LTS**.
- **`Makefile` Portability**:
  - `Makefile` defines `PYTHON ?= python`, `samples`, `scenario-coroutine`, `app-distributed`, `app-synchronous`, `run-apps`, and `clean`.
  - Several targets use POSIX commands (`timeout`, `rm -rf`, `find`). On Windows PowerShell without MSYS2/Git Bash, invoke modules directly via `python -m <module>` or run `make` on Ubuntu 24.04 LTS. (Note: `Makefile` line 20 has a minor `@cho` typo in `help`.)

---

## 8. 8-Agent Team Charter & Workflow

| Agent | Core Responsibility |
| :--- | :--- |
| **Orchestrator Agent** | Coordinates overall project, manages `CHECKLIST.md`, assigns tasks, enforces approval gates and milestones. |
| **Documentation Agent** | Synthesizes `docs/docs.pdf`, `docs/thread.html`, `docs/old_research.txt`, and codebase into `AGENTS.md` and keeps docs accurate. |
| **Performance Evaluation Agent** | Designs the 10-step evaluation plan, metrics, workloads, analytical baselines, statistical analysis, and authors `report/REPORT.md`. |
| **E2E Testing Agent** | Builds and runs verification & validation test suites (`LadderQueue`, dispatchers, causality, analytical baselines, E2E scenarios). |
| **Coder Orchestration Agent** | Governs code quality, shared interfaces, DES invariants, framework bug fixes, and supervises the 3 runtime worker agents. |
| **Nodejs Worker Agent** | Models, implements, and tests the **Node.js** DES architecture (event loop, micro/macrotasks, `libuv` pool) under Coder Orchestration. |
| **Bun Worker Agent** | Models, implements, and tests the **Bun** DES architecture (multi-kernel-thread + native Zig/JSC I/O) under Coder Orchestration. |
| **Java Loom Worker Agent** | Models, implements, and tests the **Java Loom** DES architecture (`M:N` virtual threads, `ForkJoinPool` carriers, pinning) under Coder Orchestration. |

**Handoff Workflow**:
1. Documentation & Orchestrator establish `AGENTS.md` and `CHECKLIST.md`; await user approval before execution phase.
2. Coder Orchestration + E2E Testing fix verified framework defects (e.g., `LadderQueue` wraparound) and establish shared DES model contracts.
3. Node.js, Bun, and Java Loom Workers implement runtime models cleanly adhering to DES invariants.
4. E2E Testing + Performance Evaluation run V&V suites, factorial experiments, and statistical analysis, then compile `report/REPORT.md` and final walkthrough.

---

## 9. Git & Commit Rules

- **Single Branch**: Work exclusively on `main`.
- **Commit Format**: Commit at each completed milestone using `[TOPIC] - [DESCRIPTION]` (e.g., `[DOCS] - Clarify the documentation for the BkitEvsim framework.`).
- **No Push**: **NEVER** run `git push`. The user handles pushing to the remote repository.
