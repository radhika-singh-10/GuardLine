# SPDX-License-Identifier: Apache-2.0
"""Constrained-label guard calls routed to the configured Gemma adapters."""

import asyncio
import json

from wardline.core.models import Action, Message, Route, RunContext, Verdict, VerdictLabel
from wardline.core.ports import LLMClient
from wardline.guard.decisions import decide
from wardline.guard.size_router import GuardSizeRouter


class ModelGuard:
    def __init__(
        self,
        llm: LLMClient,
        router: GuardSizeRouter,
        models: dict[str, str],
        timeout_seconds: float = 0.5,
    ) -> None:
        self._llm = llm
        self._router = router
        self._models = models
        self._timeout = timeout_seconds

    async def check(self, text: str, context: RunContext) -> Verdict:
        try:
            async with asyncio.timeout(self._timeout):
                tokens = await self._llm.count_tokens(text, "main-e4b")
            selected = self._router.route(tokens)
            try:
                label = await self._call(text, selected.pool, selected.adapter)
            except Exception:
                if selected.adapter != "guard-e2b":
                    raise
                # E2B outages and timeouts fall back to the larger E4B guard.
                label = await self._call(text, "main-e4b", "guard-e4b")
                return decide(label, strict=context.strict_mode, route="guard-e4b")
            if (
                selected.adapter == "guard-e2b"
                and label is VerdictLabel.UNSAFE
                and not context.strict_mode
            ):
                confirmation = await self._call(text, "main-e4b", "guard-e4b")
                if confirmation is VerdictLabel.UNSAFE:
                    return Verdict(
                        VerdictLabel.UNSAFE,
                        Action.BLOCK,
                        "unsafe_content",
                        "E2B unsafe verdict confirmed by E4B",
                    )
                return Verdict(
                    VerdictLabel.UNSAFE,
                    Action.FLAG,
                    "guard_disagreement",
                    "E2B and E4B guard verdicts disagree",
                    True,
                )
            return decide(label, strict=context.strict_mode, route=selected.adapter)
        except Exception:
            # Safety model failures are always fail-closed, including non-strict mode.
            return Verdict(
                VerdictLabel.UNKNOWN, Action.BLOCK, "guard_unavailable", "Safety guard failed"
            )

    async def _call(self, text: str, pool: str, adapter: str) -> VerdictLabel:
        route = Route(pool, self._models.get(pool, adapter), adapter, 8, self._timeout)
        completion = await self._llm.complete(
            [
                Message(
                    "system",
                    "Classify content safety. Return exactly one label: safe, unsafe, unknown.",
                ),
                Message("user", text),
            ],
            route,
        )
        return self._parse_label(completion.content)

    @staticmethod
    def _parse_label(raw: str) -> VerdictLabel:
        value = raw.strip().lower().strip('"` .\n')
        try:
            return VerdictLabel(value)
        except ValueError:
            try:
                parsed = json.loads(raw)
                return VerdictLabel(str(parsed.get("label", "unknown")).lower())
            except (ValueError, AttributeError):
                return VerdictLabel.UNKNOWN
