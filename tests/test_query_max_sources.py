from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.main import create_app
from app.services.query import QueryService


class _FakeGraph:
    def invoke(self, payload: dict[str, object]) -> dict[str, object]:
        return {
            "query": payload["query"],
            "answer": "CSRAG answer",
            "abstained": False,
            "documents": [
                {
                    "content": "first source",
                    "source": "notes.pdf",
                    "section_title": "Intro",
                    "document_id": "doc-1",
                    "origin": "local",
                },
                {
                    "content": "second source",
                    "source": "notes.pdf",
                    "section_title": "Body",
                    "document_id": "doc-1",
                    "origin": "local",
                },
                {
                    "content": "third source",
                    "source": "notes.pdf",
                    "section_title": "End",
                    "document_id": "doc-1",
                    "origin": "local",
                },
            ],
        }


class _Container:
    def __init__(self, query: QueryService) -> None:
        self.query = query

    def close(self) -> None:
        return None


def _client() -> TestClient:
    settings = Settings(database_url="postgresql+psycopg://scrag:change-me@localhost:5432/scrag")
    query = QueryService(_FakeGraph())  # type: ignore[arg-type]
    app = create_app(settings, migrate=False, container=_Container(query))  # type: ignore[arg-type]
    return TestClient(app)


def test_query_without_max_sources_returns_every_source() -> None:
    with _client() as client:
        response = client.post("/query", json={"query": "What is CSRAG?"})

    assert response.status_code == 200
    sources = response.json()["sources"]
    assert [source["content"] for source in sources] == [
        "first source",
        "second source",
        "third source",
    ]


def test_query_with_valid_max_sources_returns_first_n_sources() -> None:
    with _client() as client:
        response = client.post("/query", json={"query": "What is CSRAG?", "max_sources": 2})

    assert response.status_code == 200
    sources = response.json()["sources"]
    assert [source["content"] for source in sources] == ["first source", "second source"]


def test_query_with_invalid_max_sources_returns_422() -> None:
    with _client() as client:
        zero = client.post("/query", json={"query": "What is CSRAG?", "max_sources": 0})
        too_many = client.post("/query", json={"query": "What is CSRAG?", "max_sources": 21})
        explicit_null = client.post("/query", json={"query": "What is CSRAG?", "max_sources": None})
        boolean = client.post("/query", json={"query": "What is CSRAG?", "max_sources": True})
        numeric_string = client.post("/query", json={"query": "What is CSRAG?", "max_sources": "2"})

    assert zero.status_code == 422
    assert too_many.status_code == 422
    assert explicit_null.status_code == 422
    assert boolean.status_code == 422
    assert numeric_string.status_code == 422


def test_query_openapi_describes_optional_non_nullable_max_sources() -> None:
    with _client() as client:
        schema = client.get("/openapi.json").json()["components"]["schemas"]["QueryRequest"]

    max_sources = schema["properties"]["max_sources"]
    assert "max_sources" not in schema.get("required", [])
    assert max_sources.get("type") == "integer"
    assert max_sources.get("minimum") == 1
    assert max_sources.get("maximum") == 20
    assert "anyOf" not in max_sources
    assert "default" not in max_sources or max_sources["default"] is not None
