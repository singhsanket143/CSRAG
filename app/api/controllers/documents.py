import asyncio
from uuid import UUID

from fastapi import HTTPException

from app.repositories.document_repository import DocumentNotFoundError, DuplicateDocumentError
from app.schemas.api_document import (
    DocumentChunkListResponse,
    DocumentChunkResponse,
    DocumentListResponse,
    DocumentResponse,
)
from app.schemas.document import Document
from app.services.ingestion import DocumentFailedError, IngestionService


class DocumentController:
    """Map document HTTP actions onto the ingestion service."""

    def __init__(self, ingestion: IngestionService) -> None:
        self._ingestion = ingestion

    async def ingest(self, *, filename: str, content: bytes) -> DocumentResponse:
        try:
            document = await asyncio.to_thread(
                self._ingestion.accept_upload,
                filename=filename,
                content=content,
            )
        except DuplicateDocumentError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _to_response(document)

    async def list_documents(self) -> DocumentListResponse:
        documents = await asyncio.to_thread(self._ingestion.list_documents)
        return DocumentListResponse(documents=[_to_response(document) for document in documents])

    async def get_document(self, document_id: UUID) -> DocumentResponse:
        document = await asyncio.to_thread(self._ingestion.get_document, document_id)
        if document is None:
            raise HTTPException(
                status_code=404,
                detail=str(DocumentNotFoundError(document_id)),
            )
        return _to_response(document)

    async def list_chunks(
        self,
        document_id: UUID,
        *,
        limit: int,
        offset: int,
    ) -> DocumentChunkListResponse:
        try:
            chunks, total = await asyncio.to_thread(
                self._ingestion.list_chunks,
                document_id,
                limit=limit,
                offset=offset,
            )
        except DocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except DocumentFailedError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return DocumentChunkListResponse(
            document_id=document_id,
            total=total,
            limit=limit,
            offset=offset,
            chunks=[
                DocumentChunkResponse(
                    content=chunk.content,
                    section_title=chunk.section_title,
                    source=chunk.source,
                    chunk_index=chunk.chunk_index,
                )
                for chunk in chunks
            ],
        )


def _to_response(document: Document) -> DocumentResponse:
    return DocumentResponse(
        id=document.id,
        filename=document.filename,
        byte_size=document.byte_size,
        status=document.status,
        chunk_count=document.chunk_count,
        error_message=document.error_message,
        created_at=document.created_at,
        updated_at=document.updated_at,
    )
