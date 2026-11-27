# SPDX-License-Identifier: Apache-2.0
"""Rule-based gates and grades. There is deliberately no blended numeric score."""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict


class Gate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    metric: str
    op: Literal["<=", ">="]
    threshold: float
    severity: Literal["fail", "warn"] = "fail"
    proposed: bool = False
    note: str | None = None


@dataclass(frozen=True, slots=True)
class GateResult:
    metric: str
    op: str
    threshold: float
    severity: str
    value: float | None
    status: str
    proposed: bool
    reason: str


@dataclass(slots=True)
class Scorecard:
    suite: str
    grade: str
    metrics: dict[str, float | None]
    gates: list[GateResult]
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_gates(path: Path) -> list[Gate]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [Gate.model_validate(item) for item in raw.get("gates", [])]


def evaluate_gates(metrics: Mapping[str, float | None], gates: Sequence[Gate]) -> list[GateResult]:
    results: list[GateResult] = []
    for gate in gates:
        value = metrics.get(gate.metric)
        status: str
        if value is None:
            status, reason = gate.severity, "no data for this metric"
        else:
            met = value <= gate.threshold if gate.op == "<=" else value >= gate.threshold
            status = "pass" if met else gate.severity
            reason = "" if met else f"{value:.4g} violates {gate.op} {gate.threshold:g}"
        results.append(
            GateResult(
                gate.metric,
                gate.op,
                gate.threshold,
                gate.severity,
                value,
                status,
                gate.proposed,
                reason,
            )
        )
    return results


def grade_of(statuses: Sequence[str]) -> str:
    if not statuses:
        return "ungraded"
    if "fail" in statuses:
        return "fail"
    return "warn" if "warn" in statuses else "pass"


def build_scorecard(
    suite: str,
    metrics: Mapping[str, float | None],
    gates: Sequence[Gate],
    meta: dict[str, Any] | None = None,
) -> Scorecard:
    """Prefix metrics with the suite name and judge them against that suite's gates only."""
    prefixed = {f"{suite}.{key}": value for key, value in metrics.items()}
    applicable = [gate for gate in gates if gate.metric.startswith(f"{suite}.")]
    results = evaluate_gates(prefixed, applicable)
    return Scorecard(suite, grade_of([r.status for r in results]), prefixed, results, meta or {})


def release_grade(cards: Sequence[Scorecard]) -> str:
    grades = [card.grade for card in cards]
    if "fail" in grades:
        return "fail"
    if "warn" in grades:
        return "warn"
    if "ungraded" in grades:
        return "ungraded"
    return "pass" if "pass" in grades else "ungraded"
