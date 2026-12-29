# Busca e volume com avaliações reais

**Situação: dados preparados e plano escrito. Nada foi medido ainda.** O plano entrou no Git antes do sorteio dos restaurantes e de qualquer medição.

Até a 1.2.0, o MesaIQ só foi testado com avaliações fictícias. Aqui, a busca e o relatório são medidos com avaliações reais de restaurantes, em duas partes: tempo com muitas avaliações e qualidade da busca.

## Origem dos dados

- **Base:** [PT-EN Zomato dataset](https://doi.org/10.17632/448d7kts3k.1), versão 1, DOI `10.17632/448d7kts3k.1`.
- **Autores:** Marcos Silva, Daniel De Olival, Alexandre Branco, Fábio Mendonça, Sheikh Shanawaz Mostafa e Fernando Morgado-Dias.
- **Licença:** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Os autores não participam deste projeto nem o endossam.
- **Conteúdo:** avaliações do Zomato Portugal, de abril de 2014 a setembro de 2022. O português é, na maior parte, o de Portugal.
- **O que foi modificado:** só uma parte das avaliações foi usada, quase todas as colunas foram retiradas e os ids viraram códigos. O texto não muda, a não ser por espaços no começo e no fim.
- **Arquivo conferido:** 1.146.171.168 bytes, SHA-256 `3dbb89fd350aeb8f5a683b84b7dddf042d615809205410c184632583f6715b0d`.

## O texto real não sai do computador

Este repositório tem só código, contagens e testes com dados inventados. As avaliações, mesmo preparadas, **nunca são publicadas nem enviadas ao Gemini ou a outra API**: elas ainda podem citar nomes de pessoas no texto.

- Os scripts só mostram contagens. Um erro mostra o tipo e a linha, nunca o conteúdo.
- O preparo se recusa a gravar dentro de um repositório Git e deixa pastas e arquivos acessíveis só ao dono.
- O `.gitignore` e um teste, que também roda como `uv run python -m evals.real.guard`, procuram dados reais no repositório.

Os códigos impedem ligar uma avaliação ao seu id sem o segredo, que fica só no computador. Isso **não torna os textos anônimos**: a base é pública, e quem tiver um texto pode procurá-lo nela.

## Perfil da base

Feito com `uv run python -m evals.real.profile <arquivo>`:

| O que foi contado | Resultado |
| --- | --- |
| Registros | 1.192.173, nenhum quebrado |
| Com texto | 539.300 |
| Textos em português | 513.581 |
| Textos em inglês | 23.505 |
| Textos em outro idioma, ou sem idioma detectado | 2.214 |
| Período | 03/04/2014 a 02/09/2022, só a data, sem hora |
| Tamanho dos textos em português, em caracteres | mediana 271, p95 954, máximo 19.564 |
| Ids de avaliação repetidos | 0 |
| Textos repetidos, além do primeiro | 281 |
| Restaurantes | 20.233, dos quais 16.926 com texto em português |

| Textos em português | Restaurantes |
| --- | --- |
| Ao menos 200 | 503 |
| Ao menos 500 | 117 |
| Ao menos 1.000 | 21 |
| Ao menos 2.000 | 1 |

**`text` é o original.** Nos 513.581 textos em português, a "tradução" para o português é igual a `text`; nos 23.505 em inglês, o mesmo vale para a tradução para o inglês. O idioma foi detectado por máquina, pelos autores da base, e pode ter erros.

**Notas dos textos em português:**

| 1 | 1,5 | 2 | 2,5 | 3 | 3,5 | 4 | 4,5 | 5 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 21.545 | 3.625 | 17.789 | 10.123 | 54.920 | 53.732 | 154.012 | 64.951 | 132.884 |

### Notas quebradas

São 132.431, ou 25,8% dos textos em português, e o MesaIQ só aceita notas inteiras. **Regra proposta, ainda sem decisão final: descartá-las.** Arredondar criaria notas que ninguém deu, e sobram avaliações para todos os tamanhos. O custo é perder um quarto dos textos, sobretudo de notas intermediárias. Por enquanto elas são só separadas e contadas; nenhuma nota é convertida.

## Como os dados são preparados

```bash
uv run python -m evals.real.prepare <arquivo> ~/dados/zomato/preparado --secret ~/dados/zomato/segredo.key
```

Ficam só textos em português, com nota inteira de 1 a 5 e data válida. De cada avaliação sobram a nota, o texto, a data e os códigos dela e do restaurante. Cada descarte é contado uma vez, pelo primeiro motivo. De textos iguais, fica o primeiro. No fim, cada arquivo é lido pelo leitor de CSV do MesaIQ.

O sorteio usa a semente `mesaiq-1.3` e o segredo local: cada item recebe um número calculado com os dois, e os menores são sorteados. A mesma entrada, o mesmo segredo e a mesma semente dão o mesmo resultado. Sem o segredo, ninguém consegue repetir o sorteio nem descobrir por ele quais foram os restaurantes. O segredo é criado uma vez e não é trocado.

- **Qualidade:** 3 restaurantes, sorteados entre os que têm de 500 a 2.000 textos depois dos descartes. Viram "Restaurante 01", "02" e "03".
- **Volume:** 1.000, 5.000, 10.000 e 30.000 avaliações, sorteadas entre todos os restaurantes e reunidas em um só, artificial. Cada conjunto começa com o anterior.

### Resultado do preparo (29/12/2026)

Rodado depois de a regra e a semente entrarem no Git, no commit `809a154`.

| Motivo do descarte | Registros |
| --- | --- |
| Sem texto | 652.873 |
| Nota quebrada | 132.431 |
| Outro idioma ou idioma não detectado | 25.719 |
| Texto repetido | 239 |
| **Aproveitadas** | **380.911** |

Não houve linha quebrada, id repetido, data inválida nem caractere que o banco não aceita.

- **Qualidade:** 3 restaurantes, sorteados entre 51, com 1.924 avaliações ao todo. O total de cada um não é publicado, porque ajudaria a descobrir qual é.
- **Volume:** os quatro tamanhos foram gerados. Eles misturam 817, 2.747, 4.270 e 7.434 restaurantes.
- **Custo:** 185 segundos e pico de 281 MiB de memória, com os testes do projeto rodando ao mesmo tempo.

O arquivo de 30 mil avaliações tem 14,3 MiB e passa do limite padrão de envio, de 10 MiB. A medição de tempo terá de dividir o arquivo ou aumentar `MESAIQ_MAX_UPLOAD_SIZE_BYTES`, e dirá o que foi feito.

## Plano: tempo

- **O que:** 100 buscas e 100 relatórios em cada tamanho, um de cada vez, em um banco separado. Publica a mediana e o p95.
- **Onde:** um computador pessoal, com a configuração informada junto do resultado.
- **Quando:** logo depois da carga e, de novo, depois de o PostgreSQL atualizar as estatísticas das tabelas.
- **Critério:** p95 de até 1 segundo com 10.000 avaliações, na busca e no relatório, nos dois momentos.
- **Sem critério:** o tempo e a memória da importação e da geração dos vetores são só publicados.

O relatório precisa de críticas já classificadas, e as avaliações reais não serão classificadas. Para medir o tempo, ele usa **aspectos inventados**, então nada pode ser concluído do conteúdo dele.

## Plano: qualidade da busca

- **Perguntas:** 30, sendo 10 por restaurante, escritas sem ler as avaliações e fixadas no Git antes da busca.
- **Comparação:** a busca do MesaIQ e a busca por palavras do PostgreSQL, em português.
- **Rótulos:** feitos pelo autor do projeto, às cegas: sem saber qual das buscas trouxe cada avaliação.
- **Critério:** a busca do MesaIQ traz ao menos uma avaliação útil entre as 5 primeiras em 80% das perguntas, ou seja, em 24 das 30.

Se um critério não for cumprido, o resultado é publicado do mesmo jeito.

## O que não será medido

- Se o Gemini classifica bem avaliações reais. Nenhuma é enviada a ele.
- Se o relatório aponta as prioridades certas em um restaurante real.

## Limites

- São avaliações de um só site e de um só país, até 2022.
- Três restaurantes e 30 perguntas mostram problemas, mas não provam que a busca funciona para todos.
- O restaurante do volume é artificial: mistura avaliações de muitos lugares.
