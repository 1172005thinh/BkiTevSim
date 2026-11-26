# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""Steady-state and conservation metrics collector for the 3-LP DES model."""
from __future__ import annotations

from typing import Any, Dict, List

import numpy as np

from .config import Request


class Phase2MetricsCollector:
    """Collects primary and explanatory steady-state metrics over [warmup_time, end_time]."""

    def __init__(
        self,
        warmup_time: float,
        end_time: float,
        c: int,
        check_invariants: bool = False,
    ) -> None:
        if warmup_time < 0.0 or warmup_time >= end_time:
            raise ValueError("Must satisfy 0.0 <= warmup_time < end_time")
        if c < 1:
            raise ValueError("c must be >= 1")

        self.warmup_time = float(warmup_time)
        self.end_time = float(end_time)
        self.window = self.end_time - self.warmup_time
        self.c = int(c)
        self.check_invariants = check_invariants

        # Exact request-conservation counts from t = 0
        self.total_sent: int = 0
        self.total_completed: int = 0
        self.total_rejected: int = 0

        # Measurement-window counts over [warmup_time, end_time]
        self.arrivals_in_window: int = 0
        self.rejected_in_window: int = 0
        self.completed_in_window: int = 0

        # Completed-request accumulators inside [warmup_time, end_time]
        self.r_samples: List[float] = []
        self.sum_r: float = 0.0
        self.sum_w_core: float = 0.0
        self.sum_w_thread: float = 0.0
        self.max_identity_err: float = 0.0

        # Time-weighted state integration over [warmup_time, end_time]
        self._last_t: float = 0.0
        self._n: int = 0
        self._b: int = 0
        self._nq_core: int = 0
        self._nq_thread: int = 0
        self._nio: int = 0

        self.area_n: float = 0.0
        self.area_b: float = 0.0
        self.area_nq_core: float = 0.0
        self.area_nq_thread: float = 0.0
        self.area_nio: float = 0.0
        self._finalized: bool = False

    def record_arrival(self, now: float) -> None:
        """Record a REQUEST sent by ClientLP at timestamp now."""
        self.total_sent += 1
        if self.warmup_time <= now <= self.end_time:
            self.arrivals_in_window += 1

    def record_rejection(self, now: float) -> None:
        """Record a REJECT received by ClientLP at timestamp now."""
        self.total_rejected += 1
        if self.warmup_time <= now <= self.end_time:
            self.rejected_in_window += 1

    def record_completion(self, now: float, req: Request) -> None:
        """Record a RESPONSE received by ClientLP at completion timestamp now."""
        self.total_completed += 1
        r = now - req.send_time
        req.response_time = r

        if self.check_invariants:
            expected = req.w_thread + req.w_core + req.s1 + req.d + req.s2
            err = abs(r - expected)
            if err > self.max_identity_err:
                self.max_identity_err = err
            if err > 1e-9:
                raise AssertionError(
                    f"Request {req.request_id} identity violated: r={r}, "
                    f"sum={expected}, err={err}"
                )

        if self.warmup_time <= now <= self.end_time:
            self.completed_in_window += 1
            self.r_samples.append(r)
            self.sum_r += r
            self.sum_w_core += req.w_core
            self.sum_w_thread += req.w_thread

    def _integrate_until(self, now: float) -> None:
        if now < self._last_t:
            raise RuntimeError(f"Metrics timestamp went backward: {now} < {self._last_t}")
        if now > self._last_t:
            lo = self._last_t if self._last_t > self.warmup_time else self.warmup_time
            hi = now if now < self.end_time else self.end_time
            if hi > lo:
                dt = hi - lo
                self.area_n += self._n * dt
                self.area_b += self._b * dt
                self.area_nq_core += self._nq_core * dt
                self.area_nq_thread += self._nq_thread * dt
                self.area_nio += self._nio * dt
            self._last_t = now

    def update_state(
        self,
        now: float,
        n: int,
        b: int,
        n_q_core: int,
        n_q_thread: int,
        n_io: int,
    ) -> None:
        """Integrate the previous server state up to now, then store the new state."""
        self._integrate_until(now)
        self._n = n
        self._b = b
        self._nq_core = n_q_core
        self._nq_thread = n_q_thread
        self._nio = n_io

    def finalize(self, end_time: float) -> None:
        """Flush remaining time-weighted state area up to end_time."""
        if not self._finalized:
            target = min(float(end_time), self.end_time)
            if target > self._last_t:
                self._integrate_until(target)
            self._finalized = True

    def summary(self) -> Dict[str, Any]:
        """Compute primary and explanatory metrics over [warmup_time, end_time]."""
        window = self.window
        n_comp = self.completed_in_window

        x = n_comp / window
        e_r = self.sum_r / n_comp if n_comp > 0 else 0.0
        if n_comp > 0:
            arr = np.asarray(self.r_samples, dtype=np.float64)
            r_95 = float(np.percentile(arr, 95.0))
            r_99 = float(np.percentile(arr, 99.0))
        else:
            r_95 = 0.0
            r_99 = 0.0

        p_rej = (
            self.rejected_in_window / self.arrivals_in_window
            if self.arrivals_in_window > 0
            else 0.0
        )
        u = self.area_b / (self.c * window)
        e_n = self.area_n / window
        e_nq_core = self.area_nq_core / window
        e_nq_thread = self.area_nq_thread / window
        e_nio = self.area_nio / window
        e_w_core = self.sum_w_core / n_comp if n_comp > 0 else 0.0
        e_w_thread = self.sum_w_thread / n_comp if n_comp > 0 else 0.0
        littles_law_ratio = e_n / (x * e_r) if (x > 0.0 and e_r > 0.0) else 1.0

        return {
            "X": x,
            "E_r": e_r,
            "r_95": r_95,
            "r_99": r_99,
            "P_rej": p_rej,
            "U": u,
            "E_n": e_n,
            "E_nq_core": e_nq_core,
            "E_nq_thread": e_nq_thread,
            "E_nio": e_nio,
            "E_w_core": e_w_core,
            "E_w_thread": e_w_thread,
            "littles_law_ratio": littles_law_ratio,
            "total_sent": self.total_sent,
            "total_completed": self.total_completed,
            "total_rejected": self.total_rejected,
            "arrivals_in_window": self.arrivals_in_window,
            "completed_in_window": n_comp,
            "rejected_in_window": self.rejected_in_window,
            "max_identity_err": self.max_identity_err,
            "window_ms": window,
        }
