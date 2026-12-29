"""Typed DTOs for checking whether the cited sources support each statement."""

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator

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


class ClaimVerdict(BaseModel):
    """Verdict on one statement, by the number it was sent with."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    claim: int
    supported: bool
    deviation: Deviation | None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.supported != (self.deviation is None):
            raise ValueError("only an unsupported claim has a deviation, and it must have one")
        return self


class SupportVerdicts(BaseModel):
    """Structured output of the check. Nothing guarantees yet that it is complete."""

    model_config = ConfigDict(extra="forbid")

    verdicts: list[ClaimVerdict]


@dataclass(frozen=True)
class CheckedSupport:
    """The verdicts as the model gave them, and their cost."""

    verdicts: list[ClaimVerdict]
    usage: TokenUsage


def count_deviations(verdicts: list[ClaimVerdict]) -> dict[Deviation, int]:
    """How many statements have each deviation, in the order of the list."""
    found = Counter(verdict.deviation for verdict in verdicts)
    return {deviation: found[deviation] for deviation in Deviation if found[deviation]}
