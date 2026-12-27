# Arquitetura do MesaIQ

Este documento separa o que o código faz hoje ([parte 2](#2-implementado-hoje)) do que ainda é só plano ([parte 3](#3-planejado)). O andamento está no [roadmap](ROADMAP.md) e o motivo das escolhas está nos [ADRs](#4-decisões-registradas).

## 1. Princípios

O MesaIQ é um **monólito modular** com portas e adaptadores: um só processo e um só repositório, com camadas separadas.

| Camada | Pasta | Responsabilidade | Pode depender de |
| --- | --- | --- | --- |
| Domínio | `src/mesaiq/domain/` | Entidades, enums, exceções e regras invariantes | Só da biblioteca padrão do Python |
| Aplicação | `src/mesaiq/application/` | Casos de uso, DTOs, portas (`Protocol`) e serviços | Domínio e Pydantic |
| Infraestrutura | `src/mesaiq/infrastructure/` | Banco, cliente do Gemini, modelo de embeddings e leitor de CSV | Aplicação, domínio e bibliotecas externas |
| Apresentação | `src/mesaiq/api/` | Rotas REST e montagem das dependências | Aplicação |

- Rotas não criam repositórios nem clientes. Só `api/dependencies.py` monta os adaptadores usados pelas rotas; `main.py` monta os da inicialização.
- Os modelos SQLAlchemy ficam na infraestrutura e não têm regra de negócio. Os repositórios convertem entre eles e as entidades do domínio.
- O `google-genai` só pode ser importado em `infrastructure/ai/gemini_adapter.py`; `fastembed` e `huggingface-hub`, em `infrastructure/ai/local_embedding_adapter.py`.

## 2. Implementado hoje

### 2.1 Componentes

```mermaid
flowchart LR
    C[Cliente HTTP] --> API[Rotas FastAPI]
    API --> UC[Casos de uso]
    UC --> DOM[Domínio]
    UC --> P[Portas]
    DB[Repositórios SQLAlchemy] -. implementa .-> P
    CSV[Leitor de CSV] -. implementa .-> P
    GEM[GeminiLLMAdapter] -. implementa .-> P
    EMB[LocalEmbeddingAdapter] -. implementa .-> P
    DB --> PG[(PostgreSQL)]
    GEM --> G[API do Gemini]
```

| Rota | Caso de uso |
| --- | --- |
| `GET /api/v1/health` | Nenhum: informa que o processo está de pé |
| `GET /api/v1/health/ready` | Nenhum: confere a conexão com o banco |
| `POST /api/v1/restaurants` | `CreateRestaurantUseCase` |
| `GET /api/v1/restaurants/{restaurant_id}` | `GetRestaurantUseCase` |
| `POST /api/v1/restaurants/{restaurant_id}/reviews/imports` | `ImportReviewsUseCase` |
| `GET /api/v1/restaurants/{restaurant_id}/reviews/imports/{job_id}` | `GetImportJobUseCase` |
| `GET /api/v1/restaurants/{restaurant_id}/reviews` | `ListReviewsUseCase` |
| `POST /api/v1/restaurants/{restaurant_id}/analyses/process` | `ProcessPendingReviewsUseCase` |
| `POST /api/v1/restaurants/{restaurant_id}/embeddings/generate` | `GenerateEmbeddingsUseCase` |
| `POST /api/v1/restaurants/{restaurant_id}/reviews/search` | `SearchReviewsUseCase` |

Dois casos de uso recuperam trabalho abandonado: `RecoverStaleImportJobsUseCase`, na inicialização da API, e `RecoverStaleAnalysesUseCase`, no começo de cada processamento.

### 2.2 Dados

```mermaid
erDiagram
    restaurants ||--o{ reviews : possui
    restaurants ||--o{ import_jobs : audita
    reviews ||--o{ review_analyses : recebe
    review_analyses ||--o{ review_aspects : contem
    reviews ||--o| review_embeddings : gera

    restaurants {
        uuid id PK
        string name
        timestamptz created_at
    }
    reviews {
        uuid id PK
        uuid restaurant_id FK
        string source_system "até 50 caracteres"
        string external_id "até 255 caracteres"
        smallint rating "1 a 5"
        text content
        timestamptz reviewed_at "publicação original"
        timestamptz imported_at "entrada no MesaIQ"
    }
    import_jobs {
        uuid id PK
        uuid restaurant_id FK
        string status
        int rows_total
        int rows_imported
        int rows_skipped
        int rows_rejected
        text error_summary
        timestamptz started_at
        timestamptz finished_at
    }
    review_analyses {
        uuid id PK
        uuid review_id FK
        string provider_name
        string model_name
        string prompt_version
        string status
        string overall_sentiment
        text summary
        int attempt_count
        uuid attempt_id
        text error_summary
        timestamptz started_at
        timestamptz finished_at
        timestamptz created_at
    }
    review_aspects {
        uuid id PK
        uuid analysis_id FK
        string category
        string sentiment
        text evidence
    }
    review_embeddings {
        uuid review_id PK, FK
        vector embedding "384 dimensões"
        string model_name
        string model_revision
        timestamptz created_at
    }
```

- Status de importação e de análise: `PENDING`, `PROCESSING`, `COMPLETED` ou `FAILED`.
- `uq_reviews_restaurant_source_external` torna única a combinação `(restaurant_id, source_system, external_id)`.
- `uq_review_ai_config` permite uma análise por `(review_id, provider_name, model_name, prompt_version)`.
- O banco também garante a nota de 1 a 5, os valores dos enums e `rows_total = rows_imported + rows_skipped + rows_rejected`.
- Índices parciais com subconsulta não são usados, porque o PostgreSQL não os aceita. A busca por análises pendentes usa `LEFT JOIN` e índices B-tree.
- Cada avaliação tem no máximo um vetor, que é apagado junto com ela. Não há índice vetorial.

O esquema é controlado pelo Alembic, em `migrations/`.

### 2.3 Importação de CSV

1. Confere se o restaurante existe, a extensão `.csv` e o tamanho do arquivo (10 MB por padrão).
2. Grava o `ImportJob` como `PROCESSING` antes de ler as linhas.
3. Lê o CSV fora do event loop, com `asyncio.to_thread`.
4. Valida cada linha. As inválidas contam em `rows_rejected`, sem derrubar o arquivo.
5. Insere com `ON CONFLICT DO NOTHING`. Duplicatas contam em `rows_skipped` e não alteram o registro existente.
6. Grava as avaliações e fecha o job na mesma transação.

Um erro na estrutura do arquivo, como coluna ausente, marca o job inteiro como `FAILED`. A importação nunca cria análises: uma falha do LLM não afeta as avaliações.

### 2.4 Análise com o LLM

O processamento roda dentro da requisição, uma avaliação por vez, sem fila externa. Nenhuma transação fica aberta durante a chamada ao Gemini.

```mermaid
sequenceDiagram
    participant UC as ProcessPendingReviewsUseCase
    participant DB as PostgreSQL
    participant LLM as Gemini

    UC->>DB: Marca como FAILED as análises abandonadas
    loop até o limite ou acabarem as pendentes
        UC->>DB: Transação 1: reserva uma avaliação com novo attempt_id
        UC->>LLM: Analisa o texto, fora de transação
        LLM-->>UC: Resposta ou erro
        UC->>UC: Valida schema, texto e evidências
        UC->>DB: Transação 2: grava só se o attempt_id ainda for o atual
    end
```

**Quem pode ser reservada.** Avaliações sem análise na configuração ativa, com análise `PENDING`, ou `FAILED` com menos tentativas que o máximo. Uma falha não é repetida na mesma execução.

**Reserva sem repetição.** A avaliação é escolhida com `FOR UPDATE OF reviews SKIP LOCKED LIMIT 1`. Depois de obter o lock, a análise é lida de novo na mesma transação. A releitura é necessária porque a escolha usa um snapshot anterior ao lock: outra transação pode ter reservado a avaliação e confirmado nesse intervalo. Isso depende do isolamento `READ COMMITTED`, o padrão do PostgreSQL; em `REPEATABLE READ` a garantia não valeria.

**Resultado atrasado é descartado.** Cada reserva gera um `attempt_id`. Tanto o sucesso quanto a falha são gravados por um `UPDATE` que exige o mesmo `attempt_id` e o status `PROCESSING`. Se nenhuma linha mudar, a tentativa perdeu a reserva e o resultado é ignorado.

**Tentativa abandonada.** Análises em `PROCESSING` há mais de `MESAIQ_ANALYSIS_PROCESSING_TIMEOUT_SECONDS` viram `FAILED`. Esse prazo precisa ser maior que `MESAIQ_LLM_REQUEST_TIMEOUT_SECONDS`, e a configuração recusa valores que não respeitem isso.

**Análise vigente.** É a que corresponde à configuração ativa (provedor, modelo e versão do prompt), nunca a mais recente. Assim, um teste com outro modelo não muda o que a API mostra.

### 2.5 Contrato do LLM

A porta `LLMProvider` tem um método, `analyze_review(content) -> AnalysisResult`. O resultado é um modelo Pydantic que recusa campos extras:

- `overall_sentiment`: `positive`, `neutral` ou `negative`;
- `summary`: até 1000 caracteres;
- `aspects`: até 10, cada um com `category` (`food_quality`, `delivery`, `packaging`, `customer_service`, `price_value` ou `other`), `sentiment` e `evidence`.

O `GeminiLLMAdapter` pede a resposta em JSON com esse schema. Se o Gemini informar que outro modelo respondeu, a tentativa falha em vez de ser gravada com o nome errado.

### 2.6 Busca semântica

O modelo é o `intfloat/multilingual-e5-small`, executado localmente com `fastembed` em uma revisão fixa ([ADR-0005](adr/ADR-0005-local-embeddings-fastembed.md)). A porta `EmbeddingProvider` tem um método para avaliações e outro para perguntas, porque o modelo exige prefixos diferentes (`passage: ` e `query: `). Só o adaptador conhece os prefixos.

**Geração dos vetores.** Lotes de 16: lê as avaliações sem vetor do modelo e da revisão ativos, calcula e grava. Nenhuma transação fica aberta enquanto o modelo roda. Se algo falhar, os lotes já gravados ficam e a próxima execução continua dali. Execuções simultâneas podem calcular a mesma avaliação duas vezes, mas a gravação não duplica nem falha.

**Busca.** A consulta filtra restaurante, modelo e revisão antes de ordenar e limitar, então uma avaliação de outro restaurante não aparece nem ocupa lugar. Vetores de modelos ou revisões diferentes nunca são comparados. A comparação é exata, com todos os vetores do restaurante; um índice HNSW só entra se uma medição mostrar ganho sem perda relevante de recall@5.

**Memória.** A API passa de cerca de 86 MB para 890 MB na primeira pergunta, com pico medido de 1.003 MB. Cada processo carrega a sua cópia do modelo.

**Limites.** A busca sempre devolve as avaliações mais próximas, mesmo que nenhuma responda à pergunta. `pending` informa quantas ficaram de fora por não terem vetor. A pergunta vai no corpo da requisição e não é registrada em logs.

### 2.7 Segurança

Nenhuma destas medidas torna o sistema imune a prompt injection; elas se somam:

- o texto da avaliação vai separado das instruções do sistema e é tratado como dado não confiável;
- a resposta só é aceita se respeitar o schema;
- cada `evidence` precisa existir no texto da avaliação, ignorando só maiúsculas, espaços e forma Unicode. Se uma não existir, a análise inteira falha. Isso não prova que o trecho sustenta a classificação;
- `error_summary` não guarda SQL, mensagens do banco nem mensagens do Google, que podem conter o texto da avaliação;
- a chave do Gemini e a URL do banco são `SecretStr`, lidas de variáveis `MESAIQ_*`.

A API **não tem autenticação**: quem a acessa pode ler e importar dados de qualquer restaurante.

### 2.8 Avaliação de qualidade

A pasta `evals/` mede a análise com avaliações rotuladas, usando o adaptador e as verificações reais, sem banco. A coleta chama o Gemini; o cálculo não. Resultados e limites estão no [relatório](../evals/REPORT.md).

A pasta [`evals/search`](../evals/search/README.md) compara a busca semântica com a busca textual do PostgreSQL em 20 perguntas rotuladas às cegas. A similaridade não separou as perguntas com e sem resposta, então não serve sozinha para decidir se há dados sobre um assunto. Resultados e limites estão no [relatório](../evals/search/REPORT.md).

## 3. Planejado

**Nada desta parte existe no código.** São decisões e desenhos que orientam os próximos PRs e podem mudar quando cada um começar.

### 3.1 Respostas com fontes (PR 3)

- Uma pergunta por vez, sem histórico.
- O modelo **não gera nem executa SQL**. Ele só pode chamar ferramentas de leitura, com argumentos validados:

| Ferramenta | Função |
| --- | --- |
| `get_review_metrics` | Contagens, médias e distribuições calculadas em SQL |
| `get_top_issues` | Aspectos negativos mais frequentes |
| `search_reviews` | Busca semântica |
| `get_review_details` | Uma avaliação, por `review_id` ou pelo par `source_system` e `external_id`, nunca uma mistura |

- O `restaurant_id` vem da aplicação, nunca do modelo.
- No máximo 3 rodadas de ferramentas por pergunta.
- A resposta do modelo é uma chamada de ferramenta ou uma resposta final, em uma união discriminada, para não haver estado intermediário inválido.
- Um `CitationVerifierService` confere se cada `review_id` citado veio das ferramentas naquela pergunta. Isso valida a referência, não a afirmação; a fidelidade do texto precisa ser medida à parte.
- Quem usa vê `external_id`, `source_system` e o texto original do banco, não uma citação escrita pelo modelo. Números vêm do SQL e não podem ser alterados pelo modelo.
- Sem ferramentas, o assistente só pode cumprimentar ou explicar o uso, sem afirmar nada sobre os dados.

### 3.2 Servidor MCP só de leitura (PR 4)

Vai expor consultas do MesaIQ a clientes MCP, sem criar, alterar nem apagar dados. Será mais uma entrada para os casos de uso, como a API REST. As ferramentas, o transporte e o controle de acesso ainda não foram decididos.

### 3.3 Fora da v1

Não serão feitos na v1. As decisões ficam registradas para uma versão futura:

- Chatbot com histórico, em `chat_sessions` e `chat_messages`.
- Painel com métricas calculadas em SQL.
- Interface Gradio Blocks em `src/mesaiq/presentation/`, montada no FastAPI em `/app`, sem regra de negócio.

## 4. Decisões registradas

| ADR | Decisão | Situação no código |
| --- | --- | --- |
| [0001](adr/ADR-0001-modular-monolith.md) | Monólito modular | Implementado |
| [0002](adr/ADR-0002-gradio-presentation.md) | Interface em Gradio | Fora da v1 |
| [0003](adr/ADR-0003-postgresql-pgvector.md) | PostgreSQL com pgvector | Implementado |
| [0004](adr/ADR-0004-ai-provider-abstraction.md) | Provedores de IA atrás de portas | LLM e embeddings implementados; ferramentas, não |
| [0005](adr/ADR-0005-local-embeddings-fastembed.md) | Embeddings locais com fastembed | Implementado |
