# ADR-0005: Embeddings Locais com fastembed

**Data:** 2026-12-27  
**Status:** Aceito, implementado  
**Decisor:** Desenvolvedor do Projeto (Estudante de Ciência da Computação)  

Complementa o [ADR-0004](ADR-0004-ai-provider-abstraction.md). O modelo e a execução local continuam os mesmos; muda a biblioteca, que antes seria `sentence-transformers`.

## Contexto

O `intfloat/multilingual-e5-small` pode ser executado por mais de uma biblioteca. O `sentence-transformers` depende do PyTorch: no Linux, com as versões de dezembro de 2026, seriam cerca de 3,2 GB de pacotes. O MesaIQ só precisa transformar textos curtos em vetores, na CPU.

## Decisão

Usar o **`fastembed`**, que executa o modelo em ONNX sem PyTorch, com cerca de 63 MB de pacotes.

- **Registro do modelo.** Ele não está na lista nativa do `fastembed` 0.10.0. É registrado com `add_custom_model`: média dos tokens (`MEAN`), normalização ligada e 384 dimensões.
- **Revisão fixa.** O `fastembed` baixa sempre a versão mais recente e não aceita revisão. Por isso o `huggingface-hub` baixa um commit exato, e o `fastembed` carrega os arquivos do disco. O adaptador confere se a pasta carregada é a daquele commit, que é o valor gravado em `model_revision`.
- **Uma thread.** Uma só thread carrega e executa o modelo. O event loop não trava, o modelo é carregado uma vez e a memória não cresce com as chamadas simultâneas.
- **Isolamento.** `fastembed` e `huggingface-hub` só são importados em `src/mesaiq/infrastructure/ai/local_embedding_adapter.py`.

## Alternativas consideradas

- **`sentence-transformers`:** mais conhecido, mas a instalação é cerca de 50 vezes maior, sem vantagem para este uso.
- **API de embeddings do Gemini:** não exige modelo local, mas depende de cota e envia também as perguntas ao Google.
- **`onnxruntime` direto:** uma dependência a menos, mas exigiria escrever a divisão em tokens, a média e a normalização.

## Consequências

- O primeiro uso baixa cerca de 490 MB do Hugging Face. Depois, os arquivos vêm do cache local.
- Com o modelo carregado, o processo ocupa perto de 1 GB de memória. Cada processo da API carrega a sua cópia.
- Textos com mais de 512 tokens são cortados pelo modelo.
- Mudar a revisão torna pendentes todos os vetores, que precisam ser gerados de novo.
- O CI usa um provedor falso e não baixa o modelo. O teste com o modelo real é opcional.
