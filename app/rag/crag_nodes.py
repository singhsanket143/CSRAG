
from langchain_core.documents import Document

from app.rag.decision_gateway import DecisionGateway
from app.rag.state import GraphState
from app.rag.web_search import TavilyWebSearch
from app.schemas.retrieval import RetrievedChunk

from chonkie import SentenceChunker

_SENTENCE_CHUNKER = SentenceChunker(
    tokenizer="character",
    chunk_size=1,
    chunk_overlap=0,
    min_sentences_per_chunk=1,
    min_characters_per_sentence=1,
)


class ChunkRetriever:

    def search(
        self,
        query: str, 
        *, 
        k: int | None = None,
        document_id: str | None = None,
    ) -> list[Document]: ...

class CragNodes:
    """CRAG nodes: fetch, grade, web expand and distill (knowledge refinement)."""

    def __init__(
        self, 
        *,
        retriever: ChunkRetriever,
        descisions: DecisionGateway,
        web_search: TavilyWebSearch | None = None,
    ) -> None:
        self._retriever = retriever
        self._descisions = descisions
        self._web_search = web_search


    def fetch_candidates(self, state: GraphState) -> GraphState:
        """CRAG fetch: retrieve local chunks for the current query."""
        query = _find_active_query(state)
        if state.document_id:
            hits = self._retriever.search(query, document_id=state.document_id)
        else:
            hits = self._retriever.search(query)
        documents = [_from_document(document) for document in hits]
        return state.model_copy(update={
            "documents": documents,
            "distilled_context": ""
        })

    def grade_chunks(self, state: GraphState) -> GraphState:
        """CRAG grade: score retrieved chunks and set the retrieval verdict."""
        query = _find_active_query(state)
        passages = [document.content for document in state.documents]
        result = self._descisions.grade_chunks(query, passages)
        documents = [] if result.verdict == "incorrect" else list(state.documents)
        return state.model_copy(update={"verdict": result.verdict, "documents": documents})

    def expand_with_web(self, state: GraphState) -> GraphState:
        """CRAG expand: add web evidence when the search client is available."""
        if self._web_search is None:
            return state
        query = _find_active_query(state)
        try:
            web_documents = self._web_search.search(query)
        except Exception:
            return state
        return state.model_copy(update={
            "documents": [*state.documents, *web_documents],
        })

    def distill_context(self, state: GraphState) -> GraphState:
        """CRAG distill: keep only sentences that help answer the query."""
        sentences = _split_sentences(state.documents)
        if not sentences:
            return state.model_copy(update={"distilled_context": ""})

        query = _find_active_query(state)
        decisions = self._descisions.keep_sentences(query, "", sentences)
        kept = [
            sentences[decision.index]
            for decision in decisions
            if decision.keep and 0 <= decision.index < len(sentences)
        ]
        return state.model_copy(update={"distilled_context": " ".join(kept)})



def _from_document(document: Document) -> RetrievedChunk:
    return RetrievedChunk(
        content=document.page_content,
        source=str(document.metadata.get("source") or ""),
        section_title=str(document.metadata.get("section_title") or ""),
        document_id=str(document.metadata.get("document_id") or ""),
        origin="local",
    )

def _split_sentences(documents: list[RetrievedChunk]) -> list[str]:
    sentences: list[str] = []

    for document in documents:
        for sentence in _SENTENCE_CHUNKER.chunk(document.content):
            text = sentence.text.strip()
            if text:
                sentences.append(text)

    return sentences

def _find_active_query(state: GraphState) -> str:
    """Prefer a re-written query over the original one."""

    rewritten = (state.rewritten_query or "").strip()
    if rewritten:
        return rewritten

    return state.query.strip()