from app.rag.decision_gateway import DecisionGateway
from app.rag.generation_gateway import GenerationGateway
from app.rag.state import GraphState


class SragNodes:
    """SRAG nodes: retrieval gate, generate, support, utility, and rewrite."""

    def __init__(
        self,
        *,
        decisions: DecisionGateway,
        generation: GenerationGateway,
    ) -> None:
        self._decisions = decisions
        self._generation = generation

    def decision_retrieval(self, state: GraphState) -> GraphState:
        """SRAG retrieval gate: decide whether the active query needs documents."""
        query = _find_active_query(state)
        result = self._decisions.decide_retrieval(query)
        return state.model_copy(update={"needs_retrieval": result.needs_retrieval})

    def direct_generate(self, state: GraphState) -> GraphState:
        """SRAG direct generate: answer the active query without retrieval."""
        query = _find_active_query(state)
        result = self._generation.generate_direct(query)
        return state.model_copy(update={"answer": result.answer, "abstained": result.abstained})

    def synthesize_answer(self, state: GraphState) -> GraphState:
        """SRAG synthesize: write a grounded answer from the current context."""
        query = _find_active_query(state)
        result = self._generation.generate_grounded(query, _context_from_state(state))
        return state.model_copy(update={"answer": result.answer, "abstained": result.abstained})

    def support_check(self, state: GraphState) -> GraphState:
        """SRAG support check: label whether the answer is grounded in context."""
        query = _find_active_query(state)
        result = self._decisions.check_support(
            query,
            state.answer,
            _context_from_state(state),
        )
        return state.model_copy(update={"support": result.label})

    def utility_check(self, state: GraphState) -> GraphState:
        """SRAG utility check: decide whether the answer fully addresses the query."""
        query = _find_active_query(state)
        result = self._decisions.check_utility(query, state.answer)
        return state.model_copy(update={"utility_sufficient": result.sufficient})

    def rewrite_and_retry(self, state: GraphState) -> GraphState:
        """SRAG rewrite: produce a new query and count the retry."""
        query = _find_active_query(state)
        result = self._generation.rewrite(
            query,
            state.answer,
            _context_from_state(state),
        )
        seen_queries = list(state.seen_queries)
        if query and query not in seen_queries:
            seen_queries.append(query)
        return state.model_copy(update={
            "rewritten_query": result.rewritten_query,
            "seen_queries": seen_queries,
            "loop_count": state.loop_count + 1,
            "subqueries": result.subqueries,
            "unsupported_claims": result.unsupported_claims,
        })


def _find_active_query(state: GraphState) -> str:
    """Prefer a re-written query over the original one."""

    rewritten = (state.rewritten_query or "").strip()
    if rewritten:
        return rewritten

    return state.query.strip()


def _context_from_state(state: GraphState) -> str:
    distilled = state.distilled_context.strip()
    if distilled:
        return distilled
    return "\n\n".join(
        document.content.strip()
        for document in state.documents
        if document.content.strip()
    )
