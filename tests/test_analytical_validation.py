"""Analytical queuing theory validation tests for BkitEvsim runtime DES models."""
from __future__ import annotations

import math
import numpy as np
import pytest

from bkitevsim.runtimes import WorkloadSpec
from scenarios.async_benchmarks import build_io_bound_gateway, run_runtime_scenario

SEEDS = [101, 102, 103, 104, 105]


def _erlang_c_wq_seconds(lam: float, mu: float, c: int) -> float:
    """Compute exact steady-state M/M/c waiting time in queue W_q (seconds)."""
    a = lam / mu
    rho = a / c
    assert rho < 1.0
    sum_terms = sum((a ** k) / math.factorial(k) for k in range(c))
    last_term = (a ** c) / (math.factorial(c) * (1.0 - rho))
    p0 = 1.0 / (sum_terms + last_term)
    c_prob = last_term * p0
    return c_prob / (c * mu - lam)


def test_mm1_closed_form_validation() -> None:
    """Validate NodeJSRuntimeLP reduces to exact M/M/1 (W, L, rho) within tolerance."""
    lam = 80.0
    mu = 100.0
    rho = lam / mu  # 0.8
    exact_w_ms = (1.0 / (mu - lam)) * 1000.0  # 50.0 ms
    exact_l = rho / (1.0 - rho)  # 4.0

    workload = WorkloadSpec(
        arrival_rate=lam,
        sim_time=250.0,
        warmup_time=30.0,
        cpu_before_ms=1000.0 / mu,
        io_wait_ms=0.0,
        cpu_after_ms=0.0,
        blocking_prob=0.0,
        pinning_prob=0.0,
        arrival_mode="poisson",
        service_dist="exponential",
    )
    overrides = {
        "dispatch_overhead_ms": 0.0,
        "ctx_switch_overhead_ms": 0.0,
        "cpu_speed_factor": 1.0,
    }

    runs = [
        run_runtime_scenario("nodejs", workload, config_overrides=overrides, seed=s)
        for s in SEEDS
    ]
    mean_w_ms = float(np.mean([r["response_mean_ms"] for r in runs]))
    mean_l = float(np.mean([r["avg_in_system"] for r in runs]))
    mean_util = float(np.mean([r["utilization"] for r in runs]))

    assert abs(mean_w_ms - exact_w_ms) / exact_w_ms < 0.05
    assert abs(mean_l - exact_l) / exact_l < 0.05
    assert abs(mean_util - rho) / rho < 0.03


@pytest.mark.parametrize("runtime_name", ["bun", "java_loom"])
def test_mmc_erlang_c_validation(runtime_name: str) -> None:
    """Validate BunRuntimeLP and JavaLoomRuntimeLP reduce to exact M/M/c Erlang-C W_q."""
    c = 4
    lam = 300.0
    mu = 100.0
    rho = lam / (c * mu)  # 0.75
    exact_wq_ms = _erlang_c_wq_seconds(lam, mu, c) * 1000.0  # ~5.0943 ms

    workload = WorkloadSpec(
        arrival_rate=lam,
        sim_time=200.0,
        warmup_time=25.0,
        cpu_before_ms=1000.0 / mu,
        io_wait_ms=0.0,
        cpu_after_ms=0.0,
        blocking_prob=0.0,
        pinning_prob=0.0,
        arrival_mode="poisson",
        service_dist="exponential",
    )
    overrides = {
        "num_cores": c,
        "dispatch_overhead_ms": 0.0,
        "ctx_switch_overhead_ms": 0.0,
        "cpu_speed_factor": 1.0,
    }
    if runtime_name == "bun":
        overrides["num_kernel_threads"] = c
    else:
        overrides["num_carriers"] = c

    runs = [
        run_runtime_scenario(runtime_name, workload, config_overrides=overrides, seed=s)
        for s in SEEDS
    ]
    mean_wq_ms = float(np.mean([r["wait_mean_ms"] for r in runs]))
    mean_util = float(np.mean([r["utilization"] for r in runs]))

    assert abs(mean_wq_ms - exact_wq_ms) / exact_wq_ms < 0.07
    assert abs(mean_util - rho) / rho < 0.03


def test_mm1k_finite_buffer_validation() -> None:
    """Validate NodeJSRuntimeLP with max_queue_size=5 matches exact M/M/1/K P_K."""
    lam = 90.0
    mu = 100.0
    rho = lam / mu  # 0.9
    k_cap = 5
    exact_pk = ((1.0 - rho) * (rho ** k_cap)) / (1.0 - (rho ** (k_cap + 1)))

    workload = WorkloadSpec(
        arrival_rate=lam,
        sim_time=250.0,
        warmup_time=30.0,
        cpu_before_ms=1000.0 / mu,
        io_wait_ms=0.0,
        cpu_after_ms=0.0,
        blocking_prob=0.0,
        pinning_prob=0.0,
        arrival_mode="poisson",
        service_dist="exponential",
    )
    overrides = {
        "max_queue_size": k_cap,
        "dispatch_overhead_ms": 0.0,
        "ctx_switch_overhead_ms": 0.0,
        "cpu_speed_factor": 1.0,
    }

    runs = [
        run_runtime_scenario("nodejs", workload, config_overrides=overrides, seed=s)
        for s in SEEDS
    ]
    sim_pk = float(np.mean([r["dropped"] / r["arrivals"] for r in runs]))
    assert abs(sim_pk - exact_pk) < 0.015


@pytest.mark.parametrize("runtime_name", ["nodejs", "bun", "java_loom"])
def test_littles_law_scenario_1(runtime_name: str) -> None:
    """Verify Little's Law (L = lambda_eff * W) across all 3 runtimes on Scenario 1."""
    workload, overrides = build_io_bound_gateway(
        arrival_rate=500.0,
        sim_time=25.0,
        warmup_time=3.0,
    )
    res = run_runtime_scenario(runtime_name, workload, config_overrides=overrides, seed=42)
    assert 0.95 <= res["littles_law_ratio"] <= 1.05
