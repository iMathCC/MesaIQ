# MesaIQ

**Português** · [English](README.en.md)

[![CI](https://github.com/iMathCC/MesaIQ/actions/workflows/ci.yml/badge.svg)](https://github.com/iMathCC/MesaIQ/actions/workflows/ci.yml)

O MesaIQ importa avaliações de restaurantes por CSV e usa um LLM (Google Gemini) para extrair o sentimento, um resumo e os aspectos citados. Depois responde perguntas sobre elas, com os números calculados em SQL e as avaliações originais como fonte. As consultas também podem ser feitas por um cliente MCP, como o Claude Code.

![Página do MesaIQ com três perguntas sobre a Cantina (fictícia). Sobre o atendimento dos garçons, quatro afirmações numeradas, cada uma ligada à avaliação citada. Sobre a nota média de agosto de 2026, 2,77, com 31 avaliações. Sobre vale-refeição, a mensagem de que não há dados.](docs/demo-ui.gif)

*Interface web com o Gemini real e dados fictícios. A espera pelas respostas foi encurtada.*

**Situação:** v1.1.0. É um projeto de portfólio, para uso local e com dados fictícios. A API não tem autenticação.

## Resultados

| O que foi medido | Resultado | Casos | Relatório |
| --- | --- | --- | --- |
| Análise: sentimento certo | 86.8% (33/38) | 50 avaliações, 12 delas mistas e fora desta conta | [análise](evals/REPORT.md) |
| Busca: ao menos uma avaliação relevante entre as 5 primeiras | 100.0% (20/20); a busca por palavras, 55.0% (11/20) | 20 perguntas em 200 avaliações | [busca](evals/search/REPORT.md) |
| Respostas: afirmações sustentadas pelas fontes | 95.3% (61/64) | 40 perguntas | [respostas](evals/answers/REPORT.md) |
| Checagem do sentido: distorções detectadas | 85.0% (34/40); afirmações fiéis barradas por engano, 0.0% (0/40) | 40 pares de afirmações, uma fiel e uma distorcida | [checagem](evals/support/REPORT.md) |

Como ler estes números:

- **Os dados são fictícios e os casos são poucos.** Avaliações e perguntas foram geradas por IA. Nada aqui garante o mesmo com clientes reais.
- **Análise:** responder sempre "negativo" acertaria 50.0% (19/38). Dos 5 erros, 3 são chamadas que falharam por HTTP 503 do Gemini.
- **Busca:** metade das perguntas foi escrita sem os termos principais das avaliações, o que por construção desfavorece a busca por palavras. Nelas ela acertou 1 de 10; nas outras, as duas acertaram 10 de 10.
- **Respostas:** os rótulos foram sugeridos por uma IA e validados por mim, já vendo a sugestão. Isso favorece a concordância e não equivale a uma rotulagem humana independente. Os 95.3% foram medidos **sem** a checagem do sentido, que veio depois.
- **Checagem do sentido:** a IA escreveu os pares, e eu rotulei os 80 itens sem ver o rótulo esperado; concordei em 72. Com 40 distorções, o intervalo de confiança de 95% da detecção vai de 70.9% a 92.9%.

## Destaques técnicos

- **O LLM nunca segura o banco.** Uma transação curta reserva a avaliação, a chamada ao modelo acontece fora de qualquer transação, e outra transação curta grava o resultado. [`process_pending_reviews.py`](src/mesaiq/application/use_cases/process_pending_reviews.py)
- **Processos simultâneos não repetem trabalho.** A reserva usa `FOR UPDATE SKIP LOCKED`, e cada tentativa tem um `attempt_id`. Um resultado que chega atrasado, depois de a reserva mudar de dono, é descartado. [`analysis_repository.py`](src/mesaiq/infrastructure/database/repositories/analysis_repository.py)
- **A avaliação é dado, não instrução.** O texto do cliente vai separado das instruções do sistema, e a resposta só é aceita se respeitar o schema Pydantic. Isso reduz o risco de prompt injection, mas não o elimina. [`gemini_adapter.py`](src/mesaiq/infrastructure/ai/gemini_adapter.py)
- **Evidência inventada não é gravada.** O servidor confere se cada trecho citado pelo modelo existe na avaliação, ignorando só maiúsculas, espaços e a forma Unicode. Se algum não existir, a análise inteira é marcada como falha. [`evidence_verifier.py`](src/mesaiq/application/services/evidence_verifier.py)
- **Importação que pode ser repetida.** Linhas inválidas são rejeitadas sem derrubar o arquivo, e avaliações já importadas são ignoradas. Cada importação registra quantas linhas entraram, foram ignoradas e foram rejeitadas. [`import_reviews.py`](src/mesaiq/application/use_cases/import_reviews.py)
- **A busca não mistura restaurantes.** O filtro por restaurante acontece no SQL, antes de ordenar e limitar. [`embedding_repository.py`](src/mesaiq/infrastructure/database/repositories/embedding_repository.py)
- **Resposta sem fonte não sai.** O modelo escolhe entre quatro consultas de leitura e escreve a resposta. O servidor confere se cada fonte foi recuperada naquela pergunta e se os números estão nela. Se algo falhar, a resposta inteira é recusada. [`citation_verifier.py`](src/mesaiq/application/services/citation_verifier.py)
- **O sentido também é checado, em uma chamada separada.** Ela compara cada afirmação com as fontes que cita, sem receber a pergunta, e o servidor retira as que elas não sustentam. É uma opinião, não uma prova: erra nos dois sentidos e, por padrão, vem do mesmo modelo que escreveu a resposta. Só foi ligada depois de cumprir um critério escrito antes da medição. [`support_checker.py`](src/mesaiq/application/services/support_checker.py)
- **O servidor MCP não consegue escrever.** São duas barreiras, testadas uma sem a outra: toda transação é `READ ONLY`, e o usuário do banco só tem `SELECT`. O servidor confere o usuário e se recusa a iniciar com um que possa escrever. [`read_only.py`](src/mesaiq/infrastructure/database/read_only.py)

## Arquitetura

Monólito modular em camadas. A aplicação depende de interfaces, e a infraestrutura as implementa.

```mermaid
flowchart LR
    C[Cliente HTTP] --> API[API<br/>FastAPI]
    API --> APP[Aplicação<br/>casos de uso e interfaces]
    M[Cliente MCP<br/>ex.: Claude Code] --> MCP[Servidor MCP<br/>stdio, só leitura]
    MCP --> APP
    APP --> DOM[Domínio<br/>entidades e regras]
    INF[Infraestrutura] -. implementa .-> APP
    INF --> PG[(PostgreSQL)]
    INF --> G[Gemini]
    INF --> E[Modelo local<br/>de embeddings]
```

| Pasta | Conteúdo |
| --- | --- |
| `src/mesaiq/api` | Rotas e montagem das dependências |
| `src/mesaiq/mcp` | Servidor MCP só de leitura e criação do seu usuário no banco |
| `src/mesaiq/presentation` | Interface web opcional, com Gradio |
| `src/mesaiq/application` | Casos de uso, DTOs e interfaces |
| `src/mesaiq/domain` | Entidades, enums e exceções |
| `src/mesaiq/infrastructure` | Banco, leitor de CSV, cliente do Gemini e modelo de embeddings |
| `migrations` | Migrations Alembic |
| `evals` | Dados fictícios, avaliações de qualidade e banco de demonstração |

**Stack:** Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2 assíncrono, Alembic, PostgreSQL 16 com pgvector, fastembed, SDK do MCP e uv.

## Como rodar

Requer Linux, macOS ou WSL, com [uv](https://docs.astral.sh/uv/) e Docker com Docker Compose. O uv instala o Python 3.12 se for preciso. Não precisa da chave do Gemini.

1. Prepare o projeto e crie um banco de demonstração, com 215 avaliações fictícias e análises prontas. Na primeira vez, baixa cerca de 490 MB do modelo de busca.

   ```bash
   git clone https://github.com/iMathCC/MesaIQ.git
   cd MesaIQ
   cp -n .env.example .env
   uv sync
   docker compose up -d --wait postgres
   uv run python -m evals.demo --database mesaiq_demo
   ```

2. Suba a API nesse banco:

   ```bash
   MESAIQ_DATABASE_URL=postgresql+asyncpg://mesaiq:local_password@localhost:5433/mesaiq_demo \
     uv run mesaiq
   ```

3. Em outro terminal, faça uma busca por significado:

   ```bash
   curl -X POST http://127.0.0.1:8000/api/v1/restaurants/e98c7e23-cc37-5840-b703-93b511d1c020/reviews/search \
     -H "Content-Type: application/json" -d '{"question": "A comida chega fria?", "limit": 3}'
   ```

   A primeira busca leva alguns segundos, para carregar o modelo. Primeiro item da resposta, sem os campos `id`, `source_system` e `external_id`:

   ```json
   {
     "rating": 1,
     "content": "Terceira vez que a pizza chega fria. Aprendi: ou como lá, ou não como.",
     "reviewed_at": "2026-07-05T12:00:00Z",
     "similarity": 0.8951305150985718
   }
   ```

Se a porta 5433 estiver ocupada, troque `POSTGRES_PORT` e a porta de `MESAIQ_DATABASE_URL` no `.env`, e também a do passo 2.

Daqui em diante:

- **Claude Code:** o [guia do MCP](docs/MCP.md) usa esse mesmo banco.
- **Outras rotas:** os [exemplos da API](docs/API.md) mostram cadastro, importação de CSV, análise e respostas. A documentação interativa fica em <http://127.0.0.1:8000/docs>.
- **Seus dados:** crie as tabelas do banco principal com `uv run alembic upgrade head` e suba a API com `uv run mesaiq`. A análise e as respostas precisam de `MESAIQ_GEMINI_API_KEY` no `.env` e enviam textos ao Google. No nível gratuito, **não envie dados reais de clientes**.

## Interface web

Uma página opcional, em português, que responde uma pergunta por vez e mostra as fontes ao lado. Ela vem desligada.

Com o banco de demonstração pronto e `MESAIQ_GEMINI_API_KEY` no `.env`:

```bash
MESAIQ_UI_ENABLED=true \
MESAIQ_DATABASE_URL=postgresql+asyncpg://mesaiq:local_password@localhost:5433/mesaiq_demo \
  uv run --extra ui mesaiq
```

Abra <http://127.0.0.1:8000/app/>. A lista já vem com o primeiro restaurante escolhido; na demonstração, é a cantina, para a qual os exemplos foram feitos. A pergunta e as avaliações encontradas são enviadas ao Google. Sem a chave, a página abre, mas não responde.

## Servidor MCP

Um cliente MCP, como o Claude Code, pode fazer as mesmas consultas, só para leitura. O [guia do MCP](docs/MCP.md) mostra como configurar.

![Terminal do Claude Code com duas perguntas ao MesaIQ. Na primeira, a nota média de agosto de 2026 é 2,77, sobre 31 avaliações. Na segunda, se o restaurante aceita vale-refeição, a resposta é que não há dados sobre isso.](docs/demo-mcp.png)

*Claude Code consultando o MesaIQ por MCP, com dados fictícios. Trechos de uma mesma conversa.*

## Testes

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest
```

Antes, instale também a interface, que o `mypy` confere: `uv sync --extra ui`. Sem ela, os testes da tela são pulados.

Sem banco configurado, os testes de integração são pulados. Para rodá-los, crie um banco separado. Eles só aceitam o nome `mesaiq_test`, para nunca tocar nos dados de desenvolvimento.

```bash
docker compose exec postgres createdb -U mesaiq mesaiq_test

export MESAIQ_TEST_DATABASE_URL=postgresql+asyncpg://mesaiq:local_password@localhost:5433/mesaiq_test
MESAIQ_DATABASE_URL=$MESAIQ_TEST_DATABASE_URL uv run alembic upgrade head
uv run pytest
```

O CI roda tudo isso, inclusive a integração com o PostgreSQL. Nenhum teste chama o Gemini real. O teste com o modelo de embeddings real é opcional e fica fora do CI: `MESAIQ_RUN_MODEL_TESTS=1 uv run pytest -m real_model`.

Os resultados das avaliações podem ser refeitos a partir das respostas salvas, sem modelo, chave nem banco:

```bash
uv run python -m evals.report
uv run python -m evals.search.score
uv run python -m evals.answers.score
uv run python -m evals.support.score
```

## Limitações

- Não há autenticação: o projeto é só para uso local. Não exponha a API na internet.
- Não há rotas para editar ou apagar restaurantes.
- A conferência das evidências garante só que o trecho existe na avaliação, não que ele sustenta o sentimento ou a categoria escolhidos pelo modelo.
- A conferência das respostas garante que a fonte existe e que os números estão nela, não que ela sustenta a afirmação. Disso cuida a checagem do sentido, que é a opinião de um modelo. Por padrão é o mesmo que escreve a resposta, então ele pode repetir o próprio erro. No teste, deixou passar 6 de 40 distorções e, em outra medida, retirou 1 de 61 afirmações corretas. Uma avaliação maliciosa ainda pode distorcer o texto. Se o Gemini não responder à checagem, a resposta aparece com um aviso. Os [detalhes](docs/ARCHITECTURE.md#27-respostas-com-fontes) dizem o que não é coberto.
- No MCP, os dados vão para o modelo do cliente e para a empresa que o oferece, e a conferência de citações **não vale** para o que ele escrever. O cliente pode ter outras ferramentas, como o terminal, que o MesaIQ não controla.
- A importação, a análise e a geração de vetores rodam dentro da requisição; não há processamento em segundo plano.
- A busca compara a pergunta com todos os vetores do restaurante e sempre devolve as mais próximas, mesmo que nenhuma responda à pergunta.

As pendências aceitas nesta versão, com os motivos, estão no [roadmap](docs/ROADMAP.md#3-pendências-aceitas-na-v1).

## Uso de IA no desenvolvimento

O projeto é desenvolvido com assistência de agentes de IA desde o início: código, testes e documentação. Parte dos commits registra a coautoria do Claude; os de novembro de 2026 não têm essa marcação, embora também tenha havido uso de IA. As instruções dadas aos agentes estão em [AGENTS.md](AGENTS.md).

A IA também participou das avaliações de qualidade:

- **Dados:** gerou as avaliações de clientes, as perguntas, as respostas esperadas e as análises fixas do banco de demonstração.
- **Rótulos da análise:** feitos por mim; os aspectos de 27 das 50 avaliações foram ajustados com ajuda de IA.
- **Rótulos da busca:** feitos por mim às cegas; 3 dos 127 foram corrigidos por sugestão de uma IA.
- **Rótulos das respostas:** sugeridos por uma IA e validados por mim.
- **Checagem do sentido:** a IA escreveu os pares de teste, os rótulos esperados e o prompt. Eu rotulei os 80 itens de teste sem ver os rótulos esperados.

## Documentação

[Roadmap](docs/ROADMAP.md) · [Requisitos](docs/PRD.md) · [Arquitetura](docs/ARCHITECTURE.md) · [Exemplos da API](docs/API.md) · [Servidor MCP](docs/MCP.md) · [Mudanças](CHANGELOG.md) · Decisões: [monólito modular](docs/adr/ADR-0001-modular-monolith.md), [Gradio](docs/adr/ADR-0002-gradio-presentation.md), [PostgreSQL e pgvector](docs/adr/ADR-0003-postgresql-pgvector.md), [provedores de IA](docs/adr/ADR-0004-ai-provider-abstraction.md), [embeddings locais](docs/adr/ADR-0005-local-embeddings-fastembed.md), [servidor MCP](docs/adr/ADR-0006-read-only-mcp-server.md)

## Licença

Distribuído sob a [licença MIT](LICENSE).
