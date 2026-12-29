# Resultado do teste da tela com pessoas

O plano, com as perguntas e o critério, está no [README](README.md). Ele entrou no Git às 11:40 de 29/12/2026, no commit `e36559c`.

## Primeira rodada (29/12/2026)

Feita depois de o plano entrar no Git. As duas pessoas são de fora da área de tecnologia e não conheciam o projeto.

**Resultado: 4 de 5 para cada uma. O critério foi cumprido, mas as duas erraram a mesma pergunta, a 4.**

| Pergunta | Pessoa 1 | Pessoa 2 |
| --- | --- | --- |
| 1. O que olhar primeiro | Certo | Certo |
| 2. Mudança em relação a julho | Certo | Certo |
| 3. Como sabe | Certo | Certo |
| 4. A comida melhorou | **Errado** | **Errado** |
| 5. Algo grave fora dos primeiros | Certo | Certo |

### Respostas, como foram dadas

**Pessoa 1**

1. "O que é mais crítico, o atendimento, a comida e o preço"
2. "piorou o atendimento e preço, melhorou comida"
3. "tá dizendo que subiu antes eram 3 avaliações (9,7%) e passou para 11 35,5%. a comida de 8 caiu para 4 (melhorando) e o preço de 0 subiu para 2"
4. "sim, de 25,8 foi para 12,9"
5. "acho que a higiene do local, eu não voltaria a um restaurante que baratas passam assim pelo ambiente."

**Pessoa 2**

1. "acho que o atendimento e a higiene"
2. "piorou atendimento e estável a higiene"
3. "mostra que o atendimento teve mais reclamações então piorou e em outras críticas o problema aparenta persistir de julho para agosto."
4. "aparenta ter ficado melhor pelas porcentagens (era 8 críticas passaram para 4)"
5. "eu colocaria a higiene como um dos se não o mais importante, seguido do atendimento. Melhorar o ambiente de forma geral, inclusive o estacionamento (uma das críticas gerais)."

### O que o placar não mostra

- **Pergunta 1:** as duas citaram outros assuntos junto com o atendimento. Contou como certo porque ele estava na resposta. Isso é uma interpretação: o plano não dizia o que fazer nesse caso.
- **Pergunta 2:** a pessoa 1 também disse que o preço piorou e a comida melhorou. Os dados não permitem afirmar nenhum dos dois.
- **Pergunta 4:** as duas viram as críticas à comida passarem de 8 para 4 e concluíram que melhorou. A tela dizia "Sem mudança clara", mas depois dos números.
- **Higiene em julho:** a pessoa 2 achou que o problema já existia. Não existia: as outras críticas de julho eram de barulho e estacionamento. A tela comparava os totais de "Outras críticas" dos dois meses, e isso induziu ao erro.
- **Importância:** as duas acharam a higiene mais importante do que a ordem da tela sugere. A ordem mostra o que aparece mais, não o que é mais grave.

### Decisão

Corrigir a tela antes de lançar, mesmo com o critério cumprido, e fazer uma [segunda rodada](README.md#segunda-rodada).

## Segunda rodada: tentativa inválida (29/12/2026)

**Não conta como acerto nem como erro.** A pessoa 3 viu Cantina em setembro, o mês em que a tela abre, e não em agosto, como o plano manda. O erro foi de quem preparou o teste, não da pessoa.

### Respostas, como foram dadas

**Pessoa 3**

1. "comida, tem mais reclamações"
2. "não dá para saber, mostra agosto e não julho"
3. "no topo, o painel é de setembro de 2026.E dentro de comida, atendimento sempre é agosto. Nada mostra relação com julho"
4. "não, não dá para afirmar que piorou como o painel tá mostrando"
5. "acho que sim, ele indica problemas de higiene, "mesa engordurada", "ar-condicionado pingando""

### O que dá para observar

As respostas são coerentes com setembro, e a 4 usa a ideia que as duas primeiras pessoas não perceberam. É um indício, não um resultado: o critério foi escrito para agosto e não será adaptado depois.

## Segunda rodada (29/12/2026)

Feita depois do commit `2dc042b`, com a tela corrigida e com Cantina em agosto conferida no título. A pessoa 4 é de fora da área de tecnologia e não conhecia o projeto nem as perguntas.

**Resultado: 5 de 5. O critério, acertar as perguntas 1, 2, 3 e 4, foi cumprido.**

### Respostas, como foram dadas

**Pessoa 4**

1. "atendimento, tem mais reclamações"
2. "piorou, mostra 11 de 31 em agosto contra 3 de 31 em julho"
3. "no topo do arquivo o painel é de agosto de 2026. e dentro de atendimento mostra em julho 3 de 31 e que piorou, mais críticas do que em julho"
4. "não dá para dizer que melhorou, o próprio painel fala que não dá para dizer que melhorou e que a diferença é pequena e pode ser coincidência"
5. "acho que sim, em outras críticas tem uma barata passeando pela parede e banheiro sem papel, chão molhado e cheiro que tira o apetite, que parecem problema de higiene e não aparecem entre os assuntos mais criticados"

### O que isso mostra

A correção ajudou essa pessoa na pergunta que as duas primeiras erraram. Não mostra que o problema acabou: é uma pessoa só.

## Limites

- São três pessoas com resultado válido, e só uma viu a tela corrigida em agosto. Isso mostra problemas, mas não prova que a tela é clara para todos.
- Nenhuma delas é dona de restaurante.
