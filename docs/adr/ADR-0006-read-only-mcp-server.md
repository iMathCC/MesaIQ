# ADR-0006: Servidor MCP só de leitura, por stdio

**Data:** 2026-12-27  
**Status:** Aceito, implementado  
**Decisor:** Desenvolvedor do Projeto (Estudante de Ciência da Computação)  

## Contexto

Um cliente MCP, como o Claude Code, pode consultar o MesaIQ durante uma conversa. Nesse caso quem escreve a resposta é o modelo do cliente, que o MesaIQ não controla. A API não tem autenticação.

## Decisão

- **Quatro consultas, sem resposta pronta.** As ferramentas são as mesmas que o assistente da API usa, com os mesmos schemas: `get_review_metrics`, `get_top_issues`, `search_reviews` e `get_review_details`. O Gemini não é chamado.
- **Só stdio.** O cliente inicia o processo e fala com ele pela entrada e saída padrão. Nenhuma porta é aberta.
- **Um restaurante por processo.** Vem de `--restaurant-id` e nenhuma ferramenta o aceita como argumento.
- **Usuário do banco só com `SELECT`, obrigatório.** O servidor se recusa a iniciar com outro. Além disso, toda transação é `READ ONLY`. São duas barreiras independentes.
- **SDK oficial `mcp` 2.x**, com a versão fixada no `uv.lock`. É usado o servidor de baixo nível, que publica os schemas da aplicação em vez de criar outros.

## Alternativas consideradas

- **Expor a resposta pronta da API:** gastaria cota do Gemini, mandaria os dados a mais um serviço e poria um modelo para resumir outro.
- **HTTP:** exigiria autenticação e conferência de origem, sem vantagem para uso local.
- **Só a transação `READ ONLY`:** um erro no código a desligaria. A permissão no banco continua valendo.
- **Só a marca `readOnlyHint`:** é uma dica para o cliente e não impede nada.

## Consequências

- Os dados consultados vão para o modelo do cliente e para a empresa que o oferece.
- A conferência de citações da API **não vale** para o que esse modelo escrever.
- O cliente pode ter outras ferramentas, como o terminal, que o MesaIQ não controla. O restaurante fixo limita as ferramentas do servidor, não quem pode mudar a configuração ou usar a máquina.
- É preciso criar o usuário do banco antes, com `mesaiq-mcp-role`.
- Cada processo carrega a sua cópia do modelo de busca, na primeira busca.
