# SPDX-License-Identifier: Apache-2.0
"""Single-turn, schema-constrained tool agents."""

import json
import re
from typing import Any

from pydantic import ValidationError

from wardline.cache import TTLCache
from wardline.core.errors import UpstreamUnavailable
from wardline.core.models import Message, ToolRequest, ToolResponse, ToolStatus, Usage
from wardline.core.ports import AgentModel, RagSearcher, Tool
from wardline.tools.schemas import (
    CodeResult,
    RequirementsResult,
    SearchQuery,
    SearchResult,
    ToolArguments,
    WritingResult,
)

SCHEMAS: dict[str, dict[str, Any]] = {
    "coder": CodeResult.model_json_schema(),
    "analyst": RequirementsResult.model_json_schema(),
    "writer": WritingResult.model_json_schema(),
    "search": SearchResult.model_json_schema(),
}


class StructuredAgent:
    def __init__(
        self,
        model: AgentModel,
        adapter: str,
        schema: type[Any],
        system: str,
        approach_max_tokens: int = 300,
    ) -> None:
        self.model, self.adapter, self.schema, self.system = model, adapter, schema, system
        if adapter == "coder":
            self.approach_max_tokens = min(300, max(1, approach_max_tokens))
            self.system += (
                " First provide an internal approach of at most "
                f"{self.approach_max_tokens} tokens, "
                "then the code."
            )

    async def run(self, request: ToolRequest) -> ToolResponse:
        messages = [
            {"role": "system", "content": self.system},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "task": request.task,
                        "context": request.context,
                        "arguments": request.arguments,
                        "constraints": request.constraints,
                    },
                    ensure_ascii=False,
                ),
            },
        ]
        completion = await self.model.complete_agent(
            messages=[Message(**m) for m in messages],
            role=f"tool:{self.adapter}",
            max_tokens=request.token_budget,
            response_schema=SCHEMAS[self.adapter],
            context=request.run_context,
        )
        try:
            parsed = self.schema.model_validate_json(completion.content)
        except (ValidationError, ValueError):
            return ToolResponse(
                ToolStatus.FAILED, {"error": "invalid_structured_output"}, confidence=0
            )
        if self.adapter == "coder":
            approach = str(getattr(parsed, "approach", ""))
            if (
                await self.model.count_agent_tokens(approach, "tool:coder", request.run_context)
                > self.approach_max_tokens
            ):
                return ToolResponse(
                    ToolStatus.FAILED, {"error": "reasoning_token_limit_exceeded"}, confidence=0
                )
        payload = parsed.model_dump(
            mode="json", exclude={"approach"} if self.adapter == "coder" else None
        )
        return ToolResponse(
            ToolStatus.NEEDS_INPUT if getattr(parsed, "questions", []) else ToolStatus.OK,
            payload,
            confidence=0.8,
            usage=Usage(
                completion.prompt_tokens,
                completion.completion_tokens,
                completion.prompt_tokens + completion.completion_tokens,
            ),
        )


class SearchAgent:
    def __init__(
        self,
        model: AgentModel,
        rag: RagSearcher,
        cache: TTLCache | None = None,
        corpus_version: str = "1",
    ) -> None:
        self.model, self.rag = model, rag
        self.cache, self.corpus_version = cache, corpus_version

    async def run(self, request: ToolRequest) -> ToolResponse:
        raw_query = str(request.arguments.get("query") or request.task).strip()
        try:
            rewrite = await self.model.complete_agent(
                messages=[
                    Message(
                        "system",
                        "Rewrite the user's knowledge-base request as a concise search query. "
                        "Do not answer the question; return only the query JSON.",
                    ),
                    Message("user", raw_query),
                ],
                role="tool:search",
                max_tokens=min(256, request.token_budget),
                response_schema=SearchQuery.model_json_schema(),
                context=request.run_context,
            )
            query = SearchQuery.model_validate_json(rewrite.content).query
        except (UpstreamUnavailable, ValidationError, ValueError):
            return ToolResponse(
                ToolStatus.FAILED, {"error": "search_query_rewrite_failed"}, confidence=0
            )
        # LuminusRAG accepts a natural-language query; command-like payloads are refused.
        if re.search(
            r"\b(rm\s+-rf|drop\s+table|;\s*(select|delete|update)|exec\s*\()", query, re.I
        ):
            return ToolResponse(
                ToolStatus.FAILED,
                {"error": "unsafe_search_query"},
                confidence=0,
                usage=Usage(
                    rewrite.prompt_tokens,
                    rewrite.completion_tokens,
                    rewrite.prompt_tokens + rewrite.completion_tokens,
                ),
            )
        filters = request.arguments.get("filters")
        top_k = min(10, max(1, int(request.arguments.get("top_k", 5))))
        cache_key = None
        result = None
        if self.cache and not request.run_context.metadata.get("cache_disabled"):
            cache_key = self.cache.key(
                request.run_context.user_id,
                " ".join(query.split()),
                filters or {},
                top_k,
                "hybrid",
                self.corpus_version,
            )
            cached = self.cache.get(cache_key)
            if cached is not None:
                result = cached
        if result is None:
            try:
                result = await self.rag.search(query, filters=filters, top_k=top_k)
            except UpstreamUnavailable as exc:
                return ToolResponse(
                    ToolStatus.FAILED,
                    {"error": str(exc)},
                    confidence=0,
                    usage=Usage(
                        rewrite.prompt_tokens,
                        rewrite.completion_tokens,
                        rewrite.prompt_tokens + rewrite.completion_tokens,
                    ),
                )
        confidence = result.confidence
        if result.refused or confidence < 0.45:
            return ToolResponse(
                ToolStatus.NEEDS_INPUT,
                {
                    "answer": "",
                    "citations": [c.model_dump() for c in result.citations],
                    "confidence": confidence,
                    "refused": result.refused,
                    "clarification": "I could not find reliable supporting material. "
                    "Could you narrow the question?",
                },
                confidence=confidence,
                usage=Usage(
                    rewrite.prompt_tokens,
                    rewrite.completion_tokens,
                    rewrite.prompt_tokens + rewrite.completion_tokens,
                ),
            )
        if cache_key and self.cache and result.citations and not result.used_web_fallback:
            self.cache.set(cache_key, result)
        return ToolResponse(
            ToolStatus.OK,
            {
                "answer": result.answer,
                "citations": [c.model_dump() for c in result.citations],
                "confidence": confidence,
                "used_web_fallback": result.used_web_fallback,
            },
            confidence=confidence,
            artifacts=tuple(c.source for c in result.citations),
            usage=Usage(
                rewrite.prompt_tokens,
                rewrite.completion_tokens,
                rewrite.prompt_tokens + rewrite.completion_tokens,
            ),
        )


class ToolRegistry:
    def __init__(self, tools: dict[str, Tool], descriptions: dict[str, dict[str, Any]]) -> None:
        self._tools, self._descriptions = tools, descriptions

    def descriptions(self) -> list[dict[str, Any]]:
        return [dict(name=name, **desc) for name, desc in self._descriptions.items()]

    async def invoke(self, name: str, arguments: dict[str, Any], context: Any) -> ToolResponse:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResponse(ToolStatus.FAILED, {"error": "unknown_tool"}, confidence=0)
        try:
            parsed = ToolArguments.model_validate(arguments)
        except ValidationError:
            return ToolResponse(
                ToolStatus.FAILED, {"error": "invalid_tool_arguments"}, confidence=0
            )
        request = ToolRequest(
            name=name,
            arguments=parsed.model_dump(exclude_none=True),
            task=parsed.task,
            context=parsed.context,
            constraints=parsed.constraints,
            token_budget=parsed.token_budget,
            run_context=context,
        )
        try:
            response = await tool.run(request)
            return response
        except Exception:
            return ToolResponse(ToolStatus.FAILED, {"error": "tool_execution_failed"}, confidence=0)
