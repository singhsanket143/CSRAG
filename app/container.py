from dataclasses import dataclass
from pathlib import Path

from langgraph.graph.state import CompiledStateGraph

from app.config.settings import Settings
from app.db.session import Database, open_database
from app.parsing.pdf_parser import PdfParser
from app.parsing.section_chunker import SectionChunker
from app.rag.crag_nodes import CragNodes
from app.rag.csrag_graph import compile_csrag_graph
from app.rag.decision_gateway import DecisionGateway
from app.rag.generation_gateway import GenerationGateway
from app.rag.srag_nodes import SragNodes
from app.rag.web_search import TavilyWebSearch
from app.repositories.document_repository import DocumentRepository
from app.repositories.vector_repository import VectorRepository
from app.services.ingestion import IngestionService
from app.services.query import QueryService


@dataclass
class AppContainer:
    """Process-wide dependencies built once during application startup."""

    settings: Settings
    database: Database
    documents: DocumentRepository
    vectors: VectorRepository
    parser: PdfParser
    chunker: SectionChunker
    decisions: DecisionGateway
    generation: GenerationGateway
    web_search: TavilyWebSearch | None
    graph: CompiledStateGraph
    ingestion: IngestionService
    query: QueryService

    def close(self) -> None:
        self.database.close()


def build_container(settings: Settings) -> AppContainer:
    """Open databases and compile the CSRAG graph from process settings."""

    Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)

    database = open_database(settings.database_url)
    documents = DocumentRepository(database.sessions)
    vectors = VectorRepository.from_settings(settings)
    parser = PdfParser.from_settings(settings)
    chunker = SectionChunker.from_settings(settings)
    decisions = DecisionGateway.from_settings(settings)
    generation = GenerationGateway.from_settings(settings)
    web_search = (
        TavilyWebSearch.from_settings(settings) if settings.tavily_api_key.strip() else None
    )

    graph = compile_csrag_graph(
        CragNodes(
            retriever=vectors,
            descisions=decisions,
            web_search=web_search,
        ),
        SragNodes(decisions=decisions, generation=generation),
    )
    ingestion = IngestionService(
        settings=settings,
        documents=documents,
        vectors=vectors,
        parser=parser,
        chunker=chunker,
    )
    query = QueryService(graph, documents)
    return AppContainer(
        settings=settings,
        database=database,
        documents=documents,
        vectors=vectors,
        parser=parser,
        chunker=chunker,
        decisions=decisions,
        generation=generation,
        web_search=web_search,
        graph=graph,
        ingestion=ingestion,
        query=query,
    )
