from uuid import UUID

from langgraph.graph.state import CompiledStateGraph

from app.rag.csrag_graph import invoke_csrag_graph
from app.rag.state import GraphState
from app.repositories.document_repository import DocumentNotFoundError, DocumentRepository
from app.schemas.document import DocumentStatus
from app.schemas.query import QueryResponse, QuerySource
from app.schemas.retrieval import RetrievedChunk


class DocumentNotReadyError(Exception):
    def __init__(self, document_id: UUID, status: DocumentStatus) -> None:
        self.document_id = document_id
        self.status = status
        super().__init__(f"document {document_id} is not ready (status {status})")


class QueryService:
    """Run the compiled CSRAG graph and map the result to the public query contract."""

    def __init__(self, graph: CompiledStateGraph, documents: DocumentRepository) -> None:
        self._graph = graph
        self._documents = documents

    def ask(self, query: str, document_id: UUID | None = None) -> QueryResponse:
        text = query.strip()
        if not text:
            raise ValueError("query is required")
        scoped_id = self._ready_document_id(document_id)
        state = invoke_csrag_graph(self._graph, text, document_id=scoped_id)
        return _to_response(state)

    def _ready_document_id(self, document_id: UUID | None) -> str | None:
        if document_id is None:
            return None
        document = self._documents.get(document_id)
        if document is None:
            raise DocumentNotFoundError(document_id)
        if document.status != DocumentStatus.READY:
            raise DocumentNotReadyError(document_id, document.status)
        return str(document_id)


def _to_response(state: GraphState) -> QueryResponse:
    return QueryResponse(
        query=state.query,
        answer=state.answer,
        abstained=state.abstained,
        support=state.support,
        verdict=state.verdict,
        sources=[_to_source(chunk) for chunk in state.documents],
    )


def _to_source(chunk: RetrievedChunk) -> QuerySource:
    return QuerySource(
        content=chunk.content,
        source=chunk.source,
        section_title=chunk.section_title,
        document_id=chunk.document_id,
        origin=chunk.origin,
    )
