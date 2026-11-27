# SPDX-License-Identifier: Apache-2.0
"""Write scorecards and per-case details so every run is reproducible and diffable."""

import json
from collections.abc import Sequence
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from wardline.evals.scorecard import Scorecard, release_grade


def _plain(value: Any) -> Any:
    return asdict(value) if is_dataclass(value) and not isinstance(value, type) else value


def write_jsonl(path: Path, rows: Sequence[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as out:
        for row in rows:
            out.write(json.dumps(_plain(row), ensure_ascii=False, sort_keys=True) + "\n")


def write_scorecard(directory: Path, card: Scorecard, details: Sequence[Any] = ()) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{card.suite}.scorecard.json"
    target.write_text(
        json.dumps(card.to_dict(), indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    if details:
        write_jsonl(directory / f"{card.suite}.cases.jsonl", details)
    return target


def render_markdown(cards: Sequence[Scorecard]) -> str:
    lines = [f"# Evaluation report: {release_grade(cards)}", ""]
    for card in cards:
        lines += [
            f"## {card.suite}: {card.grade}",
            "",
            "| Metric | Value | Gate | Status |",
            "| --- | --- | --- | --- |",
        ]
        for gate in card.gates:
            value = "n/a" if gate.value is None else f"{gate.value:.4g}"
            tag = " (proposed)" if gate.proposed else ""
            lines.append(
                f"| {gate.metric} | {value} | {gate.op} {gate.threshold:g}{tag} | {gate.status} |"
            )
        ungated = sorted(m for m in card.metrics if m not in {g.metric for g in card.gates})
        if ungated:
            lines += [
                "",
                "Ungated: "
                + ", ".join(
                    f"{m}={'n/a' if card.metrics[m] is None else format(card.metrics[m], '.4g')}"
                    for m in ungated
                ),
            ]
        lines.append("")
    return "\n".join(lines)
