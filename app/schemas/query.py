from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    WithJsonSchema,
    field_validator,
    model_validator,
)

from app.schemas.decision import SupportLabel, Verdict
from app.schemas.retrieval import ChunkOrigin


class QueryRequest(BaseModel):
    """CSRAG query submitted by a client."""

    model_config = ConfigDict(frozen=True)

    query: str = Field(min_length=1)
    max_sources: Annotated[
        StrictInt | None,
        WithJsonSchema({"type": "integer", "minimum": 1, "maximum": 20}),
    ] = Field(default=None, ge=1, le=20)

    @field_validator("query")
    @classmethod
    def query_is_present(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("query is required")
        return text

    @model_validator(mode="before")
    @classmethod
    def reject_explicit_null_max_sources(cls, data: object) -> object:
        if isinstance(data, dict) and "max_sources" in data and data["max_sources"] is None:
            raise ValueError("max_sources must be an integer from 1 to 20")
        return data


class QuerySource(BaseModel):
    """One retrieved passage cited with a CSRAG answer."""

    model_config = ConfigDict(frozen=True)

    content: str
    source: str = ""
    section_title: str = ""
    document_id: str = ""
    origin: ChunkOrigin = "local"


class QueryResponse(BaseModel):
    """Public CSRAG answer plus the sources used to produce it."""

    model_config = ConfigDict(frozen=True)

    query: str
    answer: str
    abstained: bool
    support: SupportLabel | None = None
    verdict: Verdict | None = None
    sources: list[QuerySource] = Field(default_factory=list)
