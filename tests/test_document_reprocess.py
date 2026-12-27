from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from langchain_core.documents import Document as LCDocument

from app.config.settings import Settings
from app.main import create_app
from app.schemas.document import Document, DocumentStatus
from app.schemas.pdf import PDFSection, ParsedPdf
from app.services.ingestion import IngestionService


class _FakeDocuments:
    def __init__(self) -> None:
        self._records: dict[UUID, Document] = {}

    def add(self, document: Document) -> None:
        self._records[document.id] = document

    def get(self, document_id: UUID) -> Document | None:
        return self._records.get(document_id)

    def update_status(
        self,
        document_id: UUID,
        status: DocumentStatus,
        *,
        chunk_count: int | None = None,
        error_message: str | None = None,
    ) -> Document:
        current = self._records[document_id]
        updates: dict[str, object] = {
            "status": status,
            "error_message": error_message,
            "updated_at": datetime.now(UTC),
        }
        if status == DocumentStatus.PROCESSING:
            updates["chunk_count"] = None
            updates["error_message"] = None
        elif status == DocumentStatus.READY:
            updates["chunk_count"] = chunk_count
            updates["error_message"] = None
        updated = current.model_copy(update=updates)
        self._records[document_id] = updated
        return updated


class _FakeVectors:
    def __init__(self) -> None:
        self.deleted: list[UUID] = []
        self.upserts: list[tuple[UUID, list[LCDocument]]] = []

    def delete(self, document_id: UUID) -> None:
        self.deleted.append(document_id)

    def upsert(self, document_id: UUID, documents: list[LCDocument]) -> None:
        self.upserts.append((document_id, documents))


class _FakeParser:
    def __init__(self) -> None:
        self.parsed_paths: list[Path] = []
        self.fail = False

    def parse(self, path: Path) -> ParsedPdf:
        self.parsed_paths.append(path)
        if self.fail:
            raise ValueError("parse failed")
        return ParsedPdf(
            sections=[PDFSection(title="Intro", content="Retry this stored PDF.")],
            raw_text="Retry this stored PDF.",
            source=str(path),
        )


class _FakeChunker:
    def chunk_sections(self, sections: list[PDFSection], source: str) -> list[LCDocument]:
        return [
            LCDocument(page_content=section.content, metadata={"source": source})
            for section in sections
        ]


class _Container:
    def __init__(self, ingestion: IngestionService) -> None:
        self.ingestion = ingestion

    def close(self) -> None:
        return None


def _settings() -> Settings:
    return Settings(database_url="postgresql+psycopg://scrag:change-me@localhost:5432/scrag")


def _document(*, storage_path: Path, status: DocumentStatus = DocumentStatus.FAILED) -> Document:
    now = datetime.now(UTC)
    return Document(
        id=uuid4(),
        filename="notes.pdf",
        storage_path=str(storage_path),
        content_sha256="b" * 64,
        byte_size=12,
        status=status,
        chunk_count=None,
        error_message="parse failed" if status == DocumentStatus.FAILED else None,
        created_at=now,
        updated_at=now,
    )


def _client(
    documents: _FakeDocuments,
    vectors: _FakeVectors,
    parser: _FakeParser,
) -> TestClient:
    settings = _settings()
    ingestion = IngestionService(
        settings=settings,
        documents=documents,  # type: ignore[arg-type]
        vectors=vectors,  # type: ignore[arg-type]
        parser=parser,  # type: ignore[arg-type]
        chunker=_FakeChunker(),  # type: ignore[arg-type]
    )
    app = create_app(settings, migrate=False, container=_Container(ingestion))  # type: ignore[arg-type]
    return TestClient(app)


def test_reprocess_returns_202_and_reuses_stored_pdf(tmp_path: Path) -> None:
    pdf_path = tmp_path / "stored.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 stored")
    document = _document(storage_path=pdf_path)
    documents = _FakeDocuments()
    documents.add(document)
    vectors = _FakeVectors()
    parser = _FakeParser()

    with _client(documents, vectors, parser) as client:
        response = client.post(f"/documents/{document.id}/reprocess")
        refreshed = client.get(f"/documents/{document.id}")

    assert response.status_code == 202
    body = response.json()
    assert body["id"] == str(document.id)
    assert body["status"] == "processing"
    assert body["error_message"] is None
    assert parser.parsed_paths == [pdf_path]
    assert document.id in vectors.deleted
    assert vectors.upserts[0][0] == document.id
    assert refreshed.status_code == 200
    assert refreshed.json()["status"] == "ready"
    assert refreshed.json()["chunk_count"] == 1
    assert pdf_path.exists()


def test_reprocess_missing_document_returns_404() -> None:
    documents = _FakeDocuments()
    vectors = _FakeVectors()
    parser = _FakeParser()
    missing_id = uuid4()

    with _client(documents, vectors, parser) as client:
        response = client.post(f"/documents/{missing_id}/reprocess")

    assert response.status_code == 404
    assert response.json()["detail"] == f"document {missing_id} was not found"
    assert parser.parsed_paths == []
    assert vectors.deleted == []


def test_reprocess_parse_failure_sets_failed(tmp_path: Path) -> None:
    pdf_path = tmp_path / "stored.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 stored")
    document = _document(storage_path=pdf_path)
    documents = _FakeDocuments()
    documents.add(document)
    vectors = _FakeVectors()
    parser = _FakeParser()
    parser.fail = True

    with _client(documents, vectors, parser) as client:
        response = client.post(f"/documents/{document.id}/reprocess")
        refreshed = client.get(f"/documents/{document.id}")

    assert response.status_code == 202
    assert parser.parsed_paths == [pdf_path]
    assert refreshed.json()["status"] == "failed"
    assert refreshed.json()["error_message"] == "parse failed"
    assert pdf_path.exists()
