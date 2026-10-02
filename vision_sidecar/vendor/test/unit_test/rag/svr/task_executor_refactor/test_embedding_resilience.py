"""Pinning tests for the resilient embedding encode (retry + batch splitting).

2026-07-03: one specific 16-text batch OOM'd the co-resident encoder on every
attempt across three reparse runs; backoff alone cannot clear a batch whose
combined token load exceeds momentary GPU headroom. Splitting must preserve
vector order and token counts, and single-text failures must surface.
"""

import asyncio

import numpy as np
import pytest

from rag.svr.task_executor_refactor.embedding_service import EmbeddingService


class _NoopLimiter:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


def _service(monkeypatch):
    import rag.svr.task_executor_refactor.embedding_service as es

    orig_sleep = asyncio.sleep

    async def fast_sleep(*_args):
        await orig_sleep(0)

    monkeypatch.setattr(es.asyncio, "sleep", fast_sleep)
    svc = EmbeddingService.__new__(EmbeddingService)

    class _Ctx:
        embed_limiter = _NoopLimiter()

    svc._task_context = _Ctx()
    return svc


class _SizeLimitedModel:
    """Encodes batches up to ``limit`` texts; larger batches raise (OOM-like)."""

    max_length = 512

    def __init__(self, limit):
        self.limit = limit
        self.calls = []

    def encode(self, txts):
        self.calls.append(len(txts))
        if len(txts) > self.limit:
            raise RuntimeError("500 Server Error: CUDA OOM")
        return np.arange(len(txts) * 2, dtype=float).reshape(len(txts), 2), len(txts)


@pytest.mark.p1
async def test_persistent_batch_failure_splits_and_preserves_order(monkeypatch):
    svc = _service(monkeypatch)
    model = _SizeLimitedModel(limit=2)
    vts, count = await svc._encode_batch_resilient([f"t{i}" for i in range(8)], model)
    assert vts.shape == (8, 2)
    assert count == 8
    assert max(model.calls) == 8 and 2 in model.calls  # split actually happened


@pytest.mark.p1
async def test_single_text_failure_surfaces(monkeypatch):
    svc = _service(monkeypatch)
    model = _SizeLimitedModel(limit=0)  # everything fails
    with pytest.raises(RuntimeError):
        await svc._encode_batch_resilient(["only"], model)


@pytest.mark.p1
async def test_healthy_batch_encodes_once(monkeypatch):
    svc = _service(monkeypatch)
    model = _SizeLimitedModel(limit=16)
    vts, count = await svc._encode_batch_resilient([f"t{i}" for i in range(5)], model)
    assert vts.shape == (5, 2) and count == 5
    assert model.calls == [5]


class _LengthLimitedModel:
    """Encodes only texts shorter than ``char_limit`` (headroom-bound encoder)."""

    max_length = 100000
    def __init__(self, char_limit):
        self.char_limit = char_limit
        self.calls = []

    def encode(self, txts):
        self.calls.append([len(t) for t in txts])
        if any(len(t) >= self.char_limit for t in txts):
            raise RuntimeError("500 Server Error: CUDA OOM")
        return np.ones((len(txts), 2)), len(txts)


@pytest.mark.p1
async def test_oversized_single_text_embeds_prefix(monkeypatch):
    svc = _service(monkeypatch)
    model = _LengthLimitedModel(char_limit=3000)
    vts, count = await svc._encode_batch_resilient(["x" * 10000], model)
    assert vts.shape == (1, 2) and count == 1
    assert min(min(c) for c in model.calls) < 3000  # prefix actually shrank


@pytest.mark.p1
async def test_short_text_failure_still_surfaces(monkeypatch):
    svc = _service(monkeypatch)
    model = _LengthLimitedModel(char_limit=0)  # encoder genuinely down
    with pytest.raises(RuntimeError):
        await svc._encode_batch_resilient(["short text"], model)
