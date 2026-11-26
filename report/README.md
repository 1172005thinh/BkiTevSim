# BkitEvsim Evaluation Report & Artifacts

This directory contains the empirical datasets, pure-Python SVG charts, and final CO3007 performance evaluation report comparing **Node.js**, **Bun**, and **Java Loom** using the `BkitEvsim` discrete-event simulator.

## Reproducing All Datasets & Figures

Run the multi-seed experiment runner from the repository root (`python` 3.14+ with `numpy`, `scipy`, and `pandas`):

```bash
python -m benchmarks.run_experiments --seeds 10
```

Optional CLI flags:
- `--seeds <N>`: Number of Common Random Numbers (CRN) replications per configuration (`seed = 1000 + i`, default `10`).
- `--workers <W>`: Parallel worker processes (defaults to `min(cpu_count, 10)`; use `--workers 1` for single-process execution).
- `--output-dir <DIR>`: Root output directory (default `report`).

## Directory Structure

- [`REPORT.md`](REPORT.md) — Comprehensive engineering evaluation report (architecture, `docs/old_research.txt` critique, V&V baselines, 5-scenario empirical analysis, and tuning guidelines).
- [`FACT_CHECK.md`](FACT_CHECK.md) — Independent adversarial audit log verifying raw-to-summary recomputations, parameter configs, scenario tables, Welch's $t$-tests, SVG figures, metric-definition caveats, and provenance notes.
- Re-run automated fact-check verification at any time:

```bash
python -m benchmarks.fact_check_report
```
- `data/`
  - [`raw_runs.csv`](data/raw_runs.csv) — Per-replication telemetry across all `660` factorial runs (`31` columns, zero `NaN`s).
  - [`summary.csv`](data/summary.csv) — Aggregated mean, sample std, and 95% Student's-$t$ CI half-width across all `66` `(scenario, factor_value, runtime)` groups.
  - [`summary.json`](data/summary.json) — Machine-readable summary including metadata, analytical baseline validations (`M/M/1`, `M/M/4` Erlang-C, `M/M/1/5`), scenario aggregations, and pairwise Welch's $t$-tests.
- `figures/` (standalone XML SVGs)
  - [`fig1_io_gateway.svg`](figures/fig1_io_gateway.svg) — Scenario 1: Throughput and `p99` latency vs. offered load.
  - [`fig2_mixed_cpu_io.svg`](figures/fig2_mixed_cpu_io.svg) — Scenario 2: Mean/`p99` response time and utilization vs. arrival rate.
  - [`fig3_blocking_pinning.svg`](figures/fig3_blocking_pinning.svg) — Scenario 3: `p99` latency and utilization vs. blocking/pinning probability $p$.
  - [`fig4_bursty_saturation.svg`](figures/fig4_bursty_saturation.svg) — Scenario 4: MMPP burst drop rate and peak memory across capacity $K$.
  - [`fig5_queuing_network.svg`](figures/fig5_queuing_network.svg) — Scenario 5: Figure 1 multi-stage network sojourn time and stage utilizations.
