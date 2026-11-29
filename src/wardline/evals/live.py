# SPDX-License-Identifier: Apache-2.0
"""Composition for evals that call real llama-server pools.

This is the only evals module allowed to import adapters, so the rest of the package stays
testable with fakes and never needs httpx or a running model.
"""

import os
from pathlib import Path
from typing import Any

import yaml

from wardline.adapters.llama_cpp.client import LlamaCppClient
from wardline.core.models import Route
from wardline.guard.model_guard import ModelGuard
from wardline.guard.size_router import GuardSizeRouter


def _load(path: Path) -> dict[str, Any]:
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    return value if isinstance(value, dict) else {}


def build_guard(
    config_dir: Path, timeout_seconds: float | None = None, concurrency: int = 1
) -> tuple[ModelGuard, LlamaCppClient]:
    """Build the same guard stack the gateway serves, from the same configs."""
    pools = _load(config_dir / "pools.yaml")
    guard_config = _load(config_dir / "guard.yaml")
    urls = {name: os.environ.get(env, "") for name, env in pools.get("servers", {}).items()}
    llm = LlamaCppClient(urls, pools.get("lora_ids", {}), cache_prompt=False)
    llm.configure_admission(concurrency, concurrency * 4)
    guard = ModelGuard(
        llm,
        GuardSizeRouter(**guard_config.get("size_router", {})),
        pools.get("models", {}),
        timeout_seconds or float(guard_config.get("timeout_seconds", 0.5)),
    )
    return guard, llm


def build_client_for_pool(
    config_dir: Path, pool: str, concurrency: int = 1
) -> tuple[LlamaCppClient, str]:
    pools = _load(config_dir / "pools.yaml")
    env = pools.get("servers", {}).get(pool)
    if not env:
        raise SystemExit(f"Unknown pool {pool!r}; see configs/pools.yaml")
    url = os.environ.get(env, "")
    if not url:
        raise SystemExit(f"Set {env} to the {pool} llama-server URL")
    model = str(pools.get("models", {}).get(pool, pool))
    client = LlamaCppClient({pool: url}, pools.get("lora_ids", {}), cache_prompt=False)
    client.configure_admission(concurrency, concurrency * 4)
    return client, model


def build_direct_client(url: str, pool: str) -> LlamaCppClient:
    """One llama-server by URL, for comparing two artifacts without touching pools.yaml."""
    return LlamaCppClient({pool: url}, {}, cache_prompt=False)


def make_route(
    pool: str,
    model: str,
    adapter: str | None,
    timeout_seconds: float,
    schema: dict[str, Any] | None,
) -> Route:
    # Eval measurements must not benefit from llama.cpp's retained prompt KV state.
    return Route(pool, model, adapter, 256, timeout_seconds, schema, cache_prompt=False)
