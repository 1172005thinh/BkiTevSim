# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""
Discrete-Event Simulation model of the Node.js asynchronous runtime.

Models:
- Single-threaded JavaScript event loop (``_loop_busy``) with prioritized
  ``_microtask_queue`` (Promise continuations / post-I/O callbacks) drained
  before ``_macrotask_queue`` (new request arrivals).
- Non-blocking asynchronous OS I/O (epoll/kqueue) running concurrently
  without occupying the event loop or the ``libuv`` thread pool.
- Fixed-size ``libuv`` worker thread pool (``k = config.libuv_pool_size``)
  for blocking syscalls served in FIFO order.
- Exact reduction to an M/M/1 (or M/M/1/K) queue when dispatch/ctx-switch
  overheads are zero, I/O and post-I/O CPU are zero, blocking is disabled,
  and ``cpu_speed_factor == 1.0``.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Dict, Optional, Tuple

from bkitevsim.core.event import Event
from bkitevsim.runtimes.base import AsyncRuntimeLP, RuntimeEventType
from bkitevsim.runtimes.models import RequestSpec, RuntimeConfig


@dataclass
class _ActiveRequestState:
    """Per-request execution and queueing telemetry while in the runtime."""

    req: RequestSpec
    arrival_time: float
    first_service_start: Optional[float] = None
    total_service_time: float = 0.0
    total_wait_time: float = 0.0
    total_loop_lag: float = 0.0
    enqueued_at: float = 0.0


class NodeJSRuntimeLP(AsyncRuntimeLP):
    """Logical Process modeling Node.js: single event loop + libuv thread pool."""

    def __init__(
        self,
        lp_id: int,
        config: RuntimeConfig,
        next_lp_id: Optional[int] = None,
    ) -> None:
        super().__init__(lp_id, config, next_lp_id=next_lp_id, num_servers=1)
        self._loop_busy: bool = False
        self._microtask_queue: Deque[Tuple[RequestSpec, float]] = deque()
        self._macrotask_queue: Deque[Tuple[RequestSpec, float]] = deque()

        self.libuv_pool_size: int = config.libuv_pool_size
        self._libuv_busy: int = 0
        self._libuv_queue: Deque[Tuple[RequestSpec, float]] = deque()

        self._in_system: int = 0
        self._req_states: Dict[int, _ActiveRequestState] = {}

    def initialize(self) -> None:
        """Record initial resident + libuv thread-pool memory footprint at t=0."""
        self._update_metrics_state(0.0)

    def handle_event(self, event: Event) -> None:
        """Handle a simulation event at ``event.timestamp``."""
        now = event.timestamp
        self.local_virt_time = now
        etype = event.event_type

        if etype == RuntimeEventType.REQUEST_ARRIVAL:
            self._handle_arrival(now, event.payload)
        elif etype == RuntimeEventType.CPU_PRE_COMPLETE:
            self._handle_cpu_pre_complete(now, event.payload)
        elif etype == RuntimeEventType.IO_COMPLETE:
            self._handle_io_complete(now, event.payload)
        elif etype == RuntimeEventType.BLOCKING_IO_COMPLETE:
            self._handle_blocking_io_complete(now, event.payload)
        elif etype == RuntimeEventType.CPU_POST_COMPLETE:
            self._handle_cpu_post_complete(now, event.payload)

    @staticmethod
    def _extract_request(now: float, payload: Any) -> RequestSpec:
        """Convert incoming event payload into a RequestSpec."""
        if isinstance(payload, RequestSpec):
            return payload
        if isinstance(payload, dict):
            data = dict(payload)
            data.setdefault("arrival_time", now)
            return RequestSpec(**data)
        raise TypeError(
            f"NodeJSRuntimeLP expected RequestSpec or dict payload, got {type(payload)!r}"
        )

    def _handle_arrival(self, now: float, payload: Any) -> None:
        """Admit or drop arriving requests and enqueue onto macrotask queue."""
        req = self._extract_request(now, payload)
        if not self._check_admission(now, self._in_system):
            self._update_metrics_state(now)
            return

        self._in_system += 1
        self._req_states[id(req)] = _ActiveRequestState(
            req=req,
            arrival_time=now,
            enqueued_at=now,
        )
        self._macrotask_queue.append((req, now))
        self._try_dispatch_loop(now)
        self._update_metrics_state(now)

    def _try_dispatch_loop(self, now: float) -> None:
        """Dispatch next microtask (priority) or macrotask if the event loop is idle."""
        # Single-threaded JS event loop: any running CPU burst causes Head-of-Line (HoL)
        # blocking for all queued microtasks and macrotasks until it completes.
        if self._loop_busy:
            return

        # Drain microtasks (post-I/O continuations) strictly before macrotasks (new arrivals)
        if self._microtask_queue:
            req, ready_at = self._microtask_queue.popleft()
            is_microtask = True
        elif self._macrotask_queue:
            req, ready_at = self._macrotask_queue.popleft()
            is_microtask = False
        else:
            return

        state = self._req_states[id(req)]
        lag = max(0.0, now - ready_at)
        state.total_wait_time += lag
        state.total_loop_lag += lag

        dispatch_overhead = self.config.dispatch_overhead_s
        if is_microtask:
            cpu_dur = req.cpu_after_io * self.config.cpu_speed_factor + dispatch_overhead
            next_event_type = RuntimeEventType.CPU_POST_COMPLETE
        else:
            if state.first_service_start is None:
                state.first_service_start = now
            cpu_dur = req.cpu_before_io * self.config.cpu_speed_factor + dispatch_overhead
            next_event_type = RuntimeEventType.CPU_PRE_COMPLETE

        state.total_service_time += cpu_dur
        self._loop_busy = True
        self.send_event(
            Event(
                timestamp=now + cpu_dur,
                sender_id=self.lp_id,
                receiver_id=self.lp_id,
                event_type=next_event_type,
                payload=req,
            )
        )

    def _handle_cpu_pre_complete(self, now: float, req: RequestSpec) -> None:
        """Finish pre-I/O JS execution and route to async I/O, libuv, post-CPU, or exit."""
        self._loop_busy = False
        state = self._req_states[id(req)]

        if req.io_wait > 0.0 or req.is_blocking_syscall:
            if req.is_blocking_syscall:
                # Blocking syscalls offload to the bounded libuv worker pool, freeing the JS loop
                self.metrics.record_libuv_offload(now)
                if self._libuv_busy < self.libuv_pool_size:
                    self._start_libuv_task(now, req, enqueued_at=now)
                else:
                    state.enqueued_at = now
                    self._libuv_queue.append((req, now))
            else:
                # Non-blocking epoll/kqueue I/O runs concurrently with zero thread-pool contention
                state.total_service_time += req.io_wait
                self.send_event(
                    Event(
                        timestamp=now + req.io_wait,
                        sender_id=self.lp_id,
                        receiver_id=self.lp_id,
                        event_type=RuntimeEventType.IO_COMPLETE,
                        payload=req,
                    )
                )
        else:
            # With zero overheads, zero I/O, cpu_after_io==0, and cpu_speed_factor==1.0,
            # _complete_request exits here immediately, reducing the loop to M/M/1 (or M/M/1/K).
            if req.cpu_after_io > 0.0:
                state.enqueued_at = now
                self._microtask_queue.append((req, now))
            else:
                self._complete_request(now, req)

        self._try_dispatch_loop(now)
        self._update_metrics_state(now)

    def _start_libuv_task(self, now: float, req: RequestSpec, enqueued_at: float) -> None:
        """Start a blocking syscall on an available libuv worker thread."""
        state = self._req_states[id(req)]
        state.total_wait_time += max(0.0, now - enqueued_at)

        dur = req.io_wait + self.config.ctx_switch_overhead_s
        state.total_service_time += dur
        self._libuv_busy += 1
        self.send_event(
            Event(
                timestamp=now + dur,
                sender_id=self.lp_id,
                receiver_id=self.lp_id,
                event_type=RuntimeEventType.BLOCKING_IO_COMPLETE,
                payload=req,
            )
        )

    def _handle_io_complete(self, now: float, req: RequestSpec) -> None:
        """Enqueue post-I/O continuation onto microtask queue or complete immediately."""
        self._enqueue_post_io_or_complete(now, req)
        self._try_dispatch_loop(now)
        self._update_metrics_state(now)

    def _handle_blocking_io_complete(self, now: float, req: RequestSpec) -> None:
        """Release libuv worker, dispatch queued blocking task, and handle continuation."""
        self._libuv_busy = max(0, self._libuv_busy - 1)
        if self._libuv_queue:
            next_req, enqueued_at = self._libuv_queue.popleft()
            self.metrics.record_context_switch(now)
            self._start_libuv_task(now, next_req, enqueued_at)

        self._enqueue_post_io_or_complete(now, req)
        self._try_dispatch_loop(now)
        self._update_metrics_state(now)

    def _enqueue_post_io_or_complete(self, now: float, req: RequestSpec) -> None:
        """Push request to microtask queue if post-I/O work or dispatch overhead exists."""
        if req.cpu_after_io > 0.0 or self.config.dispatch_overhead_s > 0.0:
            self._req_states[id(req)].enqueued_at = now
            self._microtask_queue.append((req, now))
        else:
            self._complete_request(now, req)

    def _handle_cpu_post_complete(self, now: float, req: RequestSpec) -> None:
        """Free event loop after post-I/O callback and complete the request."""
        self._loop_busy = False
        self._complete_request(now, req)
        self._try_dispatch_loop(now)
        self._update_metrics_state(now)

    def _complete_request(self, now: float, req: RequestSpec) -> None:
        """Finalize request telemetry, decrement in_system, and emit STAGE_EXIT."""
        state = self._req_states.pop(id(req))
        self._in_system = max(0, self._in_system - 1)
        start_service = (
            state.first_service_start if state.first_service_start is not None else now
        )
        self.metrics.record_completion(
            arrival_time=state.arrival_time,
            start_service_time=start_service,
            completion_time=now,
            queue_wait=state.total_wait_time,
            service_time=state.total_service_time,
            event_loop_lag=state.total_loop_lag,
        )
        self._emit_completion(now, req)

    def _compute_memory_mb(self) -> float:
        """Compute current Node.js memory footprint in MiB."""
        return self.config.base_memory_mb + (
            self.libuv_pool_size * self.config.per_thread_stack_kb
            + self._in_system * self.config.per_task_memory_kb
        ) / 1024.0

    def _update_metrics_state(self, now: float) -> None:
        """Update time-weighted queue, server, and memory telemetry at ``now``."""
        queue_len = (
            len(self._macrotask_queue)
            + len(self._microtask_queue)
            + len(self._libuv_queue)
        )
        self.metrics.update_state(
            now,
            queue_len=queue_len,
            in_system=self._in_system,
            busy_servers=1 if self._loop_busy else 0,
            memory_mb=self._compute_memory_mb(),
        )


__all__ = ["NodeJSRuntimeLP"]
