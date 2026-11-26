# BkSys - BkiTevSim Simulation Framework

**BkiTevSim - System Performance Evaluation Simulation for Course CO3007**

---

## Overview

BkitEvsim is a discrete-event simulation (DES) framework designed for system performance evaluation for HCMC University of Technology (VNU-HCM) Course CO3007. It provides both synchronous (`SequentialEventDispatcher` / `DistributedEventDispatcher` backed by `LadderQueue`) and coroutine (`BkSysCoEventLoop`) execution engines, alongside the Phase 2 3-LP / 6-event asynchronous concurrency models (`bkitevsim/models/`) comparing **Event Loop (EL)**, **Multi Kernel Thread (KT)**, and **Multi Virtual Thread (VT)**.

### Repository Layout

- [`bkitevsim/core/`](bkitevsim/core/) — DES core (`Event`, `BkSysLogicalProcess`, `BkSysCoEventLoop`, `Simulation`)
- [`bkitevsim/queues/`](bkitevsim/queues/) — `LadderQueue` and `priority_queue`
- [`bkitevsim/dispatchers/`](bkitevsim/dispatchers/) — `SequentialEventDispatcher`, `DistributedEventDispatcher`
- [`bkitevsim/models/`](bkitevsim/models/) — Phase 2 3-LP (`ClientLP`, `ServerLP`, `IOLP`), 6-event DES models (`EL`, `KT`, `VT`), `Phase2MetricsCollector`, and CRN runner
- [`scenarios/`](scenarios/) — Coroutine network demo (`coroutine_network_sim.py`) and slide `pe5` p. 4 Jackson network (`queuing_network_async.py`)
- [`benchmarks/`](benchmarks/) — Parallel G14 / Table 22 / V1–V5 runner (`run_phase2_experiments.py`) and automated audit (`fact_check_report.py`)
- [`tests/`](tests/) — Section 10 design verification, Jackson `pe5`, LadderQueue, dispatcher, and `BkSysCoEventLoop` tests (`58` total tests)
- [`report/`](report/) — [`report/REPORT.md`](report/REPORT.md), [`report/FACT_CHECK.md`](report/FACT_CHECK.md), CSV/JSON datasets, and 5 SVG charts

### Build Targets

> **Cross-Platform Note:** `Makefile` defaults to `PYTHON ?= python` (Windows; avoid Windows `python3` Store stub). On Linux/macOS where only `python3` is available, pass `PYTHON=python3` (e.g., `make samples PYTHON=python3`). Coroutine (`asyncio`) tests require native OS loopback sockets (`BypassSandbox: true` inside sandboxed Windows environments).

```bash
# Run all sample apps (alias: make examples)
make samples
make examples

# Run coroutine network simulation
make scenario-coroutine

# Run distributed sequential dispatcher app
make app-distributed

# Run simple synchronous app (no asyncio)
make app-synchronous

# Run a specific module
make run-apps EXAMPLE=apps.synchronous_sequential_app

# Run automated tests (58 total; use test-sandbox for 52 non-asyncio tests)
make test
make test-sandbox

# Run reproducible Phase 2 experiments, verify outputs, and view report artifacts
make benchmarks
make fact-check
make report

# Clean build and cache artifacts
make clean
```

### Direct CLI Commands

#### Windows (`python`)

```powershell
# Run full test suite (native Windows)
python -m pytest tests/ -v

# Run pilot check only before full 1,440-run grid
python -m benchmarks.run_phase2_experiments --pilot-only

# Run full Phase 2 experiments (48x30 G14 grid, Table 22, V1-V5, Section 10 checks)
python -m benchmarks.run_phase2_experiments --seeds 30

# Audit report/REPORT.md and datasets against design specifications
python -m benchmarks.fact_check_report

# Sample applications and slide pe5 Jackson network
python -m scenarios.coroutine_network_sim
python -m scenarios.queuing_network_async
python -m apps.distributed_sequential_app
python -m apps.synchronous_sequential_app
```

#### Linux / macOS (`python3`)

```bash
# Network simulation (coroutine-based)
python3 -m scenarios.coroutine_network_sim

# Distributed sequential dispatcher (coroutine)
python3 -m apps.distributed_sequential_app

# Synchronous sequential dispatcher (sync)
python3 -m apps.synchronous_sequential_app
```

## Usage Examples

### Creating a Synchronous LP

```python
from bkitevsim.core import Event, BkSysLogicalProcess, BkSysLogicalProcessState

class MyLP(BkSysLogicalProcess):
    def initialize(self):
        event = Event(timestamp=0.0, sender_id=self.lp_id, 
                     receiver_id=self.lp_id, event_type="COMPUTE", payload={"step": 0})
        self.send_event(event)
    
    def handle_event(self, event):
        self.local_virt_time = event.timestamp
        # Process event...
```

### Creating a Coroutine LP

```python
from bkitevsim.core import Event, BkSysCoLogicalProcess, BkSysLogicalProcessState

class MyCoLP(BkSysCoLogicalProcess):
    async def coroutine_run(self):
        event = Event(timestamp=0.0, sender_id=self.lp_id, 
                     receiver_id=self.lp_id, event_type="START", payload={})
        self.send_event(event)
        
        while self._event_loop and self._event_loop.current_time < self._event_loop.end_time:
            event = await self.wait_for("COMPUTE")
            # Process event...
            await self.advance_time(0.1)
```

## License

This project is licensed under the terms specified in [LICENSE](LICENSE) - educational use only for course CO3007 at HCMC University of Technology.

---

**Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM**

*BkitEvsim - System Performance Evaluation Simulation for Course CO3007*