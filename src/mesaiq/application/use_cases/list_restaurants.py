"""ListRestaurantsUseCase reads the registered restaurants, one page at a time."""

from collections.abc import Callable

from mesaiq.application.dtos.restaurants import RestaurantPage
from mesaiq.application.ports.unit_of_work import UnitOfWork
from mesaiq.application.use_cases.list_reviews import MAX_PAGE_SIZE


class ListRestaurantsUseCase:
    """List restaurants, oldest first: a new one never moves those of earlier pages."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def execute(self, *, limit: int, offset: int) -> RestaurantPage:
        """Return one page, which is empty after the last restaurant."""
        if not 1 <= limit <= MAX_PAGE_SIZE:
            raise ValueError(f"limit must be between 1 and {MAX_PAGE_SIZE}")
        if offset < 0:
            raise ValueError("offset must not be negative")

        async with self._uow_factory() as uow:
            total = await uow.restaurants.count()
            items = await uow.restaurants.list_page(limit=limit, offset=offset)
        return RestaurantPage(items=items, total=total, limit=limit, offset=offset)
