"""Write evals/real/REPORT.md from the stored numbers.

uv run python -m evals.real.volume_report
"""

from collections.abc import Sequence
from pathlib import Path

from evals.real.volume_results import (
    CRITERION_SIZE,
    RESULTS_PATH,
    Moment,
    RequestSet,
    Results,
    Run,
    StatisticsState,
)

REPORT_PATH = Path(__file__).with_name("REPORT.md")
_MOMENTS = {"A": "A, logo depois da carga", "B": "B, com estatísticas"}


def _whole(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def _decimal(value: float, places: int = 2) -> str:
    return f"{value:.{places}f}".replace(".", ",")


def _time(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    return f"{_decimal(seconds * 1000, 0)} ms" if seconds < 1 else f"{_decimal(seconds)} s"


def _done(result: RequestSet) -> str:
    text = f"{result.done} de {result.planned}"
    return text if result.cut_after is None else f"{text}, parado"


def _errors(result: RequestSet) -> str:
    failed = {status: count for status, count in result.statuses.items() if status != "200"}
    detail = ", ".join(f"{count} de {status}" for status, count in failed.items())
    return f"{result.errors} ({detail})" if detail else "0"


def _row(*cells: str) -> str:
    return f"| {' | '.join(cells)} |"


def _table(header: tuple[str, ...], rows: list[str]) -> list[str]:
    return [_row(*header), _row(*("---" for _ in header)), *rows, ""]


def _criteria(run: Run) -> list[str]:
    measured = next((size for size in run.sizes if size.size == CRITERION_SIZE), None)
    if measured is None:
        return ["O tamanho do critério não foi medido.", ""]
    rows = []
    for key, name in _MOMENTS.items():
        moment = measured.moments[key]  # type: ignore[index]
        for what, result in (("Busca", moment.searches), ("Relatório", moment.reports)):
            if result:
                verdict = "cumprido" if result.meets_criterion else "não cumprido"
                rows.append(_row(what, name, _time(result.p95), _errors(result), f"**{verdict}**"))
    return _table(("O que", "Momento", "p95", "Erros", "Critério"), rows)


def _times(run: Run, kind: str) -> list[str]:
    rows = []
    for size in run.sizes:
        for key, moment in size.moments.items():
            result = moment.searches if kind == "searches" else moment.reports
            if result:
                rows.append(
                    _row(
                        _whole(size.size),
                        key,
                        _time(result.median),
                        _time(result.p95),
                        _time(result.maximum),
                        _done(result),
                        _errors(result),
                    )
                )
    header = ("Avaliações", "Momento", "Mediana", "p95", "Máximo", "Feitos", "Erros")
    return _table(header, rows)


def _loads(run: Run) -> list[str]:
    rows = []
    for size in run.sizes:
        for name, load in (("Importação", size.imported), ("Vetores", size.vectors)):
            rows.append(
                _row(
                    _whole(size.size),
                    name,
                    _time(load.seconds) if load.seconds < 60 else _minutes(load.seconds),
                    _whole(load.calls),
                    f"{_whole(load.peak_mib)} MiB",
                    _decimal(size.size / load.seconds, 1)
                    if size.size / load.seconds < 100
                    else _whole(round(size.size / load.seconds)),
                )
            )
    header = ("Avaliações", "Etapa", "Tempo", "Chamadas", "Pico de memória", "Por segundo")
    return _table(header, rows)


def _minutes(seconds: float) -> str:
    return f"{_decimal(seconds / 60, 1)} min"


def _state(state: StatisticsState) -> tuple[str, ...]:
    return (
        f"{state.tables_without_autovacuum} de {state.tables}",
        str(state.analyze_runs),
        str(state.columns_with_statistics),
        "nunca contou" if state.estimated_reviews < 0 else _whole(state.estimated_reviews),
    )


def _states(moments: Sequence[tuple[str, str, Moment]]) -> list[str]:
    rows = [
        _row(name, key, when, *_state(state))
        for name, key, moment in moments
        for when, state in (("antes", moment.before), ("depois", moment.after))
    ]
    header = (
        "Avaliações",
        "Momento",
        "Leitura",
        "Tabelas sem autovacuum",
        "Vezes que o ANALYZE rodou",
        "Colunas com estatísticas",
        "Avaliações estimadas",
    )
    return _table(header, rows)


def _roadmap(run: Run) -> list[str]:
    found = run.roadmap
    if found is None:
        return ["Não foi feito nesta rodada.", ""]
    lines = [
        f"São {_whole(found.size)} avaliações **fictícias** em {found.months} meses.",
        "",
        *_table(
            ("Momento", "Relatórios", "Mediana", "Máximo", "Erros"),
            [
                _row(
                    _MOMENTS[key],
                    _done(moment.reports),
                    _time(moment.reports.median),
                    _time(moment.reports.maximum),
                    _errors(moment.reports),
                )
                for key, moment in found.moments.items()
            ],
        ),
        "Tempo de cada consulta de um relatório, pelo `EXPLAIN ANALYZE`:",
        "",
        *_table(
            ("Consulta", *(_MOMENTS[key] for key in found.query_seconds)),
            [
                _row(name, *(_time(times[name]) for times in found.query_seconds.values()))
                for name in next(iter(found.query_seconds.values()), {})
            ],
        ),
    ]
    if found.repository_queries:
        lines += [
            "Consultas de estatísticas, usadas nas respostas e no servidor MCP, e a última página "
            "da lista de avaliações, chamadas direto no repositório, sem a API:",
            "",
            *_table(
                ("Consulta", "Momento", "Mediana", "Máximo", "Feitas"),
                [
                    _row(name, _MOMENTS[key], _time(t.median), _time(t.maximum), str(t.done))
                    for key, queries in found.repository_queries.items()
                    for name, t in queries.items()
                ],
            ),
        ]
    return lines


def _environment(run: Run) -> list[str]:
    env = run.environment
    rows = [
        ("Processador", f"{env.processor}, {env.cores} núcleos"),
        (
            "Memória",
            f"{_decimal(env.memory_gib, 1)} GiB, {_decimal(env.free_memory_gib, 1)} livres",
        ),
        ("Carga do sistema antes", _decimal(env.load_before)),
        ("Sistema", f"{env.system}, Linux {env.kernel}"),
        ("PostgreSQL", f"{env.postgresql}, pgvector {env.pgvector}"),
        ("`shared_buffers`", env.shared_buffers),
        ("Python", env.python),
        ("fastembed", f"{env.fastembed}, onnxruntime {env.onnxruntime}"),
        ("MesaIQ", f"{env.mesaiq}, commit `{env.commit}`"),
        ("Limite de envio", f"{env.upload_limit_mib} MiB só na medição; o padrão é 10 MiB"),
    ]
    return _table(("O que", "Valor"), [_row(*row) for row in rows])


def render_run(run: Run) -> list[str]:
    """The sections of one run, the criteria first."""
    first = [
        _row(
            _whole(size.size),
            _time(size.first_search),
            f"{_whole(size.requests_peak_mib)} MiB",
            _whole(size.months),
            _whole(size.reviews_with_criticism),
        )
        for size in run.sizes
    ]
    states = [
        (_whole(size.size), key, moment)
        for size in run.sizes
        for key, moment in size.moments.items()
    ]
    if run.roadmap:
        states += [
            (f"{_whole(run.roadmap.size)} fictícias", key, moment)
            for key, moment in run.roadmap.moments.items()
        ]
    unfinished = [] if run.minutes else ["**Esta rodada não terminou.**", ""]
    return [
        *unfinished,
        f"### Critérios: p95 de até 1 segundo com {_whole(CRITERION_SIZE)} avaliações",
        "",
        *_criteria(run),
        "### Buscas",
        "",
        *_times(run, "searches"),
        "### Relatórios",
        "",
        *_times(run, "reports"),
        "### Primeira busca e memória",
        "",
        "A primeira busca carrega o modelo e fica fora das 100. O pico de memória é o do "
        "processo da API durante as buscas e os relatórios.",
        "",
        *_table(
            ("Avaliações", "Primeira busca", "Pico de memória", "Meses", "Com crítica inventada"),
            first,
        ),
        "### Importação e vetores",
        "",
        *_loads(run),
        "### Ponto do ROADMAP: relatório logo depois de uma carga grande",
        "",
        *_roadmap(run),
        "### Como cada momento foi confirmado",
        "",
        *_states(states),
        "### Computador e versões",
        "",
        *_environment(run),
    ]


def _slower(first: RequestSet, second: RequestSet) -> str:
    """What got slower in the second run, as far as the published times can show."""
    pairs = (
        ("mediana", first.median, second.median),
        ("p95", first.p95, second.p95),
        ("máximo", first.maximum, second.maximum),
    )
    slower = [
        name
        for name, old, new in pairs
        if old is not None and new is not None and new > old and _time(new) != _time(old)
    ]
    return ", ".join(slower) or "—"


def _side_by_side(first: Run, second: Run) -> list[str]:
    """Median, p95 and maximum of both runs, for the sizes that both measured."""

    def times(result: RequestSet) -> str:
        text = " / ".join(_time(t) for t in (result.median, result.p95, result.maximum))
        return text if result.cut_after is None else f"{text} ({_done(result)})"

    old_sizes = {size.size: size for size in first.sizes}
    rows = []
    for what in ("Busca", "Relatório"):
        for size in second.sizes:
            if size.size not in old_sizes:
                continue
            for key, moment in size.moments.items():
                old_moment = old_sizes[size.size].moments[key]
                old, new = (
                    (old_moment.searches, moment.searches)
                    if what == "Busca"
                    else (old_moment.reports, moment.reports)
                )
                if old and new:
                    cells = (times(old), times(new), _slower(old, new))
                    rows.append(_row(what, _whole(size.size), key, *cells))
    header = ("O que", "Avaliações", "Momento", "Rodada 1", "Rodada 2", "Mais lento na rodada 2")
    return _table(header, rows)


def _conditions(first: Run, second: Run) -> list[str]:
    def cells(run: Run) -> list[str]:
        env = run.environment
        return [
            f"`{env.commit}`",
            _decimal(env.load_before),
            f"{_decimal(env.free_memory_gib, 1)} GiB",
            "não terminou" if run.minutes is None else f"{_decimal(run.minutes, 1)} min",
            " / ".join(_time(size.imported.seconds) for size in run.sizes) or "—",
            " / ".join(_minutes(size.vectors.seconds) for size in run.sizes) or "—",
        ]

    names = (
        "Commit",
        "Carga do sistema antes",
        "Memória livre antes",
        "Tempo total",
        "Importação, por tamanho",
        "Vetores, por tamanho",
    )
    rows = [_row(*line) for line in zip(names, cells(first), cells(second), strict=True)]
    return _table(("Condição", "Rodada 1", "Rodada 2"), rows)


def _comparison(first: Run, second: Run) -> list[str]:
    """Both runs side by side, with what the difference can and cannot show."""
    return [
        "## Comparação das duas rodadas",
        "",
        "Entre elas, o MesaIQ recebeu a [correção](volume_notes.md) da junção entre avaliações e "
        "análises. **O computador também estava em condições diferentes**: a carga do sistema "
        f"antes de começar era de {_decimal(first.environment.load_before)} na rodada 1 e de "
        f"{_decimal(second.environment.load_before)} na rodada 2.",
        "",
        f"### Critérios, com {_whole(CRITERION_SIZE)} avaliações",
        "",
        "**Rodada 1:**",
        "",
        *_criteria(first),
        "**Rodada 2:**",
        "",
        *_criteria(second),
        "### Tempos lado a lado",
        "",
        "Cada célula tem mediana / p95 / máximo. A é logo depois da carga; B, com estatísticas.",
        "",
        *_side_by_side(first, second),
        "### Condições",
        "",
        *_conditions(first, second),
        "### Como ler a diferença",
        "",
        "- **Relatório no momento A:** com muitas avaliações, a queda de segundos para "
        "milissegundos vem da correção. Os planos da [rodada 1](volume_plans.md) comparavam as "
        "listas item a item; os da [rodada 2](volume_plans_2.md), não. O quanto o computador mais "
        "livre também ajudou não dá para separar.",
        "- **Relatório no momento B:** a mediana e o p95 pioraram em todos os tamanhos, mesmo com "
        "o computador mais livre. Um custo assim era esperado da correção, mas uma rodada de cada "
        "não basta para dizer quanto é dela.",
        "- **Buscas, importação e vetores:** a correção não mexe neles. A diferença, para melhor "
        "ou para pior, não pode ser atribuída a ela: pode vir do computador ou da variação normal.",
        "",
    ]


def render(results: Results) -> str:
    lines = [
        "# Resultado: tempo com avaliações reais",
        "",
        "O método e os critérios foram escritos antes, no [README](README.md). As críticas são "
        "**inventadas**, então nada pode ser concluído do conteúdo do relatório. Aqui só há "
        "tempos e contagens: nenhum texto real é publicado.",
        "",
        "A causa do que ficou lento e a correção estão nas [notas](volume_notes.md).",
        "",
    ]
    if len(results.runs) > 1:
        lines += _comparison(results.runs[0], results.runs[1])
    for number, run in enumerate(results.runs, start=1):
        lines += [f"## Rodada {number} ({run.date})", "", *render_run(run)]
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    REPORT_PATH.write_text(render(Results.load(RESULTS_PATH)), encoding="utf-8")
    print("Relatório escrito.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
