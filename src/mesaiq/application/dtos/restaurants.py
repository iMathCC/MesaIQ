"""DTOs for reading restaurants."""

from dataclasses import dataclass

from mesaiq.domain.entities.restaurant import Restaurant


@dataclass(frozen=True)
class RestaurantPage:
    """One page of the registered restaurants."""

    items: list[Restaurant]
    total: int
    limit: int
    offset: int
