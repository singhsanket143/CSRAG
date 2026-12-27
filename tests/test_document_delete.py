from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from langchain_core.documents import Document as LCDocument
from langchain_core.embeddings import Embeddings
from qdrant_client import QdrantClient

from app.config.settings import Settings
from app.main import create_app
from app.repositories.vector_repository import VectorRepository
from app.schemas.document import Document, DocumentStatus
from app.services.ingestion import IngestionService


class _FakeDocuments:
    def __init__(self) -> None:
        self._records: dict[UUID, Document] = {}

    def add(self, document: Document) -> None:
        self._records[document.id] = document

    def get(self, document_id: UUID) -> Document | None:
        return self._records.get(document_id)

    def delete(self, document_id: UUID) -> bool:
        return self._records.pop(document_id, None) is not None


class _FakeVectors:
    def __init__(self) -> None:
        self.deleted: list[UUID] = []
        self.fail = False
        self.remaining: set[UUID] = set()

    def delete(self, document_id: UUID) -> None:
        if self.fail:
            raise RuntimeError("qdrant unavailable")
        self.deleted.append(document_id)
        self.remaining.discard(document_id)


class _TinyEmbeddings(Embeddings):
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[float(len(text) or 1), 1.0, 0.0] for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return [float(len(text) or 1), 1.0, 0.0]


class _Container:
    def __init__(self, ingestion: IngestionService) -> None:
        self.ingestion = ingestion

    def close(self) -> None:
        return None


def _settings() -> Settings:
    return Settings(database_url="postgresql+psycopg://scrag:change-me@localhost:5432/scrag")


def _document(*, storage_path: Path, document_id: UUID | None = None) -> Document:
    now = datetime.now(UTC)
    return Document(
        id=document_id or uuid4(),
        filename="notes.pdf",
        storage_path=str(storage_path),
        content_sha256="a" * 64,
        byte_size=12,
        status=DocumentStatus.READY,
        chunk_count=1,
        error_message=None,
        created_at=now,
        updated_at=now,
    )


def _client(
    documents: _FakeDocuments,
    vectors: _FakeVectors,
) -> TestClient:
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


def test_delete_document_removes_row_chunks_and_file(tmp_path: Path) -> None:
    pdf_path = tmp_path / "stored.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 test")
    document = _document(storage_path=pdf_path)
    documents = _FakeDocuments()
    documents.add(document)
    vectors = _FakeVectors()
    vectors.remaining.add(document.id)

    with _client(documents, vectors) as client:
        response = client.delete(f"/documents/{document.id}")
        missing = client.get(f"/documents/{document.id}")

    assert response.status_code == 204
    assert response.content == b""
    assert missing.status_code == 404
    assert documents.get(document.id) is None
    assert document.id in vectors.deleted
    assert document.id not in vectors.remaining
    assert not pdf_path.exists()


def test_delete_missing_document_returns_404() -> None:
    documents = _FakeDocuments()
    vectors = _FakeVectors()
    missing_id = uuid4()

    with _client(documents, vectors) as client:
        response = client.delete(f"/documents/{missing_id}")

    assert response.status_code == 404
    assert response.json()["detail"] == f"document {missing_id} was not found"
    assert vectors.deleted == []


def test_delete_qdrant_failure_does_not_claim_success(tmp_path: Path) -> None:
    pdf_path = tmp_path / "stored.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 test")
    document = _document(storage_path=pdf_path)
    documents = _FakeDocuments()
    documents.add(document)
    vectors = _FakeVectors()
    vectors.fail = True
    vectors.remaining.add(document.id)

    with _client(documents, vectors) as client:
        response = client.delete(f"/documents/{document.id}")
        remaining = client.get(f"/documents/{document.id}")

    assert response.status_code == 500
    assert "Qdrant chunks were not deleted" in response.json()["detail"]
    assert remaining.status_code == 200
    assert documents.get(document.id) is not None
    assert pdf_path.exists()
    assert document.id in vectors.remaining


def test_delete_file_failure_does_not_claim_success(tmp_path: Path) -> None:
    stored_dir = tmp_path / "stored.pdf"
    stored_dir.mkdir()
    document = _document(storage_path=stored_dir)
    documents = _FakeDocuments()
    documents.add(document)
    vectors = _FakeVectors()
    vectors.remaining.add(document.id)

    with _client(documents, vectors) as client:
        response = client.delete(f"/documents/{document.id}")
        remaining = client.get(f"/documents/{document.id}")

    assert response.status_code == 500
    assert "stored PDF was not deleted" in response.json()["detail"]
    assert remaining.status_code == 200
    assert documents.get(document.id) is not None
    assert stored_dir.exists()


def test_vector_repository_deletes_only_matching_document_chunks() -> None:
    repository = VectorRepository(
        client=QdrantClient(":memory:"),
        collection_name="documents",
        embedding=_TinyEmbeddings(),
    )
    keep_id = uuid4()
    drop_id = uuid4()
    repository.upsert(keep_id, [LCDocument(page_content="keep this chunk")])
    repository.upsert(drop_id, [LCDocument(page_content="drop this chunk")])

    repository.delete(drop_id)

    remaining, _ = repository.client.scroll(
        collection_name="documents",
        with_payload=True,
        limit=10,
    )
    remaining_ids = {
        (point.payload or {}).get("metadata", {}).get("document_id") for point in remaining
    }
    assert remaining_ids == {str(keep_id)}
