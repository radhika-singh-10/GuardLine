# SPDX-License-Identifier: Apache-2.0
"""Small, dependency-free statistics used by every evaluation suite."""

import math
from collections.abc import Sequence


def percentile(values: Sequence[float], q: float) -> float | None:
    """Nearest-rank percentile; ``None`` when there is no data."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def rate(numerator: int, denominator: int) -> float | None:
    """Ratio that stays ``None`` (no data) instead of dividing by zero."""
    return numerator / denominator if denominator else None


def agreement_within(pairs: Sequence[tuple[float, float]], tolerance: float = 1.0) -> float | None:
    """Share of paired scores that differ by at most ``tolerance``."""
    if not pairs:
        return None
    return sum(abs(left - right) <= tolerance for left, right in pairs) / len(pairs)
