# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""Unified Server Logical Process implementing EL, KT, and VT concurrency models."""
from __future__ import annotations

from collections import deque
from typing import Any, Deque, Dict, Tuple

from bkitevsim.core.event import Event
from bkitevsim.core.logical_process import BkSysLogicalProcess, BkSysLogicalProcessState

from .config import ModelEventType, Request, SimulationConfig
from .metrics import Phase2MetricsCollector


class ServerLP(BkSysLogicalProcess):
    """Unified 3-mechanism ServerLP (EL, KT, VT) with FIFO core/thread queues."""

    def __init__(
        self,
        lp_id: int,
        config: SimulationConfig,
        metrics: Phase2MetricsCollector,
        client_lp_id: int = 1,
        io_lp_id: int = 3,
    ) -> None:
        super().__init__(lp_id, BkSysLogicalProcessState())
        self.config = config
        self.mechanism = config.mechanism
        self.c = config.effective_c
        self.T = config.T
        self.K = config.K
        self.metrics = metrics
        self.client_lp_id = client_lp_id
        self.io_lp_id = io_lp_id

        self.n: int = 0
        self.b: int = 0
        self.u: int = 0
        self.n_io: int = 0
        self.core_queue: Deque[Tuple[Request, int]] = deque()
        self.thread_queue: Deque[Request] = deque()

    def initialize(self) -> None:
        """Record initial empty server state at t = 0."""
        self.metrics.update_state(0.0, 0, 0, 0, 0, 0)

    def handle_event(self, event: Event) -> None:
        """Dispatch REQUEST, CPU_DONE, and IO_DONE events."""
        now = event.timestamp
        self.local_virt_time = now
        et = event.event_type

        if et == ModelEventType.REQUEST:
            self._on_request(now, event.payload)
        elif et == ModelEventType.CPU_DONE:
            req, phase = event.payload
            self._on_cpu_done(now, req, phase)
        elif et == ModelEventType.IO_DONE:
            self._on_io_done(now, event.payload)
        else:
            return

        self._sync_metrics(now)
        if self.config.check_invariants:
            self._assert_invariants()

    def _on_request(self, now: float, req: Request) -> None:
        if self.n == self.K:
            self.send_event(
                Event(
                    timestamp=now,
                    sender_id=self.lp_id,
                    receiver_id=self.client_lp_id,
                    event_type=ModelEventType.REJECT,
                    payload=req,
                )
            )
            return

        self.n += 1
        if self.mechanism == "KT":
            if self.u == self.T:
                req.thread_enqueue_time = now
                self.thread_queue.append(req)
                return
            self.u += 1

        self._run(now, req, phase=1)

    def _run(self, now: float, req: Request, phase: int) -> None:
        if self.b < self.c:
            self.b += 1
            dur = req.s1 if phase == 1 else req.s2
            self.send_event(
                Event(
                    timestamp=now + dur,
                    sender_id=self.lp_id,
                    receiver_id=self.lp_id,
                    event_type=ModelEventType.CPU_DONE,
                    payload=(req, phase),
                )
            )
        else:
            req.core_enqueue_time = now
            self.core_queue.append((req, phase))

    def _on_cpu_done(self, now: float, req: Request, phase: int) -> None:
        self.b -= 1
        if self.core_queue:
            next_req, next_phase = self.core_queue.popleft()
            next_req.w_core += now - next_req.core_enqueue_time
            self._run(now, next_req, next_phase)

        if phase == 1 and (req.d > 0.0 or req.s2 > 0.0):
            self.n_io += 1
            self.send_event(
                Event(
                    timestamp=now,
                    sender_id=self.lp_id,
                    receiver_id=self.io_lp_id,
                    event_type=ModelEventType.IO_REQ,
                    payload=req,
                )
            )
        else:
            self._finish_request(now, req)

    def _on_io_done(self, now: float, req: Request) -> None:
        self.n_io -= 1
        if req.s2 > 0.0:
            self._run(now, req, phase=2)
        else:
            self._finish_request(now, req)

    def _finish_request(self, now: float, req: Request) -> None:
        self.send_event(
            Event(
                timestamp=now,
                sender_id=self.lp_id,
                receiver_id=self.client_lp_id,
                event_type=ModelEventType.RESPONSE,
                payload=req,
            )
        )
        self.n -= 1
        if self.mechanism == "KT":
            self.u -= 1
            if self.thread_queue:
                treq = self.thread_queue.popleft()
                treq.w_thread += now - treq.thread_enqueue_time
                self.u += 1
                self._run(now, treq, phase=1)

    def _sync_metrics(self, now: float) -> None:
        self.metrics.update_state(
            now,
            self.n,
            self.b,
            len(self.core_queue),
            len(self.thread_queue),
            self.n_io,
        )

    def _assert_invariants(self) -> None:
        nq_core = len(self.core_queue)
        nq_thread = len(self.thread_queue)
        if not (0 <= self.n <= self.K):
            raise AssertionError(f"n={self.n} out of [0, {self.K}]")
        if not (0 <= self.b <= self.c):
            raise AssertionError(f"b={self.b} out of [0, {self.c}]")
        if self.mechanism == "KT":
            if not (0 <= self.u <= self.T):
                raise AssertionError(f"u={self.u} out of [0, {self.T}]")
            if self.u != self.b + nq_core + self.n_io:
                raise AssertionError(
                    f"KT thread invariant violated: u={self.u} != "
                    f"b({self.b}) + core_q({nq_core}) + n_io({self.n_io})"
                )
        elif nq_thread != 0:
            raise AssertionError(f"Non-KT mechanism {self.mechanism} has thread_queue={nq_thread}")

        expected_n = self.b + nq_core + nq_thread + self.n_io
        if self.n != expected_n:
            raise AssertionError(
                f"State conservation violated: n={self.n} != {expected_n}"
            )

    def get_statistics(self) -> Dict[str, Any]:
        """Return instantaneous server occupancy and LVT."""
        return {
            "lp_id": self.lp_id,
            "mechanism": self.mechanism,
            "n": self.n,
            "b": self.b,
            "u": self.u,
            "n_io": self.n_io,
            "core_queue": len(self.core_queue),
            "thread_queue": len(self.thread_queue),
            "local_virt_time": self.local_virt_time,
        }
