# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""
Automated, adversarial Phase 2 fact-check verifier for ``report/REPORT.md``,
``report/README.md``, ``report/data/{g14_raw_runs.csv,g14_summary.csv,
table22_t_sensitivity.csv,validation_v1_v5.csv,summary.json}``,
``bkitevsim/models/``, ``scenarios/queuing_network_async.py``, and
``report/figures/*.svg``.

Usage:
    python -m benchmarks.fact_check_report
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import inspect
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

from benchmarks.run_phase2_experiments import (
    F_IO_LEVELS,
    G14_END_TIME_MS,
    G14_WARMUP_MS,
    MECHANISMS,
    PRIMARY_AND_EXPLANATORY_METRICS,
    RHO_1_LEVELS,
    TABLE15_C,
    TABLE15_K,
    TABLE15_MEAN_S1,
    TABLE15_MEAN_S2,
    TABLE15_T,
    arrival_rate_from_rho1,
    mean_d_from_f_io,
)
from bkitevsim.models import ClientLP, SimulationConfig, run_simulation
from scenarios.queuing_network_async import theoretical_jackson_pe5

COPYRIGHT_PREFIX = "# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM"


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
        ok = math.isfinite(reported) and math.isfinite(actual) and diff <= tol
        self.record(
            section,
            ok,
            f"{label}: reported={reported} vs actual={actual:.8g} (|diff|={diff:.6g} > tol={tol})",
        )


def _tol_for_decimals(num_str: str) -> float:
    """Return strict rounding tolerance from decimal places in a formatted token."""
    clean = num_str.strip().rstrip("%").replace(",", "")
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


def _clean_md_cell(cell: str) -> str:
    return (
        cell.replace("`", "")
        .replace("**", "")
        .replace("$", "")
        .replace("\\approx", "")
        .replace("\\times", "e")
        .strip()
    )


def _parse_mean_ci(cell: str) -> Tuple[float, str, Optional[float], Optional[str]]:
    """Parse ``mean ± ci95`` or single number cell, preserving decimal strings."""
    cleaned = _clean_md_cell(cell).replace("%", "").replace(",", "").strip()
    if "±" in cleaned or "\\pm" in cleaned:
        sep = "±" if "±" in cleaned else "\\pm"
        left, right = [part.strip() for part in cleaned.split(sep, 1)]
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
        return [c.strip() for c in row_str.strip("|").split("|")]

    headers = split_row(table_lines[0])
    rows = [split_row(r) for r in table_lines[2:]]
    return headers, rows


def _has_nonfinite_json(obj: Any) -> bool:
    if isinstance(obj, float):
        return not math.isfinite(obj)
    if isinstance(obj, dict):
        return any(_has_nonfinite_json(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_has_nonfinite_json(v) for v in obj)
    return False


# ---------------------------------------------------------------------------
# 1. Data Integrity, Conservation & Per-Request Identity
# ---------------------------------------------------------------------------


def verify_data_integrity(
    data_dir: Path,
    tracker: AuditTracker,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, Dict[str, Any]]:
    sec = "1_DATA_INTEGRITY"

    g14_raw = pd.read_csv(data_dir / "g14_raw_runs.csv")
    g14_sum = pd.read_csv(data_dir / "g14_summary.csv")
    t22_raw = pd.read_csv(data_dir / "table22_t_sensitivity.csv")
    val_raw = pd.read_csv(data_dir / "validation_v1_v5.csv")
    summary_json = json.loads((data_dir / "summary.json").read_text(encoding="utf-8"))

    expected_shapes = [
        ("g14_raw_runs.csv", g14_raw, 1440, 38),
        ("g14_summary.csv", g14_sum, 48, 71),
        ("table22_t_sensitivity.csv", t22_raw, 90, 42),
        ("validation_v1_v5.csv", val_raw, 560, 41),
    ]
    for name, df, exp_rows, exp_cols in expected_shapes:
        tracker.record(sec, len(df) == exp_rows, f"{name} rows={len(df)} != {exp_rows}")
        tracker.record(sec, df.shape[1] == exp_cols, f"{name} cols={df.shape[1]} != {exp_cols}")
        nan_cnt = int(df.isna().sum().sum())
        tracker.record(sec, nan_cnt == 0, f"{name} contains {nan_cnt} NaNs")

    required_json_keys = {
        "metadata",
        "pilot",
        "g14_summary",
        "g14_pairwise_contrasts",
        "table22_summary",
        "validation_v1_v5_summary",
        "section10_verification",
    }
    tracker.record(
        sec,
        required_json_keys.issubset(summary_json.keys()),
        f"summary.json missing keys: {required_json_keys - set(summary_json.keys())}",
    )
    tracker.record(
        sec,
        not _has_nonfinite_json(summary_json),
        "summary.json contains NaN or Inf values",
    )

    # Conservation & Little's Law recomputation on every raw CSV row
    for name, df in (
        ("g14_raw_runs.csv", g14_raw),
        ("table22_t_sensitivity.csv", t22_raw),
        ("validation_v1_v5.csv", val_raw),
    ):
        cons_flag = bool(df["conservation_ok"].all())
        tracker.record(sec, cons_flag, f"{name} has conservation_ok=False rows")
        recomp_cons = (
            df["total_sent"]
            == (df["total_completed"] + df["total_rejected"] + df["final_in_server"])
        )
        tracker.record(
            sec,
            bool(recomp_cons.all()),
            f"{name} exact sent==completed+rejected+in_server failed on {int((~recomp_cons).sum())} rows",
        )
        # Recompute Little's Law ratio from E_n, X, E_r
        valid_xr = (df["X"] > 0.0) & (df["E_r"] > 0.0)
        recomp_ll = np.where(valid_xr, df["E_n"] / (df["X"] * df["E_r"]), 1.0)
        ll_diff = float(np.max(np.abs(recomp_ll - df["littles_law_ratio"].to_numpy())))
        tracker.record(
            sec,
            ll_diff < 1e-12,
            f"{name} littles_law_ratio recompute max diff {ll_diff:.3e} >= 1e-12",
        )

    # Live invariant-checked runs (check_invariants=True) for max_identity_err < 1e-10
    invariant_cases = [
        ("EL_light", SimulationConfig(mechanism="EL", c=1, K=200, arrival_rate=0.04, end_time=10_000.0, warmup_time=1_000.0, seed=101, check_invariants=True)),
        ("KT_overload", SimulationConfig(mechanism="KT", c=4, T=32, K=200, mean_d=190.0, arrival_rate=0.5, end_time=10_000.0, warmup_time=1_000.0, seed=102, check_invariants=True)),
        ("VT_medium", SimulationConfig(mechanism="VT", c=4, K=200, mean_d=90.0, arrival_rate=0.25, end_time=10_000.0, warmup_time=1_000.0, seed=103, check_invariants=True)),
    ]
    for label, cfg in invariant_cases:
        res = run_simulation(cfg)
        tracker.record(sec, bool(res["conservation_ok"]), f"Live {label} conservation_ok is False")
        err = float(res["max_identity_err"])
        tracker.record(
            sec,
            err < 1e-10,
            f"Live {label} max_identity_err={err:.3e} >= 1e-10",
        )

    return g14_raw, g14_sum, t22_raw, val_raw, summary_json


# ---------------------------------------------------------------------------
# 2. Independent Recomputation (CSVs -> Summary CSV & JSON & Welch Contrasts)
# ---------------------------------------------------------------------------


def _recompute_group_stats(vals: np.ndarray) -> Tuple[int, float, float, float, float, float]:
    n = int(vals.size)
    mean_v = float(np.mean(vals))
    if n > 1:
        std_v = float(np.std(vals, ddof=1))
        t_crit = float(stats.t.ppf(0.975, df=n - 1))
        hw = t_crit * std_v / math.sqrt(n)
    else:
        std_v = 0.0
        hw = 0.0
    return n, mean_v, std_v, hw, mean_v - hw, mean_v + hw


def verify_recomputation(
    g14_raw: pd.DataFrame,
    g14_sum: pd.DataFrame,
    t22_raw: pd.DataFrame,
    val_raw: pd.DataFrame,
    summary_json: Dict[str, Any],
    tracker: AuditTracker,
) -> None:
    sec = "2_RECOMPUTATION"

    # A. G14: 48 groups x 13 metrics across g14_summary.csv & summary.json
    g14_cols = ["mechanism", "f_IO", "rho_1", "mean_d", "arrival_rate"]
    g14_groups = list(g14_raw.groupby(g14_cols, sort=False))
    tracker.record(sec, len(g14_groups) == 48, f"G14 group count={len(g14_groups)} != 48")
    tracker.record(
        sec,
        len(summary_json["g14_summary"]) == 48,
        f"summary.json g14_summary len={len(summary_json['g14_summary'])} != 48",
    )

    csv_lookup = {
        (str(r["mechanism"]), float(r["f_IO"]), float(r["rho_1"])): r
        for _, r in g14_sum.iterrows()
    }
    json_lookup = {
        (str(r["mechanism"]), float(r["f_IO"]), float(r["rho_1"])): r
        for r in summary_json["g14_summary"]
    }

    for keys, grp in g14_groups:
        mech, f_io, rho_1, _, _ = keys
        k = (str(mech), float(f_io), float(rho_1))
        srow = csv_lookup.get(k)
        jrec = json_lookup.get(k)
        tracker.record(sec, srow is not None and jrec is not None, f"Missing G14 summary key {k}")
        if srow is None or jrec is None:
            continue
        tracker.record(sec, int(srow["n_reps"]) == 30 and int(jrec["n_reps"]) == 30, f"G14 {k} n_reps != 30")

        for m in PRIMARY_AND_EXPLANATORY_METRICS:
            n, mean_v, std_v, hw, lo, hi = _recompute_group_stats(grp[m].to_numpy(dtype=np.float64))
            recomp = np.array([mean_v, std_v, hw, lo, hi], dtype=np.float64)
            csv_arr = np.array(
                [
                    float(srow[f"{m}_mean"]),
                    float(srow[f"{m}_std"]),
                    float(srow[f"{m}_ci95_hw"]),
                    float(srow[f"{m}_ci95_lo"]),
                    float(srow[f"{m}_ci95_hi"]),
                ],
                dtype=np.float64,
            )
            jm = jrec["metrics"][m]
            json_arr = np.array(
                [
                    float(jm["mean"]),
                    float(jm["std"]),
                    float(jm["ci95_hw"]),
                    float(jm["ci95_lo"]),
                    float(jm["ci95_hi"]),
                ],
                dtype=np.float64,
            )
            tracker.record(
                sec,
                bool(np.allclose(recomp, csv_arr, atol=1e-9, rtol=1e-9)),
                f"G14 {k}.{m} g14_summary.csv mismatch: {recomp} vs {csv_arr}",
            )
            tracker.record(
                sec,
                bool(np.allclose(recomp, json_arr, atol=1e-9, rtol=1e-9)),
                f"G14 {k}.{m} summary.json mismatch: {recomp} vs {json_arr}",
            )

    # B. Table 22: 3 groups x 13 metrics
    t22_groups = list(t22_raw.groupby(["mechanism", "T", "f_IO", "rho_1", "analytical_X_max"], sort=False))
    tracker.record(sec, len(t22_groups) == 3, f"Table 22 group count={len(t22_groups)} != 3")
    t22_json_map = {int(r["T"]): r for r in summary_json["table22_summary"]}
    for (_, t_cap, _, _, _), grp in t22_groups:
        jrec = t22_json_map.get(int(t_cap))
        tracker.record(sec, jrec is not None, f"Missing Table 22 summary T={t_cap}")
        if jrec is None:
            continue
        tracker.record(sec, int(jrec["n_reps"]) == 30, f"Table 22 T={t_cap} n_reps != 30")
        for m in PRIMARY_AND_EXPLANATORY_METRICS:
            _, mean_v, std_v, hw, lo, hi = _recompute_group_stats(grp[m].to_numpy(dtype=np.float64))
            recomp = np.array([mean_v, std_v, hw, lo, hi], dtype=np.float64)
            jm = jrec["metrics"][m]
            json_arr = np.array([jm["mean"], jm["std"], jm["ci95_hw"], jm["ci95_lo"], jm["ci95_hi"]], dtype=np.float64)
            tracker.record(
                sec,
                bool(np.allclose(recomp, json_arr, atol=1e-9, rtol=1e-9)),
                f"Table 22 T={t_cap}.{m} mismatch",
            )

    # C. Validation V1-V5: 56 groups x 13 metrics
    val_cols = ["scenario", "point_label", "mechanism", "io_dist", "load_pct", "arrival_rate", "T", "K"]
    val_groups = list(val_raw.groupby(val_cols, sort=False))
    tracker.record(sec, len(val_groups) == 56, f"Validation group count={len(val_groups)} != 56")
    val_json_map = {
        (str(r["scenario"]), str(r["point_label"]), str(r["mechanism"]), str(r["io_dist"])): r
        for r in summary_json["validation_v1_v5_summary"]
    }
    for keys, grp in val_groups:
        scen, lbl, mech, io_d, *_ = keys
        vk = (str(scen), str(lbl), str(mech), str(io_d))
        jrec = val_json_map.get(vk)
        tracker.record(sec, jrec is not None, f"Missing validation summary key {vk}")
        if jrec is None:
            continue
        tracker.record(sec, int(jrec["n_reps"]) == 10, f"Validation {vk} n_reps != 10")
        for m in PRIMARY_AND_EXPLANATORY_METRICS:
            _, mean_v, std_v, hw, lo, hi = _recompute_group_stats(grp[m].to_numpy(dtype=np.float64))
            recomp = np.array([mean_v, std_v, hw, lo, hi], dtype=np.float64)
            jm = jrec["metrics"][m]
            json_arr = np.array([jm["mean"], jm["std"], jm["ci95_hw"], jm["ci95_lo"], jm["ci95_hi"]], dtype=np.float64)
            tracker.record(
                sec,
                bool(np.allclose(recomp, json_arr, atol=1e-9, rtol=1e-9)),
                f"Validation {vk}.{m} mismatch",
            )

    # D. Pairwise Welch's t-tests (48 contrasts x 5 metrics = 240 checks)
    contrasts = summary_json["g14_pairwise_contrasts"]
    tracker.record(sec, len(contrasts) == 48, f"Pairwise contrast count={len(contrasts)} != 48")
    for entry in contrasts:
        f_io = float(entry["f_IO"])
        rho_1 = float(entry["rho_1"])
        m_a, m_b = str(entry["pair"]).split("_vs_", 1)
        sub = g14_raw[
            np.isclose(g14_raw["f_IO"], f_io) & np.isclose(g14_raw["rho_1"], rho_1)
        ]
        df_a = sub[sub["mechanism"] == m_a].sort_values("seed")
        df_b = sub[sub["mechanism"] == m_b].sort_values("seed")
        tracker.record(
            sec,
            list(df_a["seed"]) == list(df_b["seed"]) and len(df_a) == 30,
            f"CRN seed alignment failed for {(f_io, rho_1, m_a, m_b)}",
        )
        for metric, comp_data in entry["comparisons"].items():
            a = df_a[metric].to_numpy(dtype=np.float64)
            b = df_b[metric].to_numpy(dtype=np.float64)
            diff = a - b
            diff_mean = float(np.mean(diff))
            diff_std = float(np.std(diff, ddof=1))
            if np.allclose(a, b, rtol=1e-12, atol=1e-12):
                t_exp, p_exp = 0.0, 1.0
            elif np.std(a, ddof=1) == 0.0 and np.std(b, ddof=1) == 0.0:
                t_exp = float("inf") if diff_mean > 0 else float("-inf")
                p_exp = 0.0
            else:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", RuntimeWarning)
                    t_res = stats.ttest_ind(a, b, equal_var=False)
                t_exp = float(t_res.statistic) if np.isfinite(t_res.statistic) else 0.0
                p_exp = float(t_res.pvalue) if np.isfinite(t_res.pvalue) else 1.0

            if len(diff) > 1 and diff_std > 0.0:
                hw_exp = float(stats.t.ppf(0.975, df=len(diff) - 1)) * diff_std / math.sqrt(len(diff))
            else:
                hw_exp = 0.0

            recomp = np.array([float(np.mean(a)), float(np.mean(b)), diff_mean, hw_exp, t_exp, p_exp])
            stored = np.array(
                [
                    float(comp_data["mean_a"]),
                    float(comp_data["mean_b"]),
                    float(comp_data["diff_a_minus_b"]),
                    float(comp_data["paired_ci95_hw"]),
                    float(comp_data["welch_t"]),
                    float(comp_data["welch_p"]),
                ]
            )
            ok = bool(np.allclose(recomp, stored, atol=1e-9, rtol=1e-9)) and (
                bool(comp_data["significant_0_05"]) == bool(p_exp < 0.05)
            )
            tracker.record(
                sec,
                ok,
                f"Welch {entry['pair']} f_IO={f_io} rho_1={rho_1} {metric}: recomp={recomp} vs stored={stored}",
            )


# ---------------------------------------------------------------------------
# 3. Design Conformance (Table 15, G8 CRN 4-Stream, No Invented Constants)
# ---------------------------------------------------------------------------


def verify_design_conformance(
    g14_raw: pd.DataFrame,
    g14_sum: pd.DataFrame,
    t22_raw: pd.DataFrame,
    summary_json: Dict[str, Any],
    tracker: AuditTracker,
) -> None:
    sec = "3_DESIGN_CONFORMANCE"

    # SimulationConfig defaults match Table 15
    cfg_kt = SimulationConfig(mechanism="KT")
    cfg_el = SimulationConfig(mechanism="EL")
    cfg_vt = SimulationConfig(mechanism="VT")
    tracker.record(sec, cfg_kt.effective_c == 4 and cfg_vt.effective_c == 4 and cfg_el.effective_c == 1, "Table 15 c / EL_c mismatch")
    tracker.record(sec, cfg_kt.T == 200 and cfg_kt.K == 1000, f"Table 15 T={cfg_kt.T}, K={cfg_kt.K}")
    tracker.record(sec, cfg_kt.mean_s1 == 5.0 and cfg_kt.mean_s2 == 5.0, "Table 15 mean_s1/s2 != 5.0")
    tracker.record(sec, cfg_kt.end_time == 800_000.0 and cfg_kt.warmup_time == 80_000.0, "G14 horizon/warmup mismatch")
    tracker.record(sec, cfg_kt.service_dist == "exponential" and cfg_kt.io_dist == "exponential", "G6 distributions not exponential")

    # summary.json metadata Table 15 constants
    c15 = summary_json["metadata"]["constants_table15"]
    expected_c15 = {
        "c": 4,
        "EL_c": 1,
        "T": 200,
        "K": 1000,
        "mean_s1_ms": 5.0,
        "mean_s2_ms": 5.0,
        "end_time_ms": 800_000.0,
        "warmup_ms": 80_000.0,
        "service_dist": "exponential",
        "io_dist": "exponential",
    }
    for k, v in expected_c15.items():
        tracker.record(sec, c15.get(k) == v, f"summary.json constants_table15[{k}]={c15.get(k)} != {v}")

    # Every row in g14_raw_runs.csv adheres strictly to Table 15 & Table 19 formulas
    expected_c = np.where(g14_raw["mechanism"] == "EL", 1, 4)
    expected_T = np.where(g14_raw["mechanism"] == "KT", 200, 0)
    tracker.record(sec, bool((g14_raw["c"] == expected_c).all()), "g14_raw_runs c mismatch")
    tracker.record(sec, bool((g14_raw["T"] == expected_T).all()), "g14_raw_runs T mismatch")
    tracker.record(sec, bool((g14_raw["K"] == 1000).all()), "g14_raw_runs K != 1000")
    tracker.record(
        sec,
        bool((g14_raw["mean_s1"] == 5.0).all() and (g14_raw["mean_s2"] == 5.0).all()),
        "g14_raw_runs mean_s1/mean_s2 != 5.0",
    )
    tracker.record(
        sec,
        bool((g14_raw["end_time"] == 800_000.0).all() and (g14_raw["warmup_time"] == 80_000.0).all()),
        "g14_raw_runs horizon/warmup != 800000/80000",
    )
    exp_d = (g14_raw["f_IO"] / (1.0 - g14_raw["f_IO"])) * 10.0
    exp_lam = g14_raw["rho_1"] / 10.0
    tracker.record(
        sec,
        bool(np.allclose(g14_raw["mean_d"], exp_d, atol=1e-5)),
        "g14_raw_runs mean_d != (f_IO/(1-f_IO))*10",
    )
    tracker.record(
        sec,
        bool(np.allclose(g14_raw["arrival_rate"], exp_lam, atol=1e-6)),
        "g14_raw_runs arrival_rate != rho_1/10",
    )
    tracker.record(
        sec,
        set(g14_raw["seed"].unique()) == set(range(1000, 1030)),
        "g14_raw_runs seed set != 1000..1029",
    )

    # G8: 4-stream CRN separation via SeedSequence(seed).spawn(4)
    client_src = inspect.getsource(ClientLP)
    tracker.record(
        sec,
        "SeedSequence(config.seed)" in client_src and ".spawn(4)" in client_src,
        "ClientLP missing SeedSequence(config.seed).spawn(4)",
    )
    # Behavioral CRN check: changing mean_d does NOT disturb arrival stream
    r_d10 = run_simulation(SimulationConfig(mechanism="VT", mean_d=10.0, arrival_rate=0.05, end_time=5_000.0, warmup_time=500.0, seed=1000, record_traces=True))
    r_d90 = run_simulation(SimulationConfig(mechanism="VT", mean_d=90.0, arrival_rate=0.05, end_time=5_000.0, warmup_time=500.0, seed=1000, record_traces=True))
    send_map_10 = {t["request_id"]: t["send_time"] for t in r_d10["traces"]}
    send_map_90 = {t["request_id"]: t["send_time"] for t in r_d90["traces"]}
    common_ids = set(send_map_10) & set(send_map_90)
    tracker.record(
        sec,
        r_d10["total_sent"] == r_d90["total_sent"]
        and len(common_ids) > 100
        and all(send_map_10[k] == send_map_90[k] for k in common_ids),
        "G8 failure: changing mean_d altered arrival stream",
    )

    # Absence of invented constants & out-of-design scenarios in models/ and G14/Table22
    forbidden_tokens = (
        "cpu_speed_factor",
        "dispatch_overhead_ms",
        "ctx_switch_overhead_ms",
        "pinning_prob",
        "libuv_offloads",
        "base_memory_mb",
        "per_task_memory_kb",
        "per_thread_stack_kb",
        "blocking_and_pinning",
        "bursty_saturation",
        "nodejs",
        "java_loom",
    )
    models_text = "\n".join(p.read_text(encoding="utf-8") for p in Path("bkitevsim/models").glob("*.py"))
    for tok in forbidden_tokens:
        tracker.record(sec, tok not in models_text, f"Forbidden Phase 1 token {tok!r} found in bkitevsim/models/")

    g14_t22_blob = (
        g14_raw.to_string() + "\n" + g14_sum.to_string() + "\n" + t22_raw.to_string()
        + "\n" + json.dumps(
            {
                "metadata": summary_json["metadata"],
                "g14_summary": summary_json["g14_summary"],
                "table22_summary": summary_json["table22_summary"],
            }
        )
    )
    for tok in forbidden_tokens:
        tracker.record(sec, tok not in g14_t22_blob, f"Out-of-design token {tok!r} found in G14/Table22 data")


# ---------------------------------------------------------------------------
# 4. Section 10 Verification Results (C1-C6c, Table 30, Table 11, Little, Equiv, Jackson)
# ---------------------------------------------------------------------------


def _mmck_exact(lam: float, mu: float, c: int, K: int) -> Dict[str, float]:
    a = lam / mu
    q = [1.0]
    for k in range(1, K + 1):
        q.append(q[-1] * (a / (k if k <= c else c)))
    tot = sum(q)
    p = [x / tot for x in q]
    p_rej = p[K]
    x = lam * (1.0 - p_rej)
    e_n = sum(k * p[k] for k in range(K + 1))
    e_nq = sum((k - c) * p[k] for k in range(c, K + 1))
    return {"P_rej": p_rej, "X": x, "E_n": e_n, "E_r": e_n / x, "U": (e_n - e_nq) / c, "E_nq": e_nq}


def verify_section10(
    g14_sum: pd.DataFrame,
    summary_json: Dict[str, Any],
    tracker: AuditTracker,
) -> None:
    sec = "4_SECTION10"
    s10 = summary_json["section10_verification"]

    # 1. C1-C6c (10 cases)
    c1_c6c = s10["c1_to_c6c"]
    tracker.record(sec, len(c1_c6c) == 10, f"c1_to_c6c count={len(c1_c6c)} != 10")

    expected_c_cases: Dict[str, Dict[str, float]] = {
        "C1_EL_MM1_5": _mmck_exact(0.08, 0.1, 1, 5),
        "C1_KT_MM1_5": _mmck_exact(0.08, 0.1, 1, 5),
        "C2_VT_MM2_6": _mmck_exact(0.16, 0.1, 2, 6),
        "C3_VT_ErlangB": _mmck_exact(0.30, 0.1, 4, 4),
        "C4_VT_MM4": {**_mmck_exact(0.32, 0.1, 4, 2000), "P_rej": 0.0},
        "C5_VT_MMinf": {"P_rej": 0.0, "X": 0.20, "E_n": 2.0, "E_r": 10.0, "U": 0.01, "E_nq": 0.0},
        "C5_KT_MMinf": {"P_rej": 0.0, "X": 0.20, "E_n": 2.0, "E_r": 10.0, "U": 0.01, "E_nq": 0.0},
    }
    for cname, lam, c_val in (("C6a_EL_OpenNet", 0.08, 1), ("C6b_VT_OpenNet", 0.30, 4), ("C6c_KT_OpenNet", 0.30, 4)):
        cpu = _mmck_exact(2.0 * lam, 0.2, c_val, 1000)
        e_nio = lam * 40.0
        e_n = cpu["E_n"] + e_nio
        expected_c_cases[cname] = {
            "P_rej": 0.0,
            "X": lam,
            "U": cpu["U"],
            "E_nq": cpu["E_nq"],
            "E_nio": e_nio,
            "E_n": e_n,
            "E_r": e_n / lam,
        }

    for cname, exp_dict in expected_c_cases.items():
        rec = c1_c6c.get(cname)
        tracker.record(sec, rec is not None, f"Missing {cname} in c1_to_c6c")
        if rec is None:
            continue
        tracker.record(sec, rec["n_reps"] == 30, f"{cname} n_reps={rec['n_reps']} != 30")
        tracker.record(sec, bool(rec["all_conservation_ok"]), f"{cname} conservation failed")
        tracker.record(sec, bool(rec["all_covered_by_95ci"]), f"{cname} not all covered by 95% CI")
        for m, exp_v in exp_dict.items():
            mdata = rec["metrics"][m]
            tracker.check_close(sec, f"{cname}.{m} expected", float(mdata["expected"]), exp_v, 1e-10)
            covered = float(mdata["ci95_lo"]) <= exp_v <= float(mdata["ci95_hi"])
            tracker.record(sec, covered, f"{cname}.{m} expected={exp_v} outside [{mdata['ci95_lo']}, {mdata['ci95_hi']}]")

    # 2. Table 30 Overload Ceilings (9 cases)
    t30 = s10["table30_overload_ceilings"]
    tracker.record(sec, len(t30) == 9, f"table30 len={len(t30)} != 9")
    exp_t30 = {
        ("EL", 10.0): (0.1, 1.0),
        ("EL", 40.0): (0.1, 1.0),
        ("EL", 190.0): (0.1, 1.0),
        ("VT", 10.0): (0.4, 1.0),
        ("VT", 40.0): (0.4, 1.0),
        ("VT", 190.0): (0.4, 1.0),
        ("KT", 10.0): (0.4, 1.0),
        ("KT", 40.0): (0.4, 1.0),
        ("KT", 190.0): (0.16, 0.4),
    }
    for row in t30:
        key = (str(row["mechanism"]), float(row["mean_d"]))
        ex, eu = exp_t30[key]
        rel_x = abs(float(row["measured_X"]) - ex) / ex
        rel_u = abs(float(row["measured_U"]) - eu) / eu
        tracker.record(sec, bool(row["conservation_ok"]), f"Table30 {key} conservation_ok=False")
        tracker.record(sec, rel_x < 0.02 and bool(row["within_2pct"]), f"Table30 {key} rel_err_X={rel_x:.4f}")
        tracker.record(sec, rel_u < 0.02, f"Table30 {key} rel_err_U={rel_u:.4f}")

    # 3. Table 11 Hand-Traces
    t11 = s10["table11_hand_traces"]
    exp_t11 = {
        "EL": (9.833333333333334, 0.8333333333333334, 0.0),
        "VT": (9.0, 0.0, 0.0),
        "KT": (11.166666666666666, 0.0, 2.1666666666666665),
    }
    for mech, (er, wc, wt) in exp_t11.items():
        rec = t11[mech]
        tracker.record(
            sec,
            rec["total_sent"] == 4 and rec["total_completed"] == 3 and rec["total_rejected"] == 1 and bool(rec["req4_rejected"]) and bool(rec["conservation_ok"]),
            f"Table11 {mech} counts/reject mismatch: {rec}",
        )
        tracker.check_close(sec, f"Table11 {mech} E_r", float(rec["E_r"]), er, 1e-12)
        tracker.check_close(sec, f"Table11 {mech} E_w_core", float(rec["E_w_core"]), wc, 1e-12)
        tracker.check_close(sec, f"Table11 {mech} E_w_thread", float(rec["E_w_thread"]), wt, 1e-12)

    # 4. Little's Law (3 cases in [0.999, 1.001] + G14 48-group check)
    ll3 = s10["littles_law_3cases"]
    tracker.record(sec, len(ll3) == 3, f"littles_law_3cases len={len(ll3)} != 3")
    for item in ll3:
        ratio = float(item["ratio"])
        tracker.record(sec, 0.999 <= ratio <= 1.001 and bool(item["within_1e_3"]), f"Little 3-case {item['mechanism']} ratio={ratio}")
    g14_ll_lo = float(g14_sum["littles_law_ratio_mean"].min())
    g14_ll_hi = float(g14_sum["littles_law_ratio_mean"].max())
    tracker.record(sec, 0.999 <= g14_ll_lo and g14_ll_hi <= 1.001, f"G14 group Little ratio range [{g14_ll_lo:.6f}, {g14_ll_hi:.6f}] outside [0.999, 1.001]")

    # 5. Equivalences & 2-Dispatcher Parity
    eq = s10["equivalences"]
    tracker.record(sec, float(eq["EL_vs_VT_c1_max_abs_diff"]) == 0.0, f"EL vs VT(c=1) diff={eq['EL_vs_VT_c1_max_abs_diff']}")
    tracker.record(sec, float(eq["KT_T_ge_K_vs_VT_max_abs_diff"]) == 0.0, f"KT(T>=K) vs VT diff={eq['KT_T_ge_K_vs_VT_max_abs_diff']}")

    dp = s10["dispatcher_parity"]
    for mech in MECHANISMS:
        tracker.record(
            sec,
            float(dp[mech]["max_abs_diff"]) == 0.0 and bool(dp[mech]["exact_match"]),
            f"Dispatcher parity {mech} diff={dp[mech]['max_abs_diff']}",
        )

    # 6. Jackson pe5
    jp = s10["jackson_pe5"]
    tracker.record(sec, jp["n_reps"] == 15 and bool(jp["all_flow_conserved"]), f"Jackson pe5 n_reps={jp['n_reps']}, flow={jp['all_flow_conserved']}")
    th_j = theoretical_jackson_pe5(4.0)
    j_map = {
        "rho_io": th_j["theoretical_rho_io"],
        "rho_cpu": th_j["theoretical_rho_cpu"],
        "rho_printer": th_j["theoretical_rho_printer"],
        "rho_disk": th_j["theoretical_rho_disk"],
        "mean_in_system": th_j["theoretical_mean_in_system"],
        "mean_response_s": th_j["theoretical_mean_response_s"],
        "throughput_rps": 4.0,
    }
    for k, th_v in j_map.items():
        m = jp["metrics"][k]
        tracker.check_close(sec, f"Jackson {k} theoretical", float(m["theoretical"]), th_v, 1e-10)
        covered = float(m["ci95_lo"]) <= th_v <= float(m["ci95_hi"])
        tracker.record(sec, covered and bool(m["covered_by_95ci"]), f"Jackson {k} th={th_v} outside CI [{m['ci95_lo']}, {m['ci95_hi']}]")


# ---------------------------------------------------------------------------
# 5. SVG XML Validation & Consistency
# ---------------------------------------------------------------------------


def verify_svg_figures(
    figures_dir: Path,
    g14_sum: pd.DataFrame,
    summary_json: Dict[str, Any],
    tracker: AuditTracker,
) -> None:
    sec = "5_SVG_FIGURES"
    svg_specs = [
        ("fig1_g14_throughput_rejection.svg", 10, ["0.5", "0.9", "1.5", "3"], True),
        ("fig2_g14_latency_io.svg", 10, ["0.5", "0.9", "1.5", "3"], True),
        ("fig3_g14_queues_utilization.svg", 10, ["0.5", "0.9", "1.5", "3"], True),
        ("fig4_t_sensitivity_table22.svg", 4, ["T=50", "T=100", "T=200"], False),
        ("fig5_validation_v1_v5.svg", 10, ["Exp I/O", "Det I/O", "50%", "80%", "100%", "110%"], True),
    ]

    for fname, min_polylines, expected_ticks, check_mech_legend in svg_specs:
        p = figures_dir / fname
        tracker.record(sec, p.exists(), f"Missing SVG {p}")
        if not p.exists():
            continue
        raw_txt = p.read_text(encoding="utf-8")
        for bad_tok in ("NaN", "nan", "undefined", "None", "Infinity"):
            tracker.record(sec, bad_tok not in raw_txt, f"{fname} contains forbidden token {bad_tok!r}")

        try:
            root = ET.parse(p).getroot()
            tracker.record(sec, root.tag.endswith("svg"), f"{fname} root tag {root.tag}")
        except ET.ParseError as exc:
            tracker.record(sec, False, f"{fname} XML parse error: {exc}")
            continue

        texts = [el.text.strip() for el in root.iter() if el.tag.endswith("text") and el.text]
        polylines = [el for el in root.iter() if el.tag.endswith("polyline")]
        circles = [el for el in root.iter() if el.tag.endswith("circle")]
        rects = [el for el in root.iter() if el.tag.endswith("rect")]

        tracker.record(
            sec,
            len(polylines) >= min_polylines and len(circles) >= 9 and len(rects) >= 4,
            f"{fname} sparse geometry: polylines={len(polylines)}, circles={len(circles)}, rects={len(rects)}",
        )
        for tick in expected_ticks:
            tracker.record(sec, tick in texts, f"{fname} missing expected tick {tick!r}")

        if check_mech_legend:
            for lbl in (
                "EL (Event Loop, c=1)",
                "KT (Kernel Threads, c=4, T=200)",
                "VT (Virtual Threads, c=4)",
            ):
                tracker.record(sec, lbl in texts, f"{fname} missing legend {lbl!r}")

    # Verify Fig 1 capacity annotation & Fig 4 baseline annotation against data
    fig1_txt = (figures_dir / "fig1_g14_throughput_rejection.svg").read_text(encoding="utf-8")
    tracker.record(sec, "KT T=200 cap 0.2" in fig1_txt, "fig1 missing KT T=200 cap 0.2 annotation")
    fig4_txt = (figures_dir / "fig4_t_sensitivity_table22.svg").read_text(encoding="utf-8")
    tracker.record(sec, "VT baseline (0.30)" in fig4_txt, "fig4 missing VT baseline (0.30) annotation")
    # Ensure plotted G14 X_mean + CI never exceeds fig1 y_max=0.42
    max_x_ci = float((g14_sum["X_mean"] + g14_sum["X_ci95_hw"]).max())
    tracker.record(sec, max_x_ci <= 0.42, f"G14 max X+CI={max_x_ci:.4f} exceeds fig1 y_max=0.42")
    # Ensure Table 22 max E_r + CI fits fig4 panel B y_max=22000
    max_t22_er = max(r["metrics"]["E_r"]["ci95_hi"] for r in summary_json["table22_summary"])
    tracker.record(sec, max_t22_er <= 22000.0, f"Table 22 max E_r+CI={max_t22_er:.2f} exceeds fig4 y_max=22000")


# ---------------------------------------------------------------------------
# 6. Report Tables, Prose, README, Copyright & Provenance Verification
# ---------------------------------------------------------------------------


def verify_report_and_provenance(
    report_path: Path,
    readme_path: Path,
    g14_raw: pd.DataFrame,
    g14_sum: pd.DataFrame,
    t22_raw: pd.DataFrame,
    val_raw: pd.DataFrame,
    summary_json: Dict[str, Any],
    tracker: AuditTracker,
) -> None:
    sec = "6_REPORT_PROSE"
    report_text = report_path.read_text(encoding="utf-8")
    readme_text = readme_path.read_text(encoding="utf-8")

    meta = summary_json["metadata"]
    pilot = summary_json["pilot"]
    s10 = summary_json["section10_verification"]

    # 1. Forbidden Phase 1 product-biased / erroneous claims must be absent
    forbidden_report_phrases = (
        "Bun > Loom > Node",
        "goodput degrades",
        "degrades goodput",
        "NodeJSRuntimeLP",
        "BunRuntimeLP",
        "JavaLoomRuntimeLP",
        "cpu_speed_factor",
    )
    for phrase in forbidden_report_phrases:
        tracker.record(sec, phrase not in report_text, f"REPORT.md contains forbidden Phase 1 phrase: {phrase!r}")
        tracker.record(sec, phrase not in readme_text, f"report/README.md contains forbidden Phase 1 phrase: {phrase!r}")

    # 2. Header scope & pilot telemetry checks
    m_hdr = re.search(
        r"`1,440`\s*G14 factorial runs.*?\(`48`\s*configs.*?`30`\s*CRN seeds.*?\).*?"
        r"`90`\s*Table 22.*?\(`3`\s*configs.*?`30`\s*seeds\).*?"
        r"`560`\s*Section 11 validation runs.*?\(`V1–V5`.*?`10`\s*seeds.*?\).*?"
        r"`300`\s*Section 10 reduction runs.*?"
        r"`15`\s*Jackson `pe5` runs.*?\(`2,405`\s*checkpointed replications.*?`([0-9.]+)s`\s*wall time",
        report_text,
    )
    tracker.record(sec, m_hdr is not None, "REPORT.md header dataset scope regex did not match")
    if m_hdr:
        tracker.check_close(sec, "Header total_suite_wall_s", float(m_hdr.group(1)), float(meta["total_suite_wall_s"]), 0.015)

    # Pilot benchmark line
    m_pilot = re.search(
        r"Pilot Benchmark.*?finished in\s*\*\*`([0-9.]+)s`\*\*.*?`([0-9,]+)`\s*events,\s*"
        r"\$X = ([0-9.]+)\\text\{ req/ms\}\$,\s*\$E\[r\] = ([0-9.]+)\\text\{ ms\}\$,\s*"
        r"\$P_\{\\text\{rej\}\} = ([0-9.]+)\$,\s*\$U = ([0-9.]+)\$.*?"
        r"projecting\s*`~([0-9.]+)s`\s*load-scaled\s*\(`([0-9.]+)s`\s*upper bound\)",
        report_text,
    )
    tracker.record(sec, m_pilot is not None, "REPORT.md pilot telemetry regex did not match")
    if m_pilot:
        tracker.check_close(sec, "pilot.wall_time_s", float(m_pilot.group(1)), float(pilot["wall_time_s"]), 0.0015)
        tracker.record(sec, int(m_pilot.group(2).replace(",", "")) == int(pilot["events_processed"]), "pilot.events_processed mismatch")
        tracker.check_close(sec, "pilot.X", float(m_pilot.group(3)), float(pilot["X"]), 1.5e-6)
        tracker.check_close(sec, "pilot.E_r", float(m_pilot.group(4)), float(pilot["E_r"]), 0.015)
        tracker.check_close(sec, "pilot.P_rej", float(m_pilot.group(5)), float(pilot["P_rej"]), 0.00015)
        tracker.check_close(sec, "pilot.U", float(m_pilot.group(6)), float(pilot["U"]), 0.00015)
        tracker.check_close(sec, "pilot.projected_load_scaled_s", float(m_pilot.group(7)), float(pilot["projected_g14_load_scaled_s"]), 0.15)
        tracker.check_close(sec, "pilot.projected_upper_s", float(m_pilot.group(8)), float(pilot["projected_g14_upper_s"]), 0.15)

    # 3. Section 10 prose checks (C1, C4, C6b/c, Table 30, Table 11, Little's Law, Jackson pe5)
    c1 = s10["c1_to_c6c"]["C1_KT_MM1_5"]["metrics"]
    m_c1 = re.search(
        r"`C1_KT_MM1_5`:\s*\$P_\{\\text\{rej\}\} = ([0-9.]+) \\in \[([0-9.]+), ([0-9.]+)\]\$ \(exp\. `([0-9.]+)`\),\s*"
        r"\$X = ([0-9.]+) \\in \[([0-9.]+), ([0-9.]+)\]\$ \(exp\. `([0-9.]+)`\),\s*"
        r"\$E\[r\] = ([0-9.]+) \\in \[([0-9.]+), ([0-9.]+)\]\$ \(exp\. `([0-9.]+)`\)",
        report_text,
    )
    tracker.record(sec, m_c1 is not None, "Missing C1_KT_MM1_5 prose line")
    if m_c1:
        vals = [float(x) for x in m_c1.groups()]
        strs = list(m_c1.groups())
        targets = [
            c1["P_rej"]["mean"], c1["P_rej"]["ci95_lo"], c1["P_rej"]["ci95_hi"], c1["P_rej"]["expected"],
            c1["X"]["mean"], c1["X"]["ci95_lo"], c1["X"]["ci95_hi"], c1["X"]["expected"],
            c1["E_r"]["mean"], c1["E_r"]["ci95_lo"], c1["E_r"]["ci95_hi"], c1["E_r"]["expected"],
        ]
        for idx, (v, s, t) in enumerate(zip(vals, strs, targets)):
            tracker.check_close(sec, f"C1_KT_MM1_5[{idx}]", v, float(t), _tol_for_decimals(s))

    c4 = s10["c1_to_c6c"]["C4_VT_MM4"]["metrics"]
    m_c4 = re.search(
        r"`C4_VT_MM4`:\s*\$E\[n\] = ([0-9.]+) \\in \[([0-9.]+), ([0-9.]+)\]\$ \(exp\. `([0-9.]+)`\),\s*"
        r"\$E\[r\] = ([0-9.]+) \\in \[([0-9.]+), ([0-9.]+)\]\$ \(exp\. `([0-9.]+)`\),\s*"
        r"\$U = ([0-9.]+) \\in \[([0-9.]+), ([0-9.]+)\]\$ \(exp\. `([0-9.]+)`\)",
        report_text,
    )
    tracker.record(sec, m_c4 is not None, "Missing C4_VT_MM4 prose line")
    if m_c4:
        targets = [
            c4["E_n"]["mean"], c4["E_n"]["ci95_lo"], c4["E_n"]["ci95_hi"], c4["E_n"]["expected"],
            c4["E_r"]["mean"], c4["E_r"]["ci95_lo"], c4["E_r"]["ci95_hi"], c4["E_r"]["expected"],
            c4["U"]["mean"], c4["U"]["ci95_lo"], c4["U"]["ci95_hi"], c4["U"]["expected"],
        ]
        for idx, (s, t) in enumerate(zip(m_c4.groups(), targets)):
            tracker.check_close(sec, f"C4_VT_MM4[{idx}]", float(s), float(t), _tol_for_decimals(s))

    # Table 30 KT@190ms
    kt190 = next(r for r in s10["table30_overload_ceilings"] if r["mechanism"] == "KT" and r["mean_d"] == 190.0)
    m_kt190 = re.search(
        r"at \*\*\s*\$E\[d\] = 190\\text\{ ms\}\$\*\*,\s*`KT` achieves \*\*\$X = ([0-9.]+)\\text\{ req/ms\}\$\*\* \(exp\. `0\.16`, err `([0-9.]+)%`\) and \*\*\$U = ([0-9.]+)\$\*\* \(exp\. `0\.40`, err `([0-9.]+)%`\)",
        report_text,
    )
    tracker.record(sec, m_kt190 is not None, "Missing Table 30 KT@190ms prose check")
    if m_kt190:
        tracker.check_close(sec, "Table30 KT@190 X", float(m_kt190.group(1)), float(kt190["measured_X"]), _tol_for_decimals(m_kt190.group(1)))
        tracker.check_close(sec, "Table30 KT@190 err_X", float(m_kt190.group(2)), float(kt190["rel_err_X"]) * 100.0, _tol_for_decimals(m_kt190.group(2)))
        tracker.check_close(sec, "Table30 KT@190 U", float(m_kt190.group(3)), float(kt190["measured_U"]), _tol_for_decimals(m_kt190.group(3)))
        tracker.check_close(sec, "Table30 KT@190 err_U", float(m_kt190.group(4)), float(kt190["rel_err_U"]) * 100.0, _tol_for_decimals(m_kt190.group(4)))

    # Little's Law 3-case & G14 range
    m_ll = re.search(
        r"`EL` \(`([0-9.]+)`\),\s*`VT` \(`([0-9.]+)`\),\s*`KT` \(`([0-9.]+)`\), and across all `48` G14 groups the mean Little's Law ratio spans `\[([0-9.]+),\s*([0-9.]+)\]`",
        report_text,
    )
    tracker.record(sec, m_ll is not None, "Missing Little's Law 3-case + G14 span prose")
    if m_ll:
        ll_map = {x["mechanism"]: float(x["ratio"]) for x in s10["littles_law_3cases"]}
        tracker.check_close(sec, "Little EL", float(m_ll.group(1)), ll_map["EL"], _tol_for_decimals(m_ll.group(1)))
        tracker.check_close(sec, "Little VT", float(m_ll.group(2)), ll_map["VT"], _tol_for_decimals(m_ll.group(2)))
        tracker.check_close(sec, "Little KT", float(m_ll.group(3)), ll_map["KT"], _tol_for_decimals(m_ll.group(3)))
        tracker.check_close(sec, "Little G14 min", float(m_ll.group(4)), float(g14_sum["littles_law_ratio_mean"].min()), _tol_for_decimals(m_ll.group(4)))
        tracker.check_close(sec, "Little G14 max", float(m_ll.group(5)), float(g14_sum["littles_law_ratio_mean"].max()), _tol_for_decimals(m_ll.group(5)))

    # Jackson pe5 7 metrics in prose
    jm = s10["jackson_pe5"]["metrics"]
    m_j = re.search(
        r"\\rho_\{\\text\{IO\}\} = ([0-9.]+) \\pm ([0-9.]+).*?"
        r"\\rho_\{\\text\{CPU\}\} = ([0-9.]+) \\pm ([0-9.]+).*?"
        r"\\rho_\{\\text\{Printer\}\} = ([0-9.]+) \\pm ([0-9.]+).*?"
        r"\\rho_\{\\text\{Disk\}\} = ([0-9.]+) \\pm ([0-9.]+).*?"
        r"E\[N\] = ([0-9.]+) \\pm ([0-9.]+).*?"
        r"E\[R\] = ([0-9.]+) \\pm ([0-9.]+)\\text\{ s\}.*?"
        r"X = ([0-9.]+) \\pm ([0-9.]+)\\text\{ job/s\}",
        report_text,
    )
    tracker.record(sec, m_j is not None, "Missing Jackson pe5 7-metric prose")
    if m_j:
        j_keys = ("rho_io", "rho_cpu", "rho_printer", "rho_disk", "mean_in_system", "mean_response_s", "throughput_rps")
        for idx, jk in enumerate(j_keys):
            m_str = m_j.group(2 * idx + 1)
            c_str = m_j.group(2 * idx + 2)
            tracker.check_close(sec, f"Jackson {jk} mean", float(m_str), float(jm[jk]["mean"]), _tol_for_decimals(m_str))
            tracker.check_close(sec, f"Jackson {jk} ci95", float(c_str), float(jm[jk]["ci95_hw"]), _tol_for_decimals(c_str))

    # 4. G14 Table 1 (15 rows)
    g14_lookup = {
        (float(r["f_IO"]), float(r["rho_1"]), str(r["mechanism"])): r
        for _, r in g14_sum.iterrows()
    }
    _, t1_rows = _extract_markdown_table(report_text, r"### 6\.1 Throughput, Rejection Rate, Latency, and Queue Diagnostics")
    tracker.record(sec, len(t1_rows) == 15, f"G14 Table 1 rows={len(t1_rows)} != 15")
    for row in t1_rows:
        f_io = float(re.search(r"([0-9.]+)", _clean_md_cell(row[0])).group(1))  # type: ignore[union-attr]
        rho_1 = float(re.search(r"([0-9.]+)", _clean_md_cell(row[1])).group(1))  # type: ignore[union-attr]
        mech_cell = _clean_md_cell(row[2])
        mechs = ["KT", "VT"] if "KT / VT" in mech_cell else [mech_cell]
        col_map = [
            ("X", 3),
            ("E_r", 4),
            ("r_95", 5),
            ("P_rej", 6),
            ("U", 7),
            ("E_nq_core", 8),
            ("E_nq_thread", 9),
        ]
        for mech in mechs:
            srow = g14_lookup.get((f_io, rho_1, mech))
            tracker.record(sec, srow is not None, f"Missing G14 row {(f_io, rho_1, mech)}")
            if srow is None:
                continue
            for m_name, c_idx in col_map:
                m_val, m_str, ci_val, ci_str = _parse_mean_ci(row[c_idx])
                tracker.check_close(
                    sec,
                    f"Table1({f_io},{rho_1},{mech}).{m_name}_mean",
                    m_val,
                    float(srow[f"{m_name}_mean"]),
                    _tol_for_decimals(m_str),
                )
                if ci_val is not None and ci_str is not None:
                    tracker.check_close(
                        sec,
                        f"Table1({f_io},{rho_1},{mech}).{m_name}_ci95",
                        ci_val,
                        float(srow[f"{m_name}_ci95_hw"]),
                        _tol_for_decimals(ci_str),
                    )

    # 5. Pairwise Welch prose checks (6.2 & Executive Summary)
    contrast_map = {
        (float(c["f_IO"]), float(c["rho_1"]), str(c["pair"])): c["comparisons"]
        for c in summary_json["g14_pairwise_contrasts"]
    }
    # Check (f_IO=0.2, rho_1=0.9) EL vs KT/VT r_95 p-value (4.94e-30) and diff (+270.46)
    c_02_09 = contrast_map[(0.2, 0.9, "EL_vs_KT")]["r_95"]
    m_p1 = re.search(r"270\.46\\text\{ ms\}.*?p = ([0-9.]+) \\times 10\^\{(-?\d+)\}", report_text)
    tracker.record(sec, m_p1 is not None, "Missing EL vs KT/VT (0.2, 0.9) r_95 Welch citation")
    if m_p1:
        rep_p = float(m_p1.group(1)) * (10.0 ** int(m_p1.group(2)))
        tracker.record(sec, math.isclose(rep_p, float(c_02_09["welch_p"]), rel_tol=0.02), f"Welch p (0.2,0.9) {rep_p} vs {c_02_09['welch_p']}")
        tracker.check_close(sec, "Welch diff r95 (0.2,0.9)", 270.46, float(c_02_09["diff_a_minus_b"]), 0.015)

    # Check (f_IO=0.99, rho_1=0.5) EL vs KT/VT r_95 diff (+10.63 ms, p = 0.0875)
    c_99_05 = contrast_map[(0.99, 0.5, "EL_vs_KT")]["r_95"]
    m_p2 = re.search(r"\+([0-9.]+)\\text\{ ms\}\$\s*difference.*?p = ([0-9.]+)", report_text)
    tracker.record(sec, m_p2 is not None, "Missing (0.99, 0.5) EL vs KT/VT p=0.0875 citation")
    if m_p2:
        tracker.check_close(sec, "Welch diff r95 (0.99,0.5)", float(m_p2.group(1)), float(c_99_05["diff_a_minus_b"]), _tol_for_decimals(m_p2.group(1)))
        tracker.check_close(sec, "Welch p r95 (0.99,0.5)", float(m_p2.group(2)), float(c_99_05["welch_p"]), _tol_for_decimals(m_p2.group(2)))

    # Check (f_IO=0.99, rho_1=3.0) KT vs VT deltas & Welch p-values
    c_99_30 = contrast_map[(0.99, 3.0, "KT_vs_VT")]
    m_ktvt = re.search(
        r"\\Delta X = \+([0-9.]+)\\text\{ req/ms\}\$\s*\(\$p = ([0-9.]+) \\times 10\^\{(-?\d+)\}\$\),\s*"
        r"\$\\Delta r_\{95\} = -([0-9.]+)\\text\{ ms\}\$\s*\(\$p = ([0-9.]+) \\times 10\^\{(-?\d+)\}\$\),\s*"
        r"and\s*\$\\Delta P_\{\\text\{rej\}\} = -([0-9.]+)\$\s*\(\$p = ([0-9.]+) \\times 10\^\{(-?\d+)\}\$\)",
        report_text,
    )
    tracker.record(sec, m_ktvt is not None, "Missing (0.99, 3.0) KT vs VT Welch contrast prose")
    if m_ktvt:
        dx, px_m, px_e, dr, pr_m, pr_e, dp, pp_m, pp_e = m_ktvt.groups()
        tracker.check_close(sec, "VT-KT delta X", float(dx), -float(c_99_30["X"]["diff_a_minus_b"]), _tol_for_decimals(dx))
        tracker.check_close(sec, "VT-KT delta r95", -float(dr), -float(c_99_30["r_95"]["diff_a_minus_b"]), _tol_for_decimals(dr))
        tracker.check_close(sec, "VT-KT delta P_rej", -float(dp), -float(c_99_30["P_rej"]["diff_a_minus_b"]), _tol_for_decimals(dp))
        for lbl, m_s, e_s, actual_p in (
            ("VT vs KT p_X", px_m, px_e, float(c_99_30["X"]["welch_p"])),
            ("VT vs KT p_r95", pr_m, pr_e, float(c_99_30["r_95"]["welch_p"])),
            ("VT vs KT p_Prej", pp_m, pp_e, float(c_99_30["P_rej"]["welch_p"])),
        ):
            exp_m = round(actual_p / (10.0 ** int(e_s)), 2)
            tracker.record(
                sec,
                math.isclose(float(m_s), exp_m, abs_tol=1e-9),
                f"{lbl} mantissa rounding mismatch: reported={m_s}e{e_s} vs actual={actual_p:.6e} (expected {exp_m:.2f}e{e_s})",
            )

    # Check exact parity cell count claim in 6.2 (14/16 exact p=1.000 + (0.99, 1.5) p>=0.9986)
    exact_parity_cells = sum(
        1
        for c in summary_json["g14_pairwise_contrasts"]
        if c["pair"] == "KT_vs_VT" and all(v["welch_p"] == 1.0 for v in c["comparisons"].values())
    )
    if re.search(r"In `15/16` cells.*?exact CRN parity", report_text):
        tracker.record(
            sec,
            exact_parity_cells == 15,
            f"REPORT.md claims 15/16 exact CRN parity (p=1.000), but actual exact p=1.000 cell count is {exact_parity_cells}/16 ((0.99, 1.5) has 9/30 seeds briefly exceeding T=200, E_r Welch p=0.9986)",
        )
    else:
        tracker.record(
            sec,
            bool(re.search(r"In `14/16` cells.*?exact CRN parity", report_text)) and exact_parity_cells == 14,
            f"Expected 14/16 exact CRN parity claim in REPORT.md (actual exact={exact_parity_cells}/16)",
        )
        c_99_15_er = contrast_map[(0.99, 1.5, "KT_vs_VT")]["E_r"]
        m_9915 = re.search(r"\(f_IO=0\.99, rho_1=1\.5\).*?Welch \$p = ([0-9.]+)\$", report_text)
        tracker.record(sec, m_9915 is not None, "Missing (0.99, 1.5) Welch p citation in 6.2")
        if m_9915:
            tracker.check_close(sec, "KT vs VT (0.99,1.5) p_Er", float(m_9915.group(1)), float(c_99_15_er["welch_p"]), _tol_for_decimals(m_9915.group(1)))

    # 6. Table 22 Markdown Table (3 rows)
    t22_map = {int(r["T"]): r for r in summary_json["table22_summary"]}
    _, t22_rows = _extract_markdown_table(report_text, r"### 6\.3 Table 22 \$T\$-Sensitivity Sweep")
    tracker.record(sec, len(t22_rows) == 3, f"Table 22 markdown rows={len(t22_rows)} != 3")
    for row in t22_rows:
        t_cap = int(_clean_md_cell(row[0]))
        jrec = t22_map[t_cap]
        jm = jrec["metrics"]
        ax_val, ax_str, _, _ = _parse_mean_ci(row[1])
        tracker.check_close(sec, f"Table22(T={t_cap}).analytical_X_max", ax_val, float(jrec["analytical_X_max"]), _tol_for_decimals(ax_str))
        t22_cols = [
            ("X", 2),
            ("E_r", 3),
            ("r_95", 4),
            ("P_rej", 5),
            ("U", 6),
            ("E_nq_thread", 7),
            ("E_w_thread", 8),
        ]
        for m_name, c_idx in t22_cols:
            m_val, m_str, ci_val, ci_str = _parse_mean_ci(row[c_idx])
            tracker.check_close(sec, f"Table22(T={t_cap}).{m_name}_mean", m_val, float(jm[m_name]["mean"]), _tol_for_decimals(m_str))
            if ci_val is not None and ci_str is not None:
                tracker.check_close(sec, f"Table22(T={t_cap}).{m_name}_ci95", ci_val, float(jm[m_name]["ci95_hw"]), _tol_for_decimals(ci_str))

    # 7. Section 11 Validation V1-V5 Table (5 rows + key quantitative claims)
    val_map = {
        (str(r["scenario"]), str(r["point_label"]), str(r["mechanism"])): r["metrics"]
        for r in summary_json["validation_v1_v5_summary"]
    }
    _, val_rows = _extract_markdown_table(report_text, r"## 7\. Empirical Validation")
    tracker.record(sec, len(val_rows) == 5, f"Validation table rows={len(val_rows)} != 5")
    if len(val_rows) == 5:
        v1_txt, v2_txt, v3_txt, v4_txt, v5_txt = [r[1] for r in val_rows]
        # V1
        v1_el = val_map[("V1", "lam=9.0", "EL")]
        v1_kt = val_map[("V1", "lam=9.0", "KT")]
        m_v1 = re.search(
            r"X = ([0-9.]+)\\text\{ req/ms\}\$\s*\(\$\\pm ([0-9.]+)\$\s*EL,\s*\$\\pm ([0-9.]+)\$\s*KT/VT\)",
            v1_txt,
        )
        if m_v1:
            tracker.check_close(sec, "V1 EL X mean", float(m_v1.group(1)), float(v1_el["X"]["mean"]), _tol_for_decimals(m_v1.group(1)))
            tracker.check_close(sec, "V1 KT X mean", float(m_v1.group(1)), float(v1_kt["X"]["mean"]), _tol_for_decimals(m_v1.group(1)))
            tracker.check_close(sec, "V1 EL X ci", float(m_v1.group(2)), float(v1_el["X"]["ci95_hw"]), _tol_for_decimals(m_v1.group(2)))
            tracker.check_close(sec, "V1 KT/VT X ci", float(m_v1.group(3)), float(v1_kt["X"]["ci95_hw"]), _tol_for_decimals(m_v1.group(3)))
        else:
            m_v1_old = re.search(r"X = ([0-9.]+) \\pm ([0-9.]+)", v1_txt)
            tracker.record(sec, m_v1_old is not None, "V1 missing X +- ci")
            if m_v1_old:
                tracker.check_close(sec, "V1 EL X mean", float(m_v1_old.group(1)), float(v1_el["X"]["mean"]), _tol_for_decimals(m_v1_old.group(1)))
                tracker.check_close(sec, "V1 EL X ci", float(m_v1_old.group(2)), float(v1_el["X"]["ci95_hw"]), _tol_for_decimals(m_v1_old.group(2)))
                if "All 3 give" in v1_txt:
                    tracker.check_close(sec, "V1 KT/VT X ci", float(m_v1_old.group(2)), float(v1_kt["X"]["ci95_hw"]), _tol_for_decimals(m_v1_old.group(2)))
        # V2
        v2_el_33 = val_map[("V2", "lam=33.3333", "EL")]
        v2_el_60 = val_map[("V2", "lam=60", "EL")]
        v2_el_100 = val_map[("V2", "lam=100", "EL")]
        v2_vt_100 = val_map[("V2", "lam=100", "VT")]
        m_v2 = re.search(
            r"X = ([0-9.]+) \\pm ([0-9.]+)\\text\{ req/ms\}\$.*?\$U = ([0-9.]+)\$,\s*\$E\[n_\{q,\\text\{core\}\}\] = ([0-9.]+)\$\).*?"
            r"drops to \$([0-9.]+)\$.*?and \$([0-9.]+)\$.*?to \$X = ([0-9.]+)",
            v2_txt,
        )
        tracker.record(sec, m_v2 is not None, "V2 quantitative regex mismatch")
        if m_v2:
            checks = [
                ("V2 EL@33.33 X", m_v2.group(1), v2_el_33["X"]["mean"]),
                ("V2 EL@33.33 X_ci", m_v2.group(2), v2_el_33["X"]["ci95_hw"]),
                ("V2 EL@33.33 U", m_v2.group(3), v2_el_33["U"]["mean"]),
                ("V2 EL@33.33 nq_core", m_v2.group(4), v2_el_33["E_nq_core"]["mean"]),
                ("V2 EL@60 X", m_v2.group(5), v2_el_60["X"]["mean"]),
                ("V2 EL@100 X", m_v2.group(6), v2_el_100["X"]["mean"]),
                ("V2 KT/VT@100 X", m_v2.group(7), v2_vt_100["X"]["mean"]),
            ]
            for lbl, s_val, actual in checks:
                tracker.check_close(sec, lbl, float(s_val), float(actual), _tol_for_decimals(s_val))
        # V3
        v3_kt = val_map[("V3", "lam=130", "KT")]
        v3_vt = val_map[("V3", "lam=130", "VT")]
        m_v3 = re.search(
            r"KT caps at \$X = ([0-9.]+) \\pm ([0-9.]+)\\text\{ req/ms\}\$\s*\(\$E\[n_\{q,\\text\{thread\}\}\] = ([0-9,.]+)\$,\s*\$U = ([0-9.]+)\$\).*?"
            r"VT reaches \$(?:X = )?([0-9.]+) \\pm ([0-9.]+)\\text\{ req/ms\}\$\s*\(\$U = ([0-9.]+)\$\)",
            v3_txt,
        )
        tracker.record(sec, m_v3 is not None, "V3 quantitative regex mismatch")
        if m_v3:
            checks = [
                ("V3 KT@130 X", m_v3.group(1), v3_kt["X"]["mean"]),
                ("V3 KT@130 X_ci", m_v3.group(2), v3_kt["X"]["ci95_hw"]),
                ("V3 KT@130 nq_thr", m_v3.group(3), v3_kt["E_nq_thread"]["mean"]),
                ("V3 KT@130 U", m_v3.group(4), v3_kt["U"]["mean"]),
                ("V3 VT@130 X", m_v3.group(5), v3_vt["X"]["mean"]),
                ("V3 VT@130 X_ci", m_v3.group(6), v3_vt["X"]["ci95_hw"]),
                ("V3 VT@130 U", m_v3.group(7), v3_vt["U"]["mean"]),
            ]
            for lbl, s_val, actual in checks:
                tracker.check_close(sec, lbl, float(s_val.replace(",", "")), float(actual), _tol_for_decimals(s_val))
        # V4
        m_v4 = re.search(
            r"`50%`\s*\(\$([0-9.]+) / ([0-9.]+)\\text\{ ms\}\$\).*?"
            r"`80%`\s*\(\$([0-9.]+) / ([0-9.]+)\\text\{ ms\}\$\).*?"
            r"`100%`\s*\(\$([0-9.]+) / ([0-9.]+)\\text\{ ms\}\$\).*?"
            r"`110%`\s*\(\$([0-9.]+) / ([0-9.]+)\\text\{ ms\}\$\).*?"
            r"Det \$r_\{95\}\$: `50%` \(\$([0-9.]+) / ([0-9.]+)\$\).*?`100%` \(\$([0-9.]+) / ([0-9.]+)\$\).*?"
            r"caps at \$([0-9.]+)\$ \(`EL`\) and \$([0-9.]+)\$ \(`KT/VT`\) with \$P_\{\\text\{rej\}\} = ([0-9.]+)\\%\$ \(`EL`\) and \$([0-9.]+)\\%\$",
            v4_txt,
        )
        tracker.record(sec, m_v4 is not None, "V4 quantitative regex mismatch")
        if m_v4:
            v4_targets = [
                ("V4 50% EL r95", m_v4.group(1), val_map[("V4", "pct=50%", "EL")]["r_95"]["mean"]),
                ("V4 50% VT r95", m_v4.group(2), val_map[("V4", "pct=50%", "VT")]["r_95"]["mean"]),
                ("V4 80% EL r95", m_v4.group(3), val_map[("V4", "pct=80%", "EL")]["r_95"]["mean"]),
                ("V4 80% VT r95", m_v4.group(4), val_map[("V4", "pct=80%", "VT")]["r_95"]["mean"]),
                ("V4 100% EL r95", m_v4.group(5), val_map[("V4", "pct=100%", "EL")]["r_95"]["mean"]),
                ("V4 100% VT r95", m_v4.group(6), val_map[("V4", "pct=100%", "VT")]["r_95"]["mean"]),
                ("V4 110% EL r95", m_v4.group(7), val_map[("V4", "pct=110%", "EL")]["r_95"]["mean"]),
                ("V4 110% VT r95", m_v4.group(8), val_map[("V4", "pct=110%", "VT")]["r_95"]["mean"]),
                ("V4_det 50% EL r95", m_v4.group(9), val_map[("V4_det", "pct=50%", "EL")]["r_95"]["mean"]),
                ("V4_det 50% VT r95", m_v4.group(10), val_map[("V4_det", "pct=50%", "VT")]["r_95"]["mean"]),
                ("V4_det 100% EL r95", m_v4.group(11), val_map[("V4_det", "pct=100%", "EL")]["r_95"]["mean"]),
                ("V4_det 100% VT r95", m_v4.group(12), val_map[("V4_det", "pct=100%", "VT")]["r_95"]["mean"]),
                ("V4 110% EL X", m_v4.group(13), val_map[("V4", "pct=110%", "EL")]["X"]["mean"]),
                ("V4 110% VT X", m_v4.group(14), val_map[("V4", "pct=110%", "VT")]["X"]["mean"]),
                ("V4 110% EL P_rej%", m_v4.group(15), val_map[("V4", "pct=110%", "EL")]["P_rej"]["mean"] * 100.0),
                ("V4 110% VT P_rej%", m_v4.group(16), val_map[("V4", "pct=110%", "VT")]["P_rej"]["mean"] * 100.0),
            ]
            for lbl, s_val, actual in v4_targets:
                tracker.check_close(sec, lbl, float(s_val), float(actual), _tol_for_decimals(s_val))
        # V5
        v5_el = val_map[("V5", "rho1=3.0", "EL")]
        v5_vt = val_map[("V5", "rho1=3.0", "VT")]
        m_v5 = re.search(
            r"`EL`: \$X = ([0-9.]+)\$, \$U = ([0-9.]+)\$, \$P_\{\\text\{rej\}\} = ([0-9.]+)\$; "
            r"`KT` & `VT`: \$X = ([0-9.]+) \\pm ([0-9.]+)\\text\{ req/ms\}\$, \$E\[r\] = ([0-9.]+)\\text\{ ms\}\$, "
            r"\$U = ([0-9.]+)\$, \$P_\{\\text\{rej\}\} = ([0-9.]+)\$",
            v5_txt,
        )
        tracker.record(sec, m_v5 is not None, "V5 quantitative regex mismatch")
        if m_v5:
            v5_targets = [
                ("V5 EL X", m_v5.group(1), v5_el["X"]["mean"]),
                ("V5 EL U", m_v5.group(2), v5_el["U"]["mean"]),
                ("V5 EL P_rej", m_v5.group(3), v5_el["P_rej"]["mean"]),
                ("V5 KT/VT X", m_v5.group(4), v5_vt["X"]["mean"]),
                ("V5 KT/VT X_ci", m_v5.group(5), v5_vt["X"]["ci95_hw"]),
                ("V5 KT/VT E_r", m_v5.group(6), v5_vt["E_r"]["mean"]),
                ("V5 KT/VT U", m_v5.group(7), v5_vt["U"]["mean"]),
                ("V5 KT/VT P_rej", m_v5.group(8), v5_vt["P_rej"]["mean"]),
            ]
            for lbl, s_val, actual in v5_targets:
                tracker.check_close(sec, lbl, float(s_val), float(actual), _tol_for_decimals(s_val))

    # 8. report/README.md shape claims
    readme_checks = [
        ("g14_raw_runs.csv rows", f"`{len(g14_raw):,}`" in readme_text and f"`{g14_raw.shape[1]}` columns" in readme_text),
        ("g14_summary.csv cols", f"`{len(g14_sum)}`" in readme_text and f"`{g14_sum.shape[1]}` columns" in readme_text),
        ("table22_t_sensitivity.csv", f"`{len(t22_raw)}` rows" in readme_text and f"`{t22_raw.shape[1]}` columns" in readme_text),
        ("validation_v1_v5.csv", f"`{len(val_raw)}` rows" in readme_text and f"`{val_raw.shape[1]}` columns" in readme_text),
    ]
    for lbl, ok in readme_checks:
        tracker.record(sec, ok, f"report/README.md shape claim failed for {lbl}")

    # 9. Copyright headers across bkitevsim/, benchmarks/, scenarios/ & LICENSE §3.9 provenance table
    sec_copy = "7_COPYRIGHT_PROVENANCE"
    for root in ("bkitevsim", "benchmarks", "scenarios"):
        for py_file in sorted(Path(root).rglob("*.py")):
            lines = py_file.read_text(encoding="utf-8").splitlines()
            first = lines[0] if lines else ""
            tracker.record(
                sec_copy,
                first.startswith(COPYRIGHT_PREFIX),
                f"{py_file} missing/altered copyright header: {first!r}",
            )

    _, team_rows = _extract_markdown_table(report_text, r"#### Newly Authored Team Files")
    _, mod_rows = _extract_markdown_table(report_text, r"#### Modified Instructor Files")
    team_listed = " ".join(r[0] for r in team_rows)
    mod_listed = " ".join(r[0] for r in mod_rows)

    for expected_team in (
        "bkitevsim/models/__init__.py",
        "bkitevsim/models/config.py",
        "bkitevsim/models/client.py",
        "bkitevsim/models/server.py",
        "bkitevsim/models/io_lp.py",
        "bkitevsim/models/metrics.py",
        "bkitevsim/models/runner.py",
        "scenarios/queuing_network_async.py",
        "benchmarks/run_phase2_experiments.py",
        "tests/test_verification_design.py",
        "tests/test_jackson_pe5.py",
    ):
        tracker.record(sec_copy, expected_team in team_listed, f"REPORT.md missing new team file {expected_team}")

    for expected_mod in (
        "bkitevsim/queues/ladder_queue.py",
        "bkitevsim/core/event.py",
        "bkitevsim/dispatchers/sequential_eventdispatcher.py",
        "bkitevsim/core/logical_coProcess.py",
        "scenarios/coroutine_network_sim.py",
        "Makefile",
    ):
        tracker.record(sec_copy, expected_mod in mod_listed, f"REPORT.md missing modified instructor file {expected_mod}")


def run_fact_check(
    report_path: Path = Path("report/REPORT.md"),
    readme_path: Path = Path("report/README.md"),
    data_dir: Path = Path("report/data"),
    figures_dir: Path = Path("report/figures"),
) -> AuditTracker:
    """Execute all 7 automated Phase 2 verification stages and return AuditTracker."""
    tracker = AuditTracker()

    g14_raw, g14_sum, t22_raw, val_raw, summary_json = verify_data_integrity(data_dir, tracker)
    verify_recomputation(g14_raw, g14_sum, t22_raw, val_raw, summary_json, tracker)
    verify_design_conformance(g14_raw, g14_sum, t22_raw, summary_json, tracker)
    verify_section10(g14_sum, summary_json, tracker)
    verify_svg_figures(figures_dir, g14_sum, summary_json, tracker)
    verify_report_and_provenance(
        report_path, readme_path, g14_raw, g14_sum, t22_raw, val_raw, summary_json, tracker
    )
    return tracker


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Phase 2 fact-check verifier for report/REPORT.md, data CSVs/JSON, models, and SVGs."
    )
    parser.add_argument("--report", type=Path, default=Path("report/REPORT.md"))
    parser.add_argument("--readme", type=Path, default=Path("report/README.md"))
    parser.add_argument("--data-dir", type=Path, default=Path("report/data"))
    parser.add_argument("--figures-dir", type=Path, default=Path("report/figures"))
    args = parser.parse_args(argv)

    tracker = run_fact_check(
        report_path=args.report,
        readme_path=args.readme,
        data_dir=args.data_dir,
        figures_dir=args.figures_dir,
    )

    print("=== BkitEvsim Phase 2 Fact-Check Verification Summary ===")
    for sec, (p, f) in sorted(tracker.section_counts.items()):
        status = "PASS" if f == 0 else "FAIL"
        print(f"  [{status}] {sec:<24}: {p} passed, {f} failed")

    print(
        f"\nTotal checks: {tracker.passes + len(tracker.failures)} | "
        f"Passed: {tracker.passes} | Failed: {len(tracker.failures)}"
    )
    if tracker.failures:
        print("\nItemized Failures:")
        for item in tracker.failures:
            print(f"  - {item}")
        return 1

    print("\nALL PHASE 2 FACT-CHECK VERIFICATIONS PASSED WITH ZERO DISCREPANCIES.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
