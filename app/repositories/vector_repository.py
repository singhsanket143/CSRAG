from dataclasses import dataclass
from uuid import UUID

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_qdrant import QdrantVectorStore
from langchain_openai import OpenAIEmbeddings
from qdrant_client import QdrantClient
from qdrant_client.http.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    OrderBy,
    PayloadSchemaType,
    Range,
    VectorParams,
)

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
        if not self.client.collection_exists(self.collection_name):
            vector_size = len(self.embedding.embed_documents(["dummy_text"])[0])
            self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
            )
        self._ensure_payload_indexes()

    def _ensure_payload_indexes(self) -> None:
        existing = self.client.get_collection(self.collection_name).payload_schema
        if "metadata.document_id" not in existing:
            self.client.create_payload_index(
                collection_name=self.collection_name,
                field_name="metadata.document_id",
                field_schema=PayloadSchemaType.KEYWORD,
            )
        if "metadata.chunk_index" not in existing:
            self.client.create_payload_index(
                collection_name=self.collection_name,
                field_name="metadata.chunk_index",
                field_schema=PayloadSchemaType.INTEGER,
            )

    def upsert(self, document_id: UUID, documents: list[Document]) -> None:
        payload = []
        for index, document in enumerate(documents):
            metadata = dict(document.metadata)
            metadata["document_id"] = str(document_id)
            metadata["chunk_index"] = index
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
        document_filter = Filter(
            must=[
                FieldCondition(
                    key="metadata.document_id",
                    match=MatchValue(value=str(document_id)),
                )
            ]
        )
        total = self.client.count(
            collection_name=self.collection_name,
            count_filter=document_filter,
            exact=True,
        ).count
        indexed = self.client.count(
            collection_name=self.collection_name,
            count_filter=Filter(
                must=[
                    FieldCondition(
                        key="metadata.document_id",
                        match=MatchValue(value=str(document_id)),
                    ),
                    FieldCondition(
                        key="metadata.chunk_index",
                        range=Range(gte=0),
                    ),
                ]
            ),
            exact=True,
        ).count
        if indexed != total:
            self._backfill_chunk_indexes(document_id)
        page_filter = Filter(
            must=[
                FieldCondition(
                    key="metadata.document_id",
                    match=MatchValue(value=str(document_id)),
                ),
                FieldCondition(
                    key="metadata.chunk_index",
                    range=Range(gte=offset, lt=offset + limit),
                ),
            ]
        )
        points, _ = self.client.scroll(
            collection_name=self.collection_name,
            scroll_filter=page_filter,
            limit=limit,
            order_by=OrderBy(key="metadata.chunk_index"),
            with_payload=True,
        )
        return [_stored_chunk(point) for point in points], total

    def _backfill_chunk_indexes(self, document_id: UUID) -> None:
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

        indexed_points = []
        missing_points = []
        for point in points:
            metadata = (point.payload or {}).get("metadata") or {}
            if "chunk_index" in metadata:
                indexed_points.append(point)
            else:
                missing_points.append(point)

        next_index = 0
        if indexed_points:
            next_index = max(
                int(((point.payload or {}).get("metadata") or {}).get("chunk_index") or 0)
                for point in indexed_points
            ) + 1
        missing_points.sort(key=lambda point: str(point.id))
        for point in missing_points:
            self.client.set_payload(
                collection_name=self.collection_name,
                payload={"chunk_index": next_index},
                points=[point.id],
                key="metadata",
            )
            next_index += 1

    @classmethod
    def from_settings(cls, settings: Settings) -> "VectorRepository":
        return cls(
            client=QdrantClient(url=settings.qdrant_url),
            collection_name=settings.qdrant_collection,
            search_k=settings.search_k,
            embedding=OpenAIEmbeddings(model=settings.embedding_model, api_key=settings.openai_api_key),
        )


def _stored_chunk(point: object) -> StoredChunk:
    payload = getattr(point, "payload", None) or {}
    metadata = payload.get("metadata") or {}
    return StoredChunk(
        content=str(payload.get("page_content") or ""),
        section_title=str(metadata.get("section_title") or ""),
        source=str(metadata.get("source") or ""),
        chunk_index=int(metadata.get("chunk_index") or 0),
    )
