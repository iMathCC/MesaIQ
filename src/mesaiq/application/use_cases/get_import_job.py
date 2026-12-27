"""GetImportJobUseCase reads the audit record of one import."""

from collections.abc import Callable
from uuid import UUID

from mesaiq.application.ports.unit_of_work import UnitOfWork
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError
from mesaiq.domain.entities.import_job import ImportJob
from mesaiq.domain.exceptions import ImportJobNotFoundError


class GetImportJobUseCase:
    """Fetch an import job within the scope of its restaurant."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def execute(self, *, restaurant_id: UUID, job_id: UUID) -> ImportJob:
        """Return the job; a job of another restaurant is reported as not found."""
        async with self._uow_factory() as uow:
            if await uow.restaurants.get_by_id(restaurant_id) is None:
                raise RestaurantNotFoundError(restaurant_id)
            job = await uow.import_jobs.get_by_id(job_id)
        if job is None or job.restaurant_id != restaurant_id:
            raise ImportJobNotFoundError(f"Import job with ID '{job_id}' was not found.")
        return job
