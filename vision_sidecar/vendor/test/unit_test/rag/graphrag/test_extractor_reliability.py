#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#
"""Reliability contract for provider-independent GraphRAG extraction."""

import asyncio
import inspect
import logging

import networkx as nx
import pytest

import rag.graphrag.general.extractor as extractor_module
import rag.graphrag.general.index as index_module
import rag.utils.redis_conn as redis_conn_module
from common.exceptions import TaskCanceledException
from rag.graphrag.general.extractor import (
    Extractor,
    GraphRAGContentUnsplittable,
    GraphRAGExtractionError,
    GraphRAGNonScalingOutput,
    GraphRAGOutputTruncated,
    GraphRAGPromptTooLarge,
    GraphRAGProviderUnavailable,
    GraphRAGRateLimitUnavailable,
    GraphRAGRequestTimedOut,
)
from rag.graphrag.general.graph_extractor import GraphExtractor as GeneralGraphExtractor
from rag.graphrag.general.index import (
    _load_post_merge_phase_state,
    _nonnegative_int_config,
    _ProviderRecoveryGate,
    _raise_for_failed_documents,
    _run_through_provider_outages,
    _run_with_idle_timeout,
    _run_with_retry,
    generate_subgraph,
    run_graphrag_for_kb,
)
from rag.graphrag.light.graph_extractor import GraphExtractor as LightGraphExtractor
from rag.graphrag.progress import GraphRAGProgress
from rag.graphrag.checkpoints import graphrag_write_lock_key
from rag.llm.chat_model import LENGTH_NOTIFICATION_EN


class _RecordingLLM:
    llm_name = "fake"
    max_length = 32768

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.stream_calls = []

    async def async_chat(self, system, history, conf):
        self.calls.append((system, [dict(message) for message in history], dict(conf)))
        return self.responses.pop(0)

    async def async_chat_streamly(self, system, history, conf):
        self.stream_calls.append((system, [dict(message) for message in history], dict(conf)))
        for response in self.responses:
            yield response


def test_graph_extraction_rpm_config_has_no_positive_upper_clamp():
    assert _nonnegative_int_config({"rpm": 50000}, "rpm", 0) == 50000
    assert _nonnegative_int_config({"rpm": 0}, "rpm", 10) == 0
    assert _nonnegative_int_config({"rpm": -1}, "rpm", 0) == 0


def test_graph_extraction_rpm_bucket_is_scoped_to_the_dataset():
    llm = _RecordingLLM([])
    llm.tenant_id = "tenant-1"

    kb_one = Extractor(llm, max_requests_per_minute=1, rate_limit_scope="kb-1")
    kb_two = Extractor(llm, max_requests_per_minute=100, rate_limit_scope="kb-2")
    same_kb = Extractor(llm, max_requests_per_minute=50, rate_limit_scope="kb-1")

    assert kb_one._rate_limit_key() != kb_two._rate_limit_key()
    assert kb_one._rate_limit_key() == same_kb._rate_limit_key()
    assert "rate_limit_scope=kb_id" in inspect.getsource(run_graphrag_for_kb)
    assert "rate_limit_scope=kb_id" in inspect.getsource(generate_subgraph)


def test_subgraph_checkpoint_write_reuses_pause_generation_and_rejects_late_rebuild_worker(monkeypatch):
    """A document-store checkpoint is fenced by the same lease as a full wipe."""
    events = []
    active_generation = {"value": 0}

    class _WriteLock:
        timeout = 1200

        def __init__(self, key, **_kwargs):
            events.append(("lock-init", key))

        @staticmethod
        def acquire():
            events.append(("lock-acquire",))
            return True

        @staticmethod
        def renew():
            return True

        @staticmethod
        def release():
            events.append(("lock-release",))

    class _Store:
        def delete(self, *_args):
            events.append(("delete",))

        def insert(self, *_args):
            events.append(("insert",))
            return []

    class _Extractor:
        def __init__(self, *_args, **_kwargs):
            pass

        async def __call__(self, *_args, **_kwargs):
            return ([{"entity_name": "NODE", "entity_type": "entity", "description": "saved"}], [])

    async def _passthrough(func, *args, **kwargs):
        return func(*args, **kwargs)

    async def _not_in_graph(*_args, **_kwargs):
        return False

    monkeypatch.setattr(index_module, "RedisDistributedLock", _WriteLock)
    monkeypatch.setattr(index_module, "thread_pool_exec", _passthrough)
    monkeypatch.setattr(index_module, "checkpoint_generation", lambda *_args: active_generation["value"])
    monkeypatch.setattr(index_module, "does_graph_contains", _not_in_graph)
    monkeypatch.setattr(index_module, "tidy_graph", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(index_module, "_has_cancel_and_exit", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(index_module.settings, "docStoreConn", _Store())
    monkeypatch.setattr(index_module.search, "index_name", lambda tenant_id: f"index_{tenant_id}")
    # RC-166: "kb-1" has no dataset row and no domain metadata, so no symbol domain (contract OFF, None), as the
    # database answered.
    from api.db.services import vision_pipeline

    monkeypatch.setattr(vision_pipeline, "detect_symbol_domains", lambda _kb_ids: None)

    kwargs = dict(
        extractor=_Extractor,
        tenant_id="tenant-1",
        kb_id="kb-1",
        doc_id="doc-1",
        chunks=["source"],
        language="English",
        entity_types=["entity"],
        llm_bdl=type("LLM", (), {"llm_name": "fake", "max_length": 8192})(),
        embed_bdl=None,
        callback=lambda **_kwargs: None,
        task_id="old-task",
        checkpoint_generation_id=0,
        write_lock_acquire_timeout_seconds=1,
    )

    # A normal pause/resume has not advanced generation, so the compatible
    # document-store checkpoint is still saved.
    assert asyncio.run(generate_subgraph(**kwargs)) is not None
    assert events.count(("delete",)) == 1
    assert events.count(("insert",)) == 1

    # The full wipe advances while the old task is late. Its subsequent write
    # obtains the same KB lease, observes the changed generation, and leaves
    # the rebuilt document store untouched.
    active_generation["value"] = 1
    before_stale_save = list(events)
    with pytest.raises(TaskCanceledException, match="generation changed"):
        asyncio.run(generate_subgraph(**kwargs))
    assert events[: len(before_stale_save)] == before_stale_save
    assert events.count(("delete",)) == 1
    assert events.count(("insert",)) == 1
    assert all(event[1] == graphrag_write_lock_key("kb-1") for event in events if event[0] == "lock-init")
    assert events.count(("lock-release",)) == 2
    persistent_lock_source = inspect.getsource(index_module._acquire_persistent_write_lock)
    assert "thread_pool_exec(lock.acquire)" in persistent_lock_source
    assert "_has_cancel_and_exit" not in persistent_lock_source


def test_merge_and_post_merge_leases_verify_the_captured_generation_before_writes():
    source = inspect.getsource(run_graphrag_for_kb)
    assert source.count("_assert_captured_generation(") >= 2
    assert "_new_graphrag_write_lock(kb_id" in source
    assert "graphrag_write_lock_key(kb_id)" in inspect.getsource(index_module._new_graphrag_write_lock)


def test_set_graph_routes_every_document_store_mutation_through_lease_tracking():
    source = inspect.getsource(index_module.set_graph)
    assert "persistent_store_exec(settings.docStoreConn.delete" in source
    assert "insert_chunks_bounded(chunks" in source
    assert "thread_pool_exec(settings.docStoreConn.delete" not in source
    assert "thread_pool_exec(settings.docStoreConn.insert" not in source


def test_runtime_generation_read_stays_off_the_event_loop():
    source = inspect.getsource(run_graphrag_for_kb)
    assert "checkpoint_generation_id = await thread_pool_exec(checkpoint_generation, tenant_id, kb_id)" in source
    assert "checkpoint_generation_id = checkpoint_generation(tenant_id, kb_id)" not in source


def _configure_generation_fence_runtime(monkeypatch, *, flip_on_lock_acquire: int):
    """Set up a real GraphRAG run that reaches the selected KB write lease."""
    active_generation = {"value": 0}
    lock_acquires = []
    protected_writes = []

    class _WriteLock:
        timeout = 1200

        def __init__(self, *_args, **_kwargs):
            pass

        def acquire(self):
            lock_acquires.append(True)
            if len(lock_acquires) == flip_on_lock_acquire:
                active_generation["value"] = 1
            return True

        @staticmethod
        def renew():
            return True

        @staticmethod
        def release():
            return None

    async def _passthrough(func, *args, **kwargs):
        return func(*args, **kwargs)

    async def _empty_checkpoints(*_args, **_kwargs):
        return {}

    async def _no_op(*_args, **_kwargs):
        return None

    async def _existing_subgraph(*_args, **_kwargs):
        graph = nx.Graph()
        graph.add_node("saved")
        graph.graph["source_id"] = ["doc-1"]
        return graph

    async def _no_global_graph(*_args, **_kwargs):
        return None

    monkeypatch.setattr(index_module, "RedisDistributedLock", _WriteLock)
    monkeypatch.setattr(index_module, "thread_pool_exec", _passthrough)
    monkeypatch.setattr(index_module, "checkpoint_generation", lambda *_args: active_generation["value"])
    monkeypatch.setattr(index_module, "load_checkpoints", _empty_checkpoints)
    monkeypatch.setattr(index_module, "cleanup_checkpoints", _no_op)
    monkeypatch.setattr(index_module, "load_subgraph_from_store", _existing_subgraph)
    monkeypatch.setattr(index_module, "get_graph", _no_global_graph)
    monkeypatch.setattr(index_module, "clear_phase_markers", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(index_module, "_has_cancel_and_exit", lambda *_args, **_kwargs: None)
    return active_generation, lock_acquires, protected_writes


def test_generation_flip_before_merge_rejects_all_persistent_writes(monkeypatch):
    _active_generation, lock_acquires, protected_writes = _configure_generation_fence_runtime(
        monkeypatch,
        flip_on_lock_acquire=1,
    )

    async def must_not_merge(*_args, **_kwargs):
        protected_writes.append("merge")
        raise AssertionError("stale merge must not persist")

    monkeypatch.setattr(index_module, "merge_subgraph", must_not_merge)

    with pytest.raises(TaskCanceledException, match="generation changed"):
        asyncio.run(
            run_graphrag_for_kb(
                {"tenant_id": "tenant-1", "kb_id": "kb-1", "id": "old-task"},
                ["doc-1"],
                "English",
                {"graphrag": {}},
                _RecordingLLM([]),
                object(),
                lambda **_kwargs: None,
                with_resolution=False,
                with_community=False,
            )
        )

    assert len(lock_acquires) == 1
    assert protected_writes == []


def test_generation_flip_before_post_merge_rejects_all_post_merge_writes(monkeypatch):
    _active_generation, lock_acquires, protected_writes = _configure_generation_fence_runtime(
        monkeypatch,
        flip_on_lock_acquire=2,
    )
    merge_attempts = []

    async def merge_without_persisting(_tenant_id, _kb_id, doc_id, subgraph, *_args, **_kwargs):
        merge_attempts.append(doc_id)
        return subgraph

    async def must_not_resolve(*_args, **_kwargs):
        protected_writes.append("resolution")
        raise AssertionError("stale post-merge task must not persist")

    monkeypatch.setattr(index_module, "merge_subgraph", merge_without_persisting)
    monkeypatch.setattr(index_module, "resolve_entities", must_not_resolve)
    monkeypatch.setattr(index_module, "set_phase_marker", lambda *_args, **_kwargs: protected_writes.append("marker"))
    monkeypatch.setattr(index_module, "has_phase_marker", lambda *_args, **_kwargs: False)

    with pytest.raises(TaskCanceledException, match="generation changed"):
        asyncio.run(
            run_graphrag_for_kb(
                {"tenant_id": "tenant-1", "kb_id": "kb-1", "id": "old-task"},
                ["doc-1"],
                "English",
                {"graphrag": {}},
                _RecordingLLM([]),
                object(),
                lambda **_kwargs: None,
                with_resolution=True,
                with_community=False,
            )
        )

    assert merge_attempts == ["doc-1"]
    assert len(lock_acquires) == 2
    assert protected_writes == []


def test_concurrent_merge_is_visible_to_post_merge_phases(monkeypatch):
    """Task B lands during task A's lock handoff; A must use B's nodes/state."""
    graph = nx.Graph()
    graph.add_node("task-a")
    markers = {"resolution_done": True, "community_done": True}
    handoff_started = asyncio.Event()
    merge_landed = asyncio.Event()

    async def current_graph(_tenant_id, _kb_id):
        return graph.copy()

    def marker(_kb_id, phase, **_kwargs):
        return markers[phase]

    async def task_b_merge():
        await handoff_started.wait()
        graph.add_node("task-b")
        markers.update(resolution_done=False, community_done=False)
        merge_landed.set()

    async def task_a_reacquire():
        handoff_started.set()
        await merge_landed.wait()
        return await _load_post_merge_phase_state("tenant", "kb", True, True)

    monkeypatch.setattr("rag.graphrag.general.index.get_graph", current_graph)
    monkeypatch.setattr("rag.graphrag.general.index.has_phase_marker", marker)

    async def scenario():
        return await asyncio.gather(task_a_reacquire(), task_b_merge())

    state, _ = asyncio.run(scenario())
    refreshed_graph, resolution_pending, community_pending, anchors = state

    assert set(refreshed_graph.nodes()) == {"task-a", "task-b"}
    assert resolution_pending is True
    assert community_pending is True
    assert anchors == {"task-a", "task-b"}


@pytest.fixture(autouse=True)
def no_cache(monkeypatch):
    monkeypatch.setattr(extractor_module, "get_llm_cache", lambda *args, **kwargs: "")
    monkeypatch.setattr(extractor_module, "set_llm_cache", lambda *args, **kwargs: None)


def test_async_chat_caps_both_modern_and_legacy_model_adapters():
    llm = _RecordingLLM(["ok"])
    extractor = Extractor(llm, max_completion_tokens=256)

    assert asyncio.run(extractor._async_chat("system", [{"role": "user", "content": "hello"}])) == "ok"

    conf = llm.calls[0][2]
    assert conf["max_completion_tokens"] == 256
    assert conf["max_tokens"] == 256


def test_async_chat_logs_deployment_global_concurrency_without_a_fake_numeric_cap(caplog):
    llm = _RecordingLLM(["global", "dataset"])
    global_extractor = Extractor(llm, max_completion_tokens=256, max_concurrent_requests=17)
    dataset_extractor = Extractor(
        llm,
        max_completion_tokens=256,
        max_concurrent_requests=3,
        request_semaphore=asyncio.Semaphore(3),
    )

    with caplog.at_level(logging.INFO):
        assert asyncio.run(global_extractor._async_chat("system", [{"role": "user", "content": "one"}])) == "global"
        assert asyncio.run(dataset_extractor._async_chat("system", [{"role": "user", "content": "two"}])) == "dataset"

    request_logs = [record.getMessage() for record in caplog.records if "GraphRAG LLM request profile=" in record.getMessage()]
    assert any("max_concurrent=global" in message for message in request_logs)
    assert any("max_concurrent=3" in message for message in request_logs)


def test_rpm_admission_retries_before_any_request_concurrency_permit(monkeypatch):
    llm = _RecordingLLM(["ok"])
    request_semaphore = asyncio.Semaphore(1)
    chat_semaphore = asyncio.Semaphore(1)
    limiter_attempts = []
    limiter_semaphore_states = []

    class _Limiter:
        REDIS = object()

        def lua_token_bucket(self, **_kwargs):
            limiter_attempts.append(True)
            limiter_semaphore_states.append((request_semaphore.locked(), chat_semaphore.locked()))
            if len(limiter_attempts) == 1:
                raise RuntimeError("transient Redis failure")
            return [1, 0]

    async def _passthrough(func, *args, **kwargs):
        return func(*args, **kwargs)

    sleeps = []

    async def _no_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr(redis_conn_module, "REDIS_CONN", _Limiter())
    monkeypatch.setattr(extractor_module, "thread_pool_exec", _passthrough)
    monkeypatch.setattr(extractor_module.asyncio, "sleep", _no_sleep)
    monkeypatch.setattr(extractor_module, "chat_limiter", chat_semaphore)
    extractor = Extractor(
        llm,
        max_requests_per_minute=60,
        request_semaphore=request_semaphore,
    )

    assert asyncio.run(extractor._async_chat("", [{"role": "user", "content": "extract"}])) == "ok"
    assert len(limiter_attempts) == 2
    assert limiter_semaphore_states == [(False, False), (False, False)]
    assert sleeps == [extractor_module.RPM_REDIS_ADMISSION_INITIAL_BACKOFF_SECONDS]


def test_rpm_admission_fails_closed_after_bounded_redis_retries(monkeypatch):
    llm = _RecordingLLM(["must not be called"])
    attempts = []

    class _UnavailableLimiter:
        REDIS = object()

        def lua_token_bucket(self, **_kwargs):
            attempts.append(True)
            raise RuntimeError("Redis unavailable")

    async def _passthrough(func, *args, **kwargs):
        return func(*args, **kwargs)

    async def _no_sleep(_seconds):
        return None

    monkeypatch.setattr(redis_conn_module, "REDIS_CONN", _UnavailableLimiter())
    monkeypatch.setattr(extractor_module, "thread_pool_exec", _passthrough)
    monkeypatch.setattr(extractor_module.asyncio, "sleep", _no_sleep)
    extractor = Extractor(llm, max_requests_per_minute=60, request_semaphore=asyncio.Semaphore(1))

    with pytest.raises(GraphRAGRateLimitUnavailable, match="RPM admission"):
        asyncio.run(extractor._async_chat("", [{"role": "user", "content": "extract"}]))

    assert len(attempts) == extractor_module.RPM_REDIS_ADMISSION_ATTEMPTS
    assert llm.calls == []


def test_lock_acquisition_is_offloaded_from_the_event_loop(monkeypatch):
    offloaded = []

    class _Lock:
        @staticmethod
        def acquire():
            return True

    async def _passthrough(func, *args, **kwargs):
        offloaded.append(func.__name__)
        return func(*args, **kwargs)

    monkeypatch.setattr(index_module, "thread_pool_exec", _passthrough)
    monkeypatch.setattr(index_module, "_has_cancel_and_exit", lambda *_args, **_kwargs: None)

    asyncio.run(index_module._acquire_lock(_Lock(), "test lock", 1, None, "task-1"))

    assert offloaded == ["acquire"]
    assert "await thread_pool_exec(lock.acquire)" in inspect.getsource(index_module._acquire_lock)


def test_async_chat_prepends_generic_operator_system_prefix():
    llm = _RecordingLLM(["ok"])
    extractor = Extractor(llm, system_prompt_prefix=" /no_think ")

    assert asyncio.run(extractor._async_chat("extract entities", [{"role": "user", "content": "text"}])) == "ok"
    assert llm.calls[0][0] == "/no_think\nextract entities"


def test_async_chat_can_collect_provider_independent_streaming_response():
    llm = _RecordingLLM(["par", "partial", "partial response"])
    extractor = Extractor(llm, max_completion_tokens=256, stream=True)

    response = asyncio.run(extractor._async_chat("system", [{"role": "user", "content": "hello"}]))

    assert response == "partial response"
    assert llm.calls == []
    assert llm.stream_calls[0][2]["max_completion_tokens"] == 256


def test_async_chat_budgets_the_complete_history_without_dropping_messages():
    llm = _RecordingLLM(["must not be called"])
    extractor = Extractor(llm, max_completion_tokens=32, max_prompt_tokens=40)
    history = [
        {"role": "user", "content": "first " * 40},
        {"role": "assistant", "content": "second " * 40},
        {"role": "user", "content": "continue"},
    ]

    with pytest.raises(GraphRAGPromptTooLarge, match="complete request"):
        asyncio.run(extractor._async_chat("system", history))

    assert llm.calls == []


def test_truncated_output_is_rejected_instead_of_cached_as_a_partial_graph():
    llm = _RecordingLLM([f"partial extraction{LENGTH_NOTIFICATION_EN}"])
    extractor = Extractor(llm, max_completion_tokens=32)

    with pytest.raises(GraphRAGOutputTruncated, match="truncated"):
        asyncio.run(extractor._async_chat("", [{"role": "user", "content": "extract"}]))


def test_provider_context_rejection_uses_the_same_lossless_split_path():
    llm = _RecordingLLM(["**ERROR**: maximum context length exceeded"])
    extractor = Extractor(llm, max_completion_tokens=32)

    with pytest.raises(GraphRAGPromptTooLarge, match="provider rejected"):
        asyncio.run(extractor._async_chat("", [{"role": "user", "content": "extract"}]))


def test_provider_error_envelope_fails_loudly_instead_of_parsing_an_empty_graph():
    llm = _RecordingLLM(["**ERROR**: MODEL_ERROR - provider function not found"])
    extractor = Extractor(llm, max_completion_tokens=32)

    with pytest.raises(GraphRAGExtractionError, match="provider function not found"):
        asyncio.run(extractor._async_chat("", [{"role": "user", "content": "extract"}]))


def test_provider_degraded_envelope_is_not_guessed_at_by_the_extractor():
    """A provider reporting its own degradation with a caller-fault status is
    indistinguishable from a real bad request by inspection — the extractor
    raises the plain failure and the gate's probe settles which it was."""
    llm = _RecordingLLM(["**ERROR**: INVALID_REQUEST - 400: DEGRADED function cannot be invoked"])
    extractor = Extractor(llm, max_completion_tokens=32)

    with pytest.raises(GraphRAGExtractionError) as excinfo:
        asyncio.run(extractor._async_chat("", [{"role": "user", "content": "extract"}]))
    assert not isinstance(excinfo.value, GraphRAGProviderUnavailable)


def test_provider_server_error_envelope_is_classified_as_a_transient_outage():
    llm = _RecordingLLM(["**ERROR**: SERVER_ERROR - Error code: 503 - upstream is down"])
    extractor = Extractor(llm, max_completion_tokens=32)

    with pytest.raises(GraphRAGProviderUnavailable, match="temporarily unavailable"):
        asyncio.run(extractor._async_chat("", [{"role": "user", "content": "extract"}]))


def test_description_summary_accepts_bounded_truncated_prose():
    llm = _RecordingLLM([f"bounded summary{LENGTH_NOTIFICATION_EN}"])
    extractor = Extractor(llm)
    description = "<SEP>".join(f"description {index}" for index in range(13))

    summary = asyncio.run(extractor._handle_entity_relation_summary("ENTITY", description))

    assert summary == "bounded summary"
    assert llm.calls[0][2]["max_completion_tokens"] == 512


def test_provider_recovery_gate_probes_until_model_recovers():
    messages = []
    probes = 0
    gate = _ProviderRecoveryGate(
        "fake-model",
        outage_timeout_seconds=0.1,
        probe_initial_seconds=0.001,
        probe_max_seconds=0.001,
        callback=lambda **kwargs: messages.append(kwargs["msg"]),
    )

    async def probe():
        nonlocal probes
        probes += 1
        if probes == 1:
            raise GraphRAGProviderUnavailable("still degraded")

    async def recover():
        generation = await gate.wait_until_ready()
        await gate.recover(generation, GraphRAGProviderUnavailable("degraded"), probe)
        return await gate.wait_until_ready()

    assert asyncio.run(recover()) == 1
    assert probes == 2
    assert any("recovered" in message for message in messages)


def test_provider_recovery_gate_ends_with_last_outage_cause():
    gate = _ProviderRecoveryGate(
        "fake-model",
        outage_timeout_seconds=0.005,
        probe_initial_seconds=0.001,
        probe_max_seconds=0.001,
    )

    async def probe():
        raise GraphRAGProviderUnavailable("still degraded")

    async def recover():
        generation = await gate.wait_until_ready()
        await gate.recover(generation, GraphRAGProviderUnavailable("initial degraded"), probe)

    with pytest.raises(GraphRAGProviderUnavailable, match="still degraded"):
        asyncio.run(recover())


def test_document_retry_does_not_repeat_classified_extraction_failure():
    calls = 0

    async def fail_once():
        nonlocal calls
        calls += 1
        raise GraphRAGExtractionError("provider quota rejected request")

    with pytest.raises(GraphRAGExtractionError, match="provider quota"):
        asyncio.run(
            _run_with_retry(
                "build_subgraph",
                fail_once,
                attempts=3,
                timeout_seconds=10,
                backoff_seconds=0,
                backoff_max_seconds=0,
            )
        )

    assert calls == 1


def test_failed_documents_abort_task_instead_of_returning_false_success():
    messages = []

    with pytest.raises(GraphRAGExtractionError, match="1 document"):
        _raise_for_failed_documents([("doc-1", "provider failure")], lambda **kwargs: messages.append(kwargs["msg"]))

    assert messages == ["[GraphRAG] GraphRAG extraction failed for 1 document(s): doc-1: provider failure"]


def test_active_request_timeout_has_a_distinct_error_class():
    class _SlowLLM(_RecordingLLM):
        async def async_chat(self, system, history, conf):
            await asyncio.sleep(1)

    extractor = Extractor(_SlowLLM([]))
    extractor._request_timeout_seconds = 0.01

    with pytest.raises(GraphRAGRequestTimedOut, match="GraphRAG timeout"):
        asyncio.run(extractor._async_chat("", [{"role": "user", "content": "extract"}]))


def test_request_timeout_retries_the_same_leaf_and_never_splits(monkeypatch):
    extractor = Extractor(
        _RecordingLLM([]),
        request_retry_attempts=2,
        request_retry_backoff_seconds=0,
    )
    calls = 0

    async def timed_out(_chunk_key, _content, _task_id):
        nonlocal calls
        calls += 1
        raise GraphRAGRequestTimedOut("active request timed out")

    monkeypatch.setattr(
        extractor,
        "_split_content",
        lambda _content: pytest.fail("a wall-clock timeout must not split source content"),
    )

    with pytest.raises(GraphRAGRequestTimedOut):
        asyncio.run(extractor._extract_with_splitting("chunk-1", "alpha beta", timed_out))

    assert calls == 2


def test_rpm_admission_wait_is_not_charged_to_active_request_timeout_or_request_permit():
    class _CapacityLLM(_RecordingLLM):
        def __init__(self):
            super().__init__([])
            self.active = 0
            self.max_active = 0

        async def async_chat(self, system, history, conf):
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            try:
                await asyncio.sleep(0.02)
                return "ok"
            finally:
                self.active -= 1

    async def run_requests():
        llm = _CapacityLLM()
        extractor = Extractor(
            llm,
            request_timeout_seconds=0.03,
            max_concurrent_requests=3,
            request_semaphore=asyncio.Semaphore(3),
        )
        limiter_waiters = 0
        max_limiter_waiters = 0

        async def acquire_rate_slot(_task_id):
            nonlocal limiter_waiters, max_limiter_waiters
            limiter_waiters += 1
            max_limiter_waiters = max(max_limiter_waiters, limiter_waiters)
            try:
                await asyncio.sleep(0.005)
            finally:
                limiter_waiters -= 1

        extractor._acquire_request_slot = acquire_rate_slot
        results = await asyncio.gather(*[extractor._async_chat("", [{"role": "user", "content": f"request {index}"}]) for index in range(10)])
        return llm, results, max_limiter_waiters

    llm, results, max_limiter_waiters = asyncio.run(run_requests())
    assert results == ["ok"] * 10
    assert llm.max_active == 3
    assert max_limiter_waiters == 10, "RPM waits must not occupy the three request-concurrency permits"


def test_context_window_override_rejects_before_provider_dispatch():
    llm = _RecordingLLM(["must not be called"])
    extractor = Extractor(
        llm,
        max_completion_tokens=256,
        max_prompt_tokens=10000,
        context_window_tokens=512,
    )

    with pytest.raises(GraphRAGPromptTooLarge, match="context=512"):
        asyncio.run(
            extractor._async_chat(
                "",
                [{"role": "user", "content": "dense context " * 400}],
            )
        )

    assert llm.calls == []


def test_non_scaling_truncation_stops_recursive_request_fanout():
    extractor = Extractor(_RecordingLLM([]), request_retry_attempts=1)
    calls = []

    async def always_capped(_chunk_key, content, _task_id):
        calls.append(content)
        raise GraphRAGOutputTruncated(
            "cap reached",
            response_tokens=1000,
            completion_cap=1000,
        )

    with pytest.raises(GraphRAGNonScalingOutput, match="did not shrink"):
        asyncio.run(
            extractor._extract_with_splitting(
                "chunk-1",
                "abcdefgh" * 64,
                always_capped,
            )
        )

    assert len(calls) == 3


def test_split_leaf_checkpoint_resume_reuses_completed_sibling():
    checkpoints = {}
    saved = []

    async def save(key, payload):
        checkpoints[key] = payload
        saved.append(key)
        return True

    first_calls = []

    async def interrupted(_chunk_key, content, _task_id):
        first_calls.append(content)
        if len(content) > 5:
            raise GraphRAGOutputTruncated("cap", response_tokens=32, completion_cap=32)
        if content.startswith("f"):
            raise GraphRAGRequestTimedOut("interrupted")
        return {content: [{"source_id": "doc"}]}, {}, len(content)

    first = Extractor(
        _RecordingLLM([]),
        request_retry_attempts=1,
        extraction_checkpoints=checkpoints,
        save_extraction_checkpoint=save,
        extraction_checkpoint_fingerprint="same-config",
    )
    with pytest.raises(GraphRAGRequestTimedOut):
        asyncio.run(
            first._extract_with_splitting(
                "doc",
                "abcdefghij",
                interrupted,
                checkpoint_scope="chunk:0",
            )
        )

    second_calls = []

    async def resumed(_chunk_key, content, _task_id):
        second_calls.append(content)
        if len(content) > 5:
            raise GraphRAGOutputTruncated("cap", response_tokens=32, completion_cap=32)
        return {content: [{"source_id": "doc"}]}, {}, len(content)

    second = Extractor(
        _RecordingLLM([]),
        request_retry_attempts=1,
        extraction_checkpoints=checkpoints,
        save_extraction_checkpoint=save,
        extraction_checkpoint_fingerprint="same-config",
    )
    nodes, _, _ = asyncio.run(
        second._extract_with_splitting(
            "doc",
            "abcdefghij",
            resumed,
            checkpoint_scope="chunk:0",
        )
    )

    assert set(nodes) == {"abcde", "fghij"}
    assert "abcde" not in second_calls
    assert second_calls == ["abcdefghij", "fghij"]
    assert saved


def test_extraction_checkpoints_are_scoped_to_the_source_document():
    extractor = Extractor(_RecordingLLM([]), extraction_checkpoint_fingerprint="same-config")

    first = extractor._extraction_checkpoint_key("doc-a", "chunk:0", "", "identical text")
    second = extractor._extraction_checkpoint_key("doc-b", "chunk:0", "", "identical text")

    assert first != second, "a cached result would otherwise carry doc-a source ids into doc-b"


def test_idle_watchdog_allows_long_total_work_while_progress_continues():
    async def run():
        progress = GraphRAGProgress(lambda **_kwargs: None, ["doc"])

        async def useful_work():
            for _ in range(5):
                await asyncio.sleep(0.015)
                progress.touch()
            return "done"

        return await _run_with_idle_timeout(
            "useful work",
            useful_work(),
            idle_timeout_seconds=0.03,
            progress=progress,
        )

    assert asyncio.run(run()) == "done"


def test_bounded_failure_splits_source_losslessly_and_merges_results():
    extractor = Extractor(_RecordingLLM([]))
    extractor.callback = None
    seen = []

    async def extract_once(chunk_key, content, task_id):
        if len(content) > 12:
            raise GraphRAGOutputTruncated("cap reached")
        seen.append(content)
        return {content: [{"source_id": chunk_key}]}, {}, len(content)

    nodes, edges, token_count = asyncio.run(extractor._extract_with_splitting("chunk-1", "alpha beta gamma delta", extract_once))

    assert "".join(seen) == "alpha beta gamma delta"
    assert set(nodes) == set(seen)
    assert edges == {}
    assert token_count == len("alpha beta gamma delta")


def test_general_gleaning_preserves_roles_and_caps_loop_control():
    initial = '("entity"<|>LIVER<|>ORGAN<|>initial)<|COMPLETE|>'
    glean = '("entity"<|>KIDNEY<|>ORGAN<|>glean)<|COMPLETE|>'
    llm = _RecordingLLM([initial, glean, "NO"])
    extractor = GeneralGraphExtractor(llm, entity_types=["organ"], max_gleanings=2)

    nodes, _, _ = asyncio.run(extractor._extract_single_content("chunk-1", "Liver and kidney"))

    assert set(nodes) == {"LIVER", "KIDNEY"}
    glean_history = llm.calls[1][1]
    assert [message["role"] for message in glean_history[:4]] == ["system", "user", "assistant", "user"]
    assert glean_history[2]["content"] == initial
    loop_conf = llm.calls[2][2]
    assert loop_conf["max_completion_tokens"] == 16
    assert loop_conf["max_tokens"] == 16


def test_light_gleaning_uses_same_bounded_control_contract():
    initial = '("entity"<|>LIVER<|>ORGAN<|>initial)<|COMPLETE|>'
    glean = '("entity"<|>KIDNEY<|>ORGAN<|>glean)<|COMPLETE|>'
    llm = _RecordingLLM([initial, glean, "no"])
    extractor = LightGraphExtractor(llm, entity_types=["organ"], max_gleanings=2)

    nodes, _, _ = asyncio.run(extractor._extract_single_content("chunk-1", "Liver and kidney"))

    assert set(nodes) == {"LIVER", "KIDNEY"}
    assert [message["role"] for message in llm.calls[1][1][:3]] == ["user", "assistant", "user"]
    assert llm.calls[2][2]["max_completion_tokens"] == 16


def test_light_zero_gleanings_is_valid():
    initial = '("entity"<|>LIVER<|>ORGAN<|>initial)<|COMPLETE|>'
    llm = _RecordingLLM([initial])
    extractor = LightGraphExtractor(llm, entity_types=["organ"], max_gleanings=0)

    nodes, _, _ = asyncio.run(extractor._extract_single_content("chunk-1", "Liver"))

    assert set(nodes) == {"LIVER"}
    assert len(llm.calls) == 1


def test_transient_classification_reads_the_error_envelope_not_the_generated_text():
    """The model's own output precedes the envelope on streaming paths. Content
    that merely DISCUSSES an outage must not turn a hard error into a pause."""
    llm = _RecordingLLM(["Quoting the manual: Error code: 503 means the upstream is down.\n**ERROR**: INVALID_REQUEST - 400: bad request"])
    extractor = Extractor(llm, max_completion_tokens=32)

    with pytest.raises(GraphRAGExtractionError) as excinfo:
        asyncio.run(extractor._async_chat("", [{"role": "user", "content": "extract"}]))
    assert not isinstance(excinfo.value, GraphRAGProviderUnavailable)


def test_provider_outage_cycles_are_bounded_by_the_document_retry_budget():
    """A recovered provider proves the model is reachable, not that this
    document can be extracted; without a bound the pair spins forever."""
    attempts = 2
    builds = 0
    probes = 0

    gate = _ProviderRecoveryGate(
        "fake-model",
        outage_timeout_seconds=1.0,
        probe_initial_seconds=0.0,
        probe_max_seconds=0.0,
    )

    async def probe():
        nonlocal probes
        probes += 1

    async def build():
        nonlocal builds
        builds += 1
        raise GraphRAGProviderUnavailable("degraded")

    with pytest.raises(GraphRAGExtractionError, match="still failed after 3 outage cycle"):
        asyncio.run(_run_through_provider_outages(build, gate=gate, probe=probe, max_outage_cycles=attempts))
    assert builds == attempts + 1 and probes == attempts


def test_provider_outage_recovery_returns_the_result_once_the_build_succeeds():
    gate = _ProviderRecoveryGate("fake-model", outage_timeout_seconds=1.0, probe_initial_seconds=0.0, probe_max_seconds=0.0)
    builds = 0

    async def probe():
        return None

    async def build():
        nonlocal builds
        builds += 1
        if builds == 1:
            raise GraphRAGProviderUnavailable("degraded")
        return "subgraph"

    assert asyncio.run(_run_through_provider_outages(build, gate=gate, probe=probe, max_outage_cycles=3)) == "subgraph"
    assert builds == 2


def test_rpm_admission_failure_never_waits_for_or_probes_provider_recovery():
    """Fail-closed local RPM admission is not evidence that the model is down."""
    probes = 0
    recoveries = 0
    gate = _ProviderRecoveryGate(
        "fake-model",
        outage_timeout_seconds=3600,
        probe_initial_seconds=300,
        probe_max_seconds=300,
    )

    async def probe():
        nonlocal probes
        probes += 1

    async def unexpected_recovery(*_args):
        nonlocal recoveries
        recoveries += 1
        pytest.fail("a Redis RPM admission failure must not enter provider recovery")

    async def build():
        raise GraphRAGRateLimitUnavailable("could not establish distributed GraphRAG RPM admission")

    gate.recover = unexpected_recovery
    with pytest.raises(GraphRAGRateLimitUnavailable, match="RPM admission"):
        asyncio.run(_run_through_provider_outages(build, gate=gate, probe=probe, max_outage_cycles=3))

    assert probes == 0
    assert recoveries == 0


def test_rpm_admission_failure_during_outage_classification_skips_recovery():
    """A rate-limited health probe is local admission failure, not an outage."""
    probes = 0
    recoveries = 0
    gate = _ProviderRecoveryGate(
        "fake-model",
        outage_timeout_seconds=3600,
        probe_initial_seconds=300,
        probe_max_seconds=300,
    )

    async def probe():
        nonlocal probes
        probes += 1
        raise GraphRAGRateLimitUnavailable("could not establish distributed GraphRAG RPM admission")

    async def unexpected_recovery(*_args):
        nonlocal recoveries
        recoveries += 1
        pytest.fail("a rate-limited probe must not enter provider recovery")

    async def build():
        raise GraphRAGExtractionError("ambiguous extraction failure")

    gate.recover = unexpected_recovery
    with pytest.raises(GraphRAGRateLimitUnavailable, match="RPM admission"):
        asyncio.run(_run_through_provider_outages(build, gate=gate, probe=probe, max_outage_cycles=3))

    assert probes == 1
    assert recoveries == 0


def test_rpm_admission_failure_from_a_recovery_probe_is_immediately_terminal():
    """A recovery probe must not retry or relabel its own Redis admission error."""
    probes = 0
    gate = _ProviderRecoveryGate(
        "fake-model",
        outage_timeout_seconds=3600,
        probe_initial_seconds=0,
        probe_max_seconds=0,
    )

    async def probe():
        nonlocal probes
        probes += 1
        raise GraphRAGRateLimitUnavailable("could not establish distributed GraphRAG RPM admission")

    async def recover():
        generation = await gate.wait_until_ready()
        with pytest.raises(GraphRAGRateLimitUnavailable, match="RPM admission"):
            await gate.recover(generation, GraphRAGProviderUnavailable("provider down"), probe)
        with pytest.raises(GraphRAGRateLimitUnavailable, match="RPM admission"):
            await gate.wait_until_ready()

    asyncio.run(recover())
    assert probes == 1


def test_transient_classification_is_structural_not_lexical():
    """Status codes and the chat layer's own verdict decide, never prose: a
    reworded or translated gateway error must classify the same way."""
    from rag.graphrag.general.extractor import is_transient_provider_error

    assert is_transient_provider_error(Exception("Error code: 429 - {'message': 'slow down'}"))
    assert is_transient_provider_error(Exception("Error code: 503 - <html>unbekannter Fehler</html>"))
    assert is_transient_provider_error("**ERROR**: SERVER_ERROR - anything at all")
    assert is_transient_provider_error("**ERROR**: MAX_RETRIES_EXCEEDED - Error code: 429 - x")
    # What a real mid-stream drop looks like: no status anywhere, and the layer
    # below has overwritten the class with MAX_RETRIES on its final attempt.
    assert is_transient_provider_error('("entity"<|>"herb")**ERROR**: MAX_RETRIES_EXCEEDED - Connection error.')
    assert is_transient_provider_error(TimeoutError("no words here"))
    assert is_transient_provider_error(ConnectionError())
    # A provider reporting its own degradation with a caller-fault status is
    # NOT guessed at here — the probe settles it (see the gate).
    assert not is_transient_provider_error("**ERROR**: INVALID_REQUEST - 400: DEGRADED function cannot be invoked")
    assert not is_transient_provider_error(Exception("Error code: 400 - bad request"))
    assert not is_transient_provider_error("service unavailable")  # prose alone proves nothing


def test_permanent_classification_covers_only_definite_noes():
    from rag.graphrag.general.extractor import is_permanent_provider_error

    assert is_permanent_provider_error(Exception("Error code: 401 - unauthorized"))
    assert is_permanent_provider_error("**ERROR**: QUOTA_EXCEEDED - out of credit")
    assert not is_permanent_provider_error(Exception("Error code: 400 - DEGRADED function cannot be invoked"))
    assert not is_permanent_provider_error(Exception("Error code: 503 - down"))


def test_a_transient_status_vetoes_a_permanent_envelope_verdict():
    """The layer below classifies by substring, so a 5xx body containing "key"
    or the digits "401" (a request id suffices) is labelled AUTH_ERROR. Letting
    that label win would abort the whole task on the first probe of an ordinary
    gateway outage — the exact failure this subsystem exists to ride out."""
    from rag.graphrag.general.extractor import is_permanent_provider_error, is_transient_provider_error

    envelope = '**ERROR**: AUTH_ERROR - Error code: 503 - {"error":"no healthy upstream","request_id":"req_1401bf"}'
    assert is_transient_provider_error(envelope)
    assert not is_permanent_provider_error(envelope), "a 503 is never permanent, whatever the envelope says"


def test_unclassified_failure_asks_the_provider_instead_of_matching_words():
    """The discriminating experiment: a trivial probe fails too when the model
    is really down, and succeeds when the failure belongs to our request."""
    builds = 0
    probes = 0

    async def probe_down_once():
        nonlocal probes
        probes += 1
        if probes == 1:
            raise GraphRAGExtractionError("degraded")

    async def probe_up():
        return None

    async def build():
        nonlocal builds
        builds += 1
        raise GraphRAGExtractionError("400: DEGRADED function cannot be invoked")

    gate = _ProviderRecoveryGate("m", outage_timeout_seconds=1.0, probe_initial_seconds=0.0, probe_max_seconds=0.0)
    with pytest.raises(GraphRAGExtractionError, match="DEGRADED"):
        asyncio.run(_run_through_provider_outages(build, gate=gate, probe=probe_down_once, max_outage_cycles=3))
    # down -> the work is retried after recovery; up -> the failure is ours
    assert builds == 2 and probes == 3

    builds = 0
    gate = _ProviderRecoveryGate("m", outage_timeout_seconds=1.0, probe_initial_seconds=0.0, probe_max_seconds=0.0)
    with pytest.raises(GraphRAGExtractionError, match="DEGRADED"):
        asyncio.run(_run_through_provider_outages(build, gate=gate, probe=probe_up, max_outage_cycles=3))
    assert builds == 1, "a healthy provider means the failure is ours — fail immediately"


def test_content_failures_never_reach_the_provider_probe():
    """Splitting already happened; a bounded content failure is not an outage."""
    probes = 0

    async def probe():
        nonlocal probes
        probes += 1

    async def build():
        raise GraphRAGPromptTooLarge("does not fit")

    gate = _ProviderRecoveryGate("m", outage_timeout_seconds=0.05, probe_initial_seconds=0.0, probe_max_seconds=0.0)
    with pytest.raises(GraphRAGPromptTooLarge):
        asyncio.run(_run_through_provider_outages(build, gate=gate, probe=probe, max_outage_cycles=2))
    assert probes == 0

    # Split exhaustion is equally a content failure — and it is the one that
    # actually escapes the extractor, so it must carry its own class rather
    # than a bare GraphRAGExtractionError that reads as "maybe the provider".
    async def build_unsplittable():
        raise GraphRAGContentUnsplittable("could not safely split chunk c after 8 levels")

    gate = _ProviderRecoveryGate("m", outage_timeout_seconds=0.05, probe_initial_seconds=0.0, probe_max_seconds=0.0)
    with pytest.raises(GraphRAGContentUnsplittable):
        asyncio.run(_run_through_provider_outages(build_unsplittable, gate=gate, probe=probe, max_outage_cycles=2))
    assert probes == 0


def test_probe_backoff_survives_a_long_outage_with_short_intervals():
    """`initial * 2**probe_count` overflows past ~1023 shifts, which 6h of
    1s probes reaches — the gate must report the outage, not raise
    OverflowError."""
    probes = 0

    async def probe():
        nonlocal probes
        probes += 1
        raise GraphRAGProviderUnavailable("still down")

    gate = _ProviderRecoveryGate("m", outage_timeout_seconds=0.05, probe_initial_seconds=0.0, probe_max_seconds=0.0)

    async def recover():
        generation = await gate.wait_until_ready()
        await gate.recover(generation, GraphRAGProviderUnavailable("down"), probe)

    with pytest.raises(GraphRAGProviderUnavailable, match="still down"):
        asyncio.run(recover())
    assert probes > 1024, "the test only exercises the clamp if the shift passes the float limit"


def test_extraction_stops_at_the_prompt_completion_marker():
    """The prompts tell the model to close with a completion delimiter but
    nothing enforced it, so a model that keeps writing ran to the completion
    cap — read as truncation, answered with a recursive split, and the good
    records before the marker were thrown away with the rambling after it."""
    from rag.graphrag.general.graph_extractor import DEFAULT_COMPLETION_DELIMITER

    llm = _RecordingLLM(['("entity"<|>"PC6"<|>"acupoint"<|>"a point")'])
    extractor = GeneralGraphExtractor(llm, entity_types=["acupoint"], max_gleanings=0)

    asyncio.run(extractor._extract_single_content("chunk-1", "PC6 is an acupoint."))

    assert llm.calls[0][2]["stop"] == [DEFAULT_COMPLETION_DELIMITER]


def test_light_extraction_also_stops_at_its_completion_marker():
    from rag.graphrag.light.graph_prompt import PROMPTS

    llm = _RecordingLLM(['("entity"<|>"PC6"<|>"acupoint"<|>"a point")', "no"])
    extractor = LightGraphExtractor(llm, entity_types=["acupoint"], max_gleanings=0)

    asyncio.run(extractor._extract_single_content("chunk-1", "PC6 is an acupoint."))

    assert llm.calls[0][2]["stop"] == [PROMPTS["DEFAULT_COMPLETION_DELIMITER"]]


def test_stop_marker_is_omitted_when_the_prompt_defines_none():
    """No marker means no stop sequence — never an empty one, which some
    providers reject and which would halt generation immediately."""
    assert Extractor._stop_at("") == {}
    assert Extractor._stop_at("   ") == {}
    assert Extractor._stop_at(" <|COMPLETE|> ") == {"stop": ["<|COMPLETE|>"]}


def _records(entities):
    """Two well-formed extraction responses, each closing with the marker the
    stop sequence now removes."""
    return [
        f'("entity"{"<|>"}"{entities[0]}"{"<|>"}"acupoint"{"<|>"}"first point")',
        f'("entity"{"<|>"}"{entities[1]}"{"<|>"}"acupoint"{"<|>"}"second point")',
    ]


def test_gleaned_responses_keep_their_record_boundary():
    """A stopped response ends WITHOUT the completion delimiter, so the glean
    concatenation has to reinstate a boundary — otherwise the last record of
    one response fuses to the first of the next, the parser sees one malformed
    record instead of two, and a record is silently lost from every chunk of
    every build. Pinned on record COUNT: the earlier pins all ran with
    max_gleanings=0 and could not see this."""
    first, second = _records(["HT7", "LU9"])
    llm = _RecordingLLM([first, second, "no"])
    extractor = GeneralGraphExtractor(llm, entity_types=["acupoint"], max_gleanings=1)

    nodes, _edges, _tokens = asyncio.run(extractor._extract_single_content("chunk-1", "text"))

    assert set(nodes) == {"HT7", "LU9"}, f"a record was lost or fused: {sorted(nodes)}"
    for name, records in nodes.items():
        assert ")" not in records[0]["description"], f"fused record leaked into {name}'s description"


def test_light_extractor_also_keeps_its_record_boundary():
    first, second = _records(["PC6", "SP6"])
    llm = _RecordingLLM([first, second, "no"])
    extractor = LightGraphExtractor(llm, entity_types=["acupoint"], max_gleanings=1)

    nodes, _edges, _tokens = asyncio.run(extractor._extract_single_content("chunk-1", "text"))

    assert set(nodes) == {"PC6", "SP6"}, f"a record was lost or fused: {sorted(nodes)}"
