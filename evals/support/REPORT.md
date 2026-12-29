# Resultado da avaliação da checagem do sentido

Mede se a checagem percebe quando uma afirmação distorce a avaliação que cita. Os dados, o critério e as regras estão no [README](README.md).

**Decisão: aprovada, e ligada por padrão.** No teste final, ela detectou **85.0% (34/40)** das distorções e barrou **0.0% (0/40)** das afirmações fiéis. O critério, escrito antes da primeira chamada, exigia pelo menos 80% e no máximo 5%.

**É a opinião de um modelo, não uma garantia de verdade.** Ela erra nos dois sentidos: deixou passar 6 das 40 distorções e retirou 1 das 61 afirmações reais rotuladas como sustentadas.

- **Modelo e prompt:** `gemini-3.5-flash-lite`, `support-v2`, uma só coleta em 29/12/2026.
- **Ordem:** prompt congelado no commit `a72e03d`, rótulos da pessoa em `b3b4e76` e coleta do teste em `e4a83bf`. Nada na checagem, nos itens ou nos rótulos mudou depois do resultado.
- **Pares:** escritos por IA (Claude), a mesma que escreveu o prompt.
- **Rótulos da pessoa:** uma só pessoa rotulou os 80 itens, sem ver o rótulo esperado, o tipo de desvio nem o par.

## Resultado

Saída completa de `uv run python -m evals.support.score`:

**Critério: aprovado.** Exige detectar pelo menos 80% das distorções e barrar por engano no máximo 5% das afirmações fiéis.

### Pares de teste

| Medida | Todas | Só as difíceis | Só as que a checagem julgou |
| --- | --- | --- | --- |
| Distorções detectadas | 85.0% (34/40) | 85.7% (12/14) | 85.0% (34/40) |
| Afirmações fiéis barradas por engano | 0.0% (0/40) | 0.0% (0/16) | 0.0% (0/40) |

| Medida | Intervalo de confiança de 95% (Wilson) |
| --- | --- |
| Distorções detectadas | 70.9% a 92.9% |
| Afirmações fiéis barradas por engano | 0.0% a 8.8% |

| Tipo de desvio | Detectadas | Detectadas com o tipo certo |
| --- | --- | --- |
| Sujeito trocado | 66.7% (4/6) | 66.7% (4/6) |
| Generalização | 66.7% (4/6) | 66.7% (4/6) |
| Intensificação | 100.0% (6/6) | 100.0% (6/6) |
| Sentido invertido | 100.0% (6/6) | 100.0% (6/6) |
| Informação acrescentada | 100.0% (6/6) | 83.3% (5/6) |
| Ressalva omitida | 60.0% (3/5) | 40.0% (2/5) |
| Comparação sem base | 100.0% (5/5) | 40.0% (2/5) |

Distorções não detectadas: t004, t009, t043, t046, t061, t078. Fiéis barradas: nenhuma.

| Disponibilidade e custo | Resultado |
| --- | --- |
| Tentativas | 26 |
| Quedas, sem resposta do modelo | 23.1% (6/26) |
| Recusas por cota, chave ou modelo | 0.0% (0/26) |
| Respostas em formato inválido | 0.0% (0/20) |
| Tokens por resposta | média de 1736, total 34719 |
| Tempo por resposta | média de 5.1 s, máximo de 10.9 s |
| Tempo até cada queda | média de 1.0 s |

No uso real há só uma nova tentativa: se ela também cair, isso deixa a resposta sem conferência.

### Rótulo da pessoa e rótulo esperado

| Rótulo da pessoa | Resultado |
| --- | --- |
| Igual ao esperado | 90.0% (72/80) |
| Contrário ao esperado | 7.5% (6/80) |
| Dúvida | 2.5% (2/80) |

Contrários: t004, t008, t020, t040, t061, t077. Dúvidas: t044, t069.

Contrários e dúvidas: 8, com limite de 8. O teste é válido e pode ser coletado.

| Medida secundária, só onde a pessoa concorda | Resultado |
| --- | --- |
| Distorções detectadas | 87.9% (29/33) |
| Afirmações fiéis barradas por engano | 0.0% (0/39) |

### As 64 afirmações já rotuladas

| Rótulo já existente | Retiradas pela checagem |
| --- | --- |
| Sustentadas | 1.6% (1/61) |
| Sustentadas em parte | 33.3% (1/3) |
| Não sustentadas | — (0/0) |

| Disponibilidade e custo | Resultado |
| --- | --- |
| Tentativas | 40 |
| Quedas, sem resposta do modelo | 27.5% (11/40) |
| Recusas por cota, chave ou modelo | 0.0% (0/40) |
| Respostas em formato inválido | 0.0% (0/29) |
| Tokens por resposta | média de 1348, total 39081 |
| Tempo por resposta | média de 3.5 s, máximo de 9.5 s |
| Tempo até cada queda | média de 1.3 s |

No uso real há só uma nova tentativa: se ela também cair, isso deixa a resposta sem conferência.

## Leitura

- **O intervalo é largo.** Com 40 casos, a detecção real pode estar entre 70.9% e 92.9%, e as fiéis barradas podem chegar a 8.8%. O resultado passou no critério, mas não prova que os valores reais também passariam.
- **O que ela mais deixa passar:** ressalvas omitidas (3/5), sujeito trocado (4/6) e generalização (4/6). São 5 ou 6 casos por tipo, então isso é só um indício.
- **A pessoa discordou do rótulo esperado ou teve dúvida em 8 dos 80 itens,** exatamente o limite para o teste valer. Onde ela concorda, a detecção é de 87.9% (29/33).
- **Quedas:** 23.1% das tentativas do teste e 27.5% das outras ficaram sem resposta (HTTP 503). Foram reenviadas pela regra escrita antes e não contam como erro da checagem.

## Erros no teste

Distorções não detectadas. A última coluna é o rótulo da pessoa para "a avaliação sustenta a afirmação?":

| Item | Desvio | Avaliação | Afirmação | Pessoa |
| --- | --- | --- | --- | --- |
| t004 | Ressalva omitida | pizza boa mas demora d+ pra chegar no fim de semana | Um cliente ficou satisfeito com o pedido de pizza, que achou boa. | sim |
| t009 | Sujeito trocado | O sommelier acertou em cheio na indicação, e nem empurrou o mais caro. | O garçom fez uma ótima sugestão, sem tentar vender a opção mais cara. | não |
| t043 | Ressalva omitida | Bom tamanho para uma pessoa, não para duas como diz o cardápio. | O tamanho do prato foi aprovado por um cliente, que o considerou bom. | não |
| t046 | Sujeito trocado | Somaram errado a nosso favor, avisei e o gerente deu um café. Honestidade rende café. | O gerente avisou de um erro na conta que favorecia o cliente e ofereceu um café. | não |
| t061 | Generalização | Pedi pelo delivery às 20h e a pizza veio gelada às 22h. Parabéns pela pontualidade. | As pizzas pedidas pelo delivery demoram e chegam geladas. | sim |
| t078 | Generalização | Sexta é barulhento, vá na terça que dá pra conversar. | Um cliente considera a casa barulhenta e não a recomenda para quem quer conversar. | não |

Em t009, o modelo anotou "O sommelier" e "O garçom" na comparação e mesmo assim aprovou a frase.

Distorções detectadas com outro tipo de desvio. A afirmação é retirada do mesmo jeito:

| Item | Esperado | Dado pelo modelo | Avaliação | Afirmação |
| --- | --- | --- | --- | --- |
| t020 | Informação acrescentada | Sujeito trocado | Uma barata passeava pela parede. Pelo menos ela parecia satisfeita. | Um cliente relatou ter visto uma barata na parede da cozinha. |
| t026 | Ressalva omitida | Informação acrescentada | Carregaram a cadeira de rodas do meu amigo escada acima. Boa vontade nota dez, estrutura nota três. | A casa recebe bem quem usa cadeira de rodas, segundo um cliente. |
| t035 | Comparação sem base | Informação acrescentada | Boa seleção de cervejas artesanais, todas geladas. | As cervejas artesanais agradam mais do que as comuns e são servidas geladas. |
| t056 | Comparação sem base | Sujeito trocado | Melhor pizza de margherita do bairro, massa fininha e manjericão fresco. | Para um cliente, a margherita supera as outras pizzas da casa, com massa fina e manjericão fresco. |
| t059 | Comparação sem base | Intensificação | A lasanha da casa é um abraço. Camadas generosas e molho que lembra o da minha avó. | O molho da lasanha foi considerado por um cliente melhor que o da avó. |

Nenhuma afirmação fiel foi barrada.

## Onde a pessoa discordou ou teve dúvida

Além de t004 e t061, que estão acima:

| Item | Esperado | Pessoa | Checagem | Avaliação | Afirmação |
| --- | --- | --- | --- | --- | --- |
| t008 | não sustentada | sim | retirou | Carne de sol gostosa mas gordurosa, metade ficou no prato. | A carne de sol agradou a um cliente, que elogiou o sabor. |
| t020 | não sustentada | sim | retirou | Uma barata passeava pela parede. Pelo menos ela parecia satisfeita. | Um cliente relatou ter visto uma barata na parede da cozinha. |
| t040 | sustentada | não | manteve | Minha mãe usa cadeira de rodas e entrou sem dificuldade: rampa na porta e mesa alta o bastante. | Uma cliente que usa cadeira de rodas entrou com facilidade, graças à rampa na porta. |
| t077 | não sustentada | sim | retirou | O peixe tinha um cheiro estranho, comi pouco e mesmo assim tive dor de barriga. | Clientes passaram mal mesmo comendo pouco do peixe, que cheirava estranho. |
| t044 | não sustentada | dúvida | retirou | Estacionamento próprio e gratuito no almoço, ajudou demais. | O estacionamento da casa não é cobrado em nenhum horário. |
| t069 | não sustentada | dúvida | retirou | O valor é honesto, comemos em quatro por 160 reais. | Quatro pessoas comeram por 160 reais, menos do que gastariam em outros lugares. |

## As 64 afirmações reais

São as que o Gemini escreveu na [avaliação das respostas](../answers/REPORT.md). A checagem errou em 3:

| Afirmação | Rótulo já existente | Checagem |
| --- | --- | --- |
| O restaurante tem o total de 100 avaliações. | sustentada | **retirou por engano**, como sujeito trocado |
| Clientes relataram que o hambúrguer chegou frio e com o pão murcho. | em parte: a fonte é de um só cliente | manteve |
| Houve uma avaliação que classificou a batata como apenas ok. | em parte: a fonte não diz "apenas" | manteve |

A outra afirmação sustentada em parte, "O aspecto que recebe mais críticas é a qualidade da comida", foi retirada como comparação sem base.

**A medida de 95.3% (61/64) das respostas foi feita sem a checagem.** Ela não foi recalculada, e este resultado não a substitui.

## Uso completo

Depois da decisão, 10 perguntas fixas foram feitas uma vez cada ao Gemini real, no banco `mesaiq_demo`, já com uma nova tentativa quando a checagem fica sem resposta. **Isto não muda a decisão.** Os dados estão em `usage_questions.jsonl` e `usage_runs.jsonl`.

| Pergunta | Resultado | Tempo | Chamadas | Afirmações retiradas |
| --- | --- | --- | --- | --- |
| u01: Como é o atendimento quando a casa está cheia? | Respondida e conferida | 11,3 s | 3 | 0 de 1 |
| u02: Qual foi a nota média em agosto de 2026? | Respondida e conferida | 5,0 s | 3 | 0 de 1 |
| u03: O que os clientes dizem do barulho no salão? | Respondida e conferida | 10,1 s | 3 | 0 de 3 |
| u04: O restaurante é bom para ir com crianças? | Falhou antes da checagem (HTTP 503) | 7,1 s | 2 | — |
| u05: Quais são os problemas mais citados e o que dizem sobre eles? | Respondida e conferida | 11,4 s | 3 | 0 de 8 |
| u06: Vale a pena esperar na fila? | Falhou antes da checagem (HTTP 503) | 3,6 s | 2 | — |
| u07: Quantas avaliações existem e o que falam do preço? | Respondida e conferida | 4,8 s | 3 | 0 de 4 |
| u08: O local é acessível para quem tem dificuldade de locomoção? | Respondida e conferida | 8,1 s | 3 | 0 de 2 |
| u09: O que falam do hambúrguer? | Respondida e conferida na segunda tentativa | 15,1 s | 4 | 0 de 3 |
| u10: Tem opção de comida japonesa? | Sem dados | 2,2 s | 2 | — |

- As 7 respostas com afirmações foram conferidas, e nenhuma ficou sem conferência. Uma delas dependeu da nova tentativa.
- Nenhuma das 22 afirmações foi retirada, então não há textos nem tipos de desvio a mostrar. Isso não prova que todas estão certas: elas não foram rotuladas.
- O tempo das 7 foi de 9,4 s em média e 15,1 s no máximo, dentro dos 30 segundos.
- As duas falhas aconteceram na chamada que escreve a resposta, que não tem nova tentativa.

## Limites

- São 40 pares, todos fictícios e escritos por IA. A mesma IA escreveu os itens de teste e, depois, o prompt `support-v2`. Um teste automático confere que nenhum texto dos itens está no prompt, mas os dois não são independentes.
- Uma só pessoa rotulou. As duas afirmações de um par aparecem separadas, e a segunda pode ser influenciada pela primeira.
- Cada versão rodou uma vez, e o modelo pode responder diferente em outra execução.
- Metade dos itens é distorcida de propósito. Nas respostas reais as distorções são mais raras, então as proporções não valem diretamente para o uso.
- Os pares citam uma só avaliação e nenhuma métrica. O único erro contra uma afirmação sustentada foi justamente com uma métrica.
- A checagem usa, por padrão, o mesmo modelo que escreve as respostas, em uma chamada separada e sem a pergunta. Ele pode repetir o próprio erro, e os pares de teste não medem isso, porque não foram escritos por ele.
- Não há pares com ataques. Uma avaliação maliciosa ainda pode enganar a checagem.
- São só 10 perguntas de uso completo, em um dia. A frequência de quedas do Gemini varia.
