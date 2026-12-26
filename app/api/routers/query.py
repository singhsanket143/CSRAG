from fastapi import APIRouter, Depends

from app.api.controllers.query import QueryController
from app.api.deps import get_query_controller
from app.schemas.query import QueryRequest, QueryResponse

router = APIRouter(tags=["query"])


@router.post("/query", response_model=QueryResponse)
async def query_documents(
    payload: QueryRequest,
    controller: QueryController = Depends(get_query_controller),
) -> QueryResponse:
    return await controller.query(payload)
