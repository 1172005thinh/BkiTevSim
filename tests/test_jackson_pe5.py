# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""Verification tests for the slide pe5 p. 4 open Jackson network in queuing_network_async."""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import os
from typing import Dict, List

import numpy as np
import pytest
from scipy import stats

from scenarios.queuing_network_async import run_jackson_pe5, theoretical_jackson_pe5


def _run_jackson_rep(seed: int) -> Dict[str, float]:
    return run_jackson_pe5(
        arrival_rate=4.0,
        sim_time=5000.0,
        warmup_time=500.0,
        seed=seed,
    )


def _assert_95_ci_covers(samples: List[float], target: float, label: str) -> None:
    arr = np.asarray(samples, dtype=np.float64)
    n = len(arr)
    mean = float(np.mean(arr))
    std = float(np.std(arr, ddof=1))
    t_crit = float(stats.t.ppf(0.975, df=n - 1))
    hw = t_crit * std / np.sqrt(n)
    lo, hi = mean - hw, mean + hw
    assert lo <= target <= hi, (
        f"{label}: expected {target:.6f} outside 95% CI [{lo:.6f}, {hi:.6f}] "
        f"(mean={mean:.6f}, std={std:.6f}, n={n})"
    )


def test_theoretical_jackson_pe5_values() -> None:
    """Analytical Jackson values match slide pe5 p. 4 exactly."""
    th = theoretical_jackson_pe5(4.0)
    assert th["theoretical_rho_io"] == pytest.approx(0.20, rel=1e-12)
    assert th["theoretical_rho_cpu"] == pytest.approx(0.80, rel=1e-12)
    assert th["theoretical_rho_printer"] == pytest.approx(0.30, rel=1e-12)
    assert th["theoretical_rho_disk"] == pytest.approx(0.60, rel=1e-12)
    assert th["theoretical_mean_in_system"] == pytest.approx(6.178571428571429, rel=1e-9)
    assert th["theoretical_mean_response_s"] == pytest.approx(1.5446428571428572, rel=1e-9)


def test_run_jackson_pe5_multi_replication_ci() -> None:
    """Multi-replication Jackson network simulation matches analytical expectations with flow conservation."""
    seeds = [1000 + i for i in range(15)]
    max_workers = min(len(seeds), max(1, (os.cpu_count() or 2) - 1))
    with ProcessPoolExecutor(max_workers=max_workers) as pool:
        results = list(pool.map(_run_jackson_rep, seeds))

    for res in results:
        assert res["flow_conserved"] is True
        assert res["completed_in_window"] > 0

    th = theoretical_jackson_pe5(4.0)
    checks = [
        ("rho_io", "theoretical_rho_io", 0.02),
        ("rho_cpu", "theoretical_rho_cpu", 0.02),
        ("rho_printer", "theoretical_rho_printer", 0.02),
        ("rho_disk", "theoretical_rho_disk", 0.02),
        ("mean_in_system", "theoretical_mean_in_system", 0.03),
        ("mean_response_s", "theoretical_mean_response_s", 0.03),
    ]
    for sim_key, th_key, rel_tol in checks:
        samples = [float(r[sim_key]) for r in results]
        target = float(th[th_key])
        _assert_95_ci_covers(samples, target, sim_key)
        assert float(np.mean(samples)) == pytest.approx(target, rel=rel_tol)

    x_samples = [float(r["throughput_rps"]) for r in results]
    _assert_95_ci_covers(x_samples, 4.0, "throughput_rps")
    assert float(np.mean(x_samples)) == pytest.approx(4.0, rel=0.02)
