# SPDX-License-Identifier: Apache-2.0
"""Typed application failures."""


class WardlineError(Exception):
    """Base error safe to translate at the API boundary."""


class BudgetExceeded(WardlineError):
    """A request cannot reserve its estimated token usage."""


class GuardUnavailable(WardlineError):
    """Safety model is unavailable and the request must fail closed."""


class PolicyBlocked(WardlineError):
    """A request was blocked by policy."""


class UpstreamUnavailable(WardlineError):
    """Configured model pool is unavailable."""


class RateLimited(WardlineError):
    """The user has exhausted the gateway token bucket."""


class IdempotencyConflict(WardlineError):
    """An idempotency key was reused with different input or is still running."""


class StorageUnavailable(WardlineError):
    """Local SQLite could not safely persist a budget or event."""


class PoolSaturated(WardlineError):
    """A pool has no free slot and its bounded queue is full."""


class ToolExecutionError(WardlineError):
    """A single-turn tool failed or returned an invalid contract."""


class OrchestrationError(WardlineError):
    """The orchestrator emitted an invalid or unserviceable step."""
