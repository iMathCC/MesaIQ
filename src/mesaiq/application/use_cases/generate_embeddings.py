"""GenerateEmbeddingsUseCase creates the vectors that the search needs."""

from collections.abc import Callable
from uuid import UUID

from mesaiq.application.dtos.embeddings import GenerateEmbeddingsResult, ReviewVector
from mesaiq.application.ports.embedding_provider import EmbeddingProvider
from mesaiq.application.ports.unit_of_work import UnitOfWork
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError

BATCH_SIZE = 16
DEFAULT_GENERATION_LIMIT = 100
MAX_GENERATION_LIMIT = 500


class GenerateEmbeddingsUseCase:
    """Generate missing vectors, and replace those of another model or revision.

    Each batch is read, computed and saved in turn, and no transaction is open while the
    model runs. A failure keeps the batches already saved, and the next run continues from
    there. Concurrent runs may compute the same review twice, but store it once.
    """

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        provider: EmbeddingProvider,
        batch_size: int = BATCH_SIZE,
    ) -> None:
        self._uow_factory = uow_factory
        self._provider = provider
        self._batch_size = batch_size

    async def execute(self, *, restaurant_id: UUID, limit: int) -> GenerateEmbeddingsResult:
        """Process up to ``limit`` reviews of the restaurant.

        Raises:
            RestaurantNotFoundError: the restaurant does not exist.
            EmbeddingProviderError: the model failed; earlier batches stay saved.
        """
        if not 1 <= limit <= MAX_GENERATION_LIMIT:
            raise ValueError(f"limit must be between 1 and {MAX_GENERATION_LIMIT}")

        async with self._uow_factory() as uow:
            if await uow.restaurants.get_by_id(restaurant_id) is None:
                raise RestaurantNotFoundError(restaurant_id)

        model = self._provider.model
        processed = generated = 0
        while processed < limit:
            async with self._uow_factory() as uow:
                batch = await uow.embeddings.list_pending(
                    restaurant_id=restaurant_id,
                    model=model,
                    limit=min(self._batch_size, limit - processed),
                )
            if not batch:
                break
            processed += len(batch)

            vectors = await self._provider.embed_reviews([review.content for review in batch])
            async with self._uow_factory() as uow:
                generated += await uow.embeddings.save_many(
                    vectors=[
                        ReviewVector(review_id=review.review_id, vector=vector)
                        for review, vector in zip(batch, vectors, strict=True)
                    ],
                    model=model,
                )
                await uow.commit()

        async with self._uow_factory() as uow:
            pending = await uow.embeddings.count_pending(restaurant_id=restaurant_id, model=model)
        return GenerateEmbeddingsResult(generated=generated, pending=pending)
