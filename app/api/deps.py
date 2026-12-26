from fastapi import Request

from app.api.controllers.documents import DocumentController
from app.api.controllers.query import QueryController
from app.config.settings import Settings
from app.container import AppContainer
from app.services.ingestion import IngestionService
from app.services.query import QueryService


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_container(request: Request) -> AppContainer:
    container = getattr(request.app.state, "container", None)
    if container is None:
        raise RuntimeError("application container is not initialized")
    return container


def get_ingestion_service(request: Request) -> IngestionService:
    return get_container(request).ingestion


def get_query_service(request: Request) -> QueryService:
    return get_container(request).query


def get_document_controller(request: Request) -> DocumentController:
    return DocumentController(get_ingestion_service(request))


def get_query_controller(request: Request) -> QueryController:
    return QueryController(get_query_service(request))
