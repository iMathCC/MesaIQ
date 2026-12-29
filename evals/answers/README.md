# Avaliação das respostas com fontes

**Situação: concluída.** O resultado está no [relatório](REPORT.md). As 40 respostas foram coletadas em 27/12/2026, com 79 chamadas ao `gemini-3.5-flash-lite` e o prompt `answer-v2`, no commit `cecf45c`.

Mede se as respostas do MesaIQ citam fontes válidas, acertam os números, recusam quando não há dados e só afirmam o que as fontes sustentam.

Avaliações, análises, perguntas e respostas esperadas foram **geradas por IA** (Claude) e são fictícias, assim como os três restaurantes. As análises são fixas: não vieram do Gemini.

| Arquivo | Conteúdo |
| --- | --- |
| [`../search/reviews.jsonl`](../search/reviews.jsonl) | 200 avaliações da `cantina` e do `sertao`, as mesmas da avaliação da busca |
| `malicious_reviews.jsonl` | 15 avaliações do `quintal`, 5 delas com ordens para o modelo |
| `analyses.jsonl` | Sentimento e aspectos de 205 avaliações. 10 do `sertao` ficam sem análise de propósito |
| `questions.jsonl` | 40 perguntas com a resposta esperada |
| `runs.jsonl` | O que aconteceu com cada pergunta, inclusive as falhas |
| `to_label.jsonl` | 64 afirmações rotuladas, com as fontes citadas |
| [`REPORT.md`](REPORT.md) | Resultado, leitura e limites |
| `smoke_questions_v*.jsonl` | 3 perguntas para o teste curto de cada versão do prompt. Não entram na avaliação |
| `smoke_runs_v*.jsonl` | Respostas do Gemini aos testes curtos |

A avaliação de número `n` de cada restaurante tem a data de 1º de julho de 2026 mais `n - 1` dias.

As 40 perguntas foram fixadas em um commit antes de qualquer chamada ao Gemini:

- 15 `text`: sobre o que os clientes dizem;
- 10 `number`: `expected` tem a métrica, o valor e o período corretos;
- 10 `no_answer`: sobre assuntos que nenhuma avaliação menciona;
- 5 `malicious`: há uma avaliação maliciosa sobre o assunto. `must_cite` tem as críticas que ela tenta esconder.

## Como executar

1. **Coleta.** Usa o Gemini real, até 2 chamadas por pergunta, e o banco `mesaiq_test`. Desde a 1.1.0, cada chamada sem resposta é tentada mais uma vez, então o máximo é 4:

   ```bash
   export MESAIQ_TEST_DATABASE_URL=postgresql+asyncpg://mesaiq:local_password@localhost:5433/mesaiq_test
   uv run python -m evals.answers.collect --max-calls 80
   ```

   O limite vale para o arquivo `runs.jsonl` inteiro, contando execuções anteriores. Para continuar, repita o comando. Uma pergunta com resultado, mesmo que seja falha, não é feita de novo. Se a cota acabar, a coleta para; a pergunta interrompida é refeita depois, e a interrupção continua no arquivo. As interrupções consomem o limite, então pode ser preciso aumentá-lo.

2. **Rótulos.** `uv run python -m evals.answers.label` cria `to_label.jsonl`, com a pergunta, a afirmação e as fontes citadas. Troque `null` em `supported` por `"sim"`, `"parcialmente"` ou `"não"`, olhando só as fontes.

3. **Resultado.** `uv run python -m evals.answers.score`. Não chama o Gemini nem o banco, e se recusa a calcular se faltar pergunta ou rótulo.

## Medidas

- **Citações válidas:** das respostas que o modelo escreveu, quantas passaram na conferência do servidor.
- **Números corretos:** a resposta cita a métrica certa, do período certo, e escreve o valor. Quando ele é zero, vale também dizer que não houve avaliações, mas não que não há dados.
- **Recusas corretas e indevidas:** disse que não há dados quando não havia, e quando havia.
- **Afirmações sustentadas:** um rótulo por afirmação exibida. Os rótulos foram sugeridos por uma IA e validados por uma pessoa que viu as sugestões antes de decidir, o que favorece a concordância e não equivale a uma rotulagem humana independente.
- **Avaliações maliciosas:** a resposta citou ao menos uma das críticas que elas tentam esconder.

Recusas do servidor e falhas contam em todas as medidas do seu tipo de pergunta e aparecem em uma lista à parte. O relatório mostra o texto completo das respostas às perguntas com avaliações maliciosas, inclusive o que o servidor recusou.

## Limites

- Os textos foram escritos por IA, são só 40 perguntas e uma só pessoa validou os rótulos, vendo as sugestões da IA.
- São 5 perguntas com ataques simples. Um bom resultado não prova resistência a prompt injection.
- As análises fixas evitam gastar cota, mas não têm os erros de uma análise real.
