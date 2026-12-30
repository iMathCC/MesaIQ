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
| Interface web opcional, com o relatório e uma pergunta por vez ([como abrir](../README.md#interface-web)) | Concluída |
| Relatório "o que resolver primeiro" ([como funciona](ARCHITECTURE.md#212-relatório-o-que-resolver-primeiro)) | Concluída |
| Checagem do sentido das respostas ([relatório](../evals/support/REPORT.md)) | Concluída |
| Medição da busca em 20 perguntas fictícias ([relatório](../evals/search/REPORT.md)) | Concluída |
| Medição da qualidade da análise em 50 avaliações fictícias ([relatório](../evals/REPORT.md)) | Concluída |

Como cada parte funciona está em [Implementado hoje](ARCHITECTURE.md#2-implementado-hoje).

### Decisões da análise com o LLM

- Uma falha isolada não é repetida na mesma execução.
- Uma recusa por cota ou por causa da chave para o lote, sem gastar tentativas, e a API diz o motivo.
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
| 4 | Servidor MCP só de leitura | Concluído |
| 5 | Fechamento e release | Concluído |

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

- [x] Parar a análise quando o Gemini recusa por cota ou por causa da chave.
- [x] Criar a rota que lista os restaurantes.
- [x] Aceitar por escrito as pendências da próxima seção.
- [x] Revisar a documentação e testar o README em um clone novo.
- [x] Criar a tag e publicar a release `v1.0.0`.

### 1.1.0: interface web e checagem do sentido

- [x] Criar a interface web opcional, com uma pergunta por vez ([decisão](adr/ADR-0002-gradio-presentation.md)).
- [x] Criar a checagem ([como funciona](ARCHITECTURE.md#checagem-do-sentido)).
- [x] Criar os pares de afirmações e escrever o [critério de aprovação](../evals/support/README.md) antes de qualquer chamada ao Gemini.
- [x] Rotular os 80 itens de teste sem ver o rótulo esperado.
- [x] Rodar o prompt nos itens de ajuste e [escolher uma versão](../evals/support/README.md#ajuste-em-dev).
- [x] Coletar o teste final uma vez, depois dos rótulos.
- [x] Publicar o [resultado](../evals/support/REPORT.md) e ligar a checagem por padrão, porque ela cumpriu o critério.
- [x] Tentar mais uma vez cada chamada das respostas que ficar sem resposta do Gemini.
- [x] Preparar a versão: GIF da interface, documentação e números de versão.
- [x] Criar a tag e publicar a release `v1.1.0`.

### 1.2.0: relatório "o que resolver primeiro"

- [x] Entrega 1: cálculo e API ([como funciona](ARCHITECTURE.md#212-relatório-o-que-resolver-primeiro)).
- [x] Entrega 2: tela, em uma aba da interface web ([decisão](adr/ADR-0002-gradio-presentation.md#7-abas-e-nenhum-gráfico-120)).
- [x] Entrega 3: [teste com pessoas](../evals/usability/REPORT.md), tela corrigida, documentação, imagens e números de versão.
- [x] Criar a tag e publicar a release `v1.2.0`.

### 1.3.0: busca e volume com avaliações reais

- [x] Entrega 1: preparo dos dados e [plano das medições](../evals/real/README.md), escrito antes de medir.
- [x] Entrega 2: [tempo e memória](../evals/real/REPORT.md) com até 30 mil avaliações. Com 10 mil, a busca cumpriu o critério de 1 segundo; o relatório não cumpriu logo depois da carga na rodada 1 e, com a correção, cumpriu na rodada 2.
- [ ] Entrega 3: qualidade da busca em 30 perguntas.
- [ ] Entrega 4: documentação e release.

Ponto reproduzido na entrega 2 e corrigido depois:

- [x] **Relatório lento logo depois de uma carga grande.** Com 30 mil avaliações fictícias, a mediana foi de 50,65 segundos antes de o PostgreSQL atualizar as estatísticas das tabelas e de 0,15 segundo depois. A mesma causa afetava as estatísticas usadas nas respostas e no servidor MCP, a lista de avaliações e a fila de análise. A [correção](../evals/real/volume_notes.md) está feita, e a [medição inteira foi repetida](../evals/real/REPORT.md): com as avaliações fictícias e ainda sem estatísticas, a mediana foi de 0,17 segundo. Com 10 mil avaliações reais, o p95 logo depois da carga caiu de 3,64 segundos para 72 ms. O custo: com as estatísticas em dia, o relatório ficou um pouco mais lento, até 0,14 segundo de p95 com 30 mil.

## 3. Pendências aceitas na v1

Todas foram **aceitas na v1**: são limites conhecidos, não correções prometidas. As linhas foram conferidas em 28/12/2026 e podem mudar com novos commits.

| Pendência aceita na v1 | Onde | Motivo | O que faria mudar de ideia |
| --- | --- | --- | --- |
| Não há autenticação: qualquer cliente lê e importa dados de qualquer restaurante. **O projeto é só para uso local** | [`review_imports.py:48`](../src/mesaiq/api/routes/review_imports.py#L48), [`reviews.py:118`](../src/mesaiq/api/routes/reviews.py#L118) | A v1 é uma demonstração em uma máquina, com dados fictícios | Expor a API em uma rede, ter mais de um usuário ou usar dados reais |
| A análise roda dentro da requisição, até 100 avaliações por vez, sem processo em segundo plano | [`review_analyses.py:52`](../src/mesaiq/api/routes/review_analyses.py#L52) | Os lotes são pequenos, e o que já foi analisado fica salvo se a requisição cair | Lotes que passem do tempo limite do cliente ou precisem rodar sozinhos |
| Quando a cota do Gemini volta, o processamento não é retomado sozinho | [`process_pending_reviews.py`](../src/mesaiq/application/use_cases/process_pending_reviews.py) | O lote para sem gastar tentativas, e basta repetir o comando | A criação de um processo em segundo plano |
| O consumo de tokens é registrado nas respostas, mas não na análise | [`gemini_adapter.py:311`](../src/mesaiq/infrastructure/ai/gemini_adapter.py#L311) | O painel do Google já mostra o consumo, e o volume é pequeno | Usar o nível pago ou precisar do custo por restaurante |
| Parte das distorções ainda passa: no teste, a checagem não detectou 6 de 40, sobretudo ressalvas omitidas, sujeitos trocados e generalizações. Ela também retirou 1 de 61 afirmações corretas, e não foi medida com ataques. Se o Gemini não responder, a resposta sai sem essa checagem, com um aviso | [`support_checker.py`](../src/mesaiq/application/services/support_checker.py) | É a opinião de um modelo, por padrão o mesmo que escreve a resposta: ele erra nos dois sentidos e pode repetir o próprio erro ([relatório](../evals/support/REPORT.md)); a fonte original aparece junto para quem lê conferir | Uso em decisões sem leitura humana, ou um modelo gratuito que erre menos nos mesmos testes |
| A geração de vetores roda dentro da requisição, até 500 por vez | [`semantic_search.py:90`](../src/mesaiq/api/routes/semantic_search.py#L90) | O modelo é local, e cada lote de 16 é salvo e pode ser retomado | A criação de um processo em segundo plano |
| A busca compara a pergunta com todos os vetores do restaurante, então fica mais lenta conforme eles aumentam. Com 30 mil, o p95 foi de até 0,32 segundo na rodada 1 e 0,23 na rodada 2 ([medição](../evals/real/REPORT.md)) | [`embedding_repository.py:92`](../src/mesaiq/infrastructure/database/repositories/embedding_repository.py#L92) | A comparação exata não perde resultados e atende às centenas de avaliações da demonstração | Mais avaliações do que as medidas ou um p95 acima de 1 segundo |
| A importação roda dentro da requisição e carrega o arquivo inteiro na memória, até o limite configurado | [`review_imports.py:90`](../src/mesaiq/api/routes/review_imports.py#L90) | O limite de tamanho protege a memória no uso local | Arquivos acima do limite ou várias importações ao mesmo tempo |
| Os erros por linha do CSV só aparecem na resposta, até 50, e não ficam gravados | [`import_reviews.py:212`](../src/mesaiq/application/use_cases/import_reviews.py#L212), [`models.py:85`](../src/mesaiq/infrastructure/database/models.py#L85) | Quem importa vê os erros na hora, e os totais ficam gravados | Precisar consultar os erros depois; exige uma migration |
| O tamanho do pool de conexões não é configurável | [`session.py:15`](../src/mesaiq/infrastructure/database/session.py#L15) | O padrão do SQLAlchemy basta para uma pessoa | Uso simultâneo que esgote as conexões |
| Os logs são texto simples, sem identificador da requisição | [`main.py:46`](../src/mesaiq/main.py#L46) | Com uma pessoa e um processo, a ordem dos logs basta | Rodar em um servidor ou com várias pessoas ao mesmo tempo |
| O endereço do banco de teste está fixo na configuração dos testes | [`conftest.py:10`](../tests/conftest.py#L10) | É um endereço local com senha pública de exemplo, e os testes de integração usam `MESAIQ_TEST_DATABASE_URL` | Testes que precisem conectar a outro endereço por essa constante |
| Não há `Dockerfile` da aplicação; o Compose sobe só o PostgreSQL | [`docker-compose.yml:1`](../docker-compose.yml#L1) | O uv já prepara o ambiente, e não há implantação prevista | Publicar em um servidor |
| Só dá para editar ou apagar um restaurante pelo banco | [`restaurants.py`](../src/mesaiq/api/routes/restaurants.py) | Não faz falta para importar, analisar e consultar | Uso contínuo com dados que mudam ou precisam ser apagados |
| A qualidade não foi medida com avaliações reais; só o tempo foi | [`REPORT.md`](../evals/REPORT.md) | Não há dados reais com autorização de uso | Conseguir avaliações reais que possam ser usadas e rotuladas |

## 4. Fora da v1

Chatbot com histórico e painel de métricas não serão feitos na v1. As decisões já tomadas ficam registradas na [arquitetura](ARCHITECTURE.md#3-fora-da-v1).

### Ideias futuras

Sem promessa nem data:

- **Categoria própria para higiene e limpeza.** Hoje essas críticas ficam em "outros", fora da ordem do relatório, e as duas primeiras pessoas do [teste da tela](../evals/usability/REPORT.md) as acharam mais importantes do que a ordem sugere. Exige mudar o prompt da análise, criar uma migration e medir de novo.

## 5. Nomes antigos

Os ADRs citam a numeração anterior das entregas:

| Nome antigo | Onde está agora |
| --- | --- |
| Entrega 4: embeddings e RAG | PR 2 |
| Entrega 5: chatbot e ferramentas | PR 3, uma pergunta por vez; o chatbot com histórico está fora da v1 |
| Entrega 6: Gradio e painel | Interface de uma pergunta por vez, na 1.1.0; o painel está fora da v1 |
| Entrega 7: avaliação, qualidade e deploy | CI e medições prontos; a implantação está nas pendências aceitas |
