"""CreateRestaurantUseCase registers a restaurant."""

from collections.abc import Callable

from mesaiq.application.ports.unit_of_work import UnitOfWork
from mesaiq.domain.entities.restaurant import Restaurant


class CreateRestaurantUseCase:
    """Validate and persist a new restaurant."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def execute(self, *, name: str) -> Restaurant:
        """Create a restaurant, ignoring spaces around the name.

        Raises:
            DomainException: the name breaks a rule of the Restaurant entity.
        """
        restaurant = Restaurant(name=name.strip())
        async with self._uow_factory() as uow:
            await uow.restaurants.create(restaurant)
            await uow.commit()
        return restaurant
