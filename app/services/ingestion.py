import hashlib
from pathlib import Path
from uuid import UUID, uuid4

from app.config.settings import Settings
from app.parsing.pdf_parser import PdfParser
from app.parsing.section_chunker import SectionChunker
from app.repositories.document_repository import (
    DocumentNotFoundError,
    DocumentRepository,
    DuplicateDocumentError,
)
from app.repositories.vector_repository import VectorRepository
from app.schemas.document import Document, DocumentStatus
from app.schemas.pdf import PDFSection


class DocumentCleanupError(Exception):
    def __init__(self, document_id: UUID, detail: str) -> None:
        self.document_id = document_id
        super().__init__(f"document {document_id} was not fully deleted: {detail}")


class IngestionService:
    """Accept PDFs, then parse, chunk, and store them for CSRAG retrieval."""

    def __init__(
        self,
        *,
        settings: Settings,
        documents: DocumentRepository,
        vectors: VectorRepository,
        parser: PdfParser,
        chunker: SectionChunker,
    ) -> None:
        self._settings = settings
        self._documents = documents
        self._vectors = vectors
        self._parser = parser
        self._chunker = chunker

    def accept_upload(self, *, filename: str, content: bytes) -> Document:
        safe_name = Path(filename).name.strip()
        if not safe_name:
            raise ValueError("filename is required")
        if not content:
            raise ValueError("PDF file size must be greater than 0")
        if len(content) > self._parser.max_bytes:
            raise ValueError(
                f"PDF file size {len(content)} exceeds the maximum of {self._parser.max_bytes} bytes"
            )

        upload_dir = Path(self._settings.upload_dir)
        upload_dir.mkdir(parents=True, exist_ok=True)
        storage_path = upload_dir / f"{uuid4()}.pdf"
        storage_path.write_bytes(content)

        try:
            self._parser.validate(storage_path)
            digest = hashlib.sha256(content).hexdigest()
            return self._documents.create(
                filename=safe_name,
                storage_path=str(storage_path),
                content_sha256=digest,
                byte_size=len(content),
            )
        except DuplicateDocumentError:
            storage_path.unlink(missing_ok=True)
            raise
        except Exception:
            storage_path.unlink(missing_ok=True)
            raise

    def process_document(self, document_id: UUID) -> Document:
        document = self._documents.get(document_id)
        if document is None:
            raise DocumentNotFoundError(document_id)

        self._documents.update_status(
            document_id,
            DocumentStatus.PROCESSING,
            error_message=None,
        )
        try:
            parsed = self._parser.parse(Path(document.storage_path))
            sections = [section for section in parsed.sections if section.content.strip()]
            if not sections and parsed.raw_text.strip():
                sections = [PDFSection(title="", content=parsed.raw_text)]
            chunks = self._chunker.chunk_sections(sections, parsed.source)
            if not chunks:
                raise ValueError("no text chunks were extracted from the PDF")
            self._vectors.upsert(document_id, chunks)
            return self._documents.update_status(
                document_id,
                DocumentStatus.READY,
                chunk_count=len(chunks),
                error_message=None,
            )
        except Exception as exc:
            return self._documents.update_status(
                document_id,
                DocumentStatus.FAILED,
                error_message=str(exc) or exc.__class__.__name__,
            )

    def list_documents(self) -> list[Document]:
        return self._documents.list()

    def get_document(self, document_id: UUID) -> Document | None:
        return self._documents.get(document_id)

    def start_reprocess(self, document_id: UUID) -> Document:
        document = self._documents.get(document_id)
        if document is None:
            raise DocumentNotFoundError(document_id)
        return self._documents.update_status(
            document_id,
            DocumentStatus.PROCESSING,
            chunk_count=None,
            error_message=None,
        )

    def process_reprocess(self, document_id: UUID) -> Document:
        document = self._documents.get(document_id)
        if document is None:
            raise DocumentNotFoundError(document_id)
        try:
            self._vectors.delete(document_id)
        except Exception as exc:
            return self._documents.update_status(
                document_id,
                DocumentStatus.FAILED,
                error_message=str(exc) or exc.__class__.__name__,
            )
        return self.process_document(document_id)

    def delete_document(self, document_id: UUID) -> None:
        document = self._documents.get(document_id)
        if document is None:
            raise DocumentNotFoundError(document_id)

        try:
            self._vectors.delete(document_id)
        except Exception as exc:
            raise DocumentCleanupError(
                document_id,
                f"Qdrant chunks were not deleted ({exc})",
            ) from exc

        try:
            Path(document.storage_path).unlink(missing_ok=True)
        except OSError as exc:
            raise DocumentCleanupError(
                document_id,
                f"stored PDF was not deleted ({exc})",
            ) from exc

        if not self._documents.delete(document_id):
            raise DocumentCleanupError(
                document_id,
                "Postgres document row was not deleted",
            )
