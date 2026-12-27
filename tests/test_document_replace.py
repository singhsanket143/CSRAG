from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from langchain_core.documents import Document as LCDocument

from app.config.settings import Settings
from app.main import create_app
from app.repositories.document_repository import DocumentNotFoundError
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

    def replace_file(
        self,
        document_id: UUID,
        *,
        filename: str,
        storage_path: str,
        byte_size: int,
    ) -> Document:
        current = self._records.get(document_id)
        if current is None:
            raise DocumentNotFoundError(document_id)
        updated = current.model_copy(
            update={
                "filename": filename,
                "storage_path": storage_path,
                "byte_size": byte_size,
                "status": DocumentStatus.UPLOADED,
                "chunk_count": None,
                "error_message": None,
                "updated_at": datetime.now(UTC),
            }
        )
        self._records[document_id] = updated
        return updated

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
        if status == DocumentStatus.READY:
            updates["chunk_count"] = chunk_count
            updates["error_message"] = None
        updated = current.model_copy(update=updates)
        self._records[document_id] = updated
        return updated


class _FakeVectors:
    def __init__(self) -> None:
        self.upserts: list[tuple[UUID, list[LCDocument]]] = []

    def upsert(self, document_id: UUID, documents: list[LCDocument]) -> None:
        self.upserts.append((document_id, documents))


class _FakeParser:
    max_bytes = 1024 * 1024

    def __init__(self) -> None:
        self.parsed_paths: list[Path] = []

    def validate(self, pdf_path: Path) -> None:
        if not pdf_path.is_file():
            raise FileNotFoundError(f"PDF file was not found: {pdf_path}")

    def parse(self, path: Path) -> ParsedPdf:
        self.parsed_paths.append(path)
        return ParsedPdf(
            sections=[PDFSection(title="Intro", content="Replacement PDF text.")],
            raw_text="Replacement PDF text.",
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


def _settings(upload_dir: Path) -> Settings:
    return Settings(
        database_url="postgresql+psycopg://scrag:change-me@localhost:5432/scrag",
        upload_dir=str(upload_dir),
    )


def _document(
    *,
    storage_path: Path,
    status: DocumentStatus = DocumentStatus.READY,
    document_id: UUID | None = None,
) -> Document:
    now = datetime.now(UTC)
    return Document(
        id=document_id or uuid4(),
        filename="original.pdf",
        storage_path=str(storage_path),
        content_sha256="d" * 64,
        byte_size=16,
        status=status,
        chunk_count=1 if status == DocumentStatus.READY else None,
        error_message=None,
        created_at=now,
        updated_at=now,
    )


def _client(
    upload_dir: Path,
    documents: _FakeDocuments,
    vectors: _FakeVectors,
    parser: _FakeParser,
) -> TestClient:
    settings = _settings(upload_dir)
    ingestion = IngestionService(
        settings=settings,
        documents=documents,  # type: ignore[arg-type]
        vectors=vectors,  # type: ignore[arg-type]
        parser=parser,  # type: ignore[arg-type]
        chunker=_FakeChunker(),  # type: ignore[arg-type]
    )
    app = create_app(settings, migrate=False, container=_Container(ingestion))  # type: ignore[arg-type]
    return TestClient(app)


def test_replace_missing_document_returns_404(tmp_path: Path) -> None:
    documents = _FakeDocuments()
    vectors = _FakeVectors()
    parser = _FakeParser()
    missing_id = uuid4()

    with _client(tmp_path, documents, vectors, parser) as client:
        response = client.put(
            f"/documents/{missing_id}",
            files={"file": ("replacement.pdf", b"%PDF-1.4 replacement", "application/pdf")},
        )

    assert response.status_code == 404
    assert response.json()["detail"] == f"document {missing_id} was not found"
    assert vectors.upserts == []


def test_replace_keeps_id_and_hash_then_upserts_new_chunks(tmp_path: Path) -> None:
    original_path = tmp_path / "original.pdf"
    original_path.write_bytes(b"%PDF-1.4 original")
    document = _document(storage_path=original_path)
    documents = _FakeDocuments()
    documents.add(document)
    vectors = _FakeVectors()
    parser = _FakeParser()
    replacement = b"%PDF-1.4 replacement"

    with _client(tmp_path, documents, vectors, parser) as client:
        response = client.put(
            f"/documents/{document.id}",
            files={"file": ("replacement.pdf", replacement, "application/pdf")},
        )
        refreshed = client.get(f"/documents/{document.id}")

    stored = documents.get(document.id)
    assert response.status_code == 202
    body = response.json()
    assert body["id"] == str(document.id)
    assert body["filename"] == "replacement.pdf"
    assert body["status"] == "uploaded"
    assert stored is not None
    assert stored.id == document.id
    assert stored.content_sha256 == document.content_sha256
    assert Path(stored.storage_path).read_bytes() == replacement
    assert parser.parsed_paths == [Path(stored.storage_path)]
    assert len(vectors.upserts) == 1
    assert vectors.upserts[0][0] == document.id
    assert vectors.upserts[0][1][0].page_content == "Replacement PDF text."
    assert refreshed.status_code == 200
    assert refreshed.json()["status"] == "ready"
    assert refreshed.json()["chunk_count"] == 1


def test_replace_while_processing_still_queues_upsert(tmp_path: Path) -> None:
    original_path = tmp_path / "original.pdf"
    original_path.write_bytes(b"%PDF-1.4 original")
    document = _document(storage_path=original_path, status=DocumentStatus.PROCESSING)
    documents = _FakeDocuments()
    documents.add(document)
    vectors = _FakeVectors()
    parser = _FakeParser()

    with _client(tmp_path, documents, vectors, parser) as client:
        response = client.put(
            f"/documents/{document.id}",
            files={"file": ("replacement.pdf", b"%PDF-1.4 replacement", "application/pdf")},
        )

    stored = documents.get(document.id)
    assert response.status_code == 202
    assert response.json()["id"] == str(document.id)
    assert stored is not None
    assert stored.content_sha256 == document.content_sha256
    assert len(vectors.upserts) == 1
    assert vectors.upserts[0][0] == document.id
