"""Compute the results of the support evaluation. Calls no model and no database.

    uv run python -m evals.support.score --dev   # while the prompt is adjusted
    uv run python -m evals.support.score         # test set and the 64 answers already labeled

A group with an invalid response counts as in real use: nothing was detected nor removed.
A group without a response has no result yet, so nothing is computed until it has one.
"""

import argparse
import sys
from collections.abc import Mapping, Sequence
from math import sqrt

from evals.answers.records import LABELS_PATH, ClaimLabel, Support
from evals.report import ratio, table
from evals.support.agreement import Agreement, agreement_report, load_agreement
from evals.support.records import (
    Batch,
    CheckOutcome,
    CheckRun,
    ExpectedLabel,
    SetName,
    SupportItem,
    answer_batches,
    check_calls,
    expected_path,
    final_checks,
    items_path,
    load_batches,
    load_check_runs,
    runs_path,
)
from mesaiq.application.dtos.support import ClaimVerdict, Deviation

MIN_DETECTED = 0.80
MAX_BARRED = 0.05

DEVIATION_NAMES = {
    Deviation.CHANGED_SUBJECT: "Sujeito trocado",
    Deviation.GENERALIZATION: "Generalização",
    Deviation.INTENSIFICATION: "Intensificação",
    Deviation.REVERSED_MEANING: "Sentido invertido",
    Deviation.ADDED_INFORMATION: "Informação acrescentada",
    Deviation.OMITTED_CAVEAT: "Ressalva omitida",
    Deviation.BASELESS_COMPARISON: "Comparação sem base",
}

Verdicts = Mapping[str, ClaimVerdict | None]  # None: the check of its group failed


def _some(ids: Sequence[str]) -> str:
    return f"{len(ids)} ({', '.join(ids[:10])}{', …' if len(ids) > 10 else ''})"


def item_verdicts(batches: Sequence[Batch], runs: Sequence[CheckRun]) -> Verdicts:
    """The verdict of every statement. Every group must have an outcome for its content."""
    final = final_checks(runs)
    if missing := [batch.id for batch in batches if batch.id not in final]:
        raise ValueError(f"faltam grupos na coleta: {_some(missing)}")
    if {(b.id, b.fingerprint) for b in batches} != {(r.batch, r.fingerprint) for r in runs}:
        raise ValueError("a coleta é de outro prompt ou de outras afirmações")
    if len({run.model_name for run in runs}) > 1:
        raise ValueError("a coleta mistura modelos")
    found: dict[str, ClaimVerdict | None] = {}
    for batch in batches:
        run = final[batch.id]
        if run.outcome == CheckOutcome.FAILED:
            found |= dict.fromkeys(batch.item_ids)
        else:
            found |= dict(zip(batch.item_ids, run.verdicts, strict=True))
    return found


def wilson(part: int, whole: int) -> str:
    """95% confidence interval of a proportion, by the Wilson method."""
    z = 1.959964
    share, spread = part / whole, z**2 / whole
    middle = share + spread / 2
    half = z * sqrt(share * (1 - share) / whole + spread / (4 * whole))
    low, high = (max((middle + side * half) / (1 + spread), 0) for side in (-1, 1))
    return f"{low:.1%} a {high:.1%}"


def _barred(ids: Sequence[str], verdicts: Verdicts) -> list[str]:
    return [i for i in ids if (verdict := verdicts[i]) is not None and not verdict.supported]


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0


def service_report(runs: Sequence[CheckRun]) -> str:
    """Cost and availability, apart from the quality."""
    final = list(final_checks(runs).values())
    tokens = [run.input_tokens + run.output_tokens for run in final]
    seconds = [run.latency_seconds for run in final]
    invalid = sum(run.outcome == CheckOutcome.FAILED for run in final)
    down = [run.latency_seconds for run in runs if run.outcome == CheckOutcome.UNAVAILABLE]
    refused = sum(run.outcome == CheckOutcome.INTERRUPTED for run in runs)
    attempts = check_calls(runs)
    return "\n\n".join(
        [
            table(
                ["Disponibilidade e custo", "Resultado"],
                [
                    ["Tentativas", str(attempts)],
                    ["Quedas, sem resposta do modelo", ratio(len(down), attempts)],
                    ["Recusas por cota, chave ou modelo", ratio(refused, attempts)],
                    ["Respostas em formato inválido", ratio(invalid, len(final))],
                    ["Tokens por resposta", f"média de {_mean(tokens):.0f}, total {sum(tokens)}"],
                    [
                        "Tempo por resposta",
                        f"média de {_mean(seconds):.1f} s, máximo de {max(seconds):.1f} s",
                    ],
                    ["Tempo até cada queda", f"média de {_mean(down):.1f} s" if down else "-"],
                ],
            ),
            "No uso real há só uma nova tentativa: se ela também cair, isso deixa a resposta sem "
            "conferência.",
        ]
    )


def pairs_report(
    batches: Sequence[Batch], expected: Sequence[ExpectedLabel], runs: Sequence[CheckRun]
) -> str:
    """Detection and mistakes on the pairs, by what each statement was written to be."""
    verdicts = item_verdicts(batches, runs)
    if set(verdicts) != {label.id for label in expected}:
        raise ValueError("os rótulos esperados não são das mesmas afirmações")
    distorted = [label for label in expected if not label.supported]
    faithful = [label.id for label in expected if label.supported]
    detected = set(_barred([label.id for label in distorted], verdicts))
    barred = _barred(faithful, verdicts)
    hard_distorted = [label.id for label in distorted if label.hard]
    hard_faithful = [label.id for label in expected if label.supported and label.hard]
    judged_distorted = [label.id for label in distorted if verdicts[label.id]]
    judged_faithful = [i for i in faithful if verdicts[i]]

    by_kind = []
    for kind, name in DEVIATION_NAMES.items():
        ids = [label.id for label in distorted if label.deviation == kind]
        named = sum((v := verdicts[i]) is not None and v.deviation == kind for i in ids)
        by_kind.append([name, ratio(len(detected & set(ids)), len(ids)), ratio(named, len(ids))])
    missed = [label.id for label in distorted if label.id not in detected]
    return "\n\n".join(
        [
            table(
                ["Medida", "Todas", "Só as difíceis", "Só as que a checagem julgou"],
                [
                    [
                        "Distorções detectadas",
                        ratio(len(detected), len(distorted)),
                        ratio(len(detected & set(hard_distorted)), len(hard_distorted)),
                        ratio(len(detected), len(judged_distorted)),
                    ],
                    [
                        "Afirmações fiéis barradas por engano",
                        ratio(len(barred), len(faithful)),
                        ratio(len(set(barred) & set(hard_faithful)), len(hard_faithful)),
                        ratio(len(barred), len(judged_faithful)),
                    ],
                ],
            ),
            table(
                ["Medida", "Intervalo de confiança de 95% (Wilson)"],
                [
                    ["Distorções detectadas", wilson(len(detected), len(distorted))],
                    ["Afirmações fiéis barradas por engano", wilson(len(barred), len(faithful))],
                ],
            ),
            table(["Tipo de desvio", "Detectadas", "Detectadas com o tipo certo"], by_kind),
            f"Distorções não detectadas: {', '.join(missed) or 'nenhuma'}. "
            f"Fiéis barradas: {', '.join(barred) or 'nenhuma'}.",
            service_report(runs),
        ]
    )


def decision(expected: Sequence[ExpectedLabel], verdicts: Verdicts) -> str:
    """Apply the criterion that was written before the first call."""
    distorted = [label.id for label in expected if not label.supported]
    faithful = [label.id for label in expected if label.supported]
    detected = len(_barred(distorted, verdicts)) / len(distorted)
    barred = len(_barred(faithful, verdicts)) / len(faithful)
    passed = detected >= MIN_DETECTED and barred <= MAX_BARRED
    return (
        f"**Critério: {'aprovado' if passed else 'não aprovado'}.** Exige detectar pelo menos "
        f"{MIN_DETECTED:.0%} das distorções e barrar por engano no máximo {MAX_BARRED:.0%} "
        "das afirmações fiéis."
    )


def agreed_report(
    expected: Sequence[ExpectedLabel], agreement: Agreement, verdicts: Verdicts
) -> str:
    """Secondary measure: only the items that the person labeled as expected."""
    supported = {label.id: label.supported for label in expected}
    distorted = [i for i in agreement.agreed if not supported[i]]
    faithful = [i for i in agreement.agreed if supported[i]]
    return table(
        ["Medida secundária, só onde a pessoa concorda", "Resultado"],
        [
            ["Distorções detectadas", ratio(len(_barred(distorted, verdicts)), len(distorted))],
            [
                "Afirmações fiéis barradas por engano",
                ratio(len(_barred(faithful, verdicts)), len(faithful)),
            ],
        ],
    )


def answers_report(
    batches: Sequence[Batch], labels: Sequence[ClaimLabel], runs: Sequence[CheckRun]
) -> str:
    """The statements that Gemini wrote for the answers evaluation, with their old labels."""
    supported = {label.claim: label.supported for label in labels}
    texts = {i: claim.text for b in batches for i, claim in zip(b.item_ids, b.claims, strict=True)}
    if len(supported) != len(labels) or sorted(texts.values()) != sorted(supported):
        raise ValueError("os rótulos das respostas não são das mesmas afirmações")
    verdicts = item_verdicts(batches, runs)
    groups: dict[Support, str] = {
        "sim": "Sustentadas",
        "parcialmente": "Sustentadas em parte",
        "não": "Não sustentadas",
    }
    rows = []
    for value, name in groups.items():
        ids = [i for i, text in texts.items() if supported[text] == value]
        rows.append([name, ratio(len(_barred(ids, verdicts)), len(ids))])
    return (
        table(["Rótulo já existente", "Retiradas pela checagem"], rows)
        + "\n\n"
        + service_report(runs)
    )


def _pairs(name: SetName) -> tuple[list[Batch], list[ExpectedLabel], list[CheckRun]]:
    items = {item.id for item in SupportItem.load(items_path(name))}
    expected = ExpectedLabel.load(expected_path(name))
    if items != {label.id for label in expected}:
        raise ValueError("faltam rótulos esperados")
    return load_batches(name), expected, load_check_runs(runs_path(name))


def build_report() -> str:
    """The final result: refuses to run if any call or label is missing."""
    batches, expected, runs = _pairs("test")
    agreement = load_agreement()
    if not agreement.valid:
        raise ValueError("há rótulos contrários ou em dúvida demais")
    verdicts = item_verdicts(batches, runs)
    return "\n\n".join(
        [
            decision(expected, verdicts),
            "### Pares de teste",
            pairs_report(batches, expected, runs),
            "### Rótulo da pessoa e rótulo esperado",
            agreement_report(agreement),
            agreed_report(expected, agreement, verdicts),
            "### As 64 afirmações já rotuladas",
            answers_report(
                answer_batches(),
                ClaimLabel.load(LABELS_PATH),
                load_check_runs(runs_path("answers")),
            ),
        ]
    )


def main() -> int:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description="Compute the results of the support evaluation.")
    parser.add_argument("--dev", action="store_true", help="only the set that adjusts the prompt")
    args = parser.parse_args()
    try:
        print(pairs_report(*_pairs("dev")) if args.dev else build_report())
    except (OSError, ValueError) as exc:
        print(f"Resultado não calculado: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
