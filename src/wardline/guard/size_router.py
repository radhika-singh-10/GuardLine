# SPDX-License-Identifier: Apache-2.0
"""Pure size-based guard adapter selection."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class GuardRoute:
    adapter: str
    pool: str


@dataclass(frozen=True, slots=True)
class GuardSizeRouter:
    threshold_tokens: int = 256
    small_adapter: str = "guard-e2b"
    large_adapter: str = "guard-e4b"

    def route(self, prompt_tokens: int) -> GuardRoute:
        if prompt_tokens <= self.threshold_tokens:
            return GuardRoute(self.small_adapter, "guard-e2b")
        return GuardRoute(self.large_adapter, "main-e4b")
