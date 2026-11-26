# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""
Scenario 5: Multi-Stage Queuing Network (Figure 1 of docs/docs.pdf) with
Asynchronous Runtime CPU Stage (Node.js, Bun, or Java Loom).

Topology:
    SourceLP -> IODeviceLP (M/M/1, mu4=500 rps)
             -> CPU Stage (NodeJSRuntimeLP / BunRuntimeLP / JavaLoomRuntimeLP)
             -> RouterLP:
                  - p_printer = 0.25 -> PrinterLP (M/M/1, mu2=200 rps) -> IODeviceLP
                  - p_disk    = 0.75 -> DiskLP    (M/M/1, mu3=400 rps):
                                          - p_feedback = 0.30 -> IODeviceLP
                                          - p_exit     = 0.70 -> SinkLP
"""
from __future__ import annotations

from collections import deque
from typing import Any, Deque, Dict, List, Optional

import numpy as np

from bkitevsim.core import (
    BkSysLogicalProcess,
    BkSysLogicalProcessState,
    Event,
    Simulation,
    SimulationOptions,
)
from bkitevsim.runtimes import (
    MetricsCollector,
    RequestSpec,
    RuntimeConfig,
    RuntimeEventType,
    bun_default_config,
    create_runtime_lp,
    java_loom_default_config,
    nodejs_default_config,
)

_NETWORK_EVENT_SERVICE_COMPLETE = "NETWORK_SERVICE_COMPLETE"

_CONFIG_FACTORIES = {
    "nodejs": nodejs_default_config,
    "node": nodejs_default_config,
    "node.js": nodejs_default_config,
    "bun": bun_default_config,
    "java_loom": java_loom_default_config,
    "javaloom": java_loom_default_config,
    "loom": java_loom_default_config,
}


class NetworkSourceLP(BkSysLogicalProcess):
    """Poisson arrival generator feeding Figure 1's IODeviceLP."""

    def __init__(
        self,
        lp_id: int,
        target_lp_id: int,
        arrival_rate: float,
        sim_time: float,
        seed: int = 42,
    ) -> None:
        super().__init__(lp_id, BkSysLogicalProcessState())
        self.target_lp_id = target_lp_id
        self.arrival_rate = arrival_rate
        self.sim_time = sim_time
        self._rng = np.random.default_rng(seed)
        self.generated: int = 0
        self._next_request_id: int = 1

    def initialize(self) -> None:
        """Schedule first Poisson arrival."""
        first_t = float(self._rng.exponential(1.0 / self.arrival_rate))
        if first_t < self.sim_time:
            self.send_event(
                Event(
                    timestamp=first_t,
                    sender_id=self.lp_id,
                    receiver_id=self.lp_id,
                    event_type=RuntimeEventType.GENERATE_ARRIVAL,
                )
            )

    def handle_event(self, event: Event) -> None:
        """Emit a new RequestSpec into the network and schedule the next arrival."""
        if event.event_type != RuntimeEventType.GENERATE_ARRIVAL:
            return
        now = event.timestamp
        self.local_virt_time = now

        req_id = self._next_request_id
        self._next_request_id += 1
        self.generated += 1

        req = RequestSpec(
            request_id=req_id,
            arrival_time=now,
            cpu_before_io=0.0,
            io_wait=0.0,
            cpu_after_io=0.0,
            metadata={
                "origin_arrival_time": now,
                "stage_arrival_time": now,
                "hops": 0,
            },
        )
        self.send_event(
            Event(
                timestamp=now,
                sender_id=self.lp_id,
                receiver_id=self.target_lp_id,
                event_type=RuntimeEventType.REQUEST_ARRIVAL,
                payload=req,
            )
        )

        next_t = now + float(self._rng.exponential(1.0 / self.arrival_rate))
        if next_t < self.sim_time:
            self.send_event(
                Event(
                    timestamp=next_t,
                    sender_id=self.lp_id,
                    receiver_id=self.lp_id,
                    event_type=RuntimeEventType.GENERATE_ARRIVAL,
                )
            )


class MM1StageLP(BkSysLogicalProcess):
    """Single-server M/M/1 queueing station with optional per-CPU-visit demand sampling."""

    def __init__(
        self,
        lp_id: int,
        service_rate: float,
        next_lp_id: int,
        sim_time: float,
        warmup_time: float,
        seed: int,
        outbound_event_type: str = RuntimeEventType.REQUEST_ARRIVAL,
        sample_cpu_demands: bool = False,
        cpu_before_ms: float = 2.5,
        io_wait_ms: float = 5.0,
        cpu_after_ms: float = 1.0,
        blocking_prob: float = 0.10,
        pinning_prob: float = 0.10,
    ) -> None:
        super().__init__(lp_id, BkSysLogicalProcessState())
        self.service_rate = service_rate
        self.next_lp_id = next_lp_id
        self.sim_time = sim_time
        self.outbound_event_type = outbound_event_type
        self.sample_cpu_demands = sample_cpu_demands
        self.cpu_before_ms = cpu_before_ms
        self.io_wait_ms = io_wait_ms
        self.cpu_after_ms = cpu_after_ms
        self.blocking_prob = blocking_prob
        self.pinning_prob = pinning_prob

        self._rng = np.random.default_rng(seed)
        self._busy: bool = False
        self._queue: Deque[RequestSpec] = deque()
        self.in_system: int = 0
        self.metrics = MetricsCollector(warmup_time=warmup_time, num_servers=1)

    def initialize(self) -> None:
        """Record initial idle state at t=0."""
        self._update_state(0.0)

    def handle_event(self, event: Event) -> None:
        """Process arrival or service completion at this M/M/1 stage."""
        now = event.timestamp
        self.local_virt_time = now

        if event.event_type in (RuntimeEventType.REQUEST_ARRIVAL, RuntimeEventType.STAGE_EXIT):
            req: RequestSpec = event.payload
            self.in_system += 1
            self.metrics.record_arrival(now, True)
            if not self._busy:
                self._start_service(now, req)
            else:
                self._queue.append(req)
            self._update_state(now)
        elif event.event_type == _NETWORK_EVENT_SERVICE_COMPLETE:
            req = event.payload
            self.in_system -= 1
            self._busy = False
            self._forward(now, req)
            if self._queue:
                next_req = self._queue.popleft()
                self._start_service(now, next_req)
            self._update_state(now)

    def _start_service(self, now: float, req: RequestSpec) -> None:
        """Occupy server and schedule service completion."""
        self._busy = True
        dur = float(self._rng.exponential(1.0 / self.service_rate))
        self.send_event(
            Event(
                timestamp=now + dur,
                sender_id=self.lp_id,
                receiver_id=self.lp_id,
                event_type=_NETWORK_EVENT_SERVICE_COMPLETE,
                payload=req,
            )
        )

    def _forward(self, now: float, req: RequestSpec) -> None:
        """Forward request to next LP, optionally populating fresh CPU visit demands."""
        req.metadata["hops"] = req.metadata.get("hops", 0) + 1
        req.metadata["stage_arrival_time"] = now
        if self.sample_cpu_demands:
            # Reset req.arrival_time to CPU stage entry while keeping metadata["origin_arrival_time"]
            # intact so CPU MetricsCollector measures per-visit sojourn without double-counting loops.
            req.arrival_time = now
            req.cpu_before_io = float(self._rng.exponential(self.cpu_before_ms / 1000.0))
            req.io_wait = float(self._rng.exponential(self.io_wait_ms / 1000.0))
            req.cpu_after_io = float(self._rng.exponential(self.cpu_after_ms / 1000.0))
            req.is_blocking_syscall = bool(self._rng.random() < self.blocking_prob)
            req.is_pinned_section = bool(self._rng.random() < self.pinning_prob)

        self.send_event(
            Event(
                timestamp=now,
                sender_id=self.lp_id,
                receiver_id=self.next_lp_id,
                event_type=self.outbound_event_type,
                payload=req,
            )
        )

    def _update_state(self, now: float) -> None:
        """Update time-weighted utilization and occupancy metrics."""
        self.metrics.update_state(
            now=now,
            queue_len=len(self._queue),
            in_system=self.in_system,
            busy_servers=1 if self._busy else 0,
            memory_mb=0.0,
        )

    def finalize(self) -> None:
        """Flush metrics up to sim_time."""
        self.metrics.finalize(self.sim_time)


class ProbabilisticRouterLP(BkSysLogicalProcess):
    """Zero-delay probabilistic router splitting CPU exits between Printer and Disk."""

    def __init__(
        self,
        lp_id: int,
        branches: List[tuple[float, int, str]],
        seed: int = 42,
    ) -> None:
        super().__init__(lp_id, BkSysLogicalProcessState())
        self.branches = branches
        self._rng = np.random.default_rng(seed)

    def initialize(self) -> None:
        pass

    def handle_event(self, event: Event) -> None:
        """Route incoming request instantaneously according to branch probabilities."""
        now = event.timestamp
        self.local_virt_time = now
        req: RequestSpec = event.payload

        u = float(self._rng.random())
        cumulative = 0.0
        target_id = self.branches[-1][1]
        out_type = self.branches[-1][2]
        for prob, lp_target, ev_type in self.branches:
            cumulative += prob
            if u < cumulative:
                target_id = lp_target
                out_type = ev_type
                break

        self.send_event(
            Event(
                timestamp=now,
                sender_id=self.lp_id,
                receiver_id=target_id,
                event_type=out_type,
                payload=req,
            )
        )


class DiskFeedbackLP(MM1StageLP):
    """M/M/1 Disk station with probabilistic feedback to IODeviceLP or exit to SinkLP."""

    def __init__(
        self,
        lp_id: int,
        service_rate: float,
        feedback_lp_id: int,
        sink_lp_id: int,
        p_feedback: float,
        sim_time: float,
        warmup_time: float,
        seed: int,
    ) -> None:
        super().__init__(
            lp_id=lp_id,
            service_rate=service_rate,
            next_lp_id=sink_lp_id,
            sim_time=sim_time,
            warmup_time=warmup_time,
            seed=seed,
        )
        self.feedback_lp_id = feedback_lp_id
        self.sink_lp_id = sink_lp_id
        self.p_feedback = p_feedback
        self._route_rng = np.random.default_rng(seed + 1000)

    def _forward(self, now: float, req: RequestSpec) -> None:
        """Loop back to IODeviceLP with probability p_feedback, else exit to SinkLP."""
        req.metadata["hops"] = req.metadata.get("hops", 0) + 1
        req.metadata["stage_arrival_time"] = now
        if self._route_rng.random() < self.p_feedback:
            target = self.feedback_lp_id
            ev_type = RuntimeEventType.REQUEST_ARRIVAL
        else:
            target = self.sink_lp_id
            ev_type = RuntimeEventType.STAGE_EXIT

        self.send_event(
            Event(
                timestamp=now,
                sender_id=self.lp_id,
                receiver_id=target,
                event_type=ev_type,
                payload=req,
            )
        )


class NetworkSinkLP(BkSysLogicalProcess):
    """Collects completed jobs leaving the queuing network and computes sojourn metrics."""

    def __init__(self, lp_id: int, warmup_time: float) -> None:
        super().__init__(lp_id, BkSysLogicalProcessState())
        self.warmup_time = warmup_time
        self.total_completed: int = 0
        self.sojourn_times_ms: List[float] = []
        self.hops: List[int] = []

    def initialize(self) -> None:
        pass

    def handle_event(self, event: Event) -> None:
        """Record total completion and steady-state end-to-end sojourn samples."""
        now = event.timestamp
        self.local_virt_time = now
        req: RequestSpec = event.payload
        self.total_completed += 1

        origin_t = float(req.metadata.get("origin_arrival_time", req.arrival_time))
        if origin_t >= self.warmup_time:
            self.sojourn_times_ms.append((now - origin_t) * 1000.0)
            self.hops.append(int(req.metadata.get("hops", 1)))


def _build_cpu_config(
    runtime_name: str,
    sim_time: float,
    warmup_time: float,
    config_overrides: Optional[Dict[str, Any]],
) -> RuntimeConfig:
    """Create RuntimeConfig for the CPU stage LP."""
    key = runtime_name.strip().lower().replace("-", "_").replace(" ", "_")
    factory = _CONFIG_FACTORIES.get(key)
    if factory is None:
        raise ValueError(f"Unknown runtime '{runtime_name}'")
    overrides: Dict[str, Any] = {"end_time": sim_time, "warmup_time": warmup_time}
    if config_overrides:
        overrides.update(config_overrides)
    return factory(**overrides)


def run_queuing_network_scenario(
    runtime_name: str,
    arrival_rate: float = 120.0,
    sim_time: float = 20.0,
    warmup_time: float = 4.0,
    seed: int = 42,
    config_overrides: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run Figure 1 Multi-Stage Queuing Network with the chosen async runtime at CPU stage.

    Returns:
        Dictionary of end-to-end sojourn percentiles, throughput, stage utilizations,
        flow conservation verification, and full CPU stage statistics.
    """
    cpu_cfg = _build_cpu_config(runtime_name, sim_time, warmup_time, config_overrides)

    source_lp = NetworkSourceLP(
        lp_id=1, target_lp_id=2, arrival_rate=arrival_rate, sim_time=sim_time, seed=seed
    )
    io_device_lp = MM1StageLP(
        lp_id=2,
        service_rate=500.0,
        next_lp_id=3,
        sim_time=sim_time,
        warmup_time=warmup_time,
        seed=seed + 1,
        outbound_event_type=RuntimeEventType.REQUEST_ARRIVAL,
        sample_cpu_demands=True,
        cpu_before_ms=2.5,
        io_wait_ms=5.0,
        cpu_after_ms=1.0,
        blocking_prob=0.10,
        pinning_prob=0.10,
    )
    # Figure 1 Jackson feedback loop probabilities:
    # p_feedback_total = 0.25 (Printer) + 0.75 * 0.30 (Disk->I/O) = 0.475,
    # yielding V_IO = V_CPU = 1 / (1 - 0.475) = 1.9048 CPU visits/job and
    # 2 * V_CPU = 3.8095 stage hops/job (2 hops per I/O->CPU->Printer/Disk cycle).
    cpu_lp = create_runtime_lp(runtime_name, lp_id=3, config=cpu_cfg, next_lp_id=4)
    router_lp = ProbabilisticRouterLP(
        lp_id=4,
        branches=[
            (0.25, 5, RuntimeEventType.REQUEST_ARRIVAL),
            (0.75, 6, RuntimeEventType.REQUEST_ARRIVAL),
        ],
        seed=seed + 2,
    )
    printer_lp = MM1StageLP(
        lp_id=5,
        service_rate=200.0,
        next_lp_id=2,
        sim_time=sim_time,
        warmup_time=warmup_time,
        seed=seed + 3,
        outbound_event_type=RuntimeEventType.REQUEST_ARRIVAL,
    )
    disk_lp = DiskFeedbackLP(
        lp_id=6,
        service_rate=400.0,
        feedback_lp_id=2,
        sink_lp_id=7,
        p_feedback=0.30,
        sim_time=sim_time,
        warmup_time=warmup_time,
        seed=seed + 4,
    )
    sink_lp = NetworkSinkLP(lp_id=7, warmup_time=warmup_time)

    sim = Simulation(
        SimulationOptions(
            end_time=sim_time,
            dispatcher="sequential",
            bucket_width=0.01,
        )
    )
    sim.lps = {
        1: source_lp,
        2: io_device_lp,
        3: cpu_lp,
        4: router_lp,
        5: printer_lp,
        6: disk_lp,
        7: sink_lp,
    }
    sim.run()

    # Exact flow conservation invariant across [0, sim_time]: every zero-delay stage
    # transition occurs instantaneously, so no job sits "on the wire" at sim_time.
    generated = source_lp.generated
    completed = sink_lp.total_completed
    dropped = cpu_lp.metrics.total_dropped
    in_flight = (
        io_device_lp.in_system
        + cpu_lp._in_system
        + printer_lp.in_system
        + disk_lp.in_system
    )
    flow_conserved = generated == (completed + dropped + in_flight)

    window = max(0.0, sim_time - warmup_time)
    window_completed = len(sink_lp.sojourn_times_ms)
    throughput_rps = (window_completed / window) if window > 0.0 else 0.0

    if sink_lp.sojourn_times_ms:
        arr = np.asarray(sink_lp.sojourn_times_ms, dtype=np.float64)
        sojourn_mean = float(np.mean(arr))
        p50, p95, p99 = (float(x) for x in np.percentile(arr, [50.0, 95.0, 99.0]))
        mean_hops = float(np.mean(sink_lp.hops))
    else:
        sojourn_mean = p50 = p95 = p99 = mean_hops = 0.0

    cpu_stats = cpu_lp.get_statistics()
    return {
        "runtime": cpu_cfg.name,
        "seed": seed,
        "arrival_rate": arrival_rate,
        "generated": generated,
        "completed": completed,
        "dropped": dropped,
        "in_flight": in_flight,
        "flow_conserved": flow_conserved,
        "throughput_rps": throughput_rps,
        "sojourn_mean_ms": sojourn_mean,
        "sojourn_p50_ms": p50,
        "sojourn_p95_ms": p95,
        "sojourn_p99_ms": p99,
        "mean_hops": mean_hops,
        "io_device_util": io_device_lp.metrics.summary()["utilization"],
        "printer_util": printer_lp.metrics.summary()["utilization"],
        "disk_util": disk_lp.metrics.summary()["utilization"],
        "cpu_util": cpu_stats["utilization"],
        "cpu_stats": cpu_stats,
    }


def _print_network_comparison() -> None:
    """Compare Node.js, Bun, and Java Loom in the Figure 1 multi-stage queuing network."""
    header = (
        f"{'Runtime':<10} | {'Gen':>5} | {'Comp':>5} | {'Drop':>4} | {'InFlt':>5} | "
        f"{'Consv':<5} | {'Tput':>6} | {'Mean(ms)':>8} | {'p95(ms)':>8} | "
        f"{'p99(ms)':>8} | {'CPU_u':>5} | {'IO_u':>5} | {'Prn_u':>5} | {'Dsk_u':>5}"
    )
    print("\n=== Scenario 5: Figure 1 Multi-Stage Queuing Network (lambda=120 rps) ===")
    print(header)
    print("-" * len(header))

    for rt_name in ("nodejs", "bun", "java_loom"):
        res = run_queuing_network_scenario(rt_name)
        print(
            f"{res['runtime']:<10} | {res['generated']:>5d} | {res['completed']:>5d} | "
            f"{res['dropped']:>4d} | {res['in_flight']:>5d} | "
            f"{str(res['flow_conserved']):<5} | {res['throughput_rps']:>6.1f} | "
            f"{res['sojourn_mean_ms']:>8.2f} | {res['sojourn_p95_ms']:>8.2f} | "
            f"{res['sojourn_p99_ms']:>8.2f} | {res['cpu_util']:>5.3f} | "
            f"{res['io_device_util']:>5.3f} | {res['printer_util']:>5.3f} | "
            f"{res['disk_util']:>5.3f}"
        )


if __name__ == "__main__":
    _print_network_comparison()
