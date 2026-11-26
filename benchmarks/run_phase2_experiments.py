# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""
Phase 2 Checkpointed Multi-Seed Experiment Runner, Statistical Analyzer & SVG Generator.

Executes:
  1. Pilot Benchmark: KT, f_IO=0.99, rho_1=3.0 (single 800,000 ms run) to project runtime.
  2. Full G14 Factorial Grid: 3 mechanisms (EL, KT, VT) x 4 f_IO x 4 rho_1 x 30 CRN seeds = 1,440 runs.
  3. Table 22 T-Sensitivity Sweep: KT, f_IO=0.99, rho_1=3.0, T in {50, 100, 200} x 30 seeds = 90 runs.
  4. Section 11 Validation Suite (V1-V5 + deterministic I/O checks on V1/V4): 10 CRN seeds per config.
  5. Section 10 Verification Export: C1-C6c (30 reps), Table 30, Table 11, Little's Law,
     Equivalences, 2-Dispatcher Parity, and Jackson pe5 p. 4 (15 reps).

Outputs:
  - <output_dir>/data/g14_raw_runs.csv
  - <output_dir>/data/g14_summary.csv
  - <output_dir>/data/table22_t_sensitivity.csv
  - <output_dir>/data/validation_v1_v5.csv
  - <output_dir>/data/summary.json
  - <output_dir>/figures/fig1_g14_throughput_rejection.svg .. fig5_validation_v1_v5.svg
"""
from __future__ import annotations

import os

# Enforce single-threaded BLAS/OpenMP inside worker processes to avoid oversubscription
for _env_var in (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
):
    os.environ.setdefault(_env_var, "1")

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd
from scipy import stats

from bkitevsim.models import SimulationConfig, run_simulation
from scenarios.queuing_network_async import run_jackson_pe5, theoretical_jackson_pe5


# ---------------------------------------------------------------------------
# Constants & Experimental Grids (docs/design/main.pdf Tables 15, 16, 19, 22, 34)
# ---------------------------------------------------------------------------

MECHANISMS: Tuple[str, ...] = ("EL", "KT", "VT")
F_IO_LEVELS: Tuple[float, ...] = (0.2, 0.5, 0.9, 0.99)
RHO_1_LEVELS: Tuple[float, ...] = (0.5, 0.9, 1.5, 3.0)

TABLE15_C = 4
TABLE15_T = 200
TABLE15_K = 1000
TABLE15_MEAN_S1 = 5.0
TABLE15_MEAN_S2 = 5.0
G14_END_TIME_MS = 800_000.0
G14_WARMUP_MS = 80_000.0
BASE_SEED = 1000

TABLE22_T_LEVELS: Tuple[int, ...] = (50, 100, 200)

PRIMARY_AND_EXPLANATORY_METRICS: Tuple[str, ...] = (
    "X",
    "E_r",
    "r_95",
    "r_99",
    "P_rej",
    "U",
    "E_n",
    "E_nq_core",
    "E_nq_thread",
    "E_nio",
    "E_w_core",
    "E_w_thread",
    "littles_law_ratio",
)


def mean_d_from_f_io(f_io: float, mean_s1: float = 5.0, mean_s2: float = 5.0) -> float:
    """Compute E[d] = (f_IO / (1 - f_IO)) * (E[s1] + E[s2]) rounded cleanly."""
    return round((f_io / (1.0 - f_io)) * (mean_s1 + mean_s2), 6)


def arrival_rate_from_rho1(rho_1: float, mean_s1: float = 5.0, mean_s2: float = 5.0) -> float:
    """Compute lambda = rho_1 / (E[s1] + E[s2])."""
    return round(rho_1 / (mean_s1 + mean_s2), 6)


# ---------------------------------------------------------------------------
# Worker Initializer & Task Functions (top-level for Windows multiprocessing)
# ---------------------------------------------------------------------------


def _worker_init() -> None:
    """Ensure single-threaded BLAS/OpenMP inside spawned worker processes."""
    for env_var in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
    ):
        os.environ[env_var] = "1"


def _run_model_task(task: Dict[str, Any]) -> Dict[str, Any]:
    """Execute one SimulationConfig replication and merge metadata with metrics."""
    cfg_kwargs = dict(task["config"])
    cfg = SimulationConfig(**cfg_kwargs)
    res = run_simulation(cfg)
    row: Dict[str, Any] = dict(task["meta"])
    row["run_key"] = task["run_key"]
    row["seed"] = cfg.seed
    row["mechanism"] = cfg.mechanism
    row["c"] = cfg.effective_c
    row["T"] = cfg.T if cfg.mechanism == "KT" else 0
    row["K"] = cfg.K
    row["mean_s1"] = cfg.mean_s1
    row["mean_s2"] = cfg.mean_s2
    row["mean_d"] = cfg.mean_d
    row["arrival_rate"] = cfg.arrival_rate
    row["end_time"] = cfg.end_time
    row["warmup_time"] = cfg.warmup_time
    row["io_dist"] = cfg.io_dist
    row["service_dist"] = cfg.service_dist

    for m in PRIMARY_AND_EXPLANATORY_METRICS:
        row[m] = float(res[m])
    row["total_sent"] = int(res["total_sent"])
    row["total_completed"] = int(res["total_completed"])
    row["total_rejected"] = int(res["total_rejected"])
    row["final_in_server"] = int(res["final_in_server"])
    row["arrivals_in_window"] = int(res["arrivals_in_window"])
    row["completed_in_window"] = int(res["completed_in_window"])
    row["rejected_in_window"] = int(res["rejected_in_window"])
    row["conservation_ok"] = bool(res["conservation_ok"])
    row["events_processed"] = int(res["events_processed"])
    row["wall_time"] = float(res["wall_time"])
    return row


def _run_jackson_task(task: Dict[str, Any]) -> Dict[str, Any]:
    """Execute one slide pe5 p. 4 Jackson network replication."""
    seed = int(task["seed"])
    res = run_jackson_pe5(
        arrival_rate=4.0,
        sim_time=5000.0,
        warmup_time=500.0,
        seed=seed,
    )
    res["run_key"] = task["run_key"]
    return res


# ---------------------------------------------------------------------------
# Checkpointed Parallel Executor
# ---------------------------------------------------------------------------


def _load_checkpoint(ckpt_path: Path) -> Dict[str, Dict[str, Any]]:
    """Load existing completed rows from a JSONL checkpoint, keyed by run_key."""
    done: Dict[str, Dict[str, Any]] = {}
    if not ckpt_path.exists():
        return done
    with ckpt_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            try:
                rec = json.loads(s)
                rk = rec.get("run_key")
                if rk:
                    done[str(rk)] = rec
            except json.JSONDecodeError:
                # Ignore any partial trailing line from an interrupted write
                continue
    return done


def run_checkpointed_tasks(
    label: str,
    tasks: List[Dict[str, Any]],
    worker_fn: Callable[[Dict[str, Any]], Dict[str, Any]],
    ckpt_path: Path,
    workers: int,
    skip_execution: bool = False,
) -> List[Dict[str, Any]]:
    """
    Run missing tasks in LPT order using ProcessPoolExecutor with JSONL checkpointing.

    Each task dict must contain 'run_key' and 'est_work' (higher = scheduled earlier).
    """
    ckpt_path.parent.mkdir(parents=True, exist_ok=True)
    completed = _load_checkpoint(ckpt_path)

    pending = [t for t in tasks if t["run_key"] not in completed]
    if pending and not skip_execution:
        # LPT scheduling: longest estimated event count first
        pending.sort(key=lambda t: float(t.get("est_work", 0.0)), reverse=True)
        total_pending = len(pending)
        t0 = time.perf_counter()
        print(
            f"[{label}] Total={len(tasks)}, Resumed={len(completed)}, "
            f"Pending={total_pending}, Workers={workers}"
        )
        with ckpt_path.open("a", encoding="utf-8") as fh:
            if workers <= 1:
                for idx, task in enumerate(pending, 1):
                    rec = worker_fn(task)
                    completed[rec["run_key"]] = rec
                    fh.write(json.dumps(rec) + "\n")
                    fh.flush()
                    if idx % max(1, min(50, total_pending // 5 or 1)) == 0 or idx == total_pending:
                        elapsed = time.perf_counter() - t0
                        print(f"[{label}] {idx}/{total_pending} done ({elapsed:.1f}s)")
            else:
                with ProcessPoolExecutor(
                    max_workers=workers, initializer=_worker_init
                ) as pool:
                    futures = [pool.submit(worker_fn, task) for task in pending]
                    done_cnt = 0
                    report_step = max(1, min(100, total_pending // 6 or 1))
                    for fut in as_completed(futures):
                        rec = fut.result()
                        completed[rec["run_key"]] = rec
                        fh.write(json.dumps(rec) + "\n")
                        fh.flush()
                        done_cnt += 1
                        if done_cnt % report_step == 0 or done_cnt == total_pending:
                            elapsed = time.perf_counter() - t0
                            rate = done_cnt / max(elapsed, 1e-9)
                            eta = (total_pending - done_cnt) / max(rate, 1e-9)
                            print(
                                f"[{label}] {done_cnt}/{total_pending} done "
                                f"({elapsed:.1f}s elapsed, ETA {eta:.1f}s)"
                            )
    else:
        print(
            f"[{label}] Total={len(tasks)}, Loaded={len(completed)}, "
            f"Pending={len(pending)} (skip_execution={skip_execution})"
        )

    ordered: List[Dict[str, Any]] = []
    for t in tasks:
        if t["run_key"] in completed:
            ordered.append(completed[t["run_key"]])
    return ordered


# ---------------------------------------------------------------------------
# Statistical Helpers
# ---------------------------------------------------------------------------


def compute_ci95(values: Sequence[float]) -> Dict[str, float]:
    """Compute sample mean, ddof=1 std, and 95% Student's-t CI half-width & bounds."""
    arr = np.asarray(values, dtype=np.float64)
    n = int(arr.size)
    mean = float(np.mean(arr)) if n > 0 else 0.0
    if n > 1:
        std = float(np.std(arr, ddof=1))
        t_crit = float(stats.t.ppf(0.975, df=n - 1))
        hw = t_crit * std / math.sqrt(n)
    else:
        std = 0.0
        hw = 0.0
    return {
        "n": n,
        "mean": mean,
        "std": std,
        "ci95_hw": hw,
        "ci95_lo": mean - hw,
        "ci95_hi": mean + hw,
    }


def aggregate_dataframe(
    df: pd.DataFrame,
    group_cols: Sequence[str],
    metric_cols: Sequence[str],
) -> Tuple[pd.DataFrame, List[Dict[str, Any]]]:
    """Aggregate raw DataFrame by group_cols and compute 95% t-CIs for each metric."""
    summary_rows: List[Dict[str, Any]] = []
    json_records: List[Dict[str, Any]] = []

    for keys, grp in df.groupby(list(group_cols), sort=False):
        if not isinstance(keys, tuple):
            keys = (keys,)
        flat_row: Dict[str, Any] = {}
        nested_rec: Dict[str, Any] = {}
        for col, val in zip(group_cols, keys):
            py_val = val.item() if hasattr(val, "item") else val
            flat_row[col] = py_val
            nested_rec[col] = py_val

        flat_row["n_reps"] = int(len(grp))
        nested_rec["n_reps"] = int(len(grp))
        nested_rec["metrics"] = {}

        for m in metric_cols:
            st = compute_ci95(grp[m].to_numpy(dtype=np.float64))
            flat_row[f"{m}_mean"] = st["mean"]
            flat_row[f"{m}_std"] = st["std"]
            flat_row[f"{m}_ci95_hw"] = st["ci95_hw"]
            flat_row[f"{m}_ci95_lo"] = st["ci95_lo"]
            flat_row[f"{m}_ci95_hi"] = st["ci95_hi"]
            nested_rec["metrics"][m] = st

        summary_rows.append(flat_row)
        json_records.append(nested_rec)

    return pd.DataFrame(summary_rows), json_records


def compute_welch_contrasts(df_g14: pd.DataFrame) -> List[Dict[str, Any]]:
    """Compute pairwise Welch's t-tests & paired CRN diffs across (EL, KT, VT) per cell."""
    contrasts: List[Dict[str, Any]] = []
    pairs = (("KT", "VT"), ("EL", "KT"), ("EL", "VT"))
    metrics = ("X", "E_r", "r_95", "P_rej", "U")

    for (f_io, rho_1), cell_df in df_g14.groupby(["f_IO", "rho_1"], sort=True):
        by_mech = {
            m: m_df.sort_values("seed")
            for m, m_df in cell_df.groupby("mechanism", sort=False)
        }
        for m_a, m_b in pairs:
            if m_a not in by_mech or m_b not in by_mech:
                continue
            df_a = by_mech[m_a]
            df_b = by_mech[m_b]
            entry: Dict[str, Any] = {
                "f_IO": float(f_io),
                "rho_1": float(rho_1),
                "pair": f"{m_a}_vs_{m_b}",
                "comparisons": {},
            }
            for metric in metrics:
                a = df_a[metric].to_numpy(dtype=np.float64)
                b = df_b[metric].to_numpy(dtype=np.float64)
                diff = a - b
                diff_mean = float(np.mean(diff))
                diff_std = float(np.std(diff, ddof=1)) if len(diff) > 1 else 0.0
                if np.allclose(a, b, rtol=1e-12, atol=1e-12):
                    t_stat = 0.0
                    p_val = 1.0
                elif np.std(a, ddof=1) == 0.0 and np.std(b, ddof=1) == 0.0:
                    t_stat = float("inf") if diff_mean > 0 else float("-inf")
                    p_val = 0.0
                else:
                    t_res = stats.ttest_ind(a, b, equal_var=False)
                    t_stat = float(t_res.statistic) if np.isfinite(t_res.statistic) else 0.0
                    p_val = float(t_res.pvalue) if np.isfinite(t_res.pvalue) else 1.0

                # Paired CRN 95% CI on (A - B)
                if len(diff) > 1 and diff_std > 0.0:
                    t_crit = float(stats.t.ppf(0.975, df=len(diff) - 1))
                    diff_hw = t_crit * diff_std / math.sqrt(len(diff))
                else:
                    diff_hw = 0.0

                entry["comparisons"][metric] = {
                    "mean_a": float(np.mean(a)),
                    "mean_b": float(np.mean(b)),
                    "diff_a_minus_b": diff_mean,
                    "paired_ci95_hw": diff_hw,
                    "welch_t": t_stat,
                    "welch_p": p_val,
                    "significant_0_05": bool(p_val < 0.05),
                }
            contrasts.append(entry)
    return contrasts


# ---------------------------------------------------------------------------
# Experiment Builders (Pilot, G14, Table 22, Validation V1-V5, Verification)
# ---------------------------------------------------------------------------


def run_pilot() -> Dict[str, Any]:
    """Run single heavy-load pilot (KT, f_IO=0.99, rho_1=3.0) at 800,000 ms."""
    cfg = SimulationConfig(
        mechanism="KT",
        c=TABLE15_C,
        T=TABLE15_T,
        K=TABLE15_K,
        mean_s1=TABLE15_MEAN_S1,
        mean_s2=TABLE15_MEAN_S2,
        mean_d=mean_d_from_f_io(0.99),
        arrival_rate=arrival_rate_from_rho1(3.0),
        end_time=G14_END_TIME_MS,
        warmup_time=G14_WARMUP_MS,
        seed=BASE_SEED,
        service_dist="exponential",
        io_dist="exponential",
    )
    t0 = time.perf_counter()
    res = run_simulation(cfg)
    wall = time.perf_counter() - t0
    return {
        "mechanism": "KT",
        "f_IO": 0.99,
        "rho_1": 3.0,
        "end_time_ms": G14_END_TIME_MS,
        "warmup_ms": G14_WARMUP_MS,
        "seed": BASE_SEED,
        "wall_time_s": wall,
        "events_processed": int(res["events_processed"]),
        "total_sent": int(res["total_sent"]),
        "total_completed": int(res["total_completed"]),
        "total_rejected": int(res["total_rejected"]),
        "conservation_ok": bool(res["conservation_ok"]),
        "X": float(res["X"]),
        "E_r": float(res["E_r"]),
        "r_95": float(res["r_95"]),
        "P_rej": float(res["P_rej"]),
        "U": float(res["U"]),
    }


def build_g14_tasks(seeds: int) -> List[Dict[str, Any]]:
    """Build 48 configs x `seeds` CRN tasks for the G14 factorial grid."""
    tasks: List[Dict[str, Any]] = []
    for f_io in F_IO_LEVELS:
        mean_d = mean_d_from_f_io(f_io, TABLE15_MEAN_S1, TABLE15_MEAN_S2)
        for rho_1 in RHO_1_LEVELS:
            lam = arrival_rate_from_rho1(rho_1, TABLE15_MEAN_S1, TABLE15_MEAN_S2)
            for mech in MECHANISMS:
                for rep in range(seeds):
                    seed = BASE_SEED + rep
                    run_key = f"G14|{mech}|{f_io:.4f}|{rho_1:.2f}|{seed}"
                    tasks.append(
                        {
                            "run_key": run_key,
                            "est_work": lam * G14_END_TIME_MS,
                            "meta": {
                                "grid": "G14",
                                "f_IO": f_io,
                                "rho_1": rho_1,
                            },
                            "config": {
                                "mechanism": mech,
                                "c": TABLE15_C,
                                "T": TABLE15_T,
                                "K": TABLE15_K,
                                "mean_s1": TABLE15_MEAN_S1,
                                "mean_s2": TABLE15_MEAN_S2,
                                "mean_d": mean_d,
                                "arrival_rate": lam,
                                "end_time": G14_END_TIME_MS,
                                "warmup_time": G14_WARMUP_MS,
                                "seed": seed,
                                "service_dist": "exponential",
                                "io_dist": "exponential",
                            },
                        }
                    )
    return tasks


def build_table22_tasks(seeds: int) -> List[Dict[str, Any]]:
    """Build Table 22 T-sensitivity tasks: KT, f_IO=0.99, rho_1=3.0, T in {50, 100, 200}."""
    tasks: List[Dict[str, Any]] = []
    mean_d = mean_d_from_f_io(0.99, TABLE15_MEAN_S1, TABLE15_MEAN_S2)
    lam = arrival_rate_from_rho1(3.0, TABLE15_MEAN_S1, TABLE15_MEAN_S2)
    for t_cap in TABLE22_T_LEVELS:
        x_ceil = t_cap / (TABLE15_MEAN_S1 + mean_d + TABLE15_MEAN_S2)
        for rep in range(seeds):
            seed = BASE_SEED + rep
            run_key = f"T22|KT|T{t_cap}|{seed}"
            tasks.append(
                {
                    "run_key": run_key,
                    "est_work": lam * G14_END_TIME_MS,
                    "meta": {
                        "grid": "Table22",
                        "f_IO": 0.99,
                        "rho_1": 3.0,
                        "T_cap": t_cap,
                        "analytical_X_max": x_ceil,
                    },
                    "config": {
                        "mechanism": "KT",
                        "c": TABLE15_C,
                        "T": t_cap,
                        "K": TABLE15_K,
                        "mean_s1": TABLE15_MEAN_S1,
                        "mean_s2": TABLE15_MEAN_S2,
                        "mean_d": mean_d,
                        "arrival_rate": lam,
                        "end_time": G14_END_TIME_MS,
                        "warmup_time": G14_WARMUP_MS,
                        "seed": seed,
                        "service_dist": "exponential",
                        "io_dist": "exponential",
                    },
                }
            )
    return tasks


def build_validation_tasks(v_seeds: int) -> List[Dict[str, Any]]:
    """Build Section 11 V1-V5 validation tasks (including V1_det & V4_det checks)."""
    tasks: List[Dict[str, Any]] = []
    s1_net, s2_net, d_net = 0.015, 0.015, 10.0
    end_net, warm_net = 3_000.0, 1_200.0

    def _add(
        scenario: str,
        label: str,
        mech: str,
        c_val: int,
        t_val: int,
        k_val: int,
        s1: float,
        s2: float,
        d: float,
        lam: float,
        end_t: float,
        warm_t: float,
        io_dist: str = "exponential",
        load_pct: float = 0.0,
    ) -> None:
        for rep in range(v_seeds):
            seed = BASE_SEED + rep
            rk = f"VAL|{scenario}|{label}|{mech}|{io_dist}|{seed}"
            tasks.append(
                {
                    "run_key": rk,
                    "est_work": lam * end_t,
                    "meta": {
                        "scenario": scenario,
                        "point_label": label,
                        "load_pct": load_pct,
                        "f_IO": round(d / (s1 + d + s2), 6),
                    },
                    "config": {
                        "mechanism": mech,
                        "c": c_val,
                        "T": t_val,
                        "K": k_val,
                        "mean_s1": s1,
                        "mean_s2": s2,
                        "mean_d": d,
                        "arrival_rate": lam,
                        "end_time": end_t,
                        "warmup_time": warm_t,
                        "seed": seed,
                        "service_dist": "exponential",
                        "io_dist": io_dist,
                    },
                }
            )

    # V1: Low load, I/O heavy (exponential + deterministic sleep sensitivity)
    for mech in MECHANISMS:
        _add("V1", "lam=9.0", mech, 4, 100_000, 100_000, s1_net, s2_net, d_net, 9.0, end_net, warm_net, "exponential")
        _add("V1_det", "lam=9.0", mech, 4, 100_000, 100_000, s1_net, s2_net, d_net, 9.0, end_net, warm_net, "deterministic")

    # V2: EL hits ceiling first
    for lam in (10.0, 20.0, 33.3333, 60.0, 100.0):
        for mech in MECHANISMS:
            _add("V2", f"lam={lam:g}", mech, 4, 100_000, 100_000, s1_net, s2_net, d_net, lam, end_net, warm_net, "exponential")

    # V3: KT below VT under T=1000 cap (X_max_KT = 1000 / 10.03 ~= 99.70 req/ms)
    for lam in (30.0, 60.0, 100.0, 130.0):
        for mech in ("KT", "VT"):
            _add("V3", f"lam={lam:g}", mech, 4, 1000, 100_000, s1_net, s2_net, d_net, lam, end_net, warm_net, "exponential")

    # V4: Load ramp 50%, 80%, 100%, 110% of each mechanism's capacity (K=2500)
    x_max_map = {"EL": 1.0 / (s1_net + s2_net), "KT": 4.0 / (s1_net + s2_net), "VT": 4.0 / (s1_net + s2_net)}
    for pct in (0.50, 0.80, 1.00, 1.10):
        lbl = f"pct={int(round(pct * 100))}%"
        for mech in MECHANISMS:
            lam = pct * x_max_map[mech]
            _add("V4", lbl, mech, 4, 100_000, 2500, s1_net, s2_net, d_net, lam, end_net, warm_net, "exponential", load_pct=pct)
            _add("V4_det", lbl, mech, 4, 100_000, 2500, s1_net, s2_net, d_net, lam, end_net, warm_net, "deterministic", load_pct=pct)

    # V5: Mixed CPU + I/O (f_IO = 0.5, rho_1 = 3.0)
    for mech in MECHANISMS:
        _add("V5", "rho1=3.0", mech, 4, 1000, 1000, 5.0, 5.0, 10.0, 0.30, 200_000.0, 20_000.0, "exponential")

    return tasks


# ---------------------------------------------------------------------------
# Section 10 Verification Runner & Export
# ---------------------------------------------------------------------------


def _mmck_exact(lam: float, mu: float, c: int, K: int) -> Dict[str, float]:
    a = lam / mu
    q = [1.0]
    for k in range(1, K + 1):
        denom = k if k <= c else c
        q.append(q[-1] * (a / denom))
    total = sum(q)
    p = [qk / total for qk in q]
    p_rej = p[K]
    x = lam * (1.0 - p_rej)
    e_n = sum(k * p[k] for k in range(K + 1))
    e_nq = sum((k - c) * p[k] for k in range(c, K + 1))
    u = (e_n - e_nq) / c
    e_r = e_n / x
    return {"P_rej": p_rej, "X": x, "E_n": e_n, "E_r": e_r, "U": u, "E_nq": e_nq}


def _c6_network_exact(lam: float, c: int, mean_s: float, mean_d: float) -> Dict[str, float]:
    cpu = _mmck_exact(lam=2.0 * lam, mu=1.0 / mean_s, c=c, K=1000)
    e_nio = lam * mean_d
    e_n = cpu["E_n"] + e_nio
    return {
        "P_rej": 0.0,
        "X": lam,
        "U": cpu["U"],
        "E_nq": cpu["E_nq"],
        "E_nio": e_nio,
        "E_n": e_n,
        "E_r": e_n / lam,
    }


def run_section10_verification(
    ckpt_dir: Path,
    workers: int,
    skip_execution: bool = False,
) -> Dict[str, Any]:
    """Compute compact Section 10 verification & Jackson pe5 summary for summary.json."""
    # 1. C1-C6c Queueing Reductions (30 reps, 250k/25k matching tests/test_verification_design.py)
    horizon, warmup = 250_000.0, 25_000.0
    c4_exp = _mmck_exact(lam=0.32, mu=0.1, c=4, K=2000)
    c4_exp["P_rej"] = 0.0
    c5_exp = {"P_rej": 0.0, "X": 0.20, "E_n": 2.0, "E_r": 10.0, "U": 0.01, "E_nq": 0.0}

    red_defs: List[Tuple[str, int, Dict[str, Any], Dict[str, float]]] = [
        ("C1_EL_MM1_5", 1000, dict(mechanism="EL", c=1, K=5, arrival_rate=0.08, mean_s1=10.0, mean_s2=0.0, mean_d=0.0), _mmck_exact(0.08, 0.1, 1, 5)),
        ("C1_KT_MM1_5", 2000, dict(mechanism="KT", c=1, T=1, K=5, arrival_rate=0.08, mean_s1=10.0, mean_s2=0.0, mean_d=0.0), _mmck_exact(0.08, 0.1, 1, 5)),
        ("C2_VT_MM2_6", 3000, dict(mechanism="VT", c=2, K=6, arrival_rate=0.16, mean_s1=10.0, mean_s2=0.0, mean_d=0.0), _mmck_exact(0.16, 0.1, 2, 6)),
        ("C3_VT_ErlangB", 4000, dict(mechanism="VT", c=4, K=4, arrival_rate=0.30, mean_s1=10.0, mean_s2=0.0, mean_d=0.0), _mmck_exact(0.30, 0.1, 4, 4)),
        ("C4_VT_MM4", 25000, dict(mechanism="VT", c=4, K=2000, arrival_rate=0.32, mean_s1=10.0, mean_s2=0.0, mean_d=0.0), c4_exp),
        ("C5_VT_MMinf", 6000, dict(mechanism="VT", c=200, K=200, arrival_rate=0.20, mean_s1=10.0, mean_s2=0.0, mean_d=0.0), c5_exp),
        ("C5_KT_MMinf", 7000, dict(mechanism="KT", c=200, T=200, K=200, arrival_rate=0.20, mean_s1=10.0, mean_s2=0.0, mean_d=0.0), c5_exp),
        ("C6a_EL_OpenNet", 8000, dict(mechanism="EL", c=1, K=1000, arrival_rate=0.08, mean_s1=5.0, mean_s2=5.0, mean_d=40.0), _c6_network_exact(0.08, 1, 5.0, 40.0)),
        ("C6b_VT_OpenNet", 9000, dict(mechanism="VT", c=4, K=1000, arrival_rate=0.30, mean_s1=5.0, mean_s2=5.0, mean_d=40.0), _c6_network_exact(0.30, 4, 5.0, 40.0)),
        ("C6c_KT_OpenNet", 11000, dict(mechanism="KT", c=4, T=1000, K=5000, arrival_rate=0.30, mean_s1=5.0, mean_s2=5.0, mean_d=40.0), _c6_network_exact(0.30, 4, 5.0, 40.0)),
    ]

    red_tasks: List[Dict[str, Any]] = []
    for name, bseed, kw, _ in red_defs:
        for rep in range(30):
            cfg = dict(kw)
            cfg["end_time"] = horizon
            cfg["warmup_time"] = warmup
            cfg["seed"] = bseed + rep
            red_tasks.append(
                {
                    "run_key": f"RED|{name}|{cfg['seed']}",
                    "est_work": cfg["arrival_rate"] * horizon,
                    "meta": {"case_name": name},
                    "config": cfg,
                }
            )
    red_rows = run_checkpointed_tasks(
        "Section10-C1-C6c",
        red_tasks,
        _run_model_task,
        ckpt_dir / "verif_c1_c6c.jsonl",
        workers=workers,
        skip_execution=skip_execution,
    )
    by_case: Dict[str, List[Dict[str, Any]]] = {n: [] for n, _, _, _ in red_defs}
    for r in red_rows:
        by_case[r["case_name"]].append(r)

    c1_c6c_summary: Dict[str, Any] = {}
    for name, _, _, expected in red_defs:
        reps = by_case[name]
        metric_checks: Dict[str, Any] = {}
        all_covered = True
        for mk, exp_v in expected.items():
            if mk == "E_nq":
                vals = [float(x["E_nq_core"] + x["E_nq_thread"]) for x in reps]
            else:
                vals = [float(x[mk]) for x in reps]
            st = compute_ci95(vals)
            covered = (st["ci95_lo"] <= exp_v <= st["ci95_hi"]) if len(vals) > 0 else False
            if not covered:
                all_covered = False
            metric_checks[mk] = {
                **st,
                "expected": float(exp_v),
                "covered_by_95ci": bool(covered),
            }
        c1_c6c_summary[name] = {
            "n_reps": len(reps),
            "all_conservation_ok": all(bool(x["conservation_ok"]) for x in reps),
            "all_covered_by_95ci": all_covered,
            "metrics": metric_checks,
        }

    # 2. Table 30 Overload Ceilings
    table30_cases = [
        ("EL", 10.0, 0.1, 1.0),
        ("EL", 40.0, 0.1, 1.0),
        ("EL", 190.0, 0.1, 1.0),
        ("VT", 10.0, 0.4, 1.0),
        ("VT", 40.0, 0.4, 1.0),
        ("VT", 190.0, 0.4, 1.0),
        ("KT", 10.0, 0.4, 1.0),
        ("KT", 40.0, 0.4, 1.0),
        ("KT", 190.0, 0.16, 0.4),
    ]
    table30_summary: List[Dict[str, Any]] = []
    for mech, mean_d, exp_x, exp_u in table30_cases:
        r = run_simulation(
            SimulationConfig(
                mechanism=mech,
                c=4,
                T=32,
                K=200,
                mean_s1=5.0,
                mean_s2=5.0,
                mean_d=mean_d,
                arrival_rate=1.0,
                end_time=80_000.0,
                warmup_time=10_000.0,
                seed=2026,
            )
        )
        rel_err_x = abs(r["X"] - exp_x) / exp_x
        rel_err_u = abs(r["U"] - exp_u) / exp_u
        table30_summary.append(
            {
                "mechanism": mech,
                "mean_d": mean_d,
                "expected_X": exp_x,
                "measured_X": float(r["X"]),
                "rel_err_X": rel_err_x,
                "expected_U": exp_u,
                "measured_U": float(r["U"]),
                "rel_err_U": rel_err_u,
                "conservation_ok": bool(r["conservation_ok"]),
                "within_2pct": bool(rel_err_x < 0.02 and rel_err_u < 0.02),
            }
        )

    # 3. Table 11 Deterministic Hand-Traces
    trace = [(0.0, 2.0, 5.0, 2.0), (1.0, 2.0, 5.0, 2.0), (2.5, 2.0, 5.0, 2.0), (3.0, 2.0, 5.0, 2.0)]
    table11_summary: Dict[str, Any] = {}
    for mech, c_val, t_val in (("EL", 1, 200), ("VT", 2, 200), ("KT", 2, 2)):
        tr = run_simulation(
            SimulationConfig(
                mechanism=mech,
                c=c_val,
                T=t_val,
                K=3,
                end_time=50.0,
                warmup_time=0.0,
                client_mode="trace",
                trace_requests=trace,
                check_invariants=True,
                record_traces=True,
            )
        )
        table11_summary[mech] = {
            "total_sent": int(tr["total_sent"]),
            "total_completed": int(tr["total_completed"]),
            "total_rejected": int(tr["total_rejected"]),
            "E_r": float(tr["E_r"]),
            "E_w_core": float(tr["E_w_core"]),
            "E_w_thread": float(tr["E_w_thread"]),
            "conservation_ok": bool(tr["conservation_ok"]),
            "req4_rejected": bool({x["request_id"]: x for x in tr["traces"]}[4]["rejected"]),
        }

    # 4. Little's Law 3-case check
    littles_summary: List[Dict[str, Any]] = []
    for mech, c_val, t_val, lam in (("EL", 1, 200, 0.04), ("VT", 4, 200, 0.25), ("KT", 4, 1000, 0.25)):
        lr = run_simulation(
            SimulationConfig(
                mechanism=mech,
                c=c_val,
                T=t_val,
                K=5000,
                mean_s1=5.0,
                mean_s2=5.0,
                mean_d=10.0,
                arrival_rate=lam,
                end_time=400_000.0,
                warmup_time=40_000.0,
                seed=999,
            )
        )
        ratio = float(lr["E_n"] / (lr["X"] * lr["E_r"]))
        littles_summary.append(
            {
                "mechanism": mech,
                "arrival_rate": lam,
                "E_n": float(lr["E_n"]),
                "X": float(lr["X"]),
                "E_r": float(lr["E_r"]),
                "ratio": ratio,
                "within_1e_3": bool(0.999 <= ratio <= 1.001),
            }
        )

    # 5. Mechanism Equivalences under CRN
    eq_keys = ("X", "E_r", "P_rej", "U", "E_n", "E_nq_core", "E_nio", "E_w_core")
    el_eq = run_simulation(SimulationConfig(mechanism="EL", c=1, K=200, mean_s1=5.0, mean_s2=5.0, mean_d=20.0, arrival_rate=0.09, end_time=100_000.0, warmup_time=10_000.0, seed=555))
    vt1_eq = run_simulation(SimulationConfig(mechanism="VT", c=1, K=200, mean_s1=5.0, mean_s2=5.0, mean_d=20.0, arrival_rate=0.09, end_time=100_000.0, warmup_time=10_000.0, seed=555))
    kt_eq = run_simulation(SimulationConfig(mechanism="KT", c=4, T=200, K=200, mean_s1=5.0, mean_s2=5.0, mean_d=20.0, arrival_rate=0.35, end_time=100_000.0, warmup_time=10_000.0, seed=556))
    vt4_eq = run_simulation(SimulationConfig(mechanism="VT", c=4, K=200, mean_s1=5.0, mean_s2=5.0, mean_d=20.0, arrival_rate=0.35, end_time=100_000.0, warmup_time=10_000.0, seed=556))
    equivalences = {
        "EL_vs_VT_c1_max_abs_diff": max(abs(float(el_eq[k]) - float(vt1_eq[k])) for k in eq_keys),
        "KT_T_ge_K_vs_VT_max_abs_diff": max(abs(float(kt_eq[k]) - float(vt4_eq[k])) for k in eq_keys),
    }

    # 6. 2-Dispatcher Parity
    disp_parity: Dict[str, Any] = {}
    for mech in MECHANISMS:
        lam = 0.08 if mech == "EL" else 0.15
        s_res = run_simulation(SimulationConfig(mechanism=mech, c=4, T=100, K=500, mean_s1=5.0, mean_s2=5.0, mean_d=20.0, arrival_rate=lam, end_time=50_000.0, warmup_time=5_000.0, seed=1234, dispatcher="sequential"))
        d_res = run_simulation(SimulationConfig(mechanism=mech, c=4, T=100, K=500, mean_s1=5.0, mean_s2=5.0, mean_d=20.0, arrival_rate=lam, end_time=50_000.0, warmup_time=5_000.0, seed=1234, dispatcher="distributed_sequential"))
        max_diff = max(abs(float(s_res[k]) - float(d_res[k])) for k in PRIMARY_AND_EXPLANATORY_METRICS)
        disp_parity[mech] = {"max_abs_diff": max_diff, "exact_match": bool(max_diff < 1e-12)}

    # 7. Jackson pe5 p. 4 (15 reps)
    jackson_tasks = [{"run_key": f"JACKSON|{1000 + i}", "seed": 1000 + i, "est_work": 20_000.0} for i in range(15)]
    j_rows = run_checkpointed_tasks(
        "Jackson-pe5",
        jackson_tasks,
        _run_jackson_task,
        ckpt_dir / "jackson_pe5.jsonl",
        workers=workers,
        skip_execution=skip_execution,
    )
    th = theoretical_jackson_pe5(4.0)
    j_metrics: Dict[str, Any] = {}
    for sim_k, th_val in (
        ("rho_io", th["theoretical_rho_io"]),
        ("rho_cpu", th["theoretical_rho_cpu"]),
        ("rho_printer", th["theoretical_rho_printer"]),
        ("rho_disk", th["theoretical_rho_disk"]),
        ("mean_in_system", th["theoretical_mean_in_system"]),
        ("mean_response_s", th["theoretical_mean_response_s"]),
        ("throughput_rps", 4.0),
    ):
        vals = [float(r[sim_k]) for r in j_rows]
        st = compute_ci95(vals)
        j_metrics[sim_k] = {
            **st,
            "theoretical": float(th_val),
            "covered_by_95ci": bool(st["ci95_lo"] <= th_val <= st["ci95_hi"]) if vals else False,
        }
    jackson_summary = {
        "n_reps": len(j_rows),
        "all_flow_conserved": all(bool(r["flow_conserved"]) for r in j_rows),
        "metrics": j_metrics,
    }

    return {
        "c1_to_c6c": c1_c6c_summary,
        "table30_overload_ceilings": table30_summary,
        "table11_hand_traces": table11_summary,
        "littles_law_3cases": littles_summary,
        "equivalences": equivalences,
        "dispatcher_parity": disp_parity,
        "jackson_pe5": jackson_summary,
    }


# ---------------------------------------------------------------------------
# Pure-Python XML-Valid SVG Charting Engine (zero matplotlib dependency)
# ---------------------------------------------------------------------------

MECH_COLORS = {
    "EL": "#D55E00",  # Vermilion / Orange-Red
    "KT": "#0072B2",  # Deep Blue
    "VT": "#009E73",  # Bluish Green
}
MECH_LABELS = {
    "EL": "EL (Event Loop, c=1)",
    "KT": "KT (Kernel Threads, c=4, T=200)",
    "VT": "VT (Virtual Threads, c=4)",
}


def _esc(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _svg_open(width: int, height: int, title: str) -> List[str]:
    return [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="Segoe UI, Arial, Helvetica, sans-serif">',
        f'  <rect width="{width}" height="{height}" fill="#FFFFFF"/>',
        f'  <text x="{width / 2:.1f}" y="28" text-anchor="middle" font-size="16" '
        f'font-weight="700" fill="#1F2937">{_esc(title)}</text>',
    ]


def _svg_close_and_validate(lines: List[str], out_path: Path) -> None:
    lines.append("</svg>")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    content = "\n".join(lines) + "\n"
    out_path.write_text(content, encoding="utf-8")
    # Strict XML well-formedness check
    ET.parse(out_path)


def _draw_legend(
    lines: List[str],
    items: Sequence[Tuple[str, str]],
    x_start: float,
    y: float,
    spacing: float = 235.0,
) -> None:
    for idx, (label, color) in enumerate(items):
        x = x_start + idx * spacing
        lines.append(
            f'  <line x1="{x:.1f}" y1="{y:.1f}" x2="{x + 22:.1f}" y2="{y:.1f}" '
            f'stroke="{color}" stroke-width="3"/>'
        )
        lines.append(
            f'  <circle cx="{x + 11:.1f}" cy="{y:.1f}" r="4" fill="{color}"/>'
        )
        lines.append(
            f'  <text x="{x + 28:.1f}" y="{y + 4:.1f}" font-size="12" '
            f'fill="#374151">{_esc(label)}</text>'
        )


def _nice_ticks(y_min: float, y_max: float, count: int = 5) -> List[float]:
    if y_max <= y_min:
        return [y_min, y_min + 1.0]
    span = y_max - y_min
    step_raw = span / max(1, count - 1)
    mag = 10.0 ** math.floor(math.log10(step_raw))
    for mult in (1.0, 2.0, 2.5, 5.0, 10.0):
        step = mult * mag
        if step >= step_raw * 0.999:
            break
    lo = math.floor(y_min / step) * step
    ticks: List[float] = []
    cur = lo
    while cur <= y_max + step * 1e-6:
        if cur >= y_min - step * 1e-6:
            ticks.append(round(cur, 10))
        cur += step
    return ticks if len(ticks) >= 2 else [y_min, y_max]


def _draw_panel_lines(
    lines: List[str],
    px: float,
    py: float,
    pw: float,
    ph: float,
    title: str,
    x_ticks: Sequence[Tuple[int, str]],
    series: Sequence[Tuple[str, str, Sequence[Tuple[int, float, float]]]],
    y_label: str,
    y_min: float,
    y_max: float,
    log_y: bool = False,
    hlines: Sequence[Tuple[float, str, str]] = (),
    y_fmt: str = "{:.2f}",
) -> None:
    """Draw a subplot with categorical x-positions (0..N-1), error bars, and gridlines."""
    lines.append(
        f'  <rect x="{px:.1f}" y="{py:.1f}" width="{pw:.1f}" height="{ph:.1f}" '
        f'fill="#F9FAFB" stroke="#D1D5DB" stroke-width="1"/>'
    )
    lines.append(
        f'  <text x="{px + pw / 2:.1f}" y="{py - 8:.1f}" text-anchor="middle" '
        f'font-size="12.5" font-weight="600" fill="#111827">{_esc(title)}</text>'
    )
    lines.append(
        f'  <text x="{px - 44:.1f}" y="{py + ph / 2:.1f}" text-anchor="middle" '
        f'font-size="11" fill="#4B5563" transform="rotate(-90 {px - 44:.1f},{py + ph / 2:.1f})">{_esc(y_label)}</text>'
    )

    def map_y(v: float) -> float:
        if log_y:
            lv = math.log10(max(v, y_min))
            l0, l1 = math.log10(y_min), math.log10(y_max)
            frac = (lv - l0) / max(l1 - l0, 1e-12)
        else:
            frac = (v - y_min) / max(y_max - y_min, 1e-12)
        frac = max(0.0, min(1.0, frac))
        return py + ph - frac * ph

    n_x = len(x_ticks)
    def map_x(idx: float) -> float:
        if n_x <= 1:
            return px + pw / 2.0
        pad = 22.0
        return px + pad + (idx / (n_x - 1)) * (pw - 2.0 * pad)

    # Y grid & ticks
    if log_y:
        p0 = math.floor(math.log10(y_min))
        p1 = math.ceil(math.log10(y_max))
        ticks = [10.0 ** p for p in range(p0, p1 + 1) if y_min * 0.99 <= 10.0 ** p <= y_max * 1.01]
        if not ticks:
            ticks = [y_min, y_max]
    else:
        ticks = _nice_ticks(y_min, y_max, 5)

    for tv in ticks:
        if tv < y_min - 1e-9 or tv > y_max + 1e-9:
            continue
        yy = map_y(tv)
        lines.append(
            f'  <line x1="{px:.1f}" y1="{yy:.1f}" x2="{px + pw:.1f}" y2="{yy:.1f}" '
            f'stroke="#E5E7EB" stroke-width="1"/>'
        )
        lbl = f"{tv:g}" if log_y else y_fmt.format(tv)
        lines.append(
            f'  <text x="{px - 6:.1f}" y="{yy + 4:.1f}" text-anchor="end" '
            f'font-size="10" fill="#6B7280">{_esc(lbl)}</text>'
        )

    # Optional horizontal reference lines
    for hv, hcol, hlbl in hlines:
        if y_min <= hv <= y_max:
            yy = map_y(hv)
            lines.append(
                f'  <line x1="{px:.1f}" y1="{yy:.1f}" x2="{px + pw:.1f}" y2="{yy:.1f}" '
                f'stroke="{hcol}" stroke-width="1.2" stroke-dasharray="4,3"/>'
            )
            lines.append(
                f'  <text x="{px + pw - 4:.1f}" y="{yy - 3:.1f}" text-anchor="end" '
                f'font-size="9.5" fill="{hcol}">{_esc(hlbl)}</text>'
            )

    # X ticks
    for x_idx, x_lbl in x_ticks:
        xx = map_x(x_idx)
        lines.append(
            f'  <line x1="{xx:.1f}" y1="{py + ph:.1f}" x2="{xx:.1f}" y2="{py + ph + 4:.1f}" '
            f'stroke="#9CA3AF" stroke-width="1"/>'
        )
        lines.append(
            f'  <text x="{xx:.1f}" y="{py + ph + 16:.1f}" text-anchor="middle" '
            f'font-size="10" fill="#374151">{_esc(x_lbl)}</text>'
        )

    # Series polylines + 95% CI error bars
    for s_idx, (s_name, color, pts) in enumerate(series):
        if not pts:
            continue
        offset = (s_idx - (len(series) - 1) / 2.0) * 3.0
        coords: List[str] = []
        for x_i, val, hw in pts:
            xx = map_x(x_i) + offset
            yy = map_y(val)
            coords.append(f"{xx:.1f},{yy:.1f}")
        lines.append(
            f'  <polyline fill="none" stroke="{color}" stroke-width="2.2" '
            f'points="{" ".join(coords)}"/>'
        )
        for x_i, val, hw in pts:
            xx = map_x(x_i) + offset
            yy = map_y(val)
            if hw > 0.0:
                y_lo = map_y(max(y_min, val - hw))
                y_hi = map_y(min(y_max, val + hw))
                lines.append(
                    f'  <line x1="{xx:.1f}" y1="{y_lo:.1f}" x2="{xx:.1f}" y2="{y_hi:.1f}" '
                    f'stroke="{color}" stroke-width="1.3"/>'
                )
            lines.append(
                f'  <circle cx="{xx:.1f}" cy="{yy:.1f}" r="3.2" fill="{color}" '
                f'stroke="#FFFFFF" stroke-width="0.8"/>'
            )


def generate_all_svgs(
    g14_sum: pd.DataFrame,
    t22_sum: pd.DataFrame,
    val_sum: pd.DataFrame,
    fig_dir: Path,
) -> List[Path]:
    """Generate all 5 standalone XML-valid SVG figures in report/figures/."""
    created: List[Path] = []
    rho_ticks = [(i, f"{r:g}") for i, r in enumerate(RHO_1_LEVELS)]

    # -----------------------------------------------------------------------
    # Fig 1: G14 Throughput (X) & Rejection Rate (P_rej %) across f_IO & rho_1
    # -----------------------------------------------------------------------
    f1 = fig_dir / "fig1_g14_throughput_rejection.svg"
    lines = _svg_open(1240, 620, "G14 Factorial Grid: Throughput X (top) and Rejection Probability P_rej (bottom) vs. Load rho_1")
    _draw_legend(lines, [(MECH_LABELS[m], MECH_COLORS[m]) for m in MECHANISMS], 240.0, 52.0, 270.0)

    pw, ph = 240.0, 200.0
    for col_i, f_io in enumerate(F_IO_LEVELS):
        px = 78.0 + col_i * 290.0
        sub = g14_sum[np.isclose(g14_sum["f_IO"], f_io)]

        # Top row: X
        s_x = []
        for mech in MECHANISMS:
            msub = sub[sub["mechanism"] == mech].sort_values("rho_1")
            pts = [(i, float(r["X_mean"]), float(r["X_ci95_hw"])) for i, (_, r) in enumerate(msub.iterrows())]
            s_x.append((mech, MECH_COLORS[mech], pts))
        hlines_x = [(0.1, MECH_COLORS["EL"], "EL cap 0.1"), (0.4, "#6B7280", "4-core cap 0.4")]
        if f_io == 0.99:
            hlines_x.append((0.2, MECH_COLORS["KT"], "KT T=200 cap 0.2"))
        _draw_panel_lines(
            lines, px, 92.0, pw, ph,
            f"f_IO = {f_io:g} (E[d]={mean_d_from_f_io(f_io):g} ms)",
            rho_ticks, s_x, "X (req/ms)" if col_i == 0 else "",
            0.0, 0.42, hlines=hlines_x, y_fmt="{:.2f}",
        )

        # Bottom row: P_rej (%)
        s_p = []
        for mech in MECHANISMS:
            msub = sub[sub["mechanism"] == mech].sort_values("rho_1")
            pts = [(i, float(r["P_rej_mean"]) * 100.0, float(r["P_rej_ci95_hw"]) * 100.0) for i, (_, r) in enumerate(msub.iterrows())]
            s_p.append((mech, MECH_COLORS[mech], pts))
        _draw_panel_lines(
            lines, px, 355.0, pw, ph,
            f"Rejection % (f_IO = {f_io:g})",
            rho_ticks, s_p, "P_rej (%)" if col_i == 0 else "",
            0.0, 75.0, y_fmt="{:.0f}",
        )
    lines.append('  <text x="620" y="600" text-anchor="middle" font-size="12" fill="#374151">Offered CPU Load Factor rho_1 = lambda * (E[s1] + E[s2])  (n=30 CRN replications, error bars = 95% t-CI)</text>')
    _svg_close_and_validate(lines, f1)
    created.append(f1)

    # -----------------------------------------------------------------------
    # Fig 2: G14 Latency E[r] & r_95 (log scale) across f_IO & rho_1
    # -----------------------------------------------------------------------
    f2 = fig_dir / "fig2_g14_latency_io.svg"
    lines = _svg_open(1240, 620, "G14 Factorial Grid: Mean Response Time E[r] (top) and r_95 (bottom), Log Scale (ms)")
    _draw_legend(lines, [(MECH_LABELS[m], MECH_COLORS[m]) for m in MECHANISMS], 240.0, 52.0, 270.0)

    for col_i, f_io in enumerate(F_IO_LEVELS):
        px = 78.0 + col_i * 290.0
        sub = g14_sum[np.isclose(g14_sum["f_IO"], f_io)]

        s_er = []
        s_r95 = []
        for mech in MECHANISMS:
            msub = sub[sub["mechanism"] == mech].sort_values("rho_1")
            s_er.append((mech, MECH_COLORS[mech], [(i, float(r["E_r_mean"]), float(r["E_r_ci95_hw"])) for i, (_, r) in enumerate(msub.iterrows())]))
            s_r95.append((mech, MECH_COLORS[mech], [(i, float(r["r_95_mean"]), float(r["r_95_ci95_hw"])) for i, (_, r) in enumerate(msub.iterrows())]))

        _draw_panel_lines(
            lines, px, 92.0, pw, ph,
            f"Mean E[r] | f_IO = {f_io:g}",
            rho_ticks, s_er, "E[r] (ms, log)" if col_i == 0 else "",
            10.0, 30000.0, log_y=True,
        )
        _draw_panel_lines(
            lines, px, 355.0, pw, ph,
            f"95th Percentile r_95 | f_IO = {f_io:g}",
            rho_ticks, s_r95, "r_95 (ms, log)" if col_i == 0 else "",
            10.0, 30000.0, log_y=True,
        )
    lines.append('  <text x="620" y="600" text-anchor="middle" font-size="12" fill="#374151">Offered CPU Load Factor rho_1  (Overloaded EL saturates near K/X ~= 10,000 ms; thread-capped KT at f_IO=0.99, rho_1=3.0 reaches ~5,000 ms)</text>')
    _svg_close_and_validate(lines, f2)
    created.append(f2)

    # -----------------------------------------------------------------------
    # Fig 3: G14 Utilization (U) & Queue Lengths (E[nq_core], E[nq_thread])
    # -----------------------------------------------------------------------
    f3 = fig_dir / "fig3_g14_queues_utilization.svg"
    lines = _svg_open(1240, 620, "G14 Diagnostic Metrics: CPU Core Utilization U (top) and Mean Queue Occupancies (bottom)")
    _draw_legend(lines, [(MECH_LABELS[m], MECH_COLORS[m]) for m in MECHANISMS], 240.0, 52.0, 270.0)

    for col_i, f_io in enumerate(F_IO_LEVELS):
        px = 78.0 + col_i * 290.0
        sub = g14_sum[np.isclose(g14_sum["f_IO"], f_io)]

        s_u = []
        s_q = []
        for mech in MECHANISMS:
            msub = sub[sub["mechanism"] == mech].sort_values("rho_1")
            s_u.append((mech, MECH_COLORS[mech], [(i, float(r["U_mean"]), float(r["U_ci95_hw"])) for i, (_, r) in enumerate(msub.iterrows())]))
            # Total server queue (core_queue + thread_queue) to diagnose which queue saturates
            pts_q = [
                (
                    i,
                    float(r["E_nq_core_mean"]) + float(r["E_nq_thread_mean"]),
                    math.hypot(float(r["E_nq_core_ci95_hw"]), float(r["E_nq_thread_ci95_hw"])),
                )
                for i, (_, r) in enumerate(msub.iterrows())
            ]
            s_q.append((mech, MECH_COLORS[mech], pts_q))

        _draw_panel_lines(
            lines, px, 92.0, pw, ph,
            f"Utilization U | f_IO = {f_io:g}",
            rho_ticks, s_u, "Core Utilization U" if col_i == 0 else "",
            0.0, 1.05, y_fmt="{:.2f}",
        )
        _draw_panel_lines(
            lines, px, 355.0, pw, ph,
            f"E[nq_core] + E[nq_thread] | f_IO = {f_io:g}",
            rho_ticks, s_q, "Mean Queued Requests" if col_i == 0 else "",
            0.0, 1020.0, y_fmt="{:.0f}",
        )
    lines.append('  <text x="620" y="600" text-anchor="middle" font-size="12" fill="#374151">Offered CPU Load Factor rho_1  (At f_IO=0.99, rho_1=3.0: KT U drops to 0.50 as thread_queue fills ~800 reqs while cores sit 50% idle)</text>')
    _svg_close_and_validate(lines, f3)
    created.append(f3)

    # -----------------------------------------------------------------------
    # Fig 4: Table 22 T-Sensitivity Sweep (KT, f_IO=0.99, rho_1=3.0)
    # -----------------------------------------------------------------------
    f4 = fig_dir / "fig4_t_sensitivity_table22.svg"
    lines = _svg_open(1020, 440, "Table 22 Sensitivity Sweep: KT Thread-Pool Cap T (f_IO = 0.99, rho_1 = 3.0, K = 1000)")
    t_sub = t22_sum.sort_values("T")
    t_ticks = [(i, f"T={int(r['T'])}") for i, (_, r) in enumerate(t_sub.iterrows())]

    # Panel A: Throughput X vs analytical ceiling
    s_t_x = [
        ("Measured KT X", MECH_COLORS["KT"], [(i, float(r["X_mean"]), float(r["X_ci95_hw"])) for i, (_, r) in enumerate(t_sub.iterrows())]),
        ("Analytical T/(s1+d+s2)", "#111827", [(i, float(r["T"]) / 1000.0, 0.0) for i, (_, r) in enumerate(t_sub.iterrows())]),
    ]
    _draw_panel_lines(
        lines, 80.0, 95.0, 265.0, 250.0,
        "Throughput X vs. Analytical Ceiling",
        t_ticks, s_t_x, "X (req/ms)", 0.0, 0.34,
        hlines=[(0.30, MECH_COLORS["VT"], "VT baseline (0.30)")], y_fmt="{:.2f}",
    )

    # Panel B: Mean Response Time E[r]
    s_t_er = [
        ("KT E[r]", MECH_COLORS["KT"], [(i, float(r["E_r_mean"]), float(r["E_r_ci95_hw"])) for i, (_, r) in enumerate(t_sub.iterrows())]),
    ]
    _draw_panel_lines(
        lines, 405.0, 95.0, 265.0, 250.0,
        "Mean Response Time E[r] (ms)",
        t_ticks, s_t_er, "E[r] (ms)", 0.0, 22000.0, y_fmt="{:.0f}",
    )

    # Panel C: Rejection Probability P_rej (%)
    s_t_p = [
        ("KT P_rej (%)", "#DC2626", [(i, float(r["P_rej_mean"]) * 100.0, float(r["P_rej_ci95_hw"]) * 100.0) for i, (_, r) in enumerate(t_sub.iterrows())]),
    ]
    _draw_panel_lines(
        lines, 730.0, 95.0, 250.0, 250.0,
        "Rejection Rate P_rej (%)",
        t_ticks, s_t_p, "P_rej (%)", 0.0, 95.0, y_fmt="{:.0f}",
    )
    _draw_legend(lines, [("Measured KT (n=30, 95% t-CI)", MECH_COLORS["KT"]), ("Analytical Ceiling T/1000", "#111827"), ("KT Rejection %", "#DC2626")], 160.0, 56.0, 265.0)
    lines.append('  <text x="510" y="405" text-anchor="middle" font-size="12" fill="#374151">Kernel Thread Pool Size T  (Each halving of T halves throughput ceiling and doubles Little-Law queue sojourn K/X)</text>')
    _svg_close_and_validate(lines, f4)
    created.append(f4)

    # -----------------------------------------------------------------------
    # Fig 5: Section 11 Validation V1-V5
    # -----------------------------------------------------------------------
    f5 = fig_dir / "fig5_validation_v1_v5.svg"
    lines = _svg_open(1240, 620, "Section 11 Empirical Validation (V1-V5): Directional Comparison against Table 34")
    _draw_legend(lines, [(MECH_LABELS[m], MECH_COLORS[m]) for m in MECHANISMS], 240.0, 52.0, 270.0)

    pw5, ph5 = 320.0, 200.0
    col_x = (80.0, 475.0, 870.0)

    # Panel 1 (top-left): V1 Mean E[r] (exp vs det I/O) at lam=9.0
    v1_both = val_sum[val_sum["scenario"].isin(["V1", "V1_det"])].copy()
    v1_ticks = [(0, "Exp I/O"), (1, "Det I/O")]
    s_v1 = []
    for mech in MECHANISMS:
        pts = []
        for idx, sc in enumerate(("V1", "V1_det")):
            row = v1_both[(v1_both["scenario"] == sc) & (v1_both["mechanism"] == mech)]
            if not row.empty:
                r0 = row.iloc[0]
                pts.append((idx, float(r0["E_r_mean"]), float(r0["E_r_ci95_hw"])))
        s_v1.append((mech, MECH_COLORS[mech], pts))
    _draw_panel_lines(
        lines, col_x[0], 92.0, pw5, ph5,
        "V1 (lam=9.0): E[r] near E[s1]+E[d]+E[s2]=10.03 ms",
        v1_ticks, s_v1, "E[r] (ms)", 9.5, 11.2,
        hlines=[(10.03, "#111827", "E[s1+d+s2]=10.03")], y_fmt="{:.2f}",
    )

    # Panel 2 (top-mid): V2 EL hits ceiling first
    v2 = val_sum[val_sum["scenario"] == "V2"].copy()
    v2_lams = sorted(v2["arrival_rate"].unique())
    v2_ticks = [(i, f"{lam:g}") for i, lam in enumerate(v2_lams)]
    s_v2 = []
    for mech in MECHANISMS:
        msub = v2[v2["mechanism"] == mech].sort_values("arrival_rate")
        s_v2.append((mech, MECH_COLORS[mech], [(i, float(r["X_mean"]), float(r["X_ci95_hw"])) for i, (_, r) in enumerate(msub.iterrows())]))
    _draw_panel_lines(
        lines, col_x[1], 92.0, pw5, ph5,
        "V2: Throughput X vs. lambda (EL caps at 33.33)",
        v2_ticks, s_v2, "X (req/ms)", 0.0, 110.0,
        hlines=[(33.3333, MECH_COLORS["EL"], "EL cap 33.33")], y_fmt="{:.0f}",
    )

    # Panel 3 (top-right): V3 KT below VT under T=1000
    v3 = val_sum[val_sum["scenario"] == "V3"].copy()
    v3_lams = sorted(v3["arrival_rate"].unique())
    v3_ticks = [(i, f"{lam:g}") for i, lam in enumerate(v3_lams)]
    s_v3 = []
    for mech in ("KT", "VT"):
        msub = v3[v3["mechanism"] == mech].sort_values("arrival_rate")
        s_v3.append((mech, MECH_COLORS[mech], [(i, float(r["X_mean"]), float(r["X_ci95_hw"])) for i, (_, r) in enumerate(msub.iterrows())]))
    _draw_panel_lines(
        lines, col_x[2], 92.0, pw5, ph5,
        "V3: KT (T=1000) vs. VT Throughput X vs. lambda",
        v3_ticks, s_v3, "X (req/ms)", 0.0, 145.0,
        hlines=[(99.7009, MECH_COLORS["KT"], "KT cap 99.70"), (133.3333, MECH_COLORS["VT"], "VT cap 133.33")],
        y_fmt="{:.0f}",
    )

    # Panel 4 (bot-left): V4 r_95 ramp (log scale)
    v4 = val_sum[val_sum["scenario"] == "V4"].copy()
    v4_pcts = sorted(v4["load_pct"].unique())
    v4_ticks = [(i, f"{int(round(p * 100))}%") for i, p in enumerate(v4_pcts)]
    s_v4_r = []
    s_v4_p = []
    for mech in MECHANISMS:
        msub = v4[v4["mechanism"] == mech].sort_values("load_pct")
        s_v4_r.append((mech, MECH_COLORS[mech], [(i, float(r["r_95_mean"]), float(r["r_95_ci95_hw"])) for i, (_, r) in enumerate(msub.iterrows())]))
        s_v4_p.append((mech, MECH_COLORS[mech], [(i, float(r["P_rej_mean"]) * 100.0, float(r["P_rej_ci95_hw"]) * 100.0) for i, (_, r) in enumerate(msub.iterrows())]))

    _draw_panel_lines(
        lines, col_x[0], 355.0, pw5, ph5,
        "V4: r_95 vs. % Capacity (log scale)",
        v4_ticks, s_v4_r, "r_95 (ms, log)", 10.0, 200.0, log_y=True,
    )
    _draw_panel_lines(
        lines, col_x[1], 355.0, pw5, ph5,
        "V4: Rejection Rate P_rej (%) vs. % Capacity",
        v4_ticks, s_v4_p, "P_rej (%)", 0.0, 14.0, y_fmt="{:.1f}",
    )

    # Panel 6 (bot-right): V5 Mixed CPU+I/O (X and U across mechanisms)
    v5 = val_sum[val_sum["scenario"] == "V5"].copy()
    v5_ticks = [(i, m) for i, m in enumerate(MECHANISMS)]
    v5_x_pts = []
    v5_u_pts = []
    for idx, mech in enumerate(MECHANISMS):
        row = v5[v5["mechanism"] == mech]
        if not row.empty:
            r0 = row.iloc[0]
            v5_x_pts.append((idx, float(r0["X_mean"]), float(r0["X_ci95_hw"])))
            v5_u_pts.append((idx, float(r0["U_mean"]) * 0.4, float(r0["U_ci95_hw"]) * 0.4))  # scaled to [0,0.4] axis for comparison
    _draw_panel_lines(
        lines, col_x[2], 355.0, pw5, ph5,
        "V5 (f_IO=0.5, rho_1=3.0): X (req/ms) by Mechanism",
        v5_ticks, [("Throughput X", "#111827", v5_x_pts)], "X (req/ms)", 0.0, 0.35,
        hlines=[(0.10, MECH_COLORS["EL"], "EL cap 0.10"), (0.30, MECH_COLORS["VT"], "Offered 0.30")],
        y_fmt="{:.2f}",
    )
    lines.append('  <text x="620" y="600" text-anchor="middle" font-size="12" fill="#374151">Validation Scenarios V1-V5 (n=10 CRN replications, 95% t-CI; V1-V4: s1=s2=0.015 ms, d=10.0 ms, 3,000 ms; V5: s1=s2=5 ms, d=10 ms, 200,000 ms)</text>')
    _svg_close_and_validate(lines, f5)
    created.append(f5)

    return created


# ---------------------------------------------------------------------------
# Main CLI Orchestration
# ---------------------------------------------------------------------------


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Phase 2 BkitEvsim experiments.")
    parser.add_argument(
        "--workers",
        type=int,
        default=min(os.cpu_count() or 1, 10),
        help="Parallel worker processes (default: min(cpu_count, 10)).",
    )
    parser.add_argument(
        "--seeds",
        type=int,
        default=30,
        help="Number of CRN replications for G14 & Table 22 (default: 30).",
    )
    parser.add_argument(
        "--v-seeds",
        type=int,
        default=10,
        help="Number of CRN replications for V1-V5 validation (default: 10).",
    )
    parser.add_argument(
        "--pilot-only",
        action="store_true",
        help="Run only the heavy-load pilot benchmark and report runtime projection.",
    )
    parser.add_argument(
        "--skip-grid",
        action="store_true",
        help="Skip executing pending G14 grid runs (still loads existing G14 checkpoint if present).",
    )
    parser.add_argument(
        "--skip-verification",
        action="store_true",
        help="Skip Section 10 verification & Jackson pe5 export.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("report"),
        help="Output root directory (default: report).",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    out_dir: Path = args.output_dir
    data_dir = out_dir / "data"
    fig_dir = out_dir / "figures"
    ckpt_dir = data_dir / "checkpoints"
    data_dir.mkdir(parents=True, exist_ok=True)
    fig_dir.mkdir(parents=True, exist_ok=True)

    # 1. Pilot Benchmark
    print("Running Pilot Benchmark (KT, f_IO=0.99, rho_1=3.0, end_time=800,000 ms)...")
    pilot = run_pilot()
    avg_lambda = sum(arrival_rate_from_rho1(r) for r in RHO_1_LEVELS) / len(RHO_1_LEVELS)
    pilot_lambda = arrival_rate_from_rho1(3.0)
    total_grid_runs = len(MECHANISMS) * len(F_IO_LEVELS) * len(RHO_1_LEVELS) * args.seeds
    est_upper_s = pilot["wall_time_s"] * total_grid_runs / max(1, args.workers)
    est_scaled_s = est_upper_s * (avg_lambda / pilot_lambda)
    pilot["workers"] = args.workers
    pilot["projected_g14_upper_s"] = est_upper_s
    pilot["projected_g14_load_scaled_s"] = est_scaled_s

    print(
        f"Pilot finished in {pilot['wall_time_s']:.3f}s "
        f"(events={pilot['events_processed']:,}, X={pilot['X']:.6f}, E[r]={pilot['E_r']:.2f} ms, P_rej={pilot['P_rej']:.4f}).\n"
        f"Projected {total_grid_runs} G14 runs across {args.workers} workers: "
        f"~{est_scaled_s:.1f}s load-scaled (upper bound {est_upper_s:.1f}s)."
    )
    if args.pilot_only:
        return 0

    t_suite_start = time.perf_counter()

    # 2. G14 Factorial Grid
    g14_tasks = build_g14_tasks(args.seeds)
    g14_rows = run_checkpointed_tasks(
        "G14-Grid",
        g14_tasks,
        _run_model_task,
        ckpt_dir / "g14_runs.jsonl",
        workers=args.workers,
        skip_execution=args.skip_grid,
    )

    # 3. Table 22 T-Sensitivity Sweep
    t22_tasks = build_table22_tasks(args.seeds)
    t22_rows = run_checkpointed_tasks(
        "Table22-T",
        t22_tasks,
        _run_model_task,
        ckpt_dir / "table22_runs.jsonl",
        workers=args.workers,
        skip_execution=False,
    )

    # 4. Section 11 Validation V1-V5
    val_tasks = build_validation_tasks(args.v_seeds)
    val_rows = run_checkpointed_tasks(
        "Validation-V1-V5",
        val_tasks,
        _run_model_task,
        ckpt_dir / "validation_v1_v5.jsonl",
        workers=args.workers,
        skip_execution=False,
    )

    # 5. Section 10 Verification Export
    verif_summary: Dict[str, Any] = {}
    if not args.skip_verification:
        verif_summary = run_section10_verification(
            ckpt_dir=ckpt_dir,
            workers=args.workers,
            skip_execution=False,
        )

    # Export DataFrames & verify zero NaNs
    df_g14 = pd.DataFrame(g14_rows)
    df_t22 = pd.DataFrame(t22_rows)
    df_val = pd.DataFrame(val_rows)

    for name, df in (("g14_raw_runs", df_g14), ("table22_t_sensitivity", df_t22), ("validation_v1_v5", df_val)):
        if not df.empty:
            nan_cnt = int(df.isna().sum().sum())
            if nan_cnt > 0:
                raise RuntimeError(f"Dataset {name} contains {nan_cnt} NaN entries!")
            if not bool(df["conservation_ok"].all()):
                raise RuntimeError(f"Conservation check failed in {name}!")

    if not df_g14.empty:
        g14_csv_cols = [
            "run_key", "grid", "mechanism", "f_IO", "rho_1", "seed",
            "c", "T", "K", "mean_s1", "mean_s2", "mean_d", "arrival_rate",
            "end_time", "warmup_time",
            *PRIMARY_AND_EXPLANATORY_METRICS,
            "total_sent", "total_completed", "total_rejected", "final_in_server",
            "arrivals_in_window", "completed_in_window", "rejected_in_window",
            "conservation_ok", "events_processed", "wall_time",
        ]
        df_g14[g14_csv_cols].to_csv(data_dir / "g14_raw_runs.csv", index=False)
        df_g14_sum, g14_sum_json = aggregate_dataframe(
            df_g14, ["mechanism", "f_IO", "rho_1", "mean_d", "arrival_rate"], PRIMARY_AND_EXPLANATORY_METRICS
        )
        df_g14_sum.to_csv(data_dir / "g14_summary.csv", index=False)
        welch_contrasts = compute_welch_contrasts(df_g14)
    else:
        df_g14_sum, g14_sum_json, welch_contrasts = pd.DataFrame(), [], []

    df_t22.to_csv(data_dir / "table22_t_sensitivity.csv", index=False)
    df_t22_sum, t22_sum_json = aggregate_dataframe(
        df_t22, ["mechanism", "T", "f_IO", "rho_1", "analytical_X_max"], PRIMARY_AND_EXPLANATORY_METRICS
    )

    df_val.to_csv(data_dir / "validation_v1_v5.csv", index=False)
    df_val_sum, val_sum_json = aggregate_dataframe(
        df_val,
        ["scenario", "point_label", "mechanism", "io_dist", "load_pct", "arrival_rate", "T", "K"],
        PRIMARY_AND_EXPLANATORY_METRICS,
    )

    # Generate 5 XML-valid SVG Figures (requires G14, Table 22, and Validation)
    if not df_g14_sum.empty and not df_t22_sum.empty and not df_val_sum.empty:
        svgs = generate_all_svgs(df_g14_sum, df_t22_sum, df_val_sum, fig_dir)
        print(f"Generated and XML-validated {len(svgs)} SVG figures in {fig_dir}.")

    total_wall = time.perf_counter() - t_suite_start
    summary_payload = {
        "metadata": {
            "python_version": os.sys.version.split()[0],
            "numpy_version": np.__version__,
            "scipy_version": stats.scipy.__version__ if hasattr(stats, "scipy") else __import__("scipy").__version__,
            "pandas_version": pd.__version__,
            "workers": args.workers,
            "g14_seeds": args.seeds,
            "validation_seeds": args.v_seeds,
            "base_seed": BASE_SEED,
            "total_suite_wall_s": total_wall,
            "constants_table15": {
                "c": TABLE15_C,
                "EL_c": 1,
                "T": TABLE15_T,
                "K": TABLE15_K,
                "mean_s1_ms": TABLE15_MEAN_S1,
                "mean_s2_ms": TABLE15_MEAN_S2,
                "end_time_ms": G14_END_TIME_MS,
                "warmup_ms": G14_WARMUP_MS,
                "service_dist": "exponential",
                "io_dist": "exponential",
            },
        },
        "pilot": pilot,
        "g14_summary": g14_sum_json,
        "g14_pairwise_contrasts": welch_contrasts,
        "table22_summary": t22_sum_json,
        "validation_v1_v5_summary": val_sum_json,
        "section10_verification": verif_summary,
    }
    (data_dir / "summary.json").write_text(
        json.dumps(summary_payload, indent=2), encoding="utf-8"
    )
    print(f"Exported all datasets to {data_dir} in {total_wall:.2f}s.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
