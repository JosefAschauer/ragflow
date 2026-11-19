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
"""Invariant 203 (RC-30, 2026-10-25): a non-stream async_chat turn yields no `final: False` event.

Every non-stream consumer (openai_api, chat_api via rag_agent, conversation_service completion and iframe,
channels/bootstrap) keeps the first event and stops. Four early exits used to yield a placeholder without
references before their final event even when `stream` was false: the empty-response reply, the two context-overflow
notices, and the deep-research progress markers. A stream turn keeps those events.

The harnesses live in the sibling modules (same directory, prepend import mode)."""

from copy import deepcopy

import pytest

import test_dialog_service_final_answer as fa
from api.db.services import dialog_service

pytestmark = pytest.mark.p1


@pytest.fixture(autouse=True)
def _isolate_turn_database_reads(monkeypatch):
    """RC-166: the turn's database reads, stubbed with what the database returns for the fake ids."""
    fa.isolate_turn_database_reads(monkeypatch)
    # An unknown dataset has no configured symbol domain and no domain metadata: contract OFF (None).
    monkeypatch.setattr(dialog_service, "_detect_symbol_domains", lambda _kb_ids: None)


_EMPTY = "Nothing relevant was found."


def _turn(monkeypatch, *, stream, knowledges=("RAGFlow is a RAG engine.",), entry="async_chat", **prompt_config):
    chat_mdl = fa._RecordingAnswerModel("RAGFlow parses documents.")
    monkeypatch.setattr(dialog_service, "resolve_model_type", lambda _tid, _llm_id: ["chat"])
    monkeypatch.setattr(dialog_service.TenantLLMService, "llm_id2llm_type", lambda _llm_id: "chat")
    monkeypatch.setattr(dialog_service, "resolve_model_config", lambda _tid, _type, _llm_id: fa._LLM_CONFIG)
    monkeypatch.setattr(dialog_service.TenantLangfuseService, "filter_by_tenant", lambda tenant_id: None)
    monkeypatch.setattr(dialog_service, "get_models", lambda _dialog, **_kw: ([fa._KB], chat_mdl, None, chat_mdl, None, None))
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_field_map", lambda _kb_ids: {})
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [fa._KB])
    monkeypatch.setattr(dialog_service.DocMetadataService, "get_flatted_meta_by_kbs", lambda _ids: {})
    monkeypatch.setattr(dialog_service.settings, "retriever", fa._StubRetriever(), raising=False)
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    chunks = deepcopy(fa._KBINFOS["chunks"]) if knowledges else []
    monkeypatch.setattr(dialog_service, "kb_prompt", lambda _kbinfos, _max_tokens, **_kw: (list(knowledges), deepcopy(chunks)))
    dialog = fa._make_dialog(chat_mdl)
    dialog.prompt_config = {**dialog.prompt_config, **prompt_config}
    return fa._collect(getattr(dialog_service, entry)(dialog, [{"role": "user", "content": "What is RAGFlow?"}],
                                                      stream=stream, quote=True))


def _one_final(events, answer):
    """One event, final. A missing `final` means final to every consumer (conversation_service.structure_answer)."""
    assert [e.get("final", True) for e in events] == [True], [(e.get("final"), e.get("answer")) for e in events]
    assert answer in events[0]["answer"]
    return events[0]


# ---- empty-response reply ----

def test_nonstream_empty_response_is_one_final_event_with_references(monkeypatch):
    events = _turn(monkeypatch, stream=False, knowledges=(), empty_response=_EMPTY)
    final = _one_final(events, _EMPTY)
    assert "chunks" in final["reference"] and "doc_aggs" in final["reference"]


def test_nonstream_rag_agent_empty_response_is_one_final_event_with_references(monkeypatch):
    """The route RC-30 was observed on: chat_api completions -> rag_agent(stream=False) -> async_chat."""
    events = _turn(monkeypatch, stream=False, knowledges=(), entry="rag_agent", empty_response=_EMPTY)
    final = _one_final(events, _EMPTY)
    assert "chunks" in final["reference"] and "doc_aggs" in final["reference"]


def test_stream_empty_response_keeps_placeholder_then_final(monkeypatch):
    events = _turn(monkeypatch, stream=True, knowledges=(), empty_response=_EMPTY)
    assert [e.get("final") for e in events] == [False, True]
    assert events[0]["reference"] == {} and "chunks" in events[1]["reference"]


# ---- irreducible-prompt overflow ----

def _overflowing(monkeypatch):
    monkeypatch.setattr(dialog_service, "derive_prompt_budget", lambda *_a, **_kw: 1)


def test_nonstream_prompt_overflow_is_one_final_event(monkeypatch):
    _overflowing(monkeypatch)
    final = _one_final(_turn(monkeypatch, stream=False), "larger window")
    assert "chunks" in final["reference"]


def test_stream_prompt_overflow_keeps_placeholder_then_final(monkeypatch):
    _overflowing(monkeypatch)
    events = _turn(monkeypatch, stream=True)
    assert [e.get("final") for e in events] == [False, True]
    assert "larger window" in events[0]["answer"]


# ---- grounded top-K overflow ----

def _grounded_overflow_events(monkeypatch, *, stream):
    forced = stream
    events = []
    real_collect = fa._collect
    real_chat = dialog_service.async_chat

    def capture(gen):
        events.extend(real_collect(gen))
        return events

    monkeypatch.setattr(fa, "_collect", capture)
    # The grounding harness always streams; force the requested mode.
    monkeypatch.setattr(dialog_service, "async_chat",
                        lambda dialog, messages, stream=True, **kw: real_chat(dialog, messages, forced, **kw))
    monkeypatch.setattr(dialog_service, "partition_evidence_windows", lambda units, _limit, _cost, **_kw: ([], list(units)))
    grounder = fa._ScriptedGrounder(lambda regions, attempt: fa._region_reply(regions))
    fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=True)
    return events


def test_nonstream_grounded_overflow_is_one_final_event(monkeypatch):
    final = _one_final(_grounded_overflow_events(monkeypatch, stream=False), "Top-K unit")
    assert "chunks" in final["reference"]


def test_stream_grounded_overflow_keeps_placeholder_then_final(monkeypatch):
    events = _grounded_overflow_events(monkeypatch, stream=True)
    assert [e.get("final") for e in events] == [False, True]
    assert "Top-K unit" in events[0]["answer"]


# ---- deep-research progress markers ----

class _ScriptedResearcher:
    """Sends the markers as the real researcher does (tree_structured_query_decomposition_retrieval.research)."""

    def __init__(self, *_args, **_kwargs):
        pass

    async def research(self, _kbinfos, _question, _query, callback):
        await callback("<START_DEEP_RESEARCH>")
        await callback("Searching the knowledge base.")
        await callback("<END_DEEP_RESEARCH>")


def test_nonstream_deep_research_yields_only_the_final_answer(monkeypatch):
    monkeypatch.setattr(dialog_service, "DeepResearcher", _ScriptedResearcher)
    _one_final(_turn(monkeypatch, stream=False, reasoning=True), "RAGFlow parses documents.")


def test_stream_deep_research_keeps_progress_markers(monkeypatch):
    monkeypatch.setattr(dialog_service, "DeepResearcher", _ScriptedResearcher)
    events = _turn(monkeypatch, stream=True, reasoning=True)
    answers = [e["answer"] for e in events if e.get("final") is False]
    assert answers[0] == "<retrieving>" and "</retrieving>" in answers
    assert "Searching the knowledge base.<br/>" in answers[:answers.index("</retrieving>")]
    assert events[-1].get("final") is True
