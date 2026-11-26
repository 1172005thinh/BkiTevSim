# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitEvsim - System Performance Evaluation Simulation (CO3007)
#
"""
Asynchronous runtime DES models and shared contracts for BkitEvsim.

Exports data models, base Logical Processes, concrete runtime models
(Node.js, Bun, Java Loom), preset configurations, and ``create_runtime_lp``.
"""
from __future__ import annotations

from typing import Callable, Dict, Optional, Tuple, Type

from .base import (
    AsyncRuntimeCoAdapter,
    AsyncRuntimeLP,
    RuntimeEventType,
    WorkloadGeneratorLP,
    WorkloadSpec,
)
from .bun import BunRuntimeLP
from .java_loom import JavaLoomRuntimeLP
from .models import (
    MetricsCollector,
    RequestSpec,
    RuntimeConfig,
    bun_default_config,
    java_loom_default_config,
    nodejs_default_config,
)
from .nodejs import NodeJSRuntimeLP

_RUNTIME_ALIASES: Dict[str, str] = {
    "node": "nodejs",
    "node.js": "nodejs",
    "nodejs": "nodejs",
    "bun": "bun",
    "loom": "java_loom",
    "java_loom": "java_loom",
    "javaloom": "java_loom",
}

_RUNTIME_REGISTRY: Dict[str, Tuple[Type[AsyncRuntimeLP], Callable[..., RuntimeConfig]]] = {
    "nodejs": (NodeJSRuntimeLP, nodejs_default_config),
    "bun": (BunRuntimeLP, bun_default_config),
    "java_loom": (JavaLoomRuntimeLP, java_loom_default_config),
}


def create_runtime_lp(
    runtime_name: str,
    lp_id: int,
    config: Optional[RuntimeConfig] = None,
    next_lp_id: Optional[int] = None,
) -> AsyncRuntimeLP:
    """Instantiate a concrete AsyncRuntimeLP for ``runtime_name``.

    Args:
        runtime_name: Target runtime (``"nodejs"``, ``"bun"``, or ``"java_loom"``).
        lp_id: Logical Process identifier for the runtime instance.
        config: Optional ``RuntimeConfig``; uses the runtime's default preset if omitted.
        next_lp_id: Optional downstream LP ID for ``STAGE_EXIT`` forwarding.

    Returns:
        Configured ``AsyncRuntimeLP`` instance.

    Raises:
        ValueError: If ``runtime_name`` is not a recognized runtime identifier.
    """
    normalized = runtime_name.strip().lower().replace("-", "_").replace(" ", "_")
    canonical = _RUNTIME_ALIASES.get(normalized)
    if canonical is None or canonical not in _RUNTIME_REGISTRY:
        supported = ", ".join(sorted(_RUNTIME_REGISTRY.keys()))
        raise ValueError(f"Unknown runtime '{runtime_name}'. Supported: {supported}")

    lp_cls, default_factory = _RUNTIME_REGISTRY[canonical]
    effective_config = config if config is not None else default_factory()
    return lp_cls(lp_id=lp_id, config=effective_config, next_lp_id=next_lp_id)


__all__ = [
    "RequestSpec",
    "RuntimeConfig",
    "MetricsCollector",
    "nodejs_default_config",
    "bun_default_config",
    "java_loom_default_config",
    "RuntimeEventType",
    "WorkloadSpec",
    "WorkloadGeneratorLP",
    "AsyncRuntimeLP",
    "AsyncRuntimeCoAdapter",
    "NodeJSRuntimeLP",
    "BunRuntimeLP",
    "JavaLoomRuntimeLP",
    "create_runtime_lp",
]
