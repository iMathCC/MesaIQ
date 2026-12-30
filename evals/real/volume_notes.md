# Por que o relatório fica lento logo depois de uma carga grande

Leitura do [resultado](REPORT.md). **Nada foi corrigido ainda:** a medição é do sistema como ele está na 1.2.0, e a correção abaixo é só uma proposta.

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

Comparação à parte, feita em 30/12/2026, depois da medição e sem mudar o código do MesaIQ. Usou só avaliações **fictícias**, em 11 meses, com as quatro consultas de um relatório direto no banco, sem a API. Cada valor é a mediana de 3 repetições, menos o "como está" do momento A, feito uma vez. O script foi descartável e não está no repositório.

| Candidata | 10 mil, A | 10 mil, B | 30 mil, A | 30 mil, B |
| --- | --- | --- | --- | --- |
| Como está | 5,32 s | 58 ms | 48,83 s | 138 ms |
| **Não usar *nested loop* no relatório** | **56 ms** | **57 ms** | **145 ms** | **163 ms** |
| Remover o índice `idx_review_analyses_lookup` | 3,13 s | 55 ms | 28,37 s | 139 ms |
| `ANALYZE` só em `review_analyses` depois da carga | 66 ms | — | 183 ms | — |

## Correção proposta

Desligar o *nested loop* só na transação do relatório, com `SET LOCAL enable_nestloop = off` em `use_snapshot`, no [repositório do relatório](../../src/mesaiq/infrastructure/database/repositories/priority_repository.py).

- **A favor:** é um comando, sem migration nem dependência, vale só para o relatório e funciona mesmo sem estatísticas.
- **Contra:** tira uma opção do PostgreSQL. Com 30 mil avaliações e estatísticas em dia, custou cerca de 25 ms a mais.

O `ANALYZE` depois da carga também resolve, mas precisa ser lembrado em cada caminho que grava muitas análises. Remover o índice não resolve.

Se a correção for feita, a medição inteira precisa ser repetida, e as duas rodadas ficam publicadas.
