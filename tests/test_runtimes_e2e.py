"""End-to-end verification tests across all 3 runtimes x 5 benchmark scenarios."""
from __future__ import annotations

import pytest

from scenarios.async_benchmarks import (
    build_blocking_and_pinning,
    build_bursty_saturation,
    build_io_bound_gateway,
    build_mixed_cpu_io,
    run_runtime_scenario,
)
from scenarios.queuing_network_async import run_queuing_network_scenario

RUNTIMES = ("nodejs", "bun", "java_loom")


@pytest.mark.parametrize("runtime_name", RUNTIMES)
def test_deterministic_reproducibility_across_runtimes(runtime_name: str) -> None:
    """Identical CRN seeds produce identical simulated metrics across repeated runs."""
    workload, overrides = build_mixed_cpu_io(arrival_rate=300.0, sim_time=6.0, warmup_time=1.0)
    run_a = run_runtime_scenario(runtime_name, workload, config_overrides=overrides, seed=77)
    run_b = run_runtime_scenario(runtime_name, workload, config_overrides=overrides, seed=77)

    run_a.pop("wall_time")
    run_b.pop("wall_time")
    assert run_a == run_b


@pytest.mark.parametrize("runtime_name", RUNTIMES)
def test_scenario_1_io_bound_gateway(runtime_name: str) -> None:
    """Scenario 1 (lambda=1000): all 3 runtimes sustain throughput with zero drops."""
    workload, overrides = build_io_bound_gateway(arrival_rate=1000.0)
    res = run_runtime_scenario(runtime_name, workload, config_overrides=overrides, seed=42)

    assert res["completed"] > 0
    assert res["drop_rate_pct"] == 0.0
    assert res["response_p99_ms"] < 200.0
    assert res["throughput_rps"] > 900.0


def test_scenario_2_mixed_cpu_io_nodejs_hol_blocking() -> None:
    """Scenario 2 (lambda=350): Node.js single loop exhibits higher tail latency & lag."""
    workload, overrides = build_mixed_cpu_io(arrival_rate=350.0)
    results = {
        rt: run_runtime_scenario(rt, workload, config_overrides=overrides, seed=42)
        for rt in RUNTIMES
    }

    node = results["nodejs"]
    bun = results["bun"]
    loom = results["java_loom"]

    assert node["response_p99_ms"] > bun["response_p99_ms"] * 2.0
    assert node["response_p99_ms"] > loom["response_p99_ms"] * 2.0
    assert node["event_loop_lag_mean_ms"] > 5.0
    assert bun["event_loop_lag_mean_ms"] == 0.0
    assert loom["event_loop_lag_mean_ms"] == 0.0


def test_scenario_3_blocking_and_pinning_degradation() -> None:
    """Scenario 3: pinning degrades Java Loom and blocking saturates Node.js libuv."""
    # Java Loom pinning sensitivity (0.0 -> 0.40) under high-concurrency load
    wl_unpinned, ov_unpinned = build_blocking_and_pinning(block_pin_prob=0.0, arrival_rate=450.0)
    wl_pinned, ov_pinned = build_blocking_and_pinning(block_pin_prob=0.40, arrival_rate=450.0)

    loom_unpinned = run_runtime_scenario("java_loom", wl_unpinned, config_overrides=ov_unpinned, seed=42)
    loom_pinned = run_runtime_scenario("java_loom", wl_pinned, config_overrides=ov_pinned, seed=42)

    assert loom_unpinned["pinned_count"] == 0
    assert loom_pinned["pinned_count"] > 0
    assert loom_pinned["response_p99_ms"] > loom_unpinned["response_p99_ms"] * 2.0

    # Node.js libuv saturation sensitivity under libuv_pool_size=4
    node_nonblock = run_runtime_scenario(
        "nodejs",
        wl_unpinned,
        config_overrides={"libuv_pool_size": 4},
        seed=42,
    )
    node_blocking = run_runtime_scenario(
        "nodejs",
        wl_pinned,
        config_overrides={"libuv_pool_size": 4},
        seed=42,
    )

    assert node_nonblock["libuv_offloads"] == 0
    assert node_blocking["libuv_offloads"] > 0
    assert node_blocking["response_p99_ms"] > node_nonblock["response_p99_ms"] * 2.0


def test_scenario_4_bursty_saturation_drops_and_memory() -> None:
    """Scenario 4: MMPP bursty overload triggers finite-queue drops and lower Loom memory delta."""
    workload, overrides = build_bursty_saturation(
        max_queue_size=256,
        arrival_rate=350.0,
        sim_time=15.0,
        warmup_time=3.0,
    )
    # Use 8 worker/carrier threads under high burst to highlight stack vs vthread memory
    node_res = run_runtime_scenario("nodejs", workload, config_overrides=overrides, seed=42)
    bun_res = run_runtime_scenario(
        "bun",
        workload,
        config_overrides={**overrides, "num_kernel_threads": 8},
        seed=42,
    )
    loom_res = run_runtime_scenario(
        "java_loom",
        workload,
        config_overrides={**overrides, "num_carriers": 4},
        seed=42,
    )

    # At least saturated runtimes (e.g. Node.js) drop under bursty overload
    assert node_res["dropped"] > 0
    assert node_res["drop_rate_pct"] > 0.0

    # Verify per-task / stack memory increment above base_memory_mb is lower on Loom than Bun
    bun_mem_increment = bun_res["peak_memory_mb"] - 28.0
    loom_mem_increment = loom_res["peak_memory_mb"] - 75.0
    assert loom_mem_increment < bun_mem_increment


@pytest.mark.parametrize("runtime_name", RUNTIMES)
def test_scenario_5_queuing_network_flow_conservation(runtime_name: str) -> None:
    """Scenario 5 (Figure 1): flow conservation holds across unbounded and bounded capacity."""
    res_unbounded = run_queuing_network_scenario(
        runtime_name=runtime_name,
        arrival_rate=120.0,
        sim_time=20.0,
        warmup_time=4.0,
        seed=42,
    )
    assert res_unbounded["flow_conserved"] is True
    assert res_unbounded["completed"] > 0
    assert res_unbounded["dropped"] == 0
    assert res_unbounded["mean_hops"] >= 1.0

    res_bounded = run_queuing_network_scenario(
        runtime_name=runtime_name,
        arrival_rate=160.0,
        sim_time=20.0,
        warmup_time=4.0,
        seed=42,
        config_overrides={"max_queue_size": 4},
    )
    assert res_bounded["flow_conserved"] is True
    assert res_bounded["dropped"] > 0
    assert res_bounded["completed"] > 0
