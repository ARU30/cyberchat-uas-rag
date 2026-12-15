from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field


@dataclass(slots=True)
class SourceDoc:
    """Satu dokumen utuh dari sebuah sumber data."""

    doc_id: str
    source: str
    title: str
    url: str | None
    content: str


@dataclass(slots=True)
class TextChunk:
    heading: str | None
    text: str


@dataclass(slots=True)
class SearchHit:
    chunk_id: str
    doc_id: str
    source: str
    title: str
    url: str | None
    heading: str | None
    text: str
    score: float = 0.0


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)


class ChatAttachment(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=60_000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=20)
    attachments: list[ChatAttachment] = Field(default_factory=list, max_length=3)
    strict_grounding: bool | None = None
    use_reranker: bool | None = None


class Citation(BaseModel):
    index: int
    title: str
    url: str | None = None
    source: str
    snippet: str
    heading: str | None = None
    score: float | None = None


class ChatResponse(BaseModel):
    answer: str
    citations: list[Citation]
    mode: Literal["llm", "extractive", "fallback", "guide", "refused"]
    latency_ms: int
    retrieved: int
    grounded: bool = True
    confidence: float | None = None
    reranked: bool = False
    chunk_strategy: str = "recursive"


class FeedbackRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    helpful: bool
    citation_titles: list[str] = Field(default_factory=list, max_length=10)
    comment: str = Field(default="", max_length=500)


class FeedbackResponse(BaseModel):
    ok: bool
    reward: float
    weights: dict[str, float]
    total_feedback: int
    positive_rate: float


class SyncRequest(BaseModel):
    sources: list[str] | None = None
    force: bool = False


class UploadResponse(BaseModel):
    doc_id: str
    title: str
    chunks: int


class DocumentExtractResponse(BaseModel):
    title: str
    content: str
    chunks: int
    char_count: int
    truncated: bool = False
    owasp_topics: list[str] = Field(default_factory=list)
