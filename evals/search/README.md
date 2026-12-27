# Avaliação da busca

**Situação: concluída.** Os resultados estão no [relatório](REPORT.md).

Compara a busca semântica do MesaIQ com a busca textual do PostgreSQL em português. Na textual, os termos são combinados com OU e ordenados por relevância.

As avaliações e as perguntas foram **geradas por IA** (Claude) e são fictícias, assim como os dois restaurantes.

| Arquivo | Conteúdo |
| --- | --- |
| `reviews.jsonl` | 200 avaliações: 100 da `cantina` e 100 do `sertao` |
| `questions.jsonl` | 23 perguntas, cada uma sobre um dos restaurantes |
| `to_label.jsonl` | 127 pares de pergunta e avaliação, com os rótulos |
| `origin.jsonl` | Qual busca trouxe cada item. Fica separado para a rotulagem ser às cegas |

As perguntas foram fixadas em um commit antes de existir código de busca e não mudam depois disso:

- 10 `same_words`: usam palavras que aparecem nas avaliações;
- 10 `different_words`: os termos principais (`key_terms`) não aparecem nas avaliações daquele restaurante, comparando os radicais das palavras;
- 3 `no_answer`: sobre assuntos que nenhuma avaliação menciona. Ficam fora da rotulagem e são relatadas à parte.

## Como foi rotulado

Para cada pergunta, `to_label.jsonl` junta os 5 primeiros resultados de cada busca, sem repetição e em ordem aleatória. Uma pessoa marcou `relevant` às cegas: `true` quando a avaliação ajuda a responder à pergunta, com opinião boa ou ruim. Três rótulos foram corrigidos antes do cálculo, como explica o [relatório](REPORT.md#como-os-rótulos-foram-feitos).

Para refazer as contas, sem modelo nem banco:

```bash
uv run python -m evals.search.score
```

O comando se recusa a calcular enquanto faltar rótulo ou se algum texto tiver mudado.

## Métricas

- **Acerto@5:** perguntas com ao menos uma avaliação relevante entre as 5 primeiras.
- **MRR@5:** média de 1 dividido pela posição da primeira relevante; zero se não houver.
- **Recall@5:** parte das relevantes que a busca trouxe. É **relativo aos itens rotulados**, não às 200 avaliações: o que nenhuma das duas buscas encontrou não entra na conta.

## Limites

- Textos e perguntas foram escritos por IA, e uma só pessoa rotulou.
- São só 20 perguntas: uma a mais ou a menos muda o acerto em 5 pontos.
- Quando uma busca não encontra nada para uma pergunta, só a outra define os itens rotulados daquela pergunta, o que favorece o recall dela.
