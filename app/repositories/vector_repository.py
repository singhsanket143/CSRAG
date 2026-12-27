from collections import defaultdict, deque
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
    PointStruct,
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
            return self._list_unindexed_chunks(document_id, limit=limit, offset=offset, total=total)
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

    def missing_chunk_indexes(self, document_id: UUID) -> bool:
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
        return indexed != total

    def restore_chunk_indexes(self, document_id: UUID, ordered_contents: list[str]) -> bool:
        points = self._scroll_document_points(document_id, with_vectors=True)
        indexes_by_content: dict[str, deque[int]] = defaultdict(deque)
        for index, content in enumerate(ordered_contents):
            indexes_by_content[content].append(index)

        updates = []
        for point in points:
            payload = dict(point.payload or {})
            metadata = dict(payload.get("metadata") or {})
            content = str(payload.get("page_content") or "")
            if not indexes_by_content[content]:
                return False
            metadata["chunk_index"] = indexes_by_content[content].popleft()
            payload["metadata"] = metadata
            updates.append(
                PointStruct(
                    id=point.id,
                    vector=point.vector,
                    payload=payload,
                )
            )
        if updates:
            self.client.upsert(collection_name=self.collection_name, points=updates)
        return not self.missing_chunk_indexes(document_id)

    def _list_unindexed_chunks(
        self,
        document_id: UUID,
        *,
        limit: int,
        offset: int,
        total: int,
    ) -> tuple[list[StoredChunk], int]:
        points = self._scroll_document_points(document_id, with_vectors=False)
        page = points[offset : offset + limit]
        return [_stored_chunk(point, chunk_index=-1) for point in page], total

    def _scroll_document_points(self, document_id: UUID, *, with_vectors: bool) -> list:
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
                with_vectors=with_vectors,
            )
            points.extend(batch)
            if next_offset is None:
                break
        return points

    @classmethod
    def from_settings(cls, settings: Settings) -> "VectorRepository":
        return cls(
            client=QdrantClient(url=settings.qdrant_url),
            collection_name=settings.qdrant_collection,
            search_k=settings.search_k,
            embedding=OpenAIEmbeddings(model=settings.embedding_model, api_key=settings.openai_api_key),
        )


def _stored_chunk(point: object, chunk_index: int | None = None) -> StoredChunk:
    payload = getattr(point, "payload", None) or {}
    metadata = payload.get("metadata") or {}
    if chunk_index is None:
        chunk_index = int(metadata["chunk_index"]) if "chunk_index" in metadata else -1
    return StoredChunk(
        content=str(payload.get("page_content") or ""),
        section_title=str(metadata.get("section_title") or ""),
        source=str(metadata.get("source") or ""),
        chunk_index=chunk_index,
    )
