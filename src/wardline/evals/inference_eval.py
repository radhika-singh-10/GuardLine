# SPDX-License-Identifier: Apache-2.0
"""Layer 3: latency, throughput, constrained-output validity and artifact parity."""

import asyncio
import json
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace

from wardline.core.models import Message, Route
from wardline.core.ports import LLMClient
from wardline.evals.datasets import InferenceCase
from wardline.evals.metrics import percentile, rate

Metrics = dict[str, float | None]


@dataclass(frozen=True, slots=True)
class InferenceResult:
    case_id: str
    ok: bool
    latency_ms: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    finish_reason: str = ""
    content: str = ""
    json_valid: bool | None = None
    label_match: bool | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class InferenceReport:
    results: list[InferenceResult]
    metrics: Metrics
    wall_seconds: float


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower().strip('"` .'))


def _json_valid(content: str, required_keys: Sequence[str]) -> bool:
    try:
        value = json.loads(content)
    except ValueError:
        return False
    if not required_keys:
        return True
    return isinstance(value, dict) and all(key in value for key in required_keys)


def inference_metrics(results: Sequence[InferenceResult], wall_seconds: float) -> Metrics:
    ok = [r for r in results if r.ok]
    json_checked = [r for r in ok if r.json_valid is not None]
    label_checked = [r for r in ok if r.label_match is not None]
    per_request = [
        r.completion_tokens / (r.latency_ms / 1000)
        for r in ok
        if r.latency_ms > 0 and r.completion_tokens
    ]
    return {
        "n": float(len(results)),
        "error_rate": rate(len(results) - len(ok), len(results)),
        "json_validity": rate(sum(bool(r.json_valid) for r in json_checked), len(json_checked)),
        "label_accuracy": rate(sum(bool(r.label_match) for r in label_checked), len(label_checked)),
        "p50_ms": percentile([r.latency_ms for r in ok], 50),
        "p95_ms": percentile([r.latency_ms for r in ok], 95),
        "tokens_per_second": (
            sum(r.completion_tokens for r in ok) / wall_seconds if wall_seconds > 0 and ok else None
        ),
        "decode_tps_p50": percentile(per_request, 50),
        "truncated_rate": rate(sum(r.finish_reason == "length" for r in ok), len(ok)),
    }


async def run_inference_eval(
    client: LLMClient,
    route: Route,
    cases: Sequence[InferenceCase],
    *,
    repeat: int = 1,
    concurrency: int = 1,
) -> InferenceReport:
    if repeat < 1 or concurrency < 1:
        raise ValueError("repeat and concurrency must be at least 1")
    gate = asyncio.Semaphore(concurrency)

    async def one(case: InferenceCase, index: int) -> InferenceResult:
        case_id = case.id if repeat == 1 else f"{case.id}#{index}"
        messages = [Message("system", case.system)] if case.system else []
        messages.append(Message("user", case.prompt))
        async with gate:
            started = time.perf_counter()
            try:
                completion = await client.complete(
                    messages, replace(route, max_tokens=case.max_tokens)
                )
            except Exception as exc:
                elapsed = (time.perf_counter() - started) * 1000
                return InferenceResult(case_id, False, elapsed, error=type(exc).__name__)
            elapsed = (time.perf_counter() - started) * 1000
        content = completion.content
        return InferenceResult(
            case_id,
            True,
            elapsed,
            completion.prompt_tokens,
            completion.completion_tokens,
            completion.finish_reason,
            content,
            _json_valid(content, case.required_keys) if case.expect_json else None,
            normalize(content) == normalize(case.expect_label) if case.expect_label else None,
        )

    started = time.perf_counter()
    results = list(await asyncio.gather(*(one(c, i) for c in cases for i in range(repeat))))
    wall = time.perf_counter() - started
    return InferenceReport(results, inference_metrics(results, wall), wall)


def parity_metrics(
    reference: Sequence[InferenceResult], candidate: Sequence[InferenceResult]
) -> Metrics:
    """Compare two artifacts on the same cases, e.g. f16 vs Q4_K_M or HF vs GGUF."""
    ref = {r.case_id: r for r in reference if r.ok}
    cand = {r.case_id: r for r in candidate if r.ok}
    shared = sorted(ref.keys() & cand.keys())
    agree = sum(normalize(ref[k].content) == normalize(cand[k].content) for k in shared)
    all_ids = {r.case_id for r in reference} | {r.case_id for r in candidate}
    return {
        "compared": float(len(shared)),
        "agreement": rate(agree, len(shared)),
        "missing_rate": rate(len(all_ids) - len(shared), len(all_ids)),
    }
