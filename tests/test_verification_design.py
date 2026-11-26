# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""Mandatory Section 10 Verification Suite for the 3-LP / 6-event DES model."""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
import os
from typing import Any, Dict, List, Tuple

import numpy as np
import pytest
from scipy import stats

from bkitevsim.models import SimulationConfig, run_simulation


# ---------------------------------------------------------------------------
# Analytical closed-form calculators (M/M/c/K, M/M/c, M/M/inf, Open Network)
# ---------------------------------------------------------------------------


def _mmck_exact(lam: float, mu: float, c: int, K: int) -> Dict[str, float]:
    """Exact steady-state metrics for M/M/c/K (supports K >= c, including Erlang B & M/M/c)."""
    a = lam / mu
    q = [1.0]
    for k in range(1, K + 1):
        denom = k if k <= c else c
        q.append(q[-1] * (a / denom))
    total = sum(q)
    p = [qk / total for qk in q]

    p_rej = p[K]
    x = lam * (1.0 - p_rej)
    e_n = sum(k * p[k] for k in range(K + 1))
    e_nq = sum((k - c) * p[k] for k in range(c, K + 1))
    e_b = e_n - e_nq
    u = e_b / c
    e_r = e_n / x
    return {
        "P_rej": p_rej,
        "X": x,
        "E_n": e_n,
        "E_r": e_r,
        "U": u,
        "E_nq": e_nq,
    }


def _c6_network_exact(lam: float, c: int, mean_s1: float, mean_s2: float, mean_d: float) -> Dict[str, float]:
    """Exact BCMP product-form expectations for 2-visit CPU (mean_s1==mean_s2) + M/M/inf IO."""
    assert mean_s1 == pytest.approx(mean_s2, rel=1e-12)
    cpu = _mmck_exact(lam=2.0 * lam, mu=1.0 / mean_s1, c=c, K=1000)
    e_nio = lam * mean_d
    e_n = cpu["E_n"] + e_nio
    return {
        "P_rej": 0.0,
        "X": lam,
        "U": cpu["U"],
        "E_nq": cpu["E_nq"],
        "E_nio": e_nio,
        "E_n": e_n,
        "E_r": e_n / lam,
    }


@dataclass(frozen=True)
class ReductionCase:
    """Single queueing-reduction verification case (C1–C6c)."""

    name: str
    base_seed: int
    config_kwargs: Dict[str, Any]
    expected: Dict[str, float]


REDUCTION_HORIZON_MS = 250_000.0
REDUCTION_WARMUP_MS = 25_000.0
REDUCTION_REPS = 30

_C4_EXPECTED = _mmck_exact(lam=0.32, mu=0.1, c=4, K=2000)
_C4_EXPECTED["P_rej"] = 0.0
_C5_EXPECTED = {"P_rej": 0.0, "X": 0.20, "E_n": 2.0, "E_r": 10.0, "U": 0.01, "E_nq": 0.0}

REDUCTION_CASES: List[ReductionCase] = [
    ReductionCase(
        name="C1_EL_MM1_5",
        base_seed=1000,
        config_kwargs=dict(
            mechanism="EL", c=1, K=5, arrival_rate=0.08, mean_s1=10.0, mean_s2=0.0, mean_d=0.0
        ),
        expected=_mmck_exact(lam=0.08, mu=0.1, c=1, K=5),
    ),
    ReductionCase(
        name="C1_KT_MM1_5",
        base_seed=2000,
        config_kwargs=dict(
            mechanism="KT", c=1, T=1, K=5, arrival_rate=0.08, mean_s1=10.0, mean_s2=0.0, mean_d=0.0
        ),
        expected=_mmck_exact(lam=0.08, mu=0.1, c=1, K=5),
    ),
    ReductionCase(
        name="C2_VT_MM2_6",
        base_seed=3000,
        config_kwargs=dict(
            mechanism="VT", c=2, K=6, arrival_rate=0.16, mean_s1=10.0, mean_s2=0.0, mean_d=0.0
        ),
        expected=_mmck_exact(lam=0.16, mu=0.1, c=2, K=6),
    ),
    ReductionCase(
        name="C3_VT_ErlangB",
        base_seed=4000,
        config_kwargs=dict(
            mechanism="VT", c=4, K=4, arrival_rate=0.30, mean_s1=10.0, mean_s2=0.0, mean_d=0.0
        ),
        expected=_mmck_exact(lam=0.30, mu=0.1, c=4, K=4),
    ),
    ReductionCase(
        name="C4_VT_MM4",
        base_seed=25000,
        config_kwargs=dict(
            mechanism="VT", c=4, K=2000, arrival_rate=0.32, mean_s1=10.0, mean_s2=0.0, mean_d=0.0
        ),
        expected=_C4_EXPECTED,
    ),
    ReductionCase(
        name="C5_VT_MMinf",
        base_seed=6000,
        config_kwargs=dict(
            mechanism="VT", c=200, K=200, arrival_rate=0.20, mean_s1=10.0, mean_s2=0.0, mean_d=0.0
        ),
        expected=_C5_EXPECTED,
    ),
    ReductionCase(
        name="C5_KT_MMinf",
        base_seed=7000,
        config_kwargs=dict(
            mechanism="KT", c=200, T=200, K=200, arrival_rate=0.20, mean_s1=10.0, mean_s2=0.0, mean_d=0.0
        ),
        expected=_C5_EXPECTED,
    ),
    ReductionCase(
        name="C6a_EL_OpenNet",
        base_seed=8000,
        config_kwargs=dict(
            mechanism="EL", c=1, K=1000, arrival_rate=0.08, mean_s1=5.0, mean_s2=5.0, mean_d=40.0
        ),
        expected=_c6_network_exact(lam=0.08, c=1, mean_s1=5.0, mean_s2=5.0, mean_d=40.0),
    ),
    ReductionCase(
        name="C6b_VT_OpenNet",
        base_seed=9000,
        config_kwargs=dict(
            mechanism="VT", c=4, K=1000, arrival_rate=0.30, mean_s1=5.0, mean_s2=5.0, mean_d=40.0
        ),
        expected=_c6_network_exact(lam=0.30, c=4, mean_s1=5.0, mean_s2=5.0, mean_d=40.0),
    ),
    ReductionCase(
        name="C6c_KT_OpenNet",
        base_seed=11000,
        config_kwargs=dict(
            mechanism="KT", c=4, T=1000, K=5000, arrival_rate=0.30, mean_s1=5.0, mean_s2=5.0, mean_d=40.0
        ),
        expected=_c6_network_exact(lam=0.30, c=4, mean_s1=5.0, mean_s2=5.0, mean_d=40.0),
    ),
]


def _run_reduction_task(task: Tuple[str, Dict[str, Any]]) -> Tuple[str, Dict[str, Any]]:
    case_name, cfg_kwargs = task
    cfg = SimulationConfig(**cfg_kwargs)
    res = run_simulation(cfg)
    # Strip heavy keys if any; return scalar metrics only
    return case_name, {
        "P_rej": float(res["P_rej"]),
        "X": float(res["X"]),
        "E_n": float(res["E_n"]),
        "E_r": float(res["E_r"]),
        "U": float(res["U"]),
        "E_nq": float(res["E_nq_core"] + res["E_nq_thread"]),
        "E_nq_core": float(res["E_nq_core"]),
        "E_nq_thread": float(res["E_nq_thread"]),
        "E_nio": float(res["E_nio"]),
        "conservation_ok": bool(res["conservation_ok"]),
    }


@pytest.fixture(scope="module")
def reduction_results() -> Dict[str, List[Dict[str, Any]]]:
    """Run all C1–C6c × 30 replications in parallel using one shared ProcessPoolExecutor."""
    tasks: List[Tuple[str, Dict[str, Any]]] = []
    # Schedule heaviest cases first (longest-processing-time-first) for better worker balance
    for case in reversed(REDUCTION_CASES):
        for rep in range(REDUCTION_REPS):
            kwargs = dict(case.config_kwargs)
            kwargs["end_time"] = REDUCTION_HORIZON_MS
            kwargs["warmup_time"] = REDUCTION_WARMUP_MS
            kwargs["seed"] = case.base_seed + rep
            tasks.append((case.name, kwargs))

    max_workers = min(10, max(1, (os.cpu_count() or 2) - 1))
    grouped: Dict[str, List[Dict[str, Any]]] = {case.name: [] for case in REDUCTION_CASES}
    with ProcessPoolExecutor(max_workers=max_workers) as pool:
        for case_name, summary in pool.map(_run_reduction_task, tasks, chunksize=1):
            grouped[case_name].append(summary)
    return grouped


def _check_t_ci_95(samples: List[float], target: float, label: str) -> str | None:
    arr = np.asarray(samples, dtype=np.float64)
    n = len(arr)
    assert n == REDUCTION_REPS
    mean = float(np.mean(arr))
    std = float(np.std(arr, ddof=1))
    t_crit = float(stats.t.ppf(0.975, df=n - 1))
    hw = t_crit * std / np.sqrt(n)
    lo, hi = mean - hw, mean + hw
    if not (lo <= target <= hi):
        return (
            f"{label}: expected {target:.6f} outside 95% Student's-t CI "
            f"[{lo:.6f}, {hi:.6f}] (mean={mean:.6f}, std={std:.6f}, df={n - 1})"
        )
    return None


@pytest.mark.parametrize("case", REDUCTION_CASES, ids=[c.name for c in REDUCTION_CASES])
def test_queueing_reduction_c1_to_c6c_95_ci(
    case: ReductionCase,
    reduction_results: Dict[str, List[Dict[str, Any]]],
) -> None:
    """Section 10.1 (C1–C6c): analytical expectations lie inside 30-rep 95% Student's-t CI."""
    reps = reduction_results[case.name]
    assert len(reps) == REDUCTION_REPS
    assert all(r["conservation_ok"] for r in reps)

    failures: List[str] = []
    for metric_key, expected_val in case.expected.items():
        if metric_key == "E_nq" and case.name == "C1_EL_MM1_5":
            samples = [r["E_nq_core"] for r in reps]
        else:
            samples = [r[metric_key] for r in reps]
        err = _check_t_ci_95(samples, expected_val, f"{case.name}.{metric_key}")
        if err is not None:
            failures.append(err)
    assert not failures, "\n".join(failures)


# ---------------------------------------------------------------------------
# Section 10.2: Max Saturation Rate (Table 30)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "mechanism,mean_d,expected_x,expected_u",
    [
        ("EL", 10.0, 0.1, 1.0),
        ("EL", 40.0, 0.1, 1.0),
        ("EL", 190.0, 0.1, 1.0),
        ("VT", 10.0, 0.4, 1.0),
        ("VT", 40.0, 0.4, 1.0),
        ("VT", 190.0, 0.4, 1.0),
        ("KT", 10.0, 0.4, 1.0),
        ("KT", 40.0, 0.4, 1.0),
        ("KT", 190.0, 0.16, 0.4),
    ],
)
def test_table30_overload_ceilings(
    mechanism: str,
    mean_d: float,
    expected_x: float,
    expected_u: float,
) -> None:
    """Table 30 overload ceilings: < 2% relative error for X and U across EL, KT, VT."""
    cfg = SimulationConfig(
        mechanism=mechanism,
        c=4,
        T=32,
        K=200,
        mean_s1=5.0,
        mean_s2=5.0,
        mean_d=mean_d,
        arrival_rate=1.0,
        end_time=80_000.0,
        warmup_time=10_000.0,
        seed=2026,
    )
    res = run_simulation(cfg)
    assert res["conservation_ok"] is True
    assert res["X"] == pytest.approx(expected_x, rel=0.02)
    assert res["U"] == pytest.approx(expected_u, rel=0.02)


# ---------------------------------------------------------------------------
# Section 10.3: Deterministic Hand-Trace (Table 11)
# ---------------------------------------------------------------------------


def test_table11_deterministic_hand_trace() -> None:
    """Table 11 hand-trace: exact response/wait times and request 4 REJECT for EL, VT, KT."""
    trace = [
        (0.0, 2.0, 5.0, 2.0),
        (1.0, 2.0, 5.0, 2.0),
        (2.5, 2.0, 5.0, 2.0),
        (3.0, 2.0, 5.0, 2.0),
    ]

    # EL (c=1)
    el_res = run_simulation(
        SimulationConfig(
            mechanism="EL",
            c=1,
            K=3,
            end_time=50.0,
            warmup_time=0.0,
            client_mode="trace",
            trace_requests=trace,
            check_invariants=True,
            record_traces=True,
        )
    )
    assert el_res["conservation_ok"] is True
    assert el_res["total_sent"] == 4
    assert el_res["total_completed"] == 3
    assert el_res["total_rejected"] == 1
    assert el_res["E_r"] == pytest.approx(9.833333333333334, abs=1e-9)
    assert el_res["E_w_core"] == pytest.approx(0.8333333333333334, abs=1e-9)
    assert el_res["E_w_thread"] == pytest.approx(0.0, abs=1e-12)
    el_by_id = {t["request_id"]: t for t in el_res["traces"]}
    assert el_by_id[4]["rejected"] is True
    assert [el_by_id[i]["w_core"] for i in (1, 2, 3)] == pytest.approx([0.0, 1.0, 1.5], abs=1e-9)

    # VT (c=2)
    vt_res = run_simulation(
        SimulationConfig(
            mechanism="VT",
            c=2,
            K=3,
            end_time=50.0,
            warmup_time=0.0,
            client_mode="trace",
            trace_requests=trace,
            check_invariants=True,
            record_traces=True,
        )
    )
    assert vt_res["conservation_ok"] is True
    assert vt_res["total_sent"] == 4
    assert vt_res["total_completed"] == 3
    assert vt_res["total_rejected"] == 1
    assert vt_res["E_r"] == pytest.approx(9.0, abs=1e-12)
    assert vt_res["E_w_core"] == pytest.approx(0.0, abs=1e-12)
    assert vt_res["E_w_thread"] == pytest.approx(0.0, abs=1e-12)
    vt_by_id = {t["request_id"]: t for t in vt_res["traces"]}
    assert vt_by_id[4]["rejected"] is True

    # KT (c=2, T=2)
    kt_res = run_simulation(
        SimulationConfig(
            mechanism="KT",
            c=2,
            T=2,
            K=3,
            end_time=50.0,
            warmup_time=0.0,
            client_mode="trace",
            trace_requests=trace,
            check_invariants=True,
            record_traces=True,
        )
    )
    assert kt_res["conservation_ok"] is True
    assert kt_res["total_sent"] == 4
    assert kt_res["total_completed"] == 3
    assert kt_res["total_rejected"] == 1
    assert kt_res["E_r"] == pytest.approx(11.166666666666666, abs=1e-9)
    assert kt_res["E_w_core"] == pytest.approx(0.0, abs=1e-12)
    assert kt_res["E_w_thread"] == pytest.approx(2.1666666666666665, abs=1e-9)
    kt_by_id = {t["request_id"]: t for t in kt_res["traces"]}
    assert kt_by_id[4]["rejected"] is True
    assert kt_by_id[3]["w_thread"] == pytest.approx(6.5, abs=1e-9)


# ---------------------------------------------------------------------------
# Section 10.4: Exact Conservation, State Invariants, and Per-Request Identity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mechanism", ["EL", "KT", "VT"])
@pytest.mark.parametrize("load_level", ["light", "medium", "overload"])
def test_exact_conservation_and_per_request_identity(mechanism: str, load_level: str) -> None:
    """Exact conservation, continuous state invariants, and r == w_thread + w_core + s1 + d + s2."""
    if mechanism == "EL":
        rates = {"light": 0.04, "medium": 0.09, "overload": 0.20}
    else:
        rates = {"light": 0.12, "medium": 0.30, "overload": 0.60}

    cfg = SimulationConfig(
        mechanism=mechanism,
        c=4,
        T=32 if load_level == "overload" else 200,
        K=200,
        mean_s1=5.0,
        mean_s2=5.0,
        mean_d=20.0,
        arrival_rate=rates[load_level],
        end_time=20_000.0,
        warmup_time=0.0,
        seed=777,
        check_invariants=True,
    )
    res = run_simulation(cfg)
    assert res["conservation_ok"] is True
    assert res["total_sent"] > 0
    assert res["total_completed"] > 0
    assert res["total_sent"] == (
        res["total_completed"] + res["total_rejected"] + res["final_in_server"]
    )
    assert res["max_identity_err"] < 1e-11
    if load_level == "overload":
        assert res["total_rejected"] > 0


@pytest.mark.parametrize("mechanism", ["EL", "KT", "VT"])
def test_closed_loop_conservation_and_invariants(mechanism: str) -> None:
    """Closed-loop workload preserves request conservation, invariants, and per-request identity."""
    # Case A: K >= closed_n (zero rejections)
    res_no_rej = run_simulation(
        SimulationConfig(
            mechanism=mechanism,
            c=4,
            T=20,
            K=100,
            mean_s1=5.0,
            mean_s2=5.0,
            mean_d=15.0,
            end_time=10_000.0,
            warmup_time=0.0,
            seed=314,
            client_mode="closed_loop",
            closed_n=40,
            closed_z=10.0,
            check_invariants=True,
        )
    )
    assert res_no_rej["conservation_ok"] is True
    assert res_no_rej["total_completed"] > 0
    assert res_no_rej["total_rejected"] == 0
    assert res_no_rej["max_identity_err"] < 1e-11

    # Case B: K < closed_n (exercises REJECT follow-up in closed_loop)
    res_rej = run_simulation(
        SimulationConfig(
            mechanism=mechanism,
            c=4,
            T=10,
            K=15,
            mean_s1=5.0,
            mean_s2=5.0,
            mean_d=15.0,
            end_time=10_000.0,
            warmup_time=0.0,
            seed=315,
            client_mode="closed_loop",
            closed_n=40,
            closed_z=5.0,
            check_invariants=True,
        )
    )
    assert res_rej["conservation_ok"] is True
    assert res_rej["total_completed"] > 0
    assert res_rej["total_rejected"] > 0
    assert res_rej["max_identity_err"] < 1e-11


# ---------------------------------------------------------------------------
# Section 10.5: Little's Law
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "mechanism,c,T,arrival_rate",
    [
        ("EL", 1, 200, 0.04),
        ("VT", 4, 200, 0.25),
        ("KT", 4, 1000, 0.25),
    ],
)
def test_littles_law_identity(mechanism: str, c: int, T: int, arrival_rate: float) -> None:
    """Little's Law: E[n] / (X * E[r]) lies in [0.999, 1.001]."""
    res = run_simulation(
        SimulationConfig(
            mechanism=mechanism,
            c=c,
            T=T,
            K=5000,
            mean_s1=5.0,
            mean_s2=5.0,
            mean_d=10.0,
            arrival_rate=arrival_rate,
            end_time=400_000.0,
            warmup_time=40_000.0,
            seed=999,
        )
    )
    assert res["conservation_ok"] is True
    ratio = res["E_n"] / (res["X"] * res["E_r"])
    assert 0.999 <= ratio <= 1.001, f"{mechanism}: Little's Law ratio {ratio:.6f} outside [0.999, 1.001]"


# ---------------------------------------------------------------------------
# Section 10.6: Mechanism Equivalences under CRN
# ---------------------------------------------------------------------------


def test_mechanism_equivalences_crn() -> None:
    """Exact CRN equivalence: EL == VT(c=1) and KT(T >= K) == VT."""
    keys = [
        "X",
        "E_r",
        "P_rej",
        "U",
        "E_n",
        "E_nq_core",
        "E_nio",
        "E_w_core",
        "total_sent",
        "total_completed",
        "total_rejected",
    ]

    # 1. EL == VT(c=1)
    el_res = run_simulation(
        SimulationConfig(
            mechanism="EL",
            c=1,
            K=200,
            mean_s1=5.0,
            mean_s2=5.0,
            mean_d=20.0,
            arrival_rate=0.09,
            end_time=100_000.0,
            warmup_time=10_000.0,
            seed=555,
        )
    )
    vt1_res = run_simulation(
        SimulationConfig(
            mechanism="VT",
            c=1,
            K=200,
            mean_s1=5.0,
            mean_s2=5.0,
            mean_d=20.0,
            arrival_rate=0.09,
            end_time=100_000.0,
            warmup_time=10_000.0,
            seed=555,
        )
    )
    for k in keys:
        assert el_res[k] == pytest.approx(vt1_res[k], rel=1e-12, abs=1e-12), f"EL vs VT(c=1) mismatch on {k}"
    assert el_res["E_nq_thread"] == 0.0
    assert vt1_res["E_nq_thread"] == 0.0
    assert el_res["E_w_thread"] == 0.0
    assert vt1_res["E_w_thread"] == 0.0

    # 2. KT(T >= K) == VT
    kt_res = run_simulation(
        SimulationConfig(
            mechanism="KT",
            c=4,
            T=200,
            K=200,
            mean_s1=5.0,
            mean_s2=5.0,
            mean_d=20.0,
            arrival_rate=0.35,
            end_time=100_000.0,
            warmup_time=10_000.0,
            seed=556,
        )
    )
    vt4_res = run_simulation(
        SimulationConfig(
            mechanism="VT",
            c=4,
            K=200,
            mean_s1=5.0,
            mean_s2=5.0,
            mean_d=20.0,
            arrival_rate=0.35,
            end_time=100_000.0,
            warmup_time=10_000.0,
            seed=556,
        )
    )
    for k in keys:
        assert kt_res[k] == pytest.approx(vt4_res[k], rel=1e-12, abs=1e-12), f"KT(T>=K) vs VT mismatch on {k}"
    assert kt_res["E_nq_thread"] == 0.0
    assert kt_res["E_w_thread"] == 0.0


# ---------------------------------------------------------------------------
# Section 10.7: Two-Dispatcher Parity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mechanism", ["EL", "KT", "VT"])
def test_dispatcher_parity_sequential_vs_distributed(mechanism: str) -> None:
    """sequential and distributed_sequential dispatchers produce identical metrics under same seed."""
    seq_res = run_simulation(
        SimulationConfig(
            mechanism=mechanism,
            c=4,
            T=100,
            K=500,
            mean_s1=5.0,
            mean_s2=5.0,
            mean_d=20.0,
            arrival_rate=0.15 if mechanism != "EL" else 0.08,
            end_time=50_000.0,
            warmup_time=5_000.0,
            seed=1234,
            dispatcher="sequential",
            check_invariants=True,
        )
    )
    dist_res = run_simulation(
        SimulationConfig(
            mechanism=mechanism,
            c=4,
            T=100,
            K=500,
            mean_s1=5.0,
            mean_s2=5.0,
            mean_d=20.0,
            arrival_rate=0.15 if mechanism != "EL" else 0.08,
            end_time=50_000.0,
            warmup_time=5_000.0,
            seed=1234,
            dispatcher="distributed_sequential",
            check_invariants=True,
        )
    )
    for k in (
        "total_sent",
        "total_completed",
        "total_rejected",
        "completed_in_window",
        "X",
        "E_r",
        "P_rej",
        "U",
        "E_n",
        "E_nq_core",
        "E_nq_thread",
        "E_nio",
        "E_w_core",
        "E_w_thread",
    ):
        assert seq_res[k] == pytest.approx(dist_res[k], rel=1e-12, abs=1e-12), (
            f"{mechanism} dispatcher parity mismatch on {k}"
        )
