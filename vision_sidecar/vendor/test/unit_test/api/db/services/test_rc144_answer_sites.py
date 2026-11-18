"""RC-144 (invariant 242): the answer sites trim a runaway repetition and surface it (design_RC144.md U5/U6).

Turn-level pins drive the real `async_chat` through the grounding fixture of `test_dialog_service_final_answer.py`.
"""

import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_dialog_service_final_answer as fa  # noqa: E402
import test_grounding_route_inv231 as routes  # noqa: E402

from api.db.services import dialog_service  # noqa: E402
from api.db.services.answer_faithfulness import FaithfulnessVerdict, revise_unfaithful_answer  # noqa: E402
from api.db.services.section_evidence import render_repetition_notice  # noqa: E402
from common.llm_call_kind import TurnTrace, turn_trace  # noqa: E402
from rag.prompts.generator import partition_evidence_windows  # noqa: E402

pytestmark = pytest.mark.p2

UNIT = "the second listed remedy is prepared with warm water and taken twice daily "
LOOP = "The evidence describes the preparation in detail. " + UNIT * 40
NOTICE = "The answer was stopped because it began repeating the same text; it may be incomplete."
_LONG_ANSWER = "This answer describes the grounded evidence in enough words to cite it."


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    fa.isolate_turn_database_reads(monkeypatch)
    monkeypatch.setattr(dialog_service, "_detect_symbol_domains", lambda _kb_ids: None)


def _answer_model(monkeypatch, reply):
    calls = []

    class Model(fa._RecordingAnswerModel):
        def __init__(self, _answer):
            super().__init__(reply if isinstance(reply, str) else "")

        async def async_chat(self, system_prompt, messages, gen_conf, **kwargs):
            self.prompts.append(system_prompt)
            calls.append(kwargs)
            return reply(system_prompt) if callable(reply) else reply

        async def async_chat_streamly_delta(self, system_prompt, messages, gen_conf, **kwargs):
            self.prompts.append(system_prompt)
            calls.append(kwargs)
            yield reply(system_prompt) if callable(reply) else reply

    monkeypatch.setattr(fa, "_RecordingAnswerModel", Model)
    return calls


def _one_unit_per_window(monkeypatch):
    real = partition_evidence_windows

    def partition(units, _budget, cost, **kwargs):
        return real(units, max(cost([u]) for u in units), cost, **kwargs)

    monkeypatch.setattr(dialog_service, "partition_evidence_windows", partition)


def _traced(run):
    trace = TurnTrace()
    token = turn_trace.set(trace)
    try:
        return run(), trace
    finally:
        turn_trace.reset(token)


def test_notice_text_lives_in_the_prompt_file():
    assert render_repetition_notice() == NOTICE


def test_final_answer_is_trimmed_flagged_and_noticed(monkeypatch):
    calls = _answer_model(monkeypatch, LOOP)
    (final, _), trace = _traced(lambda: fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=["Passage 0."],
                                                       batched=True))
    assert all(kw.get("stop_on_repetition") is True for kw in calls) and calls
    assert final["answer"].count(UNIT.strip()) == 1
    assert final["answer"].rstrip().endswith(NOTICE)
    assert trace.of_type("answer.repetition_stopped")


def test_clean_answer_has_no_notice(monkeypatch):
    _answer_model(monkeypatch, _LONG_ANSWER)
    final, _ = fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=["Passage 0."], batched=True)
    assert NOTICE not in final["answer"]


def _loop_in_second_window(prompt):
    return LOOP if "[Evidence 2," in prompt else _LONG_ANSWER


def test_only_the_looping_window_is_trimmed(monkeypatch):
    _one_unit_per_window(monkeypatch)
    _answer_model(monkeypatch, _loop_in_second_window)
    final, _ = fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=["Passage 0.", "Passage 1.", "Passage 2."],
                              batched=True, manifests=[routes._manifest("g1", ["ck-0", "ck-1"])])
    assert final["answer"].count(UNIT.strip()) == 1
    assert _LONG_ANSWER in final["answer"]
    assert final["answer"].count(NOTICE) == 1


def test_notice_appears_alongside_window_failed(monkeypatch):
    def reply(prompt):
        if "[Evidence 2," in prompt:
            return "**ERROR** provider failed"
        return LOOP

    _one_unit_per_window(monkeypatch)
    _answer_model(monkeypatch, reply)
    final, _ = fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=["Passage 0.", "Passage 1.", "Passage 2."],
                              batched=True, manifests=[routes._manifest("g1", ["ck-0", "ck-1"])])
    assert "Part of the evidence could not be answered, because the request that carried it failed" in final["answer"]
    assert final["answer"].rstrip().endswith(NOTICE)


def test_trim_keeps_reasoning_and_passes_errors():
    thought = "<think>reasoning that happens to repeat repeat repeat</think>"
    text, hit = dialog_service._trim_runaway_answer(thought + LOOP)
    assert hit is not None and text.startswith(thought) and text[len(thought):].count(UNIT.strip()) == 1
    error = "**ERROR**: " + UNIT * 10
    assert dialog_service._trim_runaway_answer(error) == (error, None)
    assert dialog_service._trim_runaway_answer(_LONG_ANSWER) == (_LONG_ANSWER, None)


def test_revision_that_loops_is_not_a_revision():
    seen = []

    class Model:
        async def async_chat(self, system, history, gen_conf, **kwargs):
            seen.append(kwargs)
            return LOOP

    verdict = FaithfulnessVerdict(passed=False, reason="unsupported", unfaithful_spans=("a claim",))
    result = asyncio.run(revise_unfaithful_answer(answer="original", evidence="ev", verdict=verdict,
                                                  chat_mdl=Model(), max_tokens=100))
    assert (result.revised_answer, result.revised, result.reason) == ("original", False, "revision_repetition")
    assert seen == [{"stop_on_repetition": True}]
