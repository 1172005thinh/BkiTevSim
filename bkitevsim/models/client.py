# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""Client Logical Process generating CRN workload streams and recording responses."""
from __future__ import annotations

from typing import Any, Dict, List

import numpy as np

from bkitevsim.core.event import Event
from bkitevsim.core.logical_process import BkSysLogicalProcess, BkSysLogicalProcessState

from .config import ModelEventType, Request, SimulationConfig
from .metrics import Phase2MetricsCollector


class ClientLP(BkSysLogicalProcess):
    """Generates REQUEST workloads (Poisson, trace, or closed-loop) via 4 CRN streams."""

    def __init__(
        self,
        lp_id: int,
        config: SimulationConfig,
        metrics: Phase2MetricsCollector,
        server_lp_id: int = 2,
    ) -> None:
        super().__init__(lp_id, BkSysLogicalProcessState())
        self.config = config
        self.metrics = metrics
        self.server_lp_id = server_lp_id

        # 4 independent CRN streams (G8): arrivals, s1, d, s2
        ss = np.random.SeedSequence(config.seed)
        self._rng_arr, self._rng_s1, self._rng_d, self._rng_s2 = [
            np.random.default_rng(child) for child in ss.spawn(4)
        ]

        self._next_request_id: int = 1
        self.traces: List[Dict[str, Any]] = []

    def _sample_interarrival(self) -> float:
        return float(self._rng_arr.exponential(1.0 / self.config.arrival_rate))

    def _sample_s1(self) -> float:
        mean = self.config.mean_s1
        if mean <= 0.0:
            return 0.0
        if self.config.service_dist == "deterministic":
            return mean
        return float(self._rng_s1.exponential(mean))

    def _sample_d(self) -> float:
        mean = self.config.mean_d
        if mean <= 0.0:
            return 0.0
        if self.config.io_dist == "deterministic":
            return mean
        return float(self._rng_d.exponential(mean))

    def _sample_s2(self) -> float:
        mean = self.config.mean_s2
        if mean <= 0.0:
            return 0.0
        if self.config.service_dist == "deterministic":
            return mean
        return float(self._rng_s2.exponential(mean))

    def _emit_request(self, now: float, s1: float, d: float, s2: float) -> None:
        req_id = self._next_request_id
        self._next_request_id += 1
        req = Request(request_id=req_id, send_time=now, s1=s1, d=d, s2=s2)
        self.metrics.record_arrival(now)
        self.send_event(
            Event(
                timestamp=now,
                sender_id=self.lp_id,
                receiver_id=self.server_lp_id,
                event_type=ModelEventType.REQUEST,
                payload=req,
            )
        )

    def _schedule_next_arrival(self, target_t: float) -> None:
        if target_t < self.config.end_time:
            self.send_event(
                Event(
                    timestamp=target_t,
                    sender_id=self.lp_id,
                    receiver_id=self.lp_id,
                    event_type=ModelEventType.GENERATE_ARRIVAL,
                )
            )

    def initialize(self) -> None:
        """Schedule initial arrivals according to configured client_mode."""
        mode = self.config.client_mode
        if mode == "poisson":
            self._schedule_next_arrival(self._sample_interarrival())
        elif mode == "trace":
            for arrival_ms, s1_ms, d_ms, s2_ms in (self.config.trace_requests or []):
                if arrival_ms <= self.config.end_time:
                    self._emit_request(float(arrival_ms), float(s1_ms), float(d_ms), float(s2_ms))
        elif mode == "closed_loop":
            for _ in range(self.config.closed_n):
                self._emit_request(0.0, self._sample_s1(), self._sample_d(), self._sample_s2())

    def handle_event(self, event: Event) -> None:
        """Handle GENERATE_ARRIVAL, RESPONSE, or REJECT events."""
        now = event.timestamp
        self.local_virt_time = now
        et = event.event_type

        if et == ModelEventType.GENERATE_ARRIVAL:
            self._emit_request(now, self._sample_s1(), self._sample_d(), self._sample_s2())
            if self.config.client_mode == "poisson":
                self._schedule_next_arrival(now + self._sample_interarrival())
        elif et == ModelEventType.RESPONSE:
            req: Request = event.payload
            self.metrics.record_completion(now, req)
            if self.config.record_traces:
                self.traces.append(
                    {
                        "request_id": req.request_id,
                        "send_time": req.send_time,
                        "finish_time": now,
                        "response_time": now - req.send_time,
                        "w_core": req.w_core,
                        "w_thread": req.w_thread,
                        "rejected": False,
                    }
                )
            if self.config.client_mode == "closed_loop":
                self._schedule_closed_followup(now)
        elif et == ModelEventType.REJECT:
            req = event.payload
            self.metrics.record_rejection(now)
            if self.config.record_traces:
                self.traces.append(
                    {
                        "request_id": req.request_id,
                        "send_time": req.send_time,
                        "finish_time": now,
                        "response_time": 0.0,
                        "w_core": 0.0,
                        "w_thread": 0.0,
                        "rejected": True,
                    }
                )
            if self.config.client_mode == "closed_loop":
                self._schedule_closed_followup(now)

    def _schedule_closed_followup(self, now: float) -> None:
        think_mean = self.config.closed_z
        if think_mean <= 0.0:
            if now < self.config.end_time:
                self._emit_request(now, self._sample_s1(), self._sample_d(), self._sample_s2())
            return
        think = (
            think_mean
            if self.config.service_dist == "deterministic"
            else float(self._rng_arr.exponential(think_mean))
        )
        self._schedule_next_arrival(now + think)

    def get_statistics(self) -> Dict[str, Any]:
        """Return client send/completion counts."""
        return {
            "lp_id": self.lp_id,
            "total_sent": self.metrics.total_sent,
            "total_completed": self.metrics.total_completed,
            "total_rejected": self.metrics.total_rejected,
            "local_virt_time": self.local_virt_time,
        }
