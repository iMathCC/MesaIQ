"""Scripted model for the answers: it proves what the server refuses, not how Gemini behaves."""

from collections.abc import Awaitable, Callable, Sequence
from datetime import date
from typing import Any
from uuid import UUID

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.dtos.answers import (
    Claim,
    Coverage,
    DraftAnswer,
    DraftedAnswer,
    Evidence,
    IssueStatistics,
    Period,
    ReviewStatistics,
    TokenUsage,
    ToolCall,
    ToolSelection,
)
from mesaiq.application.dtos.embeddings import EmbeddingModel
from mesaiq.application.dtos.support import CheckedSupport, ClaimVerdict, Deviation

Draft = dict[str, Any] | Callable[[Evidence], dict[str, Any]]


class ScriptedProvider:
    """Ask for ``calls`` and write ``draft``. Hooks run inside each call."""

    def __init__(
        self,
        calls: list[tuple[str, dict[str, Any]]],
        draft: Draft | None = None,
        during_choice: Callable[[], Awaitable[None]] | None = None,
        during_writing: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._calls = calls
        self._draft = draft
        self._during_choice = during_choice
        self._during_writing = during_writing
        self.questions: list[str] = []
        self.evidence: Evidence | None = None

    async def choose_tools(self, question: str, today: date) -> ToolSelection:
        self.questions.append(question)
        if self._during_choice:
            await self._during_choice()
        return ToolSelection([ToolCall(*call) for call in self._calls], TokenUsage(100, 10))

    async def write_answer(self, question: str, evidence: Evidence) -> DraftedAnswer:
        self.evidence = evidence
        if self._during_writing:
            await self._during_writing()
        assert self._draft is not None, "the second call was not expected"
        draft = self._draft(evidence) if callable(self._draft) else self._draft
        return DraftedAnswer(DraftAnswer.model_validate(draft), TokenUsage(200, 20))


def verdict(claim: int, deviation: Deviation | None = None) -> ClaimVerdict:
    return ClaimVerdict(claim=claim, supported=deviation is None, deviation=deviation)


class ScriptedSupport:
    """Give ``verdicts``, or approve everything. The hook runs inside the call."""

    def __init__(
        self,
        verdicts: list[ClaimVerdict] | None = None,
        during: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._verdicts = verdicts
        self._during = during
        self.received: list[list[Claim]] = []

    async def check_support(self, claims: Sequence[Claim]) -> CheckedSupport:
        self.received.append(list(claims))
        if self._during:
            await self._during()
        approved = [verdict(number) for number, _ in enumerate(claims, start=1)]
        verdicts = approved if self._verdicts is None else self._verdicts
        return CheckedSupport(verdicts, TokenUsage(50, 5))


class EmptyStatisticsRepository:
    """A restaurant without reviews."""

    async def review_statistics(
        self, *, restaurant_id: UUID, config: AnalysisConfig, period: Period
    ) -> ReviewStatistics:
        return ReviewStatistics(0, None, dict.fromkeys(range(1, 6), 0), 0, {}, {})

    async def top_issues(
        self, *, restaurant_id: UUID, config: AnalysisConfig, period: Period, limit: int
    ) -> IssueStatistics:
        return IssueStatistics(0, [])

    async def coverage(
        self, *, restaurant_id: UUID, config: AnalysisConfig, model: EmbeddingModel
    ) -> Coverage:
        return Coverage(0, 0, 0)
