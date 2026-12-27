"""Read the period written in a claim that cites a metric.

Only explicit periods are understood. Anything else that limits the time, such as "mês
passado" or "aos sábados", is unreadable, so that the claim is refused.
"""

import re
from calendar import monthrange
from dataclasses import dataclass, replace
from datetime import date

from mesaiq.application.dtos.answers import Period
from mesaiq.application.services.number_reader import MONTHS, NUMBER_WORDS, fold

_YEAR = r"(?:19|20)\d\d"
_SHORT_MONTHS = {name[:3]: number for name, number in MONTHS.items()}
_ALL_MONTHS = MONTHS | _SHORT_MONTHS
# An abbreviation needs a year after it: "set" and "mar" are also ordinary words.
_MONTH = rf"(?:{'|'.join(MONTHS)}|(?:{'|'.join(_SHORT_MONTHS)})(?=\.?(?:/|\s+de\s+|\s+){_YEAR}))"

# Found in this order, and each one replaced by a mark: "<0>", "<1>"...
_DATES = (
    re.compile(rf"\b(?P<year>{_YEAR})-(?P<month>\d\d)-(?P<day>\d\d)\b"),
    re.compile(rf"\b(?P<day>\d{{1,2}})/(?P<month>\d{{1,2}})/(?P<year>{_YEAR})\b"),
    re.compile(rf"\b(?P<month>\d{{1,2}})/(?P<year>{_YEAR})\b"),
    re.compile(r"\b(?P<day>\d{1,2})/(?P<month>\d{1,2})\b"),
    re.compile(
        rf"\b(?:(?P<day>\d{{1,2}}|primeiro)[oa]?\s+de\s+)?(?P<month>{_MONTH})\.?"
        rf"(?:(?:\s+de\s+|/|\s+)(?P<year>{_YEAR}))?\b"
    ),
    re.compile(rf"(?<=\b(?:em|de)\s)(?P<year>{_YEAR})\b"),
    re.compile(rf"(?<=\b(?:ate|ano)\s)(?P<year>{_YEAR})\b"),
    re.compile(rf"(?<=\b(?:a|e)\s)(?P<year>{_YEAR})\b"),
    re.compile(rf"(?<=\b(?:desde|entre)\s)(?P<year>{_YEAR})\b"),
)
_MARK = r"<(\d+)>"
_ARTICLE = r"(?:o\s+)?(?:dia\s+)?"
_BARE_DAY = r"(\d{1,2}|primeiro)[oa]?"
_RANGE = re.compile(
    rf"(?P<opening>\b(?:entre|de|desde)\s+)?{_ARTICLE}(?:{_MARK}|\b{_BARE_DAY})"
    rf"\s*(?P<link>\ba\b|\be\b|\bate\b|-|\u2013)\s*{_ARTICLE}{_MARK}"
)
_FROM = re.compile(rf"\b(?:desde|a\s+partir\s+de)\s+{_ARTICLE}{_MARK}")
_UNTIL = re.compile(rf"\bate\s+{_ARTICLE}{_MARK}")
_SINGLE = re.compile(_MARK)

_WEEKDAYS = r"(?:segunda|terca|quarta|quinta|sexta)s?-feiras?|(?:terca|quarta|quinta|sexta)s"
_SPANS = r"(?:dias?|semanas?|quinzenas?|mes(?:es)?|bimestres?|trimestres?|semestres?|anos?)"
_UNREADABLE = re.compile(
    # A day in words: "sete de agosto".
    rf"\b(?:{'|'.join(NUMBER_WORDS)})\s+de\s+{_MARK}"
    rf"|\bha\s+(?:\S+\s+){{1,3}}?{_SPANS}\b|\b{_SPANS}\s+atras\b"
    rf"|\bn[oa]s?\s+{_SPANS}\b(?!\s+(?:de\s+)?{_MARK})|"
    rf"\b(?:{_SPANS}\s+(?:passad[oa]s?|anterior(?:es)?|atual|atuais|corrente|seguintes?)"
    rf"|(?:ultim|proxim)[oa]s?\s+(?:\S+\s+){{0,3}}?{_SPANS}"
    rf"|(?:[ndapel]*(?:est|ess|aquel)[ea]s?)\s+{_SPANS}"
    r"|quinzenas?|bimestres?|trimestres?|semestres?|fi(?:m|ns)\s+de\s+semana"
    rf"|{_WEEKDAYS}|sabados?|domingos?|feriados?|verao|outono|inverno|primavera"
    r"|hoje|ontem|anteontem|atualmente|recentemente|ultimamente"
    rf"|(?:inicio|comeco|meados|fim|final|metade)\s+de\s+{_MARK}"
    rf"|(?:antes|depois|fora|exceto|menos|apos)\s+(?:de\s+|em\s+)?{_MARK})\b"
    rf"|\b(?:inicio|comeco|meados|fim|final|metade|antes|depois|fora|exceto|apos)"
    rf"\s+(?:de\s+|em\s+)?{_MARK}"
)


class UnreadablePeriodError(ValueError):
    """The text limits the time in a way that cannot be compared with a metric."""


@dataclass(frozen=True)
class _PartialDate:
    day: int | None
    month: int | None
    year: int | None


@dataclass(frozen=True)
class WrittenPeriod:
    """A period as written. A missing year is taken from the metric."""

    start: _PartialDate | None
    end: _PartialDate | None

    def is_whole(self, period: Period) -> bool:
        """Tell whether this is exactly the period of a metric, and not a part of it."""
        return _matches(self.start, period.start, last=False) and _matches(
            self.end, period.end, last=True
        )


def _matches(written: _PartialDate | None, day: date | None, *, last: bool) -> bool:
    if written is None or day is None:
        return written is None and day is None
    year = written.year or day.year
    month = written.month or (12 if last else 1)
    if not 1 <= month <= 12:
        return False
    return (day.year, day.month, day.day) == (
        year,
        month,
        written.day or (monthrange(year, month)[1] if last else 1),
    )


def read_period(text: str) -> tuple[WrittenPeriod | None, str]:
    """Return the period written in the text, if any, and the text without it.

    Raises:
        UnreadablePeriodError: the period is relative, vague or not the only one.
    """
    dates: list[_PartialDate] = []

    def mark(match: re.Match[str]) -> str:
        found = match.groupdict()
        day, month, year = found.get("day"), found.get("month"), found.get("year")
        dates.append(
            _PartialDate(
                day=_day(day) if day else None,
                month=(_ALL_MONTHS.get(month) or int(month)) if month else None,
                year=int(year) if year else None,
            )
        )
        return f"<{len(dates) - 1}>"

    rest = fold(text).replace("<", " ").replace(">", " ")
    for pattern in _DATES:
        rest = pattern.sub(mark, rest)
    if _UNREADABLE.search(rest):
        raise UnreadablePeriodError

    periods: list[WrittenPeriod] = []

    def take_range(match: re.Match[str]) -> str:
        end = dates[int(match[5])]
        if match[2]:
            start = dates[int(match[2])]
        else:  # "1º a 31 de agosto"
            start = _PartialDate(_day(match[3]), end.month, end.year)
        if start.year is None and end.year is not None:
            crosses = (start.month or 1) > (end.month or 12)
            start = replace(start, year=end.year - crosses)
        # "em julho e setembro" are two months, not everything between them.
        together = match["link"] != "e" or (match["opening"] or "").startswith("entre")
        if not together and (start.month or 0) % 12 + 1 != end.month:
            raise UnreadablePeriodError
        periods.append(WrittenPeriod(start, end))
        return " ; "

    def take(start: bool, end: bool, match: re.Match[str]) -> str:
        found = dates[int(match[1])]
        periods.append(WrittenPeriod(found if start else None, found if end else None))
        return " ; "

    rest = _RANGE.sub(take_range, rest)
    rest = _FROM.sub(lambda match: take(True, False, match), rest)
    rest = _UNTIL.sub(lambda match: take(False, True, match), rest)
    rest = _SINGLE.sub(lambda match: take(True, True, match), rest)
    if len(set(periods)) > 1:
        raise UnreadablePeriodError
    return (periods[0] if periods else None), rest


def _day(written: str) -> int:
    return 1 if written == "primeiro" else int(written)
