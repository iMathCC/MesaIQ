"""Typed DTOs for review embeddings and semantic search."""

from dataclasses import dataclass
from uuid import UUID

from mesaiq.domain.entities.review import Review

EMBEDDING_DIMENSIONS = 384


@dataclass(frozen=True)
class EmbeddingModel:
    """Identity of a model. Vectors of different models or revisions are never compared."""

    name: str
    revision: str


@dataclass(frozen=True)
class PendingReview:
    """A review without a vector of the active model."""

    review_id: UUID
    content: str


@dataclass(frozen=True)
class ReviewVector:
    """The vector of one review."""

    review_id: UUID
    vector: list[float]


@dataclass(frozen=True)
class GenerateEmbeddingsResult:
    """Outcome of one generation run; ``pending`` counts the reviews still without a vector."""

    generated: int
    pending: int


@dataclass(frozen=True)
class SearchHit:
    """A review found by the search and its cosine similarity to the question."""

    review: Review
    similarity: float


@dataclass(frozen=True)
class SearchResult:
    """Closest reviews first; ``pending`` counts the reviews the search could not see."""

    hits: list[SearchHit]
    pending: int
