"""Pins for the retrieval-side warm-up.

Measured on the live deployment: the first retrieval in a fresh process took
23-41s while the same query in steady state took ~3s, and the dominant term was
the LAZY load of the sparse encoder — `naver/splade-v3-distilbert` alone took
15.73s, after which encodes cost 0.01s. Nothing warmed it, so the first chat after
every restart paid that, and it presented as slow retrieval rather than a one-off
model load.
"""

import os
from unittest.mock import patch

from api import retrieval_warmup


def test_the_models_to_warm_are_read_from_the_datasets():
    """Never a hardcoded model list: whichever sparse mode/model the vision
    datasets actually declare is what gets warmed."""
    rows = [
        type("KB", (), {"parser_config": {"enable_vision_rag": True, "vision_sparse_mode": "sentence_transformers", "vision_sparse_model_id": "naver/splade-v3-distilbert"}})(),
        type("KB", (), {"parser_config": {"enable_vision_rag": True, "vision_sparse_mode": "fastembed", "vision_sparse_model_id": "prithivida/Splade_PP_en_v1"}})(),
    ]
    with patch("api.db.db_models.Knowledgebase.select", return_value=rows):
        assert retrieval_warmup._declared_sparse_models() == {
            ("sentence_transformers", "naver/splade-v3-distilbert"),
            ("fastembed", "prithivida/Splade_PP_en_v1"),
        }


def test_a_dataset_without_vision_or_without_sparse_warms_nothing():
    """A deployment that does not use these models must not load them."""
    rows = [
        type("KB", (), {"parser_config": {"enable_vision_rag": False, "vision_sparse_mode": "sentence_transformers"}})(),
        type("KB", (), {"parser_config": {"enable_vision_rag": True, "vision_sparse_mode": "off"}})(),
        type("KB", (), {"parser_config": {}})(),
    ]
    with patch("api.db.db_models.Knowledgebase.select", return_value=rows):
        assert retrieval_warmup._declared_sparse_models() == set()


def test_a_warm_up_failure_is_swallowed_and_LOGGED(caplog):
    """This is an optimisation. A model that cannot be pre-loaded must fall back
    to loading lazily — never break startup. Swallowing it SILENTLY would be the
    bug: the operator would never learn the warm-up stopped working."""
    with (
        patch.object(retrieval_warmup, "_declared_sparse_models", return_value={("sentence_transformers", "x")}),
        patch("rag.utils.vision_sparse.get_vision_sparse_model", side_effect=RuntimeError("no weights")),
        caplog.at_level("ERROR"),
    ):
        retrieval_warmup._warm()  # must not raise
    assert any("no weights" in r.getMessage() or r.exc_info for r in caplog.records), "the failure was swallowed without a log"


def test_an_unreadable_dataset_table_does_not_raise(caplog):
    with (
        patch.object(retrieval_warmup, "_declared_sparse_models", side_effect=RuntimeError("db down")),
        caplog.at_level("ERROR"),
    ):
        retrieval_warmup._warm()  # must not raise
    assert caplog.records, "a failed dataset read was swallowed silently"


def test_nothing_is_warmed_when_the_doc_engine_is_not_qdrant():
    """The request path returns before Vision RAG unless the engine is Qdrant
    (rag/nlp/search.py:271), so on any other engine these models are never used —
    loading them would burn startup time and memory for nothing."""
    from common import settings

    with patch.object(settings, "DOC_ENGINE_QDRANT", False):
        assert retrieval_warmup._declared_sparse_models() == set()


def test_warm_reads_the_datasets_and_loads_exactly_what_they_declare():
    """Pins the WIRING, not just the helper: _warm must feed each declared
    (mode, model) pair to the loader."""
    loaded = []

    class _Model:
        def encode_queries(self, text):
            return None, 0

    def _fake_loader(mode, model_name=None):
        loaded.append((mode, model_name))
        return _Model()

    with (
        patch.object(retrieval_warmup, "_declared_sparse_models",
                     return_value={("sentence_transformers", "a"), ("fastembed", "b")}),
        patch("rag.utils.vision_sparse.get_vision_sparse_model", _fake_loader),
    ):
        retrieval_warmup._warm()
    assert sorted(loaded) == [("fastembed", "b"), ("sentence_transformers", "a")]


def test_warming_actually_exercises_the_model_not_just_constructs_it():
    """Some backends construct lazily, so building the object proves nothing —
    one encode is what forces the weights in. Without this, the 15.73s would
    simply move to the first user query again."""
    encoded = []

    class _Model:
        def encode_queries(self, text):
            encoded.append(text)
            return None, 0

    with (
        patch.object(retrieval_warmup, "_declared_sparse_models", return_value={("sentence_transformers", "m")}),
        patch("rag.utils.vision_sparse.get_vision_sparse_model", return_value=_Model()),
    ):
        retrieval_warmup._warm()
    assert encoded, "the warm-up never ran an encode, so the weights may still be unloaded"


def test_the_warm_up_can_be_turned_off():
    with patch.dict(os.environ, {retrieval_warmup.WARMUP_DISABLED_ENV: "1"}, clear=False):
        assert retrieval_warmup.start_retrieval_warmup() is None


def test_the_warm_up_never_blocks_startup():
    """It runs on a daemon thread: a slow model load must not delay serving. The
    warm-up here BLOCKS, so a synchronous implementation would hang this test
    rather than pass it."""
    import threading
    import time

    release = threading.Event()

    def _slow():
        release.wait(timeout=10)

    with patch.object(retrieval_warmup, "_warm", _slow):
        started = time.perf_counter()
        thread = retrieval_warmup.start_retrieval_warmup()
        elapsed = time.perf_counter() - started
    assert thread is not None and thread.daemon
    assert elapsed < 1.0, f"startup waited {elapsed:.2f}s for the warm-up"
    release.set()
    thread.join(timeout=5)


def test_the_server_starts_the_warm_up_on_both_paths():
    """Debug and non-debug startup both have to warm, or the developer path keeps
    the 15.73s first query and the regression goes unnoticed locally."""
    import ast
    import pathlib

    tree = ast.parse(pathlib.Path("api/ragflow_server.py").read_text())

    def _starts_warmup(nodes):
        return any(
            isinstance(n, ast.Call) and getattr(n.func, "id", "") == "start_retrieval_warmup_thread"
            for body in nodes
            for n in ast.walk(body)
        )

    branches = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.If) and "RuntimeConfig.DEBUG" in ast.unparse(node.test)
    ]
    assert branches, "the debug/non-debug startup split is gone — re-check this pin"
    covered = [b for b in branches if _starts_warmup(b.body) and _starts_warmup(b.orelse)]
    assert covered, "the warm-up is not started on BOTH the debug and non-debug startup branches"
