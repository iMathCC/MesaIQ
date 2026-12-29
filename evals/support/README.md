# Avaliação da checagem do sentido

**Situação: prompt escolhido, teste final ainda não coletado.** O `support-v1` foi rodado só no conjunto de ajuste (`dev`). Ainda não se sabe quanto a checagem acerta, e por isso ela vem desligada.

Mede se a [checagem opcional](../../docs/ARCHITECTURE.md#27-respostas-com-fontes) percebe quando uma afirmação distorce a avaliação que cita, e quantas afirmações corretas ela retira por engano.

## Critério de aprovação

Escrito antes de qualquer chamada ao Gemini. No conjunto `test`, contra o rótulo esperado, a checagem precisa:

- detectar **pelo menos 80%** das distorções (32 de 40);
- barrar por engano **no máximo 5%** das afirmações fiéis (2 de 40).

O resultado só nos itens em que a pessoa concorda com o rótulo esperado é uma medida secundária e não decide a aprovação. **Se o critério não for cumprido, o resultado é publicado mesmo assim, e a opção continua desligada.** Depois de coletar o `test`, o prompt não é ajustado com base nele.

## Regras da medição

Também escritas antes da primeira chamada.

**Validade do teste.** Os rótulos da pessoa são feitos e commitados antes da coleta de `test`. Se os contrários ao esperado e as dúvidas somarem mais de 8 dos 80 itens, a coleta não acontece: os itens com problema são corrigidos ou trocados e rotulados de novo. Um rótulo só vale para o texto que estava na tela. A coleta confere tudo isso antes de começar.

**Qualidade e disponibilidade são separadas:**

- Uma queda sem resposta do modelo (HTTP 5xx, tempo esgotado ou falha de rede) pode ser reenviada até 3 vezes, em execuções separadas por pelo menos um minuto. Todas as tentativas ficam no arquivo.
- Uma resposta em formato errado, ou com vereditos faltando, sobrando ou repetidos, não é reenviada. Conta como no uso real: nada foi detectado nem retirado.
- Enquanto um grupo estiver sem resposta, o critério não é calculado.
- Tentativas, quedas e tempo são publicados à parte. **No uso real não há nova tentativa: uma queda deixa a resposta sem conferência**, com o aviso na tela.

**Ajuste do prompt.** Só com `dev`, em no máximo duas revisões. Uma revisão muda uma regra geral e não copia textos nem situações dos itens. Os arquivos das versões descartadas continuam no repositório.

**Mudança da regra de revisão, em 29/12/2026.** A regra original só previa revisar o prompt se ele não cumprisse o critério em `dev`. O `support-v1` cumpriu, no limite, mas não detectou nenhuma intensificação nem o caso que motivou a checagem. A mudança foi feita **depois de ver o resultado de `dev` e antes de qualquer coleta de `test`**. O que segue foi escrito antes das novas chamadas:

- `dev` ganhou 10 pares, 6 de intensificação e 4 de sujeito trocado, com paráfrases fiéis do mesmo grau. As versões são comparadas nos mesmos 30 pares.
- O `support-v2` faz o modelo comparar o assunto e o grau da fonte e da afirmação antes de julgar.
- O `support-v3` só existe se o `support-v2` detectar menos de 85% das distorções ou barrar mais de 1 das 30 fiéis. Ele muda só o nível de raciocínio do modelo.
- **Escolha:** entre as versões que barram no máximo 1 das 30 fiéis, a que detecta mais distorções. No empate, a de menor tempo médio por resposta. Se nenhuma barrar tão pouco, nenhuma é escolhida. Não haverá `support-v4`.
- São até 50 chamadas novas, somando as versões e os reenvios.

## Ajuste em `dev`

**Este não é o resultado da checagem.** São só 20 pares, separados para ajustar o prompt, e o caso `a056` já era conhecido quando ele foi escrito. O resultado será o do conjunto `test`.

Rodado em 29/12/2026, com o `gemini-3.5-flash-lite`:

| Medida | `support-v1` |
| --- | --- |
| Distorções detectadas | 80.0% (16/20) |
| Distorções detectadas, só as difíceis | 50.0% (3/6) |
| Afirmações fiéis barradas por engano | 0.0% (0/20) |
| Sujeito trocado | 66.7% (2/3) |
| Generalização | 100.0% (3/3) |
| Intensificação | 0.0% (0/3) |
| Sentido invertido | 100.0% (3/3) |
| Informação acrescentada | 100.0% (3/3) |
| Ressalva omitida | 100.0% (2/2) |
| Comparação sem base | 100.0% (3/3) |
| Tentativas e quedas | 12 e 2 (HTTP 503) |
| Tokens por resposta | média de 1.096 |
| Tempo por resposta | média de 1,2 s, máximo de 1,6 s |

**Escolha: `support-v1`.** Ele cumpriu o critério em `dev`, e a regra só previa revisar o prompt se não cumprisse. Não houve `support-v2` nem `support-v3`. O prompt está congelado: um teste falha se ele ou os itens de `dev` mudarem sem uma nova coleta.

O resultado ficou exatamente no limite. Não foram detectadas as três intensificações (`d013`, `d028` e `d031`) nem o caso que motivou a checagem, em que a afirmação culpa o garçom (`d022`).

## Dados

São 70 pares fictícios, escritos por IA (Claude). Cada par usa uma avaliação que já existia no projeto e tem uma afirmação fiel e uma distorcida. Os sete tipos de desvio aparecem nos dois conjuntos, com paráfrases fiéis de palavras bem diferentes e distorções de uma palavra só.

| Arquivo | Conteúdo |
| --- | --- |
| `dev_items.jsonl`, `dev_expected.jsonl` | 30 pares para ajustar o prompt, entre eles o caso real que motivou a checagem (`a056`) |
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

   Depois do último item, veja a concordância e faça o commit de `test_labels.jsonl`. Este comando se recusa a rodar se faltar algum rótulo:

   ```bash
   uv run python -m evals.support.agreement
   ```

2. **Coleta.** Usa o Gemini real e nenhum banco. Cada chamada tem 4 afirmações, ou as de uma resposta em `answers`:

   ```bash
   uv run python -m evals.support.collect --set dev --max-calls 10
   uv run python -m evals.support.collect --set test --max-calls 20
   uv run python -m evals.support.collect --set answers --max-calls 29
   ```

   O limite vale para o arquivo inteiro, contando execuções anteriores. A coleta para se a cota acabar ou depois de 3 falhas seguidas; para continuar, repita o comando. Quedas, interrupções e novos envios consomem o limite, então pode ser preciso aumentá-lo. Mudar o prompt exige uma nova versão, que tem seus próprios arquivos.

3. **Resultado.** Não chama o Gemini. Sem `--dev`, se recusa a calcular se faltar uma chamada ou um rótulo:

   ```bash
   uv run python -m evals.support.score --dev
   uv run python -m evals.support.score
   ```

## Medidas

- **Distorções detectadas** e **afirmações fiéis barradas por engano**, em todas, só nas difíceis e só nas que a checagem julgou.
- **Por tipo de desvio:** quantas foram detectadas, e em quantas o tipo também estava certo.
- **Concordância:** quantas vezes o rótulo da pessoa é igual ao esperado. Os contrários e as dúvidas aparecem à parte.
- **Disponibilidade e custo:** tentativas, quedas, recusas, tokens e tempo.

## Limites

- São 40 pares de teste. Com 5 ou 6 por tipo, o resultado de cada tipo é só um indício.
- A mesma IA escreveu os pares e o prompt, então os textos podem ser mais fáceis do que os erros reais do modelo. As 64 afirmações reais ajudam, mas quase não têm distorções.
- As duas afirmações de um par aparecem no rotulador, separadas por pelo menos 9 outras. A segunda pode ser influenciada pela primeira.
- Cada afirmação dos pares cita uma só avaliação, e nenhuma cita métricas. Afirmações com várias fontes ou com métricas só aparecem nas 64.
- Aqui a chamada tem os 30 segundos inteiros. No uso real, ela só tem o que sobra das duas anteriores e pode falhar mais por tempo.
- Não há pares com ataques. O teste com texto malicioso só prova que ele vai como dado, não que o modelo resiste.
