# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""
Benchmark Scenarios 1-4 for evaluating Node.js, Bun, and Java Loom in BkitEvsim:

1. ``io_bound_gateway``      - High-concurrency shallow-CPU async I/O gateway.
2. ``mixed_cpu_io``          - Interleaved CPU + async I/O pipeline.
3. ``blocking_and_pinning``  - Blocking syscalls (libuv saturation) & carrier pinning.
4. ``bursty_saturation``     - MMPP bursty traffic with finite capacity K=256.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Optional, Tuple

from bkitevsim.core import Simulation, SimulationOptions
from bkitevsim.runtimes import (
    AsyncRuntimeCoAdapter,
    RuntimeConfig,
    WorkloadGeneratorLP,
    WorkloadSpec,
    bun_default_config,
    create_runtime_lp,
    java_loom_default_config,
    nodejs_default_config,
)

_CONFIG_FACTORIES: Dict[str, Callable[..., RuntimeConfig]] = {
    "nodejs": nodejs_default_config,
    "node": nodejs_default_config,
    "node.js": nodejs_default_config,
    "bun": bun_default_config,
    "java_loom": java_loom_default_config,
    "javaloom": java_loom_default_config,
    "loom": java_loom_default_config,
}


def _build_runtime_config(
    runtime_name: str,
    workload: WorkloadSpec,
    config_overrides: Optional[Dict[str, Any]] = None,
) -> RuntimeConfig:
    """Build a RuntimeConfig aligned with the workload horizon and overrides."""
    key = runtime_name.strip().lower().replace("-", "_").replace(" ", "_")
    factory = _CONFIG_FACTORIES.get(key)
    if factory is None:
        raise ValueError(f"Unknown runtime '{runtime_name}'")

    overrides: Dict[str, Any] = {
        "end_time": workload.sim_time,
        "warmup_time": workload.warmup_time,
    }
    if config_overrides:
        overrides.update(config_overrides)
    return factory(**overrides)


def run_runtime_scenario(
    runtime_name: str,
    workload: WorkloadSpec,
    config_overrides: Optional[Dict[str, Any]] = None,
    seed: int = 42,
    use_coroutine: bool = False,
    dispatcher: str = "sequential",
) -> Dict[str, Any]:
    """Execute a single runtime benchmark replication and return combined metrics.

    Args:
        runtime_name: Target runtime (``"nodejs"``, ``"bun"``, or ``"java_loom"``).
        workload: CRN-controlled workload specification.
        config_overrides: Optional overrides applied to the runtime's default preset.
        seed: Deterministic RNG seed for ``WorkloadGeneratorLP``.
        use_coroutine: When True, wraps LPs in ``AsyncRuntimeCoAdapter`` to run on
            ``BkSysCoEventLoop``; otherwise uses ``dispatcher`` (default ``"sequential"``).
        dispatcher: Synchronous dispatcher type (``"sequential"`` or
            ``"distributed_sequential"``).

    Returns:
        Dictionary containing simulation metadata and all ``MetricsCollector.summary()`` fields.
    """
    config = _build_runtime_config(runtime_name, workload, config_overrides)
    # Size LadderQueue buckets near mean I/O duration (clamped to [1ms, 50ms]) to
    # keep bucket populations small without proliferating empty buckets across sim_time.
    bucket_width = min(0.05, max(0.001, workload.io_wait_ms / 1000.0))

    sim = Simulation(
        SimulationOptions(
            end_time=workload.sim_time,
            dispatcher=dispatcher,
            bucket_width=bucket_width,
        )
    )
    generator = WorkloadGeneratorLP(
        lp_id=1,
        target_lp_id=2,
        workload=workload,
        seed=seed,
    )
    runtime_lp = create_runtime_lp(runtime_name, lp_id=2, config=config)

    if use_coroutine:
        sim.lps = {
            1: AsyncRuntimeCoAdapter(generator, end_time=workload.sim_time),
            2: AsyncRuntimeCoAdapter(runtime_lp, end_time=workload.sim_time),
        }
    else:
        sim.lps = {1: generator, 2: runtime_lp}

    sim_stats = sim.run()
    rt_stats = runtime_lp.get_statistics()

    combined: Dict[str, Any] = {
        "runtime": config.name,
        "seed": seed,
        "arrival_rate": workload.arrival_rate,
        "sim_time": workload.sim_time,
        "warmup_time": workload.warmup_time,
        "events_processed": sim_stats.get("events_processed", 0),
        "wall_time": sim_stats.get("wall_time", 0.0),
    }
    combined.update(rt_stats)
    return combined


def build_io_bound_gateway(
    arrival_rate: float = 1000.0,
    sim_time: float = 12.0,
    warmup_time: float = 2.0,
) -> Tuple[WorkloadSpec, Dict[str, Any]]:
    """Scenario 1: High-concurrency I/O-bound gateway with shallow CPU stages."""
    # Calibrated with 0.3ms total CPU vs. 25ms async I/O to keep all three runtimes
    # below CPU saturation up to ~3000 rps and isolate memory & dispatch scaling.
    spec = WorkloadSpec(
        arrival_rate=arrival_rate,
        sim_time=sim_time,
        warmup_time=warmup_time,
        cpu_before_ms=0.2,
        io_wait_ms=25.0,
        cpu_after_ms=0.1,
        blocking_prob=0.0,
        pinning_prob=0.0,
        arrival_mode="poisson",
        service_dist="exponential",
    )
    return spec, {}


def build_mixed_cpu_io(
    arrival_rate: float = 350.0,
    sim_time: float = 12.0,
    warmup_time: float = 2.0,
) -> Tuple[WorkloadSpec, Dict[str, Any]]:
    """Scenario 2: Interleaved CPU compute bursts + async I/O pipeline."""
    # 4.0ms total CPU/req places single-threaded Node.js capacity near ~245 rps,
    # exposing event-loop HoL saturation well before 4-core Bun and Java Loom.
    spec = WorkloadSpec(
        arrival_rate=arrival_rate,
        sim_time=sim_time,
        warmup_time=warmup_time,
        cpu_before_ms=2.5,
        io_wait_ms=15.0,
        cpu_after_ms=1.5,
        blocking_prob=0.0,
        pinning_prob=0.0,
        arrival_mode="poisson",
        service_dist="exponential",
    )
    return spec, {}


def build_blocking_and_pinning(
    block_pin_prob: float = 0.25,
    arrival_rate: float = 300.0,
    sim_time: float = 12.0,
    warmup_time: float = 2.0,
) -> Tuple[WorkloadSpec, Dict[str, Any]]:
    """Scenario 3: Blocking syscall / libuv saturation & Loom carrier pinning stress."""
    # Varies blocking/pinning fraction symmetrically across runtimes to contrast
    # Node.js libuv pool queuing, Bun kernel-thread retention, and Loom pinning.
    spec = WorkloadSpec(
        arrival_rate=arrival_rate,
        sim_time=sim_time,
        warmup_time=warmup_time,
        cpu_before_ms=0.5,
        io_wait_ms=20.0,
        cpu_after_ms=0.3,
        blocking_prob=block_pin_prob,
        pinning_prob=block_pin_prob,
        arrival_mode="poisson",
        service_dist="exponential",
    )
    return spec, {}


def build_bursty_saturation(
    max_queue_size: int = 256,
    arrival_rate: float = 250.0,
    sim_time: float = 15.0,
    warmup_time: float = 3.0,
) -> Tuple[WorkloadSpec, Dict[str, Any]]:
    """Scenario 4: MMPP bursty traffic with finite admission capacity K."""
    # 5x burst intervals push transient demand above single-loop capacity while
    # finite K=max_queue_size exposes drop-rate and tail-latency divergence.
    spec = WorkloadSpec(
        arrival_rate=arrival_rate,
        sim_time=sim_time,
        warmup_time=warmup_time,
        cpu_before_ms=0.8,
        io_wait_ms=20.0,
        cpu_after_ms=0.4,
        blocking_prob=0.10,
        pinning_prob=0.10,
        arrival_mode="mmpp",
        service_dist="exponential",
        burst_multiplier=5.0,
        low_state_mean_s=1.0,
        high_state_mean_s=0.25,
    )
    return spec, {"max_queue_size": max_queue_size}


SCENARIO_BUILDERS: Dict[str, Callable[..., Tuple[WorkloadSpec, Dict[str, Any]]]] = {
    "io_bound_gateway": build_io_bound_gateway,
    "mixed_cpu_io": build_mixed_cpu_io,
    "blocking_and_pinning": build_blocking_and_pinning,
    "bursty_saturation": build_bursty_saturation,
}


def _print_demo_table() -> None:
    """Run Scenarios 1-4 across Node.js, Bun, and Java Loom and print summary table."""
    runtimes = ("nodejs", "bun", "java_loom")
    header = (
        f"{'Scenario':<22} | {'Runtime':<10} | {'Tput (rps)':>10} | "
        f"{'Mean (ms)':>9} | {'p95 (ms)':>9} | {'p99 (ms)':>9} | "
        f"{'Drop %':>6} | {'Util':>6} | {'Mem (MB)':>8}"
    )
    print("\n=== BkitEvsim Scenarios 1-4: Node.js vs Bun vs Java Loom ===")
    print(header)
    print("-" * len(header))

    for scenario_name, builder in SCENARIO_BUILDERS.items():
        workload, overrides = builder()
        for rt_name in runtimes:
            res = run_runtime_scenario(
                runtime_name=rt_name,
                workload=workload,
                config_overrides=overrides,
                seed=42,
            )
            print(
                f"{scenario_name:<22} | {res['runtime']:<10} | "
                f"{res['throughput_rps']:>10.1f} | {res['response_mean_ms']:>9.2f} | "
                f"{res['response_p95_ms']:>9.2f} | {res['response_p99_ms']:>9.2f} | "
                f"{res['drop_rate_pct']:>6.2f} | {res['utilization']:>6.3f} | "
                f"{res['mean_memory_mb']:>8.2f}"
            )


if __name__ == "__main__":
    _print_demo_table()
