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
"""RC-230 (design `docs/develop/audits/prodbug_round4_20261025/design_RC230.md`, invariant 253): a turn whose answer
the opt-in faithfulness revision can replace sends only the finished answer, so no stream client keeps the unrevised
text (U2); the flag is coerced once in `VisionToggleState` (U1); a revised turn speaks the revised text (U3).

Drives the real `async_chat` with the stubs of `test_dialog_service_final_answer.py`; the verifier, the reviser and
TTS are scripted. Every fixture sets the faithfulness check explicitly (it defaults to on). Each pin names the
mutation that fails it. A5 runs the real producer's events through the OpenAI-compatible adapter; it lives here, not
in `test_openai_stream_no_duplicate.py`, because the producer needs this directory's conftest stubs."""

import importlib.util
import os
import sys
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_dialog_service_final_answer as fa  # noqa: E402

from api.db.services import dialog_service  # noqa: E402
from api.db.services.answer_faithfulness import FaithfulnessVerdict, render_faithfulness_notice  # noqa: E402

pytestmark = pytest.mark.p2

MODEL = "RAGFlow handles document parsing with deep understanding."
REVISED = "RAGFlow parses documents; the evidence supports only this."
_FAILED = FaithfulnessVerdict(passed=False, reason="unsupported claim", unfaithful_spans=("deep understanding",))
_PASSED = FaithfulnessVerdict(passed=True, reason="supported")
_SKIPPED = FaithfulnessVerdict(passed=True, reason="skipped", skipped=True)


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    fa.isolate_turn_database_reads(monkeypatch)
    monkeypatch.setattr(dialog_service.DocMetadataService, "get_flatted_meta_by_kbs", lambda _ids: {})
    monkeypatch.setattr(dialog_service, "_detect_symbol_domains", lambda _kb_ids: set())


class _Model(fa._StreamingChatModel):
    """Records whether the streaming method was called (created), and every non-stream call."""

    def __init__(self, answer):
        super().__init__(answer)
        self.stream_calls = 0
        self.chat_calls = 0

    def async_chat_streamly_delta(self, system_prompt, messages, gen_conf, **kwargs):
        self.stream_calls += 1
        return super().async_chat_streamly_delta(system_prompt, messages, gen_conf, **kwargs)

    async def async_chat(self, system_prompt, messages, gen_conf, **kwargs):
        self.chat_calls += 1
        return self.answer


def _script(monkeypatch, *, verdict, revised):
    seen = {"verify": 0, "revise": 0, "spoken": []}

    async def fake_verify(**_kwargs):
        seen["verify"] += 1
        return verdict

    async def fake_revise(**_kwargs):
        seen["revise"] += 1
        return SimpleNamespace(revised=revised, reason="fixed" if revised else "no_change",
                               revised_answer=REVISED if revised else "")

    def fake_tts(_mdl, text):
        seen["spoken"].append(text)
        return None

    monkeypatch.setattr(dialog_service, "verify_answer_faithfulness", fake_verify)
    monkeypatch.setattr(dialog_service, "revise_unfaithful_answer", fake_revise)
    monkeypatch.setattr(dialog_service, "tts", fake_tts)
    return seen


def _text_turn(monkeypatch, *, stream, faith, revision, verdict=_FAILED, revised=True, quote=False, evidence=True):
    """One text-only (not multimodal) turn. Returns (events, model, seen)."""
    chat_mdl = _Model(MODEL)
    seen = _script(monkeypatch, verdict=verdict, revised=revised)
    monkeypatch.setattr(dialog_service, "resolve_model_type", lambda _tid, _llm_id: ["chat"])
    monkeypatch.setattr(dialog_service.TenantLLMService, "llm_id2llm_type", lambda _llm_id: "chat")
    monkeypatch.setattr(dialog_service, "resolve_model_config", lambda _tid, _type, _llm_id: fa._LLM_CONFIG)
    monkeypatch.setattr(dialog_service.TenantLangfuseService, "filter_by_tenant", lambda tenant_id: None)
    monkeypatch.setattr(dialog_service, "get_models",
                        lambda _dialog, **_kwargs: ([fa._KB], chat_mdl, None, chat_mdl, None, None))
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_field_map", lambda _kb_ids: {})
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [fa._KB])
    monkeypatch.setattr(dialog_service.settings, "retriever", fa._StubRetriever(), raising=False)
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    monkeypatch.setattr(dialog_service, "kb_prompt",
                        lambda _kbinfos, _max_tokens, **_kw: (["RAGFlow is a RAG engine."] if evidence else [],
                                                              deepcopy(fa._KBINFOS["chunks"]) if evidence else []))
    dialog = fa._make_dialog(chat_mdl)
    dialog.llm_setting.update({"answer_faithfulness_check": faith, "answer_revision_enabled": revision,
                               "structured_citation_attribution": False})
    events = fa._collect(dialog_service.async_chat(dialog, [{"role": "user", "content": "What is RAGFlow?"}],
                                                   stream=stream, quote=quote))
    return events, chat_mdl, seen


def _final(events):
    finals = [e for e in events if e.get("final") is True]
    assert len(finals) == 1, events
    return finals[0]


def _content_deltas(events):
    return [e["answer"] for e in events if e.get("final") is not True and e.get("answer")]


def _assert_finished_shape(events, chat_mdl):
    """The suppressed shape: no stream request, one content delta equal to the final answer, no tail."""
    assert chat_mdl.stream_calls == 0
    final = _final(events)
    assert events[-1] is final  # [delta, final] order (review r1 F2)
    assert _content_deltas(events) == [final["answer"]]
    assert "answer_tail" not in final
    return final


# --- C1-C4, C7: the stream gate ----------------------------------------------------------------------------------


def test_c1_revisable_turn_is_suppressed_and_sends_the_revised_text(monkeypatch):
    """Mutation: the U2 disjunct dropped, or placed inside the multimodal conjunct -> the model streams the
    unrevised text."""
    events, chat_mdl, seen = _text_turn(monkeypatch, stream=True, faith=True, revision=True)
    final = _assert_finished_shape(events, chat_mdl)
    assert seen["revise"] == 1 and final["reference"]["answer_revision"]["revised"] is True
    assert REVISED in final["answer"] and MODEL not in final["answer"]
    assert not any(MODEL in d for d in _content_deltas(events))


def test_c1b_unrevised_failed_turn_puts_the_notice_once_before_the_answer(monkeypatch):
    """S6. Mutation: the notice also appended as a tail, or placed after the answer; the U3 `revised` guard removed
    -> the declined revision's empty `revised_answer` is spoken (review r1 F1)."""
    events, chat_mdl, seen = _text_turn(monkeypatch, stream=True, faith=True, revision=True, revised=False)
    final = _assert_finished_shape(events, chat_mdl)
    assert seen["spoken"] == [MODEL]
    notice = render_faithfulness_notice(_FAILED, answer_position="below")
    assert final["answer"].count(notice) == 1
    assert final["answer"].startswith(notice) and final["answer"].rstrip().endswith(MODEL)


def test_c2_passing_turn_is_still_suppressed(monkeypatch):
    """S7 regression guard: the decision precedes the verdict."""
    events, chat_mdl, seen = _text_turn(monkeypatch, stream=True, faith=True, revision=True, verdict=_PASSED)
    final = _assert_finished_shape(events, chat_mdl)
    assert seen["revise"] == 0 and final["answer"].strip() == MODEL


def test_c3_faithfulness_without_revision_streams_with_the_rc209_tail(monkeypatch):
    """Mutation: the gate keyed on the faithfulness check alone -> suppressed, no tail."""
    events, chat_mdl, seen = _text_turn(monkeypatch, stream=True, faith=True, revision=False)
    assert chat_mdl.stream_calls == 1 and seen["revise"] == 0
    final = _final(events)
    assert final["answer_tail"] == f"\n\n{render_faithfulness_notice(_FAILED, answer_position='above')}"


def test_c4_revision_without_faithfulness_streams(monkeypatch):
    """Mutation: the gate keyed on the revision flag alone -> suppressed."""
    events, chat_mdl, seen = _text_turn(monkeypatch, stream=True, faith=False, revision=True)
    assert chat_mdl.stream_calls == 1 and seen["verify"] == 0 and seen["revise"] == 0
    assert _content_deltas(events) == [MODEL]


@pytest.mark.parametrize("raw", ["false", 1], ids=["string-false", "int-1"])
def test_c7_flag_is_coerced_once(monkeypatch, raw):
    """U1 / S5: `"false"` and `1` are off. Mutation: the revision site or the gate reads raw `bool(...)` -> revised
    or suppressed."""
    events, chat_mdl, seen = _text_turn(monkeypatch, stream=True, faith=True, revision=raw)
    assert chat_mdl.stream_calls == 1 and seen["revise"] == 0
    final = _final(events)
    assert final["reference"]["answer_revision"]["enabled"] is False


def test_c5_non_stream_turn_is_one_revised_event(monkeypatch):
    """Regression guard: a non-stream turn keeps its single event."""
    events, chat_mdl, _seen = _text_turn(monkeypatch, stream=False, faith=True, revision=True)
    assert len(events) == 1 and "final" not in events[0] and chat_mdl.stream_calls == 0
    assert REVISED in events[0]["answer"] and MODEL not in events[0]["answer"]


# --- C6: the multimodal conjunct is unchanged --------------------------------------------------------------------


def test_c6_multimodal_faithfulness_turn_is_suppressed_by_the_conjunct(monkeypatch):
    """S7. Mutation: the faithfulness term dropped from the multimodal conjunct -> the grounded answer streams."""
    seen = _script(monkeypatch, verdict=_FAILED, revised=False)
    created = []
    real = fa._RecordingAnswerModel

    class Counting(real):
        def async_chat_streamly_delta(self, *args, **kwargs):
            created.append(1)
            return super().async_chat_streamly_delta(*args, **kwargs)

    monkeypatch.setattr(fa, "_RecordingAnswerModel", Counting)
    grounder = fa._ScriptedGrounder(lambda regions, attempt: fa._region_reply(regions))
    events = []
    fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=False, events_out=events,
                   setting={"answer_faithfulness_check": True, "answer_revision_enabled": False})
    assert seen["verify"] == 1 and seen["revise"] == 0
    assert created == []
    final = _final(events)
    assert _content_deltas(events)[-1] == final["answer"]


# --- C8: audio ---------------------------------------------------------------------------------------------------


def test_c8_suppressed_revised_turn_speaks_the_revised_text(monkeypatch):
    """U3. Mutation: U3 reverted -> the unrevised model answer is spoken."""
    events, _chat_mdl, seen = _text_turn(monkeypatch, stream=True, faith=True, revision=True)
    assert seen["spoken"] == [REVISED]
    assert dialog_service.clean_tts_text(seen["spoken"][0]) == REVISED  # within the TTS cut


def test_c8b_direct_answer_speaks_the_revised_text(monkeypatch):
    """S6: the grounded-direct caller shares `_finished_answer_events`. Mutation: U3 applied at one caller only."""
    from api.db.services.vision_pipeline import _multimodal_insufficient_visible_evidence

    seen = _script(monkeypatch, verdict=_FAILED, revised=True)
    grounder = fa._ScriptedGrounder(lambda regions, attempt: fa._STALL)
    final, _ = fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=False, mode="extraction",
                              stream=False,
                              setting={"answer_faithfulness_check": True, "answer_revision_enabled": True})
    direct = _multimodal_insufficient_visible_evidence("extraction")
    assert seen["revise"] == 1 and final["reference"]["answer_revision"]["revised"] is True
    assert seen["spoken"] == [REVISED] and direct not in seen["spoken"]


def test_c8c_list_reference_speaks_the_model_answer(monkeypatch):
    """S6: a turn with no prompt chunks keeps `reference == []`. Mutation: the U3 guard removed -> `[].get` raises."""
    events, _chat_mdl, seen = _text_turn(monkeypatch, stream=False, faith=True, revision=False, verdict=_SKIPPED,
                                         evidence=False)
    assert events[0]["reference"] == []
    assert seen["spoken"] == [MODEL]


# --- A5: the OpenAI-compatible adapter over the real producer ----------------------------------------------------


def _load_adapter(monkeypatch):
    path = Path(__file__).resolve().parents[2] / "apps" / "restful_apis" / "test_openai_stream_no_duplicate.py"
    spec = importlib.util.spec_from_file_location("rc230_openai_stream_harness", path)
    harness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(harness)
    return harness, harness._load_openai_api(monkeypatch)


@pytest.mark.parametrize("need_reference", [False, True])
def test_a5_adapter_sends_only_the_revised_text(monkeypatch, need_reference):
    """Mutation: the U2 disjunct dropped -> the client receives the unrevised text."""
    events, _chat_mdl, _seen = _text_turn(monkeypatch, stream=True, faith=True, revision=True)
    expected = _final(events)["answer"]
    harness, adapter = _load_adapter(monkeypatch)
    chunks = harness._collect_sse(adapter, events, need_reference=need_reference, **harness._BASE_KWARGS)
    content = "".join(p for p in harness._content_pieces(chunks) if isinstance(p, str))
    assert content == expected and content.count(REVISED) == 1 and MODEL not in content
    if need_reference:
        assert chunks[-2]["choices"][0]["delta"]["final_content"] == content
