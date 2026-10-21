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
"""
Regression tests for the bug where async_ask() and async_chat() blanked out
final["answer"] in the last SSE event, discarding the decorated answer text
that contains citation markers.

Both functions call decorate_answer() which inserts citation markers and prunes
doc_aggs to cited documents, then overwrite final["answer"] = "" — discarding
the decorated text before the client receives it.

The fix removes those two blank-override lines. Tests here drive the actual
production functions (with heavy dependencies stubbed) to ensure regression
protection is real: the suite would fail if the lines were re-introduced.

Related: PR #13835 (async_chat), this PR (async_ask + async_chat).
"""

import asyncio
import logging
import sys
import types
import warnings
from copy import deepcopy
from types import SimpleNamespace

import pytest

warnings.filterwarnings(
    "ignore",
    message="pkg_resources is deprecated as an API.*",
    category=UserWarning,
)


def _install_cv2_stub_if_unavailable():
    try:
        import cv2  # noqa: F401

        return
    except Exception:
        pass
    stub = types.ModuleType("cv2")
    stub.INTER_LINEAR = 1
    stub.INTER_CUBIC = 2
    stub.BORDER_CONSTANT = 0
    stub.BORDER_REPLICATE = 1
    stub.COLOR_BGR2RGB = 0
    stub.COLOR_BGR2GRAY = 1
    stub.COLOR_GRAY2BGR = 2
    stub.IMREAD_IGNORE_ORIENTATION = 128
    stub.IMREAD_COLOR = 1
    stub.RETR_LIST = 1
    stub.CHAIN_APPROX_SIMPLE = 2

    def _module_getattr(name):
        if name.isupper():
            return 0
        raise RuntimeError(f"cv2.{name} is unavailable in this test environment")

    stub.__getattr__ = _module_getattr
    sys.modules["cv2"] = stub


_install_cv2_stub_if_unavailable()

from api.db.services import dialog_service  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_symbol_domain_lookup(monkeypatch):
    monkeypatch.setattr(dialog_service, "_detect_symbol_domains", lambda _kb_ids: set())


# ---------------------------------------------------------------------------
# Shared stubs
# ---------------------------------------------------------------------------

_KBINFOS = {
    "chunks": [
        {
            "doc_id": "doc-1",
            "content_ltks": "ragflow is a rag engine",
            "content_with_weight": "RAGFlow is a RAG engine.",
            "vector": [0.1, 0.2, 0.3],
            "docnm_kwd": "intro.pdf",
        },
    ],
    "doc_aggs": [{"doc_id": "doc-1", "doc_name": "intro.pdf", "count": 1}],
    "total": 1,
}

_KB = SimpleNamespace(
    id="kb-1",
    embd_id="text-embedding-ada-002@OpenAI",
    tenant_embd_id=None,
    tenant_id="tenant-1",
    chunk_num=1,
    name="Test KB",
    parser_id="general",
)

_LLM_CONFIG = {
    "llm_name": "gpt-4o",
    "llm_factory": "OpenAI",
    "model_type": "chat",
    "max_tokens": 8192,
}


class _StreamingChatModel:
    """Yields a single-chunk full answer, no citations."""

    def __init__(self, answer: str):
        self.answer = answer
        self.max_length = 8192

    async def async_chat_streamly_delta(self, system_prompt, messages, gen_conf, **_kwargs):
        yield self.answer

    async def async_chat(self, system_prompt, messages, gen_conf, **_kwargs):
        return self.answer


class _StubRetriever:
    async def retrieval(self, *_args, **_kwargs):
        return deepcopy(_KBINFOS)

    def retrieval_by_children(self, chunks, tenant_ids):
        return chunks

    def insert_citations(self, answer, content_ltks, vectors, embd_mdl, **_kwargs):
        # Return the answer unchanged; no citation markers inserted.
        return answer, set()


class _FakePropagateAttributesContext:
    """No-op context manager for fake propagate_attributes."""

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


def _fake_propagate_attributes(**kwargs):
    """Fake propagate_attributes (Langfuse v4) that records kwargs and returns a no-op context manager."""
    _propagate_attributes_calls.append(kwargs)
    return _FakePropagateAttributesContext()


class _FakeLangfuseObservation:
    def __init__(self):
        self.updates = []
        self.ended = False

    def update(self, **kwargs):
        self.updates.append(kwargs)

    def end(self):
        self.ended = True


_propagate_attributes_calls = []


class _FakeLangfuseClient:
    instances = []
    fail_start_observation = False

    def __init__(self, **kwargs):
        self.init_kwargs = kwargs
        self.observation_kwargs = None
        self.observation = _FakeLangfuseObservation()
        self.instances.append(self)

    def auth_check(self):
        return True

    def create_trace_id(self):
        return "trace-id"

    def start_observation(self, **kwargs):
        if self.fail_start_observation:
            raise RuntimeError("langfuse unavailable")
        self.observation_kwargs = kwargs
        return self.observation


def _collect(async_gen):
    async def _run():
        return [ev async for ev in async_gen]

    return asyncio.run(_run())


# ---------------------------------------------------------------------------
# Tests for async_ask  (production code path)
# ---------------------------------------------------------------------------


@pytest.mark.p2
def test_async_ask_final_event_carries_decorated_answer(monkeypatch):
    """
    Drive the real dialog_service.async_ask() and verify that the final SSE
    event (final=True) exposes the answer produced by decorate_answer(), not
    an empty string.

    Regression guard: if `final["answer"] = ""` is re-introduced at line ~1444,
    this test fails.
    """
    llm_answer = "RAGFlow is a RAG engine built for document understanding."
    chat_mdl = _StreamingChatModel(llm_answer)
    retriever = _StubRetriever()

    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [_KB])
    monkeypatch.setattr(
        dialog_service,
        "get_model_config_by_type_and_name",
        lambda _tid, _type, _name: _LLM_CONFIG,
    )
    monkeypatch.setattr(
        dialog_service, "get_tenant_default_model_by_type",
        lambda _tid, _type: _LLM_CONFIG,
    )
    monkeypatch.setattr(dialog_service, "LLMBundle", lambda _tid, _cfg: chat_mdl)
    monkeypatch.setattr(dialog_service.settings, "retriever", retriever, raising=False)
    monkeypatch.setattr(dialog_service.settings, "kg_retriever", retriever, raising=False)
    monkeypatch.setattr(dialog_service.DocMetadataService, "get_flatted_meta_by_kbs", lambda _ids: {})
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    # kb_prompt calls DocumentService.get_by_ids which needs a live DB; stub it out.
    monkeypatch.setattr(
        dialog_service,
        "kb_prompt",
        lambda _kbinfos, _max_tokens, **_kw: (["RAGFlow is a RAG engine."], deepcopy(_KBINFOS["chunks"])),
    )

    events = _collect(
        dialog_service.async_ask(
            question="What is RAGFlow?",
            kb_ids=["kb-1"],
            tenant_id="tenant-1",
        )
    )

    assert events, "async_ask must yield at least one event"

    final_events = [e for e in events if e.get("final") is True]
    assert len(final_events) == 1, f"Expected exactly one final event, got {len(final_events)}: {final_events}"
    final = final_events[0]

    assert "answer" in final
    assert "RAGFlow is a RAG engine built for document understanding" in final["answer"]
    assert "reference" in final


@pytest.mark.p2
def test_async_ask_final_event_carries_normalized_table(monkeypatch):
    llm_answer = (
        "Here is a table: | Treatment | Method |\n"
        "| :--- | :--- |\n"
        "| Acupuncture | Needling |"
    )
    chat_mdl = _StreamingChatModel(llm_answer)
    retriever = _StubRetriever()

    monkeypatch.setattr(
        dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [_KB]
    )
    monkeypatch.setattr(
        dialog_service, "get_model_config_from_provider_instance",
        lambda _tid, _type, _name: _LLM_CONFIG,
    )
    monkeypatch.setattr(
        dialog_service, "get_model_config_by_type_and_name",
        lambda _tid, _type, _name: _LLM_CONFIG,
    )
    monkeypatch.setattr(
        dialog_service, "get_tenant_default_model_by_type",
        lambda _tid, _type: _LLM_CONFIG,
    )
    monkeypatch.setattr(dialog_service, "LLMBundle", lambda _tid, _cfg: chat_mdl)
    monkeypatch.setattr(dialog_service.settings, "retriever", retriever, raising=False)
    monkeypatch.setattr(dialog_service.settings, "kg_retriever", retriever, raising=False)
    monkeypatch.setattr(
        dialog_service.DocMetadataService, "get_flatted_meta_by_kbs", lambda _ids: {}
    )
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    monkeypatch.setattr(
        dialog_service, "kb_prompt",
        lambda _kbinfos, _max_tokens, **_kw: (["RAGFlow is a RAG engine."], deepcopy(_KBINFOS["chunks"])),
    )

    events = _collect(
        dialog_service.async_ask(
            question="Provide a table please",
            kb_ids=["kb-1"],
            tenant_id="tenant-1",
        )
    )

    final = [e for e in events if e.get("final") is True][0]
    assert "Here is a table: |" not in final["answer"]
    assert "\n\n| Treatment | Method |" in final["answer"]
    assert "| Acupuncture | Needling |" in final["answer"]


@pytest.mark.p2
def test_async_ask_delta_events_carry_incremental_text_only(monkeypatch):
    """
    Intermediate delta events must have empty reference dicts.
    Only the final event should carry the populated reference from decorate_answer().
    """
    chat_mdl = _StreamingChatModel("Incremental text for delta test.")
    retriever = _StubRetriever()

    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [_KB])
    monkeypatch.setattr(
        dialog_service,
        "resolve_model_config",
        lambda _tid, _type, _name: _LLM_CONFIG,
    )
    monkeypatch.setattr(
        dialog_service, "get_model_config_by_type_and_name",
        lambda _tid, _type, _name: _LLM_CONFIG,
    )
    monkeypatch.setattr(
        dialog_service, "get_tenant_default_model_by_type",
        lambda _tid, _type: _LLM_CONFIG,
    )
    monkeypatch.setattr(dialog_service, "LLMBundle", lambda _tid, _cfg: chat_mdl)
    monkeypatch.setattr(dialog_service.settings, "retriever", retriever, raising=False)
    monkeypatch.setattr(dialog_service.settings, "kg_retriever", retriever, raising=False)
    monkeypatch.setattr(dialog_service.DocMetadataService, "get_flatted_meta_by_kbs", lambda _ids: {})
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    monkeypatch.setattr(
        dialog_service,
        "kb_prompt",
        lambda _kbinfos, _max_tokens, **_kw: (["RAGFlow is a RAG engine."], deepcopy(_KBINFOS["chunks"])),
    )

    events = _collect(
        dialog_service.async_ask(
            question="Describe RAGFlow briefly.",
            kb_ids=["kb-1"],
            tenant_id="tenant-1",
        )
    )

    delta_events = [e for e in events if not e.get("final")]
    final_events = [e for e in events if e.get("final") is True]

    assert len(final_events) == 1, f"Expected exactly one final event, got {len(final_events)}"
    for ev in delta_events:
        assert ev["reference"] == {}, f"Delta event must have empty reference, got: {ev['reference']}"

    assert "chunks" in final_events[0]["reference"], "Final event reference must contain chunk data from decorate_answer()"


@pytest.mark.p2
def test_async_ask_empty_kb_ids_yields_error_final_event(monkeypatch):
    """
    When kb_ids is empty, async_ask() must not crash with IndexError on kbs[0].
    """
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [])

    events = _collect(
        dialog_service.async_ask(
            question="What is RAGFlow?",
            kb_ids=[],
            tenant_id="tenant-1",
        )
    )

    assert len(events) == 1
    final = events[0]
    assert final.get("final") is True
    assert "No KB selected" in final["answer"]
    assert final["reference"] == {}


@pytest.mark.p2
def test_async_ask_stale_kb_ids_yields_error_final_event(monkeypatch):
    """Provided kb_ids that do not resolve to any KB should report invalid selection."""
    monkeypatch.setattr(
        dialog_service.KnowledgebaseService,
        "get_by_ids",
        lambda ids: [] if ids == ["deleted-kb"] else [_KB],
    )

    events = _collect(
        dialog_service.async_ask(
            question="What is RAGFlow?",
            kb_ids=["deleted-kb"],
            tenant_id="tenant-1",
        )
    )

    assert len(events) == 1
    assert events[0].get("final") is True
    assert "not valid" in events[0]["answer"]
    assert events[0]["reference"] == {}


class _RecordingChatModel(_StreamingChatModel):
    """Records the gen_conf handed to async_chat_streamly_delta."""

    def __init__(self, answer: str = "Answer"):
        super().__init__(answer)
        self.gen_conf = None

    async def async_chat_streamly_delta(self, system_prompt, messages, gen_conf, **_kwargs):
        self.gen_conf = dict(gen_conf)
        yield self.answer


def _drive_async_ask_with_config(monkeypatch, search_config):
    chat_mdl = _RecordingChatModel()
    retriever = _StubRetriever()
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [_KB])
    monkeypatch.setattr(
        dialog_service,
        "get_model_config_by_type_and_name",
        lambda _tid, _type, _name: _LLM_CONFIG,
    )
    monkeypatch.setattr(
        dialog_service,
        "get_tenant_default_model_by_type",
        lambda _tid, _type: _LLM_CONFIG,
    )
    monkeypatch.setattr(dialog_service, "LLMBundle", lambda _tid, _cfg: chat_mdl)
    monkeypatch.setattr(dialog_service.settings, "retriever", retriever, raising=False)
    monkeypatch.setattr(dialog_service.settings, "kg_retriever", retriever, raising=False)
    monkeypatch.setattr(dialog_service.DocMetadataService, "get_flatted_meta_by_kbs", lambda _ids: {})
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    monkeypatch.setattr(
        dialog_service,
        "kb_prompt",
        lambda _kbinfos, _max_tokens, **_kw: (["RAGFlow is a RAG engine."], deepcopy(_KBINFOS["chunks"])),
    )

    events = _collect(
        dialog_service.async_ask(
            question="What is RAGFlow?",
            kb_ids=["kb-1"],
            tenant_id="tenant-1",
            search_config=search_config,
        )
    )
    assert events, "async_ask must yield at least one event"
    return chat_mdl


@pytest.mark.p2
def test_async_ask_forwards_llm_setting_temperature(monkeypatch):
    """AI summary must honor the temperature configured in search_config.llm_setting."""
    chat_mdl = _drive_async_ask_with_config(
        monkeypatch,
        search_config={
            "llm_setting": {
                "temperature": 1.0,
                "temperature_enabled": True,
                "top_p": 0.3,
                "top_p_enabled": False,
                "frequency_penalty": 0.7,
                "frequency_penalty_enabled": False,
                "presence_penalty": 0.4,
                "presence_penalty_enabled": False,
            }
        },
    )

    assert chat_mdl.gen_conf is not None, "model must be invoked with a gen_conf"
    assert chat_mdl.gen_conf["temperature"] == 1.0
    assert not any(k.endswith("_enabled") for k in chat_mdl.gen_conf), "enable flags must not reach the model"


@pytest.mark.p2
def test_async_ask_falls_back_to_default_temperature_when_disabled(monkeypatch):
    """Disabled temperature falls back to the LLM_SETTING_DEFAULTS value (0.1)."""
    chat_mdl = _drive_async_ask_with_config(
        monkeypatch,
        search_config={
            "llm_setting": {
                "temperature": 1.0,
                "temperature_enabled": False,
            }
        },
    )

    assert chat_mdl.gen_conf is not None, "model must be invoked with a gen_conf"
    assert chat_mdl.gen_conf["temperature"] == 0.1


# ---------------------------------------------------------------------------
# Tests for async_chat  (production code path)
# ---------------------------------------------------------------------------


def _make_dialog(chat_mdl_stub):
    """Build a minimal dialog SimpleNamespace for async_chat()."""
    return SimpleNamespace(
        id="dialog-1",
        kb_ids=["kb-1"],
        tenant_id="tenant-1",
        tenant_llm_id=None,
        llm_id="gpt-4o",
        llm_setting={"temperature": 0.1},
        prompt_type="simple",
        prompt_config={
            "system": "You are helpful. {knowledge}",
            "parameters": [{"key": "knowledge", "optional": False}],
            "quote": True,
            "empty_response": "",
            "reasoning": False,
            "refine_multiturn": False,
            "cross_languages": False,
            "keyword": False,
            "toc_enhance": False,
            "tavily_api_key": "",
            "use_kg": False,
            "tts": False,
        },
        meta_data_filter={},
        similarity_threshold=0.2,
        vector_similarity_weight=0.3,
        top_n=6,
        top_k=1024,
        rerank_id="",
        tenant_rerank_id=None,
    )


@pytest.mark.p2
def test_async_chat_final_event_carries_decorated_answer(monkeypatch):
    """
    Drive the real dialog_service.async_chat() streaming path and verify that
    the final SSE event (final=True) exposes the answer from decorate_answer(),
    not an empty string.

    Regression guard: if `final["answer"] = ""` is re-introduced at line ~774,
    this test fails.
    """
    llm_answer = "RAGFlow handles document parsing with deep understanding."
    chat_mdl = _StreamingChatModel(llm_answer)
    retriever = _StubRetriever()

    # Stub out the heavy service/model calls
    monkeypatch.setattr(dialog_service, "resolve_model_type", lambda _tid, _llm_id: ["chat"])
    monkeypatch.setattr(
        dialog_service.TenantLLMService, "llm_id2llm_type", lambda _llm_id: "chat"
    )
    monkeypatch.setattr(
        dialog_service,
        "resolve_model_config",
        lambda _tid, _type, _llm_id: _LLM_CONFIG,
    )
    monkeypatch.setattr(
        dialog_service.TenantLangfuseService,
        "filter_by_tenant",
        lambda tenant_id: None,
    )
    # get_models returns (kbs, embd_mdl, rerank_mdl, chat_mdl, tts_mdl, vision_rerank_mdl)
    monkeypatch.setattr(
        dialog_service, "get_models",
        lambda _dialog, **_kwargs: ([_KB], chat_mdl, None, chat_mdl, None, None),
    )
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_field_map", lambda _kb_ids: {})
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [_KB])
    monkeypatch.setattr(dialog_service.settings, "retriever", retriever, raising=False)
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    monkeypatch.setattr(
        dialog_service, "kb_prompt",
        lambda _kbinfos, _max_tokens, **_kw: (["RAGFlow is a RAG engine."], deepcopy(_KBINFOS["chunks"])),
    )

    dialog = _make_dialog(chat_mdl)
    messages = [{"role": "user", "content": "What is RAGFlow?"}]

    events = _collect(dialog_service.async_chat(dialog, messages, stream=True, quote=True))

    final_events = [e for e in events if e.get("final") is True]
    assert len(final_events) == 1, f"Expected exactly one final event, got {len(final_events)}: {final_events}"
    final = final_events[0]

    assert "answer" in final
    assert "RAGFlow handles document parsing with deep understanding" in final["answer"]
    assert "reference" in final


@pytest.mark.p2
def test_async_chat_final_event_carries_normalized_table(monkeypatch):
    """
    Streaming deltas can contain malformed Markdown while the final event is
    decorate_answer()'s normalized result. Keep the final event populated so a
    requested table can render as a GFM table instead of prose glued to pipes.
    """
    llm_answer = (
        "Here is a table: | Treatment | Method |\n"
        "| :--- | :--- |\n"
        "| Acupuncture | Needling |"
    )
    chat_mdl = _StreamingChatModel(llm_answer)
    retriever = _StubRetriever()

    monkeypatch.setattr(dialog_service, "resolve_model_type", lambda _tid, _llm_id: ["chat"])
    monkeypatch.setattr(
        dialog_service.TenantLLMService, "llm_id2llm_type", lambda _llm_id: "chat"
    )
    monkeypatch.setattr(
        dialog_service, "resolve_model_config",
        lambda _tid, _type, _llm_id: _LLM_CONFIG,
    )
    monkeypatch.setattr(
        dialog_service.TenantLangfuseService, "filter_by_tenant",
        lambda tenant_id: None,
    )
    monkeypatch.setattr(
        dialog_service, "get_models",
        lambda _dialog, **_kwargs: ([_KB], chat_mdl, None, chat_mdl, None, None),
    )
    monkeypatch.setattr(
        dialog_service.KnowledgebaseService, "get_field_map", lambda _kb_ids: {}
    )
    monkeypatch.setattr(
        dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [_KB]
    )
    monkeypatch.setattr(dialog_service.settings, "retriever", retriever, raising=False)
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    monkeypatch.setattr(
        dialog_service, "kb_prompt",
        lambda _kbinfos, _max_tokens, **_kw: (["RAGFlow is a RAG engine."], deepcopy(_KBINFOS["chunks"])),
    )

    dialog = _make_dialog(chat_mdl)
    messages = [{"role": "user", "content": "Provide a table please"}]

    events = _collect(dialog_service.async_chat(dialog, messages, stream=True, quote=True))

    final = [e for e in events if e.get("final") is True][0]
    assert "Here is a table: |" not in final["answer"]
    assert "\n\n| Treatment | Method |" in final["answer"]
    assert "| Acupuncture | Needling |" in final["answer"]


@pytest.mark.p2
def test_async_chat_revision_refreshes_turn_state_selected_chunks(monkeypatch):
    original_answer = "Original claim [ID:0]."
    revised_answer = "Revised claim [ID:1]."
    chat_mdl = _StreamingChatModel(original_answer)
    kbinfos = {
        "chunks": [
            {
                "chunk_id": "ck-original",
                "doc_id": "doc-original",
                "content_ltks": "original",
                "content_with_weight": "Original evidence.",
                "vector": [0.1],
                "docnm_kwd": "original.pdf",
            },
            {
                "chunk_id": "ck-revised",
                "doc_id": "doc-revised",
                "content_ltks": "revised",
                "content_with_weight": "Revised evidence.",
                "vector": [0.2],
                "docnm_kwd": "revised.pdf",
            },
        ],
        "doc_aggs": [
            {"doc_id": "doc-original", "doc_name": "original.pdf", "count": 1},
            {"doc_id": "doc-revised", "doc_name": "revised.pdf", "count": 1},
        ],
        "total": 2,
    }

    class TwoChunkRetriever(_StubRetriever):
        async def retrieval(self, *_args, **_kwargs):
            return deepcopy(kbinfos)

    class FailedVerdict:
        passed = False
        skipped = False

        def to_trace(self):
            return {"passed": False, "reason": "force revision"}

    async def fake_verify_answer_faithfulness(**_kwargs):
        return FailedVerdict()

    async def fake_revise_unfaithful_answer(**_kwargs):
        return SimpleNamespace(revised=True, reason="fixed", revised_answer=revised_answer)

    async def fake_attribute_answer_claims(*, answer, **_kwargs):
        cited = {int(match.group(1)) for match in dialog_service.CITATION_MARKER_PATTERN.finditer(answer)}
        return SimpleNamespace(answer=answer, cited_indices=cited, fallback_used=False, verdicts=())

    monkeypatch.setattr(dialog_service, "resolve_model_type", lambda _tid, _llm_id: ["chat"])
    monkeypatch.setattr(dialog_service.TenantLLMService, "llm_id2llm_type", lambda _llm_id: "chat")
    monkeypatch.setattr(dialog_service, "resolve_model_config", lambda _tid, _type, _llm_id: _LLM_CONFIG)
    monkeypatch.setattr(dialog_service.TenantLangfuseService, "filter_by_tenant", lambda tenant_id: None)
    monkeypatch.setattr(dialog_service, "get_models", lambda _dialog, **_kwargs: ([_KB], chat_mdl, None, chat_mdl, None, None))
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_field_map", lambda _kb_ids: {})
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [_KB])
    monkeypatch.setattr(dialog_service.DocMetadataService, "get_flatted_meta_by_kbs", lambda _ids: {})
    monkeypatch.setattr(dialog_service.settings, "retriever", TwoChunkRetriever(), raising=False)
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    monkeypatch.setattr(
        dialog_service,
        "kb_prompt",
        lambda _kbinfos, _max_tokens, **_kw: (
            ["Original evidence.", "Revised evidence."],
            deepcopy(kbinfos["chunks"]),
        ),
    )
    monkeypatch.setattr(dialog_service, "verify_answer_faithfulness", fake_verify_answer_faithfulness)
    monkeypatch.setattr(dialog_service, "revise_unfaithful_answer", fake_revise_unfaithful_answer)
    monkeypatch.setattr(dialog_service, "attribute_answer_claims", fake_attribute_answer_claims)

    dialog = _make_dialog(chat_mdl)
    dialog.llm_setting.update(
        {
            "answer_faithfulness_check": True,
            "answer_revision_enabled": True,
            "structured_citation_attribution": False,
        }
    )
    messages = [{"role": "user", "content": "revise"}]

    events = _collect(dialog_service.async_chat(dialog, messages, stream=True, quote=True))
    final = [event for event in events if event.get("final") is True][0]
    refs = final["reference"]

    assert revised_answer in final["answer"]
    assert [chunk["chunk_id"] for chunk in refs["turn_state"]["selected_chunks"]] == ["ck-revised"]
    assert refs["turn_state"]["cited_indices"] == [0]
    assert [doc["doc_id"] for doc in refs["doc_aggs"]] == ["doc-revised"]


@pytest.mark.p2
def test_async_chat_empty_knowledge_does_not_short_circuit_active_multimodal_answer(monkeypatch):
    chat_mdl = _StreamingChatModel("Vision answer from grounded image evidence.")
    vision_chunk = {
        "chunk_id": "ck-vision",
        "doc_id": "doc-vision",
        "content_ltks": "oversized text omitted",
        "content_with_weight": "Oversized text omitted from text prompt.",
        "image_id": "img-vision",
        "img_id": "img-vision",
        "page_num": 1,
        "vision_hit": True,
        "source_branch": "vision+text",
        "vector": [0.1],
        "docnm_kwd": "vision.pdf",
    }
    kbinfos = {
        "chunks": [vision_chunk],
        "doc_aggs": [{"doc_id": "doc-vision", "doc_name": "vision.pdf", "count": 1}],
        "total": 1,
    }

    class VisionRetriever(_StubRetriever):
        async def retrieval(self, *_args, **_kwargs):
            return deepcopy(kbinfos)

    async def fake_prompt_image_ids(*_args, **_kwargs):
        return ["img-vision"]

    async def fake_prompt_image_data_uris_with_specs(*_args, **_kwargs):
        return (
            ["data:image/png;base64,AAAA"],
            [{"chunk_index": 0, "image_id": "img-vision", "page_num": 1}],
        )

    async def fake_async_multimodal_chat(*_args, **_kwargs):
        return "[Image 1 | Page 1 | Identifier: NOT_APPLICABLE] Grounded image evidence."

    async def fake_fetch_source_chunk_fields(*_args, **_kwargs):
        return {}

    monkeypatch.setattr(dialog_service, "resolve_model_type", lambda _tid, _llm_id: ["chat"])
    monkeypatch.setattr(dialog_service.TenantLLMService, "llm_id2llm_type", lambda _llm_id: "chat")
    monkeypatch.setattr(dialog_service, "resolve_model_config", lambda _tid, _type, _llm_id: _LLM_CONFIG)
    monkeypatch.setattr(dialog_service.TenantLangfuseService, "filter_by_tenant", lambda tenant_id: None)
    monkeypatch.setattr(dialog_service, "get_models", lambda _dialog, **_kwargs: ([_KB], chat_mdl, None, chat_mdl, None, None))
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_field_map", lambda _kb_ids: {})
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [_KB])
    monkeypatch.setattr(dialog_service.DocMetadataService, "get_flatted_meta_by_kbs", lambda _ids: {})
    monkeypatch.setattr(dialog_service.settings, "retriever", VisionRetriever(), raising=False)
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    monkeypatch.setattr(dialog_service, "kb_prompt", lambda _kbinfos, _max_tokens, **_kw: ([], [deepcopy(vision_chunk)]))
    monkeypatch.setattr(dialog_service, "_resolve_grounder_model", lambda _dialog, _chat_mdl: chat_mdl)
    monkeypatch.setattr(dialog_service, "_prompt_image_ids", fake_prompt_image_ids)
    monkeypatch.setattr(dialog_service, "_prompt_image_data_uris_with_specs", fake_prompt_image_data_uris_with_specs)
    monkeypatch.setattr(dialog_service, "_fetch_source_chunk_fields", fake_fetch_source_chunk_fields)
    monkeypatch.setattr(dialog_service, "_async_multimodal_chat", fake_async_multimodal_chat)
    monkeypatch.setattr(
        dialog_service,
        "_index_grounded_evidence",
        lambda *_args, **_kwargs: (
            "[Evidence 0, Image 1, Page 1 | Identifier: NOT_APPLICABLE] "
            "Grounded image evidence."
        ),
    )

    dialog = _make_dialog(chat_mdl)
    dialog.prompt_config["empty_response"] = "EMPTY RESPONSE"
    dialog.llm_setting.update(
        {
            "vision_multimodal_answer": True,
            "answer_faithfulness_check": False,
            "structured_citation_attribution": False,
        }
    )

    events = _collect(
        dialog_service.async_chat(
            dialog,
            [{"role": "user", "content": "What does the image say?"}],
            stream=True,
            quote=True,
        )
    )

    final = [event for event in events if event.get("final") is True][0]
    assert final["answer"] != "EMPTY RESPONSE"
    assert "Vision answer from grounded image evidence" in final["answer"]


@pytest.mark.p2
def test_async_chat_prompt_and_grounding_consume_the_ranked_package(monkeypatch):
    """Invariant 163: ONE ranked package feeds kb_prompt and the grounder. Both take from the front
    (kb_prompt: allowance + budget; grounding: its top-k image budget). The lexical reorder that used to
    sit here dropped the rank-0 chunk live (`removed:per_doc_allowance`) and grounded lexically-favoured
    candidates instead of the top-ranked ones (both helpers are deleted). Any reorder between selection
    and the two consumers fails the order assertions; kb_prompt is the real one (real admission)."""
    chat_mdl = _StreamingChatModel("Answer.")

    def vchunk(i):
        return {"chunk_id": f"ck-{i}", "doc_id": "doc-v", "content_ltks": f"text {i}", "content_with_weight": f"Passage {i}.",
                "image_id": f"img-{i}", "img_id": f"img-{i}", "page_num": i + 1, "vision_hit": True,
                "source_branch": "vision+text", "vector": [0.1], "docnm_kwd": "vision.pdf", "similarity": 1.0 - i / 10}

    ranked = [vchunk(i) for i in range(3)]
    kbinfos = {"chunks": ranked, "doc_aggs": [{"doc_id": "doc-v", "doc_name": "vision.pdf", "count": 3}], "total": 3}
    seen = {}

    class VisionRetriever(_StubRetriever):
        async def retrieval(self, *_args, **_kwargs):
            return deepcopy(kbinfos)

    async def fake_prompt_image_ids(chunks, *_args, **_kwargs):
        seen["grounding"] = [c["chunk_id"] for c in chunks]
        return ["img-0"]

    real_kb_prompt = dialog_service.kb_prompt

    def recording_kb_prompt(kbinfos_arg, max_tokens, **kw):
        seen["kb_prompt"] = [c["chunk_id"] for c in kbinfos_arg["chunks"]]
        knowledges, emitted = real_kb_prompt(kbinfos_arg, max_tokens, **kw)
        seen["emitted"] = [c["chunk_id"] for c in emitted]
        return knowledges, emitted

    from api.db.services import doc_metadata_service, document_service

    monkeypatch.setattr(document_service.DocumentService, "get_by_ids", classmethod(lambda cls, ids: []))
    monkeypatch.setattr(doc_metadata_service.DocMetadataService, "get_document_metadata", classmethod(lambda cls, i: {}))

    async def fake_uris(*_args, **_kwargs):
        return ["data:image/png;base64,AAAA"], [{"chunk_index": 0, "image_id": "img-0", "page_num": 1}]

    async def fake_mm_chat(*_args, **_kwargs):
        return "[Image 1 | Page 1 | Identifier: NOT_APPLICABLE] Evidence."

    async def fake_fields(*_args, **_kwargs):
        return {}

    monkeypatch.setattr(dialog_service, "resolve_model_type", lambda _tid, _llm_id: ["chat"])
    monkeypatch.setattr(dialog_service.TenantLLMService, "llm_id2llm_type", lambda _llm_id: "chat")
    monkeypatch.setattr(dialog_service, "resolve_model_config", lambda _tid, _type, _llm_id: _LLM_CONFIG)
    monkeypatch.setattr(dialog_service.TenantLangfuseService, "filter_by_tenant", lambda tenant_id: None)
    monkeypatch.setattr(dialog_service, "get_models", lambda _dialog, **_kwargs: ([_KB], chat_mdl, None, chat_mdl, None, None))
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_field_map", lambda _kb_ids: {})
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [_KB])
    monkeypatch.setattr(dialog_service.DocMetadataService, "get_flatted_meta_by_kbs", lambda _ids: {})
    monkeypatch.setattr(dialog_service.settings, "retriever", VisionRetriever(), raising=False)
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    monkeypatch.setattr(dialog_service, "kb_prompt", recording_kb_prompt)
    monkeypatch.setattr(dialog_service, "_resolve_grounder_model", lambda _dialog, _chat_mdl: chat_mdl)
    monkeypatch.setattr(dialog_service, "_prompt_image_ids", fake_prompt_image_ids)
    monkeypatch.setattr(dialog_service, "_prompt_image_data_uris_with_specs", fake_uris)
    monkeypatch.setattr(dialog_service, "_fetch_source_chunk_fields", fake_fields)
    monkeypatch.setattr(dialog_service, "_async_multimodal_chat", fake_mm_chat)
    monkeypatch.setattr(dialog_service, "_index_grounded_evidence",
                        lambda *_a, **_k: "[Evidence 0, Image 1, Page 1 | Identifier: NOT_APPLICABLE] Evidence.")

    dialog = _make_dialog(chat_mdl)
    dialog.llm_setting.update({"vision_multimodal_answer": True, "answer_faithfulness_check": False,
                               "structured_citation_attribution": False})
    _collect(dialog_service.async_chat(dialog, [{"role": "user", "content": "What do the images say?"}], stream=True, quote=True))

    assert seen["grounding"] == ["ck-0", "ck-1", "ck-2"]          # grounding top-k = the top-ranked candidates
    assert seen["kb_prompt"] == ["ck-0", "ck-1", "ck-2"]          # the prompt package keeps the ranked order
    assert seen["emitted"][0] == "ck-0"                           # real admission: rank 0 is emitted first


@pytest.mark.p2
def test_async_chat_langfuse_uses_start_observation(monkeypatch):
    """
    Langfuse v4 exposes start_observation(as_type="generation"), not
    start_generation(). Keep async_chat() on the migrated API.
    """
    _FakeLangfuseClient.instances = []
    monkeypatch.setattr(_FakeLangfuseClient, "fail_start_observation", False)
    llm_answer = "RAGFlow traces chat answers through Langfuse."
    chat_mdl = _StreamingChatModel(llm_answer)
    retriever = _StubRetriever()

    monkeypatch.setattr(dialog_service, "resolve_model_type", lambda _tid, _llm_id: ["chat"])
    monkeypatch.setattr(
        dialog_service.TenantLLMService, "llm_id2llm_type", lambda _llm_id: "chat"
    )
    monkeypatch.setattr(
        dialog_service,
        "resolve_model_config",
        lambda _tid, _type, _llm_id: _LLM_CONFIG,
    )
    monkeypatch.setattr(
        dialog_service.TenantLangfuseService,
        "filter_by_tenant",
        lambda tenant_id: SimpleNamespace(
            public_key="public",
            secret_key="secret",
            host="http://langfuse.local",
        ),
    )
    monkeypatch.setattr(dialog_service, "Langfuse", _FakeLangfuseClient)
    _propagate_attributes_calls.clear()
    monkeypatch.setattr(dialog_service, "propagate_attributes", _fake_propagate_attributes)
    monkeypatch.setattr(
        dialog_service,
        "get_models",
        lambda _dialog, **_kwargs: ([_KB], chat_mdl, None, chat_mdl, None, None),
    )
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_field_map", lambda _kb_ids: {})
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [_KB])
    monkeypatch.setattr(dialog_service.settings, "retriever", retriever, raising=False)
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    monkeypatch.setattr(
        dialog_service,
        "kb_prompt",
        lambda _kbinfos, _max_tokens, **_kw: (["RAGFlow is a RAG engine."], deepcopy(_KBINFOS["chunks"])),
    )

    dialog = _make_dialog(chat_mdl)
    messages = [{"role": "user", "content": "What is RAGFlow?"}]

    events = _collect(dialog_service.async_chat(dialog, messages, stream=True, quote=True))

    assert any(e.get("final") is True for e in events)
    assert len(_FakeLangfuseClient.instances) == 1
    langfuse = _FakeLangfuseClient.instances[0]
    assert langfuse.observation_kwargs["as_type"] == "generation"
    assert langfuse.observation_kwargs["trace_context"] == {"trace_id": "trace-id"}
    assert langfuse.observation_kwargs["name"] == "chat"
    assert langfuse.observation_kwargs["model"] == _LLM_CONFIG["llm_name"]
    input_payload = langfuse.observation_kwargs["input"]
    assert set(input_payload.keys()) == {"prompt", "prompt4citation", "messages"}
    assert input_payload["prompt"].startswith("You are helpful. \n\n------\n\nRAGFlow is a RAG engine.")
    assert "Additional answer style rules:" in input_payload["prompt"]
    assert input_payload["prompt4citation"] == dialog_service.citation_prompt()
    assert input_payload["messages"][0]["role"] == "system"
    assert input_payload["messages"][0]["content"].startswith("You are helpful. \n\n------\n\nRAGFlow is a RAG engine.")
    assert input_payload["messages"][1] == {"role": "user", "content": "What is RAGFlow?"}
    assert langfuse.observation.ended is True


@pytest.mark.p2
def test_async_chat_langfuse_observation_includes_session_id(monkeypatch):
    _FakeLangfuseClient.instances = []
    _propagate_attributes_calls.clear()
    monkeypatch.setattr(_FakeLangfuseClient, "fail_start_observation", False)
    chat_mdl = _StreamingChatModel("Session traces should be grouped.")
    retriever = _StubRetriever()

    monkeypatch.setattr(dialog_service, "resolve_model_type", lambda _tid, _llm_id: ["chat"])
    monkeypatch.setattr(
        dialog_service,
        "resolve_model_config",
        lambda _tid, _type, _llm_id: _LLM_CONFIG,
    )
    monkeypatch.setattr(
        dialog_service.TenantLangfuseService,
        "filter_by_tenant",
        lambda tenant_id: SimpleNamespace(
            public_key="public",
            secret_key="secret",
            host="http://langfuse.local",
        ),
    )
    monkeypatch.setattr(dialog_service, "Langfuse", _FakeLangfuseClient)
    monkeypatch.setattr(dialog_service, "propagate_attributes", _fake_propagate_attributes)
    monkeypatch.setattr(
        dialog_service,
        "get_models",
        lambda _dialog, **_kwargs: ([_KB], chat_mdl, None, chat_mdl, None, None),
    )
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_field_map", lambda _kb_ids: {})
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [_KB])
    monkeypatch.setattr(dialog_service.settings, "retriever", retriever, raising=False)
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    monkeypatch.setattr(
        dialog_service,
        "kb_prompt",
        lambda _kbinfos, _max_tokens, **_kw: (["RAGFlow is a RAG engine."], deepcopy(_KBINFOS["chunks"])),
    )

    dialog = _make_dialog(chat_mdl)
    messages = [{"role": "user", "content": "What is RAGFlow?"}]

    events = _collect(dialog_service.async_chat(dialog, messages, stream=True, quote=True, session_id="session-1"))

    assert any(e.get("final") is True for e in events)
    langfuse = _FakeLangfuseClient.instances[0]
    assert langfuse.observation_kwargs["trace_context"] == {"trace_id": "trace-id"}
    assert _propagate_attributes_calls[0]["session_id"] == "session-1"


@pytest.mark.p2
def test_get_models_passes_langfuse_trace_context_to_llm_bundles(monkeypatch):
    captured = []

    class _FakeBundle:
        def __init__(self, tenant_id, model_config, **kwargs):
            self.tenant_id = tenant_id
            self.model_config = model_config
            self.trace_context = kwargs.get("trace_context")
            self.langfuse_session_id = kwargs.get("langfuse_session_id")
            captured.append((tenant_id, model_config["model_type"], kwargs))

    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [_KB])
    monkeypatch.setattr(
        dialog_service,
        "resolve_model_config",
        lambda _tenant_id, model_type, _model_id: {**_LLM_CONFIG, "model_type": model_type},
    )
    monkeypatch.setattr(
        dialog_service,
        "get_tenant_default_model_by_type",
        lambda _tenant_id, model_type: {**_LLM_CONFIG, "model_type": model_type},
    )
    # This branch resolves chat via _resolve_dialog_model_config and rerank/vision_rerank
    # via _resolve_model_config_binding; patch both so the real tenant lookup is bypassed.
    # _resolve_model_config_binding returns None when no model id is supplied, so the
    # (unset) vision_rerank slot stays empty and the bundle count remains 4.
    monkeypatch.setattr(
        dialog_service,
        "_resolve_dialog_model_config",
        lambda _dialog: {**_LLM_CONFIG, "model_type": dialog_service.LLMType.CHAT},
    )
    monkeypatch.setattr(
        dialog_service,
        "_resolve_model_config_binding",
        lambda _tenant_id, model_type, model_name=None, tenant_model_id=None: (
            {**_LLM_CONFIG, "model_type": model_type} if (model_name or tenant_model_id) else None
        ),
    )
    monkeypatch.setattr(dialog_service, "LLMBundle", _FakeBundle)

    dialog = _make_dialog(None)
    dialog.rerank_id = "rerank-1"
    dialog.prompt_config["tts"] = True
    trace_context = {"trace_id": "trace-id"}

    dialog_service.get_models(dialog, trace_context=trace_context, langfuse_session_id="session-1")

    assert len(captured) == 4
    assert {model_type for _, model_type, _ in captured} == {
        dialog_service.LLMType.EMBEDDING,
        dialog_service.LLMType.CHAT,
        dialog_service.LLMType.RERANK,
        dialog_service.LLMType.TTS,
    }
    for _, _, kwargs in captured:
        assert kwargs["trace_context"] is trace_context
        assert kwargs["langfuse_session_id"] == "session-1"


@pytest.mark.p2
def test_async_chat_continues_when_langfuse_observation_start_fails(monkeypatch):
    """
    Langfuse tracing is best-effort; observation startup errors must not break
    chat responses.
    """
    _FakeLangfuseClient.instances = []
    monkeypatch.setattr(_FakeLangfuseClient, "fail_start_observation", True)
    llm_answer = "RAGFlow still answers when tracing is unavailable."
    chat_mdl = _StreamingChatModel(llm_answer)
    retriever = _StubRetriever()

    monkeypatch.setattr(dialog_service, "resolve_model_type", lambda _tid, _llm_id: ["chat"])
    monkeypatch.setattr(
        dialog_service.TenantLLMService, "llm_id2llm_type", lambda _llm_id: "chat"
    )
    monkeypatch.setattr(
        dialog_service,
        "resolve_model_config",
        lambda _tid, _type, _llm_id: _LLM_CONFIG,
    )
    monkeypatch.setattr(
        dialog_service.TenantLangfuseService,
        "filter_by_tenant",
        lambda tenant_id: SimpleNamespace(
            public_key="public",
            secret_key="secret",
            host="http://langfuse.local",
        ),
    )
    monkeypatch.setattr(dialog_service, "Langfuse", _FakeLangfuseClient)
    _propagate_attributes_calls.clear()
    monkeypatch.setattr(dialog_service, "propagate_attributes", _fake_propagate_attributes)
    monkeypatch.setattr(
        dialog_service,
        "get_models",
        lambda _dialog, **_kwargs: ([_KB], chat_mdl, None, chat_mdl, None, None),
    )
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_field_map", lambda _kb_ids: {})
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [_KB])
    monkeypatch.setattr(dialog_service.settings, "retriever", retriever, raising=False)
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    monkeypatch.setattr(
        dialog_service,
        "kb_prompt",
        lambda _kbinfos, _max_tokens, **_kw: (["RAGFlow is a RAG engine."], deepcopy(_KBINFOS["chunks"])),
    )

    dialog = _make_dialog(chat_mdl)
    messages = [{"role": "user", "content": "What is RAGFlow?"}]

    events = _collect(dialog_service.async_chat(dialog, messages, stream=True, quote=True))

    final_events = [e for e in events if e.get("final") is True]
    assert len(final_events) == 1
    assert "answer" in final_events[0]
    assert len(_FakeLangfuseClient.instances) == 1
    assert _FakeLangfuseClient.instances[0].observation_kwargs is None
    assert _FakeLangfuseClient.instances[0].observation.ended is False


# ---------------------------------------------------------------------------
# answer_carries_own_citations — guards the legacy [ID:N] synthesis fallbacks
# from firing on a structured claim-anchor answer (citation-collapse bug).
# ---------------------------------------------------------------------------

from common.text_utils import normalize_arabic_digits  # noqa: E402


def _self_cited(answer: str) -> bool:
    return dialog_service.answer_carries_own_citations(
        answer, normalize_arabic_digits(answer) or ""
    )


@pytest.mark.p2
def test_answer_carries_own_citations_detects_id_markers():
    assert _self_cited("RAGFlow is a RAG engine [ID:0].") is True


@pytest.mark.p2
def test_answer_carries_own_citations_detects_claim_anchors():
    # The core regression: an anchor-only answer (claim-anchor mode contract,
    # no [ID:N]) must be recognized as self-cited so neither fallback appends
    # synthetic [ID:N] that would flip attribute_answer_claims out of anchor
    # mode and strip every anchor.
    assert _self_cited("Acupuncture helps wrist pain. {{CLAIM:c1}}") is True


@pytest.mark.p2
def test_answer_carries_own_citations_detects_multi_id_anchor():
    assert _self_cited("Two formulas apply here. {{CLAIM:c9,c10}}") is True


@pytest.mark.p2
def test_answer_carries_own_citations_detects_arabic_digit_anchor():
    # A multilingual answer may number anchors with Arabic-Indic digits. The
    # anchor regex must match these too, or the fallback fires and collapses
    # citations for non-ASCII-numbered anchors.
    assert _self_cited("الوخز بالإبر يساعد. {{CLAIM:c٣}}") is True
    assert _self_cited("Extended Arabic digits. {{CLAIM:c۳}}") is True


@pytest.mark.p2
def test_answer_carries_own_citations_detects_arabic_digit_markers():
    # Arabic-Indic digits are normalized before the [ID:N] check.
    assert _self_cited("Mentioned in source [ID:٣].") is True


@pytest.mark.p2
def test_answer_carries_own_citations_false_for_uncited_answer():
    # A genuinely uncited answer must still let the fallbacks run.
    assert _self_cited("RAGFlow parses documents with deep understanding.") is False


def _drive_async_chat_recording_shape(monkeypatch, *, candidate, classifier_shape="focused"):
    """Run the real async_chat with the harness above and record the invariant-158 order:
    catalog candidate → answer-shape classification → ONE evidence selection with that shape."""
    chat_mdl = _StreamingChatModel("RAGFlow is a RAG engine.")
    monkeypatch.setattr(dialog_service, "resolve_model_type", lambda _tid, _llm_id: ["chat"])
    monkeypatch.setattr(dialog_service.TenantLLMService, "llm_id2llm_type", lambda _llm_id: "chat")
    monkeypatch.setattr(dialog_service, "resolve_model_config", lambda _tid, _type, _llm_id: _LLM_CONFIG)
    monkeypatch.setattr(dialog_service.TenantLangfuseService, "filter_by_tenant", lambda tenant_id: None)
    monkeypatch.setattr(dialog_service, "get_models", lambda _dialog, **_kwargs: ([_KB], chat_mdl, None, chat_mdl, None, None))
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_field_map", lambda _kb_ids: {})
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [_KB])
    monkeypatch.setattr(dialog_service.settings, "retriever", _StubRetriever(), raising=False)
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    monkeypatch.setattr(
        dialog_service, "kb_prompt",
        lambda _kbinfos, _max_tokens, **_kw: (["RAGFlow is a RAG engine."], deepcopy(_KBINFOS["chunks"])),
    )
    order = []
    monkeypatch.setattr(dialog_service, "catalog_candidate", lambda chunks, **_kw: order.append("candidate") or candidate)

    async def _classify(question, prior_turns, mdl, timeout_s=None):
        order.append(f"classify:{question}")
        return classifier_shape, {"outcome": "ok" if classifier_shape else "timeout", "attempts": 1, "cache_hit": False, "turns_kept": len(prior_turns),
                           "turns_total": len(prior_turns), "elapsed_s": 0.01, "deadline_s": 20.0}

    monkeypatch.setattr(dialog_service, "classify_answer_shape", _classify)
    real_select = dialog_service._select_prompt_evidence

    def _select(chunks, **kw):
        order.append(f"select:{kw.get('answer_shape')}")
        return real_select(chunks, **kw)

    monkeypatch.setattr(dialog_service, "_select_prompt_evidence", _select)
    _collect(dialog_service.async_chat(_make_dialog(chat_mdl), [{"role": "user", "content": "What is RAGFlow?"}], stream=True, quote=True))
    return order


@pytest.mark.p2
def test_catalog_candidate_is_classified_once_before_the_single_selection(monkeypatch):
    order = _drive_async_chat_recording_shape(monkeypatch, candidate=True)
    assert order == ["candidate", "classify:What is RAGFlow?", "select:focused"]


@pytest.mark.p2
def test_an_unresolved_classification_selects_ranked_not_catalog(monkeypatch):
    order = _drive_async_chat_recording_shape(monkeypatch, candidate=True, classifier_shape=None)
    assert order == ["candidate", "classify:What is RAGFlow?", "select:unresolved"]


@pytest.mark.p2
def test_a_non_candidate_turn_pays_no_classification(monkeypatch):
    order = _drive_async_chat_recording_shape(monkeypatch, candidate=False)
    assert order == ["candidate", "select:None"]


# ---------------------------------------------------------------------------
# Grounding request timeout (w2a/paid/grounding_timeout_design.md, RC-24): the
# batched and single grounding flows of the real async_chat, on the real
# _async_multimodal_chat, with a scripted grounder and a short timeout.
# ---------------------------------------------------------------------------

_STALL = None  # a scripted grounder reply that never arrives


class _ScriptedGrounder:
    """Answers each call from `script(regions, attempt)`: a reply string, or _STALL. `regions` = the chunk indices
    whose images the call carries; `attempt` = how many calls carried the same regions before."""

    def __init__(self, script):
        self.script = script
        self.model_config = {"llm_name": "grounder-rc24", "llm_factory": "OpenAI", "model_type": "image2text"}
        self.calls = []

    async def async_chat(self, system, history, gen_conf, **kwargs):
        import json
        import re
        import time

        regions = tuple(int(n) for n in re.findall(r"IMG(\d+)", json.dumps(history) + json.dumps(kwargs.get("images"))))
        call = {"regions": regions, "started": time.monotonic(), "cancelled": False}
        attempt = sum(1 for c in self.calls if c["regions"] == regions)
        self.calls.append(call)
        reply = self.script(regions, attempt)
        try:
            if reply is _STALL:
                # Bounded, so code without the timeout fails these pins instead of hanging the run.
                await asyncio.sleep(3)
                return _region_reply(regions).replace("Grounded", "Late")
            await asyncio.sleep(0)
            return reply
        except asyncio.CancelledError:
            call["cancelled"] = True
            raise
        finally:
            call["ended"] = time.monotonic()


class _RecordingAnswerModel(_StreamingChatModel):
    def __init__(self, answer: str):
        super().__init__(answer)
        self.prompts = []

    async def async_chat_streamly_delta(self, system_prompt, messages, gen_conf, **_kwargs):
        self.prompts.append(system_prompt)
        yield self.answer

    async def async_chat(self, system_prompt, messages, gen_conf, **_kwargs):
        self.prompts.append(system_prompt)
        return self.answer


def _region_reply(regions):
    return "\n".join(f"[Region {r} | Page {r + 1} | Identifier: NOT_APPLICABLE] Grounded region {r} text." for r in regions)


def _drive_grounding(monkeypatch, grounder, *, chunk_texts, batched, setting=None, mode=None):
    """One async_chat turn over len(chunk_texts) vision chunks (chunk i = image IMGi). `batched` forces the batched
    route (provider image cap 1, one region per batch); otherwise the single call. Returns (final event, answer
    model)."""
    answer_mdl = _RecordingAnswerModel("Grounded answer.")

    def vchunk(i, text):
        return {"chunk_id": f"ck-{i}", "doc_id": "doc-v", "content_ltks": text, "content_with_weight": text,
                "image_id": f"img-{i}", "img_id": f"img-{i}", "page_num": i + 1, "vision_hit": True,
                "source_branch": "vision+text", "vector": [0.1], "docnm_kwd": "vision.pdf", "similarity": 1.0 - i / 10}

    chunks = [vchunk(i, text) for i, text in enumerate(chunk_texts)]
    kbinfos = {"chunks": chunks, "doc_aggs": [{"doc_id": "doc-v", "doc_name": "vision.pdf", "count": len(chunks)}],
               "total": len(chunks)}

    class VisionRetriever(_StubRetriever):
        async def retrieval(self, *_args, **_kwargs):
            return deepcopy(kbinfos)

    async def fake_prompt_image_ids(*_args, **_kwargs):
        return [c["image_id"] for c in chunks]

    async def fake_uris(prompt_chunks, *_args, max_images=None, **_kwargs):
        n = len(prompt_chunks) if max_images is None else min(len(prompt_chunks), max_images)
        return ([f"data:image/png;base64,IMG{i}" for i in range(n)],
                [{"chunk_index": i, "image_id": f"img-{i}", "page_num": i + 1, "doc_id": "doc-v"} for i in range(n)])

    async def fake_fields(*_args, **_kwargs):
        return {}

    from api.db.services import doc_metadata_service, document_service, vision_pipeline

    monkeypatch.setattr(document_service.DocumentService, "get_by_ids", classmethod(lambda cls, ids: []))
    monkeypatch.setattr(doc_metadata_service.DocMetadataService, "get_document_metadata", classmethod(lambda cls, i: {}))
    monkeypatch.setattr(vision_pipeline, "_GROUNDING_IMAGE_LIMIT_CACHE", {})
    monkeypatch.setattr(dialog_service, "resolve_model_type", lambda _tid, _llm_id: ["chat"])
    monkeypatch.setattr(dialog_service.TenantLLMService, "llm_id2llm_type", lambda _llm_id: "chat")
    monkeypatch.setattr(dialog_service, "resolve_model_config", lambda _tid, _type, _llm_id: _LLM_CONFIG)
    monkeypatch.setattr(dialog_service.TenantLangfuseService, "filter_by_tenant", lambda tenant_id: None)
    monkeypatch.setattr(dialog_service, "get_models",
                        lambda _dialog, **_kwargs: ([_KB], answer_mdl, None, answer_mdl, None, None))
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_field_map", lambda _kb_ids: {})
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [_KB])
    monkeypatch.setattr(dialog_service.DocMetadataService, "get_flatted_meta_by_kbs", lambda _ids: {})
    monkeypatch.setattr(dialog_service.settings, "retriever", VisionRetriever(), raising=False)
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    monkeypatch.setattr(dialog_service, "kb_prompt", lambda _kbinfos, _max_tokens, **_kw: ([], deepcopy(chunks)))
    monkeypatch.setattr(dialog_service, "_resolve_grounder_model", lambda _dialog, _chat_mdl: grounder)
    monkeypatch.setattr(dialog_service, "_prompt_image_ids", fake_prompt_image_ids)
    monkeypatch.setattr(dialog_service, "_prompt_image_data_uris_with_specs", fake_uris)
    monkeypatch.setattr(dialog_service, "_fetch_source_chunk_fields", fake_fields)
    if batched:
        monkeypatch.setattr(dialog_service, "_grounding_image_limit_for", lambda _key: 1)
    if mode is not None:
        monkeypatch.setattr(dialog_service, "_multimodal_answer_mode", lambda **_kw: mode)

    dialog = _make_dialog(answer_mdl)
    dialog.llm_setting.update({"vision_multimodal_answer": True, "answer_faithfulness_check": False,
                               "structured_citation_attribution": False,
                               "vision_grounding_request_timeout_seconds": 0.2,
                               "vision_grounding_regions_per_batch": 1, **(setting or {})})
    events = _collect(dialog_service.async_chat(dialog, [{"role": "user", "content": "What do the images say?"}],
                                                stream=True, quote=True))
    final = [event for event in events if event.get("final") is True][0]
    return final, answer_mdl


def _grounding_gaps(caplog):
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("Grounding gaps")]


def _calls_for(grounder, regions):
    return [c for c in grounder.calls if c["regions"] == regions]


@pytest.mark.p2
def test_grounding_timeout_one_batch_times_out_and_the_others_answer(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: _STALL if regions == (0,) else _region_reply(regions))
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _drive_grounding(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1.", "Passage 2."],
                                         batched=True, setting={"vision_grounding_parallel_batches": 3})

    timed_out = _calls_for(grounder, (0,))
    assert len(timed_out) == 1 and timed_out[0]["cancelled"]
    assert _grounding_gaps(caplog) == [
        "Grounding gaps (ungrounded batches dropped): [{'batch': 0, 'chunks': [0], 'reason': 'grounder_timeout_text_fallback'}]"
    ]
    prompt = answer_mdl.prompts[-1]
    assert "Passage 0." in prompt
    assert "Grounded region 1 text." in prompt and "Grounded region 2 text." in prompt


@pytest.mark.p2
def test_grounding_timeout_a_stalled_slot_leaves_the_other_slots_running(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: _STALL if regions == (0,) else _region_reply(regions))
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _drive_grounding(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1.", "Passage 2."],
                                         batched=True, setting={"vision_grounding_parallel_batches": 2})

    (stalled,), (first,), (second,) = (_calls_for(grounder, (r,)) for r in range(3))
    # Batches 1 and 2 share the second slot while batch 0 holds the first until its timeout.
    assert first["started"] < stalled["ended"] and second["started"] < stalled["ended"]
    assert first["ended"] <= second["started"]
    prompt = answer_mdl.prompts[-1]
    assert prompt.index("Passage 0.") < prompt.index("Grounded region 1 text.") < prompt.index("Grounded region 2 text.")


@pytest.mark.p2
def test_grounding_timeout_after_a_transient_error_ends_as_a_timeout(monkeypatch, caplog):
    def script(regions, attempt):
        if regions != (0,):
            return _region_reply(regions)
        return "**ERROR**: SERVER_ERROR - upstream 503" if attempt == 0 else _STALL

    grounder = _ScriptedGrounder(script)
    with caplog.at_level(logging.INFO):
        _drive_grounding(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                         setting={"vision_grounding_parallel_batches": 2})

    calls = _calls_for(grounder, (0,))
    assert len(calls) == 2 and calls[1]["cancelled"]
    assert _grounding_gaps(caplog) == [
        "Grounding gaps (ungrounded batches dropped): [{'batch': 0, 'chunks': [0], 'reason': 'grounder_timeout_text_fallback'}]"
    ]


@pytest.mark.p2
def test_grounding_transient_error_alone_is_retried(monkeypatch, caplog):
    def script(regions, attempt):
        if regions == (0,) and attempt == 0:
            return "**ERROR**: SERVER_ERROR - upstream 503"
        return _region_reply(regions)

    grounder = _ScriptedGrounder(script)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _drive_grounding(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                                         setting={"vision_grounding_parallel_batches": 2})

    assert len(_calls_for(grounder, (0,))) == 2
    assert _grounding_gaps(caplog) == []
    assert "Grounded region 0 text." in answer_mdl.prompts[-1]


@pytest.mark.p2
def test_grounding_timeout_every_batch_then_the_single_call_is_bounded_too(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: _STALL)
    with caplog.at_level(logging.INFO):
        _drive_grounding(monkeypatch, grounder, chunk_texts=["", "", ""], batched=True)

    assert _grounding_gaps(caplog) == [
        "Grounding gaps (ungrounded batches dropped): [{'batch': 0, 'chunks': [0], 'reason': 'grounder_timeout'}, "
        "{'batch': 1, 'chunks': [1], 'reason': 'grounder_timeout'}, {'batch': 2, 'chunks': [2], 'reason': 'grounder_timeout'}]"
    ]
    messages = [r.getMessage() for r in caplog.records]
    assert "Batched grounding produced no evidence; falling back to single-call grounding" in messages
    # three batched calls, then the single-call recovery, every one ended by the timeout
    assert len(grounder.calls) == 4 and all(c["cancelled"] for c in grounder.calls)


@pytest.mark.p2
def test_grounding_timeout_single_call_in_extraction_mode_answers_the_fixed_text(monkeypatch, caplog):
    from api.db.services.vision_pipeline import _multimodal_insufficient_visible_evidence

    grounder = _ScriptedGrounder(lambda regions, attempt: _STALL)
    final, _ = _drive_grounding(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=False, mode="extraction")

    assert len(grounder.calls) == 1 and grounder.calls[0]["cancelled"]
    assert final["answer"] == _multimodal_insufficient_visible_evidence("extraction")


def _no_evidence_route(caplog):
    return [r.getMessage().rsplit("falling back to ", 1)[1] for r in caplog.records
            if r.getMessage().startswith("Multimodal grounding produced no usable evidence")]


@pytest.mark.p2
def test_grounding_timeout_single_call_takes_the_condensed_fallback(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: _STALL)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _drive_grounding(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=False)

    assert len(grounder.calls) == 1 and grounder.calls[0]["cancelled"]
    assert _no_evidence_route(caplog) == ["condensed retrieved-text answer"]
    assert "ID: 0\nPassage 0." in answer_mdl.prompts[-1]


@pytest.mark.p2
def test_grounding_timeout_single_call_without_locator_text_takes_the_text_path(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: _STALL)
    with caplog.at_level(logging.INFO):
        _drive_grounding(monkeypatch, grounder, chunk_texts=[""], batched=False)

    assert len(grounder.calls) == 1 and grounder.calls[0]["cancelled"]
    assert _no_evidence_route(caplog) == ["text-only answer"]


@pytest.mark.p2
def test_grounding_image_limit_error_then_timeout(monkeypatch, caplog):
    def script(regions, attempt):
        return "**ERROR**: Too many images in request: 3 > 2" if len(regions) == 3 else _STALL

    grounder = _ScriptedGrounder(script)
    with caplog.at_level(logging.INFO):
        _drive_grounding(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1.", "Passage 2."], batched=False)

    assert [(c["regions"], c["cancelled"]) for c in grounder.calls] == [((0, 1, 2), False), ((0, 1), True)]
    assert _no_evidence_route(caplog) == ["condensed retrieved-text answer"]
