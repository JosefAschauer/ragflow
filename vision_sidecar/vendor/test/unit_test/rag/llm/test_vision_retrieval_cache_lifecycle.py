import numpy as np
import pytest
import torch

from rag.llm import vision_retrieval_model
from rag.llm.vision_retrieval_model import HuggingFaceVisionRetrieval


class _FakeAdapter:
    @staticmethod
    def encode_visual_query(model, processor, device, query):
        assert model is not None
        assert processor is not None
        assert device is not None
        return np.array([[1.0, float(len(query))]], dtype=np.float32)

    @staticmethod
    def encode_visual_pages(model, processor, device, images):
        assert model is not None
        assert processor is not None
        assert device is not None
        return [np.array([[1.0, float(index)]], dtype=np.float32) for index, _ in enumerate(images)]


class _FakeTimer:
    created = []

    def __init__(self, interval, function, args=None, kwargs=None):
        self.interval = interval
        self.function = function
        self.args = args or ()
        self.kwargs = kwargs or {}
        self.daemon = False
        self.started = False
        self.cancelled = False
        self.__class__.created.append(self)

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True

    def fire(self):
        # Deliberately execute even after cancel() to model a callback that was
        # already queued. The cache generation guard must make that harmless.
        self.function(*self.args, **self.kwargs)


@pytest.fixture(autouse=True)
def _clear_local_vision_cache(monkeypatch):
    monkeypatch.setenv(HuggingFaceVisionRetrieval._CACHE_TTL_ENV, "-1")
    # Hermetic credentials: `_hf_token("")` falls back to these, and the cache
    # key fingerprints the resolved token — an HF_TOKEN in the developer's
    # shell must not change what the assertions below see.
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HF_API_KEY", raising=False)
    HuggingFaceVisionRetrieval.evict_idle_models()
    _FakeTimer.created.clear()
    yield
    HuggingFaceVisionRetrieval.evict_idle_models()
    _FakeTimer.created.clear()


def _install_fake_loader(monkeypatch, *, device_type="cpu"):
    loaded_entries = []

    def fake_load(cls, model_name, *, base_url="", token=None):
        entry = vision_retrieval_model._CachedVisionResources(
            adapter=_FakeAdapter,
            model=object(),
            processor=object(),
            device=torch.device(device_type),
        )
        loaded_entries.append(entry)
        return entry

    monkeypatch.setattr(HuggingFaceVisionRetrieval, "_load_cache_entry", classmethod(fake_load))
    return loaded_entries


def test_positive_ttl_ignores_stale_timer_and_never_evicts_active_model(monkeypatch):
    monkeypatch.setenv(HuggingFaceVisionRetrieval._CACHE_TTL_ENV, "60")
    monkeypatch.setattr(vision_retrieval_model.threading, "Timer", _FakeTimer)
    loaded_entries = _install_fake_loader(monkeypatch)

    model = HuggingFaceVisionRetrieval(key="", model_name="local/test")

    assert len(loaded_entries) == 1
    assert len(_FakeTimer.created) == 1
    first_timer = _FakeTimer.created[0]
    assert first_timer.started is True
    assert first_timer.daemon is True
    assert first_timer.interval == 60

    cache_key, entry = model._acquire_cache_entry(model.model_name)
    assert first_timer.cancelled is True
    assert model.evict_idle_models() == 0

    first_timer.fire()
    assert model._instances[cache_key] is entry

    model._release_cache_entry(cache_key, entry)
    assert len(_FakeTimer.created) == 2
    current_timer = _FakeTimer.created[1]

    first_timer.fire()
    assert model._instances[cache_key] is entry

    current_timer.fire()
    assert cache_key not in model._instances
    assert entry.model is None
    assert entry.processor is None


def test_zero_ttl_reloads_on_next_use_and_releases_each_idle_entry(monkeypatch):
    monkeypatch.setenv(HuggingFaceVisionRetrieval._CACHE_TTL_ENV, "0")
    loaded_entries = _install_fake_loader(monkeypatch)

    model = HuggingFaceVisionRetrieval(key="", model_name="local/test")

    assert len(loaded_entries) == 1
    assert model._instances == {}

    query_embedding, token_count = model.encode_visual_query("abc")

    np.testing.assert_allclose(query_embedding, np.array([[1.0, 3.0]], dtype=np.float32))
    assert token_count == 0
    assert len(loaded_entries) == 2
    assert model._instances == {}


def test_negative_ttl_preserves_legacy_process_lifetime_cache(monkeypatch):
    monkeypatch.setenv(HuggingFaceVisionRetrieval._CACHE_TTL_ENV, "-1")
    loaded_entries = _install_fake_loader(monkeypatch)

    model = HuggingFaceVisionRetrieval(key="", model_name="local/test")
    model.encode_visual_query("first")
    model.encode_visual_query("second")

    assert len(loaded_entries) == 1
    assert len(model._instances) == 1
    assert model.adapter is None
    assert model.model is None
    assert model.processor is None
    assert model.device is None
    assert _FakeTimer.created == []


def test_cuda_eviction_runs_allocator_cleanup(monkeypatch):
    monkeypatch.setenv(HuggingFaceVisionRetrieval._CACHE_TTL_ENV, "0")
    _install_fake_loader(monkeypatch, device_type="cuda")
    empty_cache_calls = []
    collect_calls = []
    monkeypatch.setattr(vision_retrieval_model.torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(vision_retrieval_model.torch.cuda, "empty_cache", lambda: empty_cache_calls.append(True))
    monkeypatch.setattr(vision_retrieval_model.gc, "collect", lambda: collect_calls.append(True))

    HuggingFaceVisionRetrieval(key="", model_name="local/test")

    assert empty_cache_calls == [True]
    assert collect_calls == [True]


def test_invalid_ttl_falls_back_to_five_minutes(monkeypatch, caplog):
    monkeypatch.setenv(HuggingFaceVisionRetrieval._CACHE_TTL_ENV, "not-a-number")
    monkeypatch.setattr(vision_retrieval_model.threading, "Timer", _FakeTimer)
    _install_fake_loader(monkeypatch)

    HuggingFaceVisionRetrieval(key="", model_name="local/test")

    assert len(_FakeTimer.created) == 1
    assert _FakeTimer.created[0].interval == 300
    assert "using default 300s" in caplog.text


def test_same_model_name_at_different_endpoints_does_not_share_weights(monkeypatch):
    """Cache-key contract (codex review 2026-08-10): the process cache key is
    (class, model name, normalized endpoint, credential fingerprint). Two
    configurations that resolve DIFFERENT snapshots under one model name must
    never share an entry — otherwise tenant B is served tenant A's weights.
    """
    loaded_entries = _install_fake_loader(monkeypatch)

    HuggingFaceVisionRetrieval(key="", model_name="local/test", base_url="https://mirror-a.example")
    HuggingFaceVisionRetrieval(key="", model_name="local/test", base_url="https://mirror-b.example/")

    assert len(loaded_entries) == 2
    assert len(HuggingFaceVisionRetrieval._instances) == 2


def test_same_model_name_with_different_tokens_does_not_share_weights(monkeypatch):
    """Same contract, credential leg: two explicit tokens can resolve different
    snapshots of one gated model, and the raw token must not appear in the key
    (it would leak into cache-path log messages)."""
    loaded_entries = _install_fake_loader(monkeypatch)

    HuggingFaceVisionRetrieval(key="token-one", model_name="local/test")
    HuggingFaceVisionRetrieval(key="token-two", model_name="local/test")

    assert len(loaded_entries) == 2
    assert len(HuggingFaceVisionRetrieval._instances) == 2
    for cache_key in HuggingFaceVisionRetrieval._instances:
        assert "token-one" not in repr(cache_key)
        assert "token-two" not in repr(cache_key)


def test_identical_configuration_shares_one_cache_entry(monkeypatch):
    """The key's extra legs must not OVER-segment: the same name, endpoint and
    credentials are one cached model (endpoint normalization included)."""
    loaded_entries = _install_fake_loader(monkeypatch)

    HuggingFaceVisionRetrieval(key="", model_name="local/test", base_url="https://mirror-a.example/")
    HuggingFaceVisionRetrieval(key="", model_name="local/test", base_url="https://mirror-a.example")

    assert len(loaded_entries) == 1
    assert len(HuggingFaceVisionRetrieval._instances) == 1
