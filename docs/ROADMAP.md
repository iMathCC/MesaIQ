# Roadmap do MesaIQ

## 1. O que está pronto

| Entrega | Situação |
| --- | --- |
| 0. Produto e arquitetura | Concluída |
| 1. Base do backend: FastAPI, PostgreSQL, Alembic, configuração e verificação de saúde | Concluída |
| 2. Importação de avaliações por CSV, com auditoria e sem duplicar | Concluída |
| 3. Análise com o Gemini, com reserva segura, recuperação de falhas e conferência das evidências | Concluída |
| Rotas de cadastro e leitura | Concluída |
| CI com PostgreSQL real | Concluída |
| Busca semântica com modelo local, dentro de um restaurante | Concluída |
| Respostas com fontes conferidas, uma pergunta por vez | Concluída; [resultado publicado](../evals/answers/REPORT.md) |
| Servidor MCP só de leitura, por stdio ([como usar](MCP.md)) | Concluída |
| Medição da busca em 20 perguntas fictícias ([relatório](../evals/search/REPORT.md)) | Concluída |
| Medição da qualidade da análise em 50 avaliações fictícias ([relatório](../evals/REPORT.md)) | Concluída |

Como cada parte funciona está em [Implementado hoje](ARCHITECTURE.md#2-implementado-hoje).

### Decisões da análise com o LLM

- Uma falha não é repetida na mesma execução, para não insistir quando a cota acaba.
- `error_summary` guarda só mensagens controladas pela aplicação, o código SQLSTATE ou o nome da exceção.
- Dados recusados pelo banco falham só aquela análise. Uma falha geral do banco interrompe o lote.
- `temperature` não é enviado, porque o Google descontinuou os parâmetros de amostragem no Gemini 3.5.
- Se outro modelo responder no lugar do configurado, a tentativa falha. Versões do mesmo modelo são aceitas.

## 2. Plano atual

| PR | Entrega | Situação |
| --- | --- | --- |
| 1 | Documentação de acordo com o código | Concluído |
| 2 | Busca semântica | Concluído |
| 3 | Respostas com fontes | Concluído |
| 4 | Servidor MCP só de leitura | Implementado; aguardando merge |
| 5 | Fechamento e release | Planejado |

### PR 2: busca semântica

- [x] Gerar um vetor por avaliação e guardar no `pgvector`, com o modelo e a revisão usados.
- [x] Buscar as avaliações mais próximas de uma pergunta, sempre dentro de um restaurante.
- [x] Preparar a comparação com uma busca por palavras: dados, perguntas e cálculo ([detalhes](../evals/search/README.md)).
- [x] Rotular os itens, calcular acerto@5, MRR@5 e recall@5 e publicar o [resultado](../evals/search/REPORT.md).

**Pronto quando:** a busca funciona, nunca traz avaliação de outro restaurante e tem o resultado medido e publicado, seja qual for.

### PR 3: respostas com fontes

- [x] Responder uma pergunta por vez, sem histórico, usando só ferramentas de leitura já definidas, sem SQL gerado pelo modelo.
- [x] Conferir no servidor se cada avaliação citada foi mesmo recuperada naquela pergunta, e se os números estão nas fontes.
- [x] Mostrar o texto original do banco como fonte.
- [x] Preparar a avaliação: 40 perguntas, coleta, rotulagem e cálculo ([detalhes](../evals/answers/README.md)).
- [x] Coletar as respostas do Gemini às 40 perguntas.
- [x] Rotular as 64 afirmações, com sugestões de uma IA validadas por uma pessoa, e publicar o [resultado](../evals/answers/REPORT.md).

**Pronto quando:** uma citação que não foi recuperada é recusada, e há testes com tentativas de prompt injection.

### PR 4: servidor MCP só de leitura

- [x] Expor as quatro consultas a clientes MCP por stdio, com o restaurante definido ao iniciar.
- [x] Impedir a escrita com duas barreiras: transação `READ ONLY` e usuário do banco só com `SELECT`.
- [x] Preparar um banco de demonstração e o [passo a passo](MCP.md) para o Claude Code.

**Pronto quando:** nenhuma ferramenta cria, altera ou apaga dados, e os testes confirmam isso.

### PR 5: fechamento e release

- Resolver ou aceitar por escrito as pendências da próxima seção.
- Revisar a documentação e publicar a primeira versão.

## 3. Pendências conhecidas

Conferidas no código em 27/12/2026. As linhas podem mudar com novos commits.

| Pendência | Onde |
| --- | --- |
| Não há autenticação: qualquer cliente lê e importa dados de qualquer restaurante | [`review_imports.py:48`](../src/mesaiq/api/routes/review_imports.py#L48), [`reviews.py:118`](../src/mesaiq/api/routes/reviews.py#L118) |
| Não há rota para listar restaurantes | [`restaurants.py:43`](../src/mesaiq/api/routes/restaurants.py#L43) |
| A análise roda dentro da requisição, até 100 por vez, sem processo em segundo plano | [`review_analyses.py:38`](../src/mesaiq/api/routes/review_analyses.py#L38) |
| Se a cota do Gemini acabar, o lote continua e gasta uma tentativa de cada avaliação restante; não há espera nem nova tentativa automática | [`process_pending_reviews.py:88`](../src/mesaiq/application/use_cases/process_pending_reviews.py#L88) |
| O consumo de tokens é registrado nas respostas, mas não na análise | [`gemini_adapter.py:221`](../src/mesaiq/infrastructure/ai/gemini_adapter.py#L221) |
| O servidor não detecta uma afirmação que distorce a fonte citada | [`citation_verifier.py:33`](../src/mesaiq/application/services/citation_verifier.py#L33) |
| A geração de vetores roda dentro da requisição, até 500 por vez | [`semantic_search.py:90`](../src/mesaiq/api/routes/semantic_search.py#L90) |
| A busca compara a pergunta com todos os vetores do restaurante, e o desempenho não foi medido em volume | [`embedding_repository.py:92`](../src/mesaiq/infrastructure/database/repositories/embedding_repository.py#L92) |
| A importação roda dentro da requisição e carrega o arquivo inteiro na memória, até o limite configurado | [`review_imports.py:90`](../src/mesaiq/api/routes/review_imports.py#L90) |
| Os erros por linha do CSV só aparecem na resposta, até 50, e não ficam gravados | [`import_reviews.py:324`](../src/mesaiq/application/use_cases/import_reviews.py#L324), [`models.py:85`](../src/mesaiq/infrastructure/database/models.py#L85) |
| O tamanho do pool de conexões não é configurável | [`session.py:15`](../src/mesaiq/infrastructure/database/session.py#L15) |
| Os logs são texto simples, sem identificador da requisição | [`main.py:36`](../src/mesaiq/main.py#L36) |
| O endereço do banco de teste está fixo na configuração dos testes | [`conftest.py:10`](../tests/conftest.py#L10) |
| Não há `Dockerfile` da aplicação; o Compose sobe só o PostgreSQL | [`docker-compose.yml:1`](../docker-compose.yml#L1) |
| A qualidade não foi medida com avaliações reais nem em volume | [`REPORT.md`](../evals/REPORT.md) |

## 4. Fora da v1

Chatbot com histórico, painel de métricas e interface Gradio não serão feitos na v1. As decisões já tomadas ficam registradas na [arquitetura](ARCHITECTURE.md#3-fora-da-v1).

## 5. Nomes antigos

Os ADRs citam a numeração anterior das entregas:

| Nome antigo | Onde está agora |
| --- | --- |
| Entrega 4: embeddings e RAG | PR 2 |
| Entrega 5: chatbot e ferramentas | PR 3, uma pergunta por vez; o chatbot com histórico está fora da v1 |
| Entrega 6: Gradio e painel | Fora da v1 |
| Entrega 7: avaliação, qualidade e deploy | CI e medição da análise prontos; o restante, no PR 5 ou nas pendências |
