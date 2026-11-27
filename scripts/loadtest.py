# SPDX-License-Identifier: Apache-2.0
"""Simple local gateway load driver; model quality is not measured here."""

import argparse
import asyncio
import os
import resource
import statistics
import sys
import time

import httpx


async def run(args: argparse.Namespace) -> list[tuple[float, int]]:
    key = os.environ["WARDLINE_API_KEY"]
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    payload = {
        "model": "wardline",
        "messages": [{"role": "user", "content": args.prompt}],
        "max_tokens": args.max_tokens,
    }
    semaphore = asyncio.Semaphore(args.concurrency)
    measurements: list[tuple[float, int]] = []

    async with httpx.AsyncClient(timeout=args.timeout) as client:

        async def one(index: int) -> None:
            async with semaphore:
                started = time.perf_counter()
                response = await client.post(
                    args.url,
                    headers={**headers, "X-Wardline-Run-Id": f"load-{index}"},
                    json=payload,
                )
                elapsed = time.perf_counter() - started
                response.raise_for_status()
                usage = response.json().get("usage", {})
                measurements.append((elapsed, int(usage.get("total_tokens", 0))))

        await asyncio.gather(*(one(i) for i in range(args.requests)))
    return measurements


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000/v1/chat/completions")
    parser.add_argument("--requests", type=int, default=16)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--max-tokens", type=int, default=128)
    parser.add_argument("--prompt", default="Reply briefly with the word ready.")
    args = parser.parse_args()
    if args.requests < 1 or args.concurrency < 1:
        parser.error("--requests and --concurrency must be positive")

    wall_start = time.perf_counter()
    measurements = asyncio.run(run(args))
    wall_seconds = time.perf_counter() - wall_start
    latencies = [elapsed for elapsed, _ in measurements]
    total_tokens = sum(tokens for _, tokens in measurements)
    peak_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform != "darwin":
        peak_rss *= 1024
    ordered = sorted(latencies)

    def pct(value: float) -> float:
        return ordered[min(len(ordered) - 1, int((len(ordered) - 1) * value))]

    print(f"requests={len(measurements)} concurrency={args.concurrency}")
    print(f"p50={statistics.median(latencies):.3f}s p95={pct(0.95):.3f}s p99={pct(0.99):.3f}s")
    print(f"tokens_per_second={total_tokens / max(wall_seconds, 0.001):.2f}")
    print(f"client_peak_rss_mib={peak_rss / (1024 * 1024):.1f}")


if __name__ == "__main__":
    main()
