# SPDX-License-Identifier: Apache-2.0
"""Constrained-label guard calls routed to the configured Gemma adapters."""

import asyncio
import hashlib
import json

from wardline.cache import TTLCache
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
        cache: TTLCache | None = None,
        rules_version: str | None = None,
        max_tokens: int = 8,
        token_cache: TTLCache | None = None,
        token_cache_version: str | None = None,
    ) -> None:
        self._llm = llm
        self._router = router
        self._models = models
        self._timeout = timeout_seconds
        self._cache = cache
        self._rules_version = rules_version or "unspecified"
        self._max_tokens = min(8, max(1, max_tokens))
        self._token_cache = token_cache
        self._token_cache_version = token_cache_version or "unspecified"

    async def check(self, text: str, context: RunContext) -> Verdict:
        cache = self._cache
        cache_key: str | None = None
        try:
            normalized = text.replace("\r\n", "\n").replace("\r", "\n")
            async with asyncio.timeout(self._timeout):
                tokens = await self._count_tokens(text, context)
            selected = self._router.route(tokens)
            if cache is not None and not context.metadata.get("cache_disabled"):
                cache_key = cache.key(
                    context.user_id,
                    hashlib.sha256(normalized.encode()).hexdigest(),
                    selected.adapter,
                    self._models.get(selected.pool, selected.adapter),
                    self._rules_version,
                    context.strict_mode,
                )
                cached = cache.get(cache_key)
                if isinstance(cached, Verdict):
                    return cached
            try:
                label = await self._call(text, selected.pool, selected.adapter)
            except Exception:
                if selected.adapter != "guard-e2b":
                    raise
                # E2B outages and timeouts fall back to the larger E4B guard.
                label = await self._call(text, "main-e4b", "guard-e4b")
                verdict = decide(label, strict=context.strict_mode, route="guard-e4b")
                self._save(cache_key, verdict)
                return verdict
            if (
                selected.adapter == "guard-e2b"
                and label is VerdictLabel.UNSAFE
                and not context.strict_mode
            ):
                confirmation = await self._call(text, "main-e4b", "guard-e4b")
                if confirmation is VerdictLabel.UNSAFE:
                    verdict = Verdict(
                        VerdictLabel.UNSAFE,
                        Action.BLOCK,
                        "unsafe_content",
                        "E2B unsafe verdict confirmed by E4B",
                    )
                    self._save(cache_key, verdict)
                    return verdict
                verdict = Verdict(
                    VerdictLabel.UNSAFE,
                    Action.FLAG,
                    "guard_disagreement",
                    "E2B and E4B guard verdicts disagree",
                    True,
                )
                self._save(cache_key, verdict)
                return verdict
            verdict = decide(label, strict=context.strict_mode, route=selected.adapter)
            self._save(cache_key, verdict)
            return verdict
        except Exception:
            # Safety model failures are always fail-closed, including non-strict mode.
            return Verdict(
                VerdictLabel.UNKNOWN, Action.BLOCK, "guard_unavailable", "Safety guard failed"
            )

    def _save(self, key: str | None, verdict: Verdict) -> None:
        if key and self._cache and verdict.label in {VerdictLabel.SAFE, VerdictLabel.UNSAFE}:
            self._cache.set(key, verdict)

    async def _count_tokens(self, text: str, context: RunContext) -> int:
        cache = self._token_cache
        key = None
        if cache and not context.metadata.get("cache_disabled"):
            key = cache.key(
                context.user_id,
                "main-e4b",
                self._token_cache_version,
                hashlib.sha256(text.encode("utf-8")).hexdigest(),
            )
            cached = cache.get(key)
            if isinstance(cached, int):
                return cached
        count = await self._llm.count_tokens(text, "main-e4b")
        if key and cache:
            cache.set(key, count)
        return count

    async def _call(self, text: str, pool: str, adapter: str) -> VerdictLabel:
        route = Route(
            pool, self._models.get(pool, adapter), adapter, self._max_tokens, self._timeout
        )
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
