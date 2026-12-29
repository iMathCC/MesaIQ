"""Monthly report of what customers criticize most. No language model takes part in it."""

from collections.abc import Callable
from uuid import UUID

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.dtos.priorities import (
    CategoryReport,
    Criticism,
    CriticismEvidence,
    MonthCount,
    PriorityReport,
)
from mesaiq.application.ports.unit_of_work import ReportUnitOfWork
from mesaiq.application.services.trend import MIN_ANALYZED, compare_months
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError
from mesaiq.domain.enums import AspectCategory
from mesaiq.domain.month import Month

DEFAULT_EVIDENCE_LIMIT = 3
MAX_EVIDENCE_LIMIT = 20


class ListReportMonthsUseCase:
    """List the months that have reviews."""

    def __init__(self, uow_factory: Callable[[], ReportUnitOfWork], config: AnalysisConfig) -> None:
        self._uow_factory = uow_factory
        self._config = config

    async def execute(self, *, restaurant_id: UUID) -> list[MonthCount]:
        """Return the months, newest first, or raise RestaurantNotFoundError."""
        async with self._uow_factory() as uow:
            if await uow.restaurants.get_by_id(restaurant_id) is None:
                raise RestaurantNotFoundError(restaurant_id)
            return await uow.priorities.months(restaurant_id=restaurant_id, config=self._config)


class GetPrioritiesUseCase:
    """Order the criticized categories of a month and compare them with the month before."""

    def __init__(self, uow_factory: Callable[[], ReportUnitOfWork], config: AnalysisConfig) -> None:
        self._uow_factory = uow_factory
        self._config = config

    async def execute(
        self,
        *,
        restaurant_id: UUID,
        month: Month | None = None,
        evidence_limit: int = DEFAULT_EVIDENCE_LIMIT,
    ) -> PriorityReport:
        """Return the report or raise RestaurantNotFoundError.

        Without ``month``, use the newest one with enough analyzed reviews or, if there is
        none, the newest one with reviews.
        """
        if not 1 <= evidence_limit <= MAX_EVIDENCE_LIMIT:
            raise ValueError(f"evidence_limit must be between 1 and {MAX_EVIDENCE_LIMIT}")

        async with self._uow_factory() as uow:
            await uow.priorities.use_snapshot()
            if await uow.restaurants.get_by_id(restaurant_id) is None:
                raise RestaurantNotFoundError(restaurant_id)
            months = await uow.priorities.months(restaurant_id=restaurant_id, config=self._config)
            month = month or _default_month(months)
            if month is None:
                return PriorityReport(None, warnings=["Este restaurante não tem avaliações."])

            counts = {count.month: count for count in months}
            current = counts.get(month, MonthCount(month))
            before = month.previous
            previous = counts.get(before, MonthCount(before)) if before else None
            warnings = _warnings(current, previous)
            if not current.analyzed:  # "no criticism" would look like a real result
                return PriorityReport(current, previous, warnings)

            criticisms = await uow.priorities.criticisms(
                restaurant_id=restaurant_id, config=self._config, count=current
            )
            previous_criticisms = (
                await uow.priorities.criticisms(
                    restaurant_id=restaurant_id, config=self._config, count=previous
                )
                if previous
                else []
            )
            evidence = await uow.priorities.evidence(
                restaurant_id=restaurant_id,
                config=self._config,
                month=month,
                limit=evidence_limit,
            )

        found = {criticism.category: criticism for criticism in criticisms}
        found_before = {criticism.category: criticism for criticism in previous_criticisms}

        def report(category: AspectCategory) -> CategoryReport:
            return _category_report(
                category,
                current,
                previous,
                found.get(category),
                found_before.get(category),
                evidence.get(category, []),
            )

        ranked = [category for category in AspectCategory if category != AspectCategory.OTHER]
        return PriorityReport(
            month=current,
            previous_month=previous,
            warnings=warnings,
            priorities=[report(category) for category in found if category in ranked],
            other=report(AspectCategory.OTHER),
            without_criticism=[report(category) for category in ranked if category not in found],
        )


def _default_month(months: list[MonthCount]) -> Month | None:
    enough = (count.month for count in months if count.analyzed >= MIN_ANALYZED)
    return next(enough, months[0].month if months else None)


def _category_report(
    category: AspectCategory,
    current: MonthCount,
    previous: MonthCount | None,
    found: Criticism | None,
    found_before: Criticism | None,
    evidence: list[CriticismEvidence],
) -> CategoryReport:
    reviews = found.reviews if found else 0
    previous_reviews = found_before.reviews if found_before else 0
    previous_analyzed = previous.analyzed if previous else 0
    previous_percentage = found_before.percentage if found_before else 0.0
    return CategoryReport(
        category=category,
        reviews=reviews,
        percentage=found.percentage if found else 0.0,
        average_rating=found.average_rating if found else None,
        previous_reviews=previous_reviews,
        previous_percentage=previous_percentage if previous_analyzed else None,
        trend=compare_months(
            count=reviews,
            total=current.analyzed,
            previous_count=previous_reviews,
            previous_total=previous_analyzed,
        ),
        evidence=evidence,
    )


def _warnings(current: MonthCount, previous: MonthCount | None) -> list[str]:
    """Fixed sentences about what the reader cannot conclude from the month."""
    warnings = []
    if not current.reviews:
        warnings.append(f"Não há avaliações em {current.month}.")
    elif current.analyzed < MIN_ANALYZED:
        warnings.append(
            f"Avaliações analisadas em {current.month}: {current.analyzed}. "
            f"Com menos de {MIN_ANALYZED}, são poucas para definir prioridades."
        )
    for count in (current, previous):
        if count and count.without_analysis:
            warnings.append(
                f"Avaliações sem análise em {count.month}: {count.without_analysis} de "
                f"{count.reviews}. Elas ficam fora da conta e podem ter críticas."
            )
    return warnings
