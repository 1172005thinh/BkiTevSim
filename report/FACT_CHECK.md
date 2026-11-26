# BkitEvsim Phase 2 Fact-Check & Adversarial Audit (`FACT_CHECK.md`)

**Target Audited:** [`report/REPORT.md`](REPORT.md), [`report/README.md`](README.md), [`report/data/`](data/summary.json) (`g14_raw_runs.csv`, `g14_summary.csv`, `table22_t_sensitivity.csv`, `validation_v1_v5.csv`, `summary.json`), [`report/figures/*.svg`](figures/fig1_g14_throughput_rejection.svg), Phase 2 DES models (`bkitevsim/models/`), Jackson network (`scenarios/queuing_network_async.py`), and experiment runner (`benchmarks/run_phase2_experiments.py`).  
**Automated Verifier:** [`benchmarks/fact_check_report.py`](../benchmarks/fact_check_report.py) (`python -m benchmarks.fact_check_report`)

---

## 1. Overall Verdict & Hallucination Assessment

**Zero fabricated datasets, zero synthetic tables, zero invented constants, and zero stale Phase 1 product-biased claims were found.** Independent programmatic recomputation across all `2,090` exported raw CSV replications (`1,440` G14 + `90` Table 22 + `560` `V1–V5`) and `315` checkpointed Section 10 replications (`300` `C1–C6c` + `15` Jackson `pe5`) matches `g14_summary.csv`, `summary.json`, and all `5` XML-valid SVG figures to machine precision (`atol=1e-9, rtol=1e-9`).

However, the pre-fix adversarial audit of [`report/REPORT.md`](REPORT.md) uncovered **three concrete factual/rounding discrepancies** in prose/table text (`15/16` vs. `14/16` exact CRN parity cells on `KT` vs. `VT`; `2.14e-99` vs. `2.13e-99` Welch $p$-value rounding; and `V1` CI half-width `0.0384` attributed to all 3 mechanisms when `KT`/`VT` is `0.0382`), plus minor modeling/provenance notes (`C6a`/`C6b` $K=1000$ vs. `docs/review_feedback.md` $K=5000$, external benchmark provenance, and `CHANGELOG.md` subsequently updated in Milestone 6 with the Phase 2 register). All discrepancies in `report/REPORT.md` have been corrected and verified to `0` failures.

---

## 2. Pre-Fix Audit Findings (`3,360` Passed / `3` Failed)

Running `python -m benchmarks.fact_check_report` against the unedited `report/REPORT.md` exited with code `1` (`3,363` total checks: `3,360` passed, `3` failed):

```text
=== BkitEvsim Phase 2 Fact-Check Verification Summary (Pre-Fix) ===
  [PASS] 1_DATA_INTEGRITY        : 29 passed, 0 failed
  [PASS] 2_RECOMPUTATION         : 2522 passed, 0 failed
  [PASS] 3_DESIGN_CONFORMANCE    : 49 passed, 0 failed
  [PASS] 4_SECTION10             : 232 passed, 0 failed
  [PASS] 5_SVG_FIGURES           : 77 passed, 0 failed
  [FAIL] 6_REPORT_PROSE          : 411 passed, 3 failed
  [PASS] 7_COPYRIGHT_PROVENANCE  : 40 passed, 0 failed

Total checks: 3363 | Passed: 3360 | Failed: 3

Itemized Failures:
  - [6_REPORT_PROSE] VT vs KT p_r95 mantissa rounding mismatch: reported=2.14e-99 vs actual=2.134961e-99 (expected 2.13e-99)
  - [6_REPORT_PROSE] REPORT.md claims 15/16 exact CRN parity (p=1.000), but actual exact p=1.000 cell count is 14/16 ((0.99, 1.5) has 9/30 seeds briefly exceeding T=200, E_r Welch p=0.9986)
  - [6_REPORT_PROSE] V1 KT/VT X ci: reported=0.0384 vs actual=0.038225641 (|diff|=0.000174359 > tol=0.00015000000000000001)
```

---

## 3. Detailed Classification of Findings

### Category A — Verified Exact (Pre-Fix & Post-Fix)

1. **Data Integrity, Conservation & Per-Request Identity (`29 / 29` checks)**:
   - `g14_raw_runs.csv` (`1,440` rows $\times$ `38` cols), `g14_summary.csv` (`48` rows $\times$ `71` cols), `table22_t_sensitivity.csv` (`90` rows $\times$ `42` cols), `validation_v1_v5.csv` (`560` rows $\times$ `41` cols), and `summary.json` contain **zero NaNs** and **zero non-finite floats**.
   - **100% conservation (`2,090 / 2,090` CSV rows + `315 / 315` Section 10 runs)**: `conservation_ok == True` and exact `total_sent == total_completed + total_rejected + final_in_server` holds on every row; `E_n / (X * E_r)` matches `littles_law_ratio` within `< 1e-12`.
   - Live invariant-checked runs (`check_invariants=True`) across `EL` (light), `KT` (overload), and `VT` (medium) satisfy `max_identity_err < 1e-10` (all `< 1e-11`) for $r = w_{\text{thread}} + w_{\text{core}} + s_1 + d + s_2$.
2. **Independent Statistical Recomputation (`2,522 / 2,522` checks)**:
   - All `48` G14 groups (`n = 30`, $\text{df} = 29$) $\times$ `13` metrics (`mean`, `std` with `ddof=1`, `ci95_hw`, `ci95_lo`, `ci95_hi`) recomputed from `g14_raw_runs.csv` match `g14_summary.csv` and `summary.json["g14_summary"]` within `1e-9`.
   - All `3` Table 22 groups $\times$ `13` metrics and `56` `V1–V5` validation groups (`n = 10`, $\text{df} = 9$) $\times$ `13` metrics match `summary.json` within `1e-9`.
   - All `48` pairwise Welch contrast entries $\times$ `5` metrics (`240` tests) recomputed via `scipy.stats.ttest_ind(..., equal_var=False)` match `summary.json["g14_pairwise_contrasts"]` within `1e-9`.
3. **Section 10 Verification (`232 / 232` checks)**:
   - **`C1–C6c` (`10/10` cases, `300` runs)**: Independent closed-form `M/M/c/K`, Erlang B, `M/M/c`, `M/M/∞`, and open-network expectations match `summary.json` and lie inside empirical 95% Student's-$t$ CIs (`100%` `conservation_ok`).
   - **Table 30 (`9/9` cases)**: All relative errors `< 1.05%` (threshold `< 2%`); `KT` at $E[d] = 190\text{ ms}$ measures $X = 0.158486$ (exp. `0.16`, err `0.95%`) and $U = 0.397031$ (exp. `0.40`, err `0.74%`).
   - **Table 11 (`3/3` traces)**: Exact match (`EL`: $E[r]=9.833333, E[w_{\text{core}}]=0.833333$; `VT`: $9.0, 0.0$; `KT`: $11.166667, E[w_{\text{thread}}]=2.166667$; request 4 `REJECT`).
   - **Little's Law**: All `3` standalone checks lie in `[0.999, 1.001]` (`0.999975`, `1.000046`, `1.000046`), and all `48` G14 group means span `[0.999463, 1.000088]`.
   - **Equivalences & 2-Dispatcher Parity**: `EL == VT(c=1)` diff = `0.0`; `KT(T >= K) == VT` diff = `0.0`; `sequential` vs. `distributed_sequential` diff = `0.0` across `EL`, `KT`, `VT`.
   - **Jackson `pe5` p. 4 (`15/15` reps)**: `all_flow_conserved = True` and all `7` metrics (`rho_io`, `rho_cpu`, `rho_printer`, `rho_disk`, `mean_in_system`, `mean_response_s`, `throughput_rps`) cover theoretical values in 95% CIs.
4. **SVG Figures (`77 / 77` checks)**:
   - All `5` SVGs in `report/figures/` parse cleanly via `xml.etree.ElementTree.parse()`, contain zero `NaN`/`nan`/`undefined`/`None`/`Infinity` strings, include valid axis ticks/legends, and fit data + CI bounds cleanly.
5. **Report Tables (`15` G14 Table 1 rows, `3` Table 22 rows, `V1–V5` metrics, Pilot & Header metadata)**:
   - Every cell in G14 Table 1 and Table 22 matches `g14_summary.csv` and `summary.json` within strict decimal-rounding tolerance, and no forbidden Phase 1 product-biased claims (`"Bun > Loom > Node"`, `"goodput degrades"`, `"cpu_speed_factor"`, `NodeJSRuntimeLP`/`BunRuntimeLP`/`JavaLoomRuntimeLP`) appear in `REPORT.md` or `report/README.md`.

### Category B — Discrepancies Discovered Pre-Fix & Fixed in `report/REPORT.md`

1. **KT vs. VT Exact CRN Parity Count (`report/REPORT.md` §6.2, line 205)**:
   - **Pre-fix claim**: *"In `15/16` cells ($f_{\text{IO}} \le 0.9$ or $\rho_1 \le 1.5$), `KT` never reaches $T = 200$ threads ($E[n_{q,\text{thread}}] = 0$), so `KT` and `VT` produce **exact CRN parity** ($p = 1.000$...)."*
   - **Ground truth**: Exact CRN parity (`E[n_{q,thread}] == 0`, `p = 1.000` across all metrics) holds in **`14/16`** cells. In cell `(f_IO=0.99, rho_1=1.5)` (offered mean concurrency $0.15 \times 1000 = 150$), stochastic arrivals briefly exceed $T = 200$ in `9/30` seeds (`E[n_{q,thread}] = 0.00017`, `E[w_thread] = 0.00116 ms`), producing `E[r] = 1001.0571 ms` (`KT`) vs. `1001.0560 ms` (`VT`, Welch `p = 0.9986`) while `X`, `r_95`, `P_rej`, and `U` remain identical (`p = 1.000`).
   - **Fix applied**: Updated §6.2 to state `14/16` exact CRN parity cells plus the `(f_IO=0.99, rho_1=1.5)` `p = 0.9986` detail (`15/16` statistically indistinguishable at `p >= 0.9986`).
2. **Welch $p$-Value Rounding Drift (`report/REPORT.md` §6.2, line 205)**:
   - **Pre-fix claim**: `p = 2.14 \times 10^{-99}` for $\Delta r_{95}$ at `(f_IO=0.99, rho_1=3.0)`.
   - **Ground truth**: `summary.json` `welch_p = 2.134961442165032e-99`, which rounds to **`2.13 \times 10^{-99}`**.
   - **Fix applied**: Corrected `2.14` $\to$ `2.13`.
3. **Validation `V1` CI Half-Width Attribution (`report/REPORT.md` §7, line 233)**:
   - **Pre-fix claim**: `All 3 give X = 8.9601 ± 0.0384 req/ms`.
   - **Ground truth**: `EL` gives `8.9601 ± 0.0384`, whereas `KT` and `VT` give `8.9601 ± 0.0382` (difference `0.0002`).
   - **Fix applied**: Updated `V1` cell to `8.9601 req/ms (± 0.0384 EL, ± 0.0382 KT/VT)`.

### Category C — Metric-Definition, Modeling & Design Conformance (`G1–G21`)

- **Design Assumptions (`G1–G21`) Verified (`49 / 49` conformance checks)**:
  - `Table 15`: `c=4` (`EL: c=1`), `T=200`, `K=1000` (`G1`, `G12`), `mean_s1=mean_s2=5.0 ms`, exponential distributions (`G6`), FIFO non-preemptive queues with Phase-2 placed at back of `core_queue` (`G3`, `G9`), virtual `ms` / `req/ms` (`G2`).
  - `G4`, `G10`, `G18`: `IOLP` models $M/M/\infty$ network delay with zero queueing, zero `libuv` pool, and zero virtual-thread carrier pinning.
  - `G8`: `ClientLP` spawns `4` independent RNG streams via `np.random.SeedSequence(config.seed).spawn(4)`; verified by source inspection and behavioral invariance of arrival times when `mean_d` changes.
  - `G11`, `G19`, `G20`: Zero invented constants (`cpu_speed_factor`, overheads, memory footprint) in `bkitevsim/models/`, `g14_raw_runs.csv`, `g14_summary.csv`, `table22_t_sensitivity.csv`, or `summary.json`.
  - `G14`, `G17`, `G21`: G14 horizon `800,000 ms` / warmup `80,000 ms` across `30` seeds (`1000..1029`); `LadderQueue` modulo wraparound eliminated via `math.floor`; `w_core` accumulates both Phase-1 and Phase-2 core waits.
- **Minor Modeling/Timing Caveats**:
  - `C6a_EL_OpenNet` and `C6b_VT_OpenNet` used `K = 1000` (matching `tests/test_verification_design.py`) rather than `K = 5000` in `docs/review_feedback.md` §5.1 (clarified in `REPORT.md` §5 item 1; at $\rho \le 0.80$, $P(n \ge 1000) < 10^{-95}$, so $P_{\text{rej}} = 0$ identically).
  - Per-stage wall times (`1306.2s`, `133.6s`, `796.1s`, `101.6s`, `15.3s`) in `REPORT.md` §4.2 reflect runner console telemetry and align consistently with `sum(wall_time)/10 + ~8s` pool overhead per stage and `total_suite_wall_s = 2374.63s` in `summary.json`.

### Category D — External Provenance & Copyright (`LICENSE` §3.9, `40 / 40` checks)

- **Copyright Headers**: All `.py` files under `bkitevsim/` (`core/`, `dispatchers/`, `queues/`, `models/`), `benchmarks/`, and `scenarios/` retain the verbatim header `# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM`. No instructor copyright notice was removed or altered anywhere (`LICENSE` Restrictions §(c)). *(Observation: 3 newly authored unit-test files — `tests/test_core_dispatchers.py`, `tests/test_coroutine_asyncio.py`, `tests/test_ladder_queue.py` — omit a top-of-file header, whereas `tests/test_verification_design.py` and `tests/test_jackson_pe5.py` include it.)*
- **File Provenance (`REPORT.md` §3.2)**: Explicitly separates newly authored team files (`bkitevsim/models/*.py`, `scenarios/queuing_network_async.py`, `benchmarks/run_phase2_experiments.py`, Phase 2 tests) from modified instructor files (`bkitevsim/queues/ladder_queue.py`, `bkitevsim/core/event.py`, `bkitevsim/dispatchers/sequential_eventdispatcher.py`, `bkitevsim/core/logical_coProcess.py`, `scenarios/coroutine_network_sim.py`, `Makefile`). *(Note: repository-root `CHANGELOG.md` was subsequently updated in Milestone 6 with the Phase 2 rework entries and `LICENSE` §3.9 Modified Instructor Files Register.)*
- **External Citations (`Kaeten & Lignitz 2026 [9]`, `M. Choubey 2025 [13]`)**: `REPORT.md` §7 transparently frames `V1–V5` as directional comparison per `docs/design/main.pdf` §11.2–11.6 without extrapolating raw product throughput claims.

---

## 4. Post-Fix Verification (`3,365` Passed / `0` Failed)

After correcting `report/REPORT.md`, re-running `python -m benchmarks.fact_check_report` passed **all `3,365` automated checks with `0` failures** (exit code `0`):

```text
=== BkitEvsim Phase 2 Fact-Check Verification Summary ===
  [PASS] 1_DATA_INTEGRITY        : 29 passed, 0 failed
  [PASS] 2_RECOMPUTATION         : 2522 passed, 0 failed
  [PASS] 3_DESIGN_CONFORMANCE    : 49 passed, 0 failed
  [PASS] 4_SECTION10             : 232 passed, 0 failed
  [PASS] 5_SVG_FIGURES           : 77 passed, 0 failed
  [PASS] 6_REPORT_PROSE          : 416 passed, 0 failed
  [PASS] 7_COPYRIGHT_PROVENANCE  : 40 passed, 0 failed

Total checks: 3365 | Passed: 3365 | Failed: 0

ALL PHASE 2 FACT-CHECK VERIFICATIONS PASSED WITH ZERO DISCREPANCIES.
```
