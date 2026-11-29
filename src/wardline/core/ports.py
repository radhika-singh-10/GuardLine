# SPDX-License-Identifier: Apache-2.0
"""Ports implemented by external adapters and use-case compositions."""

from collections.abc import Sequence
from typing import Any, Protocol

from wardline.core.models import (
    Completion,
    Message,
    OrchestrationResult,
    Route,
    RunContext,
    ToolRequest,
    ToolResponse,
    Verdict,
)


class LLMClient(Protocol):
    async def complete(self, messages: Sequence[Message], route: Route) -> Completion: ...
    async def count_tokens(self, text: str, model: str) -> int: ...


class Guard(Protocol):
    async def check(self, text: str, context: RunContext) -> Verdict: ...


class Tool(Protocol):
    async def run(self, request: ToolRequest) -> ToolResponse: ...


class AgentModel(Protocol):
    async def complete_agent(
        self,
        *,
        messages: Sequence[Message],
        role: str,
        max_tokens: int,
        response_schema: dict[str, Any],
        context: RunContext,
    ) -> Completion: ...
    async def count_agent_tokens(self, text: str, role: str, context: RunContext) -> int: ...


class ToolInvoker(Protocol):
    async def invoke(
        self, name: str, arguments: dict[str, Any], context: RunContext
    ) -> ToolResponse: ...
    def descriptions(self) -> list[dict[str, Any]]: ...


class ContentScreener(Protocol):
    async def screen_untrusted(self, text: str, context: RunContext, checkpoint: str) -> str: ...


class RagSearcher(Protocol):
    async def search(
        self,
        query: str,
        *,
        filters: dict[str, str] | None = None,
        top_k: int = 5,
        mode: str = "hybrid",
    ) -> Any: ...


class AgentLoop(Protocol):
    async def run(
        self, messages: Sequence[Message], context: RunContext, max_tokens: int
    ) -> OrchestrationResult: ...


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
