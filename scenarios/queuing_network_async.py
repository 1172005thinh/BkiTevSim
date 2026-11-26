# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""
Open Jackson Queuing Network matching Course Slide pe5 p. 4.

Topology (4 M/M/1 FCFS stations, external Poisson arrivals at I/O):
    Source -> I/O (E[S]=0.05 s) --(1.0)--> CPU (E[S]=0.04 s)
              CPU --(0.5)--> Printer (E[S]=0.03 s) --(1.0)--> CPU
              CPU --(0.5)--> Disk    (E[S]=0.06 s) --(0.6)--> CPU
                                                   --(0.4)--> Sink

Analytical steady state at lambda = 4.0 job/s:
    rho_io = 0.20, rho_cpu = 0.80, rho_printer = 0.30, rho_disk = 0.60,
    E[r] = 1.544643 s (~1.545 s).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Dict, List, Tuple

import numpy as np

from bkitevsim.core import (
    BkSysLogicalProcess,
    BkSysLogicalProcessState,
    Event,
    Simulation,
    SimulationOptions,
)

_EVENT_ARRIVAL = "JACKSON_GENERATE"
_EVENT_JOB = "JACKSON_JOB"
_EVENT_DONE = "JACKSON_SERVICE_DONE"


@dataclass(slots=True)
class NetworkJob:
    """Job traversing the 4-station Jackson network."""

    job_id: int
    arrival_time: float
    hops: int = 0


class JacksonSourceLP(BkSysLogicalProcess):
    """External Poisson arrival source feeding the I/O station."""

    def __init__(
        self,
        lp_id: int,
        target_lp_id: int,
        arrival_rate: float,
        sim_time: float,
        rng: np.random.Generator,
    ) -> None:
        super().__init__(lp_id, BkSysLogicalProcessState())
        self.target_lp_id = target_lp_id
        self.arrival_rate = float(arrival_rate)
        self.sim_time = float(sim_time)
        self._rng = rng
        self.generated: int = 0
        self._next_job_id: int = 1

    def _schedule_next(self, target_t: float) -> None:
        if target_t < self.sim_time:
            self.send_event(
                Event(
                    timestamp=target_t,
                    sender_id=self.lp_id,
                    receiver_id=self.lp_id,
                    event_type=_EVENT_ARRIVAL,
                )
            )

    def initialize(self) -> None:
        """Schedule first Poisson arrival."""
        first_t = float(self._rng.exponential(1.0 / self.arrival_rate))
        self._schedule_next(first_t)

    def handle_event(self, event: Event) -> None:
        """Emit a job to the I/O station and schedule the next Poisson arrival."""
        if event.event_type != _EVENT_ARRIVAL:
            return
        now = event.timestamp
        self.local_virt_time = now

        job = NetworkJob(job_id=self._next_job_id, arrival_time=now, hops=0)
        self._next_job_id += 1
        self.generated += 1

        self.send_event(
            Event(
                timestamp=now,
                sender_id=self.lp_id,
                receiver_id=self.target_lp_id,
                event_type=_EVENT_JOB,
                payload=job,
            )
        )
        next_t = now + float(self._rng.exponential(1.0 / self.arrival_rate))
        self._schedule_next(next_t)


class MM1StationLP(BkSysLogicalProcess):
    """Single-server M/M/1 FCFS station with probabilistic outbound routing."""

    def __init__(
        self,
        lp_id: int,
        name: str,
        mean_service_s: float,
        routes: List[Tuple[int, float]],
        sim_time: float,
        warmup_time: float,
        rng: np.random.Generator,
    ) -> None:
        super().__init__(lp_id, BkSysLogicalProcessState())
        self.name = name
        self.mean_service_s = float(mean_service_s)
        self.routes = routes
        self.sim_time = float(sim_time)
        self.warmup_time = float(warmup_time)
        self._rng = rng

        self._busy: bool = False
        self._queue: Deque[NetworkJob] = deque()
        self.in_system: int = 0

        self._last_t: float = 0.0
        self._busy_area: float = 0.0
        self._system_area: float = 0.0

    def initialize(self) -> None:
        """Initialize integration baseline at t = 0."""
        self._last_t = 0.0

    def _integrate_until(self, now: float) -> None:
        if now > self._last_t:
            lo = self._last_t if self._last_t > self.warmup_time else self.warmup_time
            hi = now if now < self.sim_time else self.sim_time
            if hi > lo:
                dt = hi - lo
                if self._busy:
                    self._busy_area += dt
                self._system_area += self.in_system * dt
            self._last_t = now

    def _start_service(self, now: float, job: NetworkJob) -> None:
        self._busy = True
        dur = float(self._rng.exponential(self.mean_service_s))
        self.send_event(
            Event(
                timestamp=now + dur,
                sender_id=self.lp_id,
                receiver_id=self.lp_id,
                event_type=_EVENT_DONE,
                payload=job,
            )
        )

    def _pick_next_lp(self) -> int:
        if len(self.routes) == 1:
            return self.routes[0][0]
        u = float(self._rng.random())
        cum = 0.0
        for dest_id, prob in self.routes[:-1]:
            cum += prob
            if u < cum:
                return dest_id
        return self.routes[-1][0]

    def handle_event(self, event: Event) -> None:
        """Process job arrival or service completion at this M/M/1 station."""
        now = event.timestamp
        self.local_virt_time = now
        self._integrate_until(now)

        if event.event_type == _EVENT_JOB:
            job: NetworkJob = event.payload
            self.in_system += 1
            if not self._busy:
                self._start_service(now, job)
            else:
                self._queue.append(job)
        elif event.event_type == _EVENT_DONE:
            job = event.payload
            self.in_system -= 1
            self._busy = False
            job.hops += 1
            dest_lp_id = self._pick_next_lp()
            self.send_event(
                Event(
                    timestamp=now,
                    sender_id=self.lp_id,
                    receiver_id=dest_lp_id,
                    event_type=_EVENT_JOB,
                    payload=job,
                )
            )
            if self._queue:
                self._start_service(now, self._queue.popleft())

    def finalize(self) -> None:
        """Flush remaining area up to sim_time."""
        self._integrate_until(self.sim_time)

    def utilization(self) -> float:
        """Return measured utilization over [warmup_time, sim_time]."""
        window = self.sim_time - self.warmup_time
        return self._busy_area / window if window > 0.0 else 0.0

    def mean_in_system(self) -> float:
        """Return time-averaged number of jobs at this station."""
        window = self.sim_time - self.warmup_time
        return self._system_area / window if window > 0.0 else 0.0


class JacksonSinkLP(BkSysLogicalProcess):
    """Collects completed jobs exiting Disk -> Sink."""

    def __init__(self, lp_id: int, warmup_time: float, sim_time: float) -> None:
        super().__init__(lp_id, BkSysLogicalProcessState())
        self.warmup_time = float(warmup_time)
        self.sim_time = float(sim_time)
        self.total_completed: int = 0
        self.completed_in_window: int = 0
        self.sum_response_s: float = 0.0
        self.sum_hops: int = 0

    def initialize(self) -> None:
        """SinkLP is purely reactive."""

    def handle_event(self, event: Event) -> None:
        """Record completed job sojourn time and hop count."""
        if event.event_type != _EVENT_JOB:
            return
        now = event.timestamp
        self.local_virt_time = now
        job: NetworkJob = event.payload
        self.total_completed += 1
        if self.warmup_time <= now <= self.sim_time:
            self.completed_in_window += 1
            self.sum_response_s += now - job.arrival_time
            self.sum_hops += job.hops


def theoretical_jackson_pe5(arrival_rate: float = 4.0) -> Dict[str, float]:
    """Return exact open-Jackson analytical values for slide pe5 p. 4."""
    lam_io = float(arrival_rate)
    # lambda_cpu = lam_io + 0.5*lambda_cpu + 0.6*(0.5*lambda_cpu) => 0.2*lambda_cpu = lam_io
    lam_cpu = lam_io / 0.2
    lam_printer = 0.5 * lam_cpu
    lam_disk = 0.5 * lam_cpu

    rho_io = lam_io * 0.05
    rho_cpu = lam_cpu * 0.04
    rho_printer = lam_printer * 0.03
    rho_disk = lam_disk * 0.06

    l_total = sum(r / (1.0 - r) for r in (rho_io, rho_cpu, rho_printer, rho_disk))
    mean_response_s = l_total / lam_io
    return {
        "theoretical_rho_io": rho_io,
        "theoretical_rho_cpu": rho_cpu,
        "theoretical_rho_printer": rho_printer,
        "theoretical_rho_disk": rho_disk,
        "theoretical_mean_in_system": l_total,
        "theoretical_mean_response_s": mean_response_s,
    }


def run_jackson_pe5(
    arrival_rate: float = 4.0,
    sim_time: float = 5000.0,
    warmup_time: float = 500.0,
    seed: int = 42,
) -> Dict[str, Any]:
    """Run the slide pe5 p. 4 open Jackson queuing network simulation."""
    if not (0.0 <= warmup_time < sim_time):
        raise ValueError("Must satisfy 0.0 <= warmup_time < sim_time")
    if arrival_rate <= 0.0:
        raise ValueError("arrival_rate must be > 0")

    ss = np.random.SeedSequence(seed)
    rngs = [np.random.default_rng(child) for child in ss.spawn(5)]

    source_id, io_id, cpu_id, printer_id, disk_id, sink_id = 1, 2, 3, 4, 5, 6

    source_lp = JacksonSourceLP(source_id, io_id, arrival_rate, sim_time, rngs[0])
    io_lp = MM1StationLP(
        io_id, "I/O", 0.05, [(cpu_id, 1.0)], sim_time, warmup_time, rngs[1]
    )
    cpu_lp = MM1StationLP(
        cpu_id,
        "CPU",
        0.04,
        [(printer_id, 0.5), (disk_id, 0.5)],
        sim_time,
        warmup_time,
        rngs[2],
    )
    printer_lp = MM1StationLP(
        printer_id, "Printer", 0.03, [(cpu_id, 1.0)], sim_time, warmup_time, rngs[3]
    )
    disk_lp = MM1StationLP(
        disk_id,
        "Disk",
        0.06,
        [(cpu_id, 0.6), (sink_id, 0.4)],
        sim_time,
        warmup_time,
        rngs[4],
    )
    sink_lp = JacksonSinkLP(sink_id, warmup_time, sim_time)

    options = SimulationOptions(
        end_time=sim_time,
        dispatcher="sequential",
        bucket_width=0.05,
    )
    sim = Simulation(options)
    for lp in (source_lp, io_lp, cpu_lp, printer_lp, disk_lp, sink_lp):
        sim.lps[lp.lp_id] = lp

    sim_stats = sim.run()

    window = sim_time - warmup_time
    n_comp = sink_lp.completed_in_window
    stations = (io_lp, cpu_lp, printer_lp, disk_lp)
    in_system_end = sum(st.in_system for st in stations)
    flow_conserved = source_lp.generated == (sink_lp.total_completed + in_system_end)

    l_io = io_lp.mean_in_system()
    l_cpu = cpu_lp.mean_in_system()
    l_printer = printer_lp.mean_in_system()
    l_disk = disk_lp.mean_in_system()
    theory = theoretical_jackson_pe5(arrival_rate)

    return {
        "arrival_rate": float(arrival_rate),
        "sim_time": float(sim_time),
        "warmup_time": float(warmup_time),
        "seed": int(seed),
        "rho_io": io_lp.utilization(),
        "rho_cpu": cpu_lp.utilization(),
        "rho_printer": printer_lp.utilization(),
        "rho_disk": disk_lp.utilization(),
        "L_io": l_io,
        "L_cpu": l_cpu,
        "L_printer": l_printer,
        "L_disk": l_disk,
        "mean_in_system": l_io + l_cpu + l_printer + l_disk,
        "mean_response_s": sink_lp.sum_response_s / n_comp if n_comp > 0 else 0.0,
        "throughput_rps": n_comp / window,
        "mean_hops": sink_lp.sum_hops / n_comp if n_comp > 0 else 0.0,
        "generated": source_lp.generated,
        "completed": sink_lp.total_completed,
        "completed_in_window": n_comp,
        "in_system_end": in_system_end,
        "flow_conserved": flow_conserved,
        "events_processed": int(sim_stats.get("events_processed", 0)),
        "wall_time": float(sim_stats.get("wall_time", 0.0)),
        **theory,
    }


if __name__ == "__main__":
    res = run_jackson_pe5()
    print(
        f"pe5 p.4 Jackson Network (lambda={res['arrival_rate']} job/s, "
        f"sim={res['sim_time']}s, warmup={res['warmup_time']}s):"
    )
    print(
        f"  rho_io={res['rho_io']:.4f} (th={res['theoretical_rho_io']:.4f}), "
        f"rho_cpu={res['rho_cpu']:.4f} (th={res['theoretical_rho_cpu']:.4f}), "
        f"rho_printer={res['rho_printer']:.4f} (th={res['theoretical_rho_printer']:.4f}), "
        f"rho_disk={res['rho_disk']:.4f} (th={res['theoretical_rho_disk']:.4f})"
    )
    print(
        f"  E[r]={res['mean_response_s']:.4f}s (th={res['theoretical_mean_response_s']:.4f}s), "
        f"X={res['throughput_rps']:.4f} job/s, flow_conserved={res['flow_conserved']}"
    )
