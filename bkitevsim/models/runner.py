# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""Runner and coroutine adapter for executing the 3-LP, 6-event DES model."""
from __future__ import annotations

from typing import Any, Dict

from bkitevsim.core.event import Event
from bkitevsim.core.logical_coProcess import BkSysCoLogicalProcess
from bkitevsim.core.logical_process import BkSysLogicalProcess
from bkitevsim.core.simulation import Simulation, SimulationOptions

from .client import ClientLP
from .config import SimulationConfig
from .io_lp import IOLP
from .metrics import Phase2MetricsCollector
from .server import ServerLP


class ModelCoAdapter(BkSysCoLogicalProcess):
    """Generic coroutine adapter allowing any synchronous LP to run under BkSysCoEventLoop."""

    def __init__(self, wrapped: BkSysLogicalProcess, end_time: float) -> None:
        super().__init__(wrapped.lp_id, wrapped.state)
        self._wrapped = wrapped
        self._end_time = float(end_time)

    def handle_event(self, event: Event) -> None:
        """Forward dispatched event to the wrapped synchronous LP."""
        self._wrapped.local_virt_time = event.timestamp
        self._wrapped.handle_event(event)

    async def coroutine_run(self) -> None:
        """Bind event loop send_event, initialize wrapped LP, and wait until end_time."""
        self._wrapped.send_event = self.send_event
        self._wrapped.initialize()
        await self.wait_until(self._end_time)
        self._wrapped.finalize()

    def get_statistics(self) -> Dict[str, Any]:
        """Delegate statistics retrieval to the wrapped LP."""
        return self._wrapped.get_statistics()


def run_simulation(config: SimulationConfig, use_coroutine: bool = False) -> Dict[str, Any]:
    """Execute one 3-LP simulation replication and return metrics + metadata."""
    metrics = Phase2MetricsCollector(
        warmup_time=config.warmup_time,
        end_time=config.end_time,
        c=config.effective_c,
        check_invariants=config.check_invariants,
    )
    client = ClientLP(lp_id=1, config=config, metrics=metrics, server_lp_id=2)
    server = ServerLP(lp_id=2, config=config, metrics=metrics, client_lp_id=1, io_lp_id=3)
    io_lp = IOLP(lp_id=3, server_lp_id=2)

    options = SimulationOptions(
        end_time=config.end_time,
        dispatcher=config.dispatcher,
        bucket_width=config.effective_bucket_width,
    )
    sim = Simulation(options)

    lps = (client, server, io_lp)
    if use_coroutine:
        for lp in lps:
            sim.lps[lp.lp_id] = ModelCoAdapter(lp, end_time=config.end_time)
    else:
        for lp in lps:
            sim.lps[lp.lp_id] = lp

    sim_stats = sim.run()
    metrics.finalize(config.end_time)

    result = metrics.summary()
    result["final_in_server"] = server.n
    result["conservation_ok"] = (
        result["total_sent"]
        == result["total_completed"] + result["total_rejected"] + server.n
    )
    result["wall_time"] = float(sim_stats.get("wall_time", 0.0))
    result["events_processed"] = int(sim_stats.get("events_processed", 0))
    result["config"] = {
        "mechanism": config.mechanism,
        "c": config.effective_c,
        "T": config.T if config.mechanism == "KT" else None,
        "K": config.K,
        "mean_s1": config.mean_s1,
        "mean_s2": config.mean_s2,
        "mean_d": config.mean_d,
        "arrival_rate": config.arrival_rate,
        "end_time": config.end_time,
        "warmup_time": config.warmup_time,
        "seed": config.seed,
        "service_dist": config.service_dist,
        "io_dist": config.io_dist,
        "client_mode": config.client_mode,
        "dispatcher": "coroutine" if use_coroutine else config.dispatcher,
    }
    if config.record_traces:
        result["traces"] = list(client.traces)

    return result
