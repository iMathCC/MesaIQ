# Exemplos da API

Todas as rotas, com exemplos em `curl`. Antes, siga o [README](../README.md#como-rodar) para subir a API. A documentação interativa fica em <http://127.0.0.1:8000/docs>.

A API **não tem autenticação**. Use só na sua máquina: ela responde apenas a `127.0.0.1`, `localhost` e `[::1]`, e devolve 400 para qualquer outro nome.

Para desenvolver com recarga automática: `uv run uvicorn mesaiq.main:create_app --factory --reload`.

| Rota | O que faz | Precisa da chave do Gemini |
| --- | --- | --- |
| `GET /api/v1/health` | Informa que o processo está de pé | Não |
| `GET /api/v1/health/ready` | Confere a conexão com o banco | Não |
| `POST /api/v1/restaurants` | Cadastra um restaurante | Não |
| `GET /api/v1/restaurants` | Lista os restaurantes | Não |
| `GET /api/v1/restaurants/{id}` | Lê um restaurante | Não |
| `POST /api/v1/restaurants/{id}/reviews/imports` | Importa um CSV | Não |
| `GET /api/v1/restaurants/{id}/reviews/imports/{job_id}` | Lê o registro de uma importação | Não |
| `GET /api/v1/restaurants/{id}/reviews` | Lista avaliações e análises | Não |
| `POST /api/v1/restaurants/{id}/analyses/process` | Analisa as avaliações pendentes | Sim |
| `POST /api/v1/restaurants/{id}/embeddings/generate` | Gera os vetores da busca | Não |
| `POST /api/v1/restaurants/{id}/reviews/search` | Busca por significado | Não |
| `POST /api/v1/restaurants/{id}/answers` | Responde uma pergunta com fontes | Sim |
| `GET /api/v1/restaurants/{id}/priorities` | Relatório "o que resolver primeiro", de um mês | Não |
| `GET /api/v1/restaurants/{id}/priorities/months` | Lista os meses com avaliações | Não |

## Cadastrar um restaurante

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

## Listar os restaurantes

```bash
curl "http://127.0.0.1:8000/api/v1/restaurants?limit=20&offset=0"
```

A lista vem do mais antigo para o mais novo, com até 100 por página (20 por padrão). A resposta tem `items`, `total`, `limit` e `offset`. Um restaurante novo entra no fim, sem mudar as páginas anteriores.

## Importar avaliações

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

## Analisar com o Gemini

Defina `MESAIQ_GEMINI_API_KEY` e `MESAIQ_ANALYSIS_MODEL_NAME` no `.env` e reinicie a API. O texto das avaliações é enviado ao Google; sem a chave, a rota responde `503`.

```bash
curl -X POST \
  "http://127.0.0.1:8000/api/v1/restaurants/$RESTAURANT_ID/analyses/process?limit=2"
```

A resposta traz só os totais do processamento. As análises aparecem na listagem de avaliações.

Se o Gemini recusar por cota ou por causa da chave, o processamento para e `stop_reason` diz o motivo. Exemplo com a cota esgotada na segunda avaliação:

```json
{
  "recovered_stale": 0,
  "reserved": 2,
  "completed": 1,
  "failed": 0,
  "discarded": 0,
  "released": 1,
  "stop_reason": "quota_exceeded"
}
```

| `stop_reason` | O que aconteceu |
| --- | --- |
| `null` | Não foi interrompido |
| `quota_exceeded` | Limite por minuto ou por dia, ou falta de saldo |
| `invalid_credentials` | Chave inválida ou sem permissão |

A avaliação que estava em curso volta a ficar pendente (`released`), sem gastar uma das 3 tentativas. As outras não são tocadas. Repita o comando quando a cota voltar. Outras falhas, como um HTTP 503, gastam uma tentativa e não param o lote.

## Listar avaliações e análises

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

## Buscar por significado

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

## Perguntar e receber fontes

Precisa da chave do Gemini e usa três chamadas por pergunta, ou duas com a checagem do sentido desligada. Cada chamada que ficar sem resposta é tentada mais uma vez, então o máximo é seis. Gere antes as análises, para os números de sentimento, e os vetores, para a busca.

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

A resposta traz também `reviews`, com o texto original e a origem de cada avaliação citada, `metrics`, com os números calculados em SQL, e `warnings`, se faltarem análises ou vetores. Ele também diz quantas afirmações a [checagem do sentido](ARCHITECTURE.md#checagem-do-sentido) retirou, ou que o sentido não foi conferido. Essa checagem é a opinião de um modelo e pode errar: confira as fontes. Quando as avaliações não tratam do assunto, `status` é `no_data`. Cada pergunta é independente e leva no máximo 30 segundos. Se a resposta não passar na conferência, ou se a checagem retirar todas as afirmações, a API devolve 502.

## Ver o que resolver primeiro

O relatório mostra quais categorias receberam mais críticas em um mês, se cada uma subiu ou caiu em relação ao mês anterior e quais avaliações comprovam. Ele usa as análises já gravadas, sem chamar o Gemini.

```bash
curl "http://127.0.0.1:8000/api/v1/restaurants/$RESTAURANT_ID/priorities?month=2026-08&evidence_limit=1"
```

| Parâmetro | Valores | Sem ele |
| --- | --- | --- |
| `month` | `AAAA-MM`, em UTC | O mês mais recente com ao menos 20 avaliações analisadas; se não houver, o mais recente com avaliações |
| `evidence_limit` | De 1 a 20 avaliações por categoria | 3 |

Trecho da resposta com os dados fictícios da demonstração, com só a primeira prioridade:

```json
{
  "month": { "month": "2026-08", "reviews": 31, "analyzed": 31, "without_analysis": 0 },
  "previous_month": { "month": "2026-07", "reviews": 31, "analyzed": 31, "without_analysis": 0 },
  "warnings": [],
  "priorities": [
    {
      "category": "customer_service",
      "reviews": 11,
      "percentage": 35.48,
      "average_rating": 1.55,
      "previous_reviews": 3,
      "previous_percentage": 9.68,
      "trend": {
        "direction": "up",
        "label": "subiu",
        "difference": 25.81,
        "lower": 4.87,
        "upper": 44.48
      },
      "evidence": [
        {
          "id": "cade9f05-9032-4a0e-b6a8-5db5cf411754",
          "external_id": "a059",
          "source_system": "synthetic",
          "rating": 1,
          "reviewed_at": "2026-08-28T12:00:00Z",
          "content": "Reclamei do ponto da massa e o cozinheiro veio discutir comigo na mesa. Que espetáculo.",
          "excerpts": [
            "Reclamei do ponto da massa e o cozinheiro veio discutir comigo na mesa. Que espetáculo."
          ]
        }
      ]
    }
  ]
}
```

- `month.month` é o mês usado.
- `priorities` vem da categoria com mais críticas para a com menos. **A ordem mede frequência, não gravidade.**
- `reviews` é o total de avaliações que criticam a categoria, e `evidence` traz só algumas delas: aqui, 1 de 11. Na demonstração, `excerpts` repete o texto inteiro; nas análises do Gemini, são trechos.
- `other` tem o mesmo formato e fica fora da ordem, porque mistura assuntos.
- `without_criticism` lista as categorias sem crítica no mês, com a tendência.
- `difference`, `lower` e `upper` estão em pontos percentuais. Os dois últimos são os limites do intervalo de 95%.
- `warnings` avisa quando há poucas avaliações ou quando parte delas ficou sem análise.

| `trend.direction` | `label` | Quando |
| --- | --- | --- |
| `up` | subiu | O intervalo inteiro está acima de zero |
| `down` | caiu | O intervalo inteiro está abaixo de zero |
| `no_clear_change` | sem mudança clara | O intervalo inclui zero. Não quer dizer que ficou igual |
| `not_comparable` | sem comparação | Um dos dois meses tem menos de 20 avaliações analisadas |

Um mês vazio, sem nenhuma análise, ou um restaurante sem avaliações devolve 200, com as listas vazias e um aviso. Um mês inválido devolve 422. A conta e os limites do relatório estão na [arquitetura](ARCHITECTURE.md#212-relatório-o-que-resolver-primeiro).

Para saber quais meses têm avaliações, do mais recente ao mais antigo:

```bash
curl http://127.0.0.1:8000/api/v1/restaurants/$RESTAURANT_ID/priorities/months
```

```json
{ "items": [{ "month": "2026-10", "reviews": 8, "analyzed": 8, "without_analysis": 0 }] }
```
