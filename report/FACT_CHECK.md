# BkitEvsim Report Fact-Check & Adversarial Audit (`FACT_CHECK.md`)

**Target Audited:** [`report/REPORT.md`](REPORT.md), [`report/data/raw_runs.csv`](data/raw_runs.csv), [`report/data/summary.csv`](data/summary.csv), [`report/data/summary.json`](data/summary.json), [`report/figures/*.svg`](figures/fig1_io_gateway.svg), runtime models (`bkitevsim/runtimes/`), and scenario drivers (`scenarios/`, `benchmarks/`).  
**Automated Verifier:** [`benchmarks/fact_check_report.py`](../benchmarks/fact_check_report.py) (`python -m benchmarks.fact_check_report`)

---

## 1. Overall Verdict

**No fabricated benchmark tables, synthetic datasets, or invented statistical tests were found.** Independent recomputation from all `660` raw replications in `raw_runs.csv` matches `summary.csv`, `summary.json`, and all `5` SVG charts to machine precision (`atol=1e-9, rtol=1e-9`), and every single one of the `453` reported numeric values across the `5` scenario tables and `20` analytical validation cells matches `round(actual, decimals)` to the exact digit.

However, the pre-fix audit surfaced **one concrete quantitative prose error** (`littles_law_ratio` upper bound reported as `1.011` instead of `1.007` for zero-drop unsaturated Scenarios 1–3 or `1.036` including Scenario 4 drops), **two important metric-definition / modeling caveats** (Scenario 3 `Util (ρ)` asymmetry between Bun and Java Loom; Scenario 5 `mean_hops` finite-horizon survivorship bias), **minor prose/timing clarifications**, and **one external citation provenance gap** (`docs/old_research.txt`). All discrepancies in `report/REPORT.md` have been corrected and verified.

---

## 2. Pre-Fix Itemized Findings

Pre-fix execution of `python -m benchmarks.fact_check_report` (against the unedited `report/REPORT.md`) produced **3,662 passed / 1 failed** (exit code `1`):

```text
=== BkitEvsim Fact-Check Verification Summary (Pre-Fix) ===
  [PASS] 1_RECOMPUTATION       : 3040 passed, 0 failed
  [PASS] 2_PARAMS_CONFIGS      : 48 passed, 0 failed
  [FAIL] 3_ANALYTICAL_LITTLES  : 22 passed, 1 failed
  [PASS] 4_SCENARIO_TABLES     : 453 passed, 0 failed
  [PASS] 5_WELCH_AND_PROSE     : 19 passed, 0 failed
  [PASS] 6_SVG_FIGURES         : 80 passed, 0 failed

Total checks: 3663 | Passed: 3662 | Failed: 1
Itemized Failures:
  - [3_ANALYTICAL_LITTLES] Little's Law #1 S1-4 hi: reported=1.011 vs actual=1.03601 (|diff|=0.0250118 > tol=0.0015)
```

### Category A — Verified Exact (Pre-Fix & Post-Fix)

1. **Raw-to-Summary Recomputation (`3,040 / 3,040` checks)**:
   - `raw_runs.csv` contains `660` rows (`0` NaNs) across `66` `(scenario, factor_name, factor_value, runtime)` groups $\times$ `10` CRN seeds (`1000..1009`).
   - Recomputing `mean`, `std` (`ddof=1`), and 95% Student's-$t$ CI half-width (`scipy.stats.t.ppf(0.975, df=9) * std / sqrt(10)`) for all `21` aggregated metrics matches `summary.csv` and `summary.json["scenarios"]` within `1e-9`.
   - Recomputing all `60` pairwise Welch's $t$-tests (`scipy.stats.ttest_ind(..., equal_var=False)`) from `raw_runs.csv` matches `summary.json["welch_ttests"]` within `1e-9`.
2. **Calibrated Parameters & Scenario Workloads (`48 / 48` checks)**:
   - Every parameter in Section 2's baseline table matches `nodejs_default_config()`, `bun_default_config()`, and `java_loom_default_config()` in `bkitevsim/runtimes/models.py` (`num_cores=4`, pool/thread/carrier=`4`, dispatch `0.035`/`0.012`/`0.008` ms, ctx-switch `0.015`/`0.045`/`0.005` ms, CPU speed `1.00`/`0.82`/`0.90`, base RAM `45.0`/`28.0`/`75.0` MiB, per-task `24.0`/`16.0`/`4.0` KiB, stack `512.0`/`1024.0`/`1024.0` KiB).
   - All Scenario 1–5 workload configurations (`cpu_before`, `io_wait`, `cpu_after`, `sim_time`, `warmup`, MMPP rates/sojourn, Figure 1 stage service rates $\mu_4=500, \mu_2=200, \mu_3=400$, routing `25%`/`75%`, `30%` feedback, theoretical visit factor `1.9048`) match `scenarios/async_benchmarks.py`, `scenarios/queuing_network_async.py`, and `benchmarks/run_experiments.py`.
3. **Analytical Validation Table (`21 / 21` table checks)**:
   - All `5` baseline rows (`M/M/1` $W$ and $L$, `M/M/4` Erlang-C Bun and Java Loom $W_q$, `M/M/1/5` $P_K$) match `summary.json["analytical_validation"]` with zero rounding drift.
4. **All 5 Scenario Tables (`453 / 453` checks)**:
   - Every `mean ± ci95`, utilization, drop rate, and peak memory cell across Scenarios 1–5 matches `summary.csv` with **0** `round(actual, decimals)` discrepancies.
5. **Welch $t$/$p$ & Metadata Claims (`19 / 19` checks)**:
   - Total runs (`660`), seeds (`10`), analytical validation runs (`40`), wall time (`95.99s` vs `95.991s`), Scenario 5 network runs (`120`, `flow_conserved_all = True`), and all cited Welch $t$-statistics and $p$-values match `summary.json`.
6. **SVG Figure XML & Data Consistency (`80 / 80` checks)**:
   - All `5` SVGs (`fig1_io_gateway.svg` .. `fig5_queuing_network.svg`) parse cleanly as valid XML, contain non-empty geometric primitives and `Node.js` / `Bun` / `Java Loom` legends, display matching x-axis ticks and encompassing y-axis bounds, and all `18` bar labels in `fig4_bursty_saturation.svg` match `summary.csv`.

---

### Category B — Discrepancies / Possible Hallucination Signs Found Pre-Fix

1. **Little's Law Upper Bound (`report/REPORT.md` Section 4, pre-fix line 138)**:
   - **Pre-fix claim**: `littles_law_ratio` $\in [1.003, 1.011]$ across all unsaturated steady-state runs in Scenarios 1–4.
   - **Verified ground truth from `summary.csv`**:
     - Zero-drop unsaturated Scenarios 1–3 (`utilization_mean < 0.99` and `drop_rate_pct_mean == 0.0`): `[1.002503, 1.007235]` $\to$ **`[1.003, 1.007]`**.
     - Unsaturated Scenarios 1–4 including Scenario 4 MMPP drops: `[1.002503, 1.036012]` $\to$ **`[1.003, 1.036]`** (e.g., Scenario 4 `K=256` Node.js is `1.0175`, `K=512` Java Loom is `1.0169`, and `K=512` Node.js is `1.0360`).
     - *(Likely cause: `1.011` corresponds only to Scenario 4 `K=256` Java Loom `1.010904`, mistakenly cited as the upper bound for all Scenarios 1–4.)*
   - **Resolution**: Corrected Section 4 to state both `[1.003, 1.007]` (zero-drop unsaturated Scenarios 1–3) and `[1.003, 1.036]` (including Scenario 4 finite-buffer MMPP drops).

2. **Test-Suite Timing Variance & Sandbox Scope (`report/REPORT.md` Section 4, pre-fix line 123)**:
   - **Pre-fix claim**: `30/30 tests passed in 22.23s`.
   - **Audit observation**: Re-running `python -m pytest tests/ --ignore=tests/test_coroutine_asyncio.py -v` during this audit passed **`30/30` in `23.67s`** (benign host wall-clock variance of `+1.44s`). Attempting to run `tests/test_coroutine_asyncio.py` inside the restricted Windows sandbox hung on `asyncio.run()` loopback `socketpair` creation as documented in `AGENTS.md` Section 7, so those `6/6` tests remain verified from prior native execution rather than re-executed inside the sandbox.
   - **Resolution**: Updated line 123 to record both `22.23s` (initial run) and `23.67s` (post-audit re-run).

3. **Prose Precision Clarifications in Scenario 5 (`report/REPORT.md` lines 19 & 254)**:
   - Line 19 previously wrote `At λ=180 rps (3.79 mean hops): Node.js CPU saturates...`, which could imply Node.js itself averaged `3.79` hops at `180` rps (actual: Bun/Loom `3.79`, Node.js `3.35`). Clarified in line 19.
   - Line 254 previously wrote `before λ = 180 rps (λ_CPU ≈ 343 rps)`, which could be misread as Node.js's saturation threshold rather than the *offered* CPU visit rate at `λ = 180` (`180 × 1.9048 = 342.9` visits/s vs. Node.js single-thread capacity `~280` visits/s or `λ_ext ≈ 147.1` rps). Clarified in line 254.

---

### Category C — Metric-Definition & Modeling Caveats

1. **Scenario 3 `Util (ρ)` Cross-Runtime Asymmetry (`bkitevsim/runtimes/bun.py` vs. `java_loom.py` vs. `nodejs.py`)**:
   - `NodeJSRuntimeLP` (`nodejs.py:277`) sets `busy_servers = 1 if self._loop_busy else 0`, reporting **JS event-loop CPU utilization** (`0.265` across all $p \in [0, 0.50]$), while blocking syscalls are offloaded separately to `libuv`.
   - `BunRuntimeLP` (`bun.py:273`) sets `busy_servers = min(self.num_servers, self._cpu_busy_workers)`, reporting **physical CPU-core execution utilization** (`0.052` across all $p \in [0, 0.50]$) even when kernel worker threads (`_busy_workers`) are retained blocked on syscalls and cause `p99` to jump to `179.44 ms` at $p=0.50$.
   - `JavaLoomRuntimeLP` (`java_loom.py:94`) sets `busy_servers = self._busy_carriers`, reporting **carrier-thread occupancy** (both CPU execution and pinned I/O waits), rising to `0.500` at $p=0.30$ and `0.804` at $p=0.50$.
   - **Impact**: Direct numerical comparison of Bun's `0.052` against Java Loom's `0.804` in Scenario 3 mixes CPU-core execution time with worker/carrier-slot occupancy. Added explicit caveat to `report/REPORT.md` Section 5 Scenario 3.

2. **Scenario 5 `mean_hops` Counting Semantics & Survivorship Bias (`scenarios/queuing_network_async.py`)**:
   - `MM1StageLP._forward` (`queuing_network_async.py:214`) and `DiskFeedbackLP._forward` (`queuing_network_async.py:322`) each increment `req.metadata["hops"]` by `1` (`IODeviceLP` + `PrinterLP`/`DiskLP`), while the CPU runtime LP does not increment `hops`. Thus each feedback cycle contributes `2` hops (`2 × 1.9048 ≈ 3.81` theoretical mean hops).
   - `NetworkSinkLP` records `hops` only for requests that complete before `end_time = 15.0` s. Under Node.js CPU saturation (`λ = 180, 240` rps), multi-loop requests disproportionately remain `in_flight` at `t = 15.0` s, creating **finite-horizon survivorship bias** that lowers completed `mean_hops` to `3.35` (at `180` rps) and `2.80` (at `240` rps). Added explicit explanation to `report/REPORT.md` Section 5 Scenario 5.

---

### Category D — External Citation Provenance (`docs/old_research.txt`)

- [`docs/old_research.txt`](../docs/old_research.txt) contains only a single URL (`https://hackernoon.com/myth-vs-reality-real-world-runtime-performance-of-nodejs-deno-and-bun`) with no archived HTML or extracted article text in the repository.
- Consequently, Section 3's six-point methodological critique reflects secondary web summaries and the CO3007 evaluation framing established in [`AGENTS.md`](../AGENTS.md) Section 6 rather than direct local verification against raw HTML scraped into this workspace. A transparent provenance note has been added to `report/REPORT.md` Section 3.

---

## 3. Post-Fix Verification

After applying all corrections to [`report/REPORT.md`](REPORT.md) and [`report/README.md`](README.md), re-running `python -m benchmarks.fact_check_report` passed **all 3,665 automated checks with zero discrepancies** (exit code `0`):

```text
=== BkitEvsim Fact-Check Verification Summary (Post-Fix) ===
  [PASS] 1_RECOMPUTATION       : 3040 passed, 0 failed
  [PASS] 2_PARAMS_CONFIGS      : 48 passed, 0 failed
  [PASS] 3_ANALYTICAL_LITTLES  : 25 passed, 0 failed
  [PASS] 4_SCENARIO_TABLES     : 453 passed, 0 failed
  [PASS] 5_WELCH_AND_PROSE     : 19 passed, 0 failed
  [PASS] 6_SVG_FIGURES         : 80 passed, 0 failed

Total checks: 3665 | Passed: 3665 | Failed: 0

ALL FACT-CHECK VERIFICATIONS PASSED WITH ZERO DISCREPANCIES.
```
