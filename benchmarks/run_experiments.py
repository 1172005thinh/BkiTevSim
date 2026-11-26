# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""
Reproducible multi-seed experiment runner, statistical analyzer, and pure-Python
SVG chart generator for BkitEvsim (Node.js vs. Bun vs. Java Loom).

Usage:
    python -m benchmarks.run_experiments --seeds 10
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import sys
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
import warnings
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

import numpy as np
import pandas as pd
from scipy import stats

from bkitevsim.runtimes import WorkloadSpec
from scenarios.async_benchmarks import (
    build_blocking_and_pinning,
    build_bursty_saturation,
    build_io_bound_gateway,
    build_mixed_cpu_io,
    run_runtime_scenario,
)
from scenarios.queuing_network_async import run_queuing_network_scenario

RUNTIMES: Tuple[str, ...] = ("nodejs", "bun", "java_loom")

RUNTIME_LABELS: Dict[str, str] = {
    "nodejs": "Node.js",
    "bun": "Bun",
    "java_loom": "Java Loom",
}

RUNTIME_COLORS: Dict[str, str] = {
    "nodejs": "#2563eb",
    "bun": "#ea580c",
    "java_loom": "#16a34a",
}

AGGREGATE_METRICS: Tuple[str, ...] = (
    "throughput_rps",
    "response_mean_ms",
    "response_p95_ms",
    "response_p99_ms",
    "utilization",
    "drop_rate_pct",
    "peak_memory_mb",
    "mean_memory_mb",
    "littles_law_ratio",
    "wait_mean_ms",
    "event_loop_lag_p99_ms",
    "context_switches",
    "pinned_count",
    "libuv_offloads",
    "sojourn_mean_ms",
    "sojourn_p95_ms",
    "sojourn_p99_ms",
    "mean_hops",
    "io_device_util",
    "printer_util",
    "disk_util",
)


@dataclass(frozen=True)
class ReplicationTask:
    """Single deterministic DES replication specification."""

    scenario: str
    factor_name: str
    factor_value: float
    runtime: str
    seed: int


def _build_experiment_tasks(seeds: int) -> List[ReplicationTask]:
    """Enumerate all factorial experiment replications using CRN seeds."""
    # Contiguous CRN seeds (1000..1000+seeds-1) are shared across all three runtimes
    # at each factor point so paired runtime comparisons face identical arrival traces.
    seed_list = [1000 + i for i in range(seeds)]
    sweep_defs: List[Tuple[str, str, Sequence[float]]] = [
        ("io_bound_gateway", "arrival_rate", (200.0, 500.0, 1000.0, 2000.0, 3500.0)),
        ("mixed_cpu_io", "arrival_rate", (100.0, 200.0, 300.0, 450.0, 600.0)),
        ("blocking_and_pinning", "block_pin_prob", (0.0, 0.05, 0.15, 0.30, 0.50)),
        ("bursty_saturation", "max_queue_size", (128.0, 256.0, 512.0)),
        ("queuing_network_async", "arrival_rate", (60.0, 120.0, 180.0, 240.0)),
    ]
    tasks: List[ReplicationTask] = []
    for scenario, factor_name, values in sweep_defs:
        for val in values:
            for runtime in RUNTIMES:
                for seed in seed_list:
                    tasks.append(
                        ReplicationTask(
                            scenario=scenario,
                            factor_name=factor_name,
                            factor_value=float(val),
                            runtime=runtime,
                            seed=seed,
                        )
                    )
    return tasks


def _execute_single_task(task: ReplicationTask) -> Dict[str, Any]:
    """Run one DES replication and normalize output fields with zero NaNs."""
    t0 = time.perf_counter()

    if task.scenario == "queuing_network_async":
        res = run_queuing_network_scenario(
            runtime_name=task.runtime,
            arrival_rate=task.factor_value,
            sim_time=15.0,
            warmup_time=3.0,
            seed=task.seed,
        )
        wall_s = time.perf_counter() - t0
        cpu_stats = res["cpu_stats"]
        return {
            "scenario": task.scenario,
            "factor_name": task.factor_name,
            "factor_value": task.factor_value,
            "runtime": res["runtime"],
            "seed": task.seed,
            "arrivals": int(cpu_stats["arrivals"]),
            "completed": int(res["completed"]),
            "dropped": int(res["dropped"]),
            "throughput_rps": float(res["throughput_rps"]),
            "response_mean_ms": float(cpu_stats["response_mean_ms"]),
            "response_p95_ms": float(cpu_stats["response_p95_ms"]),
            "response_p99_ms": float(cpu_stats["response_p99_ms"]),
            "utilization": float(res["cpu_util"]),
            "drop_rate_pct": float(cpu_stats["drop_rate_pct"]),
            "peak_memory_mb": float(cpu_stats["peak_memory_mb"]),
            "mean_memory_mb": float(cpu_stats["mean_memory_mb"]),
            "littles_law_ratio": float(cpu_stats["littles_law_ratio"]),
            "wait_mean_ms": float(cpu_stats["wait_mean_ms"]),
            "event_loop_lag_p99_ms": float(cpu_stats["event_loop_lag_p99_ms"]),
            "context_switches": int(cpu_stats["context_switches"]),
            "pinned_count": int(cpu_stats["pinned_count"]),
            "libuv_offloads": int(cpu_stats["libuv_offloads"]),
            "sojourn_mean_ms": float(res["sojourn_mean_ms"]),
            "sojourn_p95_ms": float(res["sojourn_p95_ms"]),
            "sojourn_p99_ms": float(res["sojourn_p99_ms"]),
            "mean_hops": float(res["mean_hops"]),
            "io_device_util": float(res["io_device_util"]),
            "printer_util": float(res["printer_util"]),
            "disk_util": float(res["disk_util"]),
            "flow_conserved": bool(res["flow_conserved"]),
            "wall_time_s": wall_s,
        }

    if task.scenario == "io_bound_gateway":
        workload, overrides = build_io_bound_gateway(
            arrival_rate=task.factor_value, sim_time=9.0, warmup_time=1.5
        )
    elif task.scenario == "mixed_cpu_io":
        workload, overrides = build_mixed_cpu_io(
            arrival_rate=task.factor_value, sim_time=10.0, warmup_time=2.0
        )
    elif task.scenario == "blocking_and_pinning":
        workload, overrides = build_blocking_and_pinning(
            block_pin_prob=task.factor_value,
            arrival_rate=300.0,
            sim_time=10.0,
            warmup_time=2.0,
        )
    elif task.scenario == "bursty_saturation":
        workload, overrides = build_bursty_saturation(
            max_queue_size=int(task.factor_value),
            arrival_rate=350.0,
            sim_time=12.0,
            warmup_time=2.0,
        )
    else:
        raise ValueError(f"Unknown scenario '{task.scenario}'")

    res = run_runtime_scenario(
        runtime_name=task.runtime,
        workload=workload,
        config_overrides=overrides,
        seed=task.seed,
    )
    wall_s = time.perf_counter() - t0
    return {
        "scenario": task.scenario,
        "factor_name": task.factor_name,
        "factor_value": task.factor_value,
        "runtime": res["runtime"],
        "seed": task.seed,
        "arrivals": int(res["arrivals"]),
        "completed": int(res["completed"]),
        "dropped": int(res["dropped"]),
        "throughput_rps": float(res["throughput_rps"]),
        "response_mean_ms": float(res["response_mean_ms"]),
        "response_p95_ms": float(res["response_p95_ms"]),
        "response_p99_ms": float(res["response_p99_ms"]),
        "utilization": float(res["utilization"]),
        "drop_rate_pct": float(res["drop_rate_pct"]),
        "peak_memory_mb": float(res["peak_memory_mb"]),
        "mean_memory_mb": float(res["mean_memory_mb"]),
        "littles_law_ratio": float(res["littles_law_ratio"]),
        "wait_mean_ms": float(res["wait_mean_ms"]),
        "event_loop_lag_p99_ms": float(res["event_loop_lag_p99_ms"]),
        "context_switches": int(res["context_switches"]),
        "pinned_count": int(res["pinned_count"]),
        "libuv_offloads": int(res["libuv_offloads"]),
        "sojourn_mean_ms": float(res["response_mean_ms"]),
        "sojourn_p95_ms": float(res["response_p95_ms"]),
        "sojourn_p99_ms": float(res["response_p99_ms"]),
        "mean_hops": 1.0,
        "io_device_util": 0.0,
        "printer_util": 0.0,
        "disk_util": 0.0,
        "flow_conserved": True,
        "wall_time_s": wall_s,
    }


def _erlang_c_wq_ms(lam: float, mu: float, c: int) -> float:
    """Exact steady-state M/M/c waiting time in queue W_q in milliseconds."""
    a = lam / mu
    rho = a / c
    sum_terms = sum((a ** k) / math.factorial(k) for k in range(c))
    last_term = (a ** c) / (math.factorial(c) * (1.0 - rho))
    p0 = 1.0 / (sum_terms + last_term)
    c_prob = last_term * p0
    return (c_prob / (c * mu - lam)) * 1000.0


def _run_analytical_job(spec: Tuple[str, str, int]) -> Dict[str, Any]:
    """Execute one analytical baseline validation replication."""
    model_name, runtime_name, seed = spec
    if model_name == "M/M/1":
        workload = WorkloadSpec(
            arrival_rate=80.0,
            sim_time=400.0,
            warmup_time=40.0,
            cpu_before_ms=10.0,
            io_wait_ms=0.0,
            cpu_after_ms=0.0,
        )
        overrides = {
            "dispatch_overhead_ms": 0.0,
            "ctx_switch_overhead_ms": 0.0,
            "cpu_speed_factor": 1.0,
        }
    elif model_name == "M/M/c":
        workload = WorkloadSpec(
            arrival_rate=300.0,
            sim_time=180.0,
            warmup_time=20.0,
            cpu_before_ms=10.0,
            io_wait_ms=0.0,
            cpu_after_ms=0.0,
        )
        overrides = {
            "num_cores": 4,
            "dispatch_overhead_ms": 0.0,
            "ctx_switch_overhead_ms": 0.0,
            "cpu_speed_factor": 1.0,
            "num_kernel_threads": 4,
            "num_carriers": 4,
        }
    elif model_name == "M/M/1/K":
        workload = WorkloadSpec(
            arrival_rate=90.0,
            sim_time=250.0,
            warmup_time=30.0,
            cpu_before_ms=10.0,
            io_wait_ms=0.0,
            cpu_after_ms=0.0,
        )
        overrides = {
            "max_queue_size": 5,
            "dispatch_overhead_ms": 0.0,
            "ctx_switch_overhead_ms": 0.0,
            "cpu_speed_factor": 1.0,
        }
    else:
        raise ValueError(f"Unknown analytical model '{model_name}'")

    res = run_runtime_scenario(
        runtime_name=runtime_name,
        workload=workload,
        config_overrides=overrides,
        seed=seed,
    )
    res["model_name"] = model_name
    return res


def _compute_analytical_baselines(
    seeds: int,
    pool: Optional[ProcessPoolExecutor] = None,
) -> List[Dict[str, Any]]:
    """Verify M/M/1, M/M/c (Erlang-C), and M/M/1/K baselines against closed-form formulas."""
    n_rep = min(seeds, 10)
    seed_list = [2000 + i for i in range(n_rep)]
    jobs: List[Tuple[str, str, int]] = []
    for s in seed_list:
        jobs.append(("M/M/1", "nodejs", s))
        jobs.append(("M/M/c", "bun", s))
        jobs.append(("M/M/c", "java_loom", s))
        jobs.append(("M/M/1/K", "nodejs", s))

    if pool is None:
        raw = [_run_analytical_job(j) for j in jobs]
    else:
        raw = list(pool.map(_run_analytical_job, jobs, chunksize=2))

    def _agg(values: Sequence[float]) -> Tuple[float, float]:
        arr = np.asarray(values, dtype=np.float64)
        mean_v = float(np.mean(arr))
        if arr.size <= 1:
            return mean_v, 0.0
        std_v = float(np.std(arr, ddof=1))
        ci = float(stats.t.ppf(0.975, df=arr.size - 1) * std_v / math.sqrt(arr.size))
        return mean_v, ci

    baselines: List[Dict[str, Any]] = []

    # 1. M/M/1 (lam=80, mu=100, rho=0.80)
    mm1_runs = [r for r in raw if r["model_name"] == "M/M/1"]
    exact_w_ms = (1.0 / (100.0 - 80.0)) * 1000.0
    exact_l = 0.80 / (1.0 - 0.80)
    sim_w, ci_w = _agg([r["response_mean_ms"] for r in mm1_runs])
    sim_l, ci_l = _agg([r["avg_in_system"] for r in mm1_runs])
    sim_rho, ci_rho = _agg([r["utilization"] for r in mm1_runs])
    baselines.append(
        {
            "model": "M/M/1 (lam=80, mu=100)",
            "runtime": "nodejs",
            "replications": len(mm1_runs),
            "metric": "response_mean_ms",
            "theoretical": exact_w_ms,
            "simulated_mean": sim_w,
            "ci95_half": ci_w,
            "rel_error_pct": abs(sim_w - exact_w_ms) / exact_w_ms * 100.0,
            "extra": {
                "L_theoretical": exact_l,
                "L_sim_mean": sim_l,
                "L_ci95": ci_l,
                "rho_theoretical": 0.80,
                "rho_sim_mean": sim_rho,
                "rho_ci95": ci_rho,
            },
        }
    )

    # 2. M/M/c Erlang-C (c=4, lam=300, mu=100, rho=0.75)
    exact_wq_ms = _erlang_c_wq_ms(300.0, 100.0, 4)
    for rt in ("bun", "java_loom"):
        mmc_runs = [r for r in raw if r["model_name"] == "M/M/c" and r["runtime"] == rt]
        sim_wq, ci_wq = _agg([r["wait_mean_ms"] for r in mmc_runs])
        sim_u, ci_u = _agg([r["utilization"] for r in mmc_runs])
        baselines.append(
            {
                "model": "M/M/4 Erlang-C (lam=300, mu=100)",
                "runtime": rt,
                "replications": len(mmc_runs),
                "metric": "wait_mean_ms",
                "theoretical": exact_wq_ms,
                "simulated_mean": sim_wq,
                "ci95_half": ci_wq,
                "rel_error_pct": abs(sim_wq - exact_wq_ms) / exact_wq_ms * 100.0,
                "extra": {
                    "rho_theoretical": 0.75,
                    "rho_sim_mean": sim_u,
                    "rho_ci95": ci_u,
                },
            }
        )

    # 3. M/M/1/K (lam=90, mu=100, K=5)
    mm1k_runs = [r for r in raw if r["model_name"] == "M/M/1/K"]
    rho_k = 0.90
    exact_pk_pct = ((1.0 - rho_k) * (rho_k ** 5)) / (1.0 - (rho_k ** 6)) * 100.0
    sim_pk, ci_pk = _agg([r["drop_rate_pct"] for r in mm1k_runs])
    baselines.append(
        {
            "model": "M/M/1/5 (lam=90, mu=100, K=5)",
            "runtime": "nodejs",
            "replications": len(mm1k_runs),
            "metric": "drop_rate_pct",
            "theoretical": exact_pk_pct,
            "simulated_mean": sim_pk,
            "ci95_half": ci_pk,
            "rel_error_pct": abs(sim_pk - exact_pk_pct) / exact_pk_pct * 100.0,
            "extra": {"abs_diff_pct_pts": abs(sim_pk - exact_pk_pct)},
        }
    )

    return baselines


def _summarize_dataframe(raw_df: pd.DataFrame) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Aggregate raw replication rows into mean, std, and 95% Student's-t CI half-widths."""
    group_cols = ["scenario", "factor_name", "factor_value", "runtime"]
    grouped = raw_df.groupby(group_cols, sort=False)

    summary_rows: List[Dict[str, Any]] = []
    nested_scenarios: Dict[str, List[Dict[str, Any]]] = {}

    # Preserve scenario & factor order cleanly
    point_buckets: Dict[Tuple[str, str, float], Dict[str, Dict[str, Dict[str, float]]]] = {}

    for (scenario, factor_name, factor_value, runtime), grp in grouped:
        n = len(grp)
        # Two-sided 95% Student's-t critical value (df = n - 1) for finite-replication CIs
        t_crit = float(stats.t.ppf(0.975, df=n - 1)) if n > 1 else 0.0
        row: Dict[str, Any] = {
            "scenario": scenario,
            "factor_name": factor_name,
            "factor_value": float(factor_value),
            "runtime": runtime,
            "n_seeds": int(n),
            "flow_conserved_all": bool(grp["flow_conserved"].all()),
        }
        rt_metrics: Dict[str, Dict[str, float]] = {}

        for m in AGGREGATE_METRICS:
            vals = grp[m].to_numpy(dtype=np.float64)
            mean_val = float(np.mean(vals))
            std_val = float(np.std(vals, ddof=1)) if n > 1 else 0.0
            ci95_val = (t_crit * std_val / math.sqrt(n)) if n > 1 else 0.0
            row[f"{m}_mean"] = mean_val
            row[f"{m}_std"] = std_val
            row[f"{m}_ci95"] = ci95_val
            rt_metrics[m] = {"mean": mean_val, "std": std_val, "ci95": ci95_val}

        summary_rows.append(row)
        key = (str(scenario), str(factor_name), float(factor_value))
        point_buckets.setdefault(key, {})[str(runtime)] = rt_metrics

    for (scenario, factor_name, factor_value), runtimes_dict in point_buckets.items():
        nested_scenarios.setdefault(scenario, []).append(
            {
                "factor_name": factor_name,
                "factor_value": factor_value,
                "runtimes": runtimes_dict,
            }
        )

    summary_df = pd.DataFrame(summary_rows)
    return summary_df, nested_scenarios


def _welch_pair(a: np.ndarray, b: np.ndarray) -> Dict[str, Any]:
    """Run Welch's two-sample t-test handling zero-variance arrays cleanly."""
    mean_a = float(np.mean(a))
    mean_b = float(np.mean(b))
    diff = mean_a - mean_b
    std_a = float(np.std(a, ddof=1)) if a.size > 1 else 0.0
    std_b = float(np.std(b, ddof=1)) if b.size > 1 else 0.0

    if std_a <= 1e-12 and std_b <= 1e-12:
        # Guard degenerate zero-variance pairs (e.g., 0% drops across all seeds)
        # where scipy.stats.ttest_ind would otherwise emit NaN due to 0/0.
        if math.isclose(mean_a, mean_b, rel_tol=1e-12, abs_tol=1e-12):
            return {
                "mean_a": mean_a,
                "mean_b": mean_b,
                "diff_a_minus_b": 0.0,
                "t_stat": 0.0,
                "p_value": 1.0,
                "significant_p05": False,
            }
        return {
            "mean_a": mean_a,
            "mean_b": mean_b,
            "diff_a_minus_b": diff,
            "t_stat": math.copysign(1e9, diff),
            "p_value": 0.0,
            "significant_p05": True,
        }

    if np.ptp(a) <= 1e-12:
        a = np.full_like(a, mean_a)
    if np.ptp(b) <= 1e-12:
        b = np.full_like(b, mean_b)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        t_stat, p_val = stats.ttest_ind(a, b, equal_var=False)
    t_f = 0.0 if np.isnan(t_stat) else float(t_stat)
    p_f = 1.0 if np.isnan(p_val) else float(p_val)
    return {
        "mean_a": mean_a,
        "mean_b": mean_b,
        "diff_a_minus_b": diff,
        "t_stat": t_f,
        "p_value": p_f,
        "significant_p05": bool(p_f < 0.05),
    }


def _compute_welch_ttests(raw_df: pd.DataFrame) -> List[Dict[str, Any]]:
    """Compute pairwise Welch's t-tests on key representative operating points."""
    targets: List[Tuple[str, float, Tuple[str, ...]]] = [
        ("io_bound_gateway", 2000.0, ("throughput_rps", "response_p99_ms", "utilization", "peak_memory_mb")),
        ("io_bound_gateway", 3500.0, ("throughput_rps", "response_p99_ms", "utilization", "peak_memory_mb")),
        ("mixed_cpu_io", 300.0, ("throughput_rps", "response_mean_ms", "response_p99_ms", "utilization")),
        ("blocking_and_pinning", 0.30, ("throughput_rps", "response_p99_ms", "utilization")),
        ("bursty_saturation", 256.0, ("drop_rate_pct", "response_p99_ms", "peak_memory_mb")),
        ("queuing_network_async", 180.0, ("throughput_rps", "sojourn_mean_ms", "sojourn_p99_ms", "utilization")),
    ]
    pairs = (("bun", "nodejs"), ("java_loom", "bun"), ("java_loom", "nodejs"))

    results: List[Dict[str, Any]] = []
    for scenario, fval, metrics in targets:
        sub = raw_df[(raw_df["scenario"] == scenario) & (raw_df["factor_value"] == fval)]
        for metric in metrics:
            for rt_a, rt_b in pairs:
                arr_a = sub[sub["runtime"] == rt_a][metric].to_numpy(dtype=np.float64)
                arr_b = sub[sub["runtime"] == rt_b][metric].to_numpy(dtype=np.float64)
                test_res = _welch_pair(arr_a, arr_b)
                results.append(
                    {
                        "scenario": scenario,
                        "factor_value": fval,
                        "metric": metric,
                        "comparison": f"{rt_a}_vs_{rt_b}",
                        **test_res,
                    }
                )
    return results


# ---------------------------------------------------------------------------
# Pure-Python SVG Charting Primitives
# ---------------------------------------------------------------------------

def _nice_ticks(vmin: float, vmax: float, count: int = 5) -> Tuple[float, float, List[float]]:
    """Compute clean human-readable linear axis bounds and ticks."""
    if vmax <= vmin:
        vmax = vmin + 1.0
    span = vmax - vmin
    raw_step = span / max(1, count - 1)
    mag = 10.0 ** math.floor(math.log10(raw_step))
    norm = raw_step / mag
    if norm <= 1.0:
        step = 1.0 * mag
    elif norm <= 2.0:
        step = 2.0 * mag
    elif norm <= 2.5:
        step = 2.5 * mag
    elif norm <= 5.0:
        step = 5.0 * mag
    else:
        step = 10.0 * mag

    lo = math.floor(vmin / step) * step
    hi = math.ceil(vmax / step) * step
    ticks: List[float] = []
    cur = lo
    while cur <= hi + step * 1e-6:
        ticks.append(round(cur, 8))
        cur += step
    return lo, hi, ticks


def _fmt_num(val: float) -> str:
    """Format tick/annotation numbers compactly."""
    if abs(val) >= 1000:
        return f"{val:,.0f}"
    if abs(val) >= 100 or math.isclose(val, round(val), abs_tol=1e-6):
        return f"{val:.0f}"
    if abs(val) >= 10:
        return f"{val:.1f}"
    return f"{val:.2f}"


class _SvgCanvas:
    """Lightweight standalone XML SVG builder."""

    def __init__(self, width: int = 960, height: int = 440) -> None:
        self.width = width
        self.height = height
        self.elements: List[str] = []

    def add(self, raw_xml: str) -> None:
        self.elements.append(raw_xml)

    def rect(self, x: float, y: float, w: float, h: float, **attrs: Any) -> None:
        attr_str = " ".join(f'{k.replace("_", "-")}="{escape(str(v))}"' for k, v in attrs.items())
        self.add(f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" {attr_str}/>')

    def line(self, x1: float, y1: float, x2: float, y2: float, **attrs: Any) -> None:
        attr_str = " ".join(f'{k.replace("_", "-")}="{escape(str(v))}"' for k, v in attrs.items())
        self.add(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" {attr_str}/>')

    def polyline(self, pts: Sequence[Tuple[float, float]], **attrs: Any) -> None:
        pts_str = " ".join(f"{x:.2f},{y:.2f}" for x, y in pts)
        attr_str = " ".join(f'{k.replace("_", "-")}="{escape(str(v))}"' for k, v in attrs.items())
        self.add(f'<polyline fill="none" points="{pts_str}" {attr_str}/>')

    def circle(self, cx: float, cy: float, r: float, **attrs: Any) -> None:
        attr_str = " ".join(f'{k.replace("_", "-")}="{escape(str(v))}"' for k, v in attrs.items())
        self.add(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{r:.2f}" {attr_str}/>')

    def text(self, x: float, y: float, content: str, **attrs: Any) -> None:
        attr_str = " ".join(f'{k.replace("_", "-")}="{escape(str(v))}"' for k, v in attrs.items())
        self.add(f'<text x="{x:.2f}" y="{y:.2f}" {attr_str}>{escape(content)}</text>')

    def render(self) -> str:
        body = "\n  ".join(self.elements)
        return (
            f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}" '
            f'height="{self.height}" viewBox="0 0 {self.width} {self.height}" '
            f'font-family="Segoe UI, Inter, Arial, sans-serif">\n'
            f'  {body}\n'
            f'</svg>\n'
        )


def _draw_header_and_legend(
    svg: _SvgCanvas,
    title: str,
    subtitle: str,
    legend_items: Sequence[Tuple[str, str, Optional[str]]],
) -> None:
    """Draw white background, main title, subtitle, and top-centered legend."""
    svg.rect(0, 0, svg.width, svg.height, fill="#ffffff")
    svg.text(svg.width / 2, 26, title, text_anchor="middle", font_size="16", font_weight="700", fill="#0f172a")
    svg.text(svg.width / 2, 44, subtitle, text_anchor="middle", font_size="11.5", fill="#475569")

    item_w = 135
    total_w = len(legend_items) * item_w
    start_x = (svg.width - total_w) / 2
    y = 64
    for idx, (label, color, dash) in enumerate(legend_items):
        lx = start_x + idx * item_w
        if dash:
            svg.line(lx, y, lx + 20, y, stroke=color, stroke_width="2.5", stroke_dasharray=dash)
        else:
            svg.line(lx, y, lx + 20, y, stroke=color, stroke_width="2.5")
            svg.circle(lx + 10, y, 3.5, fill=color)
        svg.text(lx + 26, y + 4, label, font_size="11.5", font_weight="600", fill="#1e293b")


def _plot_line_panel(
    svg: _SvgCanvas,
    box: Tuple[float, float, float, float],
    panel_title: str,
    x_label: str,
    y_label: str,
    x_vals: Sequence[float],
    series: Sequence[Dict[str, Any]],
    *,
    log_y: bool = False,
    y_min_zero: bool = True,
    ref_line: Optional[Tuple[Sequence[Tuple[float, float]], str, str]] = None,
) -> None:
    """Draw a Cartesian line chart panel with optional 95% CI error bars and log-y scale."""
    px, py, pw, ph = box
    x_lo, x_hi = min(x_vals), max(x_vals)
    if x_hi <= x_lo:
        x_hi = x_lo + 1.0

    # Gather y bounds
    all_y: List[float] = []
    for s in series:
        for yv, ci in zip(s["y"], s.get("ci", [0.0] * len(s["y"]))):
            all_y.append(yv + ci)
            if not log_y:
                all_y.append(max(0.0, yv - ci) if y_min_zero else (yv - ci))
            elif yv > 0:
                all_y.append(max(yv * 0.6, yv - ci) if yv > ci else yv)

    if ref_line is not None:
        for _, ry in ref_line[0]:
            if not log_y or ry > 0:
                all_y.append(ry)

    if log_y:
        pos_vals = [v for v in all_y if v > 0]
        raw_min = min(pos_vals) if pos_vals else 1.0
        raw_max = max(pos_vals) if pos_vals else 10.0
        exp_lo = math.floor(math.log10(raw_min))
        exp_hi = math.ceil(math.log10(raw_max))
        if exp_hi <= exp_lo:
            exp_hi = exp_lo + 1
        y_ticks = [10.0 ** e for e in range(exp_lo, exp_hi + 1)]
        y_lo_val = float(exp_lo)
        y_hi_val = float(exp_hi)

        def map_y(val: float) -> float:
            # SVG y-axis grows downward from top (py) to bottom (py + ph),
            # so normalized fraction frac in [0, 1] is inverted from (py + ph).
            lv = math.log10(max(val, 10.0 ** exp_lo))
            frac = (lv - y_lo_val) / (y_hi_val - y_lo_val)
            return py + ph - frac * ph
    else:
        raw_min = 0.0 if y_min_zero else min(all_y)
        raw_max = max(all_y) * 1.08 if all_y else 1.0
        y_lo_val, y_hi_val, y_ticks = _nice_ticks(raw_min, raw_max, count=5)

        def map_y(val: float) -> float:
            # Invert data-space fraction for downward-growing SVG y coordinates
            frac = (val - y_lo_val) / (y_hi_val - y_lo_val)
            return py + ph - frac * ph

    def map_x(val: float) -> float:
        # Linearly project domain [x_lo, x_hi] onto SVG panel [px, px + pw]
        return px + ((val - x_lo) / (x_hi - x_lo)) * pw

    # Panel title and border
    svg.text(px + pw / 2, py - 10, panel_title, text_anchor="middle", font_size="12.5", font_weight="700", fill="#0f172a")
    svg.rect(px, py, pw, ph, fill="#f8fafc", stroke="#cbd5e1", stroke_width="1")

    # Horizontal gridlines & y-ticks
    for tv in y_ticks:
        ty = map_y(tv)
        svg.line(px, ty, px + pw, ty, stroke="#e2e8f0", stroke_width="1")
        label = f"{tv:g}" if log_y else _fmt_num(tv)
        svg.text(px - 7, ty + 4, label, text_anchor="end", font_size="10.5", fill="#475569")

    # Vertical gridlines & x-ticks at exact sweep points
    for xv in x_vals:
        tx = map_x(xv)
        svg.line(tx, py, tx, py + ph, stroke="#e2e8f0", stroke_width="1")
        svg.text(tx, py + ph + 16, _fmt_num(xv), text_anchor="middle", font_size="10.5", fill="#475569")

    # Axes
    svg.line(px, py + ph, px + pw, py + ph, stroke="#334155", stroke_width="1.4")
    svg.line(px, py, px, py + ph, stroke="#334155", stroke_width="1.4")

    # Reference line (e.g., ideal y=x throughput)
    if ref_line is not None:
        ref_pts, ref_color, ref_label = ref_line
        mapped = [(map_x(rx), map_y(ry)) for rx, ry in ref_pts]
        svg.polyline(mapped, stroke=ref_color, stroke_width="1.5", stroke_dasharray="5,4")
        lx, ly = mapped[-1]
        svg.text(lx - 4, min(py + 14, ly + 12), ref_label, text_anchor="end", font_size="9.5", fill=ref_color)

    # Data series + CI bars
    for s in series:
        color = s["color"]
        dash = s.get("dash")
        cis = s.get("ci", [0.0] * len(x_vals))
        pts = [(map_x(xv), map_y(yv)) for xv, yv in zip(x_vals, s["y"])]

        # Draw error bars first
        for xv, yv, ci in zip(x_vals, s["y"], cis):
            if ci > 0.0:
                cx = map_x(xv)
                y_top = map_y(yv + ci)
                y_bot = map_y(max(1e-6 if log_y else y_lo_val, yv - ci))
                svg.line(cx, y_top, cx, y_bot, stroke=color, stroke_width="1.3", opacity="0.8")
                svg.line(cx - 3.5, y_top, cx + 3.5, y_top, stroke=color, stroke_width="1.3", opacity="0.8")
                svg.line(cx - 3.5, y_bot, cx + 3.5, y_bot, stroke=color, stroke_width="1.3", opacity="0.8")

        line_attrs: Dict[str, Any] = {"stroke": color, "stroke_width": s.get("width", 2.3)}
        if dash:
            line_attrs["stroke_dasharray"] = dash
        svg.polyline(pts, **line_attrs)

        if not s.get("hide_markers", False):
            for cx, cy in pts:
                svg.circle(cx, cy, 3.6, fill=color, stroke="#ffffff", stroke_width="1.0")

    # Axis labels
    svg.text(px + pw / 2, py + ph + 36, x_label, text_anchor="middle", font_size="11.5", font_weight="600", fill="#1e293b")
    ycx = px - 46
    ycy = py + ph / 2
    svg.text(ycx, ycy, y_label, text_anchor="middle", font_size="11.5", font_weight="600", fill="#1e293b", transform=f"rotate(-90 {ycx:.2f} {ycy:.2f})")


def _plot_grouped_bar_panel(
    svg: _SvgCanvas,
    box: Tuple[float, float, float, float],
    panel_title: str,
    x_label: str,
    y_label: str,
    categories: Sequence[str],
    bars_by_runtime: Dict[str, Tuple[Sequence[float], Sequence[float]]],
) -> None:
    """Draw a grouped bar chart panel across Node.js, Bun, and Java Loom with 95% CI bars."""
    px, py, pw, ph = box
    all_hi = [
        yv + ci
        for rt in RUNTIMES
        for yv, ci in zip(bars_by_runtime[rt][0], bars_by_runtime[rt][1])
    ]
    y_lo, y_hi, y_ticks = _nice_ticks(0.0, max(all_hi) * 1.15, count=5)

    def map_y(val: float) -> float:
        return py + ph - ((val - y_lo) / (y_hi - y_lo)) * ph

    svg.text(px + pw / 2, py - 10, panel_title, text_anchor="middle", font_size="12.5", font_weight="700", fill="#0f172a")
    svg.rect(px, py, pw, ph, fill="#f8fafc", stroke="#cbd5e1", stroke_width="1")

    for tv in y_ticks:
        ty = map_y(tv)
        svg.line(px, ty, px + pw, ty, stroke="#e2e8f0", stroke_width="1")
        svg.text(px - 7, ty + 4, _fmt_num(tv), text_anchor="end", font_size="10.5", fill="#475569")

    n_cat = len(categories)
    group_w = pw / n_cat
    bar_w = min(28.0, group_w * 0.22)
    offsets = [-bar_w * 1.15, 0.0, bar_w * 1.15]

    for ci_idx, cat in enumerate(categories):
        gx = px + (ci_idx + 0.5) * group_w
        svg.text(gx, py + ph + 16, cat, text_anchor="middle", font_size="10.5", fill="#475569")

        for rt_idx, rt in enumerate(RUNTIMES):
            val = bars_by_runtime[rt][0][ci_idx]
            ci = bars_by_runtime[rt][1][ci_idx]
            color = RUNTIME_COLORS[rt]
            bx = gx + offsets[rt_idx] - bar_w / 2
            by = map_y(val)
            bh = (py + ph) - by
            svg.rect(bx, by, bar_w, max(0.0, bh), fill=color, opacity="0.9")

            if ci > 0.0:
                cx = bx + bar_w / 2
                y_top = map_y(val + ci)
                y_bot = map_y(max(0.0, val - ci))
                svg.line(cx, y_top, cx, y_bot, stroke="#0f172a", stroke_width="1.2")
                svg.line(cx - 3, y_top, cx + 3, y_top, stroke="#0f172a", stroke_width="1.2")
                svg.line(cx - 3, y_bot, cx + 3, y_bot, stroke="#0f172a", stroke_width="1.2")

            svg.text(
                bx + bar_w / 2,
                map_y(val + ci) - 4,
                _fmt_num(val),
                text_anchor="middle",
                font_size="8.8",
                font_weight="600",
                fill="#1e293b",
            )

    svg.line(px, py + ph, px + pw, py + ph, stroke="#334155", stroke_width="1.4")
    svg.line(px, py, px, py + ph, stroke="#334155", stroke_width="1.4")
    svg.text(px + pw / 2, py + ph + 36, x_label, text_anchor="middle", font_size="11.5", font_weight="600", fill="#1e293b")
    ycx = px - 46
    ycy = py + ph / 2
    svg.text(ycx, ycy, y_label, text_anchor="middle", font_size="11.5", font_weight="600", fill="#1e293b", transform=f"rotate(-90 {ycx:.2f} {ycy:.2f})")


def _extract_series(
    nested: Dict[str, List[Dict[str, Any]]],
    scenario: str,
    metric: str,
) -> Tuple[List[float], Dict[str, Tuple[List[float], List[float]]]]:
    """Extract sorted factor values and per-runtime (means, ci95s) lists."""
    points = sorted(nested[scenario], key=lambda item: item["factor_value"])
    x_vals = [float(p["factor_value"]) for p in points]
    by_rt: Dict[str, Tuple[List[float], List[float]]] = {}
    for rt in RUNTIMES:
        means = [float(p["runtimes"][rt][metric]["mean"]) for p in points]
        cis = [float(p["runtimes"][rt][metric]["ci95"]) for p in points]
        by_rt[rt] = (means, cis)
    return x_vals, by_rt


def _generate_figures(nested: Dict[str, List[Dict[str, Any]]], figures_dir: Path, seeds: int) -> List[Path]:
    """Generate all 5 standalone SVG charts in report/figures/."""
    figures_dir.mkdir(parents=True, exist_ok=True)
    left_box = (78.0, 106.0, 365.0, 275.0)
    right_box = (552.0, 106.0, 365.0, 275.0)
    rt_legend = [(RUNTIME_LABELS[rt], RUNTIME_COLORS[rt], None) for rt in RUNTIMES]
    written: List[Path] = []

    # Figure 1: Scenario 1 — I/O-Bound Gateway
    x1, tput1 = _extract_series(nested, "io_bound_gateway", "throughput_rps")
    _, p99_1 = _extract_series(nested, "io_bound_gateway", "response_p99_ms")
    svg1 = _SvgCanvas()
    _draw_header_and_legend(
        svg1,
        "Scenario 1: High-Concurrency I/O-Bound Gateway",
        f"Mean and 95% Student's-t CI (n={seeds} CRN seeds, sim_time=9s, warmup=1.5s, io_wait=25ms)",
        rt_legend + [("Ideal y = x", "#64748b", "5,4")],
    )
    _plot_line_panel(
        svg1,
        left_box,
        "Throughput vs. Offered Load",
        "Offered Arrival Rate (req/s)",
        "Throughput (req/s)",
        x1,
        [{"color": RUNTIME_COLORS[rt], "y": tput1[rt][0], "ci": tput1[rt][1]} for rt in RUNTIMES],
        ref_line=([(x, x) for x in x1], "#64748b", "y=x"),
    )
    max_p99_1 = max(max(p99_1[rt][0]) for rt in RUNTIMES)
    min_p99_1 = min(min(p99_1[rt][0]) for rt in RUNTIMES)
    _plot_line_panel(
        svg1,
        right_box,
        "p99 Tail Latency vs. Offered Load",
        "Offered Arrival Rate (req/s)",
        "p99 Response Time (ms)",
        x1,
        [{"color": RUNTIME_COLORS[rt], "y": p99_1[rt][0], "ci": p99_1[rt][1]} for rt in RUNTIMES],
        log_y=(max_p99_1 / max(min_p99_1, 1.0)) > 8.0,
    )
    p1 = figures_dir / "fig1_io_gateway.svg"
    p1.write_text(svg1.render(), encoding="utf-8")
    written.append(p1)

    # Figure 2: Scenario 2 — Mixed CPU + Async I/O
    x2, mean2 = _extract_series(nested, "mixed_cpu_io", "response_mean_ms")
    _, p99_2 = _extract_series(nested, "mixed_cpu_io", "response_p99_ms")
    _, util2 = _extract_series(nested, "mixed_cpu_io", "utilization")
    svg2 = _SvgCanvas()
    _draw_header_and_legend(
        svg2,
        "Scenario 2: Mixed CPU + Async I/O Pipeline",
        f"Solid = p99 latency, Dashed = mean latency (n={seeds} CRN seeds, cpu=4.0ms, io=15ms)",
        rt_legend,
    )
    lat_series_2: List[Dict[str, Any]] = []
    for rt in RUNTIMES:
        lat_series_2.append({"color": RUNTIME_COLORS[rt], "y": p99_2[rt][0], "ci": p99_2[rt][1]})
        lat_series_2.append({"color": RUNTIME_COLORS[rt], "y": mean2[rt][0], "dash": "5,4", "width": 1.8, "hide_markers": True})
    max_p99_2 = max(max(p99_2[rt][0]) for rt in RUNTIMES)
    min_mean_2 = min(min(mean2[rt][0]) for rt in RUNTIMES)
    _plot_line_panel(
        svg2,
        left_box,
        "Mean (dashed) & p99 (solid) Response Time",
        "Arrival Rate (req/s)",
        "Response Time (ms)",
        x2,
        lat_series_2,
        log_y=(max_p99_2 / max(min_mean_2, 1.0)) > 8.0,
    )
    _plot_line_panel(
        svg2,
        right_box,
        "Event-Loop / Core Utilization",
        "Arrival Rate (req/s)",
        "Utilization (rho)",
        x2,
        [{"color": RUNTIME_COLORS[rt], "y": util2[rt][0], "ci": util2[rt][1]} for rt in RUNTIMES],
    )
    p2 = figures_dir / "fig2_mixed_cpu_io.svg"
    p2.write_text(svg2.render(), encoding="utf-8")
    written.append(p2)

    # Figure 3: Scenario 3 — Blocking Syscalls & Carrier Pinning
    x3, p99_3 = _extract_series(nested, "blocking_and_pinning", "response_p99_ms")
    _, util3 = _extract_series(nested, "blocking_and_pinning", "utilization")
    svg3 = _SvgCanvas()
    _draw_header_and_legend(
        svg3,
        "Scenario 3: Blocking Syscall & Carrier-Pinning Stress",
        f"Mean and 95% CI vs. blocking/pinning probability p (n={seeds} CRN seeds, lambda=300 req/s)",
        rt_legend,
    )
    max_p99_3 = max(max(p99_3[rt][0]) for rt in RUNTIMES)
    min_p99_3 = min(min(p99_3[rt][0]) for rt in RUNTIMES)
    _plot_line_panel(
        svg3,
        left_box,
        "p99 Latency vs. Blocking / Pinning Probability",
        "Blocking / Pinning Probability (p)",
        "p99 Response Time (ms)",
        x3,
        [{"color": RUNTIME_COLORS[rt], "y": p99_3[rt][0], "ci": p99_3[rt][1]} for rt in RUNTIMES],
        log_y=(max_p99_3 / max(min_p99_3, 1.0)) > 8.0,
    )
    _plot_line_panel(
        svg3,
        right_box,
        "Core / Carrier Utilization vs. p",
        "Blocking / Pinning Probability (p)",
        "Utilization (rho)",
        x3,
        [{"color": RUNTIME_COLORS[rt], "y": util3[rt][0], "ci": util3[rt][1]} for rt in RUNTIMES],
    )
    p3 = figures_dir / "fig3_blocking_pinning.svg"
    p3.write_text(svg3.render(), encoding="utf-8")
    written.append(p3)

    # Figure 4: Scenario 4 — MMPP Bursty Saturation & Memory
    x4, drop4 = _extract_series(nested, "bursty_saturation", "drop_rate_pct")
    _, mem4 = _extract_series(nested, "bursty_saturation", "peak_memory_mb")
    cats4 = [f"K = {int(v)}" for v in x4]
    svg4 = _SvgCanvas()
    _draw_header_and_legend(
        svg4,
        "Scenario 4: MMPP Bursty Traffic Saturation & Memory",
        f"Grouped means with 95% CI bars (n={seeds} CRN seeds, lambda=350 rps, 5x burst)",
        rt_legend,
    )
    _plot_grouped_bar_panel(
        svg4,
        left_box,
        "Admission Drop Rate Across Buffer Sizes",
        "Maximum In-System Capacity (K)",
        "Drop Rate (%)",
        cats4,
        drop4,
    )
    _plot_grouped_bar_panel(
        svg4,
        right_box,
        "Peak Memory Footprint Across Buffer Sizes",
        "Maximum In-System Capacity (K)",
        "Peak Memory (MiB)",
        cats4,
        mem4,
    )
    p4 = figures_dir / "fig4_bursty_saturation.svg"
    p4.write_text(svg4.render(), encoding="utf-8")
    written.append(p4)

    # Figure 5: Scenario 5 — Figure 1 Multi-Stage Queuing Network
    x5, smean5 = _extract_series(nested, "queuing_network_async", "sojourn_mean_ms")
    _, sp99_5 = _extract_series(nested, "queuing_network_async", "sojourn_p99_ms")
    _, cpu_u5 = _extract_series(nested, "queuing_network_async", "utilization")
    _, io_u5 = _extract_series(nested, "queuing_network_async", "io_device_util")
    _, prn_u5 = _extract_series(nested, "queuing_network_async", "printer_util")
    _, dsk_u5 = _extract_series(nested, "queuing_network_async", "disk_util")

    svg5 = _SvgCanvas()
    _draw_header_and_legend(
        svg5,
        "Scenario 5: Figure 1 Multi-Stage Queuing Network",
        f"Left: End-to-end Sojourn (solid=p99, dashed=mean); Right: CPU & Stage Utilizations (n={seeds})",
        rt_legend + [("I/O Dev (u4)", "#64748b", "4,3"), ("Disk (u3)", "#9333ea", "2,2"), ("Printer (u2)", "#0891b2", "6,2")],
    )
    sojourn_series: List[Dict[str, Any]] = []
    for rt in RUNTIMES:
        sojourn_series.append({"color": RUNTIME_COLORS[rt], "y": sp99_5[rt][0], "ci": sp99_5[rt][1]})
        sojourn_series.append({"color": RUNTIME_COLORS[rt], "y": smean5[rt][0], "dash": "5,4", "width": 1.8, "hide_markers": True})
    max_sp99 = max(max(sp99_5[rt][0]) for rt in RUNTIMES)
    min_smean = min(min(smean5[rt][0]) for rt in RUNTIMES)
    _plot_line_panel(
        svg5,
        left_box,
        "End-to-End Network Sojourn Time",
        "External Arrival Rate (req/s)",
        "Sojourn Time (ms)",
        x5,
        sojourn_series,
        log_y=(max_sp99 / max(min_smean, 1.0)) > 8.0,
    )
    util_series_5: List[Dict[str, Any]] = [
        {"color": RUNTIME_COLORS[rt], "y": cpu_u5[rt][0], "ci": cpu_u5[rt][1]} for rt in RUNTIMES
    ]
    # Stage utilizations averaged under Bun (non-saturated CPU) show true network stage demand
    util_series_5.extend(
        [
            {"color": "#64748b", "y": io_u5["bun"][0], "dash": "4,3", "width": 1.8, "hide_markers": True},
            {"color": "#9333ea", "y": dsk_u5["bun"][0], "dash": "2,2", "width": 1.8, "hide_markers": True},
            {"color": "#0891b2", "y": prn_u5["bun"][0], "dash": "6,2", "width": 1.8, "hide_markers": True},
        ]
    )
    _plot_line_panel(
        svg5,
        right_box,
        "CPU Stage & Peripheral Stage Utilizations",
        "External Arrival Rate (req/s)",
        "Utilization (rho)",
        x5,
        util_series_5,
    )
    p5 = figures_dir / "fig5_queuing_network.svg"
    p5.write_text(svg5.render(), encoding="utf-8")
    written.append(p5)

    return written


def run_all_experiments(
    seeds: int = 10,
    output_dir: Path = Path("report"),
    workers: Optional[int] = None,
) -> Dict[str, Any]:
    """Execute full benchmark suite, export CSV/JSON data, and render SVG figures."""
    t_start = time.perf_counter()
    if workers is None:
        workers = min(os.cpu_count() or 4, 10)

    tasks = _build_experiment_tasks(seeds=seeds)
    print(
        f"[BkitEvsim] Running {len(tasks)} factorial replications "
        f"({seeds} CRN seeds, workers={workers})...",
        flush=True,
    )
    # Execute independent DES replications sequentially when workers <= 1 (e.g., restricted
    # sandboxes or debugging) or across OS worker processes via ProcessPoolExecutor.
    if workers <= 1:
        raw_rows = [_execute_single_task(t) for t in tasks]
        print("[BkitEvsim] Running analytical baseline verifications (M/M/1, M/M/c, M/M/1/K)...", flush=True)
        analytical = _compute_analytical_baselines(seeds=seeds, pool=None)
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            raw_rows = list(pool.map(_execute_single_task, tasks, chunksize=2))
            print(
                "[BkitEvsim] Running analytical baseline verifications (M/M/1, M/M/c, M/M/1/K)...",
                flush=True,
            )
            analytical = _compute_analytical_baselines(seeds=seeds, pool=pool)

    raw_df = pd.DataFrame(raw_rows)

    summary_df, nested_scenarios = _summarize_dataframe(raw_df)
    welch_results = _compute_welch_ttests(raw_df)

    # Zero-NaN invariant checks
    if raw_df.isna().any().any():
        raise RuntimeError("NaN detected in raw_runs DataFrame")
    if summary_df.isna().any().any():
        raise RuntimeError("NaN detected in summary DataFrame")

    data_dir = output_dir / "data"
    figures_dir = output_dir / "figures"
    data_dir.mkdir(parents=True, exist_ok=True)
    figures_dir.mkdir(parents=True, exist_ok=True)

    raw_csv_path = data_dir / "raw_runs.csv"
    summary_csv_path = data_dir / "summary.csv"
    summary_json_path = data_dir / "summary.json"

    raw_df.to_csv(raw_csv_path, index=False)
    summary_df.to_csv(summary_csv_path, index=False)

    svg_paths = _generate_figures(nested_scenarios, figures_dir=figures_dir, seeds=seeds)
    for svg_p in svg_paths:
        ET.parse(svg_p)

    total_wall_s = time.perf_counter() - t_start
    payload = {
        "metadata": {
            "seeds": seeds,
            "seed_list": [1000 + i for i in range(seeds)],
            "total_factorial_runs": len(tasks),
            "total_wall_time_s": round(total_wall_s, 3),
            "workers": workers,
            "python_version": sys.version.split()[0],
            "numpy_version": np.__version__,
            "scipy_version": sys.modules["scipy"].__version__,
            "pandas_version": pd.__version__,
        },
        "analytical_validation": analytical,
        "scenarios": nested_scenarios,
        "welch_ttests": welch_results,
    }
    summary_json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    print(f"[BkitEvsim] Completed {len(tasks)} runs + 5 SVG figures in {total_wall_s:.2f}s.")
    print(f"[BkitEvsim] Exported: {raw_csv_path}, {summary_csv_path}, {summary_json_path}")
    return payload


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run BkitEvsim multi-seed benchmark suite and generate SVG figures."
    )
    parser.add_argument(
        "--seeds",
        type=int,
        default=10,
        help="Number of CRN replications per configuration (default: 10).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("report"),
        help="Root output directory for data/ and figures/ (default: report).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help="Worker process count for parallel replications (default: auto).",
    )
    args = parser.parse_args(argv)
    if args.seeds < 2:
        parser.error("--seeds must be >= 2 for t-distribution confidence intervals.")

    run_all_experiments(seeds=args.seeds, output_dir=args.output_dir, workers=args.workers)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
