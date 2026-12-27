import asyncio

from fastapi import HTTPException

from app.repositories.document_repository import DocumentNotFoundError
from app.schemas.query import QueryRequest, QueryResponse
from app.services.query import DocumentNotReadyError, QueryService


class QueryController:
    """Map query HTTP actions onto the CSRAG query service."""

    def __init__(self, queries: QueryService) -> None:
        self._queries = queries

    async def query(self, payload: QueryRequest) -> QueryResponse:
        try:
            return await asyncio.to_thread(
                self._queries.ask,
                payload.query,
                payload.document_id,
            )
        except DocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except DocumentNotReadyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
