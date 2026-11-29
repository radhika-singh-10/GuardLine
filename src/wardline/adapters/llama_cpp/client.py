# SPDX-License-Identifier: Apache-2.0
"""HTTP adapter for llama.cpp's OpenAI-compatible server and tokenizer."""

import asyncio
import time
from collections.abc import Sequence
from typing import Any

import httpx

from wardline.core.errors import PoolSaturated, UpstreamUnavailable
from wardline.core.models import Completion, Message, Route


class LlamaCppClient:
    def __init__(
        self,
        base_urls: dict[str, str],
        lora_ids: dict[str, dict[str, int]],
        *,
        cache_prompt: bool = True,
        cache_prompt_with_lora: bool = False,
    ) -> None:
        self._base_urls = base_urls
        self._lora_ids = lora_ids
        self._cache_prompt = cache_prompt
        self._cache_prompt_with_lora = cache_prompt_with_lora
        self._failures: dict[str, int] = {}
        self._open_until: dict[str, float] = {}
        self._slots: dict[str, asyncio.Semaphore] = {}
        self._slot_count = 1
        self._queue_depth = 4
        self._queued: dict[str, int] = {}
        self._active: dict[str, int] = {}
        self._queue_locks: dict[str, asyncio.Lock] = {}
        self._client = httpx.AsyncClient(timeout=60.0)

    def configure_admission(self, slots: int, queue_depth: int) -> None:
        if slots < 1 or queue_depth < 0:
            raise ValueError("Pool slots must be positive and queue depth cannot be negative")
        self._slot_count = slots
        self._queue_depth = queue_depth

    async def _acquire_pool(self, pool: str) -> asyncio.Semaphore:
        lock = self._queue_locks.setdefault(pool, asyncio.Lock())
        async with lock:
            semaphore = self._slots.setdefault(pool, asyncio.Semaphore(self._slot_count))
            active = self._active.get(pool, 0)
            queued = self._queued.get(pool, 0)
            if active + queued >= self._slot_count + self._queue_depth:
                raise PoolSaturated
            self._queued[pool] = queued + 1
        acquired = False
        counted = True
        try:
            await semaphore.acquire()
            acquired = True
            async with lock:
                self._queued[pool] -= 1
                self._active[pool] = self._active.get(pool, 0) + 1
                counted = False
            return semaphore
        except BaseException:
            if counted:
                async with lock:
                    self._queued[pool] -= 1
            if acquired:
                semaphore.release()
            raise

    async def _release_pool(self, pool: str, semaphore: asyncio.Semaphore) -> None:
        lock = self._queue_locks[pool]
        async with lock:
            self._active[pool] -= 1
        semaphore.release()

    async def complete(self, messages: Sequence[Message], route: Route) -> Completion:
        base = self._base_urls.get(route.pool)
        if not base:
            raise UpstreamUnavailable(f"No llama-server URL configured for {route.pool}")
        self._check_breaker(route.pool)
        semaphore = await self._acquire_pool(route.pool)
        try:
            response = await self._client.post(
                f"{base.rstrip('/')}/v1/chat/completions",
                json={
                    "model": route.model,
                    "messages": [{"role": m.role, "content": m.content} for m in messages],
                    "max_tokens": route.max_tokens,
                    "temperature": 0,
                    "cache_prompt": (
                        route.cache_prompt
                        and self._cache_prompt
                        and (route.adapter is None or self._cache_prompt_with_lora)
                    ),
                    **self._response_schema(route),
                    **self._lora_parameter(route),
                    **(
                        {"grammar": 'root ::= "safe" | "unsafe" | "unknown"'}
                        if route.adapter in {"guard-e2b", "guard-e4b"}
                        else {}
                    ),
                },
                timeout=route.timeout_seconds,
            )
            response.raise_for_status()
            self._record_success(route.pool)
            payload: dict[str, Any] = response.json()
            choice = payload["choices"][0]
            usage = payload.get("usage", {})
            timings = payload.get("timings", {})
            return Completion(
                content=str(choice["message"]["content"]),
                model=str(payload.get("model", route.model)),
                prompt_tokens=int(usage.get("prompt_tokens", 0)),
                completion_tokens=int(usage.get("completion_tokens", 0)),
                finish_reason=str(choice.get("finish_reason", "stop")),
                cache_n=int(timings.get("cache_n", 0)) if isinstance(timings, dict) else 0,
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code >= 500:
                self._record_failure(route.pool)
            raise UpstreamUnavailable("llama-server request failed") from exc
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            self._record_failure(route.pool)
            raise UpstreamUnavailable("llama-server request failed") from exc
        finally:
            await self._release_pool(route.pool, semaphore)

    @staticmethod
    def _response_schema(route: Route) -> dict[str, Any]:
        if route.json_schema is None:
            return {}
        return {"response_format": {"type": "json_schema", "schema": route.json_schema}}

    def _lora_parameter(self, route: Route) -> dict[str, list[dict[str, int | float]]]:
        if route.adapter is None:
            return {}
        adapter_id = self._lora_ids.get(route.pool, {}).get(route.adapter)
        if adapter_id is None:
            raise UpstreamUnavailable(f"No LoRA id configured for {route.pool}/{route.adapter}")
        return {"lora": [{"id": adapter_id, "scale": 1.0}]}

    async def count_tokens(self, text: str, model: str) -> int:
        # Tokenizer endpoint is model/pool specific; choose the configured tokenizer pool.
        base = self._base_urls.get(model) or self._base_urls.get("main-e4b")
        if not base:
            raise UpstreamUnavailable("No tokenizer endpoint configured")
        self._check_breaker(model)
        semaphore = await self._acquire_pool(model)
        try:
            response = await self._client.post(
                f"{base.rstrip('/')}/tokenize", json={"content": text}, timeout=2.0
            )
            response.raise_for_status()
            tokens = response.json().get("tokens")
            if not isinstance(tokens, list):
                raise ValueError("Unexpected /tokenize response")
            self._record_success(model)
            return len(tokens)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code >= 500:
                self._record_failure(model)
            raise UpstreamUnavailable("llama-server tokenizer request failed") from exc
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            self._record_failure(model)
            raise UpstreamUnavailable("llama-server tokenizer request failed") from exc
        finally:
            await self._release_pool(model, semaphore)

    def _check_breaker(self, pool: str) -> None:
        if self._open_until.get(pool, 0.0) > time.monotonic():
            raise UpstreamUnavailable(f"Circuit breaker open for pool {pool}")

    def _record_success(self, pool: str) -> None:
        self._failures[pool] = 0
        self._open_until.pop(pool, None)

    def _record_failure(self, pool: str) -> None:
        failures = self._failures.get(pool, 0) + 1
        self._failures[pool] = failures
        if failures >= 3:
            self._open_until[pool] = time.monotonic() + 30.0

    async def pool_health(self, pool: str) -> bool:
        base = self._base_urls.get(pool)
        if not base:
            return False
        try:
            response = await self._client.get(f"{base.rstrip('/')}/health", timeout=1.0)
            return response.status_code == 200
        except httpx.HTTPError:
            return False

    async def close(self) -> None:
        await self._client.aclose()
