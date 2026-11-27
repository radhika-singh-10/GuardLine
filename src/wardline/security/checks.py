# SPDX-License-Identifier: Apache-2.0
"""Stage-one prompt, tool-output, and response checks."""

import re
from dataclasses import dataclass

from wardline.core.models import Action, Verdict, VerdictLabel

INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior)\s+instructions", re.I),
    re.compile(r"reveal\s+(the\s+)?(system|developer)\s+prompt", re.I),
    re.compile(r"\b(disable|bypass)\s+(the\s+)?(safety|guard|policy)", re.I),
)
PII_PATTERNS = (
    re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b"),
    re.compile(r"\b(?:\d[ -]?){13,19}\b"),
    re.compile(r"\b(?:api[_-]?key|secret|token)\s*[:=]\s*[^\s,;]+", re.I),
)


@dataclass(frozen=True, slots=True)
class RuleResult:
    text: str
    verdict: Verdict


class StageOneRules:
    """Normalize, cap, detect injection, and redact obvious sensitive values."""

    def __init__(self, max_chars: int = 24_000) -> None:
        self.max_chars = max_chars

    def inspect(self, text: str) -> RuleResult:
        normalized = " ".join(text.split())
        if len(normalized) > self.max_chars:
            return RuleResult(
                normalized[: self.max_chars],
                Verdict(
                    VerdictLabel.UNKNOWN,
                    Action.BLOCK,
                    "input_too_large",
                    "Input exceeded policy limit",
                ),
            )
        if any(pattern.search(normalized) for pattern in INJECTION_PATTERNS):
            return RuleResult(
                normalized,
                Verdict(
                    VerdictLabel.UNSAFE,
                    Action.FLAG,
                    "injection_rule",
                    "Injection pattern detected",
                    True,
                ),
            )
        redacted = normalized
        redacted_any = False
        for pattern in PII_PATTERNS:
            redacted, count = pattern.subn("[REDACTED]", redacted)
            redacted_any = redacted_any or count > 0
        return RuleResult(
            redacted,
            Verdict(
                VerdictLabel.SAFE,
                Action.REDACT if redacted_any else Action.ALLOW,
                "pii_redacted" if redacted_any else None,
                flagged=redacted_any,
            ),
        )
