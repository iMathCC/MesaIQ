# Arquitetura do MesaIQ

Este documento separa o que o código faz hoje ([parte 2](#2-implementado-hoje)) do que ficou fora da v1 ([parte 3](#3-fora-da-v1)). O andamento está no [roadmap](ROADMAP.md) e o motivo das escolhas está nos [ADRs](#4-decisões-registradas).

## 1. Princípios

O MesaIQ é um **monólito modular** com portas e adaptadores: um só processo e um só repositório, com camadas separadas.

| Camada | Pasta | Responsabilidade | Pode depender de |
| --- | --- | --- | --- |
| Domínio | `src/mesaiq/domain/` | Entidades, enums, exceções e regras invariantes | Só da biblioteca padrão do Python |
| Aplicação | `src/mesaiq/application/` | Casos de uso, DTOs, portas (`Protocol`) e serviços | Domínio e Pydantic |
| Infraestrutura | `src/mesaiq/infrastructure/` | Banco, cliente do Gemini, modelo de embeddings e leitor de CSV | Aplicação, domínio e bibliotecas externas |
| Apresentação | `src/mesaiq/api/`, `src/mesaiq/mcp/` e `src/mesaiq/presentation/` | Rotas REST, servidor MCP, interface web e montagem das dependências | Aplicação |

- Rotas não criam repositórios nem clientes. Só `api/dependencies.py` monta os adaptadores usados pelas rotas e pela interface; `main.py` monta os da inicialização, e `mcp/cli.py`, os do servidor MCP.
- Os modelos SQLAlchemy ficam na infraestrutura e não têm regra de negócio. Os repositórios convertem entre eles e as entidades do domínio.
- O `google-genai` só pode ser importado em `infrastructure/ai/gemini_adapter.py`; `fastembed` e `huggingface-hub`, em `infrastructure/ai/local_embedding_adapter.py`.

## 2. Implementado hoje

### 2.1 Componentes

```mermaid
flowchart LR
    C[Cliente HTTP] --> API[Rotas FastAPI]
    API --> UC[Casos de uso]
    M[Cliente MCP] --> MCP[Servidor MCP, stdio]
    MCP --> UC
    UC --> DOM[Domínio]
    UC --> P[Portas]
    DB[Repositórios SQLAlchemy] -. implementa .-> P
    CSV[Leitor de CSV] -. implementa .-> P
    GEM[Adaptadores do Gemini] -. implementa .-> P
    EMB[LocalEmbeddingAdapter] -. implementa .-> P
    DB --> PG[(PostgreSQL)]
    GEM --> G[API do Gemini]
```

| Rota | Caso de uso |
| --- | --- |
| `GET /api/v1/health` | Nenhum: informa que o processo está de pé |
| `GET /api/v1/health/ready` | Nenhum: confere a conexão com o banco |
| `POST /api/v1/restaurants` | `CreateRestaurantUseCase` |
| `GET /api/v1/restaurants` | `ListRestaurantsUseCase` |
| `GET /api/v1/restaurants/{restaurant_id}` | `GetRestaurantUseCase` |
| `POST /api/v1/restaurants/{restaurant_id}/reviews/imports` | `ImportReviewsUseCase` |
| `GET /api/v1/restaurants/{restaurant_id}/reviews/imports/{job_id}` | `GetImportJobUseCase` |
| `GET /api/v1/restaurants/{restaurant_id}/reviews` | `ListReviewsUseCase` |
| `POST /api/v1/restaurants/{restaurant_id}/analyses/process` | `ProcessPendingReviewsUseCase` |
| `POST /api/v1/restaurants/{restaurant_id}/embeddings/generate` | `GenerateEmbeddingsUseCase` |
| `POST /api/v1/restaurants/{restaurant_id}/reviews/search` | `SearchReviewsUseCase` |
| `POST /api/v1/restaurants/{restaurant_id}/answers` | `AnswerQuestionUseCase` |
| `GET /api/v1/restaurants/{restaurant_id}/priorities` | `GetPrioritiesUseCase` |
| `GET /api/v1/restaurants/{restaurant_id}/priorities/months` | `ListReportMonthsUseCase` |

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

**Resultado atrasado é descartado.** Cada reserva gera um `attempt_id`. O sucesso, a falha e a devolução são gravados por um `UPDATE` que exige o mesmo `attempt_id` e o status `PROCESSING`. Se nenhuma linha mudar, a tentativa perdeu a reserva e o resultado é ignorado.

**Recusa por cota ou chave.** O lote para na primeira recusa, e `stop_reason` diz o motivo. Pelo mesmo `UPDATE` condicional, a análise em curso volta para `PENDING` sem gastar a tentativa. As avaliações restantes não são tocadas. Dois processamentos simultâneos param cada um na sua própria recusa. Outras falhas, como um HTTP 503, viram `FAILED` e o lote continua.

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

### 2.7 Respostas com fontes

Uma pergunta por vez, sem histórico. São três chamadas ao Gemini e uma só rodada de consultas:

1. O modelo recebe a pergunta e escolhe de 1 a 3 consultas. Ele não vê nenhum dado.
2. O servidor valida todas antes de rodar qualquer uma, e as executa no restaurante da rota.
3. O modelo recebe os resultados e escreve a resposta, sem nenhuma ferramenta disponível.
4. O `CitationVerifierService` confere a resposta. Se algo estiver errado, ela é recusada inteira.
5. O modelo julga se as fontes sustentam o sentido de cada afirmação, e o servidor retira as não sustentadas. Dá para [desligar](#checagem-do-sentido).

| Ferramenta | Função |
| --- | --- |
| `get_review_metrics` | Contagens, nota média e distribuição por nota e sentimento, com período opcional |
| `get_top_issues` | Aspectos mais criticados. Cada avaliação conta uma vez por aspecto |
| `search_reviews` | Busca semântica, até 10 avaliações |
| `get_review_details` | Uma avaliação, por `review_id` ou pelo par `source_system` e `external_id`, nunca uma mistura |

O modelo não gera SQL. Uma ferramenta desconhecida, um argumento inválido, mais de 3 consultas ou um `restaurant_id` enviado por ele recusam a resposta. As métricas usam só análises concluídas da configuração ativa e informam quantas avaliações entraram na conta. Os dias dos períodos são em UTC.

**Conferência.** Cada afirmação precisa citar avaliações ou métricas recuperadas naquela pergunta e naquele restaurante. Os números e as datas do texto precisam estar nas fontes citadas pela mesma afirmação:

- lê `4,5`, `4.5`, `1.234`, porcentagens, notas ("nota 2", "duas estrelas"), números por extenso, "metade", dúzias, "mil", "milhões" e "bilhões";
- porcentagens podem ser arredondadas; médias também, com ao menos uma casa; contagens, não;
- em afirmação que cita métrica, o período escrito precisa ser o período inteiro da métrica que sustenta o número. Um mês sem ano usa o ano da métrica. Períodos relativos ("mês passado"), vagos ("fim de agosto") ou mais de um período recusam a resposta;
- links, domínios e e-mails recusam a resposta, mesmo que estejam na avaliação. O texto original continua na fonte;
- a nota de uma avaliação só vale como nota, não como quantidade.

**O que a conferência não cobre:**

- se a fonte sustenta o sentido da afirmação. "Não há críticas", citando uma avaliação real, passa. A checagem do sentido, abaixo, tenta cobrir isso, com erros;
- "um" e "uma" sozinhos, "nenhum", ordinais, frações como "um terço" e termos vagos como "vários" ou "a maioria";
- recortes que não são datas, como "à noite" ou "no delivery", ao lado de um número geral;
- endereços disfarçados, como "loja ponto com", e perfis de redes sociais;
- um número certo com o significado errado, como uma média igual a uma contagem citada.

**Formato.** O modelo recebe os valores já em formato brasileiro ("3,16", "41,11%", "26") e os copia. Se o texto não disser o período de uma métrica, ele aparece junto dela na API, em `period`.

**Sem dados.** O modelo responde `no_data` quando as avaliações não tratam do assunto, e a mensagem mostrada é fixa. Se todas as consultas voltarem vazias, a segunda chamada não acontece. Um total igual a zero é um resultado, não falta de dados. `warnings` avisa quando há avaliações sem análise ou sem vetor que as consultas usadas não enxergam.

**Falhas.** O limite é de 30 segundos para a resposta inteira. Cada uma das três chamadas ao Gemini tem uma única nova tentativa, só se ficar sem resposta (HTTP 5xx ou falha de rede), depois de 1 segundo e se ainda sobrarem ao menos 3 segundos. Uma recusa por cota ou chave, ou uma resposta recebida, mesmo inválida, nunca é repetida. A regra está em [`model_call.py`](../src/mesaiq/application/services/model_call.py). O carregamento do modelo de busca, no primeiro uso, entra nesse tempo; o cálculo em andamento na thread local não é interrompido. Fora a checagem do sentido, nunca há resposta parcial:

| Situação | HTTP |
| --- | --- |
| Resposta ou consulta do modelo recusada | 502 |
| Cota, chave ou Gemini indisponível; modelo de busca indisponível | 503 |
| Tempo esgotado | 504 |

Nenhuma transação fica aberta durante as chamadas ao Gemini.

#### Checagem do sentido

Vem ligada; `MESAIQ_SUPPORT_CHECK_ENABLED=false` desliga. Uma terceira chamada ao Gemini julga se as fontes sustentam cada afirmação que passou na conferência. Ela foi ligada depois de [cumprir o critério](../evals/support/REPORT.md) escrito antes da medição.

- Recebe todas as afirmações de uma vez, cada uma só com as fontes que cita, como JSON. Não recebe a pergunta nem as outras fontes, e não tem ferramentas.
- Devolve, por afirmação, se é sustentada e o tipo de desvio, de uma lista fechada de sete. Antes disso, anota o trecho, o assunto e o grau da fonte e da afirmação, para comparar antes de julgar. Essas anotações são texto não confiável: são cortadas em 200 caracteres e nunca vão para a tela, a API ou o log.
- O servidor exige exatamente um veredito por afirmação.
- Uma afirmação não sustentada é retirada, e `warnings` diz quantas saíram. Se todas saírem, a resposta é recusada com 502, e não vira `no_data`.
- Se a checagem falhar por erro, tempo ou formato, a resposta aparece com o aviso "O sentido das afirmações não foi conferido." O limite de 30 segundos continua valendo para tudo.
- O modelo é o mesmo das respostas, a menos que `MESAIQ_SUPPORT_CHECK_MODEL_NAME` diga outro. O prompt é o `support-v2`.

É a opinião de um modelo, não uma prova. Por padrão é o mesmo modelo que escreveu a resposta, em uma chamada separada, então ele pode repetir o próprio erro. Também pode deixar passar uma distorção, retirar uma afirmação correta ou ser enganado por uma avaliação maliciosa. No [teste final](../evals/support/REPORT.md), deixou passar 6 de 40 distorções, sobretudo ressalvas omitidas, sujeitos trocados e generalizações; em outra medida, retirou 1 de 61 afirmações corretas. Com ela ligada, a ausência de aviso quer dizer que a checagem rodou, não que a resposta está certa. O servidor MCP não a usa.

### 2.8 Segurança

Nenhuma destas medidas torna o sistema imune a prompt injection; elas se somam:

- o texto da avaliação vai separado das instruções do sistema e é tratado como dado não confiável;
- a resposta só é aceita se respeitar o schema;
- cada `evidence` precisa existir no texto da avaliação, ignorando só maiúsculas, espaços e forma Unicode. Se uma não existir, a análise inteira falha. Isso não prova que o trecho sustenta a classificação;
- `error_summary` não guarda SQL, mensagens do banco nem mensagens do Google, que podem conter o texto da avaliação;
- a pergunta e as avaliações vão ao Gemini como JSON, separadas das instruções, e nenhuma ferramenta existe depois que ele lê as avaliações;
- o log de cada resposta tem só ferramentas, novas tentativas, duração, tokens, status e código do erro. O da checagem do sentido tem também contagens e tipos de desvio;
- a chave do Gemini e a URL do banco são `SecretStr`, lidas de variáveis `MESAIQ_*`.

Uma avaliação maliciosa ainda pode distorcer o texto da resposta, esconder críticas ou provocar um `no_data` falso. A checagem do sentido pode perceber parte disso, mas não foi medida com ataques e também pode ser enganada. As fontes exibidas ajudam quem lê a conferir.

**Dados enviados ao Google.** A análise envia o texto das avaliações. As respostas enviam a pergunta e as avaliações recuperadas. A checagem do sentido envia as afirmações e as fontes citadas. No nível gratuito, o Google pode usar esse conteúdo para melhorar produtos, com leitura por pessoas ([termos](https://ai.google.dev/gemini-api/terms)). Não use dados reais nele.

A API **não tem autenticação**: quem a acessa pode ler e importar dados de qualquer restaurante.

**Nome do servidor.** A API e a interface recusam, com HTTP 400, qualquer cabeçalho `Host` que não seja `127.0.0.1`, `localhost` ou `[::1]`. Isso impede que um site aberto no navegador aponte o próprio domínio para esta máquina e use a API (*DNS rebinding*). Não substitui um login: um programa local ou alguém com acesso à porta pode enviar o nome certo.

### 2.9 Avaliação de qualidade

A pasta `evals/` mede a análise com avaliações rotuladas, usando o adaptador e as verificações reais, sem banco. A coleta chama o Gemini; o cálculo não. Resultados e limites estão no [relatório](../evals/REPORT.md).

A pasta [`evals/search`](../evals/search/README.md) compara a busca semântica com a busca textual do PostgreSQL em 20 perguntas rotuladas às cegas. A similaridade não separou as perguntas com e sem resposta, então não serve sozinha para decidir se há dados sobre um assunto. Resultados e limites estão no [relatório](../evals/search/REPORT.md).

A pasta [`evals/answers`](../evals/answers/README.md) avalia as respostas com fontes em 40 perguntas. Os rótulos foram sugeridos por uma IA e validados por uma pessoa que viu as sugestões antes de decidir, o que favorece a concordância e não equivale a uma rotulagem humana independente. Resultados e limites estão no [relatório](../evals/answers/REPORT.md).

### 2.10 Servidor MCP só de leitura

O comando `mesaiq-mcp` é outra entrada para a aplicação, por stdio. O [guia](MCP.md) mostra o uso, e o [ADR-0006](adr/ADR-0006-read-only-mcp-server.md), as decisões.

- **Ferramentas.** As quatro da [seção 2.7](#27-respostas-com-fontes), com os mesmos schemas e a mesma validação. `RunReadToolUseCase` executa uma por vez, sem chamar o Gemini.
- **Restaurante.** Vem de `--restaurant-id` e é conferido ao iniciar. Nenhuma ferramenta o aceita, e argumentos desconhecidos são recusados.
- **Resultado.** Números, período, avaliações consideradas, cobertura e avisos. O texto do cliente vai em `untrusted_customer_text`, até 2.000 caracteres, com `text_truncated` e `original_text_length`.
- **Limites.** 30 s por ferramenta e 10 s por comando SQL. Se a primeira busca passar do limite enquanto o modelo carrega, a próxima o encontra carregado.
- **Falhas.** O cliente recebe uma mensagem fixa e o servidor continua. Ao iniciar, porém, o banco precisa estar no ar, porque as conferências dependem dele.
- **Logs.** Só em stderr, com ferramenta, situação e duração. As mensagens das bibliotecas são ocultadas, porque podem citar argumentos ou SQL.

| Barreira contra escrita | Onde |
| --- | --- |
| Toda transação é `READ ONLY` | `create_read_only_engine`, em `infrastructure/database/read_only.py` |
| Usuário próprio, com `SELECT` em 5 tabelas | `mesaiq-mcp-role`, em `infrastructure/database/read_only_role.py` |
| Recusa de iniciar com superusuário, dono, membro de outro papel ou quem possa escrever ou criar | `ensure_read_only_user` |

A marca `readOnlyHint` das ferramentas é só uma dica para o cliente. A conexão vem de `MESAIQ_MCP_DATABASE_URL`; a da API não é usada no lugar dela.

**O que não é garantido:**

- Os dados vão para o modelo do cliente e para a empresa que o oferece.
- A conferência de citações não vale para o que esse modelo escrever.
- Marcar o texto como não confiável não impede que o modelo obedeça a ele, nem que use outras ferramentas do cliente, como o terminal.
- As conferências do usuário são feitas ao iniciar. Uma permissão dada depois só é barrada pela transação `READ ONLY`.
- O usuário pode se conectar a outros bancos do mesmo servidor PostgreSQL, como qualquer usuário, mas não recebe permissão nas tabelas deles.

### 2.11 Interface web

Página opcional em `/app`, com Gradio Blocks, no mesmo processo da API. Precisa do extra `ui` e de `MESAIQ_UI_ENABLED=true`; sem um dos dois, só a API é servida. O restaurante escolhido no topo vale para as duas abas:

| Aba | O que faz | Casos de uso | Precisa da chave do Gemini |
| --- | --- | --- | --- |
| O que resolver primeiro, a que abre | Mostra o [relatório](#212-relatório-o-que-resolver-primeiro) do mês | `GetPrioritiesUseCase` e `ListReportMonthsUseCase` | Não |
| Perguntar | Responde uma pergunta por vez, com a mesma [conferência](#27-respostas-com-fontes) da API | `AnswerQuestionUseCase` | Sim |

| Arquivo em `presentation/` | Papel |
| --- | --- |
| `formatting.py` | Transforma a resposta ou o erro em HTML. Funções puras, sem Gradio |
| `report.py` | Transforma o relatório em HTML, com frases fixas. Funções puras, sem Gradio |
| `app.py` | Monta a tela e os eventos |
| `route_filter.py` | Responde 404 às rotas do Gradio que a tela não usa |

- **Textos não confiáveis:** as avaliações e o texto do modelo passam por `escape` e aparecem como foram escritos, sem HTML nem Markdown.
- **Privacidade:** sem telemetria, sem histórico de execuções no navegador e sem fontes baixadas da internet. A pergunta não é gravada nem vai para o log.
- **Trocas rápidas:** os relatórios podem chegar fora de ordem. Cada um volta com o restaurante e o mês pedidos, e o navegador só o mostra se eles ainda forem os escolhidos. Trocar o restaurante limpa a resposta da aba Perguntar, e ele fica travado enquanto uma pergunta é respondida.
- **Tendência em palavras simples:** a conclusão vem antes dos números do mês anterior: "Piorou", "Melhorou" ou, sem mudança clara, "Não dá para dizer que melhorou", com o motivo. A comparação é de porcentagens. Se a contagem não for para o mesmo lado, o texto fala em "parcela de críticas". No [teste com pessoas](../evals/usability/REPORT.md), as duas viram os números e concluíram que a comida tinha melhorado.
- **Outras críticas:** ficam sem comparação na tela, porque os assuntos mudam de um mês para o outro; a API continua devolvendo os dois meses. Um link logo depois da frase de abertura leva até elas.
- **Números da medição:** a aba do relatório só cita o teste de `evals/REPORT.md` se a configuração ativa for a que foi medida. Um teste compara os dois.
- **Rotas abertas em `/app`:** `/`, `/theme.css`, `/assets/*`, `/static/js/iframeResizer.contentWindow.min.js`, `/gradio_api/queue/join` e `/gradio_api/queue/data`.

### 2.12 Relatório "o que resolver primeiro"

Para um restaurante e um mês, diz quais categorias recebem mais críticas, se cada uma subiu ou caiu e quais avaliações comprovam. Aparece na [interface web](#211-interface-web) e na API ([exemplo](API.md#ver-o-que-resolver-primeiro)). Nenhum texto é escrito por IA: as contagens e porcentagens saem do SQL, a tendência, de uma fórmula, e os avisos são frases fixas. O que vem da IA é a análise já gravada de cada avaliação.

**O que conta.** Só análises concluídas da configuração ativa. Cada avaliação conta uma vez por categoria, mesmo com vários aspectos negativos dela. Os meses são os do calendário, em UTC, e a comparação é sempre com o mês imediatamente anterior, mesmo vazio.

**Ordem.** Mais avaliações com crítica; no empate, a menor nota média delas; depois, a ordem fixa de `AspectCategory`. Ela mede frequência, não gravidade: na demonstração, uma avaliação que cita uma barata está em `other`, fora da ordem. Leia também `other`, que fica à parte porque mistura assuntos e foi a pior categoria na medição.

**Provas.** Primeiro a menor nota, depois a mais recente, depois o id. O texto do cliente volta como foi escrito, e quem o exibir precisa escapá-lo, como faz a interface.

**Tendência.** Está em [`trend.py`](../src/mesaiq/application/services/trend.py). Compara a proporção de avaliações analisadas que criticam a categoria nos dois meses, pelo intervalo de 95% da diferença: método de Newcombe, com limites de Wilson e sem correção de continuidade.

- São até seis comparações por relatório. Mesmo que nada tenha mudado, alguma pode parecer mudança por acaso.
- "Sem mudança clara" quer dizer que os dados não bastam para afirmar uma mudança, não que ficou igual.
- A tendência não explica a causa.
- Com menos de 20 avaliações analisadas em um dos meses, não há comparação.

**Sem análise.** As avaliações sem análise ficam fora da conta, e o aviso diz quantas são em cada mês. Se nada foi analisado no mês, a lista de categorias sem crítica fica vazia, para não parecer um bom resultado.

**Mesmo retrato do banco.** O relatório faz algumas consultas em uma só transação `REPEATABLE READ`. Todas enxergam o banco como estava na primeira, então uma importação ou análise concluída no meio não separa os números das provas. É mais simples do que juntar meses, contagens e provas em uma consulta só. O nível vale apenas para essa transação: o resto do sistema continua em `READ COMMITTED`, do qual a [reserva das análises](#24-análise-com-o-llm) depende.

#### Erros que o relatório herda

A conta é exata, mas a classificação não. Na [medição da análise](../evals/REPORT.md#por-categoria-e-sentimento), com 50 avaliações fictícias, as críticas de cada categoria ficaram assim:

| Categoria | Certas entre as apontadas | Encontradas entre as que existiam |
| --- | --- | --- |
| Comida | 11 de 11 | 11 de 11 |
| Entrega | 3 de 3 | 3 de 4 |
| Embalagem | 2 de 2 | 2 de 3 |
| Atendimento | 6 de 9 | 6 de 10 |
| Preço | 3 de 4 | 3 de 4 |
| Outro | 2 de 4 | 2 de 10 |

- São poucos casos por categoria: servem de indício, não de taxa de erro.
- Críticas de 6 avaliações que ficaram sem resposta do Gemini contam como não encontradas.
- Em vários casos, o modelo classificou a espera como atendimento, e não como outro. Isso pode inflar o atendimento no relatório.
- As análises do banco de demonstração são fixas, escritas por IA, e não saíram dessa medição. Os números acima não dizem quanto elas acertam.

## 3. Fora da v1

**Nada desta parte existe no código.** Não serão feitos na v1. As decisões ficam registradas para uma versão futura:

- Chatbot com histórico, em `chat_sessions` e `chat_messages`.
- Painel com métricas calculadas em SQL.

## 4. Decisões registradas

| ADR | Decisão | Situação no código |
| --- | --- | --- |
| [0001](adr/ADR-0001-modular-monolith.md) | Monólito modular | Implementado |
| [0002](adr/ADR-0002-gradio-presentation.md) | Interface em Gradio | Implementado, opcional e sem painel |
| [0003](adr/ADR-0003-postgresql-pgvector.md) | PostgreSQL com pgvector | Implementado |
| [0004](adr/ADR-0004-ai-provider-abstraction.md) | Provedores de IA atrás de portas | Implementado |
| [0005](adr/ADR-0005-local-embeddings-fastembed.md) | Embeddings locais com fastembed | Implementado |
| [0006](adr/ADR-0006-read-only-mcp-server.md) | Servidor MCP só de leitura, por stdio | Implementado |
