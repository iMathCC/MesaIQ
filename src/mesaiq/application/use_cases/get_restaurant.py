"""GetRestaurantUseCase reads one restaurant."""

from collections.abc import Callable
from uuid import UUID

from mesaiq.application.ports.unit_of_work import UnitOfWork
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError
from mesaiq.domain.entities.restaurant import Restaurant


class GetRestaurantUseCase:
    """Fetch a restaurant by id."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def execute(self, *, restaurant_id: UUID) -> Restaurant:
        """Return the restaurant or raise RestaurantNotFoundError."""
        async with self._uow_factory() as uow:
            restaurant = await uow.restaurants.get_by_id(restaurant_id)
        if restaurant is None:
            raise RestaurantNotFoundError(restaurant_id)
        return restaurant
