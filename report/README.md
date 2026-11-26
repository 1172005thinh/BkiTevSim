# BkitEvsim Phase 2 Evaluation Report & Artifacts

This directory contains the reproducible Phase 2 datasets, pure-Python XML-valid SVG figures, and the final CO3007 performance evaluation report comparing **EL** (Event Loop, $c=1$), **KT** (Multi-Kernel-Thread, $c=4, T=200$), and **VT** (Multi-Virtual-Thread, $c=4$) using the 3-LP / 6-event `BkitEvsim` discrete-event simulator (`bkitevsim/models/`).

## Reproducing All Datasets & Figures

Run the checkpointed parallel experiment runner from the repository root (`python` 3.14+ with `numpy`, `scipy`, and `pandas`):

```bash
# 1. Optional quick pilot check (single heavy-load 800,000 ms KT run)
python -m benchmarks.run_phase2_experiments --pilot-only

# 2. Full Phase 2 suite (G14 1,440 runs + Table 22 90 runs + V1-V5 560 runs + Section 10 + Jackson pe5 + 5 SVGs)
python -m benchmarks.run_phase2_experiments --workers 10 --seeds 30 --v-seeds 10
```

CLI flags supported by `benchmarks/run_phase2_experiments.py`:
- `--workers <W>`: Parallel worker processes (defaults to `min(cpu_count, 10)`; sets `OMP_NUM_THREADS=1` per worker).
- `--seeds <N>`: Number of CRN replications for G14 & Table 22 (`seed = 1000 + i`, default `30`).
- `--v-seeds <N>`: Number of CRN replications for Section 11 `V1–V5` validation (`seed = 1000 + i`, default `10`).
- `--pilot-only`: Execute only the heavy-load pilot (`KT, f_IO=0.99, rho_1=3.0`) and print parallel runtime projection.
- `--skip-grid`: Skip executing pending G14 grid runs (still loads existing `data/checkpoints/g14_runs.jsonl` if present).
- `--skip-verification`: Skip Section 10 `C1–C6c` / Table 30 / Table 11 / Jackson `pe5` export.
- `--output-dir <DIR>`: Output root directory (default `report`).

All runs use incremental JSONL checkpointing under `data/checkpoints/`, so interrupted executions resume cleanly without duplicating completed `run_key` entries.

## Directory Structure

- [`REPORT.md`](REPORT.md) — Final CO3007 Phase 2 evaluation report (3-role distinction, 3-LP/6-event architecture, `LICENSE` §3.9 file provenance, §10 verification, G14 48-config analysis, Table 22 $T$-sensitivity, §11 `V1–V5` validation, and engineering recommendations).
- `data/`
  - [`g14_raw_runs.csv`](data/g14_raw_runs.csv) — Per-replication telemetry across all `1,440` G14 factorial runs (`38` columns, `0` NaNs, `100%` `conservation_ok`).
  - [`g14_summary.csv`](data/g14_summary.csv) — Aggregated mean, sample std, 95% Student's-$t$ CI half-width, and CI bounds across all `48` `(mechanism, f_IO, rho_1)` groups (`71` columns, `0` NaNs).
  - [`table22_t_sensitivity.csv`](data/table22_t_sensitivity.csv) — Per-replication `T`-sensitivity sweep (`90` rows: `KT`, $f_{\text{IO}}=0.99$, $\rho_1=3.0$, $T \in \{50, 100, 200\}$, `42` columns, `0` NaNs).
  - [`validation_v1_v5.csv`](data/validation_v1_v5.csv) — Per-replication Section 11 `V1–V5` validation runs including deterministic I/O checks `V1_det` and `V4_det` (`560` rows, `41` columns, `0` NaNs).
  - [`summary.json`](data/summary.json) — Machine-readable master summary containing environment metadata, pilot benchmark telemetry, G14 summary & pairwise Welch's $t$-tests, Table 22 summary, `V1–V5` validation summary, and Section 10 verification (`C1–C6c`, Table 30, Table 11, Little's Law, equivalences, 2-dispatcher parity, and slide `pe5` p. 4 Jackson network).
- `figures/` (standalone XML-valid pure-Python SVGs)
  - [`fig1_g14_throughput_rejection.svg`](figures/fig1_g14_throughput_rejection.svg) — G14 throughput $X$ and rejection probability $P_{\text{rej}}$ across $f_{\text{IO}}$ and $\rho_1$.
  - [`fig2_g14_latency_io.svg`](figures/fig2_g14_latency_io.svg) — G14 mean response time $E[r]$ and 95th percentile $r_{95}$ (log scale) across $f_{\text{IO}}$ and $\rho_1$.
  - [`fig3_g14_queues_utilization.svg`](figures/fig3_g14_queues_utilization.svg) — G14 CPU core utilization $U$ and mean server queue lengths ($E[n_{q,\text{core}}] + E[n_{q,\text{thread}}]$).
  - [`fig4_t_sensitivity_table22.svg`](figures/fig4_t_sensitivity_table22.svg) — Table 22 thread-pool cap $T \in \{50, 100, 200\}$ cliff vs. analytical ceiling $T/(E[s_1]+E[d]+E[s_2])$.
  - [`fig5_validation_v1_v5.svg`](figures/fig5_validation_v1_v5.svg) — Section 11 directional validation across scenarios `V1–V5`.
