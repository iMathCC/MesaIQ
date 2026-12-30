# Resultado: tempo com avaliações reais

O método e os critérios foram escritos antes, no [README](README.md). As críticas são **inventadas**, então nada pode ser concluído do conteúdo do relatório. Aqui só há tempos e contagens: nenhum texto real é publicado.

A causa do que ficou lento e a correção estão nas [notas](volume_notes.md).

## Comparação das duas rodadas

Entre elas, o MesaIQ recebeu a [correção](volume_notes.md) da junção entre avaliações e análises. **O computador também estava em condições diferentes**: a carga do sistema antes de começar era de 4,92 na rodada 1 e de 0,43 na rodada 2.

### Critérios, com 10.000 avaliações

**Rodada 1:**

| O que | Momento | p95 | Erros | Critério |
| --- | --- | --- | --- | --- |
| Busca | A, logo depois da carga | 124 ms | 0 | **cumprido** |
| Relatório | A, logo depois da carga | 3,64 s | 0 | **não cumprido** |
| Busca | B, com estatísticas | 62 ms | 0 | **cumprido** |
| Relatório | B, com estatísticas | 55 ms | 0 | **cumprido** |

**Rodada 2:**

| O que | Momento | p95 | Erros | Critério |
| --- | --- | --- | --- | --- |
| Busca | A, logo depois da carga | 108 ms | 0 | **cumprido** |
| Relatório | A, logo depois da carga | 72 ms | 0 | **cumprido** |
| Busca | B, com estatísticas | 61 ms | 0 | **cumprido** |
| Relatório | B, com estatísticas | 62 ms | 0 | **cumprido** |

### Tempos lado a lado

Cada célula tem mediana / p95 / máximo. A é logo depois da carga; B, com estatísticas.

| O que | Avaliações | Momento | Rodada 1 | Rodada 2 | Mais lento na rodada 2 |
| --- | --- | --- | --- | --- | --- |
| Busca | 1.000 | A | 28 ms / 44 ms / 68 ms | 28 ms / 34 ms / 63 ms | — |
| Busca | 1.000 | B | 25 ms / 42 ms / 48 ms | 24 ms / 27 ms / 35 ms | — |
| Busca | 5.000 | A | 56 ms / 63 ms / 121 ms | 56 ms / 64 ms / 100 ms | p95 |
| Busca | 5.000 | B | 40 ms / 71 ms / 104 ms | 35 ms / 38 ms / 52 ms | — |
| Busca | 10.000 | A | 98 ms / 124 ms / 152 ms | 93 ms / 108 ms / 156 ms | máximo |
| Busca | 10.000 | B | 52 ms / 62 ms / 96 ms | 53 ms / 61 ms / 91 ms | mediana |
| Busca | 30.000 | A | 232 ms / 247 ms / 260 ms | 223 ms / 232 ms / 373 ms | máximo |
| Busca | 30.000 | B | 228 ms / 318 ms / 358 ms | 148 ms / 166 ms / 191 ms | — |
| Relatório | 1.000 | A | 58 ms / 66 ms / 125 ms | 26 ms / 27 ms / 88 ms | — |
| Relatório | 1.000 | B | 21 ms / 25 ms / 84 ms | 24 ms / 26 ms / 87 ms | mediana, p95, máximo |
| Relatório | 5.000 | A | 861 ms / 931 ms / 949 ms | 44 ms / 47 ms / 106 ms | — |
| Relatório | 5.000 | B | 31 ms / 38 ms / 99 ms | 41 ms / 46 ms / 104 ms | mediana, p95, máximo |
| Relatório | 10.000 | A | 3,36 s / 3,64 s / 3,66 s | 67 ms / 72 ms / 129 ms | — |
| Relatório | 10.000 | B | 42 ms / 55 ms / 115 ms | 60 ms / 62 ms / 122 ms | mediana, p95, máximo |
| Relatório | 30.000 | A | 30,80 s / 33,32 s / 33,76 s (77 de 100, parado) | 152 ms / 157 ms / 210 ms | — |
| Relatório | 30.000 | B | 91 ms / 124 ms / 206 ms | 138 ms / 143 ms / 196 ms | mediana, p95 |

### Condições

| Condição | Rodada 1 | Rodada 2 |
| --- | --- | --- |
| Commit | `f0d28333a6a6` | `845a8317ef57` |
| Carga do sistema antes | 4,92 | 0,43 |
| Memória livre antes | 4,8 GiB | 7,9 GiB |
| Tempo total | 154,9 min | 98,8 min |
| Importação, por tamanho | 480 ms / 1,84 s / 3,61 s / 10,75 s | 520 ms / 1,89 s / 3,58 s / 10,84 s |
| Vetores, por tamanho | 2,3 min / 10,0 min / 21,7 min / 63,1 min | 2,5 min / 9,7 min / 19,6 min / 62,5 min |

### Como ler a diferença

- **Relatório no momento A:** com muitas avaliações, a queda de segundos para milissegundos vem da correção. Os planos da [rodada 1](volume_plans.md) comparavam as listas item a item; os da [rodada 2](volume_plans_2.md), não. O quanto o computador mais livre também ajudou não dá para separar.
- **Relatório no momento B:** a mediana e o p95 pioraram em todos os tamanhos, mesmo com o computador mais livre. Um custo assim era esperado da correção, mas uma rodada de cada não basta para dizer quanto é dela.
- **Buscas, importação e vetores:** a correção não mexe neles. A diferença, para melhor ou para pior, não pode ser atribuída a ela: pode vir do computador ou da variação normal.

## Rodada 1 (29/12/2026)

### Critérios: p95 de até 1 segundo com 10.000 avaliações

| O que | Momento | p95 | Erros | Critério |
| --- | --- | --- | --- | --- |
| Busca | A, logo depois da carga | 124 ms | 0 | **cumprido** |
| Relatório | A, logo depois da carga | 3,64 s | 0 | **não cumprido** |
| Busca | B, com estatísticas | 62 ms | 0 | **cumprido** |
| Relatório | B, com estatísticas | 55 ms | 0 | **cumprido** |

### Buscas

| Avaliações | Momento | Mediana | p95 | Máximo | Feitos | Erros |
| --- | --- | --- | --- | --- | --- | --- |
| 1.000 | A | 28 ms | 44 ms | 68 ms | 100 de 100 | 0 |
| 1.000 | B | 25 ms | 42 ms | 48 ms | 100 de 100 | 0 |
| 5.000 | A | 56 ms | 63 ms | 121 ms | 100 de 100 | 0 |
| 5.000 | B | 40 ms | 71 ms | 104 ms | 100 de 100 | 0 |
| 10.000 | A | 98 ms | 124 ms | 152 ms | 100 de 100 | 0 |
| 10.000 | B | 52 ms | 62 ms | 96 ms | 100 de 100 | 0 |
| 30.000 | A | 232 ms | 247 ms | 260 ms | 100 de 100 | 0 |
| 30.000 | B | 228 ms | 318 ms | 358 ms | 100 de 100 | 0 |

### Relatórios

| Avaliações | Momento | Mediana | p95 | Máximo | Feitos | Erros |
| --- | --- | --- | --- | --- | --- | --- |
| 1.000 | A | 58 ms | 66 ms | 125 ms | 100 de 100 | 0 |
| 1.000 | B | 21 ms | 25 ms | 84 ms | 100 de 100 | 0 |
| 5.000 | A | 861 ms | 931 ms | 949 ms | 100 de 100 | 0 |
| 5.000 | B | 31 ms | 38 ms | 99 ms | 100 de 100 | 0 |
| 10.000 | A | 3,36 s | 3,64 s | 3,66 s | 100 de 100 | 0 |
| 10.000 | B | 42 ms | 55 ms | 115 ms | 100 de 100 | 0 |
| 30.000 | A | 30,80 s | 33,32 s | 33,76 s | 77 de 100, parado | 0 |
| 30.000 | B | 91 ms | 124 ms | 206 ms | 100 de 100 | 0 |

### Primeira busca e memória

A primeira busca carrega o modelo e fica fora das 100. O pico de memória é o do processo da API durante as buscas e os relatórios.

| Avaliações | Primeira busca | Pico de memória | Meses | Com crítica inventada |
| --- | --- | --- | --- | --- |
| 1.000 | 2,57 s | 976 MiB | 92 | 400 |
| 5.000 | 2,60 s | 976 MiB | 101 | 2.000 |
| 10.000 | 2,75 s | 976 MiB | 101 | 4.000 |
| 30.000 | 2,85 s | 976 MiB | 102 | 12.000 |

### Importação e vetores

| Avaliações | Etapa | Tempo | Chamadas | Pico de memória | Por segundo |
| --- | --- | --- | --- | --- | --- |
| 1.000 | Importação | 480 ms | 1 | 113 MiB | 2.083 |
| 1.000 | Vetores | 2,3 min | 2 | 1.092 MiB | 7,3 |
| 5.000 | Importação | 1,84 s | 1 | 133 MiB | 2.717 |
| 5.000 | Vetores | 10,0 min | 10 | 1.094 MiB | 8,3 |
| 10.000 | Importação | 3,61 s | 1 | 162 MiB | 2.770 |
| 10.000 | Vetores | 21,7 min | 20 | 1.064 MiB | 7,7 |
| 30.000 | Importação | 10,75 s | 1 | 277 MiB | 2.791 |
| 30.000 | Vetores | 63,1 min | 60 | 1.097 MiB | 7,9 |

### Ponto do ROADMAP: relatório logo depois de uma carga grande

São 30.000 avaliações **fictícias** em 11 meses.

| Momento | Relatórios | Mediana | Máximo | Erros |
| --- | --- | --- | --- | --- |
| A, logo depois da carga | 5 de 5 | 50,65 s | 51,54 s | 0 |
| B, com estatísticas | 5 de 5 | 152 ms | 190 ms | 0 |

Tempo de cada consulta de um relatório, pelo `EXPLAIN ANALYZE`:

| Consulta | A, logo depois da carga | B, com estatísticas |
| --- | --- | --- |
| Contagem por mês | 73,31 s | 69 ms |
| Críticas do mês | 10,64 s | 26 ms |
| Críticas do mês anterior | 11,28 s | 26 ms |
| Avaliações do mês | 10,45 s | 46 ms |

### Como cada momento foi confirmado

| Avaliações | Momento | Leitura | Tabelas sem autovacuum | Vezes que o ANALYZE rodou | Colunas com estatísticas | Avaliações estimadas |
| --- | --- | --- | --- | --- | --- | --- |
| 1.000 | A | antes | 7 de 7 | 0 | 0 | nunca contou |
| 1.000 | A | depois | 7 de 7 | 0 | 0 | nunca contou |
| 1.000 | B | antes | 7 de 7 | 7 | 46 | 1.000 |
| 1.000 | B | depois | 7 de 7 | 7 | 46 | 1.000 |
| 5.000 | A | antes | 7 de 7 | 0 | 0 | nunca contou |
| 5.000 | A | depois | 7 de 7 | 0 | 0 | nunca contou |
| 5.000 | B | antes | 7 de 7 | 7 | 46 | 5.000 |
| 5.000 | B | depois | 7 de 7 | 7 | 46 | 5.000 |
| 10.000 | A | antes | 7 de 7 | 0 | 0 | nunca contou |
| 10.000 | A | depois | 7 de 7 | 0 | 0 | nunca contou |
| 10.000 | B | antes | 7 de 7 | 7 | 46 | 10.000 |
| 10.000 | B | depois | 7 de 7 | 7 | 46 | 10.000 |
| 30.000 | A | antes | 7 de 7 | 0 | 0 | nunca contou |
| 30.000 | A | depois | 7 de 7 | 0 | 0 | nunca contou |
| 30.000 | B | antes | 7 de 7 | 7 | 46 | 30.000 |
| 30.000 | B | depois | 7 de 7 | 7 | 46 | 30.000 |
| 30.000 fictícias | A | antes | 7 de 7 | 0 | 0 | nunca contou |
| 30.000 fictícias | A | depois | 7 de 7 | 0 | 0 | nunca contou |
| 30.000 fictícias | B | antes | 7 de 7 | 7 | 41 | 30.000 |
| 30.000 fictícias | B | depois | 7 de 7 | 7 | 41 | 30.000 |

### Computador e versões

| O que | Valor |
| --- | --- |
| Processador | Intel(R) Celeron(R) 6305 @ 1.80GHz, 2 núcleos |
| Memória | 11,4 GiB, 4,8 livres |
| Carga do sistema antes | 4,92 |
| Sistema | Linux Mint 22.3, Linux 7.0.0-56-generic |
| PostgreSQL | 16.15 (Debian 16.15-1.pgdg12+2), pgvector 0.8.7 |
| `shared_buffers` | 128MB |
| Python | 3.12.3 |
| fastembed | 0.10.0, onnxruntime 1.32.0 |
| MesaIQ | 1.2.0, commit `f0d28333a6a6` |
| Limite de envio | 32 MiB só na medição; o padrão é 10 MiB |

## Rodada 2 (30/12/2026)

### Critérios: p95 de até 1 segundo com 10.000 avaliações

| O que | Momento | p95 | Erros | Critério |
| --- | --- | --- | --- | --- |
| Busca | A, logo depois da carga | 108 ms | 0 | **cumprido** |
| Relatório | A, logo depois da carga | 72 ms | 0 | **cumprido** |
| Busca | B, com estatísticas | 61 ms | 0 | **cumprido** |
| Relatório | B, com estatísticas | 62 ms | 0 | **cumprido** |

### Buscas

| Avaliações | Momento | Mediana | p95 | Máximo | Feitos | Erros |
| --- | --- | --- | --- | --- | --- | --- |
| 1.000 | A | 28 ms | 34 ms | 63 ms | 100 de 100 | 0 |
| 1.000 | B | 24 ms | 27 ms | 35 ms | 100 de 100 | 0 |
| 5.000 | A | 56 ms | 64 ms | 100 ms | 100 de 100 | 0 |
| 5.000 | B | 35 ms | 38 ms | 52 ms | 100 de 100 | 0 |
| 10.000 | A | 93 ms | 108 ms | 156 ms | 100 de 100 | 0 |
| 10.000 | B | 53 ms | 61 ms | 91 ms | 100 de 100 | 0 |
| 30.000 | A | 223 ms | 232 ms | 373 ms | 100 de 100 | 0 |
| 30.000 | B | 148 ms | 166 ms | 191 ms | 100 de 100 | 0 |

### Relatórios

| Avaliações | Momento | Mediana | p95 | Máximo | Feitos | Erros |
| --- | --- | --- | --- | --- | --- | --- |
| 1.000 | A | 26 ms | 27 ms | 88 ms | 100 de 100 | 0 |
| 1.000 | B | 24 ms | 26 ms | 87 ms | 100 de 100 | 0 |
| 5.000 | A | 44 ms | 47 ms | 106 ms | 100 de 100 | 0 |
| 5.000 | B | 41 ms | 46 ms | 104 ms | 100 de 100 | 0 |
| 10.000 | A | 67 ms | 72 ms | 129 ms | 100 de 100 | 0 |
| 10.000 | B | 60 ms | 62 ms | 122 ms | 100 de 100 | 0 |
| 30.000 | A | 152 ms | 157 ms | 210 ms | 100 de 100 | 0 |
| 30.000 | B | 138 ms | 143 ms | 196 ms | 100 de 100 | 0 |

### Primeira busca e memória

A primeira busca carrega o modelo e fica fora das 100. O pico de memória é o do processo da API durante as buscas e os relatórios.

| Avaliações | Primeira busca | Pico de memória | Meses | Com crítica inventada |
| --- | --- | --- | --- | --- |
| 1.000 | 2,55 s | 976 MiB | 92 | 400 |
| 5.000 | 2,61 s | 976 MiB | 101 | 2.000 |
| 10.000 | 2,62 s | 976 MiB | 101 | 4.000 |
| 30.000 | 2,74 s | 976 MiB | 102 | 12.000 |

### Importação e vetores

| Avaliações | Etapa | Tempo | Chamadas | Pico de memória | Por segundo |
| --- | --- | --- | --- | --- | --- |
| 1.000 | Importação | 520 ms | 1 | 112 MiB | 1.923 |
| 1.000 | Vetores | 2,5 min | 2 | 1.041 MiB | 6,8 |
| 5.000 | Importação | 1,89 s | 1 | 134 MiB | 2.646 |
| 5.000 | Vetores | 9,7 min | 10 | 1.105 MiB | 8,6 |
| 10.000 | Importação | 3,58 s | 1 | 161 MiB | 2.793 |
| 10.000 | Vetores | 19,6 min | 20 | 1.104 MiB | 8,5 |
| 30.000 | Importação | 10,84 s | 1 | 276 MiB | 2.768 |
| 30.000 | Vetores | 62,5 min | 60 | 1.087 MiB | 8,0 |

### Ponto do ROADMAP: relatório logo depois de uma carga grande

São 30.000 avaliações **fictícias** em 11 meses.

| Momento | Relatórios | Mediana | Máximo | Erros |
| --- | --- | --- | --- | --- |
| A, logo depois da carga | 5 de 5 | 169 ms | 205 ms | 0 |
| B, com estatísticas | 5 de 5 | 181 ms | 229 ms | 0 |

Tempo de cada consulta de um relatório, pelo `EXPLAIN ANALYZE`:

| Consulta | A, logo depois da carga | B, com estatísticas |
| --- | --- | --- |
| Contagem por mês | 66 ms | 67 ms |
| Críticas do mês | 31 ms | 26 ms |
| Críticas do mês anterior | 31 ms | 26 ms |
| Avaliações do mês | 52 ms | 76 ms |

Consultas de estatísticas, usadas nas respostas e no servidor MCP, e a última página da lista de avaliações, chamadas direto no repositório, sem a API:

| Consulta | Momento | Mediana | Máximo | Feitas |
| --- | --- | --- | --- | --- |
| Métricas (review_statistics) | A, logo depois da carga | 53 ms | 55 ms | 5 |
| Críticas (top_issues) | A, logo depois da carga | 104 ms | 104 ms | 5 |
| Cobertura (coverage) | A, logo depois da carga | 40 ms | 40 ms | 5 |
| Última página (list_with_analysis) | A, logo depois da carga | 126 ms | 128 ms | 5 |
| Métricas (review_statistics) | B, com estatísticas | 53 ms | 53 ms | 5 |
| Críticas (top_issues) | B, com estatísticas | 106 ms | 110 ms | 5 |
| Cobertura (coverage) | B, com estatísticas | 41 ms | 42 ms | 5 |
| Última página (list_with_analysis) | B, com estatísticas | 100 ms | 131 ms | 5 |

### Como cada momento foi confirmado

| Avaliações | Momento | Leitura | Tabelas sem autovacuum | Vezes que o ANALYZE rodou | Colunas com estatísticas | Avaliações estimadas |
| --- | --- | --- | --- | --- | --- | --- |
| 1.000 | A | antes | 7 de 7 | 0 | 0 | nunca contou |
| 1.000 | A | depois | 7 de 7 | 0 | 0 | nunca contou |
| 1.000 | B | antes | 7 de 7 | 7 | 46 | 1.000 |
| 1.000 | B | depois | 7 de 7 | 7 | 46 | 1.000 |
| 5.000 | A | antes | 7 de 7 | 0 | 0 | nunca contou |
| 5.000 | A | depois | 7 de 7 | 0 | 0 | nunca contou |
| 5.000 | B | antes | 7 de 7 | 7 | 46 | 5.000 |
| 5.000 | B | depois | 7 de 7 | 7 | 46 | 5.000 |
| 10.000 | A | antes | 7 de 7 | 0 | 0 | nunca contou |
| 10.000 | A | depois | 7 de 7 | 0 | 0 | nunca contou |
| 10.000 | B | antes | 7 de 7 | 7 | 46 | 10.000 |
| 10.000 | B | depois | 7 de 7 | 7 | 46 | 10.000 |
| 30.000 | A | antes | 7 de 7 | 0 | 0 | nunca contou |
| 30.000 | A | depois | 7 de 7 | 0 | 0 | nunca contou |
| 30.000 | B | antes | 7 de 7 | 7 | 46 | 30.000 |
| 30.000 | B | depois | 7 de 7 | 7 | 46 | 30.000 |
| 30.000 fictícias | A | antes | 7 de 7 | 0 | 0 | nunca contou |
| 30.000 fictícias | A | depois | 7 de 7 | 0 | 0 | nunca contou |
| 30.000 fictícias | B | antes | 7 de 7 | 7 | 41 | 30.000 |
| 30.000 fictícias | B | depois | 7 de 7 | 7 | 41 | 30.000 |

### Computador e versões

| O que | Valor |
| --- | --- |
| Processador | Intel(R) Celeron(R) 6305 @ 1.80GHz, 2 núcleos |
| Memória | 11,4 GiB, 7,9 livres |
| Carga do sistema antes | 0,43 |
| Sistema | Linux Mint 22.3, Linux 7.0.0-56-generic |
| PostgreSQL | 16.15 (Debian 16.15-1.pgdg12+2), pgvector 0.8.7 |
| `shared_buffers` | 128MB |
| Python | 3.12.3 |
| fastembed | 0.10.0, onnxruntime 1.32.0 |
| MesaIQ | 1.2.0, commit `845a8317ef57` |
| Limite de envio | 32 MiB só na medição; o padrão é 10 MiB |
