# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""
Automated, adversarial fact-check verifier for ``report/REPORT.md``,
``report/data/{raw_runs.csv,summary.csv,summary.json}``, runtime configs,
scenario workloads, and ``report/figures/*.svg``.

Usage:
    python -m benchmarks.fact_check_report
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple
import warnings
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd
from scipy import stats

from benchmarks.run_experiments import AGGREGATE_METRICS, RUNTIMES
from bkitevsim.runtimes import (
    bun_default_config,
    java_loom_default_config,
    nodejs_default_config,
)
from scenarios.async_benchmarks import (
    build_blocking_and_pinning,
    build_bursty_saturation,
    build_io_bound_gateway,
    build_mixed_cpu_io,
)
from scenarios.queuing_network_async import run_queuing_network_scenario

RUNTIME_DISPLAY_TO_KEY: Dict[str, str] = {
    "Node.js": "nodejs",
    "Bun": "bun",
    "Java Loom": "java_loom",
}

KEY_TO_RUNTIME_DISPLAY: Dict[str, str] = {v: k for k, v in RUNTIME_DISPLAY_TO_KEY.items()}


@dataclass
class AuditTracker:
    """Tracks passed check counts and itemized failure diagnostics."""

    passes: int = 0
    failures: List[str] = None  # type: ignore[assignment]
    section_counts: Dict[str, Tuple[int, int]] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.failures is None:
            self.failures = []
        if self.section_counts is None:
            self.section_counts = {}

    def record(self, section: str, ok: bool, detail: str) -> None:
        p, f = self.section_counts.get(section, (0, 0))
        if ok:
            self.passes += 1
            self.section_counts[section] = (p + 1, f)
        else:
            self.failures.append(f"[{section}] {detail}")
            self.section_counts[section] = (p, f + 1)

    def check_close(
        self,
        section: str,
        label: str,
        reported: float,
        actual: float,
        tol: float,
    ) -> None:
        diff = abs(reported - actual)
        ok = diff <= tol
        self.record(
            section,
            ok,
            f"{label}: reported={reported} vs actual={actual:.6g} (|diff|={diff:.6g} > tol={tol})",
        )


def _tol_for_decimals(num_str: str) -> float:
    """Return strict rounding tolerance: 0.15 (1 dec), 0.015 (2 dec), 0.0015 (3 dec)."""
    clean = num_str.strip().rstrip("%")
    if "." not in clean:
        return 0.55
    decimals = len(clean.split(".", 1)[1])
    if decimals == 1:
        return 0.15
    if decimals == 2:
        return 0.015
    if decimals == 3:
        return 0.0015
    return 1.5 * (10.0 ** (-decimals))


def _parse_mean_ci(cell: str) -> Tuple[float, str, Optional[float], Optional[str]]:
    """Parse ``mean ± ci95`` or single number cell, preserving raw strings for precision."""
    cleaned = cell.replace("`", "").replace("**", "").replace("%", "").strip()
    if "±" in cleaned:
        left, right = [part.strip() for part in cleaned.split("±", 1)]
        return float(left), left, float(right), right
    return float(cleaned), cleaned, None, None


def _extract_markdown_table(text: str, anchor_pattern: str) -> Tuple[List[str], List[List[str]]]:
    """Extract the first Markdown table occurring after ``anchor_pattern``."""
    match = re.search(anchor_pattern, text, flags=re.MULTILINE)
    if not match:
        raise ValueError(f"Could not find anchor matching {anchor_pattern!r}")
    lines = text[match.end() :].splitlines()
    table_lines: List[str] = []
    started = False
    for ln in lines:
        stripped = ln.strip()
        if stripped.startswith("|"):
            started = True
            table_lines.append(stripped)
        elif started:
            break
    if len(table_lines) < 3:
        raise ValueError(f"No Markdown table found after anchor {anchor_pattern!r}")

    def split_row(row_str: str) -> List[str]:
        parts = [c.strip() for c in row_str.strip("|").split("|")]
        return parts

    headers = split_row(table_lines[0])
    rows = [split_row(r) for r in table_lines[2:]]
    return headers, rows


# ---------------------------------------------------------------------------
# 1. Independent Recomputation (raw_runs.csv -> summary.csv & summary.json)
# ---------------------------------------------------------------------------

def verify_raw_to_summary(
    raw_df: pd.DataFrame,
    summary_df: pd.DataFrame,
    summary_json: Dict[str, Any],
    tracker: AuditTracker,
) -> None:
    sec = "1_RECOMPUTATION"

    # Zero-NaN & row-count invariants
    tracker.record(
        sec,
        not raw_df.isna().any().any(),
        f"raw_runs.csv contains NaNs: {int(raw_df.isna().sum().sum())}",
    )
    tracker.record(
        sec,
        not summary_df.isna().any().any(),
        f"summary.csv contains NaNs: {int(summary_df.isna().sum().sum())}",
    )
    expected_runs = int(summary_json["metadata"]["total_factorial_runs"])
    tracker.record(
        sec,
        len(raw_df) == expected_runs,
        f"raw_runs.csv rows={len(raw_df)} != metadata.total_factorial_runs={expected_runs}",
    )

    # Recompute group statistics independently
    group_cols = ["scenario", "factor_name", "factor_value", "runtime"]
    grouped = list(raw_df.groupby(group_cols, sort=False))
    tracker.record(
        sec,
        len(grouped) == len(summary_df),
        f"Grouped count {len(grouped)} != summary.csv rows {len(summary_df)}",
    )

    summary_lookup: Dict[Tuple[str, str, float, str], pd.Series] = {}
    for _, srow in summary_df.iterrows():
        key = (str(srow["scenario"]), str(srow["factor_name"]), float(srow["factor_value"]), str(srow["runtime"]))
        summary_lookup[key] = srow

    json_lookup: Dict[Tuple[str, str, float, str], Dict[str, Dict[str, float]]] = {}
    for scen_name, entries in summary_json["scenarios"].items():
        for entry in entries:
            for rt_name, metrics_dict in entry["runtimes"].items():
                key = (str(scen_name), str(entry["factor_name"]), float(entry["factor_value"]), str(rt_name))
                json_lookup[key] = metrics_dict

    for (scen, fname, fval, rt), grp in grouped:
        key = (str(scen), str(fname), float(fval), str(rt))
        n = len(grp)
        t_crit = float(stats.t.ppf(0.975, df=n - 1)) if n > 1 else 0.0
        srow = summary_lookup.get(key)
        jmetrics = json_lookup.get(key)
        tracker.record(sec, srow is not None and jmetrics is not None, f"Missing key in summary.csv/json: {key}")
        if srow is None or jmetrics is None:
            continue

        tracker.record(sec, int(srow["n_seeds"]) == n, f"{key} n_seeds={srow['n_seeds']} != {n}")
        flow_all = bool(grp["flow_conserved"].all())
        tracker.record(
            sec,
            bool(srow["flow_conserved_all"]) == flow_all,
            f"{key} flow_conserved_all={srow['flow_conserved_all']} != {flow_all}",
        )

        for m in AGGREGATE_METRICS:
            vals = grp[m].to_numpy(dtype=np.float64)
            mean_v = float(np.mean(vals))
            std_v = float(np.std(vals, ddof=1)) if n > 1 else 0.0
            ci95_v = (t_crit * std_v / math.sqrt(n)) if n > 1 else 0.0

            csv_vals = np.array([float(srow[f"{m}_mean"]), float(srow[f"{m}_std"]), float(srow[f"{m}_ci95"])])
            json_vals = np.array([float(jmetrics[m]["mean"]), float(jmetrics[m]["std"]), float(jmetrics[m]["ci95"])])
            recomp = np.array([mean_v, std_v, ci95_v])

            ok_csv = bool(np.allclose(recomp, csv_vals, atol=1e-9, rtol=1e-9))
            ok_json = bool(np.allclose(recomp, json_vals, atol=1e-9, rtol=1e-9))
            tracker.record(sec, ok_csv, f"{key} {m} summary.csv mismatch: recomputed={recomp} vs csv={csv_vals}")
            tracker.record(sec, ok_json, f"{key} {m} summary.json mismatch: recomputed={recomp} vs json={json_vals}")

    # Recompute all Welch t-tests independently
    for wt in summary_json["welch_ttests"]:
        scen = str(wt["scenario"])
        fval = float(wt["factor_value"])
        metric = str(wt["metric"])
        comp = str(wt["comparison"])
        rt_a, rt_b = comp.split("_vs_", 1)

        sub = raw_df[(raw_df["scenario"] == scen) & (raw_df["factor_value"] == fval)]
        a = sub[sub["runtime"] == rt_a][metric].to_numpy(dtype=np.float64)
        b = sub[sub["runtime"] == rt_b][metric].to_numpy(dtype=np.float64)

        mean_a = float(np.mean(a))
        mean_b = float(np.mean(b))
        std_a = float(np.std(a, ddof=1)) if a.size > 1 else 0.0
        std_b = float(np.std(b, ddof=1)) if b.size > 1 else 0.0

        if std_a <= 1e-12 and std_b <= 1e-12:
            if math.isclose(mean_a, mean_b, rel_tol=1e-12, abs_tol=1e-12):
                t_exp, p_exp = 0.0, 1.0
            else:
                t_exp, p_exp = math.copysign(1e9, mean_a - mean_b), 0.0
        else:
            a_clean = np.full_like(a, mean_a) if np.ptp(a) <= 1e-12 else a
            b_clean = np.full_like(b, mean_b) if np.ptp(b) <= 1e-12 else b
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                t_s, p_v = stats.ttest_ind(a_clean, b_clean, equal_var=False)
            t_exp = 0.0 if np.isnan(t_s) else float(t_s)
            p_exp = 1.0 if np.isnan(p_v) else float(p_v)

        ok_w = bool(
            np.allclose(
                [mean_a, mean_b, t_exp, p_exp],
                [float(wt["mean_a"]), float(wt["mean_b"]), float(wt["t_stat"]), float(wt["p_value"])],
                atol=1e-9,
                rtol=1e-9,
            )
        )
        tracker.record(
            sec,
            ok_w,
            f"Welch {scen}@{fval} {metric} {comp}: recomputed (t={t_exp}, p={p_exp}) vs json (t={wt['t_stat']}, p={wt['p_value']})",
        )


# ---------------------------------------------------------------------------
# 2. Calibrated Parameter & Scenario Config Audit
# ---------------------------------------------------------------------------

def verify_configs_and_workloads(report_text: str, tracker: AuditTracker) -> None:
    sec = "2_PARAMS_CONFIGS"
    cfgs = {
        "nodejs": nodejs_default_config(),
        "bun": bun_default_config(),
        "java_loom": java_loom_default_config(),
    }

    _, rows = _extract_markdown_table(report_text, r"### Calibrated Baseline Runtime Parameters")
    param_map: Dict[str, List[str]] = {r[0]: r[1:] for r in rows}

    def first_num(s: str) -> float:
        m = re.search(r"[-+]?\d+(?:\.\d+)?", s.replace("`", ""))
        if not m:
            raise ValueError(f"No number in {s!r}")
        return float(m.group(0))

    # Logical CPU Cores
    for label, rt in zip(param_map["Logical CPU Cores (`num_cores`)"], ("nodejs", "bun", "java_loom")):
        tracker.check_close(sec, f"{rt}.num_cores", first_num(label), float(cfgs[rt].num_cores), 1e-9)

    # Concurrency model numbers
    sched_cells = param_map["Scheduler / Concurrency Model"]
    libuv_m = re.search(r"libuv_pool_size\s*=\s*(\d+)", sched_cells[0])
    bun_m = re.search(r"num_kernel_threads\s*=\s*(\d+)", sched_cells[1])
    loom_m = re.search(r"num_carriers\s*=\s*(\d+)", sched_cells[2])
    tracker.record(sec, bool(libuv_m) and int(libuv_m.group(1)) == cfgs["nodejs"].libuv_pool_size, "nodejs.libuv_pool_size mismatch")
    tracker.record(sec, bool(bun_m) and int(bun_m.group(1)) == cfgs["bun"].num_kernel_threads, "bun.num_kernel_threads mismatch")
    tracker.record(sec, bool(loom_m) and int(loom_m.group(1)) == cfgs["java_loom"].num_carriers, "java_loom.num_carriers mismatch")

    attr_checks = [
        ("Dispatch Overhead (`dispatch_overhead_ms`)", "dispatch_overhead_ms"),
        ("Context-Switch Overhead (`ctx_switch_overhead_ms`)", "ctx_switch_overhead_ms"),
        ("CPU Speed Factor (`cpu_speed_factor`)", "cpu_speed_factor"),
        ("Base Resident Memory (`base_memory_mb`)", "base_memory_mb"),
        ("Per-Task / Continuation Memory (`per_task_memory_kb`)", "per_task_memory_kb"),
        ("Per-Thread OS Stack (`per_thread_stack_kb`)", "per_thread_stack_kb"),
    ]
    for row_label, attr_name in attr_checks:
        cells = param_map[row_label]
        for cell, rt in zip(cells, ("nodejs", "bun", "java_loom")):
            tracker.check_close(sec, f"{rt}.{attr_name}", first_num(cell), float(getattr(cfgs[rt], attr_name)), 1e-9)

    # Verify Scenario 1-4 workload parameters against builders and run_experiments.py
    w1, _ = build_io_bound_gateway(arrival_rate=200.0, sim_time=9.0, warmup_time=1.5)
    w2, _ = build_mixed_cpu_io(arrival_rate=100.0, sim_time=10.0, warmup_time=2.0)
    w3, _ = build_blocking_and_pinning(block_pin_prob=0.30, arrival_rate=300.0, sim_time=10.0, warmup_time=2.0)
    w4, _ = build_bursty_saturation(max_queue_size=256, arrival_rate=350.0, sim_time=12.0, warmup_time=2.0)

    s1_line = re.search(r"### Scenario 1:.*?\n+Workload:\s*(.+)", report_text)
    s2_line = re.search(r"### Scenario 2:.*?\n+Workload:\s*(.+)", report_text)
    s3_line = re.search(r"### Scenario 3:.*?\n+Workload:\s*(.+)", report_text)
    s4_line = re.search(r"### Scenario 4:.*?\n+Workload:\s*(.+)", report_text)
    s5_line = re.search(r"### Scenario 5:.*?\n+Topology.*?:\s*(.+)", report_text)

    if s1_line:
        txt = s1_line.group(1)
        for pat, actual, name in [
            (r"cpu_before\s*=\s*([0-9.]+)", w1.cpu_before_ms, "S1.cpu_before_ms"),
            (r"io_wait\s*=\s*([0-9.]+)", w1.io_wait_ms, "S1.io_wait_ms"),
            (r"cpu_after\s*=\s*([0-9.]+)", w1.cpu_after_ms, "S1.cpu_after_ms"),
            (r"sim_time\s*=\s*([0-9.]+)", w1.sim_time, "S1.sim_time"),
            (r"warmup\s*=\s*([0-9.]+)", w1.warmup_time, "S1.warmup_time"),
        ]:
            m = re.search(pat, txt)
            tracker.record(sec, m is not None and math.isclose(float(m.group(1)), actual, abs_tol=1e-9), f"{name} mismatch in {txt}")
    else:
        tracker.record(sec, False, "Missing S1 Workload line")

    if s2_line:
        txt = s2_line.group(1)
        for pat, actual, name in [
            (r"cpu_before\s*=\s*([0-9.]+)", w2.cpu_before_ms, "S2.cpu_before_ms"),
            (r"io_wait\s*=\s*([0-9.]+)", w2.io_wait_ms, "S2.io_wait_ms"),
            (r"cpu_after\s*=\s*([0-9.]+)", w2.cpu_after_ms, "S2.cpu_after_ms"),
        ]:
            m = re.search(pat, txt)
            tracker.record(sec, m is not None and math.isclose(float(m.group(1)), actual, abs_tol=1e-9), f"{name} mismatch in {txt}")
    else:
        tracker.record(sec, False, "Missing S2 Workload line")

    if s3_line:
        txt = s3_line.group(1)
        for pat, actual, name in [
            (r"lambda\s*=\s*([0-9.]+)", w3.arrival_rate, "S3.arrival_rate"),
            (r"cpu_before\s*=\s*([0-9.]+)", w3.cpu_before_ms, "S3.cpu_before_ms"),
            (r"io_wait\s*=\s*([0-9.]+)", w3.io_wait_ms, "S3.io_wait_ms"),
            (r"cpu_after\s*=\s*([0-9.]+)", w3.cpu_after_ms, "S3.cpu_after_ms"),
        ]:
            m = re.search(pat, txt)
            tracker.record(sec, m is not None and math.isclose(float(m.group(1)), actual, abs_tol=1e-9), f"{name} mismatch in {txt}")
    else:
        tracker.record(sec, False, "Missing S3 Workload line")

    if s4_line:
        txt = s4_line.group(1)
        for pat, actual, name in [
            (r"lambda_\{\\text\{low\}\}\s*=\s*([0-9.]+)", w4.arrival_rate, "S4.arrival_rate"),
            (r"([0-9.]+)\\times", w4.burst_multiplier, "S4.burst_multiplier"),
            (r"burst state\s*\$?=\s*([0-9.]+)", w4.arrival_rate * w4.burst_multiplier, "S4.burst_rate"),
            (r"mean sojourn\s*\$([0-9.]+)\$", w4.low_state_mean_s, "S4.low_state_mean_s"),
            (r"/\s*\$([0-9.]+)\$", w4.high_state_mean_s, "S4.high_state_mean_s"),
        ]:
            m = re.search(pat, txt)
            tracker.record(sec, m is not None and math.isclose(float(m.group(1)), actual, abs_tol=1e-9), f"{name} mismatch in {txt}")
    else:
        tracker.record(sec, False, "Missing S4 Workload line")

    # Verify Scenario 5 topology constants from scenarios/queuing_network_async.py source
    import inspect
    qn_src = inspect.getsource(run_queuing_network_scenario)
    if s5_line:
        txt = s5_line.group(1)
        expected_checks = [
            ("mu_4=500" in txt or "mu_4 = 500" in txt) and "service_rate=500.0" in qn_src,
            ("mu_2=200" in txt or "mu_2 = 200" in txt) and "service_rate=200.0" in qn_src,
            ("mu_3=400" in txt or "mu_3 = 400" in txt) and "service_rate=400.0" in qn_src,
            "25\\%" in txt and "(0.25, 5" in qn_src,
            "75\\%" in txt and "(0.75, 6" in qn_src,
            "30\\%" in txt and "p_feedback=0.30" in qn_src,
            "1.9048" in txt and math.isclose(1.0 / (1.0 - (0.25 + 0.75 * 0.30)), 1.9047619, abs_tol=1e-4),
        ]
        for idx, cond in enumerate(expected_checks):
            tracker.record(sec, cond, f"S5 topology check #{idx} failed in: {txt}")
    else:
        tracker.record(sec, False, "Missing S5 Topology line")


# ---------------------------------------------------------------------------
# 3. Analytical Validation Table & Little's Law Audit
# ---------------------------------------------------------------------------

def verify_analytical_and_littles_law(
    report_text: str,
    summary_df: pd.DataFrame,
    summary_json: Dict[str, Any],
    tracker: AuditTracker,
) -> None:
    sec = "3_ANALYTICAL_LITTLES"
    _, rows = _extract_markdown_table(report_text, r"### Analytical Queuing Theory Validation")

    av = summary_json["analytical_validation"]
    mm1 = next(x for x in av if x["model"].startswith("M/M/1 ("))
    mmc_bun = next(x for x in av if x["model"].startswith("M/M/4") and x["runtime"] == "bun")
    mmc_loom = next(x for x in av if x["model"].startswith("M/M/4") and x["runtime"] == "java_loom")
    mm1k = next(x for x in av if x["model"].startswith("M/M/1/5"))

    expected_rows = [
        (mm1["theoretical"], mm1["simulated_mean"], mm1["ci95_half"], mm1["rel_error_pct"], "M/M/1 W"),
        (
            mm1["extra"]["L_theoretical"],
            mm1["extra"]["L_sim_mean"],
            mm1["extra"]["L_ci95"],
            abs(mm1["extra"]["L_sim_mean"] - mm1["extra"]["L_theoretical"]) / mm1["extra"]["L_theoretical"] * 100.0,
            "M/M/1 L",
        ),
        (mmc_bun["theoretical"], mmc_bun["simulated_mean"], mmc_bun["ci95_half"], mmc_bun["rel_error_pct"], "M/M/4 Bun Wq"),
        (mmc_loom["theoretical"], mmc_loom["simulated_mean"], mmc_loom["ci95_half"], mmc_loom["rel_error_pct"], "M/M/4 Loom Wq"),
        (mm1k["theoretical"], mm1k["simulated_mean"], mm1k["ci95_half"], mm1k["rel_error_pct"], "M/M/1/5 Pk"),
    ]

    tracker.record(sec, len(rows) == len(expected_rows), f"Analytical rows={len(rows)} != {len(expected_rows)}")
    for row, (th, sim_m, ci, rel_e, label) in zip(rows, expected_rows):
        th_val, th_str, _, _ = _parse_mean_ci(row[3])
        sim_val, sim_str, ci_val, ci_str = _parse_mean_ci(row[4])
        err_val, err_str, _, _ = _parse_mean_ci(row[5])

        tracker.check_close(sec, f"{label} theoretical", th_val, th, _tol_for_decimals(th_str))
        tracker.check_close(sec, f"{label} sim_mean", sim_val, sim_m, _tol_for_decimals(sim_str))
        assert ci_val is not None and ci_str is not None
        tracker.check_close(sec, f"{label} ci95", ci_val, ci, _tol_for_decimals(ci_str))
        tracker.check_close(sec, f"{label} rel_err", err_val, rel_e, _tol_for_decimals(err_str))

    # Little's Law claim check
    # Check both unsaturated zero-drop S1-3 AND S1-4 unsaturated
    s13_unsat = summary_df[
        summary_df["scenario"].isin(["io_bound_gateway", "mixed_cpu_io", "blocking_and_pinning"])
        & (summary_df["utilization_mean"] < 0.99)
        & (summary_df["drop_rate_pct_mean"] == 0.0)
    ]["littles_law_ratio_mean"]
    s14_unsat = summary_df[
        summary_df["scenario"].isin(["io_bound_gateway", "mixed_cpu_io", "blocking_and_pinning", "bursty_saturation"])
        & (summary_df["utilization_mean"] < 0.99)
    ]["littles_law_ratio_mean"]

    actual_s13_lo, actual_s13_hi = float(s13_unsat.min()), float(s13_unsat.max())
    actual_s14_lo, actual_s14_hi = float(s14_unsat.min()), float(s14_unsat.max())

    ll_matches = list(
        re.finditer(
            r"littles_law_ratio[^\[\n;,.]*\[\s*([0-9.]+)\s*,\s*([0-9.]+)\s*\]",
            report_text,
        )
    )
    if not ll_matches:
        tracker.record(sec, False, "Could not locate littles_law_ratio interval claim in REPORT.md")
    else:
        for idx, ll_match in enumerate(ll_matches):
            rep_lo_str, rep_hi_str = ll_match.group(1), ll_match.group(2)
            rep_lo, rep_hi = float(rep_lo_str), float(rep_hi_str)
            tail = report_text[ll_match.end() :].split("\n", 1)[0]
            context = tail.split("littles_law_ratio", 1)[0]
            # Check against S1-4 if context mentions 1-4 or Scenario 4 / drops, else S1-3 zero-drop
            if "1–4" in context or "1-4" in context or "Scenario 4" in context or "drops" in context:
                tracker.check_close(sec, f"Little's Law #{idx+1} S1-4 lo", rep_lo, actual_s14_lo, _tol_for_decimals(rep_lo_str))
                tracker.check_close(sec, f"Little's Law #{idx+1} S1-4 hi", rep_hi, actual_s14_hi, _tol_for_decimals(rep_hi_str))
            else:
                tracker.check_close(sec, f"Little's Law #{idx+1} S1-3 lo", rep_lo, actual_s13_lo, _tol_for_decimals(rep_lo_str))
                tracker.check_close(sec, f"Little's Law #{idx+1} S1-3 hi", rep_hi, actual_s13_hi, _tol_for_decimals(rep_hi_str))


# ---------------------------------------------------------------------------
# 4. All 5 Scenario Tables in REPORT.md
# ---------------------------------------------------------------------------

def verify_scenario_tables(
    report_text: str,
    summary_df: pd.DataFrame,
    tracker: AuditTracker,
) -> None:
    sec = "4_SCENARIO_TABLES"
    lookup: Dict[Tuple[str, float, str], pd.Series] = {}
    for _, r in summary_df.iterrows():
        lookup[(str(r["scenario"]), float(r["factor_value"]), str(r["runtime"]))] = r

    table_specs = [
        (
            "io_bound_gateway",
            r"### Scenario 1:",
            [
                ("throughput_rps", 2),
                ("response_mean_ms", 3),
                ("response_p99_ms", 4),
                ("utilization", 5),
                ("peak_memory_mb", 6),
            ],
        ),
        (
            "mixed_cpu_io",
            r"### Scenario 2:",
            [
                ("throughput_rps", 2),
                ("response_mean_ms", 3),
                ("response_p99_ms", 4),
                ("utilization", 5),
            ],
        ),
        (
            "blocking_and_pinning",
            r"### Scenario 3:",
            [
                ("response_mean_ms", 2),
                ("response_p99_ms", 3),
                ("utilization", 4),
            ],
        ),
        (
            "bursty_saturation",
            r"### Scenario 4:",
            [
                ("throughput_rps", 2),
                ("response_p99_ms", 3),
                ("drop_rate_pct", 4),
                ("peak_memory_mb", 5),
            ],
        ),
        (
            "queuing_network_async",
            r"### Scenario 5:",
            [
                ("throughput_rps", 2),
                ("sojourn_mean_ms", 3),
                ("sojourn_p99_ms", 4),
                ("utilization", 5),
                ("io_device_util", 6),
                ("disk_util", 7),
            ],
        ),
    ]

    for scen_name, anchor, col_specs in table_specs:
        _, rows = _extract_markdown_table(report_text, anchor)
        for row in rows:
            fval = float(row[0].replace("`", "").strip())
            rt_disp = row[1].replace("`", "").replace("**", "").strip()
            rt_key = RUNTIME_DISPLAY_TO_KEY[rt_disp]
            srow = lookup.get((scen_name, fval, rt_key))
            tracker.record(sec, srow is not None, f"Missing summary.csv row for {(scen_name, fval, rt_key)}")
            if srow is None:
                continue

            for metric, col_idx in col_specs:
                m_val, m_str, ci_val, ci_str = _parse_mean_ci(row[col_idx])
                tracker.check_close(
                    sec,
                    f"{scen_name}@{fval}.{rt_key}.{metric}_mean",
                    m_val,
                    float(srow[f"{metric}_mean"]),
                    _tol_for_decimals(m_str),
                )
                if ci_val is not None and ci_str is not None:
                    tracker.check_close(
                        sec,
                        f"{scen_name}@{fval}.{rt_key}.{metric}_ci95",
                        ci_val,
                        float(srow[f"{metric}_ci95"]),
                        _tol_for_decimals(ci_str),
                    )


# ---------------------------------------------------------------------------
# 5. Welch t/p & Prose Numbers Audit
# ---------------------------------------------------------------------------

def verify_welch_and_prose(
    report_text: str,
    raw_df: pd.DataFrame,
    summary_df: pd.DataFrame,
    summary_json: Dict[str, Any],
    tracker: AuditTracker,
) -> None:
    sec = "5_WELCH_AND_PROSE"
    meta = summary_json["metadata"]

    # Header metadata claims
    m_runs = re.search(r"`(\d+)`\s*factorial replications", report_text)
    tracker.record(
        sec,
        m_runs is not None and int(m_runs.group(1)) == int(meta["total_factorial_runs"]),
        f"Header factorial runs mismatch: {m_runs.group(1) if m_runs else None} vs {meta['total_factorial_runs']}",
    )
    m_seeds = re.search(r"`(\d+)`\s*Common Random Numbers seeds", report_text)
    tracker.record(
        sec,
        m_seeds is not None and int(m_seeds.group(1)) == int(meta["seeds"]),
        f"Header seeds mismatch: {m_seeds.group(1) if m_seeds else None} vs {meta['seeds']}",
    )
    m_anal = re.search(r"\+\s*`(\d+)`\s*analytical validation runs", report_text)
    actual_anal_runs = sum(int(x["replications"]) for x in summary_json["analytical_validation"])
    tracker.record(
        sec,
        m_anal is not None and int(m_anal.group(1)) == actual_anal_runs,
        f"Header analytical runs mismatch: {m_anal.group(1) if m_anal else None} vs {actual_anal_runs}",
    )
    m_wall = re.search(r"executed in\s*`([0-9.]+)s`\s*wall time", report_text)
    tracker.record(
        sec,
        m_wall is not None and abs(float(m_wall.group(1)) - float(meta["total_wall_time_s"])) <= 0.015,
        f"Header wall time mismatch: {m_wall.group(1) if m_wall else None} vs {meta['total_wall_time_s']}",
    )

    # Scenario 5 flow_conserved_all & network run count & mean_hops
    net_raw = raw_df[raw_df["scenario"] == "queuing_network_async"]
    net_sum = summary_df[summary_df["scenario"] == "queuing_network_async"]
    m_net = re.search(r"All\s*`(\d+)`\s*network runs satisfy exact flow conservation\s*\(`flow_conserved_all = (True|False)`\)", report_text)
    tracker.record(
        sec,
        m_net is not None and int(m_net.group(1)) == len(net_raw) and bool(net_sum["flow_conserved_all"].all()) and m_net.group(2) == "True",
        f"S5 flow conservation claim mismatch (rows={len(net_raw)}, all={bool(net_sum['flow_conserved_all'].all())})",
    )

    # Non-saturated mean_hops range in S5
    unsat_hops = net_sum[net_sum["utilization_mean"] < 0.99]["mean_hops_mean"]
    m_hops = re.search(r"averaging\s*`([0-9.]+)`–`([0-9.]+)`\s*(?:completed\s+)?hops under non-saturated regimes", report_text)
    if m_hops:
        tracker.check_close(sec, "S5 unsat mean_hops min", float(m_hops.group(1)), float(unsat_hops.min()), 0.015)
        tracker.check_close(sec, "S5 unsat mean_hops max", float(m_hops.group(2)), float(unsat_hops.max()), 0.015)
    else:
        tracker.record(sec, False, "Missing S5 non-saturated mean_hops range claim")

    # Helper to look up Welch t-test entry
    wt_map: Dict[Tuple[str, float, str, str], Dict[str, Any]] = {
        (w["scenario"], float(w["factor_value"]), w["metric"], w["comparison"]): w
        for w in summary_json["welch_ttests"]
    }

    def check_welch_p(label: str, key: Tuple[str, float, str, str], reported_p: float, rel_tol: float = 0.03) -> None:
        actual_p = float(wt_map[key]["p_value"])
        ok = math.isclose(reported_p, actual_p, rel_tol=rel_tol, abs_tol=1e-20)
        tracker.record(sec, ok, f"{label} p-value: reported={reported_p:.4g} vs actual={actual_p:.6g}")

    def check_welch_t(label: str, key: Tuple[str, float, str, str], reported_t: float, tol: float = 0.015) -> None:
        actual_t = float(wt_map[key]["t_stat"])
        ok = abs(reported_t - actual_t) <= tol
        tracker.record(sec, ok, f"{label} t-stat: reported={reported_t} vs actual={actual_t:.6g}")

    # Verify specific Welch statistics cited in REPORT.md
    welch_checks = [
        ("S1@2000 throughput bun_vs_nodejs", ("io_bound_gateway", 2000.0, "throughput_rps", "bun_vs_nodejs"), r"indistinguishable in throughput \(\$p\s*=\s*([0-9.]+)\$\)"),
        ("S1@2000 p99 bun_vs_nodejs", ("io_bound_gateway", 2000.0, "response_p99_ms", "bun_vs_nodejs"), r"and `p99` \(\$p\s*=\s*([0-9.]+)\$\) up to"),
        ("S2@300 p99 java_loom_vs_bun", ("mixed_cpu_io", 300.0, "response_p99_ms", "java_loom_vs_bun"), r"no significant `p99` difference \(\$p\s*=\s*([0-9.]+)\$\)"),
        ("S4@256 drop bun_vs_nodejs (summary)", ("bursty_saturation", 256.0, "drop_rate_pct", "bun_vs_nodejs"), r"Welch \$p\s*=\s*([0-9.]+)\$ vs Bun"),
        ("S4@256 drop bun_vs_nodejs (S4)", ("bursty_saturation", 256.0, "drop_rate_pct", "bun_vs_nodejs"), r"14\.50\\%\$ vs\. \$4\.26\\%\$, Welch \$p\s*=\s*([0-9.]+)\$"),
    ]
    for lbl, key, pat in welch_checks:
        m = re.search(pat, report_text)
        if m:
            check_welch_p(lbl, key, float(m.group(1)), rel_tol=0.02)
        else:
            tracker.record(sec, False, f"Missing expected Welch pattern for {lbl}: {pat}")

    # Scientific-notation Welch citations
    sci_checks = [
        ("S1@3500 p99 bun_vs_nodejs", ("io_bound_gateway", 3500.0, "response_p99_ms", "bun_vs_nodejs"), r"Welch \$t\s*=\s*([-0-9.]+),\s*p\s*=\s*([0-9.]+)\s*\\times\s*10\^\{(-?\d+)\}\$ for `p99`"),
        ("S2@300 p99 bun_vs_nodejs", ("mixed_cpu_io", 300.0, "response_p99_ms", "bun_vs_nodejs"), r"Welch \$t\s*=\s*([-0-9.]+),\s*p\s*=\s*([0-9.]+)\s*\\times\s*10\^\{(-?\d+)\}\$,"),
        ("S2@300 util java_loom_vs_bun", ("mixed_cpu_io", 300.0, "utilization", "java_loom_vs_bun"), r"0\.252\$ vs\. \$0\.276\$, \$p\s*=\s*([0-9.]+)\s*\\times\s*10\^\{(-?\d+)\}\$"),
        ("S3@0.30 util java_loom_vs_bun", ("blocking_and_pinning", 0.30, "utilization", "java_loom_vs_bun"), r"0\.500` vs `0\.052`, \$p=([0-9.]+)\\times 10\^\{(-?\d+)\}\$"),
        ("S5@180 sojourn_p99 bun_vs_nodejs", ("queuing_network_async", 180.0, "sojourn_p99_ms", "bun_vs_nodejs"), r"Welch \$p\s*=\s*([0-9.]+)\s*\\times\s*10\^\{(-?\d+)\}\$ vs\. Bun"),
    ]
    for lbl, key, pat in sci_checks:
        m = re.search(pat, report_text)
        if not m:
            tracker.record(sec, False, f"Missing scientific Welch citation for {lbl}: {pat}")
            continue
        groups = m.groups()
        if len(groups) == 3:
            check_welch_t(lbl, key, float(groups[0]), tol=0.015)
            p_rep = float(groups[1]) * (10.0 ** int(groups[2]))
            check_welch_p(lbl, key, p_rep, rel_tol=0.02)
        else:
            p_rep = float(groups[0]) * (10.0 ** int(groups[1]))
            check_welch_p(lbl, key, p_rep, rel_tol=0.02)


# ---------------------------------------------------------------------------
# 6. SVG Figure XML & Data Consistency Audit
# ---------------------------------------------------------------------------

def verify_svg_figures(
    figures_dir: Path,
    summary_df: pd.DataFrame,
    tracker: AuditTracker,
) -> None:
    sec = "6_SVG_FIGURES"
    svg_specs = [
        ("fig1_io_gateway.svg", "io_bound_gateway", ["200", "500", "1,000", "2,000", "3,500"], "polyline"),
        ("fig2_mixed_cpu_io.svg", "mixed_cpu_io", ["100", "200", "300", "450", "600"], "polyline"),
        ("fig3_blocking_pinning.svg", "blocking_and_pinning", ["0", "0.05", "0.15", "0.30", "0.50"], "polyline"),
        ("fig4_bursty_saturation.svg", "bursty_saturation", ["K = 128", "K = 256", "K = 512"], "rect"),
        ("fig5_queuing_network.svg", "queuing_network_async", ["60", "120", "180", "240"], "polyline"),
    ]

    for fname, scen, expected_x_labels, primary_geom in svg_specs:
        svg_path = figures_dir / fname
        tracker.record(sec, svg_path.exists(), f"Missing SVG file {svg_path}")
        if not svg_path.exists():
            continue

        try:
            tree = ET.parse(svg_path)
            root = tree.getroot()
            tracker.record(sec, root.tag.endswith("svg"), f"{fname}: root tag is {root.tag}")
        except ET.ParseError as exc:
            tracker.record(sec, False, f"{fname}: invalid XML ({exc})")
            continue

        texts = [el.text.strip() for el in root.iter() if el.tag.endswith("text") and el.text]
        rects = [el for el in root.iter() if el.tag.endswith("rect")]
        polylines = [el for el in root.iter() if el.tag.endswith("polyline")]
        circles = [el for el in root.iter() if el.tag.endswith("circle")]

        # Non-empty geometry
        has_geom = len(rects) >= 3 and (len(polylines) >= 3 if primary_geom == "polyline" else len(rects) >= 18) and len(circles) >= 3
        tracker.record(
            sec,
            has_geom,
            f"{fname}: geometry sparse (rects={len(rects)}, polylines={len(polylines)}, circles={len(circles)})",
        )

        # Legend labels
        for rt_label in ("Node.js", "Bun", "Java Loom"):
            tracker.record(sec, rt_label in texts, f"{fname}: missing legend label {rt_label!r}")

        # Expected x-axis ticks/categories
        for x_lbl in expected_x_labels:
            tracker.record(sec, x_lbl in texts, f"{fname}: missing x-tick label {x_lbl!r}")

        # Verify axis labels and plotted numeric y-tick bounds encompass summary.csv data
        scen_df = summary_df[summary_df["scenario"] == scen]
        numeric_ticks: List[float] = []
        for t in texts:
            clean_t = t.replace(",", "")
            if re.fullmatch(r"[-+]?\d+(?:\.\d+)?", clean_t):
                numeric_ticks.append(float(clean_t))
        tracker.record(sec, len(numeric_ticks) >= 6, f"{fname}: expected numeric axis ticks, found {len(numeric_ticks)}")

        # Check left/right panel y-axis ranges against summary.csv metrics
        panel_metric_map = {
            "io_bound_gateway": ("throughput_rps", "response_p99_ms"),
            "mixed_cpu_io": ("response_p99_ms", "utilization"),
            "blocking_and_pinning": ("response_p99_ms", "utilization"),
            "bursty_saturation": ("drop_rate_pct", "peak_memory_mb"),
            "queuing_network_async": ("sojourn_p99_ms", "io_device_util"),
        }
        m_left, m_right = panel_metric_map[scen]
        max_left = float((scen_df[f"{m_left}_mean"] + scen_df[f"{m_left}_ci95"]).max())
        max_right = float((scen_df[f"{m_right}_mean"] + scen_df[f"{m_right}_ci95"]).max())
        max_tick = max(numeric_ticks) if numeric_ticks else 0.0
        tracker.record(
            sec,
            max_tick >= max(max_left, max_right) * 0.99,
            f"{fname}: max axis tick {max_tick} < max data+CI {max(max_left, max_right):.2f}",
        )

    # Quantitative bar-label verification for fig4_bursty_saturation.svg
    fig4_path = figures_dir / "fig4_bursty_saturation.svg"
    if fig4_path.exists():
        root4 = ET.parse(fig4_path).getroot()
        texts4 = [el.text.strip() for el in root4.iter() if el.tag.endswith("text") and el.text]
        s4 = summary_df[summary_df["scenario"] == "bursty_saturation"]
        for _, r in s4.iterrows():
            for metric in ("drop_rate_pct_mean", "peak_memory_mb_mean"):
                val = float(r[metric])
                if abs(val) >= 1000:
                    fmt = f"{val:,.0f}"
                elif abs(val) >= 100 or math.isclose(val, round(val), abs_tol=1e-6):
                    fmt = f"{val:.0f}"
                elif abs(val) >= 10:
                    fmt = f"{val:.1f}"
                else:
                    fmt = f"{val:.2f}"
                tracker.record(
                    sec,
                    fmt in texts4,
                    f"fig4_bursty_saturation.svg missing bar value {fmt!r} ({r['factor_value']}, {r['runtime']}, {metric}={val})",
                )


def run_fact_check(
    report_path: Path = Path("report/REPORT.md"),
    data_dir: Path = Path("report/data"),
    figures_dir: Path = Path("report/figures"),
) -> AuditTracker:
    """Execute all 6 automated verification stages and return the AuditTracker."""
    tracker = AuditTracker()

    raw_df = pd.read_csv(data_dir / "raw_runs.csv")
    summary_df = pd.read_csv(data_dir / "summary.csv")
    summary_json = json.loads((data_dir / "summary.json").read_text(encoding="utf-8"))
    report_text = report_path.read_text(encoding="utf-8")

    verify_raw_to_summary(raw_df, summary_df, summary_json, tracker)
    verify_configs_and_workloads(report_text, tracker)
    verify_analytical_and_littles_law(report_text, summary_df, summary_json, tracker)
    verify_scenario_tables(report_text, summary_df, tracker)
    verify_welch_and_prose(report_text, raw_df, summary_df, summary_json, tracker)
    verify_svg_figures(figures_dir, summary_df, tracker)

    return tracker


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fact-check report/REPORT.md against raw data, source code, and SVGs."
    )
    parser.add_argument("--report", type=Path, default=Path("report/REPORT.md"))
    parser.add_argument("--data-dir", type=Path, default=Path("report/data"))
    parser.add_argument("--figures-dir", type=Path, default=Path("report/figures"))
    args = parser.parse_args(argv)

    tracker = run_fact_check(
        report_path=args.report,
        data_dir=args.data_dir,
        figures_dir=args.figures_dir,
    )

    print("=== BkitEvsim Fact-Check Verification Summary ===")
    for sec, (p, f) in sorted(tracker.section_counts.items()):
        status = "PASS" if f == 0 else "FAIL"
        print(f"  [{status}] {sec:<22}: {p} passed, {f} failed")

    print(f"\nTotal checks: {tracker.passes + len(tracker.failures)} | Passed: {tracker.passes} | Failed: {len(tracker.failures)}")
    if tracker.failures:
        print("\nItemized Failures:")
        for item in tracker.failures:
            print(f"  - {item}")
        return 1

    print("\nALL FACT-CHECK VERIFICATIONS PASSED WITH ZERO DISCREPANCIES.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
