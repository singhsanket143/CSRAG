import json
from typing import Any

from langchain_tavily import TavilySearch
from langchain_tavily._utilities import TavilySearchAPIWrapper

from app.config.settings import Settings
from app.schemas.retrieval import RetrievedChunk

_DEFAULT_MAX_RESULTS = 15
_DEFAULT_INCLUDE_DOMAINS = (
    "moneycontrol.com",
    "wikipedia.org",
    "screener.in",
    "nseindia.com",
    "bseindia.com",
    "economictimes.indiatimes.com",
    "livemint.com",
    "business-standard.com",
    "reuters.com",
    "bloomberg.com",
    "finance.yahoo.com",
    "trendlyne.com",
    "tickertape.in",
    "investing.com",
)


class TavilyWebSearch:
    """CRAG web expand step via Tavily"""

    def __init__(
        self,
        *,
        api_key: str,
        max_results: int = _DEFAULT_MAX_RESULTS,
        include_domains: list[str] | tuple[str, ...] | None = None,
        client: Any | None = None,
        fallback_client: Any | None = None,
    ) -> None:
        if max_results < 1:
            raise ValueError("max_results must be greater than 0")
        domains = (
            list(include_domains)
            if include_domains is not None
            else list(_DEFAULT_INCLUDE_DOMAINS)
        )
        wrapper = TavilySearchAPIWrapper(tavily_api_key=api_key)
        self._client = client or TavilySearch(
            max_results=max_results,
            include_domains=domains or None,
            api_wrapper=wrapper,
        )
        self._fallback_client = fallback_client
        if self._fallback_client is None and client is None and domains:
            self._fallback_client = TavilySearch(
                max_results=max_results,
                api_wrapper=wrapper,
            )

    @classmethod
    def from_settings(cls, settings: Settings) -> "TavilyWebSearch":
        return cls(
            api_key=settings.tavily_api_key,
            max_results=settings.web_search_max_results,
            include_domains=settings.web_search_domains(),
        )

    def search(self, query: str) -> list[RetrievedChunk]:
        chunks = _chunks_from_payload(self._client.invoke({"query": query}))
        if chunks or self._fallback_client is None:
            return chunks
        return _chunks_from_payload(self._fallback_client.invoke({"query": query}))


def _chunks_from_payload(payload: Any) -> list[RetrievedChunk]:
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
