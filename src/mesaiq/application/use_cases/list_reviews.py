"""ListReviewsUseCase reads the reviews of a restaurant, one page at a time."""

from collections.abc import Callable
from uuid import UUID

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.dtos.reviews import ReviewPage
from mesaiq.application.ports.unit_of_work import UnitOfWork
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


class ListReviewsUseCase:
    """List reviews with their analysis for the active AI configuration."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork], config: AnalysisConfig) -> None:
        self._uow_factory = uow_factory
        self._config = config

    async def execute(self, *, restaurant_id: UUID, limit: int, offset: int) -> ReviewPage:
        """Return one page or raise RestaurantNotFoundError."""
        if not 1 <= limit <= MAX_PAGE_SIZE:
            raise ValueError(f"limit must be between 1 and {MAX_PAGE_SIZE}")
        if offset < 0:
            raise ValueError("offset must not be negative")

        async with self._uow_factory() as uow:
            if await uow.restaurants.get_by_id(restaurant_id) is None:
                raise RestaurantNotFoundError(restaurant_id)
            total = await uow.reviews.count_by_restaurant(restaurant_id)
            items = await uow.reviews.list_with_analysis(
                restaurant_id=restaurant_id,
                config=self._config,
                limit=limit,
                offset=offset,
            )
        return ReviewPage(items=items, total=total, limit=limit, offset=offset)
