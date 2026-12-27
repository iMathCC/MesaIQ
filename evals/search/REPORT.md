# Resultado da avaliação da busca

Compara a busca semântica do MesaIQ com a busca textual do PostgreSQL em português, em 200 avaliações e 20 perguntas fictícias. Os dados e as métricas estão descritos no [README](README.md).

## Resultado

Saída completa de `uv run python -m evals.search.score`:

| Perguntas | Busca | Acerto@5 | MRR@5 | Recall@5 |
| --- | --- | --- | --- | --- |
| Todas | semântica | 100.0% (20/20) | 0.90 | 0.96 (20 perguntas) |
| Todas | por palavras | 55.0% (11/20) | 0.51 | 0.39 (20 perguntas) |
| Mesmas palavras | semântica | 100.0% (10/10) | 1.00 | 0.91 (10 perguntas) |
| Mesmas palavras | por palavras | 100.0% (10/10) | 1.00 | 0.75 (10 perguntas) |
| Outras palavras | semântica | 100.0% (10/10) | 0.80 | 1.00 (10 perguntas) |
| Outras palavras | por palavras | 10.0% (1/10) | 0.02 | 0.03 (10 perguntas) |

O recall é relativo aos itens rotulados, que são os 5 primeiros de cada busca. Avaliações relevantes que nenhuma das duas encontrou não entram na conta.

Perguntas sem resposta: quantas avaliações cada busca devolveu mesmo assim.

| Pergunta | semântica | por palavras |
| --- | --- | --- |
| Aceitam cachorro no salão? | 5 | 1 |
| O restaurante tem wi-fi para os clientes? | 5 | 0 |
| Vocês organizam festas de casamento? | 5 | 0 |

## Leitura

- Nas perguntas com as **mesmas palavras** das avaliações, as duas buscas trouxeram algo relevante em 10 de 10, sempre na primeira posição. A diferença ficou no recall.
- Nas perguntas com **outras palavras**, a semântica trouxe algo relevante em 10 de 10 e a textual em 1 de 10. Essas perguntas foram escritas sem os termos principais das avaliações, uma condição desfavorável por construção para uma busca por palavras.
- A semântica nem sempre acerta de primeira: nas perguntas com outras palavras, a primeira posição foi irrelevante em 4 de 10.
- Em 3 perguntas há 6 itens relevantes. Como só os 5 primeiros contam, o recall máximo delas é 0.83.

São 20 perguntas fictícias. O resultado descreve este conjunto e não garante o mesmo com avaliações reais.

## Perguntas em que a busca não trouxe nada relevante

**Semântica:** nenhuma das 20.

**Por palavras:** 9 das 20, todas do grupo "outras palavras".

| Pergunta | Avaliações devolvidas |
| --- | --- |
| Houve cobranças indevidas? | 0 |
| Quem é vegetariano encontra o que jantar? | 5 |
| Os funcionários são mal-educados? | 0 |
| Existem problemas de higiene? | 2 |
| O custo-benefício compensa? | 0 |
| Alguém teve intoxicação? | 0 |
| Quem tem mobilidade reduzida consegue frequentar o local? | 0 |
| As porções são fartas? | 0 |
| Esqueceram itens da encomenda? | 0 |

## Perguntas sem resposta

Nenhuma avaliação trata destes assuntos. As perguntas não foram rotuladas e não entram nas métricas. A busca semântica devolve sempre as 5 mais próximas; a textual só devolve algo quando uma palavra coincide.

### Aceitam cachorro no salão?

**Semântica:**

1. Barulho insuportável no salão, saí de lá rouco de tanto gritar com a minha esposa. E nem era briga.
2. Não como carne e minha única escolha foi salada de alface. Por 48 reais.
3. O garçom jogou o cardápio na mesa e saiu andando. Bom dia pra você também.
4. Nada pra criança no cardápio. Meu filho de 4 anos jantou pão.
5. Tem duas massas sem carne no menu. Podia ter mais.

**Por palavras:**

1. Barulho insuportável no salão, saí de lá rouco de tanto gritar com a minha esposa. E nem era briga.

### O restaurante tem wi-fi para os clientes?

**Semântica:**

1. Só aceitam dinheiro ou pix. Avisar na porta seria simpático.
2. Paguei 110 reais num prato que não vale 50. Só volto com patrocínio.
3. Estacionamento amplo e com vigia.
4. Lugar limpo, mesas grandes, bom para grupo.
5. Veio sem talher e eu estava no trabalho. Comi baião com clipe de papel, quase.

**Por palavras:** nenhuma avaliação.

### Vocês organizam festas de casamento?

**Semântica:**

1. Comemorei meu aniversário e trouxeram uma vela no bolinho. Simples e carinhoso.
2. Colocaram couvert de três pessoas e éramos dois. Matemática criativa.
3. Barulho insuportável no salão, saí de lá rouco de tanto gritar com a minha esposa. E nem era briga.
4. Achei um fio de cabelo no espaguete. Trocaram o prato por outro, com outro fio.
5. A lasanha da casa é um abraço. Camadas generosas e molho que lembra o da minha avó.

**Por palavras:** nenhuma avaliação.

A similaridade não separa esses casos: ficou entre 0.82 e 0.85 nas perguntas sem resposta e entre 0.82 e 0.90 nos itens relevantes das outras.

## Como os rótulos foram feitos

1. Uma pessoa rotulou os 127 itens às cegas, sem ver qual busca trouxe cada um, a posição ou a pontuação.
2. Uma IA, a partir só dos textos, sugeriu três correções: `i089`, `i121` e `i123`, de relevante para irrelevante. A mesma pessoa as confirmou antes de qualquer cálculo.
3. Os rótulos originais e as correções estão em commits separados, anteriores ao cálculo. Depois dele, nada mudou nos rótulos, nas perguntas, nas avaliações, na busca nem nas métricas.

Ao final, 71 itens são relevantes e 56 não são.

## Limites

- Avaliações e perguntas foram geradas por IA e não representam clientes reais.
- São 20 perguntas, 10 de cada tipo: no total, cada uma vale 5 pontos de acerto; dentro de um grupo, 10.
- Uma só pessoa rotulou, então não há medida de concordância.
- O recall é relativo aos itens rotulados, não às 200 avaliações. Quando uma busca não devolve nada, só a outra define os itens daquela pergunta, o que favorece o recall dela.
- A busca textual usou a configuração padrão de português do PostgreSQL, sem sinônimos nem correção de digitação. Outra configuração poderia ter outro resultado.
