from collections.abc import Callable

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.rag.crag_nodes import CragNodes
from app.rag.routing import (
    route_after_grade,
    route_after_retrieval,
    route_after_rewrite,
    route_after_support,
    route_after_utility,
)
from app.rag.srag_nodes import SragNodes
from app.rag.state import GraphState

NodeFn = Callable[[GraphState], GraphState]
_MAX_LOOPS = 3


def expand_with_web_node(crag_nodes: CragNodes) -> NodeFn:
    """Call CRAG web expand, then count a retry when utility was insufficient."""

    def _expand_with_web(state: GraphState) -> GraphState:
        expanded = crag_nodes.expand_with_web(state)
        if expanded.utility_sufficient is False:
            return expanded.model_copy(update={"loop_count": expanded.loop_count + 1})
        return expanded

    return _expand_with_web


def create_csrag_nodes(crag_nodes: CragNodes, srag_nodes: SragNodes) -> dict[str, NodeFn]:
    """Map CSRAG graph node names to CRAG and SRAG node callables."""
    return {
        "decision_retrieval": srag_nodes.decision_retrieval,
        "direct_generate": srag_nodes.direct_generate,
        "fetch_candidates": crag_nodes.fetch_candidates,
        "grade_chunks": crag_nodes.grade_chunks,
        "expand_with_web": expand_with_web_node(crag_nodes),
        "distill_context": crag_nodes.distill_context,
        "synthesize_answer": srag_nodes.synthesize_answer,
        "support_check": srag_nodes.support_check,
        "check_utility": srag_nodes.utility_check,
        "rewrite_and_retry": srag_nodes.rewrite_and_retry,
    }


def add_csrag_edges(graph: StateGraph) -> None:
    """Add the straight CSRAG edges from the hybrid flow."""
    graph.add_edge(START, "decision_retrieval")
    graph.add_edge("fetch_candidates", "grade_chunks")
    graph.add_edge("expand_with_web", "distill_context")
    graph.add_edge("distill_context", "synthesize_answer")
    graph.add_edge("synthesize_answer", "support_check")
    graph.add_edge("direct_generate", "check_utility")


def add_csrag_routing(graph: StateGraph) -> None:
    """Add CSRAG conditional edges using the routing helpers."""
    graph.add_conditional_edges(
        "decision_retrieval",
        route_after_retrieval,
        {
            "fetch_candidates": "fetch_candidates",
            "direct_generate": "direct_generate",
        },
    )
    graph.add_conditional_edges(
        "grade_chunks",
        route_after_grade,
        {
            "distill_context": "distill_context",
            "expand_with_web": "expand_with_web",
        },
    )
    graph.add_conditional_edges(
        "support_check",
        route_after_support,
        {
            "check_utility": "check_utility",
            "rewrite_and_retry": "rewrite_and_retry",
        },
    )
    graph.add_conditional_edges(
        "rewrite_and_retry",
        route_after_rewrite,
        {
            "fetch_candidates": "fetch_candidates",
            "check_utility": "check_utility",
        },
    )
    graph.add_conditional_edges(
        "check_utility",
        route_after_utility,
        {
            "end": END,
            "expand_with_web": "expand_with_web",
        },
    )


def compile_csrag_graph(
    crag_nodes: CragNodes,
    srag_nodes: SragNodes,
) -> CompiledStateGraph:
    """Build and compile the hybrid CSRAG StateGraph."""
    graph = StateGraph(GraphState)
    for name, node in create_csrag_nodes(crag_nodes, srag_nodes).items():
        graph.add_node(name, node)
    add_csrag_edges(graph)
    add_csrag_routing(graph)
    return graph.compile()


def invoke_csrag_graph(
    graph: CompiledStateGraph,
    query: str,
    *,
    document_id: str | None = None,
) -> GraphState:
    """Run the compiled CSRAG graph and return a validated GraphState."""
    payload: dict[str, object] = {"query": query, "max_loops": _MAX_LOOPS}
    if document_id is not None:
        payload["document_id"] = document_id
    result = graph.invoke(payload)
    return GraphState.model_validate(result)
