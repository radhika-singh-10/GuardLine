# SPDX-License-Identifier: Apache-2.0
"""HTTP adapter for the separately deployed LuminusRAG service."""

import httpx
from pydantic import BaseModel, Field

from wardline.core.errors import UpstreamUnavailable


class RagCitation(BaseModel):
    chunk_id: str
    source: str
    score: float = Field(ge=0, le=1)


class RagResponse(BaseModel):
    answer: str = ""
    citations: list[RagCitation] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)
    refused: bool = False
    used_web_fallback: bool = False


class LuminusRAGClient:
    def __init__(self, base_url: str, timeout_seconds: float = 20.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(timeout=timeout_seconds)

    async def search(
        self,
        query: str,
        *,
        filters: dict[str, str] | None = None,
        top_k: int = 5,
        mode: str = "hybrid",
    ) -> RagResponse:
        if not self._base_url:
            raise UpstreamUnavailable("LuminusRAG URL is not configured")
        try:
            response = await self._client.post(
                f"{self._base_url}/search",
                json={"query": query, "filters": filters or {}, "top_k": top_k, "mode": mode},
            )
            response.raise_for_status()
            return RagResponse.model_validate(response.json())
        except (httpx.HTTPError, ValueError) as exc:
            raise UpstreamUnavailable("LuminusRAG search failed") from exc

    async def health(self) -> bool:
        if not self._base_url:
            return False
        try:
            return (
                await self._client.get(f"{self._base_url}/health", timeout=2)
            ).status_code == 200
        except httpx.HTTPError:
            return False

    async def close(self) -> None:
        await self._client.aclose()
