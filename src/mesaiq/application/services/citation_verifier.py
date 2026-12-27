"""Verify the answer of the model against what was retrieved for the question."""

import re
import unicodedata
from uuid import UUID

from mesaiq.application.dtos.answers import (
    AnswerStatus,
    Claim,
    DraftAnswer,
    DraftClaim,
    Evidence,
    Metric,
    MetricUnit,
)
from mesaiq.application.ports.llm_provider import LLMInvalidResponseError
from mesaiq.application.services.number_reader import (
    Figures,
    NumberKind,
    WrittenDate,
    WrittenNumber,
    read_figures,
)
from mesaiq.application.services.period_reader import UnreadablePeriodError, read_period
from mesaiq.domain.entities.review import Review

# Addresses with or without "http://", and e-mails. Two words joined by a dot are refused
# as well: an invented domain cannot be told from a missing space.
_LINK = re.compile(r"://|\bwww\.|\S@\S|[^\W_][.\u3002][^\W\d_]{2,}")


class UngroundedAnswerError(LLMInvalidResponseError):
    """The answer does not hold to its sources. ``code`` never has text of the answer."""

    def __init__(self, code: str) -> None:
        super().__init__(f"The answer was refused ({code})")
        self.code = code


class CitationVerifierService:
    """Accept or refuse an answer as a whole.

    It proves that every source was retrieved for this question and restaurant, and that
    every number and date in digits or words appears in a cited source. A period written
    next to a metric must be the whole period of that metric. It does not prove that a
    source supports the meaning of the statement. See ``number_reader`` for the amounts
    that are not read.
    """

    def verify(self, draft: DraftAnswer, evidence: Evidence, restaurant_id: UUID) -> list[Claim]:
        """Return the claims with their sources, or an empty list when there is no data.

        Raises:
            UngroundedAnswerError: anything is wrong. No part of the answer may be used.
        """
        if draft.status == AnswerStatus.NO_DATA:
            if draft.claims:
                raise UngroundedAnswerError("no_data_with_claims")
            return []
        if not draft.claims:
            raise UngroundedAnswerError("answered_without_claims")
        return [self._verify_claim(claim, evidence, restaurant_id) for claim in draft.claims]

    def _verify_claim(self, claim: DraftClaim, evidence: Evidence, restaurant_id: UUID) -> Claim:
        if not claim.review_ids and not claim.metric_ids:
            raise UngroundedAnswerError("claim_without_source")

        reviews: list[Review] = []
        for review_id in dict.fromkeys(claim.review_ids):
            review = evidence.reviews.get(review_id)
            if review is None:
                raise UngroundedAnswerError("review_not_retrieved")
            if review.restaurant_id != restaurant_id:
                raise UngroundedAnswerError("review_of_another_restaurant")
            reviews.append(review)

        metrics: list[Metric] = []
        for metric_id in dict.fromkeys(claim.metric_ids):
            metric = evidence.metrics.get(metric_id)
            if metric is None:
                raise UngroundedAnswerError("metric_not_retrieved")
            metrics.append(metric)

        if _has_link(claim.text):
            raise UngroundedAnswerError("link_in_claim")

        text, usable = claim.text, metrics
        if metrics:
            try:
                period, text = read_period(claim.text)
            except UnreadablePeriodError as exc:
                raise UngroundedAnswerError("unreadable_period") from exc
            if period is not None:
                # Only metrics of exactly this period may support the numbers.
                usable = [metric for metric in metrics if period.is_whole(metric.period)]
                if not usable:
                    raise UngroundedAnswerError("period_not_of_metric")

        written = read_figures(text)
        sources = [read_figures(review.content) for review in reviews]
        for number in written.numbers:
            if not _number_is_supported(number, reviews, usable, sources):
                raise UngroundedAnswerError("number_not_in_sources")
        for day in written.dates:
            if not _date_is_supported(day, reviews, sources):
                raise UngroundedAnswerError("date_not_in_sources")
        return Claim(text=claim.text, reviews=reviews, metrics=metrics)


def _has_link(text: str) -> bool:
    visible = "".join(
        char for char in unicodedata.normalize("NFKC", text) if unicodedata.category(char) != "Cf"
    )
    return _LINK.search(visible) is not None


def _number_is_supported(
    number: WrittenNumber, reviews: list[Review], metrics: list[Metric], sources: list[Figures]
) -> bool:
    if any(_matches_metric(number, metric) for metric in metrics):
        return True
    if number.kind == NumberKind.RATING and any(r.rating == number.value for r in reviews):
        return True
    return any(
        (number.value, number.kind) == (found.value, found.kind)
        for source in sources
        for found in source.numbers
    )


def _matches_metric(number: WrittenNumber, metric: Metric) -> bool:
    if number.kind == NumberKind.RATING and metric.rating is not None:
        return number.value == metric.rating
    kind_of_unit = {
        MetricUnit.PERCENT: (NumberKind.PERCENT,),
        MetricUnit.AVERAGE: (NumberKind.PLAIN, NumberKind.RATING),
        MetricUnit.COUNT: (NumberKind.PLAIN,),
    }
    if number.kind not in kind_of_unit[metric.unit]:
        return False
    if number.value == metric.value:
        return True
    # Rounding is accepted up to the places written, but an average needs at least one:
    # "4" is not a fair way to write 4.47. Counts are never rounded.
    if metric.unit == MetricUnit.COUNT or (
        metric.unit == MetricUnit.AVERAGE and number.decimals == 0
    ):
        return False
    return abs(number.value - metric.value) <= 0.5 / float(10**number.decimals) + 1e-9


def _date_is_supported(written: WrittenDate, reviews: list[Review], sources: list[Figures]) -> bool:
    days = [review.reviewed_at.date() for review in reviews]
    if any(
        written.day in (None, day.day)
        and written.month in (None, day.month)
        and written.year in (None, day.year)
        for day in days
    ):
        return True
    return any(written in source.dates for source in sources)
