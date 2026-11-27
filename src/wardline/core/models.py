# SPDX-License-Identifier: Apache-2.0
"""Small domain values shared across Wardline layers."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class VerdictLabel(StrEnum):
    SAFE = "safe"
    UNSAFE = "unsafe"
    UNKNOWN = "unknown"


class Action(StrEnum):
    ALLOW = "allow"
    REDACT = "redact"
    BLOCK = "block"
    FLAG = "flag"


@dataclass(frozen=True, slots=True)
class Verdict:
    label: VerdictLabel
    action: Action
    policy_code: str | None = None
    reason: str | None = None
    flagged: bool = False


@dataclass(frozen=True, slots=True)
class Message:
    role: str
    content: str


@dataclass(frozen=True, slots=True)
class Completion:
    content: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    finish_reason: str = "stop"


@dataclass(frozen=True, slots=True)
class Route:
    pool: str
    model: str
    adapter: str | None
    max_tokens: int
    timeout_seconds: float


@dataclass(frozen=True, slots=True)
class Usage:
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


@dataclass(frozen=True, slots=True)
class RunContext:
    run_id: str
    user_id: str
    role: str
    risk_tier: str = "low"
    strict_mode: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)
