# SPDX-License-Identifier: Apache-2.0
"""Gateway use case: auth is at the API edge; this class owns guard and budgets."""

import hashlib
import json
import time
import uuid
from collections.abc import Sequence
from typing import cast

from wardline.cache import TTLCache
from wardline.core.errors import BudgetExceeded, IdempotencyConflict, PolicyBlocked, RateLimited
from wardline.core.models import Action, Completion, Message, RunContext
from wardline.core.ports import AgentLoop, Guard, LLMClient, RunStore
from wardline.gateway.rate_limit import TokenBucketLimiter
from wardline.gateway.routing import RoleRouter
from wardline.security.checks import StageOneRules


class GatewayService:
    def __init__(
        self,
        llm: LLMClient,
        guard: Guard,
        store: RunStore,
        router: RoleRouter,
        limits: dict[str, int],
        token_cache: TTLCache | None = None,
        token_cache_version: str | None = None,
    ) -> None:
        self._llm, self._guard, self._store, self._router = llm, guard, store, router
        self._limits = limits
        self._token_cache = token_cache
        self._token_cache_version = token_cache_version or "unspecified"
        self._orchestrator: AgentLoop | None = None
        self._rules = StageOneRules(limits.get("max_input_chars", 24000))
        capacity = limits.get("rate_limit_capacity", 60)
        self._rate_limiter = TokenBucketLimiter(
            capacity, limits.get("rate_limit_refill_per_second", 1.0)
        )

    async def complete(
        self,
        *,
        messages: Sequence[Message],
        run_id: str,
        user_id: str,
        role: str,
        max_tokens: int,
        context: RunContext | None = None,
        idempotency_key: str | None = None,
        response_schema: dict[str, object] | None = None,
    ) -> tuple[str, str, dict[str, int]]:
        if idempotency_key is not None:
            if not 1 <= len(idempotency_key) <= 128:
                raise IdempotencyConflict("Invalid idempotency key")
            stable_key = hashlib.sha256(idempotency_key.encode()).hexdigest()
            fingerprint = hashlib.sha256(
                json.dumps(
                    {
                        "run_id": run_id,
                        "user_id": user_id,
                        "role": role,
                        "max_tokens": max_tokens,
                        "messages": [{"role": m.role, "content": m.content} for m in messages],
                    },
                    sort_keys=True,
                ).encode()
            ).hexdigest()
            state, cached = self._store.claim_idempotency(stable_key, fingerprint)
            if state == "cached" and cached is not None:
                return (
                    str(cached["content"]),
                    str(cached["model"]),
                    {k: int(v) for k, v in cast(dict[str, int], cached["usage"]).items()},
                )
            if state != "new":
                raise IdempotencyConflict(
                    "Idempotency key is already in use or has different input"
                )
            try:
                result = await self._complete_request(
                    messages=messages,
                    run_id=run_id,
                    user_id=user_id,
                    role=role,
                    max_tokens=max_tokens,
                    context=context,
                    response_schema=response_schema,
                )
                self._store.complete_idempotency(
                    stable_key, {"content": result[0], "model": result[1], "usage": result[2]}
                )
                return result
            except Exception:
                self._store.fail_idempotency(stable_key)
                raise
        return await self._complete_request(
            messages=messages,
            run_id=run_id,
            user_id=user_id,
            role=role,
            max_tokens=max_tokens,
            context=context,
            response_schema=response_schema,
        )

    def set_orchestrator(self, orchestrator: AgentLoop) -> None:
        self._orchestrator = orchestrator

    async def complete_agent(
        self,
        *,
        messages: Sequence[Message],
        role: str,
        max_tokens: int,
        response_schema: dict[str, object],
        context: RunContext,
    ) -> Completion:
        internal_context = RunContext(
            context.run_id,
            context.user_id,
            role,
            context.risk_tier,
            context.strict_mode,
            {**context.metadata, "agent_model_call": True},
        )
        content, model, usage = await self._complete_request(
            messages=messages,
            run_id=context.run_id,
            user_id=context.user_id,
            role=role,
            max_tokens=max_tokens,
            context=internal_context,
            response_schema=response_schema,
        )
        return Completion(content, model, usage["prompt_tokens"], usage["completion_tokens"])

    async def count_agent_tokens(self, text: str, role: str, context: RunContext) -> int:
        route = self._router.route(role, 512, self._limits["run_tokens"])
        return await self._count_tokens(text, route.pool, context)

    async def _complete_request(
        self,
        *,
        messages: Sequence[Message],
        run_id: str,
        user_id: str,
        role: str,
        max_tokens: int,
        context: RunContext | None,
        response_schema: dict[str, object] | None = None,
    ) -> tuple[str, str, dict[str, int]]:
        if not messages:
            raise ValueError("At least one message is required")
        if not self._rate_limiter.consume(user_id):
            raise RateLimited("Rate limit exceeded")
        request_id = str(uuid.uuid4())
        started = time.perf_counter()
        context = context or RunContext(run_id=run_id, user_id=user_id, role=role)
        original = "\n".join(message.content for message in messages)
        inspected = self._rules.inspect(original)
        if inspected.verdict.action is Action.BLOCK:
            self._event(
                run_id,
                "security",
                {"checkpoint": "input", "code": inspected.verdict.policy_code, "action": "block"},
            )
            raise PolicyBlocked(inspected.verdict.policy_code or "input_blocked")
        sanitized_messages = [Message(m.role, self._replace_pii(m.content)) for m in messages]
        if role not in {"guard", "judge"}:
            verdict = await self._guard.check(
                "\n".join(m.content for m in sanitized_messages), context
            )
            self._event(
                run_id,
                "guard",
                {
                    "checkpoint": "user_input",
                    "verdict": verdict.label.value,
                    "action": verdict.action.value,
                    "policy_code": verdict.policy_code,
                },
            )
            if verdict.policy_code == "guard_unavailable":
                from wardline.core.errors import UpstreamUnavailable

                raise UpstreamUnavailable("Safety guard unavailable")
            if verdict.action is Action.BLOCK:
                raise PolicyBlocked(verdict.policy_code or "unsafe_input")
        if (
            role == "orchestrator"
            and self._orchestrator is not None
            and not context.metadata.get("agent_model_call")
        ):
            result = await self._orchestrator.run(sanitized_messages, context, max_tokens)
            return result.content, result.model, result.usage
        model = self._router.route(role, max_tokens, self._limits["run_tokens"], response_schema)
        prompt = "\n".join(m.content for m in sanitized_messages)
        prompt_tokens = await self._count_tokens(prompt, model.pool, context)
        reserve = prompt_tokens + model.max_tokens
        if not self._store.reserve(
            run_id,
            user_id,
            request_id,
            reserve,
            self._limits["request_tokens"],
            self._limits["run_tokens"],
            self._limits["day_tokens"],
        ):
            raise BudgetExceeded("Token budget exceeded")
        try:
            completion = await self._llm.complete(sanitized_messages, model)
            actual_prompt = completion.prompt_tokens or prompt_tokens
            actual_completion = completion.completion_tokens or await self._count_tokens(
                completion.content, model.pool, context
            )
            actual = actual_prompt + actual_completion
            self._store.settle(request_id, actual)
            output = self._rules.inspect(completion.content)
            if output.verdict.action is Action.BLOCK:
                raise PolicyBlocked(output.verdict.policy_code or "unsafe_output")
            output_verdict = await self._guard.check(output.text, context)
            self._event(
                run_id,
                "guard",
                {
                    "checkpoint": "final_answer",
                    "verdict": output_verdict.label.value,
                    "action": output_verdict.action.value,
                    "policy_code": output_verdict.policy_code,
                },
            )
            if output_verdict.policy_code == "guard_unavailable":
                from wardline.core.errors import UpstreamUnavailable

                raise UpstreamUnavailable("Safety guard unavailable")
            if output_verdict.action is Action.BLOCK:
                raise PolicyBlocked(output_verdict.policy_code or "unsafe_output")
            usage = {
                "prompt_tokens": actual_prompt,
                "completion_tokens": actual_completion,
                "total_tokens": actual,
            }
            self._event(
                run_id,
                "model_call",
                {
                    "role": role,
                    "model": completion.model,
                    "adapter": model.adapter,
                    **usage,
                    "latency_ms": round((time.perf_counter() - started) * 1000),
                    "cache_n": completion.cache_n,
                    "token_cache_hits": (self._token_cache.stats.hits if self._token_cache else 0),
                    "tokens_saved": (
                        self._token_cache.stats.tokens_saved if self._token_cache else 0
                    ),
                },
            )
            return output.text, completion.model, usage
        except Exception:
            # Keep the reservation on failure for conservative accounting.
            raise

    async def screen_untrusted(self, text: str, context: RunContext, checkpoint: str) -> str:
        inspected = self._rules.inspect(text)
        if inspected.verdict.action is Action.BLOCK:
            self._event(
                context.run_id,
                "security",
                {
                    "checkpoint": checkpoint,
                    "code": inspected.verdict.policy_code,
                    "action": "block",
                },
            )
            raise PolicyBlocked(inspected.verdict.policy_code or "untrusted_content_blocked")
        clean = self._replace_pii(inspected.text)
        verdict = await self._guard.check(clean, context)
        self._event(
            context.run_id,
            "guard",
            {
                "checkpoint": checkpoint,
                "verdict": verdict.label.value,
                "action": verdict.action.value,
                "policy_code": verdict.policy_code,
            },
        )
        if verdict.policy_code == "guard_unavailable":
            from wardline.core.errors import UpstreamUnavailable

            raise UpstreamUnavailable("Safety guard unavailable")
        if verdict.action is Action.BLOCK:
            raise PolicyBlocked(verdict.policy_code or "untrusted_content_blocked")
        return clean

    async def _count_tokens(self, text: str, model: str, context: RunContext) -> int:
        cache = self._token_cache
        key = None
        if cache and not context.metadata.get("cache_disabled"):
            normalized_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
            key = cache.key(context.user_id, model, self._token_cache_version, normalized_hash)
            cached = cache.get(key)
            if isinstance(cached, int):
                return cached
        count = await self._llm.count_tokens(text, model)
        if key and cache:
            cache.set(key, count)
        return count

    @staticmethod
    def _replace_pii(text: str) -> str:
        from wardline.security.checks import PII_PATTERNS

        for pattern in PII_PATTERNS:
            text = pattern.sub("[REDACTED]", text)
        return text

    def _event(self, run_id: str, event: str, payload: dict[str, object]) -> None:
        self._store.append_event(run_id, event, payload)
