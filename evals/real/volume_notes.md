# Por que o relatório ficava lento logo depois de uma carga grande

Leitura da rodada 1 do [resultado](REPORT.md), feita com o MesaIQ 1.2.0. **A causa foi corrigida depois dela.** O efeito da correção ainda não foi medido com avaliações reais: falta a rodada 2.

## O problema era maior do que o relatório

A primeira versão destas notas falava só do relatório, que era o que a medição cobria. Na **revisão**, foi percebido que as estatísticas usam a mesma junção. Consultas afetadas:

| Onde | Consultas | Quem usa |
| --- | --- | --- |
| Relatório | `months`, `criticisms` e `evidence` | A aba "O que resolver primeiro", inclusive a lista de meses, e a API |
| Estatísticas | `review_statistics`, `top_issues` e `coverage` | A aba "Perguntar", a API de respostas e o servidor MCP |

No teste à parte da revisão, com 10 mil avaliações fictícias e sem estatísticas, `review_statistics` levou 1,9 s e `coverage`, 1,8 s. Sem *nested loop*, cerca de 10 ms, com o mesmo resultado. O servidor MCP cancela consultas acima de 10 segundos, então com mais avaliações ele poderia falhar em vez de só demorar.

## Causa

O PostgreSQL escolhe como executar uma consulta a partir de estatísticas sobre as tabelas. Logo depois da carga, elas ainda não existem.

O relatório junta cada avaliação à sua análise. Sem estatísticas, o PostgreSQL supõe que só **1** análise atende ao filtro de provedor, modelo, prompt e situação. São 30 mil. Com essa suposição, ele escolhe comparar as duas listas item a item (*nested loop*), em vez de montar um índice temporário em memória (*hash join*).

Nos [planos com avaliações fictícias](volume_plans.md):

| Contagem por mês, 30 mil avaliações | Momento A | Momento B |
| --- | --- | --- |
| Análises estimadas | 1 | 30.000 |
| Junção escolhida | *Nested loop* | *Hash join* |
| Pares comparados e descartados | 449.985.000 | nenhum |
| Tempo, com o `EXPLAIN ANALYZE` | 73,31 s | 0,07 s |

As outras três consultas do relatório fazem a mesma junção e têm o mesmo problema, com menos avaliações: levam de 10 a 11 segundos cada uma. O `EXPLAIN ANALYZE` deixa a consulta mais lenta, então a soma dos planos é maior do que o tempo do relatório pela API.

O trabalho cresce com o produto das duas listas. Por isso, triplicar as avaliações reais, de 10 mil para 30 mil, multiplicou a mediana por 9.

A busca não tem essa junção e cumpriu o critério nos dois momentos.

## Quando isso acontece no uso normal

Na medição, o autovacuum foi desligado para manter o momento A. No uso normal, ele fica ligado e atualiza as estatísticas sozinho, em geral um ou dois minutos depois de uma carga grande. O problema aparece nesse intervalo, quando muitas **análises** entram de uma vez: ao restaurar uma cópia do banco, por exemplo. Importar avaliações pela API não cria análises, e o Gemini as cria em lotes de até 100.

Esse intervalo não foi medido: vem da configuração padrão do PostgreSQL.

## Candidatas comparadas

Comparação à parte, só do relatório, feita em 30/12/2026, depois da rodada 1 e antes da correção. Usou só avaliações **fictícias**, em 11 meses, com as quatro consultas de um relatório direto no banco, sem a API. Cada valor é a mediana de 3 repetições, menos o "como está" do momento A, feito uma vez. O script foi descartável e não está no repositório.

| Candidata | 10 mil, A | 10 mil, B | 30 mil, A | 30 mil, B |
| --- | --- | --- | --- | --- |
| Como está | 5,32 s | 58 ms | 48,83 s | 138 ms |
| **Não usar *nested loop* no relatório** | **56 ms** | **57 ms** | **145 ms** | **163 ms** |
| Remover o índice `idx_review_analyses_lookup` | 3,13 s | 55 ms | 28,37 s | 139 ms |
| `ANALYZE` só em `review_analyses` depois da carga | 66 ms | — | 183 ms | — |

## Correção feita

`SET LOCAL enable_nestloop = off` antes de cada consulta que junta avaliações e análises. Fica em um só lugar, `execute_with_analyses`, no [repositório das estatísticas](../../src/mesaiq/infrastructure/database/repositories/statistics_repository.py), e o relatório usa a mesma função.

A proposta inicial era colocar o ajuste em `use_snapshot`. Isso deixaria de fora as estatísticas e a lista de meses da tela, que não passa por ali.

- **A favor:** é um comando, sem migration nem dependência, e funciona mesmo sem estatísticas. Vale só até o fim da transação: a busca, a importação e a análise das avaliações não mudam.
- **Contra:** tira uma opção do PostgreSQL. Na comparação acima, com 30 mil avaliações e estatísticas em dia, custou cerca de 25 ms a mais no relatório.

O `ANALYZE` depois da carga também resolve, mas precisa ser lembrado em cada caminho que grava muitas análises. Remover o índice não resolve.

Um [teste](../../tests/integration/test_missing_statistics_postgres.py) confere, em tabelas sem estatísticas, que o plano dessas consultas não compara as listas item a item e que o resultado é o mesmo com e sem o ajuste.

Falta repetir a medição inteira. As duas rodadas ficam publicadas.
