import asyncio

from fastapi import HTTPException

from app.schemas.query import QueryRequest, QueryResponse
from app.services.query import QueryService


class QueryController:
    """Map query HTTP actions onto the CSRAG query service."""

    def __init__(self, queries: QueryService) -> None:
        self._queries = queries

    async def query(self, payload: QueryRequest) -> QueryResponse:
        try:
            return await asyncio.to_thread(
                self._queries.ask,
                payload.query,
                payload.max_sources,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
