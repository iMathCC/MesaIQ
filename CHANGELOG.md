# Mudanças

## Não lançado

### Correções

- A API e a interface só respondem quando são chamadas pelos nomes desta máquina: `127.0.0.1`, `localhost` e `[::1]`. Antes, um site malicioso aberto no navegador podia apontar o próprio domínio para `127.0.0.1` e, como não há login, ler e gravar dados (*DNS rebinding*).
- O relatório, as estatísticas das respostas e do servidor MCP, a lista de avaliações e a fila de análise não levam mais vários segundos logo depois de uma carga grande. Com 10 mil avaliações reais, o p95 do relatório nesse momento caiu de 3,64 segundos para 72 ms ([medição](evals/real/REPORT.md)).

## 1.2.0 — 29/12/2026

Relatório "o que resolver primeiro", que mostra o que os clientes mais criticaram em cada mês, com as avaliações que comprovam. Continua sendo um projeto de portfólio, para uso local e com dados fictícios.

### O que entrou

- Relatório "o que resolver primeiro", na interface web e na API: as categorias mais criticadas de um mês, a comparação com o mês anterior e as avaliações que comprovam. Não usa IA para calcular nem para escrever, e herda os erros da análise de cada avaliação ([como funciona](docs/ARCHITECTURE.md#212-relatório-o-que-resolver-primeiro)).

### O que mudou

- A interface web tem duas abas: "O que resolver primeiro", que abre primeiro e funciona sem a chave do Gemini, e "Perguntar", a tela que já existia. O restaurante vale para as duas, e trocá-lo limpa a resposta anterior.
- O relatório foi testado com duas pessoas de fora da área de tecnologia. O critério foi cumprido, mas as duas acharam que um assunto sem mudança clara tinha melhorado, e o texto da tela foi corrigido ([resultado](evals/usability/REPORT.md)). Depois, uma pessoa nova acertou as cinco perguntas. São poucas pessoas.

### O que foi corrigido

- `MESAIQ_GEMINI_API_KEY` vazia ou só com espaços agora vale como chave ausente. Antes, a tela mostrava "Algo deu errado ao responder" em vez de dizer que faltava a chave.
- Os links dentro da página não a recarregam mais quando o endereço tem parâmetros, como `?__theme=dark`. Antes, a resposta exibida se perdia.

### Limites conhecidos

- A ordem do relatório é por frequência, não por gravidade, e a classificação das críticas, feita antes pela IA, pode errar.
- Higiene e limpeza não têm categoria própria: ficam em "Outras críticas", fora da ordem.
- Não há autenticação. Não exponha a API nem a interface na internet.

## 1.1.0 — 29/12/2026

Interface web e checagem do sentido das respostas. Continua sendo um projeto de portfólio, para uso local e com dados fictícios.

### O que entrou

- Interface web opcional em `/app`, com Gradio: uma pergunta por vez, com a resposta e as fontes lado a lado. Vem desligada; [como abrir](README.md#interface-web).
- Checagem do sentido das respostas: uma chamada separada ao Gemini, sem a pergunta, julga se as fontes citadas sustentam cada afirmação, e o servidor retira as que não são sustentadas, com um aviso. No teste, detectou 85.0% (34/40) das distorções e não barrou nenhuma das 40 afirmações fiéis ([relatório](evals/support/REPORT.md)). É a opinião de um modelo, por padrão o mesmo que escreve a resposta, e pode errar. Vem ligada; `MESAIQ_SUPPORT_CHECK_ENABLED=false` desliga.
- Se o Gemini não responder a uma chamada (HTTP 5xx ou falha de rede), ela é tentada mais uma vez, dentro dos mesmos 30 segundos. Recusas por cota ou chave e respostas inválidas não são repetidas.
- Demonstração: os restaurantes ganharam nomes de exibição, como "Cantina (fictícia)". Rodar `evals.demo` de novo corrige os nomes em um banco já criado, sem recriar os dados.

### O que mudou

- Cada resposta usa agora três chamadas ao Gemini e demora mais.
- Importação de CSV: a validação de cada linha e a gravação saíram do método principal. O comportamento é o mesmo, e novos testes conferem as mensagens, a ordem das checagens e as falhas.
- Dependabot: atualizações semanais das bibliotecas e das GitHub Actions, com as pequenas agrupadas.

### Limites conhecidos

- A checagem deixa passar parte das distorções: 6 de 40 no teste. Em outra medida, retirou 1 de 61 afirmações corretas. Ela não foi medida com ataques.
- Os 95.3% de afirmações sustentadas foram medidos na 1.0.0, sem a checagem.
- Não há autenticação. Não exponha a API nem a interface na internet.

## 1.0.0 — 27/12/2026

Primeira versão. É um projeto de portfólio, para uso local e com dados fictícios.

### O que entrou

- Importação de avaliações por CSV, sem duplicar e com registro de cada importação.
- Análise com o Gemini: sentimento, resumo e aspectos, com o trecho da avaliação que serve de evidência.
- Proteção para processamentos simultâneos e recuperação de análises abandonadas.
- Parada da análise quando o Gemini recusa por cota ou por causa da chave, sem gastar tentativas.
- Busca por significado com um modelo local e `pgvector`.
- Respostas a uma pergunta por vez, com números calculados em SQL e com fontes e números conferidos no servidor.
- Servidor MCP só de leitura, por stdio, com quatro consultas a um restaurante.
- Rotas para cadastrar, listar e ler restaurantes, e para listar avaliações.
- Medição da análise, da busca e das respostas com dados fictícios, com os dados e as contas no repositório.

### Limites conhecidos

- Não há autenticação. Não exponha a API na internet.
- As medições usam poucos casos, todos fictícios. Não garantem o mesmo com avaliações reais.
- A conferência das respostas não detecta uma afirmação que distorce a fonte citada, e não vale para o que um cliente MCP escrever.
- Importação, análise e geração de vetores rodam dentro da requisição.
- Não há chatbot com histórico, painel nem interface web.

A lista completa, com os motivos, está no [roadmap](docs/ROADMAP.md#3-pendências-aceitas-na-v1).
