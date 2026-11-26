# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""
Shared Logical Process base contracts, workload generation, and coroutine
adapter for asynchronous runtime DES models (Node.js, Bun, Java Loom).
"""
from __future__ import annotations

from abc import abstractmethod
from dataclasses import dataclass
import math
from typing import Any, Dict, Optional

import numpy as np

from bkitevsim.core.event import Event
from bkitevsim.core.logical_process import BkSysLogicalProcess, BkSysLogicalProcessState
from bkitevsim.core.logical_coProcess import BkSysCoLogicalProcess
from bkitevsim.runtimes.models import MetricsCollector, RequestSpec, RuntimeConfig


class RuntimeEventType:
    """Standard event-type constants shared across runtime DES models."""

    GENERATE_ARRIVAL = "GENERATE_ARRIVAL"
    REQUEST_ARRIVAL = "REQUEST_ARRIVAL"
    CPU_PRE_COMPLETE = "CPU_PRE_COMPLETE"
    IO_COMPLETE = "IO_COMPLETE"
    BLOCKING_IO_COMPLETE = "BLOCKING_IO_COMPLETE"
    CPU_POST_COMPLETE = "CPU_POST_COMPLETE"
    STAGE_EXIT = "STAGE_EXIT"


@dataclass
class WorkloadSpec:
    """Parameterized workload specification for CRN-reproducible arrival & demand streams.

    Attributes:
        arrival_rate: Baseline arrival rate ``lambda`` (requests / virtual second).
        sim_time: Total simulation horizon (virtual seconds).
        warmup_time: Warmup transient duration before recording metrics (seconds).
        cpu_before_ms: Mean pre-I/O CPU execution demand (milliseconds).
        io_wait_ms: Mean I/O wait duration (milliseconds).
        cpu_after_ms: Mean post-I/O CPU continuation demand (milliseconds).
        blocking_prob: Probability that a request triggers a blocking syscall.
        pinning_prob: Probability that a request enters a carrier-pinned section.
        arrival_mode: Arrival process (``"poisson"``, ``"mmpp"``, or ``"deterministic"``).
        service_dist: Service demand distribution (``"exponential"``, ``"lognormal"``,
            or ``"deterministic"``).
        burst_multiplier: MMPP high-state rate multiplier relative to ``arrival_rate``.
        low_state_mean_s: Mean sojourn time in MMPP low-rate state (seconds).
        high_state_mean_s: Mean sojourn time in MMPP high-rate burst state (seconds).
        lognormal_sigma: Log-space standard deviation when ``service_dist == "lognormal"``.
    """

    arrival_rate: float
    sim_time: float = 10.0
    warmup_time: float = 2.0
    cpu_before_ms: float = 0.5
    io_wait_ms: float = 20.0
    cpu_after_ms: float = 0.3
    blocking_prob: float = 0.0
    pinning_prob: float = 0.0
    arrival_mode: str = "poisson"
    service_dist: str = "exponential"
    burst_multiplier: float = 5.0
    low_state_mean_s: float = 1.0
    high_state_mean_s: float = 0.25
    lognormal_sigma: float = 0.5

    def __post_init__(self) -> None:
        if self.arrival_rate <= 0.0:
            raise ValueError("arrival_rate must be > 0")
        if self.sim_time <= 0.0:
            raise ValueError("sim_time must be > 0")
        if self.warmup_time < 0.0 or self.warmup_time > self.sim_time:
            raise ValueError("warmup_time must satisfy 0 <= warmup_time <= sim_time")
        if not (0.0 <= self.blocking_prob <= 1.0):
            raise ValueError("blocking_prob must be in [0, 1]")
        if not (0.0 <= self.pinning_prob <= 1.0):
            raise ValueError("pinning_prob must be in [0, 1]")
        if self.arrival_mode not in ("poisson", "mmpp", "deterministic"):
            raise ValueError(f"Unsupported arrival_mode: {self.arrival_mode}")
        if self.service_dist not in ("exponential", "lognormal", "deterministic"):
            raise ValueError(f"Unsupported service_dist: {self.service_dist}")


class WorkloadGeneratorLP(BkSysLogicalProcess):
    """CRN-safe synthetic request arrival and demand generator Logical Process.

    Uses a dedicated ``numpy.random.default_rng(seed)`` independent of downstream
    runtime state so identical seeds produce identical request traces across
    Node.js, Bun, and Java Loom experiments.
    """

    def __init__(
        self,
        lp_id: int,
        target_lp_id: int,
        workload: WorkloadSpec,
        seed: int = 42,
    ) -> None:
        super().__init__(lp_id, BkSysLogicalProcessState())
        self.target_lp_id = target_lp_id
        self.workload = workload
        self.seed = seed
        # Dedicated per-generator RNG guarantees Common Random Numbers (CRN):
        # identical seeds yield identical arrival/demand streams regardless of runtime state.
        self._rng = np.random.default_rng(seed)
        self._next_request_id = 1
        self._mmpp_high_state = False

    def initialize(self) -> None:
        """Schedule the initial GENERATE_ARRIVAL event at or after t=0."""
        first_t = self._sample_next_arrival_time(0.0)
        if first_t < self.workload.sim_time:
            self.send_event(
                Event(
                    timestamp=first_t,
                    sender_id=self.lp_id,
                    receiver_id=self.lp_id,
                    event_type=RuntimeEventType.GENERATE_ARRIVAL,
                    payload=None,
                )
            )

    def handle_event(self, event: Event) -> None:
        """Emit a REQUEST_ARRIVAL to target_lp_id and chain the next arrival."""
        if event.event_type != RuntimeEventType.GENERATE_ARRIVAL:
            return
        now = event.timestamp
        self.local_virt_time = now

        req = self._build_request(now)
        self.send_event(
            Event(
                timestamp=now,
                sender_id=self.lp_id,
                receiver_id=self.target_lp_id,
                event_type=RuntimeEventType.REQUEST_ARRIVAL,
                payload=req,
            )
        )

        next_t = self._sample_next_arrival_time(now)
        if next_t < self.workload.sim_time:
            self.send_event(
                Event(
                    timestamp=next_t,
                    sender_id=self.lp_id,
                    receiver_id=self.lp_id,
                    event_type=RuntimeEventType.GENERATE_ARRIVAL,
                    payload=None,
                )
            )

    def _sample_next_arrival_time(self, now: float) -> float:
        """Sample the next arrival timestamp >= now using the configured arrival process."""
        mode = self.workload.arrival_mode
        if mode == "deterministic":
            return now + (1.0 / self.workload.arrival_rate)
        if mode == "poisson":
            return now + float(self._rng.exponential(1.0 / self.workload.arrival_rate))

        # Exact competing-exponential jump chain for 2-state MMPP:
        # at each step, race next arrival against state switch and advance clock.
        t = now
        while True:
            if self._mmpp_high_state:
                rate = self.workload.arrival_rate * self.workload.burst_multiplier
                mean_sojourn = self.workload.high_state_mean_s
            else:
                rate = self.workload.arrival_rate
                mean_sojourn = self.workload.low_state_mean_s

            dt_arrival = float(self._rng.exponential(1.0 / rate))
            dt_switch = float(self._rng.exponential(mean_sojourn))
            if dt_arrival <= dt_switch:
                return t + dt_arrival
            t += dt_switch
            self._mmpp_high_state = not self._mmpp_high_state

    def _sample_duration_s(self, mean_ms: float) -> float:
        """Sample a non-negative duration in seconds with exact target mean."""
        if mean_ms <= 0.0:
            return 0.0
        mean_s = mean_ms / 1000.0
        dist = self.workload.service_dist
        if dist == "deterministic":
            return mean_s
        if dist == "exponential":
            return float(self._rng.exponential(mean_s))
        sigma = self.workload.lognormal_sigma
        # Shift log-space mean so E[exp(mu + sigma*Z)] = exp(mu + 0.5*sigma^2) == mean_s
        mu = math.log(mean_s) - 0.5 * sigma * sigma
        return float(self._rng.lognormal(mean=mu, sigma=sigma))

    def _build_request(self, now: float) -> RequestSpec:
        """Construct a RequestSpec with CRN-sampled service demands and flags."""
        req_id = self._next_request_id
        self._next_request_id += 1

        cpu_before = self._sample_duration_s(self.workload.cpu_before_ms)
        io_wait = self._sample_duration_s(self.workload.io_wait_ms)
        cpu_after = self._sample_duration_s(self.workload.cpu_after_ms)
        is_blocking = bool(self._rng.random() < self.workload.blocking_prob)
        is_pinned = bool(self._rng.random() < self.workload.pinning_prob)

        return RequestSpec(
            request_id=req_id,
            arrival_time=now,
            cpu_before_io=cpu_before,
            io_wait=io_wait,
            cpu_after_io=cpu_after,
            is_blocking_syscall=is_blocking,
            is_pinned_section=is_pinned,
            metadata={
                "origin_arrival_time": now,
                "stage_arrival_time": now,
                "hops": 0,
            },
        )


class AsyncRuntimeLP(BkSysLogicalProcess):
    """Abstract base Logical Process for asynchronous runtime DES models.

    Provides standardized admission control, downstream stage forwarding,
    warmup-clipped telemetry collection, and lifecycle finalization.
    """

    def __init__(
        self,
        lp_id: int,
        config: RuntimeConfig,
        next_lp_id: Optional[int] = None,
        num_servers: int = 1,
    ) -> None:
        super().__init__(lp_id, BkSysLogicalProcessState())
        self.config = config
        self.next_lp_id = next_lp_id
        self.num_servers = max(1, int(num_servers))
        self.metrics = MetricsCollector(
            warmup_time=config.warmup_time,
            num_servers=self.num_servers,
            base_memory_mb=config.base_memory_mb,
        )

    def initialize(self) -> None:
        """Passive runtime LPs start empty; subclasses may override if needed."""
        pass

    @abstractmethod
    def handle_event(self, event: Event) -> None:
        """Handle a simulation event at ``event.timestamp``."""
        raise NotImplementedError

    def _check_admission(self, now: float, in_system: int) -> bool:
        """Enforce finite capacity K=max_queue_size and record arrival telemetry."""
        admitted = (
            self.config.max_queue_size is None
            or in_system < self.config.max_queue_size
        )
        self.metrics.record_arrival(now, admitted)
        return admitted

    def _emit_completion(self, now: float, req: RequestSpec) -> None:
        """Forward a completed request as STAGE_EXIT if next_lp_id is configured."""
        if self.next_lp_id is not None:
            self.send_event(
                Event(
                    timestamp=now,
                    sender_id=self.lp_id,
                    receiver_id=self.next_lp_id,
                    event_type=RuntimeEventType.STAGE_EXIT,
                    payload=req,
                )
            )

    def finalize(self) -> None:
        """Finalize time-weighted telemetry integrals at config.end_time."""
        self.metrics.finalize(self.config.end_time)

    def get_statistics(self) -> Dict[str, Any]:
        """Return summary statistics dictionary from the MetricsCollector."""
        return self.metrics.summary()


class AsyncRuntimeCoAdapter(BkSysCoLogicalProcess):
    """Coroutine adapter wrapping a synchronous AsyncRuntimeLP (or BkSysLogicalProcess)
    so it can execute inside ``BkSysCoEventLoop`` via ``Simulation``.
    """

    def __init__(
        self,
        wrapped_lp: BkSysLogicalProcess,
        end_time: Optional[float] = None,
        step_interval: float = 0.5,
        **kwargs: Any,
    ) -> None:
        super().__init__(wrapped_lp.lp_id, wrapped_lp.state, **kwargs)
        self.wrapped_lp = wrapped_lp
        self._explicit_end_time = end_time
        self._step_interval = step_interval
        # Route wrapped LP's outgoing events dynamically through _forward_send_event so
        # later rebinding of adapter.send_event (e.g., by dispatchers) still propagates.
        self.wrapped_lp.send_event = self._forward_send_event

    def _forward_send_event(self, event: Event) -> None:
        """Forward events emitted by wrapped_lp through this adapter's send_event."""
        self.send_event(event)

    def set_event_loop(self, event_loop: Any) -> None:
        """Bind event loop and ensure wrapped_lp.send_event delegates through adapter."""
        super().set_event_loop(event_loop)
        self.wrapped_lp.send_event = self._forward_send_event

    def initialize(self) -> None:
        """Initialize the wrapped Logical Process."""
        self.wrapped_lp.send_event = self._forward_send_event
        self.wrapped_lp.initialize()

    def handle_event(self, event: Event) -> None:
        """Synchronize LVT and forward incoming events to wrapped_lp."""
        self.local_virt_time = event.timestamp
        self.wrapped_lp.set_local_virt_time(event.timestamp)
        self.wrapped_lp.handle_event(event)

    def finalize(self) -> None:
        """Finalize the wrapped Logical Process."""
        self.wrapped_lp.finalize()

    def get_statistics(self) -> Dict[str, Any]:
        """Delegate statistics retrieval to wrapped_lp when supported."""
        if hasattr(self.wrapped_lp, "get_statistics"):
            return self.wrapped_lp.get_statistics()
        return {
            "lp_id": self.lp_id,
            "local_virt_time": self.wrapped_lp.local_virt_time,
        }

    async def coroutine_run(self) -> None:
        """Drive initialization, virtual-time progression until end_time, and finalization."""
        self.initialize()
        if not self._event_loop:
            return
        horizon = (
            self._explicit_end_time
            if self._explicit_end_time is not None
            else self._event_loop.end_time
        )
        while self._event_loop.current_time < horizon:
            remaining = horizon - self._event_loop.current_time
            step = min(self._step_interval, remaining)
            if step <= 0.0:
                break
            await self.advance_time(step)
        self.finalize()


__all__ = [
    "RuntimeEventType",
    "WorkloadSpec",
    "WorkloadGeneratorLP",
    "AsyncRuntimeLP",
    "AsyncRuntimeCoAdapter",
]
