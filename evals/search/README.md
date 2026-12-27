# Dados da avaliação da busca

**Situação: aguardando rótulos.** Nenhum resultado foi calculado.

As avaliações e as perguntas foram **geradas por IA** (Claude) e são fictícias, assim como os dois restaurantes.

| Arquivo | Conteúdo |
| --- | --- |
| `reviews.jsonl` | 200 avaliações: 100 da `cantina` e 100 do `sertao` |
| `questions.jsonl` | 23 perguntas, cada uma sobre um dos restaurantes |

As perguntas foram fixadas em um commit antes de existir código de busca e não mudam depois disso:

- 10 `same_words`: usam palavras que aparecem nas avaliações;
- 10 `different_words`: os termos principais (`key_terms`) não aparecem nas avaliações daquele restaurante, comparando os radicais das palavras;
- 3 `no_answer`: sobre assuntos que nenhuma avaliação menciona.
