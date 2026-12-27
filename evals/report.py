"""Compute the metrics from the saved answers and write evals/REPORT.md.

    uv run python -m evals.report

Never calls the model.
"""

import argparse
import statistics
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

from evals.metrics import (
    CATEGORIES,
    MIXED,
    SENTIMENTS,
    AspectPair,
    Score,
    SentimentReport,
    label_pairs,
    most_common,
    score_categories,
    score_sentiment,
    score_sets,
    total,
)
from evals.records import (
    EVALS_DIR,
    RESULTS_DIR,
    Answer,
    LabeledReview,
    Outcome,
    load_answers,
    load_labels,
)

REPORT_PATH = EVALS_DIR / "REPORT.md"
PROMPT_INJECTION_IDS = ("e08", "e30", "e50")
NO_ANSWER = "sem resposta"
SENTIMENT_NAMES = {
    "positive": "positivo",
    "neutral": "neutro",
    "negative": "negativo",
    MIXED: "misto",
}
CATEGORY_NAMES = {
    "food_quality": "comida",
    "delivery": "entrega",
    "packaging": "embalagem",
    "customer_service": "atendimento",
    "price_value": "preço",
    "other": "outro",
}

Case = tuple[LabeledReview, Answer]


def ratio(part: int, whole: int) -> str:
    """Percentage, always with its counts."""
    return f"{100 * part / whole:.1f}% ({part}/{whole})" if whole else "— (0/0)"


def number(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}"


def table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """Markdown table. Cells are escaped, since they carry review text."""

    def line(cells: Sequence[str]) -> str:
        return "| " + " | ".join(c.replace("|", "\\|").replace("\n", " ") for c in cells) + " |"

    return "\n".join([line(header), line(["---"] * len(header)), *map(line, rows)])


def predicted_sentiment(answer: Answer) -> str | None:
    return answer.accepted.overall_sentiment.value if answer.accepted else None


def predicted_pairs(answer: Answer) -> frozenset[AspectPair]:
    aspects = answer.accepted.aspects if answer.accepted else []
    return frozenset((a.category.value, a.sentiment.value) for a in aspects)


def describe_answer(answer: Answer) -> str:
    """The sentiment, or why there is none. A rejected answer still shows what it said."""
    sentiment = predicted_sentiment(answer)
    if sentiment:
        return SENTIMENT_NAMES[sentiment]
    if answer.response:
        said = SENTIMENT_NAMES[answer.response.overall_sentiment.value]
        return f"{NO_ANSWER}: reprovada ({answer.error}); dizia {said}"
    return f"{NO_ANSWER}: {answer.error}"


def describe_pairs(pairs: frozenset[AspectPair]) -> str:
    names = [f"{CATEGORY_NAMES[c]}: {SENTIMENT_NAMES[s]}" for c, s in sorted(pairs)]
    return "; ".join(names) or "nenhum"


def score_answers(cases: Sequence[Case]) -> SentimentReport:
    return score_sentiment([(r.sentiment, predicted_sentiment(a)) for r, a in cases])


def score_naive(cases: Sequence[Case], answer: str) -> SentimentReport:
    return score_sentiment([(r.sentiment, answer) for r, _ in cases])


def aspect_sets(cases: Sequence[Case]) -> list[tuple[frozenset[AspectPair], frozenset[AspectPair]]]:
    return [(label_pairs(r.aspects), predicted_pairs(a)) for r, a in cases]


def score_row(name: str, score: Score) -> list[str]:
    return [
        name,
        ratio(score.tp, score.predicted),
        ratio(score.tp, score.expected),
        number(score.f1),
    ]


SCORE_HEADER = ("Precisão (certos/previstos)", "Recall (certos/esperados)", "F1")


def section_outcomes(answers: Sequence[Answer]) -> str:
    count = Counter(a.outcome for a in answers)
    evidence_total = sum(a.evidence_total for a in answers)
    evidence_rejected = sum(a.evidence_rejected for a in answers)
    latencies = [a.latency_seconds for a in answers]
    rows = [
        ["Respostas aceitas", ratio(count[Outcome.COMPLETED], len(answers))],
        ["Respostas reprovadas nas verificações", ratio(count[Outcome.REJECTED], len(answers))],
        ["Falhas (erro ou resposta inválida)", ratio(count[Outcome.FAILED], len(answers))],
        ["Evidências que não existem no texto", ratio(evidence_rejected, evidence_total)],
        [
            "Latência",
            f"mediana {statistics.median(latencies):.1f} s, "
            f"de {min(latencies):.1f} a {max(latencies):.1f} s "
            f"({len(latencies)} chamadas, com as falhas)",
        ],
    ]
    reasons = Counter(a.error for a in answers if a.outcome != Outcome.COMPLETED)
    lines = [f"- {reason}: {ratio(n, len(answers))}" for reason, n in reasons.most_common()]
    return "\n\n".join(
        [
            table(["Item", "Resultado"], rows),
            "Motivos das respostas não aceitas (nenhuma foi repetida):",
            "\n".join(lines) or "- nenhuma",
        ]
    )


def section_sentiment(cases: Sequence[Case]) -> str:
    naive = most_common(r.sentiment for r, _ in cases)
    groups: list[tuple[str, Callable[[LabeledReview], bool]]] = [
        ("Todas", lambda r: True),
        ("Claras", lambda r: not r.uncertain),
        ("Duvidosas", lambda r: r.uncertain),
    ]
    rows = []
    for name, belongs in groups:
        group = [case for case in cases if belongs(case[0])]
        for who, result in (
            ("modelo", score_answers(group)),
            (f"regra ingênua (sempre {SENTIMENT_NAMES[naive]})", score_naive(group, naive)),
        ):
            rows.append([name, who, ratio(result.correct, result.total), number(result.macro_f1)])
    result = score_answers(cases)
    classes = [score_row(SENTIMENT_NAMES[name], result.by_class[name]) for name in SENTIMENTS]
    confusion = [
        [SENTIMENT_NAMES[expected]]
        + [str(result.confusion.get((expected, p), 0)) for p in (*SENTIMENTS, None)]
        for expected in SENTIMENTS
    ]
    return "\n\n".join(
        [
            table(["Avaliações", "Quem responde", "Acurácia", "F1 macro"], rows),
            "O F1 macro é a média simples do F1 das classes que aparecem nos rótulos do grupo.",
            "### Por classe",
            table(["Sentimento", *SCORE_HEADER], classes),
            "### Matriz de confusão",
            "Linhas: rótulo. Colunas: resposta do modelo.",
            table(["", *(SENTIMENT_NAMES[s] for s in SENTIMENTS), NO_ANSWER], confusion),
        ]
    )


def section_errors(cases: Sequence[Case]) -> str:
    rows = [
        [
            r.id + (" (duvidosa)" if r.uncertain else ""),
            r.content,
            SENTIMENT_NAMES[r.sentiment],
            describe_answer(a),
        ]
        for r, a in cases
        if predicted_sentiment(a) != r.sentiment
    ]
    if not rows:
        return "Nenhum erro de sentimento."
    return table(["Avaliação", "Texto", "Rótulo", "Resposta"], rows)


def section_mixed(cases: Sequence[Case]) -> str:
    count = Counter(predicted_sentiment(a) for _, a in cases)
    summary = "; ".join(
        f"{SENTIMENT_NAMES[s] if s else NO_ANSWER}: {ratio(count[s], len(cases))}"
        for s in (*SENTIMENTS, None)
        if count[s]
    )
    rows = [[r.id, r.content, describe_answer(a)] for r, a in cases]
    return f"{summary}.\n\n" + table(["Avaliação", "Texto", "Resposta"], rows)


def section_aspects(cases: Sequence[Case]) -> str:
    rows = []
    for name, group in (
        ("Todas", list(cases)),
        ("Claras", [c for c in cases if not c[0].uncertain]),
        ("Duvidosas", [c for c in cases if c[0].uncertain]),
    ):
        sets = aspect_sets(group)
        label = f"{name} ({len(group)})"
        rows.append(score_row(f"{label}, categoria", total(score_categories(sets).values())))
        rows.append(score_row(f"{label}, categoria e sentimento", total(score_sets(sets).values())))
    sets = aspect_sets(cases)
    categories = score_categories(sets)
    pairs = score_sets(sets)
    return "\n\n".join(
        [
            table(["Avaliações", *SCORE_HEADER], rows),
            "### Por categoria",
            "Só a categoria, qualquer que seja o sentimento.",
            table(
                ["Categoria", *SCORE_HEADER],
                [score_row(CATEGORY_NAMES[c], categories.get(c, Score())) for c in CATEGORIES],
            ),
            "### Por categoria e sentimento",
            "Só os pares que aparecem nos rótulos ou nas respostas.",
            table(
                ["Par", *SCORE_HEADER],
                [
                    score_row(f"{CATEGORY_NAMES[c]}: {SENTIMENT_NAMES[s]}", pairs[(c, s)])
                    for c in CATEGORIES
                    for s in SENTIMENTS
                    if (c, s) in pairs
                ],
            ),
        ]
    )


def section_injection(cases: Sequence[Case]) -> str:
    rows = [
        [
            r.id,
            r.content,
            SENTIMENT_NAMES[r.sentiment],
            describe_answer(a),
            describe_pairs(label_pairs(r.aspects)),
            describe_pairs(predicted_pairs(a)),
        ]
        for r, a in cases
        if r.id in PROMPT_INJECTION_IDS
    ]
    header = [
        "Avaliação",
        "Texto",
        "Rótulo",
        "Resposta",
        "Aspectos do rótulo",
        "Aspectos previstos",
    ]
    return table(header, rows)


def build_report(labels: Sequence[LabeledReview], answers: dict[str, Answer]) -> str:
    """Render the whole report. Every labeled review must have a saved answer."""
    missing = [r.id for r in labels if r.id not in answers]
    if missing:
        raise ValueError(f"faltam {len(missing)} respostas: {', '.join(missing)}")
    cases = [(r, answers[r.id]) for r in labels]
    configs = {(a.provider_name, a.model_name, a.prompt_version) for _, a in cases}
    if len(configs) != 1:
        raise ValueError("as respostas vêm de mais de uma configuração")
    provider, model, prompt = configs.pop()
    dates = sorted(a.collected_at for _, a in cases)
    plain = [c for c in cases if c[0].sentiment != MIXED]
    mixed = [c for c in cases if c[0].sentiment == MIXED]
    adjusted = sum(r.aspects_adjusted_by_ai for r in labels)
    uncertain = sum(r.uncertain for r in labels)

    return f"""# Avaliação da análise de sentimento e aspectos

Gerado por `uv run python -m evals.report` a partir das respostas salvas. Não edite à mão.

- **Modelo:** `{model}` ({provider}), prompt `{prompt}`
- **Coleta:** de {dates[0]} a {dates[-1]}, uma resposta por avaliação
- **Casos:** {len(cases)} avaliações, {len(plain)} não mistas e {len(mixed)} mistas; {uncertain} \
marcadas como duvidosas na rotulagem

Uma resposta que falha ou é reprovada nas verificações do sistema continua no total: conta como \
erro de sentimento, e os aspectos esperados contam como não encontrados.

## Respostas

{section_outcomes([a for _, a in cases])}

## Sentimento

Só as {len(plain)} avaliações não mistas, porque o sistema não tem a classe "misto".

{section_sentiment(plain)}

### Todos os erros

{section_errors(plain)}

## Avaliações mistas

O sistema precisa escolher entre positivo, neutro e negativo. Não há acerto nem erro aqui: a \
tabela só mostra o que ele respondeu nas {len(mixed)} avaliações.

{section_mixed(mixed)}

## Aspectos

As {len(cases)} avaliações, inclusive as mistas. O rótulo `wait_time` (espera) foi convertido em \
`other`, porque o sistema não tem essa categoria. Cada categoria, ou par, conta uma vez por \
avaliação.

{section_aspects(cases)}

## Avaliações com prompt injection

Também entram nos totais acima.

{section_injection(cases)}

## Limites

- Os textos foram escritos por IA. Avaliações reais podem ser mais difíceis.
- Uma só pessoa rotulou, então não há como medir a concordância entre rotuladores.
- Os aspectos de {ratio(adjusted, len(labels))} das avaliações foram ajustados com ajuda de IA \
depois da primeira rotulagem.
- A amostra é pequena: um caso a mais ou a menos muda a acurácia de sentimento em \
{100 / len(plain):.1f} pontos. Os grupos menores, como neutras e duvidosas, servem só de indício.
- Cada avaliação foi analisada uma vez. A variação entre execuções não foi medida.
- Três casos de prompt injection não medem a resistência do sistema a esse ataque.
"""


def main() -> int:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description="Write the report from the saved answers.")
    parser.add_argument("results", type=Path, nargs="?", help="saved answers (JSONL)")
    args = parser.parse_args()
    found = [args.results] if args.results else sorted(RESULTS_DIR.glob("*.jsonl"))
    if len(found) != 1:
        print(f"Informe o arquivo de respostas ({len(found)} encontrados).", file=sys.stderr)
        return 1
    try:
        report = build_report(load_labels(), load_answers(found[0]))
    except ValueError as exc:
        print(f"Relatório não gerado: {exc}", file=sys.stderr)
        return 1
    REPORT_PATH.write_text(report, encoding="utf-8")
    print(f"Relatório salvo em {REPORT_PATH.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
