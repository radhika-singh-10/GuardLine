# SPDX-License-Identifier: Apache-2.0
"""OpenAI-compatible API and composition root."""

import hashlib
import hmac
import json
import os
import secrets
import shutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

import yaml
from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field, model_validator

from wardline.adapters.llama_cpp.client import LlamaCppClient
from wardline.adapters.luminusrag import LuminusRAGClient
from wardline.adapters.model_manifest import verify_model_manifest
from wardline.adapters.sqlite.store import SQLiteStore
from wardline.cache import TTLCache
from wardline.core.errors import (
    BudgetExceeded,
    IdempotencyConflict,
    PolicyBlocked,
    PoolSaturated,
    RateLimited,
    StorageUnavailable,
    UpstreamUnavailable,
    WardlineError,
)
from wardline.core.models import Message, RunContext
from wardline.core.ports import Tool
from wardline.evals.judge import JudgeRunner
from wardline.gateway.routing import RoleRouter
from wardline.gateway.service import GatewayService
from wardline.guard.model_guard import ModelGuard
from wardline.guard.size_router import GuardSizeRouter
from wardline.orchestrator.loop import Orchestrator
from wardline.tools.agents import SearchAgent, StructuredAgent, ToolRegistry
from wardline.tools.schemas import CodeResult, RequirementsResult, WritingResult


class ChatMessage(BaseModel):
    role: str = Field(max_length=32)
    content: str = Field(max_length=24_000)


class ChatRequest(BaseModel):
    model: str = "wardline"
    messages: list[ChatMessage] = Field(min_length=1, max_length=64)
    max_tokens: int = Field(default=512, ge=1, le=8192)
    stream: bool = False


class CacheSettings(BaseModel):
    enabled: bool = True
    max_entries: int = Field(default=2048, ge=1, le=100_000)
    guard_ttl_seconds: int = Field(default=3600, ge=1)
    token_ttl_seconds: int = Field(default=3600, ge=1)
    search_ttl_seconds: int = Field(default=300, ge=1)
    judge_ttl_seconds: int = Field(default=3600, ge=1)
    llama_prompt_cache: bool = True
    llama_prompt_cache_with_lora: bool = False
    llama_cache_ram_mb: int = Field(default=8192, ge=0)


class ReasoningSettings(BaseModel):
    roles: dict[str, dict[str, Any]]

    @model_validator(mode="after")
    def validate_role_policies(self) -> "ReasoningSettings":
        expected_modes = {
            "guard-e2b": "none",
            "guard-e4b": "none",
            "orchestrator": "field",
            "coder": "field",
            "analyst": "explicit_assumptions",
            "writer": "none",
            "search": "none",
            "judge": "field",
        }
        for role, mode in expected_modes.items():
            policy = self.roles.get(role, {})
            if policy.get("mode") != mode:
                raise ValueError(f"reasoning policy for {role} must use mode {mode}")
        limits = {
            "guard-e2b": ("max_tokens", 8),
            "guard-e4b": ("max_tokens", 8),
            "orchestrator": ("max_chars", 500),
            "coder": ("max_tokens", 300),
            "judge": ("max_tokens", 200),
        }
        for role, (field, maximum) in limits.items():
            value = self.roles[role].get(field)
            if not isinstance(value, int) or not 1 <= value <= maximum:
                raise ValueError(f"reasoning policy for {role} must set {field} to 1..{maximum}")
        expected_fields = {"orchestrator": "reason", "coder": "approach", "judge": "rationale"}
        for role, field in expected_fields.items():
            if self.roles[role].get("field") != field:
                raise ValueError(f"reasoning policy for {role} must use field {field}")
        if self.roles["coder"].get("before") != "code":
            raise ValueError("coder approach must precede code")
        if not self.roles["orchestrator"].get("before_action"):
            raise ValueError("orchestrator reason must precede action")
        if not self.roles["judge"].get("before_scores"):
            raise ValueError("judge rationale must precede scores")
        return self


def _load_yaml(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as stream:
        value = yaml.safe_load(stream)
    return value if isinstance(value, dict) else {}


def create_app() -> FastAPI:
    root = os.environ.get("WARDLINE_CONFIG_DIR", "configs")
    verify_model_manifest(os.environ.get("WARDLINE_MODELS_LOCK", "models.lock.yaml"))
    budgets = _load_yaml(os.path.join(root, "budgets.yaml"))
    pools = _load_yaml(os.path.join(root, "pools.yaml"))
    guard_config = _load_yaml(os.path.join(root, "guard.yaml"))
    cache_settings = CacheSettings.model_validate(_load_yaml(os.path.join(root, "cache.yaml")))
    reasoning_settings = ReasoningSettings.model_validate(
        _load_yaml(os.path.join(root, "reasoning.yaml"))
    )
    required_roles = {
        "guard-e2b",
        "guard-e4b",
        "orchestrator",
        "coder",
        "analyst",
        "writer",
        "search",
        "judge",
    }
    if set(reasoning_settings.roles) != required_roles:
        raise ValueError("reasoning.yaml must define exactly the supported model roles")
    cache_enabled = cache_settings.enabled
    cache_capacity = cache_settings.max_entries
    caches: dict[str, TTLCache | None] = {
        "guard": TTLCache(cache_settings.guard_ttl_seconds, cache_capacity),
        "token": TTLCache(cache_settings.token_ttl_seconds, cache_capacity),
        "search": TTLCache(cache_settings.search_ttl_seconds, cache_capacity),
        "judge": TTLCache(cache_settings.judge_ttl_seconds, cache_capacity),
    }
    manifest_path = os.environ.get("WARDLINE_MODELS_LOCK", "models.lock.yaml")
    try:
        with open(manifest_path, "rb") as manifest_stream:
            manifest_version = hashlib.sha256(manifest_stream.read()).hexdigest()
    except OSError:
        manifest_version = "manifest-unavailable"
    rules_version = hashlib.sha256(
        (json.dumps(guard_config, sort_keys=True) + manifest_version).encode("utf-8")
    ).hexdigest()
    if not cache_enabled:
        for name in caches:
            caches[name] = None
    base_urls = {name: os.environ.get(env, "") for name, env in pools.get("servers", {}).items()}
    llm = LlamaCppClient(
        base_urls,
        pools.get("lora_ids", {}),
        cache_prompt=cache_settings.llama_prompt_cache and cache_enabled,
        cache_prompt_with_lora=cache_settings.llama_prompt_cache_with_lora and cache_enabled,
    )
    llm.configure_admission(budgets.get("pool_slots", 1), budgets.get("pool_queue_depth", 4))
    store = SQLiteStore(os.environ.get("WARDLINE_DB", "var/wardline.sqlite3"))
    router = RoleRouter(pools.get("models", {}))
    guard = ModelGuard(
        llm,
        GuardSizeRouter(**guard_config.get("size_router", {})),
        pools.get("models", {}),
        float(guard_config.get("timeout_seconds", 0.5)),
        caches["guard"],
        rules_version,
        min(
            int(reasoning_settings.roles["guard-e2b"].get("max_tokens", 8)),
            int(reasoning_settings.roles["guard-e4b"].get("max_tokens", 8)),
        ),
        caches["token"],
        manifest_version,
    )
    service = GatewayService(llm, guard, store, router, budgets, caches["token"], manifest_version)
    rag = LuminusRAGClient(os.environ.get("WARDLINE_LUMINUSRAG_URL", ""))
    tools_config = _load_yaml(os.path.join(root, "tools.yaml")).get("tools", {})
    tool_agents: dict[str, Tool] = {
        "code": StructuredAgent(
            service,
            "coder",
            CodeResult,
            "Produce code as a draft only. Never claim it was executed. Follow stated constraints.",
            int(reasoning_settings.roles["coder"].get("max_tokens", 300)),
        ),
        "analyze_requirements": StructuredAgent(
            service,
            "analyst",
            RequirementsResult,
            "Extract requirements, assumptions and unresolved questions. "
            "Be explicit about ambiguity.",
        ),
        "write": StructuredAgent(
            service,
            "writer",
            WritingResult,
            "Write the requested draft. Do not send messages or perform external actions.",
        ),
        "search": SearchAgent(
            service,
            rag,
            caches["search"],
            os.environ.get("WARDLINE_RAG_CORPUS_VERSION", "1") + ":" + manifest_version,
        ),
    }
    registry = ToolRegistry(
        tool_agents,
        {
            name: {
                "description": str(config.get("description", "")),
                "token_cap": int(config.get("token_cap", 1024)),
            }
            for name, config in tools_config.items()
        },
    )
    orchestrator_config = _load_yaml(os.path.join(root, "orchestrator.yaml"))
    service.set_orchestrator(
        Orchestrator(
            service,
            registry,
            service,
            store,
            max_steps=int(orchestrator_config.get("max_steps", 8)),
            max_retries=int(orchestrator_config.get("max_tool_retries", 1)),
            reason_max_chars=int(reasoning_settings.roles["orchestrator"].get("max_chars", 500)),
        )
    )
    rubric_version = hashlib.sha256(
        json.dumps(_load_yaml(os.path.join(root, "rubrics.yaml")), sort_keys=True).encode("utf-8")
    ).hexdigest()
    api_key = os.environ.pop("WARDLINE_API_KEY", "")
    if not api_key:
        raise RuntimeError("WARDLINE_API_KEY must be configured before Wardline starts")
    auth_salt = secrets.token_bytes(32)
    expected_key_hash = hashlib.sha256(auth_salt + api_key.encode()).digest()
    del api_key

    def free_disk_bytes() -> int:
        try:
            return shutil.disk_usage(os.path.dirname(store.path) or ".").free
        except OSError:
            return 0

    async def ready_status() -> tuple[bool, dict[str, Any]]:
        disk_free = free_disk_bytes()
        pools_ready = {pool: await llm.pool_health(pool) for pool in ("guard-e2b", "main-e4b")}
        database_ready = store.check_ready()
        ready = disk_free >= 2 * 1024**3 and database_ready and all(pools_ready.values())
        return ready, {
            "pools": pools_ready,
            "sqlite": database_ready,
            "disk_free_bytes": disk_free,
            "luminusrag_configured": bool(os.environ.get("WARDLINE_LUMINUSRAG_URL")),
        }

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await llm.close()
        await rag.close()

    app = FastAPI(title="Wardline Gateway", version="0.1.0", lifespan=lifespan)
    app.state.gateway = service
    app.state.store = store
    app.state.caches = caches
    app.state.judge_runner = JudgeRunner(
        service,
        caches["judge"],
        rubric_version,
        manifest_version,
        int(reasoning_settings.roles["judge"].get("max_tokens", 200)),
    )
    metric_requests = 0
    metric_seconds = 0.0
    metric_statuses: dict[int, int] = {}

    @app.middleware("http")
    async def measure_requests(request: Request, call_next: Any) -> Response:
        nonlocal metric_requests, metric_seconds
        import time

        started = time.perf_counter()
        content_length = request.headers.get("content-length")
        if content_length and content_length.isdigit() and int(content_length) > 1_048_576:
            response = JSONResponse({"detail": {"code": "request_too_large"}}, status_code=413)
        else:
            response = await call_next(request)
        metric_requests += 1
        metric_seconds += time.perf_counter() - started
        metric_statuses[response.status_code] = metric_statuses.get(response.status_code, 0) + 1
        return response

    @app.get("/metrics", response_class=PlainTextResponse)
    async def metrics() -> str:
        rows = [
            "# HELP wardline_http_requests_total HTTP requests handled by Wardline.",
            "# TYPE wardline_http_requests_total counter",
            f"wardline_http_requests_total {metric_requests}",
            "# HELP wardline_http_request_duration_seconds_sum Total HTTP request time.",
            "# TYPE wardline_http_request_duration_seconds_sum counter",
            f"wardline_http_request_duration_seconds_sum {metric_seconds:.6f}",
        ]
        rows.extend(
            f'wardline_http_responses_total{{status="{code}"}} {count}'
            for code, count in sorted(metric_statuses.items())
        )
        for name, cache in caches.items():
            if cache is not None:
                stats = cache.stats
                rows.extend(
                    [
                        f'wardline_cache_hits_total{{cache="{name}"}} {stats.hits}',
                        f'wardline_cache_misses_total{{cache="{name}"}} {stats.misses}',
                        f'wardline_cache_evictions_total{{cache="{name}"}} {stats.evictions}',
                    ]
                )
                if name == "token":
                    rows.append(f"wardline_tokens_saved_total {stats.tokens_saved}")
        return "\n".join(rows) + "\n"

    @app.get("/healthz")
    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def ready() -> dict[str, Any]:
        is_ready, details = await ready_status()
        if not is_ready:
            raise HTTPException(status_code=503, detail={"status": "not_ready", **details})
        return {"status": "ready", **details}

    @app.get("/v1/models")
    async def models() -> dict[str, Any]:
        return {
            "object": "list",
            "data": [{"id": "wardline", "object": "model", "owned_by": "wardline"}],
        }

    @app.post("/v1/chat/completions")
    async def chat_completions(
        body: ChatRequest,
        authorization: str | None = Header(default=None),
        x_wardline_run_id: str | None = Header(default=None),
        x_wardline_role: str = Header(default="orchestrator"),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> dict[str, Any]:
        if not (authorization or "").startswith("Bearer "):
            raise HTTPException(status_code=401, detail={"code": "unauthorized"})
        supplied_key = (authorization or "").removeprefix("Bearer ").encode()
        supplied_hash = hashlib.sha256(auth_salt + supplied_key).digest()
        if not hmac.compare_digest(supplied_hash, expected_key_hash):
            raise HTTPException(status_code=401, detail={"code": "unauthorized"})
        if body.stream:
            raise HTTPException(status_code=400, detail={"code": "streaming_not_supported"})
        if x_wardline_run_id is not None and len(x_wardline_run_id) > 128:
            raise HTTPException(status_code=400, detail={"code": "run_id_too_long"})
        disk_free = free_disk_bytes()
        if disk_free < 2 * 1024**3 or not store.check_ready():
            raise HTTPException(status_code=503, detail={"code": "storage_unavailable"})
        run_id = x_wardline_run_id or (
            f"idem-{hashlib.sha256(idempotency_key.encode()).hexdigest()[:16]}"
            if idempotency_key
            else str(uuid4())
        )
        # The API key identifies the configured single-tenant principal.
        user_id = os.environ.get("WARDLINE_USER_ID", "local-user")
        context = RunContext(run_id, user_id, x_wardline_role)
        try:
            content, model, usage = await service.complete(
                messages=[Message(m.role, m.content) for m in body.messages],
                run_id=run_id,
                user_id=user_id,
                role=x_wardline_role,
                max_tokens=body.max_tokens,
                context=context,
                idempotency_key=idempotency_key,
            )
        except IdempotencyConflict as exc:
            raise HTTPException(status_code=409, detail={"code": "idempotency_conflict"}) from exc
        except StorageUnavailable as exc:
            raise HTTPException(status_code=503, detail={"code": "storage_unavailable"}) from exc
        except BudgetExceeded as exc:
            raise HTTPException(status_code=429, detail={"code": "token_budget_exceeded"}) from exc
        except PoolSaturated as exc:
            raise HTTPException(
                status_code=429, detail={"code": "pool_queue_full"}, headers={"Retry-After": "1"}
            ) from exc
        except RateLimited as exc:
            raise HTTPException(
                status_code=429,
                detail={"code": "rate_limit_exceeded"},
                headers={"Retry-After": "1"},
            ) from exc
        except PolicyBlocked as exc:
            raise HTTPException(status_code=400, detail={"code": str(exc)}) from exc
        except UpstreamUnavailable as exc:
            raise HTTPException(status_code=503, detail={"code": "model_unavailable"}) from exc
        except WardlineError as exc:
            raise HTTPException(
                status_code=400, detail={"code": "invalid_request", "message": str(exc)}
            ) from exc
        return {
            "id": f"chatcmpl-{uuid4().hex}",
            "object": "chat.completion",
            "created": 0,
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
            "usage": usage,
        }

    return app


app = create_app()


def run() -> None:
    import uvicorn

    uvicorn.run(
        "wardline.api.app:app",
        host=os.environ.get("WARDLINE_HOST", "127.0.0.1"),
        port=int(os.environ.get("WARDLINE_PORT", "8000")),
        reload=False,
        timeout_graceful_shutdown=30,
    )
