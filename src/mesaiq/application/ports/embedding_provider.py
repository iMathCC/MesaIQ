"""Embedding provider contract."""

from collections.abc import Sequence
from typing import Protocol

from mesaiq.application.dtos.embeddings import EmbeddingModel


class EmbeddingProviderError(Exception):
    """The model could not be loaded or run. The message never carries the text."""


class EmbeddingProvider(Protocol):
    """Port for turning text into normalized vectors of EMBEDDING_DIMENSIONS numbers.

    Reviews and questions have separate methods because models may treat them differently.
    Implementations must not block the event loop.
    """

    @property
    def model(self) -> EmbeddingModel:
        """The model and revision that produce the vectors."""
        ...

    async def embed_reviews(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one vector per text, in the same order.

        Raises:
            EmbeddingProviderError: the model could not be loaded or run.
        """
        ...

    async def embed_question(self, text: str) -> list[float]:
        """Return the vector of a search question.

        Raises:
            EmbeddingProviderError: the model could not be loaded or run.
        """
        ...
