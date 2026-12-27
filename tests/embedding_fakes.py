"""Deterministic embedding provider: no model, no download."""

import hashlib
import math
import re
from collections.abc import Awaitable, Callable, Sequence
from uuid import UUID

from mesaiq.application.dtos.embeddings import (
    EMBEDDING_DIMENSIONS,
    EmbeddingModel,
    PendingReview,
    ReviewVector,
    SearchHit,
)


def fake_vector(text: str) -> list[float]:
    """Normalized bag of words: texts that share words are closer."""
    vector = [0.0] * EMBEDDING_DIMENSIONS
    for word in re.findall(r"\w+", text.lower()):
        digest = hashlib.sha256(word.encode()).digest()
        vector[int.from_bytes(digest[:4]) % EMBEDDING_DIMENSIONS] += 1.0
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


class FakeEmbeddingProvider:
    """``before_reviews`` runs inside each inference, to observe it or make it fail."""

    def __init__(
        self,
        revision: str = "r1",
        before_reviews: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.model = EmbeddingModel(name="fake", revision=revision)
        self.batches: list[list[str]] = []
        self._before_reviews = before_reviews

    async def embed_reviews(self, texts: Sequence[str]) -> list[list[float]]:
        self.batches.append(list(texts))
        if self._before_reviews:
            await self._before_reviews()
        return [fake_vector(text) for text in texts]

    async def embed_question(self, text: str) -> list[float]:
        return fake_vector(text)


class EmptyEmbeddingRepository:
    """A restaurant without reviews."""

    async def list_pending(
        self, *, restaurant_id: UUID, model: EmbeddingModel, limit: int
    ) -> list[PendingReview]:
        return []

    async def count_pending(self, *, restaurant_id: UUID, model: EmbeddingModel) -> int:
        return 0

    async def save_many(self, *, vectors: Sequence[ReviewVector], model: EmbeddingModel) -> int:
        return 0

    async def search(
        self, *, restaurant_id: UUID, model: EmbeddingModel, vector: list[float], limit: int
    ) -> list[SearchHit]:
        return []
