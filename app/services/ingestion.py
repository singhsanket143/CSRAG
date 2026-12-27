import hashlib
import threading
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
from app.repositories.vector_repository import StoredChunk, VectorRepository
from app.schemas.document import Document, DocumentStatus
from app.schemas.pdf import PDFSection


class DocumentFailedError(Exception):
    def __init__(self, document_id: UUID) -> None:
        self.document_id = document_id
        super().__init__(f"document {document_id} failed ingest")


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
        self._chunk_index_locks: dict[UUID, threading.Lock] = {}
        self._chunk_index_locks_guard = threading.Lock()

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

    def list_chunks(
        self,
        document_id: UUID,
        *,
        limit: int,
        offset: int,
    ) -> tuple[list[StoredChunk], int]:
        document = self._documents.get(document_id)
        if document is None:
            raise DocumentNotFoundError(document_id)
        if document.status == DocumentStatus.FAILED:
            raise DocumentFailedError(document_id)
        self._restore_chunk_indexes_if_needed(document)
        return self._vectors.list_chunks(document_id, limit=limit, offset=offset)

    def _restore_chunk_indexes_if_needed(self, document: Document) -> None:
        if not self._vectors.missing_chunk_indexes(document.id):
            return
        lock = self._chunk_index_lock(document.id)
        with lock:
            if not self._vectors.missing_chunk_indexes(document.id):
                return
            try:
                parsed = self._parser.parse(Path(document.storage_path))
                sections = [section for section in parsed.sections if section.content.strip()]
                if not sections and parsed.raw_text.strip():
                    sections = [PDFSection(title="", content=parsed.raw_text)]
                chunks = self._chunker.chunk_sections(sections, parsed.source)
                self._vectors.restore_chunk_indexes(
                    document.id,
                    [chunk.page_content for chunk in chunks],
                )
            except Exception:
                return

    def _chunk_index_lock(self, document_id: UUID) -> threading.Lock:
        with self._chunk_index_locks_guard:
            lock = self._chunk_index_locks.get(document_id)
            if lock is None:
                lock = threading.Lock()
                self._chunk_index_locks[document_id] = lock
            return lock
