"""Typed DTOs for checking whether the cited sources support each statement."""

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from mesaiq.application.dtos.answers import TokenUsage


class Deviation(StrEnum):
    """How a statement departs from its sources. A closed list: never text of the model."""

    CHANGED_SUBJECT = "changed_subject"
    GENERALIZATION = "generalization"
    INTENSIFICATION = "intensification"
    REVERSED_MEANING = "reversed_meaning"
    ADDED_INFORMATION = "added_information"
    OMITTED_CAVEAT = "omitted_caveat"
    BASELESS_COMPARISON = "baseless_comparison"


MAX_NOTE_LENGTH = 200

# Cut instead of refused: a long note must not cost the verdict.
Note = Annotated[str, AfterValidator(lambda text: text[:MAX_NOTE_LENGTH])]


class ClaimComparison(BaseModel):
    """What the model compared before judging, in the order it must be written.

    Untrusted text of the model: it only helps it to judge. Never show it nor log it.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_excerpt: Note
    source_subject: Note
    claim_subject: Note
    source_degree: Note
    claim_degree: Note


class ClaimVerdict(BaseModel):
    """Verdict on one statement, by the number it was sent with."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    claim: int
    comparison: ClaimComparison | None = Field(default=None, repr=False)
    supported: bool
    deviation: Deviation | None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.supported != (self.deviation is None):
            raise ValueError("only an unsupported claim has a deviation, and it must have one")
        return self


class ComparedVerdict(ClaimVerdict):
    """What the model must return: the comparison comes before the verdict."""

    comparison: ClaimComparison = Field(repr=False)


class SupportVerdicts(BaseModel):
    """Structured output of the check. Nothing guarantees yet that it is complete."""

    model_config = ConfigDict(extra="forbid")

    verdicts: list[ComparedVerdict]


@dataclass(frozen=True)
class CheckedSupport:
    """The verdicts as the model gave them, and their cost."""

    verdicts: list[ClaimVerdict]
    usage: TokenUsage


def count_deviations(verdicts: list[ClaimVerdict]) -> dict[Deviation, int]:
    """How many statements have each deviation, in the order of the list."""
    found = Counter(verdict.deviation for verdict in verdicts)
    return {deviation: found[deviation] for deviation in Deviation if found[deviation]}
