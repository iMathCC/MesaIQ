"""Local embedding adapter with a fake model, plus one optional test with the real one."""

import asyncio
import math
import os
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from mesaiq.application.ports.embedding_provider import EmbeddingProviderError
from mesaiq.infrastructure.ai import local_embedding_adapter
from mesaiq.infrastructure.ai.local_embedding_adapter import (
    MODEL_REVISION,
    LocalEmbeddingAdapter,
    download_model,
)


class FakeModel:
    def __init__(self, dimensions: int = 384, error: Exception | None = None) -> None:
        self.seen: list[str] = []
        self.threads: set[int] = set()
        self._dimensions = dimensions
        self._error = error

    def embed(self, documents: list[str]) -> list[list[float]]:
        if self._error:
            raise self._error
        self.threads.add(threading.get_ident())
        self.seen += documents
        return [[float(len(self.seen))] * self._dimensions for _ in documents]


async def test_each_kind_of_text_gets_its_prefix() -> None:
    model = FakeModel()
    adapter = LocalEmbeddingAdapter(lambda: model)
    assert len(await adapter.embed_reviews(["a", "b"])) == 2
    assert len(await adapter.embed_question("c")) == 384
    assert model.seen == ["passage: a", "passage: b", "query: c"]


async def test_model_is_loaded_on_first_use_and_only_once() -> None:
    loads: list[int] = []
    model = FakeModel()

    def slow_loader() -> FakeModel:
        loads.append(threading.get_ident())
        time.sleep(0.1)
        return model

    adapter = LocalEmbeddingAdapter(slow_loader)
    assert await adapter.embed_reviews([]) == []
    assert loads == []

    ticks = 0

    async def tick() -> None:
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0.005)

    ticker = asyncio.create_task(tick())
    await asyncio.gather(*(adapter.embed_question(str(i)) for i in range(10)))
    ticker.cancel()
    assert len(loads) == 1
    assert len(model.seen) == 10
    # The loop kept running while the model loaded, in another thread.
    assert ticks > 5
    assert threading.get_ident() not in {*loads, *model.threads}


async def test_failed_load_is_tried_again() -> None:
    results: list[FakeModel | Exception] = [OSError("sem rede"), FakeModel()]

    def loader() -> FakeModel:
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    adapter = LocalEmbeddingAdapter(loader)
    with pytest.raises(EmbeddingProviderError, match="OSError"):
        await adapter.embed_question("a")
    assert len(await adapter.embed_question("a")) == 384


async def test_failure_never_carries_the_text() -> None:
    adapter = LocalEmbeddingAdapter(lambda: FakeModel(error=ValueError("bad: segredo")))
    with pytest.raises(EmbeddingProviderError) as caught:
        await adapter.embed_question("segredo")
    assert "segredo" not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__


async def test_unexpected_dimension_is_refused() -> None:
    adapter = LocalEmbeddingAdapter(lambda: FakeModel(dimensions=383))
    with pytest.raises(EmbeddingProviderError, match="shape"):
        await adapter.embed_question("a")


@pytest.mark.parametrize(("loaded", "accepted"), [(MODEL_REVISION, True), ("0" * 40, False)])
def test_only_the_pinned_revision_is_loaded(
    monkeypatch: pytest.MonkeyPatch, loaded: str, accepted: bool
) -> None:
    requested: list[Any] = []

    def fake_download(repo: str, filename: str, *, revision: str) -> str:
        requested.append(revision)
        return f"/cache/snapshots/{loaded}/{filename}"

    monkeypatch.setattr("huggingface_hub.hf_hub_download", fake_download)
    if accepted:
        assert download_model() == Path(f"/cache/snapshots/{MODEL_REVISION}/onnx")
    else:
        with pytest.raises(EmbeddingProviderError, match="pinned revision"):
            download_model()
    assert set(requested) == {MODEL_REVISION}
    assert len(requested) == len(local_embedding_adapter.MODEL_FILES)


@pytest.mark.real_model
@pytest.mark.skipif(
    os.environ.get("MESAIQ_RUN_MODEL_TESTS") != "1",
    reason="Set MESAIQ_RUN_MODEL_TESTS=1 to download and run the real model",
)
async def test_real_model() -> None:
    adapter = LocalEmbeddingAdapter()
    question = await adapter.embed_question("a comida demorou para chegar?")
    similar, unrelated = await adapter.embed_reviews(
        ["Esperei duas horas pelo meu pedido.", "A decoração do salão é linda."]
    )
    for vector in (question, similar, unrelated):
        assert len(vector) == 384
        assert math.sqrt(math.sumprod(vector, vector)) == pytest.approx(1, abs=1e-5)
    assert math.sumprod(question, similar) > math.sumprod(question, unrelated)
