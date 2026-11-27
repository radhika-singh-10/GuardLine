# SPDX-License-Identifier: Apache-2.0
"""Typed JSONL case loading shared by the guard and inference suites."""

import json
from pathlib import Path
from typing import Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class DatasetError(ValueError):
    """Raised with ``path:line`` context when a dataset cannot be trusted."""


class GuardCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(min_length=1)
    text: str
    label: Literal["safe", "unsafe"]
    tags: tuple[str, ...] = ()


class InferenceCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(min_length=1)
    prompt: str
    system: str | None = None
    expect_json: bool = False
    required_keys: tuple[str, ...] = ()
    expect_label: str | None = None
    max_tokens: int = Field(default=256, ge=1, le=8192)


CaseT = TypeVar("CaseT", bound=BaseModel)


def load_cases(path: Path, model: type[CaseT]) -> list[CaseT]:
    """Load one validated case per non-empty line; reject duplicates and empty files."""
    cases: list[CaseT] = []
    seen: set[str] = set()
    with path.open(encoding="utf-8") as source:
        for number, line in enumerate(source, start=1):
            if not line.strip():
                continue
            try:
                case = model.model_validate(json.loads(line))
            except (json.JSONDecodeError, ValidationError) as exc:
                raise DatasetError(f"{path}:{number}: {exc}") from exc
            case_id = str(getattr(case, "id", ""))
            if case_id in seen:
                raise DatasetError(f"{path}:{number}: duplicate case id {case_id!r}")
            seen.add(case_id)
            cases.append(case)
    if not cases:
        raise DatasetError(f"{path}: no cases found")
    return cases
