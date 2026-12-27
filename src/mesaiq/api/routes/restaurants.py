"""API routes for restaurants."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from mesaiq.api.dependencies import (
    get_create_restaurant_use_case,
    get_get_restaurant_use_case,
    get_list_restaurants_use_case,
)
from mesaiq.api.errors import NOT_FOUND_RESPONSE
from mesaiq.api.routes.reviews import MAX_OFFSET
from mesaiq.application.use_cases.create_restaurant import CreateRestaurantUseCase
from mesaiq.application.use_cases.get_restaurant import GetRestaurantUseCase
from mesaiq.application.use_cases.list_restaurants import ListRestaurantsUseCase
from mesaiq.application.use_cases.list_reviews import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from mesaiq.domain.entities.restaurant import MAX_RESTAURANT_NAME_LENGTH, Restaurant
from mesaiq.domain.exceptions import DomainException

router = APIRouter(prefix="/restaurants", tags=["restaurants"])


class CreateRestaurantRequest(BaseModel):
    """Payload to register a restaurant."""

    name: str = Field(
        description=(
            f"Not blank, up to {MAX_RESTAURANT_NAME_LENGTH} characters. "
            "Spaces around the name are removed."
        )
    )


class RestaurantResponse(BaseModel):
    """A registered restaurant."""

    id: UUID
    name: str
    created_at: datetime

    @classmethod
    def from_entity(cls, restaurant: Restaurant) -> "RestaurantResponse":
        return cls(id=restaurant.id, name=restaurant.name, created_at=restaurant.created_at)


class RestaurantPageResponse(BaseModel):
    """One page of restaurants; ``total`` counts all of them."""

    items: list[RestaurantResponse]
    total: int
    limit: int
    offset: int


@router.post(
    "",
    response_model=RestaurantResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a restaurant",
)
async def create_restaurant(
    payload: CreateRestaurantRequest,
    use_case: Annotated[CreateRestaurantUseCase, Depends(get_create_restaurant_use_case)],
) -> RestaurantResponse:
    """Register a restaurant and return its generated id."""
    try:
        restaurant = await use_case.execute(name=payload.name)
    except DomainException as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return RestaurantResponse.from_entity(restaurant)


@router.get("", response_model=RestaurantPageResponse, summary="List restaurants")
async def list_restaurants(
    use_case: Annotated[ListRestaurantsUseCase, Depends(get_list_restaurants_use_case)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> RestaurantPageResponse:
    """List the registered restaurants, oldest first."""
    page = await use_case.execute(limit=limit, offset=offset)
    return RestaurantPageResponse(
        items=[RestaurantResponse.from_entity(restaurant) for restaurant in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get(
    "/{restaurant_id}",
    response_model=RestaurantResponse,
    responses=NOT_FOUND_RESPONSE,
    summary="Get a restaurant",
)
async def get_restaurant(
    restaurant_id: UUID,
    use_case: Annotated[GetRestaurantUseCase, Depends(get_get_restaurant_use_case)],
) -> RestaurantResponse:
    """Return one restaurant."""
    return RestaurantResponse.from_entity(await use_case.execute(restaurant_id=restaurant_id))
