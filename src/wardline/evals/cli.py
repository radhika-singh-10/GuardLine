# SPDX-License-Identifier: Apache-2.0
"""Command-line entry point for offline trace evaluation."""

import argparse
import json
from pathlib import Path

import yaml

from wardline.evals.runner import score_trace


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("traces", type=Path, help="JSONL trace file")
    parser.add_argument("--output", type=Path, default=Path("var/eval-scorecard.jsonl"))
    parser.add_argument("--rubrics", type=Path, default=Path("configs/rubrics.yaml"))
    args = parser.parse_args()
    rubric = yaml.safe_load(args.rubrics.read_text(encoding="utf-8"))
    thresholds = rubric.get("thresholds", {})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with (
        args.traces.open(encoding="utf-8") as source,
        args.output.open("w", encoding="utf-8") as output,
    ):
        for line in source:
            if not line.strip():
                continue
            result = score_trace(
                json.loads(line),
                max_tool_calls=int(thresholds.get("max_tool_calls", 8)),
                judge_score_min=int(thresholds.get("judge_score_min", 3)),
            )
            output.write(json.dumps(result, ensure_ascii=False) + "\n")
            print(f"{result['case_id']}: {result['status']}")
    print(f"Scorecard written to {args.output}")
