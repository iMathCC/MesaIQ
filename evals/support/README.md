# Avaliação da checagem do sentido

**Situação: preparada, sem nenhuma medição.** O Gemini ainda não foi chamado com o prompt `support-v1`. Não se sabe quanto a checagem acerta, e por isso ela vem desligada.

Mede se a [checagem opcional](../../docs/ARCHITECTURE.md#27-respostas-com-fontes) percebe quando uma afirmação distorce a avaliação que cita, e quantas afirmações corretas ela retira por engano.

## Critério de aprovação

Escrito antes de qualquer chamada ao Gemini. No conjunto `test`, contra o rótulo esperado, a checagem precisa:

- detectar **pelo menos 80%** das distorções (32 de 40);
- barrar por engano **no máximo 5%** das afirmações fiéis (2 de 40).

Um grupo em que a checagem falhou conta como no uso real: nada foi detectado nem retirado. **Se o critério não for cumprido, o resultado é publicado mesmo assim, e a opção continua desligada.** Depois de coletar o `test`, o prompt não é ajustado com base nele.

## Dados

São 60 pares fictícios, escritos por IA (Claude). Cada par usa uma avaliação que já existia no projeto e tem uma afirmação fiel e uma distorcida. Os sete tipos de desvio aparecem nos dois conjuntos, com paráfrases fiéis de palavras bem diferentes e distorções de uma palavra só.

| Arquivo | Conteúdo |
| --- | --- |
| `dev_items.jsonl`, `dev_expected.jsonl` | 20 pares para ajustar o prompt, entre eles o caso real que motivou a checagem (`a056`) |
| `test_items.jsonl` | 80 afirmações para o teste final, embaralhadas em uma ordem fixa |
| `test_expected.jsonl` | Rótulos esperados do teste. **Quem vai rotular não deve abrir antes de terminar** |
| `test_labels.jsonl` | Rótulos da pessoa, criado pelo rotulador |
| `*_runs_support-v1.jsonl` | O que aconteceu em cada chamada, inclusive as falhas, criado pela coleta |

Nenhuma avaliação aparece nos dois conjuntos. Nenhum item de `test` está no prompt, e um teste confere isso.

À parte, as [64 afirmações já rotuladas](../answers/README.md) da avaliação das respostas são checadas nas respostas em que apareceram. São 61 sustentadas e 3 em parte. Elas não entram no critério.

## Como executar

1. **Rótulos.** Mostra a avaliação e a afirmação, sem o rótulo esperado, o tipo de desvio ou o par. Aceita `s`, `n` ou `?` (dúvida), salva a cada resposta e continua de onde parou:

   ```bash
   uv run python -m evals.support.label
   ```

2. **Coleta.** Usa o Gemini real e nenhum banco. Cada chamada tem 4 afirmações, ou as de uma resposta em `answers`:

   ```bash
   uv run python -m evals.support.collect --set dev --max-calls 10
   uv run python -m evals.support.collect --set test --max-calls 20
   uv run python -m evals.support.collect --set answers --max-calls 29
   ```

   O limite vale para o arquivo inteiro, contando execuções anteriores. Um grupo com resultado, mesmo que seja falha, não é enviado de novo. A coleta para se a cota acabar ou depois de 3 falhas seguidas; para continuar, repita o comando. As interrupções consomem o limite. Mudar o prompt exige uma nova versão, que tem seus próprios arquivos.

3. **Resultado.** Não chama o Gemini. Sem `--dev`, se recusa a calcular se faltar uma chamada ou um rótulo:

   ```bash
   uv run python -m evals.support.score --dev
   uv run python -m evals.support.score
   ```

## Medidas

- **Distorções detectadas** e **afirmações fiéis barradas por engano**, em todas, só nas difíceis e só nas que a checagem julgou.
- **Por tipo de desvio:** quantas foram detectadas, e em quantas o tipo também estava certo.
- **Concordância:** quantas vezes o rótulo da pessoa é igual ao esperado. As dúvidas contam como diferentes e aparecem à parte.
- **Custo:** chamadas, falhas, tokens e tempo.

## Limites

- São 40 pares de teste. Com 5 ou 6 por tipo, o resultado de cada tipo é só um indício.
- A mesma IA escreveu os pares e o prompt, então os textos podem ser mais fáceis do que os erros reais do modelo. As 64 afirmações reais ajudam, mas quase não têm distorções.
- Cada afirmação dos pares cita uma só avaliação, e nenhuma cita métricas. Afirmações com várias fontes ou com métricas só aparecem nas 64.
- Aqui a chamada tem os 30 segundos inteiros. No uso real, ela só tem o que sobra das duas anteriores e pode falhar mais por tempo.
- Não há pares com ataques. O teste com texto malicioso só prova que ele vai como dado, não que o modelo resiste.
