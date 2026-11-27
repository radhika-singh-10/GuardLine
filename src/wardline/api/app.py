# SPDX-License-Identifier: Apache-2.0
"""OpenAI-compatible API and composition root."""

import hashlib
import hmac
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
from pydantic import BaseModel, Field

from wardline.adapters.llama_cpp.client import LlamaCppClient
from wardline.adapters.luminusrag import LuminusRAGClient
from wardline.adapters.model_manifest import verify_model_manifest
from wardline.adapters.sqlite.store import SQLiteStore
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
    base_urls = {name: os.environ.get(env, "") for name, env in pools.get("servers", {}).items()}
    llm = LlamaCppClient(base_urls, pools.get("lora_ids", {}))
    llm.configure_admission(budgets.get("pool_slots", 1), budgets.get("pool_queue_depth", 4))
    store = SQLiteStore(os.environ.get("WARDLINE_DB", "var/wardline.sqlite3"))
    router = RoleRouter(pools.get("models", {}))
    guard = ModelGuard(
        llm,
        GuardSizeRouter(**guard_config.get("size_router", {})),
        pools.get("models", {}),
        float(guard_config.get("timeout_seconds", 0.5)),
    )
    service = GatewayService(llm, guard, store, router, budgets)
    rag = LuminusRAGClient(os.environ.get("WARDLINE_LUMINUSRAG_URL", ""))
    tools_config = _load_yaml(os.path.join(root, "tools.yaml")).get("tools", {})
    tool_agents: dict[str, Tool] = {
        "code": StructuredAgent(
            service,
            "coder",
            CodeResult,
            "Produce code as a draft only. Never claim it was executed. Follow stated constraints.",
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
        "search": SearchAgent(service, rag),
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
        )
    )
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
