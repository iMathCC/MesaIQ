"""SQLAlchemy implementation of RestaurantRepository."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mesaiq.domain.entities.restaurant import Restaurant as RestaurantEntity
from mesaiq.infrastructure.database.models import Restaurant as RestaurantModel


def _to_entity(model: RestaurantModel) -> RestaurantEntity:
    return RestaurantEntity(id=model.id, name=model.name, created_at=model.created_at)


class SqlAlchemyRestaurantRepository:
    """Repository adapter for Restaurant persistence using SQLAlchemy async."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, restaurant: RestaurantEntity) -> RestaurantEntity:
        """Persist a new restaurant."""
        self._session.add(
            RestaurantModel(
                id=restaurant.id,
                name=restaurant.name,
                created_at=restaurant.created_at,
            )
        )
        await self._session.flush()
        return restaurant

    async def get_by_id(self, restaurant_id: UUID) -> RestaurantEntity | None:
        """Fetch a restaurant by its UUID and map to domain entity."""
        stmt = select(RestaurantModel).where(RestaurantModel.id == restaurant_id)
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return None if model is None else _to_entity(model)

    async def count(self) -> int:
        """Count the restaurants."""
        stmt = select(func.count()).select_from(RestaurantModel)
        count: int = (await self._session.execute(stmt)).scalar_one()
        return count

    async def list_page(self, *, limit: int, offset: int) -> list[RestaurantEntity]:
        """List one page. The id decides between equal dates, so pages never overlap."""
        stmt = (
            select(RestaurantModel)
            .order_by(RestaurantModel.created_at.asc(), RestaurantModel.id.asc())
            .limit(limit)
            .offset(offset)
        )
        return [_to_entity(model) for model in (await self._session.execute(stmt)).scalars()]
