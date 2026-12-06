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


def isolate_turn_database_reads(monkeypatch):
    """RC-166: the database reads a stubbed chat turn reaches, stubbed with what the database returns for this
    module's fake ids (no document, no metadata, no conversation, no opted-in dataset). Shared by the modules
    that drive `async_chat` through this module's fixtures; each calls it from its own autouse fixture."""
    from api.db.services import conversation_service, vision_pipeline
    from api.db.services.doc_metadata_service import DocMetadataService
    import rag.visual_graph_harvest as harvest

    async def _no_page_image_docs(_doc_ids):
        return set()

    # An unknown document has no metadata ({}), so no outline.
    monkeypatch.setattr(DocMetadataService, "get_document_metadata_or_raise", classmethod(lambda cls, _doc_id: {}))
    # An unknown document is neither a PDF nor a VISUAL document.
    monkeypatch.setattr(vision_pipeline, "_page_image_doc_ids", _no_page_image_docs)
    # An unknown session has no conversation row.
    monkeypatch.setattr(conversation_service.ConversationService, "query", classmethod(lambda cls, *_a, **_kw: []))
    # An unknown dataset never opted in to harvesting: nothing is pushed.
    monkeypatch.setattr(harvest, "maybe_push_harvest", lambda **_kw: 0)


@pytest.fixture(autouse=True)
def _isolate_turn_database_reads(monkeypatch):
    isolate_turn_database_reads(monkeypatch)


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


def _patch_single_call_images(monkeypatch, *specs):
    """Invariant 231 (B2b-2b, X2 seams): the single call's metadata enumeration returns one page spec per
    `(chunk index, image id, page)`, tagged with its chunk's unit as the builder tags it; every admitted spec loads."""
    from api.db.services.grounding_waves import LoadedImages

    def enumerate_specs(prompt_chunks, *, units, **_kwargs):
        unit_of = {i: u.id for u in units for i in u.indices}
        return [{"chunk_index": i, "image_id": image_id, "page_num": page, "unit_id": unit_of[i], "members": [i]}
                for i, image_id, page in specs if i < len(prompt_chunks)]

    async def load_fragment(fragment, _admitted):
        ids = tuple(s for s, _ in fragment.specs)
        return LoadedImages(uris=["data:image/png;base64,AAAA" for _ in ids], specs=ids)

    monkeypatch.setattr(dialog_service, "enumerate_unit_specs", enumerate_specs)
    monkeypatch.setattr(dialog_service, "_load_fragment", load_fragment)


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
    _patch_single_call_images(monkeypatch, (0, "img-vision", 1))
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
    _patch_single_call_images(monkeypatch, (0, "img-0", 1))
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


class _KindRecordingChatModel(_StreamingChatModel):
    """Records the call kind (invariant 231, Commit I) each chat call runs under."""

    def __init__(self, answer: str, kinds: list):
        super().__init__(answer)
        self.kinds = kinds

    async def async_chat_streamly_delta(self, system_prompt, messages, gen_conf, **_kwargs):
        from common.llm_call_kind import current_call_kind

        self.kinds.append(current_call_kind())
        yield self.answer

    async def async_chat(self, system_prompt, messages, gen_conf, **_kwargs):
        from common.llm_call_kind import current_call_kind

        self.kinds.append(current_call_kind())
        return self.answer


def _run_ranked_package_stub_turn(monkeypatch, *, stream: bool):
    """The stub fixture of test_async_chat_prompt_and_grounding_consume_the_ranked_package, returning the
    events, the grounder call count and the call-kind histogram (model calls and grounder calls)."""
    kinds: list = []
    chat_mdl = _KindRecordingChatModel("Answer.", kinds)

    def vchunk(i):
        return {"chunk_id": f"ck-{i}", "doc_id": "doc-v", "content_ltks": f"text {i}", "content_with_weight": f"Passage {i}.",
                "image_id": f"img-{i}", "img_id": f"img-{i}", "page_num": i + 1, "vision_hit": True,
                "source_branch": "vision+text", "vector": [0.1], "docnm_kwd": "vision.pdf", "similarity": 1.0 - i / 10}

    kbinfos = {"chunks": [vchunk(i) for i in range(3)], "doc_aggs": [{"doc_id": "doc-v", "doc_name": "vision.pdf", "count": 3}], "total": 3}

    class VisionRetriever(_StubRetriever):
        async def retrieval(self, *_args, **_kwargs):
            return deepcopy(kbinfos)

    async def fake_prompt_image_ids(chunks, *_args, **_kwargs):
        return ["img-0"]

    from api.db.services import doc_metadata_service, document_service

    monkeypatch.setattr(document_service.DocumentService, "get_by_ids", classmethod(lambda cls, ids: []))
    monkeypatch.setattr(doc_metadata_service.DocMetadataService, "get_document_metadata", classmethod(lambda cls, i: {}))

    grounder_calls: list = []

    async def fake_mm_chat(*_args, **_kwargs):
        from common.llm_call_kind import current_call_kind

        grounder_calls.append(current_call_kind())
        kinds.append(current_call_kind())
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
    monkeypatch.setattr(dialog_service, "_resolve_grounder_model", lambda _dialog, _chat_mdl: chat_mdl)
    monkeypatch.setattr(dialog_service, "_prompt_image_ids", fake_prompt_image_ids)
    _patch_single_call_images(monkeypatch, (0, "img-0", 1))
    monkeypatch.setattr(dialog_service, "_fetch_source_chunk_fields", fake_fields)
    monkeypatch.setattr(dialog_service, "_async_multimodal_chat", fake_mm_chat)
    monkeypatch.setattr(dialog_service, "_index_grounded_evidence",
                        lambda *_a, **_k: "[Evidence 0, Image 1, Page 1 | Identifier: NOT_APPLICABLE] Evidence.")

    dialog = _make_dialog(chat_mdl)
    dialog.llm_setting.update({"vision_multimodal_answer": True, "answer_faithfulness_check": False,
                               "structured_citation_attribution": False})
    events =_collect(dialog_service.async_chat(dialog, [{"role": "user", "content": "What do the images say?"}], stream=stream, quote=True))
    return events, grounder_calls, kinds


_INV231_GOLDEN_PATH = __import__("pathlib").Path(__file__).with_name("inv231_stub_turn_golden.json")


@pytest.mark.p2
@pytest.mark.parametrize("stream", [True, False])
def test_golden_stub_turn_unchanged_under_commit_i(monkeypatch, stream):
    """Invariant 231, Commit I: instrumentation changes no behaviour. The stub turn's answer, reference
    (refs, selected_chunks, turn_state) and grounder call count equal the golden recorded at HEAD
    019bcc7dc before Commit I (stream and non-stream produce the same final event). Re-recorded at B2b-2b
    (invariant 231): the stub's positional reply parses empty and now takes the AGG stored-text fallback through
    Stage 2 (C9/C11) instead of the no-evidence route; the diff is listed in the audit. Re-recorded at S-C C2:
    each `evidence_allocation_trace` record gains `unit_id` (A2d, keys only added); nothing else differs."""
    import json

    events, grounder_calls, _kinds = _run_ranked_package_stub_turn(monkeypatch, stream=stream)
    final = events[-1]
    observed = json.loads(json.dumps(
        {"answer": final["answer"], "reference": final["reference"], "grounding_calls": len(grounder_calls)},
        sort_keys=True, default=repr,
    ))
    assert observed == json.loads(_INV231_GOLDEN_PATH.read_text())


@pytest.mark.p2
@pytest.mark.parametrize("stream,answer_kind", [(True, "answer.final.stream"), (False, "answer.final")])
def test_every_answer_path_chat_is_scoped(monkeypatch, stream, answer_kind):
    """Invariant 231, Commit I: every chat call the stub turn makes runs under a named call kind (read at
    call time by the stub model and the grounder stub); none reads the default `other`."""
    _events, _grounder_calls, kinds = _run_ranked_package_stub_turn(monkeypatch, stream=stream)
    assert kinds == ["grounder.single", answer_kind]


@pytest.mark.p2
def test_turn_trace_records_route_and_grounder_call(monkeypatch):
    """Invariant 231, Commit I: with a TurnTrace installed the turn records its route (R2 here), one
    single-call grounder record and the final evidence source; without one nothing is recorded (the
    golden test covers the uninstalled turn)."""
    from common.llm_call_kind import TurnTrace, turn_trace

    trace = TurnTrace()
    token = turn_trace.set(trace)
    try:
        _run_ranked_package_stub_turn(monkeypatch, stream=True)
    finally:
        turn_trace.reset(token)
    assert [r["route"] for r in trace.of_type("route")] == ["R2"]
    calls = trace.of_type("grounder.call")
    # the stub's positional `[Image 1 …]` reply parses empty on the region parser (invariant 231, B2b-2b: the call
    # status is the fragment status, and AGG takes the stored-text fallback)
    assert [(c["route"], c["kind"], c["attempts"], c["images"], c["status"]) for c in calls] == [
        ("R2", "grounder.single", 1, 1, "parse_empty"),
    ]
    assert calls[0]["spec_keys"] == ["0::img-0:1:"]
    assert len(trace.of_type("route.final")) == 1


@pytest.mark.p2
def test_batched_turn_labels_each_grounder_call_and_traces_r1(monkeypatch, caplog):
    """Invariant 231, Commit I, on R1 (batched, FRAG(R1) since B2b-2a): each image fragment runs as
    `grounder.image_batch` and each text fragment (one per unit pack) as `grounder.text_only`, read by the grounder at
    call time through the real `_async_multimodal_chat`; with a TurnTrace installed the turn records the R1 route,
    the selected spec keys, the fragments (O-f) and one record per call."""
    from common.llm_call_kind import TurnTrace, turn_trace

    grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions))
    trace = TurnTrace()
    token = turn_trace.set(trace)
    try:
        with caplog.at_level(logging.INFO):
            _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                        text_only_texts=["Epub note two."], source_texts=["Source zero locator.", "Source one locator."])
    finally:
        turn_trace.reset(token)

    assert _batched_path_completed(caplog)
    assert sorted((c["kind"], c["regions"]) for c in grounder.calls) == [
        ("grounder.image_batch", (0,)), ("grounder.image_batch", (1,)), ("grounder.text_only", (2,)),
    ]
    assert [r["route"] for r in trace.of_type("route")] == ["R1"]
    assert [(f["fid"], f["units"]) for f in trace.of_type("grounder.partition")[0]["fragments"]] == [
        ("R1:ck-0#0", ["ck-0"]), ("R1:ck-1#0", ["ck-1"]), ("R1:ck-2#0", ["ck-2"]),
    ]
    calls = sorted(trace.of_type("grounder.call"), key=lambda r: r["call_i"])
    assert [(c["call_i"], c["kind"], c["regions"], c["status"]) for c in calls] == [
        ("R1:ck-0#0", "grounder.image_batch", [0], "ok"), ("R1:ck-1#0", "grounder.image_batch", [1], "ok"),
        ("R1:ck-2#0", "grounder.text_only", [2], "ok"),
    ]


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
    whose images the call carries (for an image-free call: its `[Region N | text-only]` locator blocks); `attempt` =
    how many calls carried the same regions before. Each call records its system prompt, image count, gen_conf and
    transport (images in the messages, or the `images` keyword)."""

    def __init__(self, script, factory="OpenAI"):
        self.script = script
        self.model_config = {"llm_name": "grounder-rc24", "llm_factory": factory, "model_type": "image2text"}
        self.calls = []

    async def async_chat(self, system, history, gen_conf, **kwargs):
        import json
        import re
        import time

        images = tuple(int(n) for n in re.findall(r"IMG(\d+)", json.dumps(history) + json.dumps(kwargs.get("images"))))
        regions = images or tuple(int(n) for n in re.findall(r"\[Region (\d+) \| text-only\]", system))
        from common.llm_call_kind import current_call_kind

        call = {"regions": regions, "started": time.monotonic(), "cancelled": False, "system": system,
                "images": len(images), "history": history, "gen_conf": dict(gen_conf),
                "transport": "images-kwarg" if "images" in kwargs else "chat-messages", "kind": current_call_kind()}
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
        self.gen_confs = []

    async def async_chat_streamly_delta(self, system_prompt, messages, gen_conf, **_kwargs):
        self.prompts.append(system_prompt)
        self.gen_confs.append(dict(gen_conf))
        yield self.answer

    async def async_chat(self, system_prompt, messages, gen_conf, **_kwargs):
        self.prompts.append(system_prompt)
        self.gen_confs.append(dict(gen_conf))
        return self.answer


def _region_reply(regions):
    return "\n".join(f"[Region {r} | Page {r + 1} | Identifier: NOT_APPLICABLE] Grounded region {r} text." for r in regions)


def _drive_grounding(monkeypatch, grounder, *, chunk_texts, batched, setting=None, mode=None, text_only_texts=(),
                     source_texts=None, chunk_extra=None, image_limit=1, crops=None, budgets=None, load_images=True,
                     shared_limit=None, llm_types=("chat",), knowledges=(), enumerate_specs=None, load_fragment=None,
                     page_image_doc_ids=None, manifests=None, quote=True, events_out=None, stream=True):
    """One async_chat turn over len(chunk_texts) vision chunks (chunk i = image IMGi), then one text-only chunk per
    `text_only_texts` (no image). `batched` forces the batched route (provider image cap `image_limit`, one region
    per batch unless `setting` says otherwise); otherwise the single call. `source_texts[i]` = the source payload text
    of vision chunk i (the main locator), `chunk_extra[i]` = field overrides, `crops` = the source-crop preference,
    `budgets` = the (main, text-only, per text-only block) locator budgets, `shared_limit` = the shared locator token
    limit, `load_images` = False (every image load fails) or the number of load sessions that succeed (all fragment
    loads of one FRAG route are one; each single-call attempt's load is one), `enumerate_specs(prompt_chunks, **kw)` /
    `load_fragment(fragment, admitted)` replace the enumeration and loader stubs of every route, `page_image_doc_ids` = what the page-image lookup returns, `manifests` = the section
    manifests the assembly returns (invariant 231, B2b-2a), `llm_types` = the
    dialog model's types, `knowledges` = the text knowledge kb_prompt returns (none: citations off). Returns
    (final event, answer model); a suppressed stream also ends in a final event (invariant 194)."""
    answer_mdl = _RecordingAnswerModel("Grounded answer.")

    def vchunk(i, text):
        return {"chunk_id": f"ck-{i}", "doc_id": "doc-v", "content_ltks": text, "content_with_weight": text,
                "image_id": f"img-{i}", "img_id": f"img-{i}", "page_num": i + 1, "vision_hit": True,
                "source_branch": "vision+text", "vector": [0.1], "docnm_kwd": "vision.pdf", "similarity": 1.0 - i / 10}

    def tchunk(i, text):
        return {"chunk_id": f"ck-{i}", "doc_id": f"doc-t{i}", "content_ltks": text, "content_with_weight": text,
                "source_branch": "text", "vector": [0.1], "docnm_kwd": f"notes-{i}.epub", "similarity": 0.5 - i / 100}

    chunks = [vchunk(i, text) for i, text in enumerate(chunk_texts)]
    chunks += [tchunk(len(chunks) + j, text) for j, text in enumerate(text_only_texts)]
    for i, extra in (chunk_extra or {}).items():
        chunks[i].update(extra)
    kbinfos = {"chunks": chunks, "doc_aggs": [{"doc_id": "doc-v", "doc_name": "vision.pdf", "count": len(chunks)}],
               "total": len(chunks)}

    class VisionRetriever(_StubRetriever):
        async def retrieval(self, *_args, **_kwargs):
            return deepcopy(kbinfos)

    async def fake_prompt_image_ids(*_args, **_kwargs):
        return [c["image_id"] for c in chunks if c.get("image_id")]

    loads = []

    def fake_enumerate(prompt_chunks, *, units, payloads=None, **_kwargs):
        # Invariant 231 (B2b-2a, W1 seam): the fragmented route's metadata-only enumeration, one page spec per vision
        # chunk, tagged with its unit as the real builder tags it (admission drops untagged specs).
        from api.db.services.vision_pipeline import _has_image_eligible_evidence

        enumerated.append(1)
        unit_of = {i: u.id for u in units for i in u.indices}
        return [{"chunk_index": i, "kind": "page", "image_id": f"img-{i}", "page_num": prompt_chunks[i]["page_num"],
                 "doc_id": "doc-v", "unit_id": unit_of[i], "members": [i]}
                for i, c in enumerate(prompt_chunks)
                if c.get("image_id") or _has_image_eligible_evidence(c, payloads or {})]

    sessions = {}

    async def fake_load_fragment(fragment, admitted):
        # W3 / X2 seam: one fragment's images. Load sessions of `load_images` (invariant 231, B2b-2b X8): every
        # fragment of one FRAG route is one session; each single-call attempt's load is its own session.
        from api.db.services.grounding_waves import LoadedImages

        single = fragment.fid.endswith(":single")
        if single or fragment.origin not in sessions:
            loads.append(1)
            if not single:
                sessions[fragment.origin] = len(loads)
        session = len(loads) if single else sessions[fragment.origin]
        loaded = load_images if isinstance(load_images, bool) else session <= load_images
        ids = tuple(s for s, _ in fragment.specs)
        if not loaded:
            return LoadedImages(uris=[], failed=ids)
        return LoadedImages(uris=[f"data:image/png;base64,IMG{admitted[s]['chunk_index']}" for s in ids], specs=ids)

    enumerated = []

    async def fake_page_image_doc_ids(_chunks):
        return page_image_doc_ids

    async def fake_assemble(candidates, _resolutions, _catalog, *, group_selected=True):
        return candidates, deepcopy(manifests), []

    async def fake_fields(*_args, **_kwargs):
        return {f"ck-{i}": {"content_with_weight": text, "page_num_int": [chunks[i]["page_num"]], "img_id": f"img-{i}",
                            "position_int": [[chunks[i]["page_num"], 0, 10, 0, 10]]}
                for i, text in enumerate(source_texts or []) if text is not None}

    from api.db.services import doc_metadata_service, document_service, vision_pipeline

    monkeypatch.setattr(document_service.DocumentService, "get_by_ids", classmethod(lambda cls, ids: []))
    monkeypatch.setattr(doc_metadata_service.DocMetadataService, "get_document_metadata", classmethod(lambda cls, i: {}))
    monkeypatch.setattr(vision_pipeline, "_GROUNDING_IMAGE_LIMIT_CACHE", {})
    monkeypatch.setattr(dialog_service, "resolve_model_type", lambda _tid, _llm_id: list(llm_types))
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
    monkeypatch.setattr(dialog_service, "kb_prompt",
                        lambda _kbinfos, _max_tokens, **_kw: (list(knowledges), deepcopy(chunks)))
    monkeypatch.setattr(dialog_service, "_resolve_grounder_model", lambda _dialog, _chat_mdl: grounder)
    monkeypatch.setattr(dialog_service, "_prompt_image_ids", fake_prompt_image_ids)
    monkeypatch.setattr(dialog_service, "enumerate_unit_specs", enumerate_specs or fake_enumerate)
    monkeypatch.setattr(dialog_service, "_load_fragment", load_fragment or fake_load_fragment)
    monkeypatch.setattr(dialog_service, "_page_image_doc_ids_for_chunks", fake_page_image_doc_ids)
    if manifests is not None:
        monkeypatch.setattr(dialog_service, "assemble_section_groups", fake_assemble)
    monkeypatch.setattr(dialog_service, "_fetch_source_chunk_fields", fake_fields)
    if batched:
        monkeypatch.setattr(dialog_service, "_grounding_image_limit_for", lambda _key: image_limit)
    if crops is not None:
        monkeypatch.setattr(dialog_service, "_multimodal_prefers_source_chunk_crops", lambda **_kw: crops)
    if budgets is not None:
        monkeypatch.setattr(dialog_service, "_mixed_locator_token_budgets", lambda **_kw: budgets)
    if shared_limit is not None:
        import dataclasses

        real_budget = dialog_service._multimodal_locator_text_budget
        monkeypatch.setattr(dialog_service, "_multimodal_locator_text_budget",
                            lambda *a, **kw: dataclasses.replace(real_budget(*a, **kw), token_limit=shared_limit))
    if mode is not None:
        monkeypatch.setattr(dialog_service, "_multimodal_answer_mode", lambda **_kw: mode)

    dialog = _make_dialog(answer_mdl)
    dialog.llm_setting.update({"vision_multimodal_answer": True, "answer_faithfulness_check": False,
                               "structured_citation_attribution": False,
                               "vision_grounding_request_timeout_seconds": 0.2,
                               "vision_grounding_regions_per_batch": 1, **(setting or {})})
    events = _collect(dialog_service.async_chat(dialog, [{"role": "user", "content": "What do the images say?"}],
                                                stream=stream, quote=quote))
    if events_out is not None:
        events_out.extend(events)
    # A non-stream turn yields exactly one answer event, without the `final` flag.
    if not stream:
        assert len(events) == 1, events
    finals = [event for event in events if event.get("final") is True] or (events if not stream else [])
    return finals[0], answer_mdl


def _group_traces(caplog):
    """Every `Evidence trace [groups]` record of the turn, in order (invariant 231: one per route that delivered; an
    R2REDO turn logs R1's, then the redo's)."""
    import ast

    prefix = "Evidence trace [groups]: "
    return [ast.literal_eval(r.getMessage()[len(prefix):]) for r in caplog.records
            if r.getMessage().startswith(prefix + "{'route'")]


def _group_trace(caplog, route=None):
    """The turn's one `Evidence trace [groups]` record (invariant 231, B2b-2a W5; B2b-2b: the single call's too), or
    the one of `route`."""
    records = [r for r in _group_traces(caplog) if route is None or r["route"] == route]
    assert len(records) == 1, records
    return records[0]


def _fragment_statuses(caplog):
    return dict(_group_trace(caplog)["fragments"])


def _fallback_members(caplog):
    """The members whose stored text the R1 record falls back to (planned-but-ungrounded or never-planned runs)."""
    return sorted(m for unit in _group_trace(caplog)["units"].values() for m in unit["fallback_runs"])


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
    assert _fragment_statuses(caplog) == {"R1:ck-0#0": "timeout", "R1:ck-1#0": "ok", "R1:ck-2#0": "ok"}
    assert _fallback_members(caplog) == [0]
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
    assert _fragment_statuses(caplog)["R1:ck-0#0"] == "timeout"
    assert _fallback_members(caplog) == [0]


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
    assert _fallback_members(caplog) == []
    assert "Grounded region 0 text." in answer_mdl.prompts[-1]


@pytest.mark.p2
def test_grounding_timeout_every_batch_then_the_single_call_is_bounded_too(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: _STALL)
    with caplog.at_level(logging.INFO):
        _drive_grounding(monkeypatch, grounder, chunk_texts=["", "", ""], batched=True)

    # empty chunks: no image call produced a block or carried stored text, so the gate fires
    record = _group_trace(caplog, route="R1")
    assert dict(record["fragments"]) == {f"R1:ck-{i}#0": "timeout" for i in range(3)}
    assert record["exit"] == "R2REDO" and record["gate_fired"] is True
    messages = [r.getMessage() for r in caplog.records]
    assert "Batched grounding produced no evidence; falling back to single-call grounding" in messages
    # three batched calls, then the single-call recovery, every one ended by the timeout; the redo's one call at the
    # cap goes through AGG with the gate off (invariant 231, B2b-2b X4): nothing to fall back to → R3
    assert len(grounder.calls) == 4 and all(c["cancelled"] for c in grounder.calls)
    redo = _group_trace(caplog, route="R2REDO")
    assert redo["states"] == ["FRAG(R1)", "AGG", "R2REDO", "AGG", "R3"] and redo["gate_fired"] is None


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


def _r3_condensed_turn(monkeypatch, grounder, **kwargs):
    """Invariant 231 (B2b-2b): a failed single call answers from the stored-text fallback (STAGE2, C9/C11); the
    condensed path is reached when AGG has no evidence (R3): the member's stored text is empty and its source payload
    carries the citeable text."""
    return _drive_grounding(monkeypatch, grounder, chunk_texts=[""], source_texts=["Passage 0."], batched=False,
                            **kwargs)


@pytest.mark.p2
def test_grounding_timeout_single_call_takes_the_condensed_fallback(monkeypatch, caplog):
    """R3 (G28): a timed-out single call with no stored text and source text takes the condensed path."""
    grounder = _ScriptedGrounder(lambda regions, attempt: _STALL)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _r3_condensed_turn(monkeypatch, grounder)

    assert len(grounder.calls) == 1 and grounder.calls[0]["cancelled"]
    assert _group_trace(caplog)["exit"] == "R3"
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

    # re-admission at the learned cap (invariant 231, X2), then the timed-out call takes the stored-text fallback
    assert [(c["regions"], c["cancelled"]) for c in grounder.calls] == [((0, 1, 2), False), ((0, 1), True)]
    record = _group_trace(caplog)
    assert record["exit"] == "STAGE2" and dict(record["fragments"]) == {"R2:single": "timeout"}
    assert _no_evidence_route(caplog) == []



# ---------------------------------------------------------------------------
# Grounding per region (w2a/paid/grounding_dup_design.md v2, RC-25): each call carries only its own regions' locator
# text and cites only its own regions; text-only chunks are grounded per region in image-free calls; the merge groups
# blocks by evidence index. Same harness as RC-24.
# ---------------------------------------------------------------------------

_SEP = "\n\n------\n\n"


def _rc25_drive(monkeypatch, grounder, *, chunk_texts, chunk_extra=None, **kwargs):
    """_drive_grounding with page-scoped vision chunks, so they are image-backed (not text-only) like real vision
    chunks; chunk_extra still overrides."""
    extra = {i: {"vision_scope": "page", **((chunk_extra or {}).get(i) or {})} for i in range(len(chunk_texts))}
    return _drive_grounding(monkeypatch, grounder, chunk_texts=chunk_texts, chunk_extra=extra, **kwargs)


def _locator(call):
    return call["system"].split("Locator text:\n", 1)[1].split("\n\nRules:\n", 1)[0]


def _summary(call):
    return call["system"].split("Evidence order:\n", 1)[1].split("\n\nLocator text:\n", 1)[0]


def _image_calls(grounder):
    return [c for c in grounder.calls if c["images"]]


def _text_only_calls(grounder):
    return [c for c in grounder.calls if not c["images"]]


def _stage2(answer_mdl):
    return answer_mdl.prompts[-1].split("Evidence:\n", 1)[1].split("\n\nAnswer contract:", 1)[0].strip()


def _messages(caplog):
    return [r.getMessage() for r in caplog.records]


def _batched_path_completed(caplog):
    messages = _messages(caplog)
    return not any(m.startswith(("Batched grounding failed", "Batched grounding produced no evidence")) for m in messages)


def _stage2_blocks(evidence):
    """{evidence index: [block, ...]} of a Stage-2 evidence string."""
    import re

    blocks = {}
    heads = list(re.finditer(r"\[Evidence (\d+),", evidence))
    for pos, head in enumerate(heads):
        end = heads[pos + 1].start() if pos + 1 < len(heads) else len(evidence)
        blocks.setdefault(int(head.group(1)), []).append(evidence[head.start():end].replace(_SEP.strip(), "").strip())
    return blocks


def _unit_locator(*members):
    """The rendered unit locator (invariant 231, B2b-1) of `(index, stored text, page or None for text-only)` singleton
    members whose unit id is `ck-<index>`, as a fragmented R1 call carries it."""
    from api.db.services.vision_pipeline import render_unit_locator

    return render_unit_locator(
        [(i, text) for i, text, _ in members], unit_of={i: f"ck-{i}" for i, _, _ in members},
        meta={f"ck-{i}": {"pages": [] if page is None else [page]} for i, _, page in members},
        member_page={i: page for i, _, page in members}, text_only={i for i, _, page in members if page is None})


@pytest.mark.p2
def test_rc25_image_batch_locator_is_its_own_chunks_blocks_only(monkeypatch, caplog):
    """RC-25 on FRAG(R1) (invariant 231, B2b-2a): a fragment's locator holds its carried members' stored text only,
    as the rendered unit locator; another chunk's text and the source payload's locator text never reach it."""
    grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions))
    with caplog.at_level(logging.INFO):
        _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                         text_only_texts=["Epub note two."], source_texts=["Source zero locator.", "Source one locator."])

    assert [(c["regions"], _locator(c)) for c in _image_calls(grounder)] == [
        ((0,), _unit_locator((0, "Passage 0.", 1))),
        ((1,), _unit_locator((1, "Passage 1.", 2))),
    ]
    assert _locator(_image_calls(grounder)[0]) == "[Section unit ck-0 | pages 1]\n\n[Region 0 | page 1]\nPassage 0."


@pytest.mark.p2
def test_rc25_a_two_chunk_image_batch_carries_both_chunks_blocks(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions))
    with caplog.at_level(logging.INFO):
        _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1.", "Passage 2."], batched=True,
                         image_limit=2, setting={"vision_grounding_regions_per_batch": 2},
                         source_texts=["Source zero locator.", "Source one locator.", "Source two locator."])

    assert [(c["regions"], _locator(c)) for c in _image_calls(grounder)] == [
        ((0, 1), _unit_locator((0, "Passage 0.", 1), (1, "Passage 1.", 2))),
        ((2,), _unit_locator((2, "Passage 2.", 3))),
    ]


# Superseded on R1 by invariant 231 B2b-2a (RFC §0.1 / G9: a call's text is the stored text, never trimmed; over the
# budget it is fragmented; pins C4-C8 of test_grounding_fragments_inv231.py and test_grounding_route_inv231.py):
# rc25_main_locator_budget_none_is_unbounded, rc25_main_locator_budget_zero_gives_no_main_locator,
# rc25_supporting_text_fallback_never_exceeds_the_main_budget, rc25_a_batch_without_own_blocks_takes_supporting_text_
# over_its_chunks, rc25_supporting_text_fallback_keeps_the_per_chunk_share, rc25_supporting_text_fallback_shares_the_
# budget_over_every_sendable_chunk; rc25_no_text_only_call_when_the_text_only_budget_is_zero (P1/P6); and
# rc25_catalog_without_crops_has_no_main_locator_and_no_text_only_section (O-e, by
# test_catalog_r1_fragments_carry_stored_text_and_keep_fallback). The trimmed build still sizes the turn (G5).


def _spy_sized_locator_tokens(monkeypatch):
    """G5's input: the locator's share of the grounder prompt the image budget is sized with (the sized prompt's
    tokens minus the empty-locator base prompt's)."""
    sized, base = [], []
    real_budget = dialog_service._multimodal_image_budget
    real_locator_budget = dialog_service._multimodal_locator_text_budget

    def spy(*args, **kwargs):
        if "text_prompt_tokens" in kwargs:  # the grounding sizing call, not the preflight's
            sized.append(kwargs["text_prompt_tokens"])
        return real_budget(*args, **kwargs)

    def spy_locator(*args, **kwargs):
        base.append(kwargs["base_prompt_tokens"])
        return real_locator_budget(*args, **kwargs)

    monkeypatch.setattr(dialog_service, "_multimodal_image_budget", spy)
    monkeypatch.setattr(dialog_service, "_multimodal_locator_text_budget", spy_locator)
    return lambda: [s - b for s, b in zip(sized, base)]


@pytest.mark.p2
def test_rc25_tight_main_locator_budget_keeps_todays_trimming(monkeypatch, caplog):
    """The trimmed locator build is unchanged and still sizes the turn (G5: the image budget reads the grounder prompt
    rendered with it); the R1 calls carry their members' whole stored text instead (B2b-2a)."""
    from api.db.services.vision_pipeline import _locator_text_for_grounder
    from common.token_utils import num_tokens_from_string

    built = []
    real_build = dialog_service._multimodal_locator_text_from_source_chunks

    def spy(*args, **kwargs):
        out = real_build(*args, **kwargs)
        if not kwargs.get("cite_by_chunk_index"):  # the trimmed build, not the condensed fallback's
            built.append(out)
        return out

    monkeypatch.setattr(dialog_service, "_multimodal_locator_text_from_source_chunks", spy)
    sized = _spy_sized_locator_tokens(monkeypatch)
    texts = [" ".join(f"chunk{c}word{i}" for i in range(200)) for c in range(2)]
    grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions))
    grounder.max_length = 32768  # a known context, so the turn sizes by the grounder prompt (G5)
    with caplog.at_level(logging.INFO):
        _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                         source_texts=texts, budgets=(60, None, None))

    (joined,) = built
    assert texts[0] not in joined and "chunk1word" in joined  # the build trimmed both chunks' blocks
    (locator_tokens,) = sized()
    assert abs(locator_tokens - num_tokens_from_string(_locator_text_for_grounder(joined))) <= 4
    assert [_locator(c) for c in _image_calls(grounder)] == [
        _unit_locator((0, "Passage 0.", 1)), _unit_locator((1, "Passage 1.", 2))]


@pytest.mark.p2
def test_rc25_tight_shared_budget_trims_the_main_locator_as_today(monkeypatch, caplog):
    """The shared-budget trim of the build is today's and sizes the turn; the R1 calls carry whole stored text."""
    from api.db.services.vision_pipeline import _locator_text_for_grounder
    from common.token_utils import num_tokens_from_string

    built = []
    real_build = dialog_service._multimodal_locator_text_from_source_chunks

    def spy(*args, **kwargs):
        out = real_build(*args, **kwargs)
        if not kwargs.get("cite_by_chunk_index"):  # the trimmed build, not the condensed fallback's
            built.append(out)
        return out

    monkeypatch.setattr(dialog_service, "_multimodal_locator_text_from_source_chunks", spy)
    sized = _spy_sized_locator_tokens(monkeypatch)
    texts = [" ".join(f"chunk{c}word{i}" for i in range(60)) for c in range(2)]
    text_block = "[Region 2 | text-only]\nEpub note two."
    shared = num_tokens_from_string(text_block) + num_tokens_from_string(_SEP) + 30
    grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions))
    grounder.max_length = 32768  # a known context, so the turn sizes by the grounder prompt (G5)
    with caplog.at_level(logging.INFO):
        _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                    text_only_texts=["Epub note two."], source_texts=texts, budgets=(None, None, None),
                    shared_limit=shared)

    (joined,) = built
    today = dialog_service._join_locator_sections_preserving_secondary(joined, text_block, max_tokens=shared)
    today_main = today.split(_SEP + text_block)[0]
    assert "chunk0word" in today_main and "chunk1word" not in today_main  # today: chunk 1 trimmed away
    (locator_tokens,) = sized()
    assert abs(locator_tokens - num_tokens_from_string(_locator_text_for_grounder(today))) <= 4
    assert [_locator(c) for c in _image_calls(grounder)] == [
        _unit_locator((0, "Passage 0.", 1)), _unit_locator((1, "Passage 1.", 2))]


# Invariant 231 (B2b-2b, R8): over the shared budget the single call enters FRAG(R2) and its text is never trimmed
# (G9), pinned by test_r2_locator_overflow_enters_frag_once_gate_off in test_grounding_route_inv231.py.


@pytest.mark.p2
def test_rc25_a_text_only_chunk_an_image_batch_carries_gets_no_text_only_call(monkeypatch, caplog):
    # _drive_grounding's prose vision chunks are text-only by _text_only_chunk_indices and still have image specs
    grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions))
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _drive_grounding(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                                         text_only_texts=["Epub note two."])

    assert [(c["regions"], c["images"]) for c in grounder.calls] == [((0,), 1), ((1,), 1), ((2,), 0)]
    assert {i: len(b) for i, b in _stage2_blocks(_stage2(answer_mdl)).items()} == {0: 1, 1: 1, 2: 1}


@pytest.mark.p2
def test_rc25_an_image_batch_citing_a_text_only_region_is_dropped_and_logged(monkeypatch, caplog):
    def script(regions, attempt):
        if regions == (0,):
            return _region_reply(regions) + "\n[Region 2 | Identifier: NOT_APPLICABLE] Copied epub note."
        return _region_reply(regions)

    grounder = _ScriptedGrounder(script)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                                         text_only_texts=["Epub note two."])

    assert any(m.startswith("Grounder cited region 2 not sent in this batch") for m in _messages(caplog))
    evidence = _stage2(answer_mdl)
    assert "Copied epub note." not in evidence
    assert _stage2_blocks(evidence)[2] == ["[Evidence 2, Text 1 | Identifier: NOT_APPLICABLE] Grounded region 2 text."]


@pytest.mark.p2
def test_rc25_an_explicit_block_reassigned_inside_the_carried_set_lands_at_its_index(monkeypatch, caplog):
    """G21b on FRAG(R1): one call carries both table rows; the EXPLICIT block moves to the row that owns it."""
    owner = "Magnoliae Flos unblocks the nose"
    table = {"doc_type_kwd": "table", "page_num": 5}

    def script(regions, attempt):
        return ("[Region 0 | Page 5 | Identifier: NOT_APPLICABLE] Alpha row text.\n\n"
                f"[Region 0 | Page 5 | Identifier: EXPLICIT:Magnoliae Flos] {owner}")

    grounder = _ScriptedGrounder(script)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _rc25_drive(monkeypatch, grounder, chunk_texts=["Alpha row text.", owner], batched=True,
                                    image_limit=2, setting={"vision_grounding_regions_per_batch": 2},
                                    chunk_extra={0: dict(table), 1: dict(table)})

    assert [c["regions"] for c in grounder.calls] == [(0, 1)]
    blocks = _stage2_blocks(_stage2(answer_mdl))
    assert blocks[0] == ["[Evidence 0, Page 5 | Identifier: NOT_APPLICABLE] Alpha row text."]
    assert blocks[1] == [f"[Evidence 1, Page 5 | Identifier: EXPLICIT:Magnoliae Flos] {owner}"]
    assert _fallback_members(caplog) == []


@pytest.mark.p2
def test_rc25_an_explicit_block_whose_owner_is_outside_the_carried_set_stays_with_the_parser_owner(monkeypatch, caplog):
    """G21b / P16: the owner row is not carried by this call, so the block stays where the parser put it (logged)."""
    owner = "Magnoliae Flos unblocks the nose"
    table = {"doc_type_kwd": "table", "page_num": 5}

    def script(regions, attempt):
        if regions == (0,):
            return ("[Region 0 | Page 5 | Identifier: NOT_APPLICABLE] Alpha row text.\n\n"
                    f"[Region 0 | Page 5 | Identifier: EXPLICIT:Magnoliae Flos] {owner}")
        return f"[Region 1 | Page 5 | Identifier: EXPLICIT:Magnoliae Flos] {owner}"

    grounder = _ScriptedGrounder(script)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _rc25_drive(monkeypatch, grounder, chunk_texts=["Alpha row text.", owner], batched=True,
                                    chunk_extra={0: dict(table), 1: dict(table)})

    blocks = _stage2_blocks(_stage2(answer_mdl))
    assert blocks[0] == ["[Evidence 0, Page 5 | Identifier: NOT_APPLICABLE] Alpha row text.",
                         f"[Evidence 0, Page 5 | Identifier: EXPLICIT:Magnoliae Flos] {owner}"]
    assert blocks[1] == [f"[Evidence 1, Page 5 | Identifier: EXPLICIT:Magnoliae Flos] {owner}"]
    assert any(m.startswith("EXPLICIT evidence owner outside the call's carried members") for m in _messages(caplog))


@pytest.mark.p2
def test_rc25_a_region_whose_only_block_was_reassigned_gets_its_owned_fallback(monkeypatch, caplog):
    """Omission is judged after reassignment: the region keeps its own stored text, the moved block stays moved."""
    owner = "Magnoliae Flos unblocks the nose"
    table = {"doc_type_kwd": "table", "page_num": 5}

    def script(regions, attempt):
        return (f"[Region 0 | Page 5 | Identifier: EXPLICIT:Magnoliae Flos] {owner}\n\n"
                "[Region 1 | Page 5 | Identifier: NOT_APPLICABLE] Beta row text.")

    grounder = _ScriptedGrounder(script)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _rc25_drive(monkeypatch, grounder, chunk_texts=["Alpha row text.", owner], batched=True,
                                    image_limit=2, setting={"vision_grounding_regions_per_batch": 2},
                                    chunk_extra={0: dict(table), 1: dict(table)})

    assert _fallback_members(caplog) == [0]
    blocks = _stage2_blocks(_stage2(answer_mdl))
    assert blocks[0] == ["[Evidence 0, Page 5 | Identifier: NOT_APPLICABLE] Alpha row text."]
    assert blocks[1] == [f"[Evidence 1, Page 5 | Identifier: EXPLICIT:Magnoliae Flos] {owner}",
                         "[Evidence 1, Page 5 | Identifier: NOT_APPLICABLE] Beta row text."]


@pytest.mark.p2
def test_rc25_text_only_chunks_one_call_each_with_one_region_per_batch(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions))
    with caplog.at_level(logging.INFO):
        _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=True,
                         text_only_texts=["Epub note one.", "Epub note two."])

    assert [c["regions"] for c in _text_only_calls(grounder)] == [(1,), (2,)]


@pytest.mark.p2
def test_rc25_text_only_chunks_one_call_for_all_with_regions_per_batch_zero(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions))
    with caplog.at_level(logging.INFO):
        _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                         text_only_texts=["Epub note two.", "Epub note three."],
                         setting={"vision_grounding_regions_per_batch": 0})

    assert [c["regions"] for c in _image_calls(grounder)] == [(0,), (1,)]
    assert [c["regions"] for c in _text_only_calls(grounder)] == [(2, 3)]


@pytest.mark.p2
def test_rc25_text_only_call_shape(monkeypatch, caplog):
    def script(regions, attempt):
        if regions == (1,):
            return _region_reply(regions) + "\n[Region 2 | Identifier: NOT_APPLICABLE] Stolen from the other note."
        return _region_reply(regions)

    grounder = _ScriptedGrounder(script)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=True,
                                         text_only_texts=["Epub note one.", "Epub note two."])

    first = _text_only_calls(grounder)[0]
    assert first["images"] == 0 and "IMG" not in str(first["history"])
    assert first["history"][-1]["content"] == "Extract the relevant evidence from the text-only locator blocks. Do not answer yet."
    assert _summary(first) == "- no image evidence metadata available"
    assert _locator(first) == _unit_locator((1, "Epub note one.", None))
    assert _locator(first) == "[Section unit ck-1]\n\n[Region 1 | text-only]\nEpub note one."
    assert "1. No images are attached to this request." in first["system"]
    assert "2. The `[Region N | text-only]` locator blocks are the evidence itself" in first["system"]
    assert "4. Each `[Region N | text-only]` block is one evidence unit" in first["system"]
    for image_wording in ("Use the provided images as the source of truth.", "trust the image",
                          "The provided images may include", "navigation hint such as"):
        assert image_wording not in first["system"]
    # valid = its own chunk only
    assert any(m.startswith("Grounder cited region 2 not sent in this batch") for m in _messages(caplog))
    assert "Stolen from the other note." not in _stage2(answer_mdl)
    image_call = _image_calls(grounder)[0]
    assert "Use the provided images as the source of truth." in image_call["system"]


@pytest.mark.p2
def test_rc25_no_text_only_call_for_an_empty_text_only_chunk(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions))
    with caplog.at_level(logging.INFO):
        _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=True,
                         text_only_texts=["", "Epub note two."])

    assert [c["regions"] for c in _text_only_calls(grounder)] == [(2,)]


@pytest.mark.p2
def test_rc25_no_text_only_calls_without_image_batches(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions))
    with caplog.at_level(logging.INFO):
        _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=True, load_images=False,
                    text_only_texts=["Epub note one."])

    assert any(m.startswith("Grounding route: batched=True") for m in _messages(caplog))
    assert grounder.calls == []


@pytest.mark.p2
def test_rc25_a_call_omitting_one_of_its_regions_gets_its_owned_fallback(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions[:1]))
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                                         image_limit=2, setting={"vision_grounding_regions_per_batch": 2})

    assert [c["regions"] for c in grounder.calls] == [(0, 1)]
    assert _fallback_members(caplog) == [1]
    assert _stage2_blocks(_stage2(answer_mdl))[1] == ["[Evidence 1, Page 2 | Identifier: NOT_APPLICABLE] Passage 1."]


@pytest.mark.p2
def test_rc25_a_text_only_call_error_is_retried(monkeypatch, caplog):
    def script(regions, attempt):
        if regions == (1,) and attempt == 0:
            return "**ERROR**: SERVER_ERROR - upstream 503"
        return _region_reply(regions)

    grounder = _ScriptedGrounder(script)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=True,
                                         text_only_texts=["Epub note one."])

    assert len(_calls_for(grounder, (1,))) == 2
    assert _fallback_members(caplog) == []
    assert "Grounded region 1 text." in _stage2(answer_mdl)


@pytest.mark.p2
def test_rc25_a_text_only_call_timeout_is_not_retried_and_falls_back(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: _STALL if regions == (1,) else _region_reply(regions))
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=True,
                                         text_only_texts=["Epub note one."],
                                         setting={"vision_grounding_parallel_batches": 2})

    calls = _calls_for(grounder, (1,))
    assert len(calls) == 1 and calls[0]["cancelled"]
    assert _fragment_statuses(caplog)["R1:ck-1#0"] == "timeout"
    assert _fallback_members(caplog) == [1]
    assert _stage2_blocks(_stage2(answer_mdl))[1] == ["[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE] Epub note one."]


@pytest.mark.p2
def test_rc25_a_text_only_call_returning_nothing_falls_back_with_a_gap(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: "" if regions == (1,) else _region_reply(regions))
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=True,
                                         text_only_texts=["Epub note one."])

    assert len(_calls_for(grounder, (1,))) == 1
    assert _fragment_statuses(caplog)["R1:ck-1#0"] == "parse_empty"
    assert _fallback_members(caplog) == [1]
    assert _stage2_blocks(_stage2(answer_mdl))[1] == ["[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE] Epub note one."]


@pytest.mark.p2
def test_rc25_two_regions_in_one_batch_may_cross_attribute(monkeypatch, caplog):
    """Remaining risk (design v2, r1 F2): a multi-region batch shows both regions, and the parser keeps each block
    under the region it cites."""
    def script(regions, attempt):
        return ("[Region 0 | Page 1 | Identifier: NOT_APPLICABLE] Words of passage one.\n"
                "[Region 1 | Page 2 | Identifier: NOT_APPLICABLE] Words of passage zero.")

    grounder = _ScriptedGrounder(script)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                                         image_limit=2, setting={"vision_grounding_regions_per_batch": 2})

    blocks = _stage2_blocks(_stage2(answer_mdl))
    assert blocks[0] == ["[Evidence 0, Page 1 | Identifier: NOT_APPLICABLE] Words of passage one."]
    assert blocks[1] == ["[Evidence 1, Page 2 | Identifier: NOT_APPLICABLE] Words of passage zero."]


@pytest.mark.p2
def test_rc25_persisted_used_excerpts_equal_the_stage2_evidence(monkeypatch, caplog):
    # a batch that emits its regions out of index order, so the merge regroups them
    def script(regions, attempt):
        return "\n".join(f"[Region {r} | Page {r + 1} | Identifier: NOT_APPLICABLE] Grounded region {r} text."
                         for r in reversed(regions))

    grounder = _ScriptedGrounder(script)
    with caplog.at_level(logging.INFO):
        final, answer_mdl = _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."],
                                             batched=True, image_limit=2, text_only_texts=["Epub note two."],
                                             setting={"vision_grounding_regions_per_batch": 2})

    evidence = _stage2(answer_mdl)
    assert evidence.startswith("[Evidence 0, Page 1 |")
    # build_turn_state stores it whitespace-normalised (follow_up._normalize_text)
    assert final["reference"]["turn_state"]["used_excerpts"] == " ".join(evidence.split())


@pytest.mark.p2
def test_rc25_recovery_when_no_image_batch_produced_evidence_discards_text_only_results(monkeypatch, caplog):
    def script(regions, attempt):
        if regions == (2,):
            return "[Region 2 | Identifier: NOT_APPLICABLE] Text-only call text."
        if regions == (0,) and attempt == 1:
            return "[Region 0 | Page 1 | Identifier: NOT_APPLICABLE] Single call text."
        return ""

    grounder = _ScriptedGrounder(script)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _rc25_drive(monkeypatch, grounder, chunk_texts=["", ""], batched=True,
                                         text_only_texts=["Epub note two."])

    assert "Batched grounding produced no evidence; falling back to single-call grounding" in _messages(caplog)
    assert not any(m.startswith("Batched grounding failed") for m in _messages(caplog))
    assert [c["regions"] for c in grounder.calls] == [(0,), (1,), (2,), (0,)]
    evidence = _stage2(answer_mdl)
    assert "Single call text." in evidence and "Text-only call text." not in evidence


@pytest.mark.p2
def test_rc25_recovery_without_images_does_not_persist_text_only_results(monkeypatch, caplog):
    grounder = _ScriptedGrounder(
        lambda regions, attempt: "[Region 2 | Identifier: NOT_APPLICABLE] Text-only call text." if regions == (2,) else "")
    with caplog.at_level(logging.INFO):
        final, _ = _rc25_drive(monkeypatch, grounder, chunk_texts=["", ""], batched=True, load_images=1,
                               text_only_texts=["Epub note two."])

    # the batched images load, the recovery's single call loads none and makes no call
    assert "Batched grounding produced no evidence; falling back to single-call grounding" in _messages(caplog)
    assert [c["regions"] for c in grounder.calls] == [(0,), (1,), (2,)]
    assert "Text-only call text." not in final["reference"]["turn_state"]["used_excerpts"]


# Invariant 231 (B2b-2b): the single call's locator is the rendered unit locator of every unit's stored text (G10b),
# pinned by R4/R5 and X-r2xloc in test_grounding_route_inv231.py; the two trimmed-build locator tests went with it.


@pytest.mark.p2
def test_rc25_end_to_end_a_grounder_copying_every_passage_it_is_shown(monkeypatch, caplog):
    import re

    def script(regions, attempt):
        call = grounder.calls[-1]
        passages = [block.split("\n", 1)[1] for block in _locator(call).split(_SEP) if "\n" in block]
        return "\n".join(f"[Region {regions[0]} | Identifier: NOT_APPLICABLE] {p}" for p in passages)

    grounder = _ScriptedGrounder(script)
    sources = ["Herb alpha on page one.", "Herb beta on page two.", "Herb gamma on page three."]
    notes = ["Epub delta note.", "Epub epsilon note."]
    owned = {0: sources[0], 1: sources[1], 2: sources[2], 3: notes[0], 4: notes[1]}
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1.", "Passage 2."],
                                         batched=True, text_only_texts=notes, source_texts=sources,
                                         setting={"vision_grounding_parallel_batches": 6})

    assert _batched_path_completed(caplog)
    evidence = _stage2(answer_mdl)
    blocks = _stage2_blocks(evidence)
    assert sorted(blocks) == [0, 1, 2, 3, 4]
    for index, index_blocks in blocks.items():
        for block in index_blocks:
            foreign = [text for other, text in owned.items() if other != index and text in block]
            assert not foreign, (index, block)
    for note in notes:
        assert len(re.findall(re.escape(note), evidence)) == 1


# ---------------------------------------------------------------------------
# Answer penalties (w2a/paid/answer_penalty_design.md v2, RC-26): cited answers and grounding are sent without
# presence/frequency penalties, with one INFO line per turn; uncited answers keep the dialog's penalties. Request
# pins run the real async_chat / rag_agent / async_ask with recording models.
# ---------------------------------------------------------------------------

_PENALTIES = {"presence_penalty": 0.5, "frequency_penalty": 0.5}


def _penalty_keys(gen_conf):
    return sorted(k for k in gen_conf if k in _PENALTIES)


def _penalty_lines(caplog):
    return [m for m in _messages(caplog) if "are not applied to answers that cite or to grounding" in m]


def _rc26_drive_text(monkeypatch, *, dialog=None, knowledges=("RAGFlow is a RAG engine.",), question="What is RAGFlow?",
                     stream=True, **chat_kwargs):
    """One async_chat turn on the text path (no images); `dialog` defaults to _make_dialog with 0.5/0.5 penalties."""
    answer_mdl = _RecordingAnswerModel("RAGFlow is a RAG engine.")
    monkeypatch.setattr(dialog_service, "resolve_model_type", lambda _tid, _llm_id: ["chat"])
    monkeypatch.setattr(dialog_service.TenantLLMService, "llm_id2llm_type", lambda _llm_id: "chat")
    monkeypatch.setattr(dialog_service, "resolve_model_config", lambda _tid, _type, _llm_id: _LLM_CONFIG)
    monkeypatch.setattr(dialog_service.TenantLangfuseService, "filter_by_tenant", lambda tenant_id: None)
    monkeypatch.setattr(dialog_service, "get_models",
                        lambda _dialog, **_kwargs: ([_KB], answer_mdl, None, answer_mdl, None, None))
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_field_map", lambda _kb_ids: {})
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [_KB])
    monkeypatch.setattr(dialog_service.settings, "retriever", _StubRetriever(), raising=False)
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    monkeypatch.setattr(dialog_service, "kb_prompt",
                        lambda _kbinfos, _max_tokens, **_kw: (list(knowledges), deepcopy(_KBINFOS["chunks"])))
    if dialog is None:
        dialog = _make_dialog(answer_mdl)
        dialog.llm_setting = {"temperature": 0.1, **_PENALTIES}
    chat_kwargs.setdefault("quote", True)
    _collect(dialog_service.async_chat(dialog, [{"role": "user", "content": question}], stream=stream, **chat_kwargs))
    assert answer_mdl.gen_confs, "the answer model must be called"
    return answer_mdl


@pytest.mark.p2
def test_rc26_helper_removes_both_non_zero_penalties_and_reports_them():
    stripped, removed = dialog_service.strip_answer_penalties({"temperature": 0.1, **_PENALTIES})
    assert stripped == {"temperature": 0.1}
    assert removed == _PENALTIES


@pytest.mark.p2
@pytest.mark.parametrize("alone", ["presence_penalty", "frequency_penalty"])
def test_rc26_helper_reports_only_the_non_zero_penalty(alone):
    other = next(k for k in _PENALTIES if k != alone)
    stripped, removed = dialog_service.strip_answer_penalties({alone: 0.3, other: 0})
    assert stripped == {}
    assert removed == {alone: 0.3}


@pytest.mark.p2
def test_rc26_helper_removes_zero_penalties_without_reporting_them():
    stripped, removed = dialog_service.strip_answer_penalties({"presence_penalty": 0, "frequency_penalty": 0.0})
    assert stripped == {} and removed == {}


@pytest.mark.p2
def test_rc26_helper_leaves_a_conf_without_penalties_unchanged():
    conf = {"temperature": 0.1, "max_tokens": 512}
    assert dialog_service.strip_answer_penalties(conf) == (conf, {})
    assert dialog_service.strip_answer_penalties(None) == ({}, {})


@pytest.mark.p2
def test_rc26_helper_keeps_every_other_key():
    conf = {"temperature": 0.7, "top_p": 0.75, "max_tokens": 512, "max_completion_tokens": 256, "stop": ["\n"],
            **_PENALTIES}
    stripped, _ = dialog_service.strip_answer_penalties(conf)
    assert stripped == {k: v for k, v in conf.items() if k not in _PENALTIES}


@pytest.mark.p2
def test_rc26_helper_never_mutates_its_input():
    conf = {"temperature": 0.1, **_PENALTIES}
    before = deepcopy(conf)
    stripped, _ = dialog_service.strip_answer_penalties(conf)
    assert conf == before and stripped is not conf


@pytest.mark.p2
def test_rc26_helper_is_idempotent():
    once, _ = dialog_service.strip_answer_penalties({"temperature": 0.1, **_PENALTIES})
    twice, removed = dialog_service.strip_answer_penalties(once)
    assert twice == once and removed == {}


@pytest.mark.p2
def test_rc26_grounded_stage2_single_window_sends_no_penalties_and_logs_once(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions))
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=False,
                                    setting=dict(_PENALTIES))

    assert "Grounded region 0 text." in _stage2(answer_mdl)
    assert len(answer_mdl.gen_confs) == 1 and _penalty_keys(answer_mdl.gen_confs[0]) == []
    assert _penalty_lines(caplog) == [
        "Removed presence_penalty=0.5, frequency_penalty=0.5: presence/frequency penalties are not applied to answers "
        "that cite or to grounding: they suppress repeated citation markers and distort verbatim extraction"
    ]


@pytest.mark.p2
def test_rc26_grounded_stage2_multi_window_sends_no_penalties_in_any_window_and_logs_once(monkeypatch, caplog):
    monkeypatch.setattr(dialog_service, "partition_evidence_windows",
                        lambda units, _limit, _cost, **_kw: ([[unit] for unit in units], []))
    grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions))
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                                    setting={"vision_grounding_parallel_batches": 2, **_PENALTIES})

    assert any(m.startswith("Stage-2 answer split into 2 windows") for m in _messages(caplog))
    assert len(answer_mdl.gen_confs) == 2
    assert [_penalty_keys(conf) for conf in answer_mdl.gen_confs] == [[], []]
    assert len(_penalty_lines(caplog)) == 1


@pytest.mark.p2
def test_rc26_cited_text_answer_sends_no_penalties_and_logs(monkeypatch, caplog):
    with caplog.at_level(logging.INFO):
        answer_mdl = _rc26_drive_text(monkeypatch)

    assert [_penalty_keys(conf) for conf in answer_mdl.gen_confs] == [[]]
    assert answer_mdl.gen_confs[0]["temperature"] == 0.1
    assert len(_penalty_lines(caplog)) == 1


def _assert_penalties_kept(answer_mdl, caplog):
    assert [{k: conf.get(k) for k in _PENALTIES} for conf in answer_mdl.gen_confs] == [_PENALTIES]
    assert _penalty_lines(caplog) == []


@pytest.mark.p2
def test_rc26_text_answer_with_dialog_quote_off_keeps_penalties(monkeypatch, caplog):
    dialog = _make_dialog(None)
    dialog.llm_setting = {"temperature": 0.1, **_PENALTIES}
    dialog.prompt_config["quote"] = False
    with caplog.at_level(logging.INFO):
        answer_mdl = _rc26_drive_text(monkeypatch, dialog=dialog)
    _assert_penalties_kept(answer_mdl, caplog)


@pytest.mark.p2
def test_rc26_text_answer_with_request_quote_off_keeps_penalties(monkeypatch, caplog):
    with caplog.at_level(logging.INFO):
        answer_mdl = _rc26_drive_text(monkeypatch, quote=False)
    _assert_penalties_kept(answer_mdl, caplog)


@pytest.mark.p2
def test_rc26_text_answer_without_knowledge_keeps_penalties(monkeypatch, caplog):
    with caplog.at_level(logging.INFO):
        answer_mdl = _rc26_drive_text(monkeypatch, knowledges=())
    _assert_penalties_kept(answer_mdl, caplog)


@pytest.mark.p2
def test_rc26_passage_extraction_text_answer_keeps_penalties(monkeypatch, caplog):
    assert dialog_service._is_passage_extraction_query("Give me the full text of the RAGFlow passage.")
    with caplog.at_level(logging.INFO):
        answer_mdl = _rc26_drive_text(monkeypatch, question="Give me the full text of the RAGFlow passage.")
    _assert_penalties_kept(answer_mdl, caplog)


@pytest.mark.p2
def test_rc26_condensed_fallback_with_citations_sends_no_penalties(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: _STALL)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _r3_condensed_turn(monkeypatch, grounder, knowledges=["Passage 0."], setting=dict(_PENALTIES))

    assert _no_evidence_route(caplog) == ["condensed retrieved-text answer"]
    assert "ID: 0\nPassage 0." in answer_mdl.prompts[-1]
    assert dialog_service.citation_prompt() in answer_mdl.prompts[-1]
    assert [_penalty_keys(conf) for conf in answer_mdl.gen_confs] == [[]]
    assert len(_penalty_lines(caplog)) == 1


@pytest.mark.p2
def test_rc26_text_fallback_without_citations_keeps_penalties(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: _STALL)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _r3_condensed_turn(monkeypatch, grounder, setting=dict(_PENALTIES))

    assert len(grounder.calls) == 1 and grounder.calls[0]["cancelled"]
    assert _no_evidence_route(caplog) == ["condensed retrieved-text answer"]
    assert dialog_service.citation_prompt() not in answer_mdl.prompts[-1]
    assert [{k: conf.get(k) for k in _PENALTIES} for conf in answer_mdl.gen_confs] == [_PENALTIES]
    # the stalled grounding request itself was stripped, so the turn logs once
    assert _penalty_keys(grounder.calls[0]["gen_conf"]) == [] and len(_penalty_lines(caplog)) == 1


@pytest.mark.p2
@pytest.mark.parametrize("batched", [False, True], ids=["single-call", "batched"])
@pytest.mark.parametrize("transport", ["chat-messages", "images-kwarg"])
def test_rc26_grounding_sends_no_penalties_on_either_transport(monkeypatch, caplog, transport, batched):
    if transport == "chat-messages":
        grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions))
        llm_types = ("chat",)
    else:
        grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions), factory="Gemini")
        llm_types = ("image2text",)
    with caplog.at_level(logging.INFO):
        _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=batched,
                    llm_types=llm_types, setting=dict(_PENALTIES))

    assert _batched_path_completed(caplog)
    assert len(grounder.calls) == (2 if batched else 1)
    assert {c["transport"] for c in grounder.calls} == {transport}
    assert [_penalty_keys(c["gen_conf"]) for c in grounder.calls] == [[]] * len(grounder.calls)
    assert grounder.calls[0]["gen_conf"]["temperature"] == 0.0


@pytest.mark.p2
def test_rc26_claim_anchor_mode_stage2_still_sends_no_penalties(monkeypatch, caplog):
    grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions))
    with caplog.at_level(logging.INFO):
        _, answer_mdl = _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=False,
                                    setting={"structured_citation_attribution": True, **_PENALTIES})

    assert "Grounded region 0 text." in _stage2(answer_mdl)
    assert answer_mdl.gen_confs and [_penalty_keys(c) for c in answer_mdl.gen_confs] == [[]] * len(answer_mdl.gen_confs)


@pytest.mark.p2
@pytest.mark.parametrize(
    "raw,expected",
    [(True, True), ("true", True), (False, False), ("false", False), ("0", False), ("off", False), (None, False)],
)
def test_rc241_stage2_claim_anchor_mode_follows_the_coerced_setting(monkeypatch, raw, expected):
    """Invariant 256 (RC-241): async_chat reads structured_citation_attribution through the toggle state, so a stored
    string "false" keeps the Stage-2 prompt out of claim-anchor mode. `_drive_grounding` presets the key to False, so
    the None cell is a stored null (default), not an absent key; the loader pins cover the absent key."""
    setting = {"structured_citation_attribution": raw}
    grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions))
    _, answer_mdl = _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=False, setting=setting)

    assert f"claim_anchor_mode={expected}" in answer_mdl.prompts[-1]
    assert f"claim_anchor_mode={not expected}" not in answer_mdl.prompts[-1]


def _load_generation_params():
    import importlib.util
    from pathlib import Path

    path = Path(dialog_service.__file__).resolve().parents[2] / "apps" / "restful_apis" / "_generation_params.py"
    spec = importlib.util.spec_from_file_location("rc26_generation_params", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.p2
def test_rc26_request_override_penalties_are_stripped_at_the_cited_request(monkeypatch, caplog):
    params = _load_generation_params()
    dialog = _make_dialog(None)
    request = {"question": "What is RAGFlow?", "presence_penalty": 0.4, "frequency_penalty": 0.6,
               "presencePenaltyEnabled": True}
    # session_completion: pop the request's generation fields, merge them into the dialog before async_chat.
    params.merge_generation_config(dialog, params.pop_generation_config(request))
    assert dialog.llm_setting == {"temperature": 0.1, "presence_penalty": 0.4, "frequency_penalty": 0.6}
    with caplog.at_level(logging.INFO):
        answer_mdl = _rc26_drive_text(monkeypatch, dialog=dialog)

    assert [_penalty_keys(conf) for conf in answer_mdl.gen_confs] == [[]]
    assert [line.split(":", 1)[0] for line in _penalty_lines(caplog)] == [
        "Removed presence_penalty=0.4, frequency_penalty=0.6"]


@pytest.mark.p2
def test_rc26_two_turns_each_log_once(monkeypatch, caplog):
    with caplog.at_level(logging.INFO):
        first = _rc26_drive_text(monkeypatch)
        second = _rc26_drive_text(monkeypatch)

    assert [_penalty_keys(conf) for conf in first.gen_confs + second.gen_confs] == [[], []]
    assert len(_penalty_lines(caplog)) == 2


@pytest.mark.p2
def test_rc26_solo_chat_keeps_penalties(monkeypatch, caplog):
    answer_mdl = _RecordingAnswerModel("Hello.")
    monkeypatch.setattr(dialog_service, "resolve_model_type", lambda _tid, _llm_id: ["chat"])
    monkeypatch.setattr(dialog_service, "resolve_model_config", lambda _tid, _type, _llm_id: _LLM_CONFIG)
    monkeypatch.setattr(dialog_service, "LLMBundle", lambda *_a, **_kw: answer_mdl)
    dialog = _make_dialog(None)
    dialog.kb_ids = []
    dialog.llm_setting = {"temperature": 0.1, **_PENALTIES}
    with caplog.at_level(logging.INFO):
        _collect(dialog_service.async_chat(dialog, [{"role": "user", "content": "Hello?"}], stream=True))
    assert answer_mdl.gen_confs, "the solo chat model must be called"
    _assert_penalties_kept(answer_mdl, caplog)


@pytest.mark.p2
def test_rc26_async_ask_keeps_penalties(monkeypatch, caplog):
    with caplog.at_level(logging.INFO):
        chat_mdl = _drive_async_ask_with_config(monkeypatch, search_config={"llm_setting": {
            "temperature": 0.2, "temperature_enabled": True,
            "presence_penalty": 0.3, "presence_penalty_enabled": True,
            "frequency_penalty": 0.25, "frequency_penalty_enabled": True,
        }})
    assert chat_mdl.gen_conf is not None
    assert {k: chat_mdl.gen_conf.get(k) for k in _PENALTIES} == {"presence_penalty": 0.3, "frequency_penalty": 0.25}
    assert _penalty_lines(caplog) == []


@pytest.mark.p2
def test_rc26_faithfulness_verify_repair_and_revise_send_no_penalties():
    from api.db.services import answer_faithfulness as af

    class _Recorder:
        def __init__(self, reply):
            self.reply = reply
            self.gen_confs = []

        async def async_chat(self, system_prompt, history, gen_conf, **_kwargs):
            self.gen_confs.append(dict(gen_conf))
            return self.reply

    verdict = af.FaithfulnessVerdict(False, "unsupported", unfaithful_spans=("claim X",))
    verifier, repairer, reviser = _Recorder("OK"), _Recorder("Repaired."), _Recorder("Revised.")

    async def _run():
        await af.verify_answer_faithfulness(answer_mdl=verifier, question="Q?", evidence="Evidence text.",
                                            answer="A long enough answer about the evidence text [ID:0]. " * 4,
                                            llm_setting={"answer_faithfulness_check": True, **_PENALTIES})
        await af.repair_unfaithful_answer(answer_mdl=repairer, original_answer="Answer.", verdict=verdict)
        await af.revise_unfaithful_answer(answer="Answer.", evidence="Evidence.", verdict=verdict, chat_mdl=reviser,
                                          max_tokens=256)

    asyncio.run(_run())
    confs = verifier.gen_confs + repairer.gen_confs + reviser.gen_confs
    assert len(confs) == 3
    assert [_penalty_keys(conf) for conf in confs] == [[], [], []]


@pytest.mark.p2
def test_rc139_budget_render_takes_the_delivery_question_under_cross_languages(monkeypatch):
<<<<<<< lab
    """RC-139 (lab, P-XLANG U2): with cross_languages on, the evidence-budget render of the grounded answer template
    (empty evidence) gets the question the delivery render gets, the question as asked, not the translation.
||||||| base
=======
    """RC-139: with cross_languages on, the evidence-budget render of the grounded answer template (empty evidence)
    gets the question the delivery render gets, the question as asked, not the translation.
>>>>>>> fork
    Control: the translation reached the grounding prompt. Mutation: the budget render's `question=question_text`
    → it gets the translation → fails."""
    asked = "What do the images say?"
    translated = "Was sagen die Bilder?"
    translations = []

    async def fake_cross_languages(_tenant_id, _llm_id, query, languages):
        translations.append((query, list(languages)))
        return translated

    real_make_dialog = _make_dialog

    def make_dialog(chat_mdl_stub):
        dialog = real_make_dialog(chat_mdl_stub)
        dialog.prompt_config["cross_languages"] = ["German"]
        return dialog

    renders = []
    real_env = dialog_service.PROMPT_JINJA_ENV

    class _SpyEnv:
        def from_string(self, source):
            template = real_env.from_string(source)
            if source is not dialog_service.VISION_GROUNDED_ANSWER_PROMPT:
                return template

            class _Recording:
                def render(self, **kwargs):
                    renders.append((kwargs.get("grounded_evidence"), kwargs.get("question", "MISSING")))
                    return template.render(**kwargs)

            return _Recording()

        def __getattr__(self, name):
            return getattr(real_env, name)

    monkeypatch.setitem(globals(), "_make_dialog", make_dialog)
    monkeypatch.setattr(dialog_service, "cross_languages", fake_cross_languages)
    monkeypatch.setattr(dialog_service, "PROMPT_JINJA_ENV", _SpyEnv())
    grounder = _ScriptedGrounder(lambda regions, attempt: _region_reply(regions))
    _rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True)

    assert translations == [(asked, ["German"])]
    assert any(translated in call["system"] for call in grounder.calls)
    budget = [question for evidence, question in renders if evidence == ""]
    delivery = [question for evidence, question in renders if evidence]
    assert budget and delivery, renders
    assert set(budget) == set(delivery) == {asked}
