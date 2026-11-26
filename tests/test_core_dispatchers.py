"""Verification tests for SequentialEventDispatcher, DistributedEventDispatcher, and Simulation API."""
from __future__ import annotations

from typing import List, Tuple
import pytest

from apps.synchronous_sequential_app import run_sync_demo
from bkitevsim.core import (
    BkSysLogicalProcess,
    BkSysLogicalProcessState,
    Event,
    Simulation,
    SimulationOptions,
)
from bkitevsim.dispatchers import DistributedEventDispatcher, SequentialEventDispatcher


class _TraceRecordingLP(BkSysLogicalProcess):
    """Test LP that schedules out-of-order timestamps and records dispatch trace."""

    def __init__(self, lp_id: int, peer_id: int, num_initial: int = 4) -> None:
        super().__init__(lp_id, BkSysLogicalProcessState())
        self.peer_id = peer_id
        self.num_initial = num_initial
        self.trace: List[Tuple[float, float, str]] = []
        self.dispatcher_ref = None

    def initialize(self) -> None:
        # Deliberately schedule out-of-order and across large bucket ranges
        offsets = [3000.0, 12.5, 1025.25, 0.5][: self.num_initial]
        for idx, offset in enumerate(offsets):
            ts = offset + self.lp_id * 0.1
            self.send_event(
                Event(
                    timestamp=ts,
                    sender_id=self.lp_id,
                    receiver_id=self.lp_id,
                    event_type="LOCAL_WORK",
                    payload={"seq": idx},
                )
            )

    def handle_event(self, event: Event) -> None:
        assert self.local_virt_time == event.timestamp
        if self.dispatcher_ref is not None:
            assert self.dispatcher_ref.current_time == event.timestamp
        self.trace.append((event.timestamp, self.local_virt_time, event.event_type))

        if event.event_type == "LOCAL_WORK":
            self.elapse_virt_time(0.25)
            self.send_event(
                Event(
                    timestamp=self.local_virt_time + 1.0,
                    sender_id=self.lp_id,
                    receiver_id=self.peer_id,
                    event_type="PING",
                    payload=event.payload,
                )
            )

    def get_statistics(self) -> dict:
        return {
            "lp_id": self.lp_id,
            "events_handled": len(self.trace),
            "local_virt_time": self.local_virt_time,
        }


@pytest.mark.parametrize(
    "dispatcher_cls",
    [SequentialEventDispatcher, DistributedEventDispatcher],
)
def test_dispatcher_monotonic_timestamps_and_lvt_gvt_sync(dispatcher_cls) -> None:
    """Both dispatchers process events in non-decreasing timestamp order with LVT==GVT."""
    disp = dispatcher_cls(end_time=4000.0, bucket_width=1.0)
    lp0 = _TraceRecordingLP(lp_id=0, peer_id=1)
    lp1 = _TraceRecordingLP(lp_id=1, peer_id=0)
    lp0.dispatcher_ref = disp
    lp1.dispatcher_ref = disp

    disp.register_lp(lp0)
    disp.register_lp(lp1)
    stats = disp.run()

    all_events = sorted(
        [(ts, lvt, et, 0) for ts, lvt, et in lp0.trace]
        + [(ts, lvt, et, 1) for ts, lvt, et in lp1.trace],
        key=lambda item: item[0],
    )
    assert stats["events_processed"] == 16  # 4 LOCAL_WORK + 4 PING per LP
    assert len(all_events) == 16
    for ts, lvt, _, _ in all_events:
        assert lvt == ts

    # Verify each LP observed monotonically non-decreasing timestamps
    for lp in (lp0, lp1):
        lp_ts = [item[0] for item in lp.trace]
        assert lp_ts == sorted(lp_ts)


def test_sequential_and_distributed_dispatcher_parity() -> None:
    """Sequential and Distributed dispatchers yield identical processed counts and LVTs."""
    seq = SequentialEventDispatcher(end_time=4000.0, bucket_width=1.0)
    dist = DistributedEventDispatcher(end_time=4000.0, bucket_width=1.0)

    s0, s1 = _TraceRecordingLP(0, 1), _TraceRecordingLP(1, 0)
    d0, d1 = _TraceRecordingLP(0, 1), _TraceRecordingLP(1, 0)
    seq.register_lp(s0)
    seq.register_lp(s1)
    dist.register_lp(d0)
    dist.register_lp(d1)

    seq_stats = seq.run()
    dist_stats = dist.run()

    assert seq_stats["events_processed"] == dist_stats["events_processed"] == 16
    assert s0.trace == d0.trace
    assert s1.trace == d1.trace


def test_simulation_high_level_api() -> None:
    """Verify Simulation.create_lp, create_lps, run, and get_statistics."""
    options = SimulationOptions(end_time=3500.0, dispatcher="sequential", bucket_width=1.0)
    sim = Simulation(options, models={"TraceLP": _TraceRecordingLP})

    created_single = sim.create_lp(lp_id=0, model_name="TraceLP", peer_id=1, num_initial=2)
    assert sim.get_lp(0) is created_single

    sim2 = Simulation(
        SimulationOptions(end_time=3500.0, dispatcher="distributed_sequential"),
        models={"TraceLP": _TraceRecordingLP},
    )
    lps = sim2.create_lps("TraceLP", count=2, peer_id=0, num_initial=2)
    assert len(lps) == 2
    assert len(sim2.get_all_lps()) == 2

    # Fix peer routing for ring
    lps[0].peer_id = 1
    lps[1].peer_id = 0
    stats = sim2.run()
    assert stats["events_processed"] == 8

    combined = sim2.get_statistics()
    assert combined["events_processed"] == 8
    assert "lp_statistics" in combined
    assert set(combined["lp_statistics"].keys()) == {0, 1}
    assert combined["lp_statistics"][0]["events_handled"] == 4
    assert combined["lp_statistics"][1]["events_handled"] == 4


def test_synchronous_sequential_app_regression() -> None:
    """Regression test for apps.synchronous_sequential_app.run_sync_demo()."""
    stats = run_sync_demo()
    assert stats["events_processed"] == 12
    assert stats["wall_time"] >= 0.0
