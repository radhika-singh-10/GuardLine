# SPDX-License-Identifier: Apache-2.0
"""Ports implemented by external adapters."""

from collections.abc import Sequence
from typing import Protocol

from wardline.core.models import Completion, Message, Route, RunContext, Verdict


class LLMClient(Protocol):
    async def complete(self, messages: Sequence[Message], route: Route) -> Completion: ...
    async def count_tokens(self, text: str, model: str) -> int: ...


class Guard(Protocol):
    async def check(self, text: str, context: RunContext) -> Verdict: ...


class BudgetStore(Protocol):
    def reserve(
        self,
        run_id: str,
        user_id: str,
        request_id: str,
        amount: int,
        request_limit: int,
        run_limit: int,
        day_limit: int,
    ) -> bool: ...
    def settle(self, request_id: str, actual: int) -> None: ...


class RunStore(BudgetStore, Protocol):
    def append_event(self, run_id: str, event_type: str, payload: dict[str, object]) -> None: ...
    def events(self, run_id: str) -> list[dict[str, object]]: ...
    def claim_idempotency(
        self, key: str, fingerprint: str
    ) -> tuple[str, dict[str, object] | None]: ...
    def complete_idempotency(self, key: str, response: dict[str, object]) -> None: ...
    def fail_idempotency(self, key: str) -> None: ...
