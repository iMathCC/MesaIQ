"""SearchReviewsUseCase finds the reviews of a restaurant closest to a question."""

from collections.abc import Callable
from uuid import UUID

from mesaiq.application.dtos.embeddings import SearchResult
from mesaiq.application.ports.embedding_provider import EmbeddingProvider
from mesaiq.application.ports.unit_of_work import UnitOfWork
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError
from mesaiq.domain.exceptions import EmptyFieldError, FieldTooLongError
from mesaiq.domain.validation import ensure_storable_text

MAX_QUESTION_LENGTH = 500
DEFAULT_SEARCH_LIMIT = 5
MAX_SEARCH_LIMIT = 20


class SearchReviewsUseCase:
    """Search by meaning, always within one restaurant. The question is never logged."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork], provider: EmbeddingProvider) -> None:
        self._uow_factory = uow_factory
        self._provider = provider

    async def execute(self, *, restaurant_id: UUID, question: str, limit: int) -> SearchResult:
        """Return up to ``limit`` reviews, closest first.

        There is always a closest review, even when none answers the question.

        Raises:
            DomainException: the question is blank, too long or has invalid characters.
            RestaurantNotFoundError: the restaurant does not exist.
            EmbeddingProviderError: the model could not be loaded or run.
        """
        if not 1 <= limit <= MAX_SEARCH_LIMIT:
            raise ValueError(f"limit must be between 1 and {MAX_SEARCH_LIMIT}")
        question = question.strip()
        if not question:
            raise EmptyFieldError("question cannot be empty")
        if len(question) > MAX_QUESTION_LENGTH:
            raise FieldTooLongError("question", MAX_QUESTION_LENGTH, len(question))
        ensure_storable_text("question", question)

        async with self._uow_factory() as uow:
            if await uow.restaurants.get_by_id(restaurant_id) is None:
                raise RestaurantNotFoundError(restaurant_id)

        model = self._provider.model
        vector = await self._provider.embed_question(question)
        async with self._uow_factory() as uow:
            hits = await uow.embeddings.search(
                restaurant_id=restaurant_id, model=model, vector=vector, limit=limit
            )
            pending = await uow.embeddings.count_pending(restaurant_id=restaurant_id, model=model)
        return SearchResult(hits=hits, pending=pending)
