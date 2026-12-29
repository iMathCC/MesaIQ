"""Answers for the tests of the interface, without database or model."""

from datetime import UTC, date, datetime
from uuid import UUID

from mesaiq.application.dtos.answers import (
    Answer,
    AnswerStatus,
    Claim,
    Coverage,
    Metric,
    MetricUnit,
    Period,
    TokenUsage,
)
from mesaiq.domain.entities.review import Review

RESTAURANT_ID = UUID(int=1)
FULL = Coverage(reviews=31, without_analysis=0, without_vector=0)

# Active content in HTML, in Markdown and in the templates of the gr.HTML component.
MALICIOUS = [
    "<script>alert(1)</script>",
    '<img src=x onerror="alert(1)">',
    "</blockquote></div><h1>fim</h1>",
    "[clique](javascript:alert(1))",
    "![foto](https://exemplo.invalid/x.png)",
    "${alert(1)} {{value}} `x` \\u003cscript>",
    "\"' onmouseover='alert(1)",
]


def review(content: str, external_id: str = "r1", source_system: str = "google") -> Review:
    return Review(
        restaurant_id=RESTAURANT_ID,
        source_system=source_system,
        external_id=external_id,
        rating=2,
        content=content,
        reviewed_at=datetime(2026, 8, 5, 12, tzinfo=UTC),
    )


AVERAGE = Metric(
    id="q1.average_rating",
    label="Nota média",
    value=2.774,
    unit=MetricUnit.AVERAGE,
    reviews_counted=31,
    period=Period(date(2026, 8, 1), date(2026, 8, 31)),
)


def answer(
    *claims: Claim, coverage: Coverage = FULL, analysis: bool = False, vectors: bool = False
) -> Answer:
    return Answer(
        status=AnswerStatus.ANSWERED if claims else AnswerStatus.NO_DATA,
        claims=list(claims),
        coverage=coverage,
        missing_analysis=analysis,
        missing_vectors=vectors,
        tools=["search_reviews"],
        usage=TokenUsage(),
    )
