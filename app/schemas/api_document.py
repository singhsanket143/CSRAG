from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.schemas.document import DocumentStatus


class DocumentResponse(BaseModel):
    """Public document record returned by ingest and status endpoints."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    filename: str
    byte_size: int
    status: DocumentStatus
    chunk_count: int | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class DocumentListResponse(BaseModel):
    """Public list of ingested documents."""

    model_config = ConfigDict(frozen=True)

    documents: list[DocumentResponse]


class DocumentChunkResponse(BaseModel):
    """One indexed chunk stored for a document."""

    model_config = ConfigDict(frozen=True)

    content: str
    section_title: str = ""
    source: str = ""
    chunk_index: int


class DocumentChunkListResponse(BaseModel):
    """A page of indexed chunks for one document."""

    model_config = ConfigDict(frozen=True)

    document_id: UUID
    total: int
    limit: int
    offset: int
    chunks: list[DocumentChunkResponse]
