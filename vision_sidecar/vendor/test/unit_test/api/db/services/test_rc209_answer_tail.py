"""RC-209 (design_RC209.md, producer cells P1-P7): a streaming final carries the exact text decorate_answer appended
after the streamed body as `answer_tail`; other decorate modes never set it.

Drives the real `async_chat` with the stubs of the stream tests in `test_dialog_service_final_answer.py`.
"""

import dataclasses
import os
import sys
from copy import deepcopy

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_dialog_service_final_answer as fa  # noqa: E402

from api.db.services import dialog_service  # noqa: E402
from api.db.services.answer_faithfulness import FaithfulnessVerdict, render_faithfulness_notice  # noqa: E402
from api.db.services.section_evidence import render_repetition_notice  # noqa: E402

pytestmark = pytest.mark.p2

UNIT = "the second listed remedy is prepared with warm water and taken twice daily "
LOOP = "The evidence describes the preparation in detail. " + UNIT * 40
CLEAN = "RAGFlow handles document parsing with deep understanding."
HINT = " Please set LLM API-Key in 'User Setting -> Model providers -> API-Key'"
_FAILED = FaithfulnessVerdict(passed=False, reason="unsupported claim", unfaithful_spans=("a claim",))


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    fa.isolate_turn_database_reads(monkeypatch)
    # The metadata filter reads the dataset's flattened metadata; the fake dataset has none.
    monkeypatch.setattr(dialog_service.DocMetadataService, "get_flatted_meta_by_kbs", lambda _ids: {})
    monkeypatch.setattr(dialog_service, "_detect_symbol_domains", lambda _kb_ids: set())


def _turn(monkeypatch, reply, *, stream=True, faithfulness_fails=False):
    chat_mdl = fa._StreamingChatModel(reply)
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
                        lambda _kbinfos, _max_tokens, **_kw: (["RAGFlow is a RAG engine."],
                                                              deepcopy(fa._KBINFOS["chunks"])))
    real_toggles = dialog_service.load_toggle_state
    monkeypatch.setattr(dialog_service, "load_toggle_state", lambda d: dataclasses.replace(
        real_toggles(d), faithfulness_check_enabled=faithfulness_fails))

    async def verdict(**_kwargs):
        return _FAILED

    monkeypatch.setattr(dialog_service, "verify_answer_faithfulness", verdict)
    dialog = fa._make_dialog(chat_mdl)
    events = fa._collect(dialog_service.async_chat(dialog, [{"role": "user", "content": "What is RAGFlow?"}],
                                                   stream=stream, quote=False))
    finals = [e for e in events if e.get("final") is True] if stream else events[:1]
    assert len(finals) == 1
    return finals[0]


def _faith_notice():
    return render_faithfulness_notice(_FAILED, answer_position="above")


def test_p1_faithfulness_notice_is_the_tail(monkeypatch):
    final = _turn(monkeypatch, CLEAN, faithfulness_fails=True)
    assert final["answer_tail"] == f"\n\n{_faith_notice()}"
    assert final["answer"].endswith(final["answer_tail"])


def test_p3_repetition_notice_is_the_tail(monkeypatch):
    final = _turn(monkeypatch, LOOP)
    assert final["answer_tail"] == f"\n\n{render_repetition_notice()}"
    assert final["answer"].endswith(final["answer_tail"])


def test_p4_invalid_key_hint_is_raw(monkeypatch):
    final = _turn(monkeypatch, "Error: invalid key supplied.")
    assert final["answer_tail"] == HINT
    assert final["answer"].endswith(HINT)


def test_p5_two_notices_in_order(monkeypatch):
    final = _turn(monkeypatch, LOOP, faithfulness_fails=True)
    assert final["answer_tail"] == f"\n\n{_faith_notice()}\n\n{render_repetition_notice()}"
    assert final["answer"].endswith(final["answer_tail"])


def test_p6_no_notice_no_key(monkeypatch):
    final = _turn(monkeypatch, CLEAN)
    assert "answer_tail" not in final


def test_p7_non_streaming_decorate_mode_sets_no_tail(monkeypatch):
    """decorate_answer without streaming_final (non-stream turn, finished-events and direct-final paths): the
    decorated text is the event's content already, so no tail is attached."""
    final = _turn(monkeypatch, LOOP, stream=False, faithfulness_fails=True)
    assert "answer_tail" not in final
    assert final["answer"].startswith(render_faithfulness_notice(_FAILED, answer_position="below"))
    assert final["answer"].rstrip().endswith(render_repetition_notice())
