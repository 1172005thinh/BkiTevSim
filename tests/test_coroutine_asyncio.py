"""Tests for BkSysCoEventLoop, AsyncRuntimeCoAdapter, and coroutine_network_sim.

Note: These tests invoke asyncio.run() via BkSysCoEventLoop and must be executed
outside restricted sandboxes that disallow Windows loopback socketpair creation.
"""
from __future__ import annotations

import asyncio
import pytest

from bkitevsim.core import (
    BkSysCoEventLoop,
    BkSysCoLPStatus,
    BkSysCoLogicalProcess,
    Event,
    TIMEOUT_ERROR,
)
from scenarios.async_benchmarks import build_io_bound_gateway, run_runtime_scenario
from scenarios.coroutine_network_sim import create_bksys_network_sim, run_network_demo


class _TimeoutTestLP(BkSysCoLogicalProcess):
    """LP that waits on an absent event with short timeout and catches TIMEOUT_ERROR."""

    def __init__(self, lp_id: int) -> None:
        super().__init__(lp_id)
        self.caught_timeout = False

    async def coroutine_run(self) -> None:
        try:
            await self.wait_for("NEVER_ARRIVES", timeout=0.02)
        except TIMEOUT_ERROR:
            self.caught_timeout = True


class _KeepAliveLP(BkSysCoLogicalProcess):
    """Companion LP that stays READY briefly in wall-clock time for timeout tests."""

    async def coroutine_run(self) -> None:
        await asyncio.sleep(0.05)


class _PreBufferedWaitLP(BkSysCoLogicalProcess):
    """LP that receives an event during advance_time before calling wait_for()."""

    def __init__(self, lp_id: int) -> None:
        super().__init__(lp_id)
        self.received_event: Event | None = None

    async def coroutine_run(self) -> None:
        # Schedule an event for self at t=0.1, but advance to t=0.2 first
        self.send_event(
            Event(
                timestamp=0.1,
                sender_id=self.lp_id,
                receiver_id=self.lp_id,
                event_type="BUFFERED_MSG",
                payload="hello_buffer",
            )
        )
        await self.advance_time(0.2)
        # Event at t=0.1 was already buffered in _pending_events via handle_event
        assert len(self._pending_events) == 1
        self.received_event = await self.wait_for("BUFFERED_MSG")


def test_bksysco_timeout_error_direct_and_in_loop() -> None:
    """TIMEOUT_ERROR is raised cleanly instead of NameError and waiters are cleaned up."""
    loop = BkSysCoEventLoop(end_time=1.0)
    lp_wait = _TimeoutTestLP(lp_id=1)
    lp_keepalive = _KeepAliveLP(lp_id=2)
    lp_wait.set_event_loop(loop)
    lp_keepalive.set_event_loop(loop)
    loop.register_lp(lp_wait)
    loop.register_lp(lp_keepalive)

    stats = loop.run()
    assert lp_wait.caught_timeout is True
    assert loop._lp_status[1] == BkSysCoLPStatus.TERMINATED
    assert loop._lp_status[2] == BkSysCoLPStatus.TERMINATED
    assert stats["context_switches"] > 0
    assert loop._event_waiters["NEVER_ARRIVES"] == []

    # Direct wait_for_event check
    async def _direct_timeout() -> None:
        direct_loop = BkSysCoEventLoop(end_time=1.0)
        with pytest.raises(TIMEOUT_ERROR):
            await direct_loop.wait_for_event(99, "MISSING_EVT", timeout=0.01)
        assert direct_loop._event_waiters["MISSING_EVT"] == []

    asyncio.run(_direct_timeout())


def test_bksysco_wait_for_consumes_prebuffered_events() -> None:
    """wait_for consumes pre-buffered events from _pending_events and LP terminates cleanly."""
    loop = BkSysCoEventLoop(end_time=1.0, bucket_width=0.05)
    lp = _PreBufferedWaitLP(lp_id=1)
    lp.set_event_loop(loop)
    loop.register_lp(lp)

    stats = loop.run()
    assert lp.received_event is not None
    assert lp.received_event.payload == "hello_buffer"
    assert lp._pending_events == []
    assert loop._lp_status[1] == BkSysCoLPStatus.TERMINATED
    assert stats["context_switches"] > 0


@pytest.mark.parametrize("runtime_name", ["nodejs", "bun", "java_loom"])
def test_async_runtime_co_adapter_matches_sequential(runtime_name: str) -> None:
    """AsyncRuntimeCoAdapter matches sequential dispatcher completed counts and throughput."""
    workload, overrides = build_io_bound_gateway(
        arrival_rate=120.0,
        sim_time=4.0,
        warmup_time=0.5,
    )
    seq_res = run_runtime_scenario(
        runtime_name=runtime_name,
        workload=workload,
        config_overrides=overrides,
        seed=42,
        use_coroutine=False,
    )
    co_res = run_runtime_scenario(
        runtime_name=runtime_name,
        workload=workload,
        config_overrides=overrides,
        seed=42,
        use_coroutine=True,
    )

    assert co_res["completed"] > 0
    assert abs(co_res["completed"] - seq_res["completed"]) <= 2
    assert co_res["throughput_rps"] == pytest.approx(seq_res["throughput_rps"], rel=0.03)


def test_coroutine_network_sim_regression() -> None:
    """Regression test for scenarios.coroutine_network_sim completing all 5 packets."""
    demo_stats = run_network_demo()
    assert demo_stats["events_processed"] >= 15

    event_loop, socket_lp, app_lp = create_bksys_network_sim(end_time=1.0)
    stats = event_loop.run()
    assert stats["events_processed"] >= 15
    assert socket_lp.state.stats["received"] == 5
    assert socket_lp.state.stats["dropped"] == 0
    assert app_lp.state.stats["processed"] == 5
