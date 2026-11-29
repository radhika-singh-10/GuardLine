# SPDX-License-Identifier: Apache-2.0
"""Validated structured contracts for agent and tool boundaries."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlanStep(StrictModel):
    reason: str = Field(default="", max_length=500)
    action: Literal["call_tool", "ask_user", "final_answer"]
    tool: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    message: str = ""


class CodeResult(StrictModel):
    approach: str = Field(min_length=1, max_length=1600)
    language: str = Field(min_length=1, max_length=40)
    code: str = Field(min_length=1, max_length=30_000)
    explanation: str = Field(max_length=8_000)
    tests: list[str] = Field(default_factory=list, max_length=20)


class RequirementsResult(StrictModel):
    requirements: list[str] = Field(default_factory=list, max_length=40)
    assumptions: list[str] = Field(default_factory=list, max_length=30)
    questions: list[str] = Field(default_factory=list, max_length=20)


class WritingResult(StrictModel):
    title: str = Field(default="", max_length=300)
    draft: str = Field(min_length=1, max_length=30_000)


class SearchResult(StrictModel):
    answer: str = Field(default="", max_length=12_000)
    citations: list[dict[str, Any]] = Field(default_factory=list, max_length=30)
    confidence: float = Field(ge=0, le=1)
    refused: bool = False
    used_web_fallback: bool = False


class SearchQuery(StrictModel):
    query: str = Field(min_length=2, max_length=4_000)


class ToolArguments(StrictModel):
    task: str = Field(default="", max_length=12_000)
    context: str = Field(default="", max_length=24_000)
    constraints: dict[str, Any] = Field(default_factory=dict)
    token_budget: int = Field(default=1024, ge=1, le=2048)
    query: str | None = Field(default=None, max_length=4_000)
    filters: dict[str, str] | None = None
    top_k: int = Field(default=5, ge=1, le=10)


class RagCitation(StrictModel):
    chunk_id: str
    source: str
    score: float = Field(ge=0, le=1)


class RagResponse(StrictModel):
    answer: str = ""
    citations: list[RagCitation] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)
    refused: bool = False
    used_web_fallback: bool = False
