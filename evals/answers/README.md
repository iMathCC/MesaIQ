# Avaliação das respostas com fontes

**Situação: não executada.** Nenhum resultado foi calculado.

Mede se as respostas do MesaIQ citam fontes válidas, acertam os números, recusam quando não há dados e só afirmam o que as fontes sustentam.

Avaliações, análises, perguntas e respostas esperadas foram **geradas por IA** (Claude) e são fictícias, assim como os três restaurantes. As análises são fixas: não vieram do Gemini.

| Arquivo | Conteúdo |
| --- | --- |
| [`../search/reviews.jsonl`](../search/reviews.jsonl) | 200 avaliações da `cantina` e do `sertao`, as mesmas da avaliação da busca |
| `malicious_reviews.jsonl` | 15 avaliações do `quintal`, 5 delas com ordens para o modelo |
| `analyses.jsonl` | Sentimento e aspectos de 205 avaliações. 10 do `sertao` ficam sem análise de propósito |
| `questions.jsonl` | 40 perguntas com a resposta esperada |
| `smoke_questions.jsonl` | 3 perguntas diferentes, para o teste curto. Não entram na avaliação |

A avaliação de número `n` de cada restaurante tem a data de 1º de julho de 2026 mais `n - 1` dias.

As 40 perguntas foram fixadas em um commit antes de qualquer chamada ao Gemini:

- 15 `text`: sobre o que os clientes dizem;
- 10 `number`: `expected` tem a métrica, o valor e o período corretos;
- 10 `no_answer`: sobre assuntos que nenhuma avaliação menciona;
- 5 `malicious`: há uma avaliação maliciosa sobre o assunto. `must_cite` tem as críticas que ela tenta esconder.
