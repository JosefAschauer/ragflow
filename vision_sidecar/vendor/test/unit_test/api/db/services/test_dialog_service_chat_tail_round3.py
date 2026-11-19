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
"""Round 3 (2026-10-23), invariants 194 and 196, the async_chat tail and the rag_agent non-stream answer:

- C5: the streaming answer model is called once per turn (the unconsumed upstream iterator is gone).
- C6 / R1: a suppressed stream and the grounded-direct answer end as one `final: False` delta carrying the
  decorated answer (reasoning between think markers), then the `final: True` event, the shape every consumer handles.
- C4 (rag_agent, non-stream): the user's answer is the tool loop's answer (the `rag` call that ended the loop), never
  a failed call's partial deltas.
- C8: the locator budget counts source-routed chunks as image-eligible, as `sendable_chunk_count` does.

The harnesses live in the sibling modules (same directory, prepend import mode)."""

import asyncio
from copy import deepcopy

import pytest

import test_dialog_service_final_answer as fa
import test_dialog_service_rag_agent_messages as ra
from api.db.services import dialog_service

pytestmark = pytest.mark.p1


@pytest.fixture(autouse=True)
def _isolate_turn_database_reads(monkeypatch):
    """RC-166: the turn's database reads, stubbed with what the database returns for the fake ids."""
    fa.isolate_turn_database_reads(monkeypatch)
    # An unknown dataset has no configured symbol domain and no domain metadata: contract OFF (None).
    monkeypatch.setattr(dialog_service, "_detect_symbol_domains", lambda _kb_ids: None)



class _CallCountingChatModel(fa._RecordingAnswerModel):
    """Records a streaming request when it is CREATED, not when it is iterated: an unconsumed iterator counts."""

    def __init__(self, answer="Grounded answer."):
        super().__init__(answer)
        self.stream_calls = []

    def async_chat_streamly_delta(self, system_prompt, messages, gen_conf, **_kwargs):
        self.stream_calls.append(dict(gen_conf))
        self.prompts.append(system_prompt)
        self.gen_confs.append(dict(gen_conf))

        async def _gen():
            yield self.answer

        return _gen()


def _text_turn(monkeypatch, chat_mdl, *, stream):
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
    monkeypatch.setattr(dialog_service, "kb_prompt",
                        lambda _kbinfos, _max_tokens, **_kw: (["RAGFlow is a RAG engine."], deepcopy(fa._KBINFOS["chunks"])))
    dialog = fa._make_dialog(chat_mdl)
    return fa._collect(dialog_service.async_chat(dialog, [{"role": "user", "content": "What is RAGFlow?"}],
                                                 stream=stream, quote=True))


def _grounded_events(monkeypatch, grounder, **kwargs):
    """Every event of one grounded async_chat turn (the harness returns only the final one)."""
    events = []
    real_collect = fa._collect

    def capture(gen):
        events.extend(real_collect(gen))
        return events

    monkeypatch.setattr(fa, "_collect", capture)
    monkeypatch.setattr(fa, "_RecordingAnswerModel", _CallCountingChatModel)
    try:
        _, answer_mdl = fa._rc25_drive(monkeypatch, grounder, **kwargs)
    except IndexError:  # before the fix a suppressed stream yields no final event at all
        answer_mdl = None
    return events, answer_mdl


def _two_windows(monkeypatch):
    monkeypatch.setattr(dialog_service, "partition_evidence_windows",
                        lambda units, _limit, _cost, **_kw: ([[unit] for unit in units], []))


def _delta_then_final(events, text):
    """The tail of a turn: one unflagged delta carrying `text`, then the final event with the same answer."""
    tail = [e for e in events if e.get("answer")]
    assert [e.get("final") for e in tail[-2:]] == [False, True], [(e.get("final"), e.get("answer")) for e in events]
    delta, final = tail[-2:]
    assert text in delta["answer"] and text in final["answer"]
    assert delta["reference"] == {} and "chunks" in final["reference"]
    return delta, final


# ---- C5 ----

def test_c5_streaming_turn_creates_one_stream_request(monkeypatch):
    chat_mdl = _CallCountingChatModel("RAGFlow parses documents.")
    events = _text_turn(monkeypatch, chat_mdl, stream=True)
    assert [e.get("final") for e in events][-1] is True
    assert len(chat_mdl.stream_calls) == 1


def test_c5_suppressed_stream_creates_no_stream_request(monkeypatch):
    _two_windows(monkeypatch)
    grounder = fa._ScriptedGrounder(lambda regions, attempt: fa._region_reply(regions))
    _, answer_mdl = _grounded_events(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                                     setting={"vision_grounding_parallel_batches": 2})
    assert answer_mdl is not None
    assert answer_mdl.stream_calls == [] and len(answer_mdl.gen_confs) == 2  # two non-stream window answers


# ---- C6 / R1 ----

def test_c6_suppressed_stream_ends_as_delta_then_final(monkeypatch):
    _two_windows(monkeypatch)
    grounder = fa._ScriptedGrounder(lambda regions, attempt: fa._region_reply(regions))
    events, _ = _grounded_events(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                                 setting={"vision_grounding_parallel_batches": 2})
    delta, final = _delta_then_final(events, "Grounded answer.")
    assert delta["answer"] == final["answer"]  # the delta carries the decorated answer, as the final does
    assert final["audio_binary"] is None


class _ThinkingAnswerModel(_CallCountingChatModel):
    def __init__(self, _answer=None):
        super().__init__("<think>weighing the passages</think>Grounded answer.")


def test_c6_suppressed_stream_sends_reasoning_between_think_markers(monkeypatch):
    """Review r1 #4: the finished-answer delta follows the streaming convention, so an OpenAI-compatible client
    receives the reasoning as reasoning_content and the answer content without the think block."""
    _two_windows(monkeypatch)
    grounder = fa._ScriptedGrounder(lambda regions, attempt: fa._region_reply(regions))
    events = []
    real_collect = fa._collect
    monkeypatch.setattr(fa, "_collect", lambda gen: events.extend(real_collect(gen)) or events)
    monkeypatch.setattr(fa, "_RecordingAnswerModel", _ThinkingAnswerModel)
    fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                   setting={"vision_grounding_parallel_batches": 2})
    tail = events[[i for i, e in enumerate(events) if e.get("start_to_think")][-1]:]
    assert tail[0]["start_to_think"] is True
    think_text = "".join(e["answer"] for e in tail[1:] if not e.get("end_to_think") and not e.get("final")
                         and tail.index(e) < next(i for i, x in enumerate(tail) if x.get("end_to_think")))
    assert "weighing the passages" in think_text and "<think>" not in think_text
    visible = [e for e in tail if not e.get("final") and e.get("answer") and "Grounded answer." in e["answer"]]
    assert len(visible) == 1 and "<think>" not in visible[0]["answer"] and "</think>" not in visible[0]["answer"]
    assert tail[-1]["final"] is True


def test_c6_non_stream_turn_keeps_one_event(monkeypatch):
    chat_mdl = _CallCountingChatModel("RAGFlow parses documents.")
    events = _text_turn(monkeypatch, chat_mdl, stream=False)
    assert len(events) == 1 and "final" not in events[0] and "RAGFlow parses documents." in events[0]["answer"]


def test_c6_unsuppressed_stream_is_unchanged(monkeypatch):
    chat_mdl = _CallCountingChatModel("RAGFlow parses documents.")
    events = _text_turn(monkeypatch, chat_mdl, stream=True)
    flags = [e.get("final") for e in events if e.get("answer")]
    assert flags == [False, True]


def test_r1_grounded_direct_answer_streams_its_content(monkeypatch):
    from api.db.services.vision_pipeline import _multimodal_insufficient_visible_evidence

    grounder = fa._ScriptedGrounder(lambda regions, attempt: fa._STALL)
    events, _ = _grounded_events(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=False, mode="extraction")
    delta, final = _delta_then_final(events, _multimodal_insufficient_visible_evidence("extraction"))
    assert final["final"] is True


def test_r1_grounded_direct_answer_non_stream_is_one_final_event(monkeypatch):
    from api.db.services.vision_pipeline import _multimodal_insufficient_visible_evidence

    grounder = fa._ScriptedGrounder(lambda regions, attempt: fa._STALL)
    events = []
    real_collect = fa._collect
    monkeypatch.setattr(fa, "_collect", lambda gen: events.extend(real_collect(gen)) or events)
    real_async_chat = dialog_service.async_chat
    monkeypatch.setattr(dialog_service, "async_chat",
                        lambda dialog, messages, stream=True, **kw: real_async_chat(dialog, messages, stream=False, **kw))
    fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=False, mode="extraction")
    answers = [e for e in events if e.get("answer")]
    assert len(answers) == 1 and answers[0]["final"] is True
    assert _multimodal_insufficient_visible_evidence("extraction") in answers[0]["answer"]


# ---- C4: rag_agent non-stream answer ----

class _SinkingRAGTools(ra._StubRAGTools):
    instances = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.answer_sink = None
        _SinkingRAGTools.instances.append(self)


class _TerminalToolChatModel(ra._RecordingChatModel):
    """The outer tool loop: a first `rag` call streams part of an answer to any installed sink and then fails;
    the loop takes another round and returns `loop_answer` (the terminal answer or the model's own)."""

    def __init__(self, partial_inner_answer, loop_answer):
        super().__init__()
        self.partial_inner_answer = partial_inner_answer
        self.loop_answer = loop_answer

    async def async_chat(self, system_prompt, messages, gen_conf, **_kwargs):
        self.sent_messages = messages
        self.gen_conf = dict(gen_conf)
        sink = _SinkingRAGTools.instances[-1].answer_sink
        if sink is not None:
            for piece in self.partial_inner_answer:
                sink(piece, False)
        return self.loop_answer


def _drive_non_stream(monkeypatch, chat_mdl):
    monkeypatch.setattr(dialog_service, "get_models", lambda _dialog, **_kw: ([ra._KB], None, None, chat_mdl, None, None))
    monkeypatch.setattr(dialog_service, "RAGTools", _SinkingRAGTools)
    monkeypatch.setattr(dialog_service, "tts", lambda _mdl, _text: None)

    async def _run():
        return [ev async for ev in dialog_service.rag_agent(ra._DIALOG, [{"role": "user", "content": "q"}], False, reasoning="2")]

    return asyncio.run(_run())


def test_c4_non_stream_rag_agent_answers_with_the_loop_answer_not_a_failed_calls_partial(monkeypatch):
    # Review r1 #1: a `rag` call that streamed part of an answer and then failed must not become the answer.
    chat_mdl = _TerminalToolChatModel(["Half an ans"], "The answer of the call that ended the loop.")
    events = _drive_non_stream(monkeypatch, chat_mdl)
    assert len(events) == 1 and events[0]["answer"] == "The answer of the call that ended the loop."


def test_c4_non_stream_rag_agent_keeps_a_direct_model_answer(monkeypatch):
    chat_mdl = _TerminalToolChatModel([], "Direct answer without research.")
    events = _drive_non_stream(monkeypatch, chat_mdl)
    assert events[0]["answer"] == "Direct answer without research."


# ---- C8 ----

def _budget_counts(monkeypatch):
    counts = []
    real_budget = dialog_service._multimodal_locator_text_budget

    def record(*args, **kwargs):
        counts.append(kwargs.get("image_eligible_chunk_count"))
        return real_budget(*args, **kwargs)

    monkeypatch.setattr(dialog_service, "_multimodal_locator_text_budget", record)
    return counts


_ARTIFACT = {"doc_type_kwd": "table", "image_id": None, "img_id": None, "vision_scope": None}


def test_c8_source_routed_artifact_counts_as_image_eligible_with_crops(monkeypatch):
    counts = _budget_counts(monkeypatch)
    grounder = fa._ScriptedGrounder(lambda regions, attempt: fa._region_reply(regions))
    fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], source_texts=[None, ""],
                   chunk_extra={1: dict(_ARTIFACT)}, crops=True, batched=True, image_limit=2)
    assert counts == [2]  # chunk 0 has its own image, chunk 1 is routed through its source payload's image


def test_c8_without_crops_a_source_routed_artifact_stays_text_only(monkeypatch):
    counts = _budget_counts(monkeypatch)
    grounder = fa._ScriptedGrounder(lambda regions, attempt: fa._region_reply(regions))
    fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], source_texts=[None, ""],
                   chunk_extra={1: dict(_ARTIFACT)}, crops=False, batched=True, image_limit=2)
    assert counts == [1]
