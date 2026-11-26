# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""
Shared data models, runtime configurations, and DES telemetry collector
for asynchronous runtime performance evaluation (Node.js, Bun, Java Loom).

All simulation timestamps and durations are expressed in virtual seconds;
reporting helpers expose millisecond views where appropriate.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import numpy as np


@dataclass
class RequestSpec:
    """Specification of a single simulated request traversing an async runtime.

    All durations and timestamps are in virtual seconds.

    Attributes:
        request_id: Unique monotonically increasing request identifier.
        arrival_time: Virtual timestamp when the request first enters the system.
        cpu_before_io: Pre-I/O CPU execution demand (seconds).
        io_wait: Asynchronous or blocking I/O wait duration (seconds).
        cpu_after_io: Post-I/O CPU continuation demand (seconds).
        is_blocking_syscall: Whether the I/O step requires a blocking worker/thread
            (e.g., Node.js libuv offload) rather than non-blocking epoll/kqueue I/O.
        is_pinned_section: Whether the request enters a synchronized/native
            section that pins a Java Loom carrier thread during I/O.
        priority: Scheduling priority (lower value = higher priority).
        metadata: Extensible per-request tracking (e.g., ``origin_arrival_time``,
            ``stage_arrival_time``, ``hops``).
    """

    request_id: int
    arrival_time: float
    cpu_before_io: float
    io_wait: float
    cpu_after_io: float
    is_blocking_syscall: bool = False
    is_pinned_section: bool = False
    priority: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.arrival_time < 0.0:
            raise ValueError(f"arrival_time must be non-negative, got {self.arrival_time}")
        if self.cpu_before_io < 0.0 or self.io_wait < 0.0 or self.cpu_after_io < 0.0:
            raise ValueError("Request CPU and I/O durations must be non-negative")

    @property
    def total_cpu_time(self) -> float:
        """Total CPU service demand in seconds."""
        return self.cpu_before_io + self.cpu_after_io

    @property
    def total_demand_s(self) -> float:
        """Total ideal (uncontended) service demand in seconds."""
        return self.cpu_before_io + self.io_wait + self.cpu_after_io

    @property
    def total_demand_ms(self) -> float:
        """Total ideal (uncontended) service demand in milliseconds."""
        return self.total_demand_s * 1000.0


@dataclass
class RuntimeConfig:
    """Architectural and simulation configuration for a target async runtime.

    Attributes:
        name: Runtime identifier (``"nodejs"``, ``"bun"``, or ``"java_loom"``).
        num_cores: Logical CPU core count available to the runtime.
        max_queue_size: Total in-system capacity ``K`` (in-service + queued).
            Arrivals finding ``active_in_system >= max_queue_size`` are dropped,
            matching finite-buffer ``M/M/1/K`` semantics. ``None`` is unbounded.
        dispatch_overhead_ms: Per-event / task scheduling overhead (milliseconds).
        ctx_switch_overhead_ms: Context-switch / mount-unmount overhead (milliseconds).
        cpu_speed_factor: Multiplier applied to CPU burst demands (< 1.0 is faster).
        base_memory_mb: Baseline resident runtime memory footprint (MiB).
        per_task_memory_kb: Memory footprint per concurrent in-flight task/request (KiB).
        per_thread_stack_kb: Stack memory per OS/carrier/worker thread (KiB).
        libuv_pool_size: Node.js ``UV_THREADPOOL_SIZE`` for blocking syscalls.
        num_kernel_threads: Bun worker/kernel thread concurrency.
        num_carriers: Java Loom ``ForkJoinPool`` carrier thread parallelism.
        warmup_time: Initial transient warmup cutoff in virtual seconds.
        end_time: Total simulation horizon in virtual seconds.
    """

    name: str
    num_cores: int = 4
    max_queue_size: Optional[int] = None
    dispatch_overhead_ms: float = 0.0
    ctx_switch_overhead_ms: float = 0.0
    cpu_speed_factor: float = 1.0
    base_memory_mb: float = 40.0
    per_task_memory_kb: float = 16.0
    per_thread_stack_kb: float = 1024.0
    libuv_pool_size: int = 4
    num_kernel_threads: int = 4
    num_carriers: int = 4
    warmup_time: float = 0.0
    end_time: float = 10.0

    def __post_init__(self) -> None:
        if self.num_cores < 1:
            raise ValueError("num_cores must be >= 1")
        if self.max_queue_size is not None and self.max_queue_size < 1:
            raise ValueError("max_queue_size must be >= 1 when specified")
        if self.cpu_speed_factor <= 0.0:
            raise ValueError("cpu_speed_factor must be > 0")
        if self.libuv_pool_size < 1 or self.num_kernel_threads < 1 or self.num_carriers < 1:
            raise ValueError("Pool/thread/carrier counts must be >= 1")
        if self.warmup_time < 0.0:
            raise ValueError("warmup_time must be >= 0")
        if self.end_time < self.warmup_time:
            raise ValueError("end_time must be >= warmup_time")

    @property
    def dispatch_overhead_s(self) -> float:
        """Per-dispatch overhead converted to seconds."""
        return self.dispatch_overhead_ms / 1000.0

    @property
    def ctx_switch_overhead_s(self) -> float:
        """Context-switch overhead converted to seconds."""
        return self.ctx_switch_overhead_ms / 1000.0

    @property
    def observation_window_s(self) -> float:
        """Steady-state observation duration in seconds."""
        return max(0.0, self.end_time - self.warmup_time)


def nodejs_default_config(**overrides: Any) -> RuntimeConfig:
    """Create the default Node.js (event loop + libuv pool) RuntimeConfig."""
    params: Dict[str, Any] = {
        "name": "nodejs",
        "num_cores": 4,
        "libuv_pool_size": 4,
        "dispatch_overhead_ms": 0.035,
        "ctx_switch_overhead_ms": 0.015,
        "cpu_speed_factor": 1.00,
        "base_memory_mb": 45.0,
        "per_task_memory_kb": 24.0,
        "per_thread_stack_kb": 512.0,
    }
    params.update(overrides)
    return RuntimeConfig(**params)


def bun_default_config(**overrides: Any) -> RuntimeConfig:
    """Create the default Bun (Zig + JSC + multi-kernel-thread) RuntimeConfig."""
    params: Dict[str, Any] = {
        "name": "bun",
        "num_cores": 4,
        "num_kernel_threads": 4,
        "dispatch_overhead_ms": 0.012,
        "ctx_switch_overhead_ms": 0.045,
        "cpu_speed_factor": 0.82,
        "base_memory_mb": 28.0,
        "per_task_memory_kb": 16.0,
        "per_thread_stack_kb": 1024.0,
    }
    params.update(overrides)
    return RuntimeConfig(**params)


def java_loom_default_config(**overrides: Any) -> RuntimeConfig:
    """Create the default Java Loom (M:N virtual threads + ForkJoinPool) RuntimeConfig."""
    params: Dict[str, Any] = {
        "name": "java_loom",
        "num_cores": 4,
        "num_carriers": 4,
        "dispatch_overhead_ms": 0.008,
        "ctx_switch_overhead_ms": 0.005,
        "cpu_speed_factor": 0.90,
        "base_memory_mb": 75.0,
        "per_task_memory_kb": 4.0,
        "per_thread_stack_kb": 1024.0,
    }
    params.update(overrides)
    return RuntimeConfig(**params)


class MetricsCollector:
    """Exact time-weighted and sample-based DES telemetry collector.

    Time-weighted integrals (queue length, in-system count, busy servers,
    memory footprint) are clipped strictly to ``[warmup_time, end_time]``.
    Per-request latency samples and arrival/drop counts are recorded for
    requests arriving at or after ``warmup_time``.
    """

    def __init__(
        self,
        warmup_time: float = 0.0,
        num_servers: int = 1,
        base_memory_mb: float = 0.0,
    ) -> None:
        self.warmup_time = float(warmup_time)
        self.num_servers = max(1, int(num_servers))
        self.base_memory_mb = float(base_memory_mb)

        self._last_t: float = 0.0
        self._queue_len: int = 0
        self._in_system: int = 0
        self._busy_servers: int = 0
        self._memory_mb: float = float(base_memory_mb)
        self._finalized_end_time: Optional[float] = None

        self._area_queue_len: float = 0.0
        self._area_in_system: float = 0.0
        self._area_busy_servers: float = 0.0
        self._area_memory_mb: float = 0.0
        self.peak_memory_mb: float = float(base_memory_mb)

        self.total_arrivals: int = 0
        self.total_admitted: int = 0
        self.total_dropped: int = 0
        self.arrivals_in_window: int = 0
        self.admitted_in_window: int = 0
        self.dropped_in_window: int = 0
        self.completed_in_window: int = 0

        self._response_times_ms: List[float] = []
        self._wait_times_ms: List[float] = []
        self._service_times_ms: List[float] = []
        self._event_loop_lags_ms: List[float] = []

        self.context_switches: int = 0
        self.park_unpark_count: int = 0
        self.pinned_count: int = 0
        self.libuv_offloads: int = 0

    def _integrate_until(self, target_t: float) -> None:
        """Accumulate time-weighted state areas over [max(last_t, warmup), target_t]."""
        # Clip integration start to warmup_time so initial transient occupancy is excluded
        # from steady-state averages even when state updates span across warmup_time.
        start = max(self._last_t, self.warmup_time)
        if target_t > start:
            dt = target_t - start
            self._area_queue_len += self._queue_len * dt
            self._area_in_system += self._in_system * dt
            self._area_busy_servers += self._busy_servers * dt
            self._area_memory_mb += self._memory_mb * dt
            if self._memory_mb > self.peak_memory_mb:
                self.peak_memory_mb = self._memory_mb

    def update_state(
        self,
        now: float,
        queue_len: int,
        in_system: int,
        busy_servers: int,
        memory_mb: float,
    ) -> None:
        """Integrate previous state up to ``now`` and record updated system state."""
        if now < self._last_t:
            raise ValueError(
                f"Non-monotonic state update timestamp: now={now} < last_t={self._last_t}"
            )
        self._integrate_until(now)
        self._last_t = now
        self._queue_len = queue_len
        self._in_system = in_system
        self._busy_servers = busy_servers
        self._memory_mb = memory_mb
        if now >= self.warmup_time and memory_mb > self.peak_memory_mb:
            self.peak_memory_mb = memory_mb

    def record_arrival(self, now: float, admitted: bool) -> None:
        """Record an arriving request and whether it was admitted or dropped."""
        self.total_arrivals += 1
        if admitted:
            self.total_admitted += 1
        else:
            self.total_dropped += 1

        if now >= self.warmup_time:
            self.arrivals_in_window += 1
            if admitted:
                self.admitted_in_window += 1
            else:
                self.dropped_in_window += 1

    def record_completion(
        self,
        arrival_time: float,
        start_service_time: float,
        completion_time: float,
        queue_wait: float,
        service_time: float,
        event_loop_lag: float = 0.0,
    ) -> None:
        """Record completion metrics for requests arriving inside the observation window."""
        if arrival_time < self.warmup_time:
            return
        response_time = completion_time - arrival_time
        self._response_times_ms.append(response_time * 1000.0)
        self._wait_times_ms.append(queue_wait * 1000.0)
        self._service_times_ms.append(service_time * 1000.0)
        self._event_loop_lags_ms.append(event_loop_lag * 1000.0)
        self.completed_in_window += 1

    def record_context_switch(self, now: float, count: int = 1) -> None:
        """Increment context switch counter if ``now >= warmup_time``."""
        if now >= self.warmup_time:
            self.context_switches += count

    def record_park_unpark(self, now: float, count: int = 1) -> None:
        """Increment virtual-thread park/unpark counter if ``now >= warmup_time``."""
        if now >= self.warmup_time:
            self.park_unpark_count += count

    def record_pinned(self, now: float, count: int = 1) -> None:
        """Increment carrier-pinning event counter if ``now >= warmup_time``."""
        if now >= self.warmup_time:
            self.pinned_count += count

    def record_libuv_offload(self, now: float, count: int = 1) -> None:
        """Increment libuv thread-pool offload counter if ``now >= warmup_time``."""
        if now >= self.warmup_time:
            self.libuv_offloads += count

    def finalize(self, end_time: float) -> None:
        """Flush remaining state integrals up to ``end_time``."""
        end_t = float(end_time)
        self._integrate_until(end_t)
        self._last_t = max(self._last_t, end_t)
        self._finalized_end_time = end_t

    @staticmethod
    def _summarize_samples(samples: List[float]) -> tuple[float, float, float, float, float, float]:
        """Compute (mean, std, p50, p95, p99, max) for a list of samples."""
        if not samples:
            return 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
        arr = np.asarray(samples, dtype=np.float64)
        mean_val = float(np.mean(arr))
        std_val = float(np.std(arr, ddof=1)) if arr.size > 1 else 0.0
        p50, p95, p99 = (float(x) for x in np.percentile(arr, [50.0, 95.0, 99.0]))
        max_val = float(np.max(arr))
        return mean_val, std_val, p50, p95, p99, max_val

    def summary(self) -> Dict[str, Any]:
        """Return a standardized telemetry dictionary over ``[warmup_time, end_time]``."""
        end_t = self._finalized_end_time if self._finalized_end_time is not None else self._last_t
        window = max(0.0, end_t - self.warmup_time)

        arrivals = self.arrivals_in_window
        admitted = self.admitted_in_window
        completed = self.completed_in_window
        dropped = self.dropped_in_window
        drop_rate_pct = (100.0 * dropped / arrivals) if arrivals > 0 else 0.0

        throughput_rps = (completed / window) if window > 0.0 else 0.0
        if window <= 0.0:
            arrival_rate_eff = 0.0
        elif completed == admitted:
            arrival_rate_eff = admitted / window
        else:
            arrival_rate_eff = completed / window

        resp_mean, resp_std, resp_p50, resp_p95, resp_p99, resp_max = self._summarize_samples(
            self._response_times_ms
        )
        wait_mean, _, _, wait_p95, wait_p99, _ = self._summarize_samples(self._wait_times_ms)
        lag_mean, _, _, _, lag_p99, _ = self._summarize_samples(self._event_loop_lags_ms)

        avg_queue_length = (self._area_queue_len / window) if window > 0.0 else 0.0
        avg_in_system = (self._area_in_system / window) if window > 0.0 else 0.0
        utilization = (
            (self._area_busy_servers / (window * self.num_servers)) if window > 0.0 else 0.0
        )
        mean_memory_mb = (
            (self._area_memory_mb / window) if window > 0.0 else self.base_memory_mb
        )

        # Little's Law sanity ratio: L / (lambda_eff * W) approaches 1.0 in steady state
        if throughput_rps > 0.0 and resp_mean > 0.0:
            littles_law_ratio = avg_in_system / (throughput_rps * (resp_mean / 1000.0))
        else:
            littles_law_ratio = 1.0

        return {
            "window_duration_s": window,
            "arrivals": arrivals,
            "admitted": admitted,
            "completed": completed,
            "dropped": dropped,
            "drop_rate_pct": drop_rate_pct,
            "throughput_rps": throughput_rps,
            "arrival_rate_eff": arrival_rate_eff,
            "response_mean_ms": resp_mean,
            "response_std_ms": resp_std,
            "response_p50_ms": resp_p50,
            "response_p95_ms": resp_p95,
            "response_p99_ms": resp_p99,
            "response_max_ms": resp_max,
            "wait_mean_ms": wait_mean,
            "wait_p95_ms": wait_p95,
            "wait_p99_ms": wait_p99,
            "avg_queue_length": avg_queue_length,
            "avg_in_system": avg_in_system,
            "utilization": utilization,
            "mean_memory_mb": mean_memory_mb,
            "peak_memory_mb": self.peak_memory_mb,
            "context_switches": self.context_switches,
            "park_unpark_count": self.park_unpark_count,
            "pinned_count": self.pinned_count,
            "libuv_offloads": self.libuv_offloads,
            "event_loop_lag_mean_ms": lag_mean,
            "event_loop_lag_p99_ms": lag_p99,
            "littles_law_ratio": littles_law_ratio,
        }


__all__ = [
    "RequestSpec",
    "RuntimeConfig",
    "MetricsCollector",
    "nodejs_default_config",
    "bun_default_config",
    "java_loom_default_config",
]
