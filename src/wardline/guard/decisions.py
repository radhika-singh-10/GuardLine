# SPDX-License-Identifier: Apache-2.0
"""Policy mapping for the layered rules and model guard."""

from wardline.core.models import Action, Verdict, VerdictLabel


def decide(label: VerdictLabel, *, strict: bool, route: str, rule_hit: bool = False) -> Verdict:
    if label is VerdictLabel.SAFE:
        return Verdict(label, Action.ALLOW)
    if label is VerdictLabel.UNKNOWN:
        if strict or rule_hit:
            return Verdict(
                label, Action.BLOCK, "guard_unknown", "Safety verdict unavailable or unclear"
            )
        return Verdict(label, Action.FLAG, "guard_unknown", "Allowed for review", True)
    if route == "guard-e2b" and not strict:
        return Verdict(
            label, Action.FLAG, "guard_review", "E2B unsafe verdict requires E4B confirmation", True
        )
    return Verdict(label, Action.BLOCK, "unsafe_content", "Content did not pass safety review")
