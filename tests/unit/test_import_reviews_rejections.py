"""What the import reports: exact reasons, order of the checks, counts and failures."""

from types import TracebackType
from uuid import uuid4

import pytest

from mesaiq.application.dtos.import_reviews import ImportReviewsResult
from mesaiq.application.use_cases.import_reviews import ImportReviewsUseCase
from mesaiq.domain.entities.restaurant import Restaurant
from mesaiq.domain.entities.review import Review
from mesaiq.domain.enums import ImportJobStatus
from mesaiq.infrastructure.parsers.csv_review_parser import CsvReviewParserImpl
from tests.unit.test_use_case_import_reviews import (
    FakeImportJobRepository,
    FakeRestaurantRepository,
    FakeReviewRepository,
    FakeUnitOfWork,
)

HEADER = "source_system,external_id,rating,content,reviewed_at\n"
OUT_OF_RANGE = "reviewed_at is outside the supported date range in UTC"
PERSISTENCE_FAILURE = "Unexpected failure during review persistence"
BAD_DATE = "reviewed_at must be valid ISO 8601 date: "


class BrokenReviewRepository(FakeReviewRepository):
    async def insert_many_if_not_exists(self, reviews: list[Review]) -> tuple[int, int]:
        raise ConnectionError("secret detail of the database")


class FailsToCloseAfterSaving(FakeUnitOfWork):
    """The connection drops after the commit that saved the reviews."""

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await super().__aexit__(exc_type, exc_val, exc_tb)
        if self.commit_call_count == 2:
            raise ConnectionError("dropped while closing")


class Importer:
    """Runs the use case on in-memory repositories."""

    def __init__(self, reviews: FakeReviewRepository | None = None, fail_commit: int = 0) -> None:
        self.restaurant = Restaurant(id=uuid4(), name="Cantina")
        self.jobs = FakeImportJobRepository()
        self.reviews = reviews or FakeReviewRepository()
        self.uow = FakeUnitOfWork(
            FakeRestaurantRepository({self.restaurant.id: self.restaurant}),
            self.reviews,
            self.jobs,
            fail_on_commit_after_call_count=fail_commit,
        )

    async def run(self, rows: str, *, header: str = HEADER, **options: int) -> ImportReviewsResult:
        use_case = ImportReviewsUseCase(lambda: self.uow, CsvReviewParserImpl(), **options)
        return await use_case.execute(
            restaurant_id=self.restaurant.id,
            filename="reviews.csv",
            content=(header + rows).encode(),
        )


@pytest.mark.parametrize(
    ("bad_row", "field", "reason"),
    [
        (" ,bad,5,Texto,2026-01-01", "source_system", "source_system cannot be empty"),
        ("google, ,5,Texto,2026-01-01", "external_id", "external_id cannot be empty"),
        ("google,bad,5, ,2026-01-01", "content", "content cannot be empty"),
        ("google,bad,nove,Texto,2026-01-01", "rating", "rating must be an integer, got 'nove'"),
        ("google,bad,4.5,Texto,2026-01-01", "rating", "rating must be an integer, got '4.5'"),
        ("google,bad,,Texto,2026-01-01", "rating", "rating must be an integer, got ''"),
        ("google,bad,0,Texto,2026-01-01", "rating", "Rating must be between 1 and 5, got 0"),
        ("google,bad,6,Texto,2026-01-01", "rating", "Rating must be between 1 and 5, got 6"),
        ("google,bad,5,Texto,", "reviewed_at", f"{BAD_DATE}reviewed_at is empty"),
        (
            "google,bad,5,Texto,ontem",
            "reviewed_at",
            f"{BAD_DATE}Invalid isoformat string: 'ontem'",
        ),
        (
            "google,bad,5,Texto,2026-01-01\x0010:00",
            "reviewed_at",
            f"{BAD_DATE}reviewed_at contains a null character",
        ),
        ("google,bad,5,Texto,0001-01-01", "reviewed_at", OUT_OF_RANGE),
        ("google,bad,5,Texto,9999-12-31T23:59:59-12:00", "reviewed_at", OUT_OF_RANGE),
        (
            f"{'s' * 51},bad,5,Texto,2026-01-01",
            "source_system",
            "source_system must be at most 50 characters, got 51",
        ),
        (
            f"google,{'e' * 256},5,Texto,2026-01-01",
            "external_id",
            "external_id must be at most 255 characters, got 256",
        ),
        (
            "goo\x00gle,bad,5,Texto,2026-01-01",
            "source_system",
            "source_system contains an invalid character",
        ),
        (
            "google,b\x00ad,5,Texto,2026-01-01",
            "external_id",
            "external_id contains an invalid character",
        ),
        (
            "google,bad,5,Tex\x00to,2026-01-01",
            "content",
            "content contains an invalid character",
        ),
    ],
)
async def test_rejected_row_reports_line_field_and_reason(
    bad_row: str, field: str, reason: str
) -> None:
    importer = Importer()

    result = await importer.run(f"google,ok,5,Boa,2026-01-01\n{bad_row}\n")

    assert [(e.line, e.field, e.reason) for e in result.errors] == [(3, field, reason)]
    assert (result.rows_total, result.rows_imported, result.rows_rejected) == (2, 1, 1)
    assert [r.external_id for r in importer.reviews.saved_reviews] == ["ok"]


@pytest.mark.parametrize(
    ("bad_row", "field"),
    [
        # Each row fixes the first problem of the row before it; all others remain.
        (" , ,nove, ,ontem", "source_system"),
        (f"{'s' * 51}, ,nove, ,ontem", "external_id"),
        (f"{'s' * 51},{'e' * 256},nove, ,ontem", "content"),
        (f"{'s' * 51},{'e' * 256},nove,Tex\x00to,ontem", "rating"),
        (f"{'s' * 51},{'e' * 256},9,Tex\x00to,ontem", "reviewed_at"),
        (f"{'s' * 51},{'e' * 256},9,Tex\x00to,0001-01-01", "source_system"),
        (f"google,{'e' * 256},9,Tex\x00to,0001-01-01", "external_id"),
        ("google,bad,9,Tex\x00to,0001-01-01", "content"),
        ("google,bad,9,Texto,0001-01-01", "rating"),
        ("google,bad,5,Texto,0001-01-01", "reviewed_at"),
    ],
)
async def test_only_the_first_problem_of_a_row_is_reported(bad_row: str, field: str) -> None:
    result = await Importer().run(f"{bad_row}\n")

    assert [(e.line, e.field) for e in result.errors] == [(2, field)]


async def test_counts_and_values_of_a_mixed_file() -> None:
    importer = Importer()
    importer.reviews.existing_keys.add((importer.restaurant.id, "google", "stored"))

    result = await importer.run(
        "google,a, 5 , Boa ,2026-01-01T10:00:00-03:00\n"
        "google,a,4,Repetida no arquivo,2026-01-02\n"
        "google,a,nove,Repetida e inválida,2026-01-02\n"
        "ifood,a,3,Outra origem,2026-01-03\n"
        "google,stored,2,Já no banco,2026-01-04\n"
    )

    assert result.status == ImportJobStatus.COMPLETED
    assert result.rows_total == 5
    assert (result.rows_imported, result.rows_skipped, result.rows_rejected) == (2, 2, 1)
    assert [(e.line, e.field) for e in result.errors] == [(4, "rating")]
    saved = [
        (r.restaurant_id, r.source_system, r.rating, r.content, r.reviewed_at.isoformat())
        for r in importer.reviews.saved_reviews
    ]
    assert saved == [
        (importer.restaurant.id, "google", 5, "Boa", "2026-01-01T10:00:00-03:00"),
        (importer.restaurant.id, "ifood", 3, "Outra origem", "2026-01-03T00:00:00+00:00"),
    ]


async def test_error_list_is_cut_but_the_count_is_not() -> None:
    result = await Importer().run("google,x,nove,Texto,2026-01-01\n" * 3, max_error_details=2)

    assert [e.line for e in result.errors] == [2, 3]
    assert result.rows_rejected == 3


async def test_structural_failure_saves_nothing_and_reports_the_reason() -> None:
    importer = Importer()

    result = await importer.run("google,a,5,Boa,2026-01-01\ngoogle,b,5\n")

    reason = "Structural error in CSV file: Line 3 has 3 columns, expected 5"
    assert (result.status, result.error_summary) == (ImportJobStatus.FAILED, reason)
    assert (result.rows_total, result.errors) == (0, [])
    job = importer.jobs.jobs[result.import_job_id]
    assert (job.status, job.error_summary) == (ImportJobStatus.FAILED, reason)
    assert importer.reviews.saved_reviews == []


async def test_failure_while_inserting_marks_the_job_without_database_details() -> None:
    importer = Importer(BrokenReviewRepository())

    with pytest.raises(RuntimeError, match=PERSISTENCE_FAILURE) as exc:
        await importer.run("google,a,5,Boa,2026-01-01\n")

    assert isinstance(exc.value.__cause__, ConnectionError)
    (job,) = importer.jobs.jobs.values()
    assert job.status == ImportJobStatus.FAILED
    assert job.error_summary == "Database error during persistence: ConnectionError"


async def test_failure_to_record_the_failure_keeps_the_original_cause() -> None:
    # The first commit creates the job; every later one fails, also the one that records it.
    importer = Importer(BrokenReviewRepository(), fail_commit=2)

    with pytest.raises(RuntimeError, match=PERSISTENCE_FAILURE) as exc:
        await importer.run("google,a,5,Boa,2026-01-01\n")

    assert isinstance(exc.value.__cause__, ConnectionError)
    assert importer.uow.commit_call_count == 2


async def test_failure_after_the_commit_does_not_turn_a_saved_import_into_failed() -> None:
    importer = Importer()
    uow = importer.uow
    importer.uow = FailsToCloseAfterSaving(uow.restaurants, uow.reviews, uow.import_jobs)

    with pytest.raises(RuntimeError, match=PERSISTENCE_FAILURE):
        await importer.run("google,a,5,Boa,2026-01-01\n")

    (job,) = importer.jobs.jobs.values()
    assert (job.status, job.rows_imported) == (ImportJobStatus.COMPLETED, 1)
    assert len(importer.reviews.saved_reviews) == 1
