from uuid import UUID

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_qdrant import QdrantVectorStore
from langchain_openai import OpenAIEmbeddings
from qdrant_client import QdrantClient
from qdrant_client.http.models import Distance, VectorParams

from app.config.settings import Settings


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
        fetch_k = max(self.search_k * 3, self.search_k)
        hits = self.store.similarity_search(query, k=fetch_k)
        return _unique_documents(hits, limit=self.search_k)

    @classmethod
    def from_settings(cls, settings: Settings) -> "VectorRepository":
        return cls(
            client=QdrantClient(url=settings.qdrant_url),
            collection_name=settings.qdrant_collection,
            search_k=settings.search_k,
            embedding=OpenAIEmbeddings(model=settings.embedding_model, api_key=settings.openai_api_key),
        )


def _unique_documents(documents: list[Document], *, limit: int) -> list[Document]:
    unique: list[Document] = []
    seen: set[str] = set()
    for document in documents:
        key = " ".join(document.page_content.split()).lower()
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(document)
        if len(unique) >= limit:
            break
    return unique