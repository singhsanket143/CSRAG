from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.rag.web_search import TavilyWebSearch

QUERY = "What is the recent news on centum electronics regarding defence pacts?"


class _SearchSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    tavily_api_key: str = Field(default="", alias="TAVILY_API_KEY")


def main() -> None:
    settings = _SearchSettings()
    if not settings.tavily_api_key:
        raise SystemExit("TAVILY_API_KEY is missing from the environment or .env")

    searcher = TavilyWebSearch(api_key=settings.tavily_api_key)
    print(f"query: {QUERY}")
    chunks = searcher.search(QUERY)
    print(f"results: {len(chunks)}")
    if not chunks:
        raise SystemExit("TavilyWebSearch returned no chunks")

    for index, chunk in enumerate(chunks, start=1):
        print()
        print(f"{index}. {chunk.section_title}")
        print(f"   source: {chunk.source}")
        print(f"   origin: {chunk.origin}")
        print(f"   content: {chunk.content}")


if __name__ == "__main__":
    main()
