"""Local adapter for the EmbeddingProvider port (multilingual-e5-small through fastembed).

This is the only module allowed to import ``fastembed`` and ``huggingface_hub``.
"""

import asyncio
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Protocol

from mesaiq.application.dtos.embeddings import EMBEDDING_DIMENSIONS, EmbeddingModel
from mesaiq.application.ports.embedding_provider import EmbeddingProviderError

MODEL_NAME = "intfloat/multilingual-e5-small"
# Changing the revision makes every stored vector pending again.
MODEL_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
MODEL_FILES = (
    "model.onnx",
    "config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
)

# The model was trained with these prefixes, and its results are worse without them.
REVIEW_PREFIX = "passage: "
QUESTION_PREFIX = "query: "


class TextModel(Protocol):
    """The part of ``fastembed.TextEmbedding`` that the adapter uses."""

    def embed(self, documents: list[str]) -> Iterable[Any]: ...


def download_model() -> Path:
    """Return the local folder of the pinned revision, downloading it on the first use."""
    from huggingface_hub import hf_hub_download

    folders = {
        Path(hf_hub_download(MODEL_NAME, f"onnx/{name}", revision=MODEL_REVISION)).parent
        for name in MODEL_FILES
    }
    # Files are cached in <revision>/onnx: this proves which revision is being loaded.
    if len(folders) != 1 or (folder := folders.pop()).parent.name != MODEL_REVISION:
        raise EmbeddingProviderError("The downloaded model is not of the pinned revision")
    return folder


def load_model() -> TextModel:
    """Load the pinned revision from disk.

    fastembed has no option to choose a revision: it would download the latest one.
    """
    from fastembed import TextEmbedding
    from fastembed.common.model_description import ModelSource, PoolingType

    folder = download_model()
    registered_name = f"{MODEL_NAME}@{MODEL_REVISION}"
    if all(m["model"] != registered_name for m in TextEmbedding.list_supported_models()):
        TextEmbedding.add_custom_model(
            model=registered_name,
            pooling=PoolingType.MEAN,
            normalization=True,
            sources=ModelSource(hf=MODEL_NAME),
            dim=EMBEDDING_DIMENSIONS,
            model_file="model.onnx",
        )
    model: TextModel = TextEmbedding(
        model_name=registered_name,
        specific_model_path=str(folder),
        providers=["CPUExecutionProvider"],
    )
    return model


class LocalEmbeddingAdapter:
    """EmbeddingProvider that runs on the local CPU.

    A single worker thread loads and runs the model. The event loop stays free, simultaneous
    first calls load the model only once, and memory does not grow with concurrent calls.
    """

    def __init__(self, loader: Callable[[], TextModel] = load_model) -> None:
        self._loader = loader
        self._loaded: TextModel | None = None
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="embedding")

    @property
    def model(self) -> EmbeddingModel:
        return EmbeddingModel(name=MODEL_NAME, revision=MODEL_REVISION)

    async def embed_reviews(self, texts: Sequence[str]) -> list[list[float]]:
        return await self._run([REVIEW_PREFIX + text for text in texts])

    async def embed_question(self, text: str) -> list[float]:
        return (await self._run([QUESTION_PREFIX + text]))[0]

    def close(self) -> None:
        """Release the worker thread, dropping work that has not started."""
        self._executor.shutdown(wait=False, cancel_futures=True)

    async def _run(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self._embed, texts)

    def _embed(self, texts: list[str]) -> list[list[float]]:
        """Runs only in the worker thread."""
        try:
            if self._loaded is None:
                self._loaded = self._loader()
            vectors = [[float(value) for value in v] for v in self._loaded.embed(texts)]
        except EmbeddingProviderError:
            raise
        except Exception as exc:
            # Only the type: the message of a library may carry the text.
            raise EmbeddingProviderError(
                f"The embedding model failed: {type(exc).__name__}"
            ) from None
        if len(vectors) != len(texts) or any(len(v) != EMBEDDING_DIMENSIONS for v in vectors):
            raise EmbeddingProviderError("The embedding model returned an unexpected shape")
        return vectors
