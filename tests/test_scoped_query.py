from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from langchain_core.documents import Document as LCDocument
from langchain_core.embeddings import Embeddings
from qdrant_client import QdrantClient

from app.config.settings import Settings
from app.main import create_app
from app.repositories.vector_repository import VectorRepository
from app.schemas.document import Document, DocumentStatus
from app.services.query import QueryService


class _FakeDocuments:
    def __init__(self) -> None:
        self._records: dict[UUID, Document] = {}

    def add(self, document: Document) -> None:
        self._records[document.id] = document

    def get(self, document_id: UUID) -> Document | None:
        return self._records.get(document_id)


class _FakeGraph:
    def __init__(self) -> None:
        self.invocations: list[dict[str, object]] = []

    def invoke(self, payload: dict[str, object]) -> dict[str, object]:
        self.invocations.append(payload)
        document_id = str(payload.get("document_id") or "")
        return {
            "query": payload["query"],
            "answer": "scoped answer" if document_id else "collection answer",
            "abstained": False,
            "documents": [
                {
                    "content": "retrieved passage",
                    "source": "notes.pdf",
                    "section_title": "Intro",
                    "document_id": document_id or "collection-doc",
                    "origin": "local",
                }
            ],
        }


class _TinyEmbeddings(Embeddings):
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[float(len(text) or 1), 1.0, 0.0] for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return [float(len(text) or 1), 1.0, 0.0]


class _Container:
    def __init__(self, query: QueryService) -> None:
        self.query = query

    def close(self) -> None:
        return None


def _settings() -> Settings:
    return Settings(database_url="postgresql+psycopg://scrag:change-me@localhost:5432/scrag")


def _document(*, status: DocumentStatus, document_id: UUID | None = None) -> Document:
    now = datetime.now(UTC)
    return Document(
        id=document_id or uuid4(),
        filename="notes.pdf",
        storage_path="/tmp/notes.pdf",
        content_sha256="c" * 64,
        byte_size=12,
        status=status,
        chunk_count=1 if status == DocumentStatus.READY else None,
        error_message=None,
        created_at=now,
        updated_at=now,
    )


def _client(documents: _FakeDocuments, graph: _FakeGraph) -> TestClient:
    settings = _settings()
    query = QueryService(graph, documents)  # type: ignore[arg-type]
    app = create_app(settings, migrate=False, container=_Container(query))  # type: ignore[arg-type]
    return TestClient(app)


def test_unscoped_query_keeps_collection_behavior() -> None:
    documents = _FakeDocuments()
    graph = _FakeGraph()

    with _client(documents, graph) as client:
        response = client.post("/query", json={"query": "What is CSRAG?"})

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "collection answer"
    assert body["sources"][0]["document_id"] == "collection-doc"
    assert graph.invocations == [{"query": "What is CSRAG?", "max_loops": 3}]


def test_scoped_query_returns_404_when_document_is_missing() -> None:
    documents = _FakeDocuments()
    graph = _FakeGraph()
    missing_id = uuid4()

    with _client(documents, graph) as client:
        response = client.post(
            "/query",
            json={"query": "What is CSRAG?", "document_id": str(missing_id)},
        )

    assert response.status_code == 404
    assert response.json()["detail"] == f"document {missing_id} was not found"
    assert graph.invocations == []


def test_scoped_query_returns_409_when_document_is_not_ready() -> None:
    document = _document(status=DocumentStatus.FAILED)
    documents = _FakeDocuments()
    documents.add(document)
    graph = _FakeGraph()

    with _client(documents, graph) as client:
        response = client.post(
            "/query",
            json={"query": "What is CSRAG?", "document_id": str(document.id)},
        )

    assert response.status_code == 409
    assert "is not ready" in response.json()["detail"]
    assert graph.invocations == []


def test_scoped_query_runs_graph_with_document_id() -> None:
    document = _document(status=DocumentStatus.READY)
    documents = _FakeDocuments()
    documents.add(document)
    graph = _FakeGraph()

    with _client(documents, graph) as client:
        response = client.post(
            "/query",
            json={"query": "What is CSRAG?", "document_id": str(document.id)},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "scoped answer"
    assert body["sources"][0]["document_id"] == str(document.id)
    assert graph.invocations == [
        {
            "query": "What is CSRAG?",
            "max_loops": 3,
            "document_id": str(document.id),
        }
    ]


def test_vector_search_filters_to_one_document() -> None:
    repository = VectorRepository(
        client=QdrantClient(":memory:"),
        collection_name="documents",
        search_k=10,
        embedding=_TinyEmbeddings(),
    )
    keep_id = uuid4()
    other_id = uuid4()
    repository.upsert(keep_id, [LCDocument(page_content="keep this scoped chunk")])
    repository.upsert(other_id, [LCDocument(page_content="other collection chunk")])

    scoped = repository.search("chunk", document_id=keep_id)
    unscoped = repository.search("chunk")

    assert [hit.metadata.get("document_id") for hit in scoped] == [str(keep_id)]
    assert {hit.metadata.get("document_id") for hit in unscoped} == {str(keep_id), str(other_id)}
