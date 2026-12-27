from app.rag.web_search import TavilyWebSearch


class _FakeClient:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.queries: list[str] = []

    def invoke(self, payload: dict) -> dict:
        self.queries.append(str(payload.get("query") or ""))
        return self.payload


def test_web_search_returns_up_to_client_results() -> None:
    client = _FakeClient(
        {
            "results": [
                {
                    "title": f"Result {index}",
                    "url": f"https://www.moneycontrol.com/news/{index}",
                    "content": f"Evidence {index}",
                }
                for index in range(1, 16)
            ]
        }
    )
    searcher = TavilyWebSearch(
        api_key="test",
        max_results=15,
        include_domains=["moneycontrol.com"],
        client=client,
        fallback_client=_FakeClient({"results": []}),
    )

    chunks = searcher.search("Milky Mist share price")

    assert len(chunks) == 15
    assert chunks[0].origin == "web"
    assert "moneycontrol.com" in chunks[0].source


def test_web_search_falls_back_when_preferred_domains_are_empty() -> None:
    preferred = _FakeClient({"results": []})
    fallback = _FakeClient(
        {
            "results": [
                {
                    "title": "FIFA World Cup",
                    "url": "https://en.wikipedia.org/wiki/2022_FIFA_World_Cup",
                    "content": "Argentina won the 2022 FIFA World Cup.",
                }
            ]
        }
    )
    searcher = TavilyWebSearch(
        api_key="test",
        max_results=15,
        include_domains=["moneycontrol.com"],
        client=preferred,
        fallback_client=fallback,
    )

    chunks = searcher.search("Who won the 2022 FIFA World Cup?")

    assert len(chunks) == 1
    assert "Argentina" in chunks[0].content
    assert fallback.queries == ["Who won the 2022 FIFA World Cup?"]
