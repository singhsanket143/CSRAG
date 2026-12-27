from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, UploadFile

from app.api.controllers.documents import DocumentController
from app.api.deps import get_document_controller, get_ingestion_service
from app.schemas.api_document import DocumentListResponse, DocumentResponse
from app.services.ingestion import IngestionService

router = APIRouter(tags=["documents"])


@router.post("/documents", response_model=DocumentResponse, status_code=202)
async def ingest_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    controller: DocumentController = Depends(get_document_controller),
    ingestion: IngestionService = Depends(get_ingestion_service),
) -> DocumentResponse:
    content = await file.read()
    document = await controller.ingest(filename=file.filename or "", content=content)
    background_tasks.add_task(ingestion.process_document, document.id)
    return document


@router.get("/documents", response_model=DocumentListResponse)
async def list_documents(
    controller: DocumentController = Depends(get_document_controller),
) -> DocumentListResponse:
    return await controller.list_documents()


@router.get("/documents/{document_id}", response_model=DocumentResponse)
async def get_document(
    document_id: UUID,
    controller: DocumentController = Depends(get_document_controller),
) -> DocumentResponse:
    return await controller.get_document(document_id)


@router.post(
    "/documents/{document_id}/reprocess",
    response_model=DocumentResponse,
    status_code=202,
)
async def reprocess_document(
    document_id: UUID,
    background_tasks: BackgroundTasks,
    controller: DocumentController = Depends(get_document_controller),
    ingestion: IngestionService = Depends(get_ingestion_service),
) -> DocumentResponse:
    document = await controller.reprocess_document(document_id)
    background_tasks.add_task(ingestion.process_reprocess, document.id)
    return document


@router.delete("/documents/{document_id}", status_code=204)
async def delete_document(
    document_id: UUID,
    controller: DocumentController = Depends(get_document_controller),
) -> None:
    await controller.delete_document(document_id)
