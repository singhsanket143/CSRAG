from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.main import create_app
from app.schemas.document import Document, DocumentStatus
from app.services.ingestion import IngestionService


class _FakeDocuments:
    def __init__(self) -> None:
        self._records: list[Document] = []
        self.list_status: DocumentStatus | None | object = _UNSET

    def add(self, document: Document) -> None:
        self._records.append(document)

    def list(self, status: DocumentStatus | None = None) -> list[Document]:
        self.list_status = status
        if status is None:
            return list(self._records)
        return [document for document in self._records if document.status == status]


_UNSET = object()


class _Container:
    def __init__(self, ingestion: IngestionService) -> None:
        self.ingestion = ingestion

    def close(self) -> None:
        return None


def _settings() -> Settings:
    return Settings(database_url="postgresql+psycopg://scrag:change-me@localhost:5432/scrag")


def _document(*, filename: str, status: DocumentStatus) -> Document:
    now = datetime.now(UTC)
    return Document(
        id=uuid4(),
        filename=filename,
        storage_path=str(Path("/tmp") / filename),
        content_sha256=uuid4().hex + uuid4().hex,
        byte_size=12,
        status=status,
        chunk_count=1 if status == DocumentStatus.READY else None,
        error_message=None,
        created_at=now,
        updated_at=now,
    )


def _client(documents: _FakeDocuments) -> TestClient:
    settings = _settings()
    ingestion = IngestionService(
        settings=settings,
        documents=documents,  # type: ignore[arg-type]
        vectors=object(),  # type: ignore[arg-type]
        parser=object(),  # type: ignore[arg-type]
        chunker=object(),  # type: ignore[arg-type]
    )
    app = create_app(settings, migrate=False, container=_Container(ingestion))  # type: ignore[arg-type]
    return TestClient(app)


def test_list_documents_without_status_returns_all() -> None:
    documents = _FakeDocuments()
    ready = _document(filename="ready.pdf", status=DocumentStatus.READY)
    failed = _document(filename="failed.pdf", status=DocumentStatus.FAILED)
    documents.add(ready)
    documents.add(failed)

    with _client(documents) as client:
        response = client.get("/documents")

    assert response.status_code == 200
    ids = {item["id"] for item in response.json()["documents"]}
    assert ids == {str(ready.id), str(failed.id)}
    assert documents.list_status is None


def test_list_documents_filters_by_valid_status() -> None:
    documents = _FakeDocuments()
    ready = _document(filename="ready.pdf", status=DocumentStatus.READY)
    failed = _document(filename="failed.pdf", status=DocumentStatus.FAILED)
    documents.add(ready)
    documents.add(failed)

    with _client(documents) as client:
        response = client.get("/documents", params={"status": "ready"})

    assert response.status_code == 200
    payload = response.json()["documents"]
    assert [item["id"] for item in payload] == [str(ready.id)]
    assert payload[0]["status"] == "ready"
    assert documents.list_status == DocumentStatus.READY


def test_list_documents_rejects_invalid_status() -> None:
    documents = _FakeDocuments()
    documents.add(_document(filename="ready.pdf", status=DocumentStatus.READY))

    with _client(documents) as client:
        response = client.get("/documents", params={"status": "archived"})

    assert response.status_code == 422
    assert documents.list_status is _UNSET
