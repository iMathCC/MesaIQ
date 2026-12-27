"""Read the numbers and dates written in a Portuguese text.

Not read, on purpose: "um" and "uma" alone (usually articles), "nenhum", ordinals, fractions
other than "metade", and vague amounts such as "vários", "dezenas" or "a maioria".
"""

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from unicodedata import category

_UNITS = {
    word: value
    for value, words in enumerate(
        "zero|um uma|dois duas|tres|quatro|cinco|seis|sete|oito|nove|dez|onze|doze|treze|"
        "quatorze catorze|quinze|dezesseis|dezessete|dezoito|dezenove".split("|")
    )
    for word in words.split()
}
_TENS = {
    word: value * 10
    for value, word in enumerate(
        "vinte trinta quarenta cinquenta sessenta setenta oitenta noventa".split(), start=2
    )
}
_HUNDREDS = {
    word: value * 100
    for value, words in enumerate(
        "cem cento|duzentos duzentas|trezentos trezentas|quatrocentos quatrocentas|"
        "quinhentos quinhentas|seiscentos seiscentas|setecentos setecentas|"
        "oitocentos oitocentas|novecentos novecentas".split("|"),
        start=1,
    )
    for word in words.split()
}
_WORDS = _UNITS | _TENS | _HUNDREDS
NUMBER_WORDS = tuple(_WORDS)
MONTHS = {
    word: value
    for value, word in enumerate(
        "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro "
        "dezembro".split(),
        start=1,
    )
}

_WORD = "|".join(sorted([*_WORDS, "mil"], key=len, reverse=True))
_IN_WORDS = re.compile(
    rf"\b(?:{_WORD})(?:\s+(?:e\s+)?(?:{_WORD}))*(?:\s+virgula\s+(?:{_WORD})|\s+e\s+mei[ao])?\b"
)
_MULTIPLIERS = {
    word: value
    for value, words in (
        (10, "dezena dezenas"),
        (12, "duzia duzias"),
        (100, "centena centenas"),
        (1_000, "k mil milhar milhares"),
        (1_000_000, "mi milhao milhoes"),
        (1_000_000_000, "bi bilhao bilhoes"),
        (1_000_000_000_000, "tri trilhao trilhoes"),
    )
    for word in words.split()
}
_MULTIPLIER_AFTER = re.compile(rf"\s*(?P<word>{'|'.join(sorted(_MULTIPLIERS, key=len))})\b")
_HALF_AFTER = re.compile(r"\s+e\s+mei[ao]\b")
_HALF_DOZEN = re.compile(r"\bmeia\s+duzia\b")
# Without a number before, these are still far more than any count of reviews.
_HUGE_ALONE = re.compile(r"\b(?:milhao|milhoes|bilhao|bilhoes|trilhao|trilhoes)\b")
# The multiplier is matched too, so that the "mil" of "26 mil" is not read again.
_IN_DIGITS = re.compile(rf"(?P<digits>\d+(?:[.,]\d+)*)(?:{_MULTIPLIER_AFTER.pattern})?")
_PERCENT_IN_WORDS = re.compile(r"\bpor\s?cento\b")
_PERCENT_AFTER = re.compile(r"\s*%")
_RATING_BEFORE = re.compile(r"\bnotas?\s+(?:de\s+)?$")
_RATING_AFTER = re.compile(r"\s*estrelas?\b")
_NEGATIVE_BEFORE = re.compile(r"(?:^|[\s(])[-\u2212]$|\bmenos\s+$")
_MONTH = "|".join(MONTHS)
_DATES = (
    re.compile(r"\b(?P<year>(?:19|20)\d\d)-(?P<month>\d\d)-(?P<day>\d\d)\b"),
    re.compile(r"\b(?P<day>\d{1,2})/(?P<month>\d{1,2})(?:/(?P<year>(?:19|20)\d\d))?\b"),
    re.compile(
        rf"\b(?P<day>\d{{1,2}})o?\s+de\s+(?P<month>{_MONTH})(?:\s+de\s+(?P<year>(?:19|20)\d\d))?\b"
    ),
    re.compile(rf"\b(?P<month>{_MONTH})(?:\s+de\s+|/)(?P<year>(?:19|20)\d\d)\b"),
    re.compile(r"\b(?:em|ano\s+de)\s+(?P<year>(?:19|20)\d\d)\b"),
)


class NumberKind(StrEnum):
    """What the words around a number say it is."""

    PLAIN = "plain"
    PERCENT = "percent"
    RATING = "rating"


@dataclass(frozen=True)
class WrittenNumber:
    """A number and how many decimal places it was written with."""

    value: float
    decimals: int
    kind: NumberKind


@dataclass(frozen=True)
class WrittenDate:
    """A date, possibly incomplete."""

    day: int | None
    month: int | None
    year: int | None


@dataclass(frozen=True)
class Figures:
    """Everything numeric found in a text."""

    numbers: list[WrittenNumber]
    dates: list[WrittenDate]


def fold(text: str) -> str:
    """Lowercase, without accents nor invisible characters."""
    folded = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", text).casefold())
    return "".join(
        char for char in folded if not unicodedata.combining(char) and category(char) != "Cf"
    )


def read_figures(text: str) -> Figures:
    """Find the numbers and dates of a text, in digits or in words."""
    # NFKC first: it turns full-width and superscript digits into plain ones.
    plain = _HALF_DOZEN.sub("6", fold(text))
    plain = _PERCENT_IN_WORDS.sub("%", plain)  # before reading "cento" as a number

    dates: list[WrittenDate] = []

    def take_date(match: re.Match[str]) -> str:
        found = match.groupdict()
        month = found.get("month")
        dates.append(
            WrittenDate(
                day=int(found["day"]) if found.get("day") else None,
                month=(MONTHS.get(month) or int(month)) if month else None,
                year=int(found["year"]) if found.get("year") else None,
            )
        )
        return " ; "

    for pattern in _DATES:
        plain = pattern.sub(take_date, plain)

    numbers = []

    def take_digits(match: re.Match[str]) -> str:
        value, decimals = _parse_digits(match["digits"])
        numbers.append(_with_context(plain, match.span("digits"), value, decimals))
        return " "

    rest = _IN_DIGITS.sub(take_digits, plain)
    for match in _IN_WORDS.finditer(rest):
        for value, decimals in _parse_words(match.group()):
            number = _with_context(rest, match.span(), value, decimals)
            # "um" and "uma" are articles, unless something says that they are a number.
            is_article = match.group() in ("um", "uma") and number.kind == NumberKind.PLAIN
            if is_article and number.value == 1:
                continue
            numbers.append(number)
    if not numbers and _HUGE_ALONE.search(rest):
        numbers.append(WrittenNumber(1_000_000.0, 0, NumberKind.PLAIN))
    numbers += [WrittenNumber(50.0, 0, NumberKind.PERCENT)] * len(re.findall(r"\bmetade\b", plain))
    return Figures(numbers=numbers, dates=dates)


def _with_context(text: str, span: tuple[int, int], value: float, decimals: int) -> WrittenNumber:
    before, after = text[: span[0]], text[span[1] :]
    if multiplier := _MULTIPLIER_AFTER.match(after):
        value *= _MULTIPLIERS[multiplier["word"]]
        decimals = 0
        after = after[multiplier.end() :]
    elif half := _HALF_AFTER.match(after):
        value, decimals = value + 0.5, 1
        after = after[half.end() :]
    kind = NumberKind.PLAIN
    if _PERCENT_AFTER.match(after):
        kind = NumberKind.PERCENT
    elif _RATING_BEFORE.search(before) or _RATING_AFTER.match(after):
        kind = NumberKind.RATING
    if _NEGATIVE_BEFORE.search(before):
        value = -value
    return WrittenNumber(value, decimals, kind)


def _parse_digits(written: str) -> tuple[float, int]:
    """Read "4,5", "4.5", "1.234" and "1.234,5". A dot before three digits means thousands."""
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", written):
        written = written.replace(".", "")
    decimals = re.fullmatch(r"\d+[.,](\d+)", written)
    if decimals:
        return float(written.replace(",", ".")), len(decimals.group(1))
    if written.isdecimal():
        return float(written), 0
    return float("nan"), 0  # "1.2.3" equals nothing, so it is always refused


def _parse_words(written: str) -> list[tuple[float, int]]:
    """Read "vinte e tres", "dois mil e cem", "quatro virgula cinco" and "quatro e meio".

    Words that do not form one number, as in "tres quatro", are read as several.
    """
    half = re.search(r"\s+e\s+mei[ao]$", written)
    whole, _, fraction = (written[: half.start()] if half else written).partition(" virgula ")

    values: list[int] = []
    total, group, last = 0, 0, 0  # last: smallest part of the group so far, 0 when empty
    started = False
    for word in whole.split():
        if word == "e":
            continue
        if word == "mil":
            if total:
                values.append(total + group)
                total = 0
            total, group, last = total + (group or 1) * 1000, 0, 0
            started = True
            continue
        part = _WORDS[word]
        fits = not last or (last >= 100 > part) or (last in range(20, 100) and 0 < part < 10)
        if started and (not fits or part == 0):
            values.append(total + group)
            total, group = 0, 0
        group, last, started = group + part, part or 1, True
    values.append(total + group)

    numbers = [(float(value), 0) for value in values]
    if fraction:
        digits = str(_WORDS[fraction]) if fraction in _WORDS else "0"
        numbers[-1] = (float(f"{values[-1]}.{digits}"), len(digits))
    elif half:
        numbers[-1] = (values[-1] + 0.5, 1)
    return numbers
