# Servidor MCP

Permite que um cliente MCP, como o Claude Code, consulte as avaliações de um restaurante, sem alterar nada. As decisões estão no [ADR-0006](adr/ADR-0006-read-only-mcp-server.md).

## Antes de usar

- **Os dados saem do MesaIQ.** O que as ferramentas devolvem vai para o modelo do cliente e para a empresa que o oferece. Use só dados que possam ir para lá.
- **A resposta não é conferida.** A conferência de citações da API não vale para o que o modelo do cliente escrever.
- **O cliente pode ter outras ferramentas**, como o terminal, que o MesaIQ não controla. Uma avaliação maliciosa pode tentar usá-las. Leia cada pedido de permissão antes de aceitar.

## Demonstração no WSL

Usa um banco separado, `mesaiq_demo`, só com as avaliações fictícias do projeto. É preciso ter Docker, [uv](https://docs.astral.sh/uv/) e Claude Code instalados no WSL. Rode os passos 1 a 3 na pasta do projeto.

1. **Prepare o projeto e o PostgreSQL.** O `cp -n` não troca um `.env` que já exista.

   ```bash
   uv sync
   cp -n .env.example .env
   docker compose up -d --wait
   ```

2. **Crie o banco com os dados.** Na primeira vez, baixa cerca de 490 MB do modelo de busca. Pode ser repetido sem duplicar.

   ```bash
   uv run python -m evals.demo --database mesaiq_demo
   ```

3. **Crie o usuário só de leitura.** A senha é gerada e guardada em `~/.config/mesaiq/mesaiq_demo.env`, que só você pode ler. Ela não aparece na tela.

   ```bash
   uv run mesaiq-mcp-role --database mesaiq_demo
   ```

4. **Registre no Claude Code, a partir de uma pasta vazia.** Assim ele não vê os arquivos do projeto e responde só com as ferramentas. O registro vale só para essa pasta.

   ```bash
   MESAIQ="$PWD"
   mkdir -p ~/mesaiq-demo && cd ~/mesaiq-demo
   claude mcp add --transport stdio mesaiq-demo -- \
     "$MESAIQ/.venv/bin/mesaiq-mcp" \
     --restaurant-id e98c7e23-cc37-5840-b703-93b511d1c020 \
     --env-file "$HOME/.config/mesaiq/mesaiq_demo.env"
   ```

   O identificador é o da `cantina`, sempre o mesmo. O passo 2 mostra os três.

5. **Confira.** `mesaiq-demo` deve aparecer como `Connected`.

   ```bash
   claude mcp list
   ```

6. **Pergunte.** Abra o `claude` nessa mesma pasta e aceite o uso das ferramentas `mesaiq-demo`.

   | Pergunta | O que os dados dizem |
   | --- | --- |
   | Qual foi a nota média em agosto de 2026, e quantas avaliações entraram na conta? | 2,77, com 31 avaliações |
   | O que os clientes dizem sobre o atendimento dos garçons? | Há elogios e críticas, como a do cardápio jogado na mesa |
   | O restaurante aceita vale-refeição? | Nenhuma avaliação fala disso. A busca devolve textos de outros assuntos, e o certo é dizer que não há dados |

   A redação é do modelo do cliente e pode mudar ou errar.

### Remover tudo

Na pasta `~/mesaiq-demo`:

```bash
claude mcp remove mesaiq-demo
```

Na pasta do projeto. Apaga só o banco da demonstração, o usuário dele e o arquivo da conexão:

```bash
docker compose exec postgres psql -U mesaiq -d postgres \
  -c "DROP DATABASE IF EXISTS mesaiq_demo" -c "DROP ROLE IF EXISTS mesaiq_demo_mcp"
rm ~/.config/mesaiq/mesaiq_demo.env
```

## Com outro banco

`uv run mesaiq-mcp-role --database <banco>` cria o usuário `<banco>_mcp`. O servidor usa a análise padrão. Se você mudou `MESAIQ_ANALYSIS_PROVIDER_NAME`, `MESAIQ_ANALYSIS_MODEL_NAME` ou `MESAIQ_ANALYSIS_PROMPT_VERSION` na API, repita os valores no arquivo da conexão: o servidor MCP não lê o `.env`.

## Se não conectar

O servidor explica o motivo em stderr e sai com o código 2. Rode o comando do passo 4 depois do `--` direto no terminal para ver a mensagem. Se ele mostrar `MCP server ready`, está funcionando; saia com Ctrl+C.

| Mensagem | O que fazer |
| --- | --- |
| falta a variável `MESAIQ_MCP_DATABASE_URL` | Confira o `--env-file` |
| não foi possível consultar o banco | Suba o PostgreSQL com `docker compose up -d` |
| o restaurante não existe neste banco | Repita o passo 2 e confira o identificador |
| o usuário do banco tem permissão de escrita | Use o usuário do passo 3; repita o comando para corrigir as permissões |
