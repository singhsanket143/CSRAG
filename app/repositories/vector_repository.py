from dataclasses import dataclass
from uuid import UUID

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_qdrant import QdrantVectorStore
from langchain_openai import OpenAIEmbeddings
from qdrant_client import QdrantClient
from qdrant_client.http.models import Distance, FieldCondition, Filter, MatchValue, VectorParams

from app.config.settings import Settings


@dataclass(frozen=True)
class StoredChunk:
    content: str
    section_title: str
    source: str
    chunk_index: int


class VectorRepository:
    """To store chunks into vectordb backed by qdrant"""

    def __init__(
        self, 
        *,
        client: QdrantClient,
        collection_name: str,
        search_k: int = 10,
        embedding: Embeddings,
    ) -> None:
        if search_k < 1:
            raise ValueError("search_k must be greater than 0")
        
        self.client = client
        self.collection_name = collection_name
        self.search_k = search_k
        self.embedding = embedding
        self._ensure_collection()

        self.store = QdrantVectorStore(
            client=client,
            collection_name=collection_name,
            embedding=embedding,
        )

    def _ensure_collection(self) -> None:
        if self.client.collection_exists(self.collection_name):
            return

        vector_size = len(self.embedding.embed_documents(["dummy_text"])[0])
        self.client.create_collection(
            collection_name=self.collection_name,
            vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
        )

    def upsert(self, document_id: UUID, documents: list[Document]) -> None:
        payload = []
        for document in documents:
            metadata = dict(document.metadata)
            metadata["document_id"] = str(document_id)
            payload.append(
                Document(page_content=document.page_content, metadata=metadata)
            )
        if payload:
            self.store.add_documents(payload)

    def search(self, query: str) -> list[Document]:
        return self.store.similarity_search(query, k=self.search_k)

    def list_chunks(
        self,
        document_id: UUID,
        *,
        limit: int,
        offset: int,
    ) -> tuple[list[StoredChunk], int]:
        points = []
        next_offset = None
        while True:
            batch, next_offset = self.client.scroll(
                collection_name=self.collection_name,
                scroll_filter=Filter(
                    must=[
                        FieldCondition(
                            key="metadata.document_id",
                            match=MatchValue(value=str(document_id)),
                        )
                    ]
                ),
                limit=100,
                offset=next_offset,
                with_payload=True,
            )
            points.extend(batch)
            if next_offset is None:
                break

        chunks = [_stored_chunk(point, index) for index, point in enumerate(points)]
        return chunks[offset : offset + limit], len(chunks)

    @classmethod
    def from_settings(cls, settings: Settings) -> "VectorRepository":
        return cls(
            client=QdrantClient(url=settings.qdrant_url),
            collection_name=settings.qdrant_collection,
            search_k=settings.search_k,
            embedding=OpenAIEmbeddings(model=settings.embedding_model, api_key=settings.openai_api_key),
        )


def _stored_chunk(point: object, chunk_index: int) -> StoredChunk:
    payload = getattr(point, "payload", None) or {}
    metadata = payload.get("metadata") or {}
    return StoredChunk(
        content=str(payload.get("page_content") or ""),
        section_title=str(metadata.get("section_title") or ""),
        source=str(metadata.get("source") or ""),
        chunk_index=chunk_index,
    )
