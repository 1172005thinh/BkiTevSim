# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""Configuration dataclasses and event constants for the 3-LP, 6-event DES model."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple


class ModelEventType:
    """Event type constants for the 3-LP, 6-event (+ internal arrival) DES model."""

    GENERATE_ARRIVAL = "GENERATE_ARRIVAL"
    REQUEST = "REQUEST"
    REJECT = "REJECT"
    CPU_DONE = "CPU_DONE"
    IO_REQ = "IO_REQ"
    IO_DONE = "IO_DONE"
    RESPONSE = "RESPONSE"


@dataclass(slots=True)
class Request:
    """In-flight request carried across ClientLP, ServerLP, and IOLP events."""

    request_id: int
    send_time: float
    s1: float
    d: float
    s2: float
    w_thread: float = 0.0
    w_core: float = 0.0
    thread_enqueue_time: float = 0.0
    core_enqueue_time: float = 0.0
    response_time: float = 0.0


@dataclass
class SimulationConfig:
    """Configuration for a single 3-LP DES replication (native units: ms and req/ms)."""

    mechanism: str = "KT"
    c: int = 4
    T: int = 200
    K: int = 1000
    mean_s1: float = 5.0
    mean_s2: float = 5.0
    mean_d: float = 10.0
    arrival_rate: float = 0.05
    end_time: float = 800_000.0
    warmup_time: float = 80_000.0
    seed: int = 1000
    service_dist: str = "exponential"
    io_dist: str = "exponential"
    client_mode: str = "poisson"
    closed_n: int = 100
    closed_z: float = 0.0
    trace_requests: Optional[List[Tuple[float, float, float, float]]] = None
    dispatcher: str = "sequential"
    bucket_width: Optional[float] = None
    check_invariants: bool = False
    record_traces: bool = False

    def __post_init__(self) -> None:
        self.mechanism = self.mechanism.upper()
        if self.mechanism not in {"EL", "KT", "VT"}:
            raise ValueError(f"Unsupported mechanism: {self.mechanism!r}")
        if self.c < 1:
            raise ValueError("c must be >= 1")
        if self.T < 1:
            raise ValueError("T must be >= 1")
        if self.K < 1:
            raise ValueError("K must be >= 1")
        if self.mean_s1 < 0.0 or self.mean_s2 < 0.0 or self.mean_d < 0.0:
            raise ValueError("mean service and I/O times must be non-negative")
        if self.service_dist not in {"exponential", "deterministic"}:
            raise ValueError(f"Unsupported service_dist: {self.service_dist!r}")
        if self.io_dist not in {"exponential", "deterministic"}:
            raise ValueError(f"Unsupported io_dist: {self.io_dist!r}")
        if self.client_mode not in {"poisson", "trace", "closed_loop"}:
            raise ValueError(f"Unsupported client_mode: {self.client_mode!r}")
        if self.client_mode == "poisson" and self.arrival_rate <= 0.0:
            raise ValueError("arrival_rate must be > 0 for poisson mode")
        if self.arrival_rate < 0.0:
            raise ValueError("arrival_rate must be non-negative")
        if self.closed_n < 1:
            raise ValueError("closed_n must be >= 1")
        if self.closed_z < 0.0:
            raise ValueError("closed_z must be non-negative")
        if self.warmup_time < 0.0 or self.warmup_time >= self.end_time:
            raise ValueError("Must satisfy 0.0 <= warmup_time < end_time")
        if self.dispatcher not in {"sequential", "distributed_sequential"}:
            raise ValueError(f"Unsupported dispatcher: {self.dispatcher!r}")
        if self.bucket_width is not None and self.bucket_width <= 0.0:
            raise ValueError("bucket_width must be > 0 when specified")

    @property
    def effective_c(self) -> int:
        """Return active CPU core count (EL is single-core, KT/VT use configured c)."""
        return 1 if self.mechanism == "EL" else self.c

    @property
    def effective_bucket_width(self) -> float:
        """Return configured or arrival-scaled LadderQueue bucket width (ms)."""
        if self.bucket_width is not None:
            return self.bucket_width
        return max(0.5, min(10.0, 1.0 / max(self.arrival_rate, 1e-6)))
