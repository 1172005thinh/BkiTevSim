"""Unit and regression tests for bkitevsim.queues.ladder_queue.LadderQueue."""
from __future__ import annotations

import heapq
import math
import numpy as np
import pytest

from bkitevsim.core.event import Event
from bkitevsim.queues.ladder_queue import LadderQueue


def _make_event(ts: float, seq: int = 0, payload=None) -> Event:
    return Event(
        timestamp=ts,
        sender_id=0,
        receiver_id=1,
        event_type="TEST",
        payload=payload if payload is not None else seq,
    )


def test_wraparound_causality_regression() -> None:
    """Reproduce and verify fix for Post 12 modulo wraparound causality bug."""
    lq: LadderQueue[Event] = LadderQueue(bucket_width=1.0, num_buckets=1024)
    timestamps = [1030.0, 2048.5, 100.0, 0.0, 5000.0, 1024.0, 1023.99, 2047.0, 4096.25]
    for i, ts in enumerate(timestamps):
        lq.push(_make_event(ts, seq=i))

    popped = []
    while not lq.is_empty():
        ev = lq.pop()
        assert ev is not None
        popped.append(ev.timestamp)

    assert popped == sorted(timestamps)
    assert all(popped[i] <= popped[i + 1] for i in range(len(popped) - 1))


def test_fifo_tie_breaking_identical_timestamps() -> None:
    """Events with identical timestamps are popped in strict FIFO insertion order."""
    lq: LadderQueue[Event] = LadderQueue(bucket_width=1.0, num_buckets=16)
    for seq in range(20):
        lq.push(_make_event(42.5, seq=seq))

    popped_seqs = []
    while not lq.is_empty():
        ev = lq.pop()
        assert ev is not None
        assert ev.timestamp == 42.5
        popped_seqs.append(ev.payload)

    assert popped_seqs == list(range(20))


def test_peek_consistency_and_empty_bucket_cleanup() -> None:
    """Verify peek()/peek_timestamp() match pop() and empty buckets are removed."""
    lq: LadderQueue[Event] = LadderQueue(bucket_width=1.0, num_buckets=64)
    assert lq.peek() is None
    assert lq.peek_timestamp() is None
    assert lq.pop() is None

    events = [_make_event(10.5, 1), _make_event(2.25, 2), _make_event(2050.75, 3)]
    for ev in events:
        lq.push(ev)

    assert len(lq._buckets) == 3
    assert lq.size() == 3

    for expected_ts in sorted(ev.timestamp for ev in events):
        peek_ev = lq.peek()
        peek_ts = lq.peek_timestamp()
        assert peek_ev is not None
        assert peek_ts == expected_ts
        assert peek_ev.timestamp == expected_ts

        popped = lq.pop()
        assert popped is peek_ev

    assert lq.is_empty()
    assert lq.size() == 0
    assert lq.peek() is None
    assert lq.peek_timestamp() is None
    assert len(lq._buckets) == 0
    assert lq._bucket_boundaries == []


def test_pop_events_after_across_bucket_boundaries() -> None:
    """Verify pop_events_after(ts) removes only strictly greater timestamps."""
    lq: LadderQueue[Event] = LadderQueue(bucket_width=1.0, num_buckets=32)
    timestamps = [0.5, 1.0, 1.5, 1.8, 2.0, 1025.3, 3000.1]
    for i, ts in enumerate(timestamps):
        lq.push(_make_event(ts, seq=i))

    removed = lq.pop_events_after(1.5)
    removed_ts = sorted(ev.timestamp for ev in removed)
    assert removed_ts == [1.8, 2.0, 1025.3, 3000.1]

    remaining_ts = []
    while not lq.is_empty():
        ev = lq.pop()
        assert ev is not None
        remaining_ts.append(ev.timestamp)

    assert remaining_ts == [0.5, 1.0, 1.5]
    assert len(lq._buckets) == 0


def test_nan_timestamp_rejected() -> None:
    """Pushing an event with NaN timestamp raises ValueError."""
    lq: LadderQueue[Event] = LadderQueue()
    nan_event = _make_event(float("nan"), seq=0)
    assert math.isnan(nan_event.timestamp)
    with pytest.raises(ValueError, match="NaN"):
        lq.push(nan_event)


def test_random_stress_parity_against_heapq() -> None:
    """Compare LadderQueue against reference heapq over ~500 mixed push/pop operations."""
    rng = np.random.default_rng(2026)
    lq: LadderQueue[Event] = LadderQueue(bucket_width=1.5, num_buckets=64)
    heap: list[tuple[float, int, Event]] = []
    seq = 0

    for step in range(500):
        # Bias toward push early so queue stays populated across wraparound ranges
        do_push = (len(heap) == 0) or (step < 350 and rng.random() < 0.65) or (rng.random() < 0.45)
        if do_push:
            ts = float(rng.uniform(0.0, 5000.0))
            ev = _make_event(ts, seq=seq)
            lq.push(ev)
            heapq.heappush(heap, (ts, seq, ev))
            seq += 1
        else:
            assert lq.peek_timestamp() == heap[0][0]
            lq_ev = lq.pop()
            _, _, hq_ev = heapq.heappop(heap)
            assert lq_ev is hq_ev

        assert len(lq) == len(heap)

    while heap:
        lq_ev = lq.pop()
        _, _, hq_ev = heapq.heappop(heap)
        assert lq_ev is hq_ev

    assert lq.is_empty()
