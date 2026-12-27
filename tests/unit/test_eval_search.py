"""Search evaluation with invented data: blind pooling and metrics worked out by hand."""

import re
from pathlib import Path

import pytest
from evals.search.pool import Ranking, build_pool
from evals.search.records import (
    LABELS_PATH,
    ORIGIN_PATH,
    QUESTIONS_PATH,
    REVIEWS_PATH,
    SEARCH_DIR,
    LabelItem,
    Method,
    Origin,
    Question,
    SearchReview,
    save,
)
from evals.search.score import build_report, score

CONTENTS = {f"r{i}": f"texto {i}" for i in range(9)}
REVIEWS = [SearchReview(id=i, restaurant="x", rating=3, content=c) for i, c in CONTENTS.items()]
QUESTIONS = [
    Question(id="q1", restaurant="x", question="Um?", kind="same_words", key_terms=[]),
    Question(id="q2", restaurant="x", question="Dois?", kind="different_words", key_terms=[]),
    Question(id="q3", restaurant="x", question="Três?", kind="no_answer", key_terms=[]),
]
RANKINGS: dict[tuple[str, Method], Ranking] = {
    ("q1", "semantic"): [("r1", 0.9), ("r2", 0.8), ("r3", 0.7)],
    ("q1", "text"): [("r3", 0.2), ("r4", 0.1)],
    ("q2", "semantic"): [("r5", 0.9)],
    ("q2", "text"): [],
    ("q3", "semantic"): [("r6", 0.9), ("r7", 0.8)],
    ("q3", "text"): [],
}


def test_metrics_worked_by_hand() -> None:
    rankings = {
        "q1": ["a", "b", "c"],  # b is right, d was missed: rank 2, recall 1/2
        "q2": ["x"],  # nothing relevant was labeled: a miss, without recall
        "q3": [],  # e was missed: recall 0
        "q4": ["1", "2", "3", "4", "5", "f"],  # f is right, but only in the 6th place
    }
    result = score(rankings, {"q1": {"b", "d"}, "q2": set(), "q3": {"e"}, "q4": {"f"}})
    assert (result.hits, result.questions) == (1, 4)
    assert result.mrr == pytest.approx(1 / 2 / 4)
    assert result.recall == pytest.approx((1 / 2 + 0 + 0) / 3)
    assert result.recall_questions == 3


def test_only_the_first_relevant_result_counts_for_mrr() -> None:
    result = score({"q": ["a", "b", "c"]}, {"q": {"b", "c"}})
    assert (result.hits, result.mrr, result.recall) == (1, 0.5, 1.0)


def test_no_questions() -> None:
    result = score({}, {})
    assert (result.questions, result.mrr, result.recall) == (0, None, None)


def test_pool_has_each_review_once_and_hides_the_origin() -> None:
    items, origins = build_pool(QUESTIONS, CONTENTS, RANKINGS)
    assert [i.id for i in items] == ["i001", "i002", "i003", "i004", "i005"]
    assert sorted((i.question, i.review) for i in items) == [
        ("Dois?", "texto 5"),
        ("Um?", "texto 1"),
        ("Um?", "texto 2"),
        ("Um?", "texto 3"),
        ("Um?", "texto 4"),
    ]
    assert set(items[0].model_dump()) == {"id", "question", "review", "relevant"}
    assert all(item.relevant is None for item in items)

    assert len(origins) == 8
    shared = [o for o in origins if o.review_id == "r3"]
    assert [(o.method, o.rank) for o in shared] == [("semantic", 3), ("text", 1)]
    assert shared[0].item == shared[1].item
    assert [o.item for o in origins if o.question_id == "q3"] == [None, None]


def test_pool_order_depends_only_on_the_seed() -> None:
    swapped: dict[tuple[str, Method], Ranking] = {
        (question, "text" if method == "semantic" else "semantic"): ranking
        for (question, method), ranking in RANKINGS.items()
    }
    items, _ = build_pool(QUESTIONS, CONTENTS, RANKINGS)
    assert build_pool(QUESTIONS, CONTENTS, swapped)[0] == items
    orders = {
        tuple(i.review for i in build_pool(QUESTIONS, CONTENTS, RANKINGS, seed)[0])
        for seed in range(20)
    }
    assert len(orders) > 1


def _labeled(*relevant_reviews: str) -> tuple[list[LabelItem], list[Origin]]:
    items, origins = build_pool(QUESTIONS, CONTENTS, RANKINGS)
    texts = {CONTENTS[review] for review in relevant_reviews}
    return [i.model_copy(update={"relevant": i.review in texts}) for i in items], origins


def test_report_worked_by_hand() -> None:
    report = build_report(QUESTIONS, REVIEWS, *_labeled("r2", "r4"))
    # q1: semantic finds r2 in 2nd, text finds r4 in 2nd, 1 of 2 each. q2: nothing relevant.
    assert "| Todas | semântica | 50.0% (1/2) | 0.25 | 0.50 (1 perguntas) |" in report
    assert "| Mesmas palavras | por palavras | 100.0% (1/1) | 0.50 | 0.50 (1 perguntas) |" in report
    assert "| Outras palavras | semântica | 0.0% (0/1) | 0.00 | — (0 perguntas) |" in report
    assert "| Três? | 2 | 0 |" in report
    assert "relativo aos itens rotulados" in report


def test_report_refuses_missing_or_changed_labels() -> None:
    items, origins = _labeled("r2")
    missing = [items[0].model_copy(update={"relevant": None}), *items[1:]]
    with pytest.raises(ValueError, match="faltam 1 rótulos: i001"):
        build_report(QUESTIONS, REVIEWS, missing, origins)
    changed = [items[0].model_copy(update={"review": "outro"}), *items[1:]]
    for wrong in (changed, items[1:], [*items, items[0]]):
        with pytest.raises(ValueError, match="não são os mesmos"):
            build_report(QUESTIONS, REVIEWS, wrong, origins)


def test_files_keep_unicode_line_breaks(tmp_path: Path) -> None:
    items = [LabelItem(id="i1", question="a\u2028b", review="c\nd", relevant=True)]
    save(tmp_path / "f.jsonl", items)
    assert LabelItem.load(tmp_path / "f.jsonl") == items


def test_frozen_data() -> None:
    reviews, questions = SearchReview.load(REVIEWS_PATH), Question.load(QUESTIONS_PATH)
    assert len({r.content for r in reviews}) == len({r.id for r in reviews}) == 200
    for restaurant in ("cantina", "sertao"):
        assert sum(r.restaurant == restaurant for r in reviews) == 100
    kinds = [q.kind for q in questions]
    assert [kinds.count(k) for k in ("same_words", "different_words", "no_answer")] == [10, 10, 3]


def test_labeling_file_matches_its_origin() -> None:
    items, origins = LabelItem.load(LABELS_PATH), Origin.load(ORIGIN_PATH)
    questions = {q.id: q for q in Question.load(QUESTIONS_PATH)}
    contents = {r.id: r.content for r in SearchReview.load(REVIEWS_PATH)}
    linked = {
        o.item: (questions[o.question_id].question, contents[o.review_id])
        for o in origins
        if o.item
    }
    assert {i.id: (i.question, i.review) for i in items} == linked
    assert len(items) == len(linked)
    # The label may be filled in later; nothing else may tell which method found the item.
    for line in LABELS_PATH.read_text(encoding="utf-8").splitlines():
        assert re.fullmatch(
            r'\{"id": "i\d{3}", "question": ".+", "review": ".+", "relevant": (null|true|false)\}',
            line,
        )


def test_published_report_has_the_computed_results() -> None:
    result = build_report(
        Question.load(QUESTIONS_PATH),
        SearchReview.load(REVIEWS_PATH),
        LabelItem.load(LABELS_PATH),
        Origin.load(ORIGIN_PATH),
    )
    assert result in (SEARCH_DIR / "REPORT.md").read_text(encoding="utf-8")
