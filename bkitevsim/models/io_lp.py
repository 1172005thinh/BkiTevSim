# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""I/O Logical Process modeling an infinite-server (M/M/infinity) network delay."""
from __future__ import annotations

from bkitevsim.core.event import Event
from bkitevsim.core.logical_process import BkSysLogicalProcess, BkSysLogicalProcessState

from .config import ModelEventType, Request


class IOLP(BkSysLogicalProcess):
    """Models M/M/infinity network I/O with zero queueing delay."""

    def __init__(self, lp_id: int, server_lp_id: int = 2) -> None:
        super().__init__(lp_id, BkSysLogicalProcessState())
        self.server_lp_id = server_lp_id
        self.io_events_handled: int = 0

    def initialize(self) -> None:
        """IOLP is purely reactive; no initial events needed."""

    def handle_event(self, event: Event) -> None:
        """Delay incoming IO_REQ by req.d ms and return IO_DONE to ServerLP."""
        if event.event_type != ModelEventType.IO_REQ:
            return
        now = event.timestamp
        self.local_virt_time = now
        req: Request = event.payload
        self.io_events_handled += 1
        self.send_event(
            Event(
                timestamp=now + req.d,
                sender_id=self.lp_id,
                receiver_id=self.server_lp_id,
                event_type=ModelEventType.IO_DONE,
                payload=req,
            )
        )

    def get_statistics(self) -> dict:
        """Return IOLP event count and LVT."""
        return {
            "lp_id": self.lp_id,
            "io_events_handled": self.io_events_handled,
            "local_virt_time": self.local_virt_time,
        }
