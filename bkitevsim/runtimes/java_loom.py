# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""
Discrete-Event Simulation model of the Java Loom (Project Loom) runtime.

Models M:N lightweight virtual threads (~4 KiB heap continuation frames)
scheduled onto a bounded ``ForkJoinPool`` of OS carrier threads:
- Unpinned I/O unmounts (parks) the virtual thread and frees its OS carrier
  immediately for other ready virtual threads, then re-queues on ``IO_COMPLETE``.
- Pinned I/O (``is_pinned_section=True``, e.g., ``synchronized`` monitors or
  JNI calls) pins the OS carrier thread for the entire I/O wait, reducing
  effective carrier parallelism and inflating tail latency.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Callable, Deque, Dict, Optional, Tuple

from bkitevsim.core.event import Event
from bkitevsim.runtimes.base import AsyncRuntimeLP, RuntimeEventType
from bkitevsim.runtimes.models import RequestSpec, RuntimeConfig


@dataclass
class _VirtualThreadState:
    """Per-request execution and latency accounting for an active virtual thread."""

    req: RequestSpec
    arrival_time: float
    first_service_start: Optional[float] = None
    total_service_time: float = 0.0
    total_queue_wait: float = 0.0


class JavaLoomRuntimeLP(AsyncRuntimeLP):
    """Java Loom M:N virtual-thread Logical Process scheduled on ForkJoinPool carriers."""

    def __init__(
        self,
        lp_id: int,
        config: RuntimeConfig,
        next_lp_id: Optional[int] = None,
    ) -> None:
        num_carriers = max(1, int(config.num_carriers))
        super().__init__(
            lp_id=lp_id,
            config=config,
            next_lp_id=next_lp_id,
            num_servers=num_carriers,
        )
        self.num_carriers: int = num_carriers
        self._busy_carriers: int = 0
        self._pinned_carriers: int = 0
        self._vthread_ready_queue: Deque[Tuple[RequestSpec, str, float]] = deque()
        self._in_system: int = 0
        self._in_flight: Dict[int, _VirtualThreadState] = {}

        self._handlers: Dict[str, Callable[[float, RequestSpec], None]] = {
            RuntimeEventType.REQUEST_ARRIVAL: self._handle_arrival,
            RuntimeEventType.CPU_PRE_COMPLETE: self._handle_cpu_pre_complete,
            RuntimeEventType.IO_COMPLETE: self._handle_io_complete,
            RuntimeEventType.BLOCKING_IO_COMPLETE: self._handle_blocking_io_complete,
            RuntimeEventType.CPU_POST_COMPLETE: self._handle_cpu_post_complete,
        }

    def initialize(self) -> None:
        """Record baseline carrier-stack memory footprint at simulation start."""
        self._update_metrics_state(0.0)

    def handle_event(self, event: Event) -> None:
        """Dispatch an incoming runtime event at ``event.timestamp``."""
        now = event.timestamp
        self.local_virt_time = now
        handler = self._handlers.get(event.event_type)
        if handler is None:
            return
        handler(now, event.payload)

    def _current_memory_mb(self) -> float:
        """Compute total memory: base + carrier OS stacks + virtual-thread heap frames."""
        # Only ForkJoinPool carrier threads allocate full OS stacks (~1 MiB);
        # parked or queued virtual threads reside as compact ~4 KiB heap continuations.
        carrier_stacks_kb = self.num_carriers * self.config.per_thread_stack_kb
        vthread_heaps_kb = self._in_system * self.config.per_task_memory_kb
        return self.config.base_memory_mb + (carrier_stacks_kb + vthread_heaps_kb) / 1024.0

    def _update_metrics_state(self, now: float) -> None:
        """Synchronize time-weighted telemetry integrals at ``now``."""
        self.metrics.update_state(
            now,
            queue_len=len(self._vthread_ready_queue),
            in_system=self._in_system,
            busy_servers=self._busy_carriers,
            memory_mb=self._current_memory_mb(),
        )

    def _schedule_self(self, timestamp: float, event_type: str, req: RequestSpec) -> None:
        """Schedule an internal self-event strictly at ``timestamp >= local_virt_time``."""
        self.send_event(
            Event(
                timestamp=timestamp,
                sender_id=self.lp_id,
                receiver_id=self.lp_id,
                event_type=event_type,
                payload=req,
            )
        )

    def _try_mount(self, now: float) -> None:
        """Mount queued virtual threads onto available ForkJoinPool carrier threads."""
        # M:N scheduler mounts ready virtual threads onto idle OS carriers;
        # mount_cost models lightweight user-space continuation swap overhead.
        mount_cost = max(0.0, self.config.dispatch_overhead_s)
        while self._busy_carriers < self.num_carriers and self._vthread_ready_queue:
            req, phase, ready_at = self._vthread_ready_queue.popleft()
            self._busy_carriers += 1

            vstate = self._in_flight[req.request_id]
            if vstate.first_service_start is None:
                vstate.first_service_start = now
            vstate.total_queue_wait += max(0.0, now - ready_at)

            if mount_cost > 0.0:
                self.metrics.record_park_unpark(now)
                self.metrics.record_context_switch(now)

            cpu_base = req.cpu_before_io if phase == "pre" else req.cpu_after_io
            cpu_dur = cpu_base * self.config.cpu_speed_factor + mount_cost
            vstate.total_service_time += cpu_dur

            next_event = (
                RuntimeEventType.CPU_PRE_COMPLETE
                if phase == "pre"
                else RuntimeEventType.CPU_POST_COMPLETE
            )
            self._schedule_self(now + cpu_dur, next_event, req)

    def _complete_request(self, now: float, req: RequestSpec) -> None:
        """Finalize request telemetry and emit STAGE_EXIT downstream if configured."""
        vstate = self._in_flight.pop(req.request_id)
        self._in_system -= 1
        start_time = vstate.first_service_start if vstate.first_service_start is not None else now
        self.metrics.record_completion(
            arrival_time=vstate.arrival_time,
            start_service_time=start_time,
            completion_time=now,
            queue_wait=vstate.total_queue_wait,
            service_time=vstate.total_service_time,
            event_loop_lag=0.0,
        )
        self._emit_completion(now, req)

    def _handle_arrival(self, now: float, req: RequestSpec) -> None:
        """Admit an arriving request as a virtual thread and attempt carrier mount."""
        if not self._check_admission(now, self._in_system):
            self._update_metrics_state(now)
            return

        self._in_system += 1
        self._in_flight[req.request_id] = _VirtualThreadState(
            req=req,
            arrival_time=now,
        )
        self._vthread_ready_queue.append((req, "pre", now))
        self._try_mount(now)
        self._update_metrics_state(now)

    def _handle_cpu_pre_complete(self, now: float, req: RequestSpec) -> None:
        """Transition virtual thread after pre-I/O CPU execution: pin, park/unmount, or continue."""
        if req.io_wait > 0.0 or req.is_pinned_section:
            self._in_flight[req.request_id].total_service_time += req.io_wait
            if req.is_pinned_section:
                # Carrier stays pinned (_busy_carriers remains incremented) so utilization
                # directly captures carrier-pool exhaustion under synchronized/native blocks.
                self._pinned_carriers += 1
                self.metrics.record_pinned(now)
                self._schedule_self(now + req.io_wait, RuntimeEventType.BLOCKING_IO_COMPLETE, req)
            else:
                # Unpinned I/O unmounts (parks) the virtual thread onto the heap and frees
                # the carrier immediately for other ready virtual threads.
                self._busy_carriers -= 1
                self.metrics.record_park_unpark(now)
                self._schedule_self(now + req.io_wait, RuntimeEventType.IO_COMPLETE, req)
                self._try_mount(now)
        else:
            self._busy_carriers -= 1
            if req.cpu_after_io > 0.0:
                self._vthread_ready_queue.append((req, "post", now))
            else:
                self._complete_request(now, req)
            self._try_mount(now)

        self._update_metrics_state(now)

    def _handle_io_complete(self, now: float, req: RequestSpec) -> None:
        """Unpark virtual thread after unpinned I/O and re-queue for a carrier if needed."""
        if req.cpu_after_io > 0.0 or self.config.dispatch_overhead_s > 0.0:
            self._vthread_ready_queue.append((req, "post", now))
            self._try_mount(now)
        else:
            self._complete_request(now, req)

        self._update_metrics_state(now)

    def _handle_blocking_io_complete(self, now: float, req: RequestSpec) -> None:
        """Resume post-I/O execution or release the carrier after pinned I/O finishes."""
        self._pinned_carriers -= 1
        if req.cpu_after_io > 0.0:
            cpu_post_dur = req.cpu_after_io * self.config.cpu_speed_factor
            self._in_flight[req.request_id].total_service_time += cpu_post_dur
            self._schedule_self(now + cpu_post_dur, RuntimeEventType.CPU_POST_COMPLETE, req)
        else:
            self._busy_carriers -= 1
            self._complete_request(now, req)
            self._try_mount(now)

        self._update_metrics_state(now)

    def _handle_cpu_post_complete(self, now: float, req: RequestSpec) -> None:
        """Release the carrier and complete the request after post-I/O CPU execution."""
        self._busy_carriers -= 1
        self._complete_request(now, req)
        self._try_mount(now)
        self._update_metrics_state(now)


__all__ = ["JavaLoomRuntimeLP"]
