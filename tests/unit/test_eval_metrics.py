"""Evaluation metrics checked against small examples worked out by hand."""

import pytest
from evals.metrics import (
    Score,
    label_pairs,
    most_common,
    score_categories,
    score_sentiment,
    score_sets,
    total,
)

POS, NEU, NEG = "positive", "neutral", "negative"


def test_sentiment_metrics_worked_by_hand() -> None:
    # expected:  POS POS POS NEU NEG NEG
    # predicted: POS POS NEG NEG NEG --
    result = score_sentiment(
        [(POS, POS), (POS, POS), (POS, NEG), (NEU, NEG), (NEG, NEG), (NEG, None)]
    )
    assert (result.correct, result.total) == (3, 6)
    assert result.accuracy == pytest.approx(0.5)
    assert result.by_class[POS] == Score(tp=2, fp=0, fn=1)
    assert result.by_class[NEU] == Score(tp=0, fp=0, fn=1)
    assert result.by_class[NEG] == Score(tp=1, fp=2, fn=1)
    # F1: POS = 4/5, NEU = 0, NEG = 2/5. Macro = 1.2 / 3.
    assert result.by_class[POS].f1 == pytest.approx(0.8)
    assert result.by_class[NEU].f1 == 0
    assert result.by_class[NEG].f1 == pytest.approx(0.4)
    assert result.macro_f1 == pytest.approx(0.4)
    assert result.confusion == {
        (POS, POS): 2,
        (POS, NEG): 1,
        (NEU, NEG): 1,
        (NEG, NEG): 1,
        (NEG, None): 1,
    }


def test_macro_f1_uses_only_expected_classes_but_wrong_answers_still_count() -> None:
    # Neutral was never expected. POS: tp 1, fn 1 -> 2/3. NEG: tp 1 -> 1. Macro = 5/6.
    result = score_sentiment([(POS, POS), (POS, NEU), (NEG, NEG)])
    assert result.macro_f1 == pytest.approx(5 / 6)


def test_naive_rule_worked_by_hand() -> None:
    expected = [NEG, NEG, POS, NEU]
    answer = most_common(expected)
    assert answer == NEG
    result = score_sentiment([(label, answer) for label in expected])
    assert result.accuracy == pytest.approx(0.5)
    # NEG: tp 2, fp 2 -> F1 = 4/6. The others are 0. Macro = (2/3) / 3.
    assert result.macro_f1 == pytest.approx(2 / 9)


def test_mixed_is_not_accepted_as_an_expected_sentiment() -> None:
    with pytest.raises(ValueError, match="positive, neutral or negative"):
        score_sentiment([("mixed", POS)])


def test_empty_group_has_no_rates() -> None:
    result = score_sentiment([])
    assert (result.accuracy, result.macro_f1) == (None, None)
    assert (Score().precision, Score().recall, Score().f1) == (None, None, None)


def test_waiting_time_becomes_other_and_merges_with_it() -> None:
    assert label_pairs({"wait_time": [NEG], "food_quality": [POS, NEG]}) == {
        ("other", NEG),
        ("food_quality", POS),
        ("food_quality", NEG),
    }
    assert label_pairs({"wait_time": [NEG], "other": [NEG]}) == {("other", NEG)}


def test_aspect_metrics_worked_by_hand() -> None:
    cases = [
        # Food right. Delivery found with the wrong sentiment.
        ({("food", POS), ("delivery", NEG)}, {("food", POS), ("delivery", NEU)}),
        # Both sides of food expected, only one found. Price invented.
        ({("food", POS), ("food", NEG)}, {("food", NEG), ("price", NEG)}),
        # Failed answer: everything expected was missed.
        ({("food", POS)}, set[tuple[str, str]]()),
    ]
    assert score_categories(cases) == {
        "food": Score(tp=2, fp=0, fn=1),
        "delivery": Score(tp=1, fp=0, fn=0),
        "price": Score(tp=0, fp=1, fn=0),
    }
    pairs = score_sets(cases)
    assert pairs == {
        ("food", POS): Score(tp=1, fp=0, fn=2),
        ("food", NEG): Score(tp=1, fp=0, fn=0),
        ("delivery", NEG): Score(tp=0, fp=0, fn=1),
        ("delivery", NEU): Score(tp=0, fp=1, fn=0),
        ("price", NEG): Score(tp=0, fp=1, fn=0),
    }
    micro = total(pairs.values())
    assert micro == Score(tp=2, fp=2, fn=3)
    assert micro.precision == pytest.approx(2 / 4)
    assert micro.recall == pytest.approx(2 / 5)
    assert micro.f1 == pytest.approx(4 / 9)
