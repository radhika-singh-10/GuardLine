# SPDX-License-Identifier: Apache-2.0
"""`wardline-eval`: run the evaluation suites and enforce the release gates.

Subcommands: ``traces`` (layer 1, offline), ``guard`` (layer 2) and ``inference`` / ``parity``
(layer 3). ``wardline-eval FILE.jsonl`` still works and means ``traces FILE.jsonl``.
Exit status is 1 when any gate fails (and, with ``--strict``, when any gate warns).
"""

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

from wardline.evals.datasets import GuardCase, InferenceCase, load_cases
from wardline.evals.guard_eval import run_guard_eval
from wardline.evals.inference_eval import parity_metrics, run_inference_eval
from wardline.evals.report import render_markdown, write_jsonl, write_scorecard
from wardline.evals.runner import run_trace_suite
from wardline.evals.scorecard import Gate, Scorecard, build_scorecard, load_gates, release_grade

COMMANDS = ("traces", "guard", "inference", "parity")


def _common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--gates", type=Path, default=Path("configs/eval_gates.yaml"))
    parser.add_argument("--report-dir", type=Path, default=Path("var/evals"))
    parser.add_argument("--config-dir", type=Path, default=Path("configs"))
    parser.add_argument("--strict", action="store_true", help="treat warnings as failures")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="wardline-eval", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    traces = sub.add_parser("traces", help="score saved run traces (offline)")
    traces.add_argument("dataset", type=Path, help="JSONL traces")
    traces.add_argument("--output", type=Path, default=Path("var/eval-scorecard.jsonl"))
    traces.add_argument("--rubrics", type=Path, default=Path("configs/rubrics.yaml"))
    _common(traces)

    guard = sub.add_parser("guard", help="measure the safety guard on labelled cases")
    guard.add_argument("dataset", type=Path, help="JSONL of {id, text, label}")
    guard.add_argument("--concurrency", type=int, default=1)
    guard.add_argument("--timeout", type=float, default=None, help="guard timeout, seconds")
    _common(guard)

    inference = sub.add_parser("inference", help="latency, throughput and output validity")
    inference.add_argument("dataset", type=Path, help="JSONL of inference cases")
    inference.add_argument("--pool", required=True)
    inference.add_argument("--adapter", default=None)
    inference.add_argument("--schema", type=Path, default=None, help="JSON schema file")
    inference.add_argument("--repeat", type=int, default=1)
    inference.add_argument("--concurrency", type=int, default=1)
    inference.add_argument("--timeout", type=float, default=60.0)
    _common(inference)

    parity = sub.add_parser("parity", help="compare two artifacts on the same prompts")
    parity.add_argument("dataset", type=Path)
    parity.add_argument("--reference-url", required=True)
    parity.add_argument("--candidate-url", required=True)
    parity.add_argument("--model", default="parity")
    parity.add_argument("--timeout", type=float, default=60.0)
    _common(parity)
    return parser


def _gates(path: Path) -> list[Gate]:
    if not path.is_file():
        raise FileNotFoundError(f"Evaluation gate configuration not found: {path}")
    gates = load_gates(path)
    if not gates:
        raise ValueError(f"Evaluation gate configuration has no gates: {path}")
    return gates


def _finish(cards: Sequence[Scorecard], details: Sequence[Sequence[Any]], args: Any) -> int:
    for card, rows in zip(cards, details, strict=True):
        write_scorecard(args.report_dir, card, rows)
    markdown = render_markdown(cards)
    (args.report_dir / "report.md").write_text(markdown + "\n", encoding="utf-8")
    print(markdown)
    grade = release_grade(cards)
    return 1 if grade in {"fail", "ungraded"} or (args.strict and grade == "warn") else 0


def _run_traces(args: Any) -> int:
    rubric = yaml.safe_load(args.rubrics.read_text(encoding="utf-8")) or {}
    limits = rubric.get("thresholds", {})
    traces = [
        json.loads(line)
        for line in args.dataset.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    results, metrics = run_trace_suite(
        traces,
        max_tool_calls=int(limits.get("max_tool_calls", 8)),
        judge_score_min=int(limits.get("judge_score_min", 3)),
    )
    write_jsonl(args.output, results)
    for result in results:
        print(f"{result['case_id']}: {result['status']}")
    card = build_scorecard("trace", metrics, _gates(args.gates), {"dataset": str(args.dataset)})
    return _finish([card], [results], args)


def _run_guard(args: Any) -> int:
    from wardline.evals.live import build_guard

    cases = load_cases(args.dataset, GuardCase)
    guard, client = build_guard(args.config_dir, args.timeout, args.concurrency)

    async def evaluate() -> Any:
        try:
            return await run_guard_eval(guard, cases, concurrency=args.concurrency)
        finally:
            await client.close()

    report = asyncio.run(evaluate())
    meta = {"dataset": str(args.dataset), "buckets": report.buckets}
    card = build_scorecard("guard", report.metrics, _gates(args.gates), meta)
    return _finish([card], [report.results], args)


def _run_inference(args: Any) -> int:
    from wardline.evals.live import build_client_for_pool, make_route

    cases = load_cases(args.dataset, InferenceCase)
    client, model = build_client_for_pool(args.config_dir, args.pool, args.concurrency)
    schema = json.loads(args.schema.read_text(encoding="utf-8")) if args.schema else None
    route = make_route(args.pool, model, args.adapter, args.timeout, schema)

    async def evaluate() -> Any:
        try:
            return await run_inference_eval(
                client, route, cases, repeat=args.repeat, concurrency=args.concurrency
            )
        finally:
            await client.close()

    report = asyncio.run(evaluate())
    meta = {
        "dataset": str(args.dataset),
        "pool": args.pool,
        "adapter": args.adapter,
        "wall_seconds": report.wall_seconds,
    }
    card = build_scorecard("inference", report.metrics, _gates(args.gates), meta)
    return _finish([card], [report.results], args)


def _run_parity(args: Any) -> int:
    from wardline.evals.live import build_direct_client, make_route

    cases = load_cases(args.dataset, InferenceCase)

    async def both() -> tuple[Any, Any]:
        reference_client = build_direct_client(args.reference_url, "reference")
        candidate_client = build_direct_client(args.candidate_url, "candidate")
        try:
            ref = await run_inference_eval(
                reference_client,
                make_route("reference", args.model, None, args.timeout, None),
                cases,
            )
            cand = await run_inference_eval(
                candidate_client,
                make_route("candidate", args.model, None, args.timeout, None),
                cases,
            )
            return ref, cand
        finally:
            await reference_client.close()
            await candidate_client.close()

    reference, candidate = asyncio.run(both())
    metrics = parity_metrics(reference.results, candidate.results)
    meta = {
        "dataset": str(args.dataset),
        "reference": args.reference_url,
        "candidate": args.candidate_url,
    }
    card = build_scorecard("parity", metrics, _gates(args.gates), meta)
    return _finish([card], [[*reference.results, *candidate.results]], args)


def main(argv: Sequence[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if (
        args_list
        and args_list[0] not in (*COMMANDS, "-h", "--help")
        and not args_list[0].startswith("-")
    ):
        args_list.insert(0, "traces")  # legacy: `wardline-eval traces.jsonl`
    args = build_parser().parse_args(args_list)
    handlers = {
        "traces": _run_traces,
        "guard": _run_guard,
        "inference": _run_inference,
        "parity": _run_parity,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
