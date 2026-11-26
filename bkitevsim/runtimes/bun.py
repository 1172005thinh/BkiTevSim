# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""
Discrete-Event Simulation model for the Bun runtime architecture.

Models Bun's multi-kernel-thread worker pool (Zig runtime + JavaScriptCore)
scheduled over physical CPU cores with low-overhead native async I/O
(io_uring/epoll/kqueue), blocking syscall worker retention, core-oversubscription
context-switch penalties, and per-thread OS stack memory accounting.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, Optional, Tuple

from bkitevsim.core.event import Event
from bkitevsim.runtimes.base import AsyncRuntimeLP, RuntimeEventType
from bkitevsim.runtimes.models import RequestSpec, RuntimeConfig


@dataclass
class _InFlightRequest:
    """Per-request timing accumulator across multi-phase execution."""

    req: RequestSpec
    arrival_time: float
    first_service_start: Optional[float] = None
    total_queue_wait: float = 0.0
    total_service_time: float = 0.0


class BunRuntimeLP(AsyncRuntimeLP):
    """Bun DES Logical Process: multi-kernel-thread pool + Zig/JSC native async I/O.

    Architectural mechanics modeled:
      - ``num_workers = max(1, config.num_kernel_threads)`` kernel worker threads
        executing on ``num_cores = max(1, config.num_cores)`` physical CPU cores.
      - Fast Zig/JSC task dispatch (``config.dispatch_overhead_s``) and faster
        CPU execution scaling (``config.cpu_speed_factor``, default ``0.82``).
      - Non-blocking native async I/O immediately releases the kernel worker
        thread to serve queued tasks, whereas blocking syscalls retain the
        kernel worker thread for ``io_wait + ctx_switch_overhead_s``.
      - OS kernel context-switch penalty when active CPU-running threads exceed
        ``num_cores``.
      - Kernel-thread OS stack + in-flight task memory accounting.
      - Exact reduction to ``M/M/c`` when overheads, ``io_wait``, and
        ``cpu_after_io`` are zero, ``is_blocking_syscall`` is False, and
        ``cpu_speed_factor == 1.0``.
    """

    def __init__(
        self,
        lp_id: int,
        config: RuntimeConfig,
        next_lp_id: Optional[int] = None,
        num_servers: Optional[int] = None,
    ) -> None:
        effective_servers = (
            max(1, config.num_cores) if num_servers is None else max(1, num_servers)
        )
        super().__init__(
            lp_id=lp_id,
            config=config,
            next_lp_id=next_lp_id,
            num_servers=effective_servers,
        )
        self.num_workers: int = max(1, config.num_kernel_threads)
        self.num_cores: int = max(1, config.num_cores)
        self._busy_workers: int = 0
        self._cpu_busy_workers: int = 0
        self._in_system: int = 0
        self._ready_queue: Deque[Tuple[RequestSpec, str, float]] = deque()
        self._active_requests: Dict[int, _InFlightRequest] = {}

    def initialize(self) -> None:
        """Record initial resident and baseline main-thread stack memory at t=0."""
        self._update_metrics_state(0.0)

    def handle_event(self, event: Event) -> None:
        """Process incoming runtime lifecycle events in strict timestamp order."""
        now = event.timestamp
        if now < self.local_virt_time:
            raise ValueError(
                f"Causality violation in BunRuntimeLP {self.lp_id}: "
                f"event.timestamp={now} < local_virt_time={self.local_virt_time}"
            )
        self.local_virt_time = now

        etype = event.event_type
        if etype == RuntimeEventType.REQUEST_ARRIVAL:
            self._on_request_arrival(now, event.payload)
        elif etype == RuntimeEventType.CPU_PRE_COMPLETE:
            self._on_cpu_pre_complete(now, event.payload)
        elif etype == RuntimeEventType.IO_COMPLETE:
            self._on_io_complete(now, event.payload)
        elif etype == RuntimeEventType.BLOCKING_IO_COMPLETE:
            self._on_blocking_io_complete(now, event.payload)
        elif etype == RuntimeEventType.CPU_POST_COMPLETE:
            self._on_cpu_post_complete(now, event.payload)
        else:
            return

        self._update_metrics_state(now)

    def _on_request_arrival(self, now: float, req: RequestSpec) -> None:
        """Apply admission control, enqueue pre-I/O CPU task, and dispatch."""
        if not self._check_admission(now, self._in_system):
            return

        self._in_system += 1
        self._active_requests[req.request_id] = _InFlightRequest(
            req=req,
            arrival_time=now,
        )
        self._ready_queue.append((req, "pre", now))
        self._try_dispatch(now)

    def _try_dispatch(self, now: float) -> None:
        """Assign queued tasks to idle kernel worker threads in FIFO order."""
        while self._busy_workers < self.num_workers and self._ready_queue:
            req, phase, ready_at = self._ready_queue.popleft()
            self._busy_workers += 1
            self._cpu_busy_workers += 1

            ctx_cost = 0.0
            # Trigger OS preemption overhead only when runnable workers exceed physical cores
            if self._cpu_busy_workers > self.num_cores:
                ctx_cost = self.config.ctx_switch_overhead_s
                self.metrics.record_context_switch(now)

            dispatch_cost = self.config.dispatch_overhead_s
            base_cpu = req.cpu_before_io if phase == "pre" else req.cpu_after_io
            cpu_dur = base_cpu * self.config.cpu_speed_factor + dispatch_cost + ctx_cost

            state = self._active_requests[req.request_id]
            state.total_queue_wait += now - ready_at
            state.total_service_time += cpu_dur
            if phase == "pre" and state.first_service_start is None:
                state.first_service_start = now

            next_event = (
                RuntimeEventType.CPU_PRE_COMPLETE
                if phase == "pre"
                else RuntimeEventType.CPU_POST_COMPLETE
            )
            self._schedule_self(now + cpu_dur, next_event, req)

    def _on_cpu_pre_complete(self, now: float, req: RequestSpec) -> None:
        """Transition from pre-I/O CPU phase to async/blocking I/O, post-CPU, or exit."""
        state = self._active_requests[req.request_id]

        if req.io_wait > 0.0 or req.is_blocking_syscall:
            if req.is_blocking_syscall:
                # Blocking syscall yields the CPU core (_cpu_busy_workers) while sleeping,
                # but retains the kernel worker thread (_busy_workers) until completion.
                self._cpu_busy_workers -= 1
                io_dur = req.io_wait + self.config.ctx_switch_overhead_s
                self.metrics.record_context_switch(now)
                state.total_service_time += io_dur
                self._schedule_self(
                    now + io_dur,
                    RuntimeEventType.BLOCKING_IO_COMPLETE,
                    req,
                )
            else:
                # Non-blocking native async I/O (io_uring/epoll/kqueue) releases both
                # the CPU core and kernel worker immediately so queued tasks can run.
                self._busy_workers -= 1
                self._cpu_busy_workers -= 1
                state.total_service_time += req.io_wait
                self._schedule_self(
                    now + req.io_wait,
                    RuntimeEventType.IO_COMPLETE,
                    req,
                )
                self._try_dispatch(now)
            return

        self._busy_workers -= 1
        self._cpu_busy_workers -= 1
        if req.cpu_after_io > 0.0:
            self._ready_queue.append((req, "post", now))
        else:
            self._complete_request(now, req)
        self._try_dispatch(now)

    def _on_io_complete(self, now: float, req: RequestSpec) -> None:
        """Resume post-I/O continuation on ready queue or complete immediately."""
        if req.cpu_after_io > 0.0 or self.config.dispatch_overhead_s > 0.0:
            self._ready_queue.append((req, "post", now))
            self._try_dispatch(now)
        else:
            self._complete_request(now, req)

    def _on_blocking_io_complete(self, now: float, req: RequestSpec) -> None:
        """Resume retained kernel worker after blocking syscall completes."""
        self._cpu_busy_workers += 1
        self.metrics.record_context_switch(now)

        if req.cpu_after_io > 0.0 or self.config.dispatch_overhead_s > 0.0:
            cpu_dur = (
                req.cpu_after_io * self.config.cpu_speed_factor
                + self.config.dispatch_overhead_s
            )
            state = self._active_requests[req.request_id]
            state.total_service_time += cpu_dur
            self._schedule_self(
                now + cpu_dur,
                RuntimeEventType.CPU_POST_COMPLETE,
                req,
            )
        else:
            self._busy_workers -= 1
            self._cpu_busy_workers -= 1
            self._complete_request(now, req)
            self._try_dispatch(now)

    def _on_cpu_post_complete(self, now: float, req: RequestSpec) -> None:
        """Release worker thread after post-I/O CPU phase and emit completion."""
        self._busy_workers -= 1
        self._cpu_busy_workers -= 1
        self._complete_request(now, req)
        self._try_dispatch(now)

    def _schedule_self(self, timestamp: float, event_type: str, req: RequestSpec) -> None:
        """Schedule a strictly causal self-directed event."""
        if timestamp < self.local_virt_time:
            raise ValueError(
                f"Cannot schedule event in the past: {timestamp} < {self.local_virt_time}"
            )
        self.send_event(
            Event(
                timestamp=timestamp,
                sender_id=self.lp_id,
                receiver_id=self.lp_id,
                event_type=event_type,
                payload=req,
            )
        )

    def _complete_request(self, now: float, req: RequestSpec) -> None:
        """Finalize request telemetry, decrement occupancy, and forward STAGE_EXIT."""
        state = self._active_requests.pop(req.request_id)
        self._in_system -= 1
        start_service = (
            state.first_service_start if state.first_service_start is not None else now
        )
        self.metrics.record_completion(
            arrival_time=state.arrival_time,
            start_service_time=start_service,
            completion_time=now,
            queue_wait=state.total_queue_wait,
            service_time=state.total_service_time,
            event_loop_lag=0.0,
        )
        self._emit_completion(now, req)

    def _current_memory_mb(self) -> float:
        """Compute resident memory: base + active kernel-thread stacks + task state."""
        allocated_threads = max(1, min(self.num_workers, self._busy_workers))
        dynamic_kb = (
            allocated_threads * self.config.per_thread_stack_kb
            + self._in_system * self.config.per_task_memory_kb
        )
        return self.config.base_memory_mb + dynamic_kb / 1024.0

    def _update_metrics_state(self, now: float) -> None:
        """Flush time-weighted state integrals to MetricsCollector."""
        # Track CPU-executing workers (_cpu_busy_workers) rather than sleeping blocked
        # kernel threads (_busy_workers) so utilization reflects physical core busyness.
        self.metrics.update_state(
            now=now,
            queue_len=len(self._ready_queue),
            in_system=self._in_system,
            busy_servers=min(self.num_servers, self._cpu_busy_workers),
            memory_mb=self._current_memory_mb(),
        )


__all__ = ["BunRuntimeLP"]
