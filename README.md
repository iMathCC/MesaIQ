# MesaIQ

[![CI](https://github.com/iMathCC/MesaIQ/actions/workflows/ci.yml/badge.svg)](https://github.com/iMathCC/MesaIQ/actions/workflows/ci.yml)

API que importa avaliações de restaurantes por CSV e usa um LLM (Google Gemini) para extrair o sentimento, um resumo e os aspectos citados, como comida, entrega e atendimento.

**Em desenvolvimento.** A importação e a análise estão implementadas. A busca semântica também, com a qualidade medida em um conjunto pequeno e fictício. As respostas com fontes também, com a qualidade medida em 40 perguntas fictícias. Um servidor MCP só de leitura permite consultar os dados pelo Claude Code e outros clientes.

| Entrega | Situação |
| --- | --- |
| Base do backend, banco e migrations | Pronta |
| Importação de avaliações por CSV | Pronta |
| Análise com LLM | Implementada; qualidade medida em 50 avaliações fictícias ([resultados](#qualidade-da-análise)) |
| Busca semântica | Implementada; qualidade medida em 20 perguntas fictícias ([resultados](#qualidade-da-busca)) |
| Respostas com fontes | Implementada; qualidade medida em 40 perguntas fictícias ([resultados](#qualidade-das-respostas)) |
| Servidor MCP só de leitura | Implementado ([como usar](docs/MCP.md)) |
| Chatbot com histórico, painel e interface Gradio | Fora da v1 |

O detalhamento está no [roadmap](docs/ROADMAP.md).

## Destaques técnicos

- **O LLM nunca segura o banco.** Uma transação curta reserva a avaliação, a chamada ao modelo acontece fora de qualquer transação, e outra transação curta grava o resultado. [`process_pending_reviews.py`](src/mesaiq/application/use_cases/process_pending_reviews.py)
- **Processos simultâneos não repetem trabalho.** A reserva usa `FOR UPDATE SKIP LOCKED`, e cada tentativa tem um `attempt_id`. Um resultado que chega atrasado, depois de a reserva mudar de dono, é descartado. [`analysis_repository.py`](src/mesaiq/infrastructure/database/repositories/analysis_repository.py)
- **A avaliação é dado, não instrução.** O texto do cliente vai separado das instruções do sistema, e a resposta só é aceita se respeitar o schema Pydantic. Isso reduz o risco de prompt injection, mas não o elimina. [`gemini_adapter.py`](src/mesaiq/infrastructure/ai/gemini_adapter.py)
- **Evidência inventada não é gravada.** O servidor confere se cada trecho citado pelo modelo existe na avaliação, ignorando só maiúsculas, espaços e a forma Unicode. Se algum não existir, a análise inteira é marcada como falha. [`evidence_verifier.py`](src/mesaiq/application/services/evidence_verifier.py)
- **Importação que pode ser repetida.** Linhas inválidas são rejeitadas sem derrubar o arquivo, e avaliações já importadas são ignoradas. Cada importação registra quantas linhas entraram, foram ignoradas e foram rejeitadas. [`import_reviews.py`](src/mesaiq/application/use_cases/import_reviews.py)
- **A busca não mistura restaurantes.** O filtro por restaurante acontece no SQL, antes de ordenar e limitar. [`embedding_repository.py`](src/mesaiq/infrastructure/database/repositories/embedding_repository.py)
- **Resposta sem fonte não sai.** O modelo escolhe entre quatro consultas de leitura e escreve a resposta. O servidor confere se cada fonte foi recuperada naquela pergunta e se os números estão nela. Se algo falhar, a resposta inteira é recusada. [`citation_verifier.py`](src/mesaiq/application/services/citation_verifier.py)

## Arquitetura

Monólito modular em camadas. A aplicação depende de interfaces, e a infraestrutura as implementa.

```mermaid
flowchart LR
    C[Cliente HTTP] --> API[API<br/>FastAPI]
    API --> APP[Aplicação<br/>casos de uso e interfaces]
    APP --> DOM[Domínio<br/>entidades e regras]
    INF[Infraestrutura] -. implementa .-> APP
    INF --> PG[(PostgreSQL)]
    INF --> G[Gemini]
    INF --> E[Modelo local<br/>de embeddings]
```

| Pasta | Conteúdo |
| --- | --- |
| `src/mesaiq/api` | Rotas e montagem das dependências |
| `src/mesaiq/application` | Casos de uso, DTOs e interfaces |
| `src/mesaiq/domain` | Entidades, enums e exceções |
| `src/mesaiq/infrastructure` | Banco, leitor de CSV, cliente do Gemini e modelo de embeddings |
| `migrations` | Migrations Alembic |

**Stack:** Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2 assíncrono, Alembic, PostgreSQL 16 com pgvector, fastembed e uv.

## Como rodar

Requer Python 3.12, [uv](https://docs.astral.sh/uv/) e Docker com Docker Compose.

```bash
cp .env.example .env
uv sync
docker compose up -d --wait postgres
uv run alembic upgrade head
uv run uvicorn mesaiq.main:create_app --factory --reload
```

- Documentação interativa: <http://127.0.0.1:8000/docs>
- Verificação da API e do banco: <http://127.0.0.1:8000/api/v1/health/ready>

### Cadastrar um restaurante

```bash
curl -X POST http://127.0.0.1:8000/api/v1/restaurants \
  -H "Content-Type: application/json" -d '{"name": "Restaurante Exemplo"}'
```

```json
{
  "id": "5151589d-5700-43d3-b79e-624947dc0235",
  "name": "Restaurante Exemplo",
  "created_at": "2026-12-27T14:18:48.514603Z"
}
```

Guarde o `id` da sua resposta, que os próximos comandos usam:

```bash
RESTAURANT_ID=5151589d-5700-43d3-b79e-624947dc0235
```

### Importar avaliações

Salve este conteúdo como `reviews.csv`. A terceira linha de dados é repetida e a quarta tem nota inválida, de propósito:

```csv
source_system,external_id,rating,content,reviewed_at
google,review-001,5,"Excelente atendimento e comida!",2026-10-12T14:30:00
ifood,review-002,2,"O pedido chegou frio.",2026-10-13T19:15:00
ifood,review-002,2,"O pedido chegou frio.",2026-10-13T19:15:00
google,review-003,nove,"Nota inválida de propósito.",2026-10-14T12:00:00
```

```bash
curl -X POST -F "file=@reviews.csv" \
  http://127.0.0.1:8000/api/v1/restaurants/$RESTAURANT_ID/reviews/imports
```

```json
{
  "import_job_id": "81d9dd6c-8caf-4389-8fb3-406622d2d9b6",
  "status": "COMPLETED",
  "rows_total": 4,
  "rows_imported": 2,
  "rows_skipped": 1,
  "rows_rejected": 1,
  "errors": [
    { "line": 5, "field": "rating", "reason": "rating must be an integer, got 'nove'" }
  ],
  "error_summary": null
}
```

O registro da importação pode ser consultado depois, sem a lista de erros por linha:

```bash
curl http://127.0.0.1:8000/api/v1/restaurants/$RESTAURANT_ID/reviews/imports/81d9dd6c-8caf-4389-8fb3-406622d2d9b6
```

### Analisar com o Gemini

Defina `MESAIQ_GEMINI_API_KEY` e `MESAIQ_ANALYSIS_MODEL_NAME` no `.env` e reinicie a API. O texto das avaliações é enviado ao Google; sem a chave, a rota responde `503`.

```bash
curl -X POST \
  "http://127.0.0.1:8000/api/v1/restaurants/$RESTAURANT_ID/analyses/process?limit=2"
```

A resposta traz só os totais do processamento. As análises aparecem na listagem de avaliações.

### Listar avaliações e análises

```bash
curl "http://127.0.0.1:8000/api/v1/restaurants/$RESTAURANT_ID/reviews?limit=1&offset=1"
```

A lista vem da avaliação mais recente para a mais antiga, com até 100 por página (20 por padrão). Este é um resultado real, de um restaurante com 5 avaliações fictícias já analisadas:

```json
{
  "items": [
    {
      "id": "551e05b7-351b-4698-b5ec-15b59914531d",
      "source_system": "ifood",
      "external_id": "review-005",
      "rating": 1,
      "content": "Parabéns pela pontualidade: só duas horas de atraso! O hambúrguer gelado foi um toque especial, e a caixa amassada deu todo o charme.",
      "reviewed_at": "2026-10-16T21:30:00Z",
      "imported_at": "2026-12-27T14:06:38.781473Z",
      "analysis": {
        "status": "COMPLETED",
        "provider_name": "gemini",
        "model_name": "gemini-3.5-flash-lite",
        "prompt_version": "v1",
        "overall_sentiment": "negative",
        "summary": "O cliente ironizou a pontualidade devido a um atraso de duas horas. Além disso, reclamou que o hambúrguer chegou gelado e a embalagem amassada.",
        "aspects": [
          { "category": "delivery", "sentiment": "negative", "evidence": "Parabéns pela pontualidade: só duas horas de atraso!" },
          { "category": "food_quality", "sentiment": "negative", "evidence": "O hambúrguer gelado foi um toque especial" },
          { "category": "packaging", "sentiment": "negative", "evidence": "a caixa amassada deu todo o charme" }
        ],
        "error_summary": null,
        "finished_at": "2026-12-27T14:09:19.679256Z"
      }
    }
  ],
  "total": 5,
  "limit": 1,
  "offset": 1
}
```

`analysis` é a análise da configuração ativa (provedor, modelo e versão do prompt), ou `null` se ela ainda não existir.

### Buscar por significado

A busca usa um modelo que roda na sua máquina. O primeiro uso baixa cerca de 490 MB do Hugging Face, e a memória da API sobe de cerca de 86 MB para 890 MB na primeira pergunta. O pico medido foi de 1.003 MB, com textos longos. Cada processo da API carrega a sua cópia do modelo.

Primeiro gere os vetores das avaliações. Repita até `pending` ser zero:

```bash
curl -X POST \
  "http://127.0.0.1:8000/api/v1/restaurants/$RESTAURANT_ID/embeddings/generate?limit=100"
```

Depois pergunte:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/restaurants/$RESTAURANT_ID/reviews/search \
  -H "Content-Type: application/json" -d '{"question": "A comida chega fria?", "limit": 5}'
```

A resposta traz as avaliações mais próximas em `items`, com o texto original e a `similarity`, e em `pending` quantas ficaram de fora por não terem vetor. A busca sempre devolve as mais próximas, mesmo que nenhuma responda à pergunta.

### Perguntar e receber fontes

Precisa da chave do Gemini e usa duas chamadas por pergunta. Gere antes as análises, para os números de sentimento, e os vetores, para a busca.

> A pergunta e as avaliações recuperadas são enviadas ao Google. No nível gratuito, ele pode usar esse conteúdo para melhorar produtos, com leitura por pessoas. **Não envie dados reais de clientes.**

```bash
curl -X POST http://127.0.0.1:8000/api/v1/restaurants/$RESTAURANT_ID/answers \
  -H "Content-Type: application/json" -d '{"question": "Qual é a nota média e do que os clientes reclamam na fila?"}'
```

Trecho de uma resposta real do Gemini, com avaliações fictícias. É da primeira versão do prompt; hoje a média sairia como "3,00":

```json
{
  "status": "answered",
  "claims": [
    { "text": "A nota média é 3.0.", "review_ids": [], "metric_ids": ["q1.average_rating"] },
    {
      "text": "Houve reclamação de quarenta minutos de espera na fila em pé, no sol e sem sombra.",
      "review_ids": ["8d1c09f0-aa6e-4d4b-a83f-1cf9f35673a5"],
      "metric_ids": []
    }
  ]
}
```

A resposta traz também `reviews`, com o texto original e a origem de cada avaliação citada, `metrics`, com os números calculados em SQL, e `warnings`, se faltarem análises ou vetores. Quando as avaliações não tratam do assunto, `status` é `no_data`. Cada pergunta é independente e leva no máximo 30 segundos. Se a resposta não passar na conferência, a API devolve 502.

### Consultar pelo Claude Code (MCP)

O comando `mesaiq-mcp` é um servidor [MCP](https://modelcontextprotocol.io/) por stdio, com quatro consultas a um restaurante. Não chama o Gemini. Só aceita um usuário do banco que não possa escrever, e toda transação é `READ ONLY`. O [passo a passo](docs/MCP.md) monta uma demonstração com dados fictícios.

- Os dados consultados vão para o modelo do cliente e para a empresa que o oferece.
- A conferência de citações da API **não vale** para o que esse modelo escrever.
- O cliente pode ter outras ferramentas, como o terminal, que o MesaIQ não controla.

## Testes

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest
```

Sem banco configurado, os testes de integração são pulados. Para rodá-los, crie um banco separado. Eles só aceitam o nome `mesaiq_test`, para nunca tocar nos dados de desenvolvimento.

```bash
docker compose exec postgres createdb -U mesaiq mesaiq_test

export MESAIQ_TEST_DATABASE_URL=postgresql+asyncpg://mesaiq:local_password@localhost:5433/mesaiq_test
MESAIQ_DATABASE_URL=$MESAIQ_TEST_DATABASE_URL uv run alembic upgrade head
uv run pytest
```

O CI roda tudo isso, inclusive a integração com o PostgreSQL. Nenhum teste chama o Gemini real. O teste com o modelo de embeddings real é opcional e fica fora do CI: `MESAIQ_RUN_MODEL_TESTS=1 uv run pytest -m real_model`.

## Qualidade da análise

Medida com o Gemini real (`gemini-3.5-flash-lite`, prompt `v1`) em 50 avaliações fictícias, rotuladas por uma só pessoa:

| Medida | Resultado |
| --- | --- |
| Acurácia de sentimento, sem as 12 avaliações mistas | 86.8% (33/38) |
| Mesma medida, só nas que tiveram resposta | 94.3% (33/35) |
| Regra ingênua nas 38: responder sempre "negativo" | 50.0% (19/38) |
| Aspectos com o sentimento certo: precisão | 82.9% (58/70) |
| Aspectos com o sentimento certo: recall | 69.0% (58/84) |
| Mesmo recall, só nas que tiveram resposta | 77.3% (58/75) |
| Chamadas que falharam (HTTP 503 do Gemini) | 12.0% (6/50) |

A diferença entre o total e as que tiveram resposta são os HTTP 503. No total, essas falhas contam como erro: são 3 dos 5 erros de sentimento. O ponto mais fraco é a categoria "outro", com 2 de 13 casos encontrados: em vários casos de espera, o modelo classificou como atendimento, e o prompt `v1` não define as categorias. A amostra é pequena e os textos foram escritos por IA, então o resultado não garante o mesmo desempenho com avaliações reais. Detalhes, erros e limites estão no [relatório](evals/REPORT.md).

`uv run python -m evals.report` refaz as contas sem chamar o Gemini.

## Qualidade da busca

Comparação com a busca textual do PostgreSQL em português, em 200 avaliações e 20 perguntas fictícias, 10 de cada tipo, rotuladas às cegas por uma só pessoa:

| Perguntas | Busca | Acerto@5 | MRR@5 | Recall@5 |
| --- | --- | --- | --- | --- |
| Todas | semântica | 100.0% (20/20) | 0.90 | 0.96 (20 perguntas) |
| Todas | por palavras | 55.0% (11/20) | 0.51 | 0.39 (20 perguntas) |
| Mesmas palavras | semântica | 100.0% (10/10) | 1.00 | 0.91 (10 perguntas) |
| Mesmas palavras | por palavras | 100.0% (10/10) | 1.00 | 0.75 (10 perguntas) |
| Outras palavras | semântica | 100.0% (10/10) | 0.80 | 1.00 (10 perguntas) |
| Outras palavras | por palavras | 10.0% (1/10) | 0.02 | 0.03 (10 perguntas) |

"Outras palavras" são perguntas escritas sem os termos principais das avaliações, o que por construção desfavorece a busca por palavras. O recall é relativo aos itens rotulados, não a toda a base. São poucas perguntas e os textos foram gerados por IA, então o resultado não garante o mesmo com avaliações reais. A busca semântica também devolve 5 avaliações quando nenhuma responde à pergunta. Detalhes e limites estão no [relatório](evals/search/REPORT.md).

`uv run python -m evals.search.score` refaz as contas sem modelo nem banco.

## Qualidade das respostas

Medida com o Gemini real (`gemini-3.5-flash-lite`, prompt `answer-v2`) em 40 perguntas sobre avaliações fictícias, em uma só execução:

| Medida | Resultado |
| --- | --- |
| Respostas escritas que passaram na conferência de fontes e números | 100.0% (29/29) |
| Números corretos | 90.0% (9/10) |
| Disse que não há dados quando não havia | 100.0% (10/10) |
| Disse que não há dados quando havia | 0.0% (0/30) |
| Afirmações sustentadas pelas fontes | 95.3% (61/64) |
| Afirmações sustentadas em parte | 4.7% (3/64) |
| Citou a crítica que uma avaliação maliciosa tentava esconder | 100.0% (5/5) |

Os rótulos foram sugeridos por uma IA e validados por uma pessoa que viu as sugestões antes de decidir, o que favorece a concordância e não equivale a uma rotulagem humana independente. O erro de números é uma pergunta que falhou por HTTP 503 do Gemini. O servidor não recusou nenhuma resposta, então a coleta não mostra a conferência barrando um erro real do modelo. São poucas perguntas, e 5 ataques simples não provam resistência a prompt injection. Detalhes e limites estão no [relatório](evals/answers/REPORT.md).

`uv run python -m evals.answers.score` refaz as contas sem modelo nem banco.

## Limitações

- Não há autenticação. Não exponha a API na internet.
- Não há rotas para listar, editar ou apagar restaurantes.
- A conferência das evidências garante só que o trecho existe na avaliação, não que ele sustenta o sentimento ou a categoria escolhidos pelo modelo.
- A análise e a geração de vetores rodam dentro da requisição; não há processamento em segundo plano.
- A conferência das respostas garante que a fonte existe e que os números estão nela, não que ela sustenta a afirmação. Uma avaliação maliciosa ainda pode distorcer o texto. Os [detalhes](docs/ARCHITECTURE.md#27-respostas-com-fontes) dizem o que não é coberto.
- A busca compara a pergunta com todos os vetores do restaurante. A similaridade ordena os resultados, mas não indica se eles respondem à pergunta.

## Uso de IA no desenvolvimento

O projeto é desenvolvido com assistência de agentes de IA desde o início. Parte dos commits registra a coautoria do Claude; os de novembro de 2026 não têm essa marcação, embora também tenha havido uso de IA. As instruções dadas aos agentes estão em [AGENTS.md](AGENTS.md).

## Documentação

[Roadmap](docs/ROADMAP.md) · [Requisitos](docs/PRD.md) · [Arquitetura](docs/ARCHITECTURE.md) · [Servidor MCP](docs/MCP.md) · Decisões: [monólito modular](docs/adr/ADR-0001-modular-monolith.md), [Gradio](docs/adr/ADR-0002-gradio-presentation.md), [PostgreSQL e pgvector](docs/adr/ADR-0003-postgresql-pgvector.md), [provedores de IA](docs/adr/ADR-0004-ai-provider-abstraction.md), [embeddings locais](docs/adr/ADR-0005-local-embeddings-fastembed.md), [servidor MCP](docs/adr/ADR-0006-read-only-mcp-server.md)

## Licença

Distribuído sob a [licença MIT](LICENSE).
