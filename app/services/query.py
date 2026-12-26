from langgraph.graph.state import CompiledStateGraph

from app.rag.csrag_graph import invoke_csrag_graph
from app.rag.state import GraphState
from app.schemas.query import QueryResponse, QuerySource
from app.schemas.retrieval import RetrievedChunk


class QueryService:
    """Run the compiled CSRAG graph and map the result to the public query contract."""

    def __init__(self, graph: CompiledStateGraph) -> None:
        self._graph = graph

    def ask(self, query: str) -> QueryResponse:
        text = query.strip()
        if not text:
            raise ValueError("query is required")
        state = invoke_csrag_graph(self._graph, text)
        return _to_response(state)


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
