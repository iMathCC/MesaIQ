# Auditoria Técnica — MesaIQ

**Data:** 2026-12-24
**Branch auditada:** `feat/ai-analysis` (base `main` @ `c30f9fd`)
**Escopo:** código em `src/`, `tests/`, `migrations/`, configuração (`pyproject.toml`, `docker-compose.yml`, `.env.example`) e documentação em `docs/`.

---

## 1. Resumo Executivo

| Área | Situação |
|---|---|
| Entrega 0 — Produto & Arquitetura | ✅ Concluída |
| Entrega 1 — Backend Foundation | ✅ Implementada e mergeada (PR #1) |
| Entrega 2 — Ingestão CSV | ✅ Implementada e mergeada (PR #2) |
| Entrega 3 — Análise com LLM | ⏳ Iniciada: apenas `google-genai` adicionado ao `pyproject.toml` (não commitado) |
| Entregas 4–7 | ❌ Não iniciadas |
| `ruff check` / `ruff format --check` | ✅ Passam |
| `mypy .` | ✅ Passa (eram 3 erros em testes; corrigidos) |
| `pytest` (sem banco) | ✅ Passa; com banco: 75 passed |
| CI (GitHub Actions) | ❌ Inexistente |

A base é sólida: camadas bem separadas, domínio puro, UoW + repositórios via `Protocol`, deduplicação com `ON CONFLICT DO NOTHING`, auditoria de `ImportJob` com check constraint de balanço de contadores, e boa cobertura de testes de parsing. Os principais problemas são **pontuais** (um bug de validação, mypy quebrado, docs desatualizados) e **estruturais para escala** (ingestão síncrona em memória, ausência de CI, autenticação e composition root).

---

## 2. O que está implementado

### 2.1 Infraestrutura e configuração
- `uv` + Python 3.12, `ruff` (regras E, W, F, I, B, C4, UP, ANN, S, RUF), `mypy --strict`.
- `config.py`: `pydantic-settings` com prefixo `MESAIQ_`, `SecretStr` para `database_url`, validação de driver `asyncpg` e de `log_level`, limite de upload (10 MB).
- `docker-compose.yml`: apenas PostgreSQL 16 + pgvector (porta 5433), com healthcheck.
- Alembic com migration única `ffa029986434` (`restaurants`, `reviews`, `import_jobs`, extensão `vector`).

### 2.2 Domínio (`src/mesaiq/domain/`)
- `Restaurant` (frozen), `Review` (frozen, valida rating 1–5, campos obrigatórios, normaliza timezone), `ImportJob` (máquina de estados `PENDING → PROCESSING → COMPLETED | FAILED` e invariante `rows_total = imported + skipped + rejected`).
- `ImportJobStatus` (StrEnum) e exceções de domínio. Sem dependências externas — conforme AGENTS.md §2.1.

### 2.3 Aplicação (`src/mesaiq/application/`)
- Ports: `RestaurantRepository`, `ReviewRepository`, `ImportJobRepository`, `UnitOfWork`, `CsvReviewParser`.
- `ImportReviewsUseCase`: verifica restaurante → persiste job `PROCESSING` → parse → validação linha a linha → dedup intra-arquivo → insert em lote → finaliza job (com clone para não corromper estado em caso de falha no commit).

### 2.4 Infraestrutura (`src/mesaiq/infrastructure/`)
- Repositórios SQLAlchemy async; `insert_many_if_not_exists` em lotes de 500 com `RETURNING id`.
- `SqlAlchemyUnitOfWork` com rollback em exceção.
- `CsvReviewParserImpl`: UTF-8/BOM, `strict=True`, header duplicado/faltante, contagem de colunas, números de linha físicos.

### 2.5 Apresentação (`src/mesaiq/api/`)
- `GET /api/v1/health` (liveness) e `GET /api/v1/health/ready` (readiness com `SELECT 1`).
- `POST /api/v1/restaurants/{restaurant_id}/reviews/imports` com validação de extensão, leitura em chunks e 413 ao exceder o limite.

---

## 3. O que precisa ser ajustado

Prioridade: **P0** = bloqueia o checklist/correção; **P1** = deve entrar antes/na Entrega 3; **P2** = melhoria.

### P0 — Corrigir agora

> **Atualização (2026-12-24):** os três itens P0 foram resolvidos. O mypy passa sem erros; o domínio valida o tamanho de `source_system` (até 50) e `external_id` (até 255) com `FieldTooLongError`, e o use case rejeita só a linha afetada, com testes novos; ROADMAP e ARCHITECTURE estão atualizados.

1. **`mypy .` falha (viola checklist do AGENTS.md §5).**
   - `tests/unit/test_domain_entities.py:162` — `comparison-overlap`: o mypy estreita o tipo após um `assert status == PENDING`; reatribuir a variável ou usar `job.status is ...` em um novo acesso resolve.
   - `tests/integration/test_postgres_integration.py:199` — `type: ignore` não usado.
   - `tests/integration/test_postgres_integration.py:211` — `method-assign` não coberto pelo `type: ignore[union-attr]`; preferir `monkeypatch.setattr` ou `unittest.mock.patch.object`.

2. **Bug: valores longos derrubam a importação inteira com HTTP 500.**
   O banco limita `source_system` a `String(50)` e `external_id` a `String(255)`, mas nem o domínio (`Review.__post_init__`) nem o use case validam tamanho. Uma única linha com `source_system` de 51 caracteres gera `StringDataRightTruncationError` no `INSERT`, o lote inteiro sofre rollback, o job vira `FAILED` e a API devolve 500 — quando o correto seria rejeitar só aquela linha (`rows_rejected`).
   **Correção:** constantes de tamanho máximo no domínio (`MAX_SOURCE_SYSTEM_LENGTH = 50`, `MAX_EXTERNAL_ID_LENGTH = 255`), validação em `Review.__post_init__` levantando exceção de domínio, e teste unitário + de integração cobrindo o caso.

3. **Documentação desatualizada.** `docs/ROADMAP.md` e `docs/ARCHITECTURE.md` dizem que as Entregas 1 e 2 estão "em revisão humana", mas os PRs #1 e #2 já foram mergeados. Atualizar status e versão.

### P1 — Antes ou durante a Entrega 3

> **Atualização (2026-12-24):** itens 4–10 resolvidos: CI em `.github/workflows/ci.yml`; composition root em `api/dependencies.py` (rotas recebem o `ImportReviewsUseCase` pronto); `get_db_session` movido para fora da infraestrutura; AGENTS.md alinhado aos caminhos `src/mesaiq/...`; justificativa de `google-genai` no ADR-0004; parse do CSV via `asyncio.to_thread`; `RecoverStaleImportJobsUseCase` executado no startup (`MESAIQ_IMPORT_PROCESSING_TIMEOUT_SECONDS`, padrão 900s) com testes unitários e de integração. Pendência: ativar proteção da `main` exigindo o check de CI.

4. **Sem pipeline de CI.** Não há `.github/workflows/`. Os testes de integração são pulados por padrão (exigem `MESAIQ_TEST_DATABASE_URL`), então hoje nada garante que eles rodam. Antecipar da Entrega 7 um workflow mínimo: serviço `pgvector/pgvector:pg16`, `uv sync`, `alembic upgrade head`, `ruff check`, `ruff format --check`, `mypy .`, `pytest` com a variável setada. Custo baixo, evita regressões como o item 1.

5. **Presentation instancia adapters concretos (composition root espalhado).** `api/routes/review_imports.py` importa e instancia `SqlAlchemyUnitOfWork` e `CsvReviewParserImpl`; `api/health.py` importa `get_db_session` da infraestrutura. Com a Entrega 3 entrando (LLM, worker), isso vai se multiplicar.
   **Correção:** criar um módulo de wiring (ex.: `src/mesaiq/bootstrap.py` ou `api/dependencies.py`) que monta use cases a partir do `app.state`, e as rotas recebem o use case já pronto via `Depends`. Facilita testes e trocar Gemini por outro provider.

6. **Infraestrutura depende do FastAPI.** `infrastructure/database/session.py` importa `fastapi.Request` para `get_db_session`. Essa dependência de request pertence à camada de apresentação; mover para `api/dependencies.py`.

7. **Divergência de nomes entre docs e código.** AGENTS.md cita `src/presentation/`, `src/domain/` etc.; o código usa `src/mesaiq/api/`, `src/mesaiq/domain/`. ARCHITECTURE.md já menciona `src/mesaiq/api/ e src/mesaiq/presentation/`. Decidir (recomendo: `api/` para REST e `presentation/gradio/` para a UI) e alinhar AGENTS.md, para agentes não criarem pastas no lugar errado.

8. **Dependência `google-genai` sem justificativa e sem código.** A mudança não commitada em `pyproject.toml`/`uv.lock` é coerente com a Entrega 3 (ADR-0004), mas o checklist exige justificativa documentada. Registrar no ADR-0004 ou no PR e commitar junto com o `GeminiLLMAdapter`.

9. **Parsing de CSV bloqueia o event loop.** `parser.parse()` é síncrono e CPU-bound; um CSV de 10 MB trava todas as outras requisições durante o parse. Usar `asyncio.to_thread` (mesma diretriz já prevista para embeddings).

10. **`ImportJob` órfão em `PROCESSING`.** Se o processo morrer entre a criação do job e a finalização, o job fica `PROCESSING` para sempre. Aplicar a mesma rotina de recuperação de "stale" planejada para análises (timeout → `FAILED`).

### P2 — Melhorias

11. **Faltam endpoints básicos de gestão.** Não há como criar/listar restaurantes via API (só direto no banco), nem consultar um `ImportJob` (`ImportJobRepository.get_by_id` existe mas não é exposto). Sugestão: `POST/GET /restaurants`, `GET /restaurants/{id}/imports/{job_id}`, `GET /restaurants/{id}/reviews` paginado. A UI Gradio (Entrega 6) vai precisar deles.
12. **Detalhes de erro por linha não são persistidos.** O resultado devolve até 50 `RowErrorDetail`, mas o job só guarda `error_summary`. Para auditoria posterior, considerar coluna `JSONB` `row_errors` (limitada) em `import_jobs`.
13. **`error_summary` guarda `str(exc)` do banco.** Pode vazar detalhes internos (nomes de constraint, SQL) se for exibido na UI. Salvar mensagem genérica e logar o detalhe.
14. **Pool do SQLAlchemy não configurável.** `pool_size`, `max_overflow`, `pool_timeout` deveriam vir de `Settings`.
15. **Logging não estruturado e sem correlation id.** Adotar logs JSON com `request_id`/`import_job_id`/`attempt_id` desde já: facilita depurar o worker de análise.
16. **`conftest.py` com URL de teste hardcoded.** Inofensivo (senha local), mas preferir ler de `MESAIQ_TEST_DATABASE_URL` com fallback.
17. **Sem `Dockerfile` da aplicação** (previsto para a Entrega 7).

---

## 4. Recomendações para a Entrega 3 (próximo passo)

Pontos de atenção do que já está especificado em ROADMAP/ARCHITECTURE:

- **Enum de status da análise** no domínio (`AnalysisStatus`) separado de `ImportJobStatus`, mesmo com valores iguais.
- **Reserva atômica:** `SELECT ... FOR UPDATE OF r SKIP LOCKED LIMIT 1` + `INSERT ... ON CONFLICT` na `review_analyses`, commit, e **só depois** a chamada ao Gemini. Persistência final com `UPDATE ... WHERE id = :id AND attempt_id = :attempt_id AND status = 'PROCESSING'` e checagem de `rowcount == 1`.
- **Pendentes via `LEFT JOIN`/`NOT EXISTS`** com índice B-tree em `(review_id, provider_name, model_name, prompt_version)` — nada de índice parcial com subconsulta.
- **Configuração ativa** (`provider_name`, `model_name`, `prompt_version`, `ANALYSIS_PROCESSING_TIMEOUT_SECONDS`, `GEMINI_API_KEY` como `SecretStr`) em `Settings`.
- **Prompt injection:** o conteúdo da review vai em campo separado do prompt de sistema; o schema de saída é estrito; respostas fora do schema → `FAILED` com `error_summary` sanitizado.
- **Execução:** começar com um comando CLI (`mesaiq analyze --limit N`) ou endpoint administrativo que dispara o use case; não rodar dentro do request de importação (desacoplamento já exigido pelo AGENTS.md §4.3).
- **Testes:** `FakeLLMProvider` para sucesso, resposta inválida, timeout e fencing (duas tentativas concorrentes, a obsoleta deve ser rejeitada).
- **Rate limit e retry:** backoff exponencial com teto e respeito a 429 do Gemini; contar tokens (`usage_metadata`) para a Entrega 7.

---

## 5. Como escalar o projeto

Organizado por horizonte. Nada aqui deve ser antecipado sem necessidade (AGENTS.md §1.3); serve como mapa.

### 5.1 Curto prazo (dentro do MVP, baixo custo)
- **CI + pre-commit** (item 4).
- **Composition root** (item 5): pré-requisito para tudo abaixo.
- **Processo worker separado**: o mesmo código, outro entrypoint (`mesaiq worker`) rodando `ProcessPendingReviewsUseCase` em loop. A fila é o próprio Postgres (`SKIP LOCKED`) — escala horizontalmente subindo N workers, sem broker novo.
- **Importação assíncrona**: `POST` responde `202 Accepted` com `import_job_id`; o processamento roda em background e o cliente consulta `GET .../imports/{job_id}`. Elimina timeout HTTP em arquivos grandes.

### 5.2 Médio prazo (volume de dados crescendo)
- **Ingestão em streaming:** parse incremental (`csv.reader` sobre stream do upload) e inserção por lote sem carregar o arquivo inteiro; para cargas muito grandes, `COPY` para tabela de staging + `INSERT ... SELECT ... ON CONFLICT`.
- **Upload em object storage** (S3/GCS/MinIO): a API só grava o arquivo e cria o job; o worker processa. Permite limites de upload bem maiores.
- **Métricas pré-agregadas:** materialized views ou tabela `daily_review_stats` atualizada pelo worker, para dashboards não varrerem `reviews` inteira.
- **Busca vetorial:** HNSW (`vector_cosine_ops`) quando o benchmark da Entrega 4 justificar; filtrar sempre por `restaurant_id` (índice composto ou particionamento).
- **Batching de LLM e embeddings:** analisar várias reviews por chamada (ou Batch API do Gemini, mais barata) e gerar embeddings em lote.
- **Observabilidade:** OpenTelemetry (traces de request → use case → DB → LLM), métricas Prometheus (fila pendente, taxa de falha, latência e custo por análise).

### 5.3 Longo prazo (produto multi-cliente)
- **Autenticação e multi-tenancy:** hoje qualquer cliente pode importar para qualquer `restaurant_id`. Introduzir `organizations`/`users`, JWT/OAuth e checagem de pertencimento em todos os use cases; considerar Row-Level Security no Postgres.
- **Rate limiting por tenant** e quotas de custo de LLM.
- **Particionamento** de `reviews`/`review_analyses` por `restaurant_id` (hash) ou por data, se passar de dezenas de milhões de linhas.
- **Conectores de origem** (Google Reviews, iFood etc.) como novos adapters de `source_system`, via jobs agendados.
- **Frontend dedicado** (React/Next) consumindo a API REST, se o Gradio limitar a UX; a separação de camadas já permite isso sem tocar no domínio.
- **Extração de módulos** em serviços só se houver gargalo comprovado (ex.: worker de IA com GPU própria). O monólito modular (ADR-0001) continua sendo a escolha certa até lá.

---

## 6. Plano de ação sugerido

| # | Ação | Prioridade | Esforço |
|---|---|---|---|
| 1 | Corrigir os 3 erros de mypy nos testes | P0 | 15 min |
| 2 | Validar tamanho de `source_system`/`external_id` no domínio + testes | P0 | 1 h |
| 3 | Atualizar status no ROADMAP/ARCHITECTURE | P0 | 15 min |
| 4 | Workflow de CI com Postgres de serviço | P1 | 1–2 h |
| 5 | Composition root + mover `get_db_session` para `api/` | P1 | 2 h |
| 6 | `asyncio.to_thread` no parse do CSV | P1 | 30 min |
| 7 | Alinhar nomes de pastas no AGENTS.md | P1 | 15 min |
| 8 | Entrega 3 completa (seção 4) | — | vários dias |
| 9 | Endpoints de restaurantes e consulta de `ImportJob` | P2 | 2–3 h |

---

## 7. Acesso ao repositório

O ambiente tem `gh` autenticado como `iMathCC` com permissão **ADMIN** em `iMathCC/MesaIQ`, e a branch `main` **não tem proteção**. Portanto é tecnicamente possível fazer commit, push, abrir PR e mergear a partir daqui. Pelo AGENTS.md §1.6, essas operações só devem ser feitas com pedido explícito. Recomenda-se ativar proteção na `main` (exigir PR e CI verde) assim que o workflow do item 4 existir.

---

## 8. Atualização — Entrega 3 (2026-12-24)

Implementados: entidades/enums de análise, migration `a3c1d7e5b210`, `SqlAlchemyAnalysisRepository` (reserva `FOR UPDATE OF r SKIP LOCKED`, UPDATE condicional com `attempt_id`), `LLMProvider` + `GeminiLLMAdapter`, `ProcessPendingReviewsUseCase`, `RecoverStaleAnalysesUseCase`, configuração ativa em `Settings` e endpoint de gatilho. Testes: unitários (fakes), adapter com SDK falso e integração com PostgreSQL real (fencing, `max_attempts`, concorrência com `SKIP LOCKED`).

Pendente: validação com chave real, checagem server-side de `evidence` literal, worker contínuo e coleta de tokens/latência (Entrega 7).
