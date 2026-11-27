# SPDX-License-Identifier: Apache-2.0
"""Role-to-pool routing and per-call caps."""

from typing import Any

from wardline.core.errors import WardlineError
from wardline.core.models import Route

ROLE_CONFIG: dict[str, tuple[str, str, int, float]] = {
    "orchestrator": ("main-e4b", "orchestrator", 1024, 30),
    "tool:coder": ("main-e4b", "coder", 2048, 60),
    "tool:analyst": ("main-e4b", "analyst", 1536, 45),
    "tool:writer": ("main-e4b", "writer", 2048, 60),
    "tool:search": ("main-e4b", "search", 1024, 45),
    "judge": ("judge", "", 512, 60),
}


class RoleRouter:
    def __init__(self, models: dict[str, str]) -> None:
        self._models = models

    def route(
        self,
        role: str,
        requested_tokens: int,
        run_remaining: int,
        json_schema: dict[str, Any] | None = None,
    ) -> Route:
        if role == "guard":
            return Route(
                "guard-e2b",
                self._models.get("guard-e2b", "guard-e2b"),
                "guard-e2b",
                min(8, requested_tokens, run_remaining),
                0.5,
            )
        if role not in ROLE_CONFIG:
            raise WardlineError("Unknown model role")
        pool, adapter, cap, timeout = ROLE_CONFIG[role]
        return Route(
            pool,
            self._models.get(pool, pool),
            adapter or None,
            max(1, min(requested_tokens, cap, run_remaining)),
            timeout,
            json_schema,
        )
