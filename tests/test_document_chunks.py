from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.main import create_app
from app.repositories.vector_repository import StoredChunk
from app.schemas.document import Document, DocumentStatus
from app.services.ingestion import IngestionService


class _FakeDocuments:
    def __init__(self) -> None:
        self._records: dict[UUID, Document] = {}

    def add(self, document: Document) -> None:
        self._records[document.id] = document

    def get(self, document_id: UUID) -> Document | None:
        return self._records.get(document_id)


class _FakeVectors:
    def __init__(self) -> None:
        self._chunks: dict[UUID, list[StoredChunk]] = {}
        self.calls: list[tuple[UUID, int, int]] = []

    def add(self, document_id: UUID, chunks: list[StoredChunk]) -> None:
        self._chunks[document_id] = chunks

    def list_chunks(
        self,
        document_id: UUID,
        *,
        limit: int,
        offset: int,
    ) -> tuple[list[StoredChunk], int]:
        self.calls.append((document_id, limit, offset))
        chunks = self._chunks.get(document_id, [])
        return chunks[offset : offset + limit], len(chunks)


class _Container:
    def __init__(self, ingestion: IngestionService) -> None:
        self.ingestion = ingestion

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
        content_sha256="e" * 64,
        byte_size=12,
        status=status,
        chunk_count=2 if status == DocumentStatus.READY else None,
        error_message="parse failed" if status == DocumentStatus.FAILED else None,
        created_at=now,
        updated_at=now,
    )


def _client(documents: _FakeDocuments, vectors: _FakeVectors) -> TestClient:
    settings = _settings()
    ingestion = IngestionService(
        settings=settings,
        documents=documents,  # type: ignore[arg-type]
        vectors=vectors,  # type: ignore[arg-type]
        parser=object(),  # type: ignore[arg-type]
        chunker=object(),  # type: ignore[arg-type]
    )
    app = create_app(settings, migrate=False, container=_Container(ingestion))  # type: ignore[arg-type]
    return TestClient(app)


def test_list_chunks_missing_document_returns_404() -> None:
    documents = _FakeDocuments()
    vectors = _FakeVectors()
    missing_id = uuid4()

    with _client(documents, vectors) as client:
        response = client.get(f"/documents/{missing_id}/chunks")

    assert response.status_code == 404
    assert response.json()["detail"] == f"document {missing_id} was not found"
    assert vectors.calls == []


def test_list_chunks_failed_document_returns_409() -> None:
    document = _document(status=DocumentStatus.FAILED)
    documents = _FakeDocuments()
    documents.add(document)
    vectors = _FakeVectors()

    with _client(documents, vectors) as client:
        response = client.get(f"/documents/{document.id}/chunks")

    assert response.status_code == 409
    assert response.json()["detail"] == f"document {document.id} failed ingest"
    assert vectors.calls == []


def test_list_chunks_ready_document_returns_first_page() -> None:
    document = _document(status=DocumentStatus.READY)
    documents = _FakeDocuments()
    documents.add(document)
    vectors = _FakeVectors()
    vectors.add(
        document.id,
        [
            StoredChunk(
                content="first chunk",
                section_title="Intro",
                source="notes.pdf",
                chunk_index=0,
            ),
            StoredChunk(
                content="second chunk",
                section_title="Body",
                source="notes.pdf",
                chunk_index=1,
            ),
        ],
    )

    with _client(documents, vectors) as client:
        response = client.get(f"/documents/{document.id}/chunks")

    assert response.status_code == 200
    body = response.json()
    assert body["document_id"] == str(document.id)
    assert body["total"] == 2
    assert body["limit"] == 20
    assert body["offset"] == 0
    assert body["chunks"] == [
        {
            "content": "first chunk",
            "section_title": "Intro",
            "source": "notes.pdf",
            "chunk_index": 0,
        },
        {
            "content": "second chunk",
            "section_title": "Body",
            "source": "notes.pdf",
            "chunk_index": 1,
        },
    ]
    assert vectors.calls == [(document.id, 20, 0)]
