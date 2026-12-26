import json
from typing import Any

from langchain_tavily import TavilySearch 
from langchain_tavily._utilities import TavilySearchAPIWrapper

from app.config.settings import Settings
from app.schemas.retrieval import RetrievedChunk

class TavilyWebSearch:
    """CRAG web expand step via Tavily"""

    def __init__(
        self, 
        *,
        api_key: str, 
        max_results: int = 5,
        client: Any | None = None
    ) -> None:
        self._client = client or TavilySearch(
            max_results=max_results,
            api_wrapper=TavilySearchAPIWrapper(tavily_api_key=api_key),
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> "TavilyWebSearch":
        return cls(api_key=settings.tavily_api_key)


    def search(self, query: str) -> list[RetrievedChunk]:
        payload = self._client.invoke({"query": query})
        chunks: list[RetrievedChunk] = []
        for item in _results_from_payload(payload):
            content = str(item.get("content") or "").strip()
            if not content:
                continue
            chunks.append(
                RetrievedChunk(
                    content=content,
                    source=str(item.get("url") or ""),
                    section_title=str(item.get("title") or ""),
                    origin="web",
                )
            )
        return chunks


def _results_from_payload(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return []
    if not isinstance(payload, dict):
        return []
    results = payload.get("results")
    if not isinstance(results, list):
        return []
    return [item for item in results if isinstance(item, dict)]

    