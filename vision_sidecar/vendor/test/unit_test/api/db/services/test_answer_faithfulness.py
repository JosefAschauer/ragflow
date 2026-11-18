"""Answer-faithfulness verifier behaviour.

Verifies that `verify_answer_faithfulness` only blocks an answer when the
LLM-as-judge explicitly emits REJECT, and otherwise lets the answer through
(short answers, missing model, parse failure, exception, OK verdict).
"""

from __future__ import annotations

import asyncio

import pytest

from api.db.services.answer_faithfulness import (
    ANSWER_FAITHFULNESS_CHECK_DEFAULT,
    FaithfulnessVerdict,
    answer_faithfulness_check_enabled,
    render_faithfulness_notice,
    repair_unfaithful_answer,
    revise_unfaithful_answer,
    verify_answer_faithfulness,
)


class _FakeAnswerModel:
    """Mirror the LLMBundle.async_chat signature the verifier actually calls."""

    def __init__(self, verdict: str):
        self._verdict = verdict
        self.calls = 0

    async def async_chat(self, system_prompt, history, gen_conf, **_kwargs):
        self.calls += 1
        return self._verdict


class _ExplodingModel:
    async def async_chat(self, system_prompt, history, gen_conf):
        raise RuntimeError("boom")


class _HangingModel:
    def __init__(self):
        self.calls = 0

    async def async_chat(self, system_prompt, history, gen_conf):
        self.calls += 1
        await asyncio.sleep(60)
        return "REJECT"


_LONG_ANSWER = "Rachitis is a softening of the bones in children due to vitamin D deficiency."
_EVIDENCE = "[Evidence 0, Page 12] Rickets (rachitis) is caused by vitamin D deficiency in children."


@pytest.mark.asyncio
async def test_disabled_setting_skips_verifier():
    mdl = _FakeAnswerModel("REJECT: anything")
    passed, verdict = await verify_answer_faithfulness(
        answer_mdl=mdl,
        question="what is rachitis?",
        evidence=_EVIDENCE,
        answer=_LONG_ANSWER,
        llm_setting={"answer_faithfulness_check": False},
    )
    assert passed is True
    assert verdict == "disabled"
    assert mdl.calls == 0


@pytest.mark.asyncio
async def test_no_model_passes_through():
    passed, verdict = await verify_answer_faithfulness(
        answer_mdl=None,
        question="q",
        evidence=_EVIDENCE,
        answer=_LONG_ANSWER,
    )
    assert passed is True
    assert verdict == "no-model"


@pytest.mark.asyncio
async def test_short_answer_skips_verifier():
    mdl = _FakeAnswerModel("REJECT: should not be called")
    passed, verdict = await verify_answer_faithfulness(
        answer_mdl=mdl,
        question="q",
        evidence=_EVIDENCE,
        answer="No.",
    )
    assert passed is True
    assert verdict == "short-answer"
    assert mdl.calls == 0


@pytest.mark.asyncio
async def test_no_evidence_skips_verifier():
    mdl = _FakeAnswerModel("REJECT")
    passed, verdict = await verify_answer_faithfulness(
        answer_mdl=mdl,
        question="q",
        evidence="   ",
        answer=_LONG_ANSWER,
    )
    assert passed is True
    assert verdict == "no-evidence"
    assert mdl.calls == 0


@pytest.mark.asyncio
async def test_ok_verdict_lets_answer_through():
    mdl = _FakeAnswerModel("OK")
    passed, verdict = await verify_answer_faithfulness(
        answer_mdl=mdl,
        question="what is rachitis?",
        evidence=_EVIDENCE,
        answer=_LONG_ANSWER,
    )
    assert passed is True
    assert verdict.strip().upper().startswith("OK")
    assert mdl.calls == 1


@pytest.mark.asyncio
async def test_reject_verdict_blocks_answer():
    mdl = _FakeAnswerModel("REJECT: claim about Single Component Cause is not in evidence")
    passed, verdict = await verify_answer_faithfulness(
        answer_mdl=mdl,
        question="explain Fig. 1",
        evidence=_EVIDENCE,
        answer=_LONG_ANSWER,
    )
    assert passed is False
    assert verdict.startswith("REJECT")


@pytest.mark.asyncio
async def test_reject_verdict_returns_structured_notice_data():
    mdl = _FakeAnswerModel("REJECT: unsupported named point")
    verdict = await verify_answer_faithfulness(
        answer_mdl=mdl,
        question="q",
        evidence=_EVIDENCE,
        answer=_LONG_ANSWER + " [0]",
    )

    assert isinstance(verdict, FaithfulnessVerdict)
    assert verdict.passed is False
    assert verdict.reason == "unsupported named point"
    assert verdict.unfaithful_spans == ("unsupported named point",)
    assert verdict.evidence_used_indices == (0,)


def test_render_faithfulness_notice_uses_template():
    verdict = FaithfulnessVerdict(False, "unsupported claim", unfaithful_spans=("unsupported claim",))
    notice = render_faithfulness_notice(verdict, answer_position="below")
    assert "Faithfulness notice" in notice
    assert "unsupported claim" in notice
    assert "below" in notice


def test_answer_revision_prompt_loaded_from_md():
    from rag.prompts.generator import ANSWER_REVISION_PROMPT

    assert "Return the revised answer only" in ANSWER_REVISION_PROMPT
    assert "unsupported claims" in ANSWER_REVISION_PROMPT


@pytest.mark.asyncio
async def test_revise_unfaithful_answer_removes_unsupported_span():
    verdict = FaithfulnessVerdict(
        passed=False,
        reason="unsupported",
        unfaithful_spans=("Herb X cures carpal tunnel.",),
        evidence_used_indices=(1,),
    )
    model = _FakeAnswerModel("Acupuncture can help wrist pain [ID:1].")

    result = await revise_unfaithful_answer(
        answer="Acupuncture can help wrist pain [ID:1]. Herb X cures carpal tunnel [ID:2].",
        evidence="[Evidence 1] Acupuncture can help wrist pain.",
        verdict=verdict,
        chat_mdl=model,
        max_tokens=4096,
    )

    assert result.revised is True
    assert "Herb X cures" not in result.revised_answer


@pytest.mark.asyncio
async def test_unparseable_verdict_passes_through():
    mdl = _FakeAnswerModel("Sure, the answer looks fine to me!")
    passed, verdict = await verify_answer_faithfulness(
        answer_mdl=mdl,
        question="q",
        evidence=_EVIDENCE,
        answer=_LONG_ANSWER,
    )
    assert passed is True
    assert verdict.startswith("unparseable:")


@pytest.mark.asyncio
async def test_verifier_exception_passes_through():
    passed, verdict = await verify_answer_faithfulness(
        answer_mdl=_ExplodingModel(),
        question="q",
        evidence=_EVIDENCE,
        answer=_LONG_ANSWER,
    )
    assert passed is True
    assert verdict.startswith("verifier-error:")


@pytest.mark.asyncio
async def test_verifier_timeout_passes_through():
    mdl = _HangingModel()

    verdict = await verify_answer_faithfulness(
        answer_mdl=mdl,
        question="q",
        evidence=_EVIDENCE,
        answer=_LONG_ANSWER,
        timeout_seconds=0.01,
    )

    assert verdict.passed is True
    assert verdict.skipped is True
    assert verdict.reason.startswith("verifier-timeout:")
    assert mdl.calls == 1


@pytest.mark.asyncio
async def test_citation_markers_stripped_before_length_check():
    """A short body padded with [N] citations should still skip the verifier."""
    mdl = _FakeAnswerModel("REJECT")
    passed, verdict = await verify_answer_faithfulness(
        answer_mdl=mdl,
        question="q",
        evidence=_EVIDENCE,
        answer="No. [1] [2] [3] [ID:4] [ID:5]",
    )
    assert passed is True
    assert verdict == "short-answer"
    assert mdl.calls == 0


@pytest.mark.parametrize(
    "setting,expected",
    [
        ({}, ANSWER_FAITHFULNESS_CHECK_DEFAULT),
        ({"answer_faithfulness_check": True}, True),
        ({"answer_faithfulness_check": False}, False),
        ({"answer_faithfulness_check": "true"}, True),
        ({"answer_faithfulness_check": "off"}, False),
        ({"answer_faithfulness_check": "yes"}, True),
        ({"answer_faithfulness_check": "0"}, False),
        ({"answer_faithfulness_check": None}, ANSWER_FAITHFULNESS_CHECK_DEFAULT),
        (None, ANSWER_FAITHFULNESS_CHECK_DEFAULT),
    ],
)
def test_setting_helper_coerces_and_defaults(setting, expected):
    assert answer_faithfulness_check_enabled(setting) is expected


# ---------------------------------------------------------------------------
# P6 — repair_unfaithful_answer + dialog_service retry-on-reject loop.
# When the verifier rejects, the dialog pipeline tries ONE repair pass
# that asks the answer model to rewrite without the flagged claims, then
# re-verifies. Pass → swap; still fail → soft notice on the original.
# ---------------------------------------------------------------------------


class _CapturingAnswerModel:
    """Mirror LLMBundle.async_chat; remember every prompt sent so the test
    can assert the repair prompt was rendered correctly."""

    def __init__(self, response: str):
        self._response = response
        self.prompts: list[str] = []

    async def async_chat(self, system_prompt, history, gen_conf, **_kwargs):
        self.prompts.append(system_prompt)
        return self._response


@pytest.mark.asyncio
async def test_repair_returns_none_when_verdict_passed():
    """No repair pass when the verifier already passed — the caller should
    not waste an LLM call on a clean answer."""
    mdl = _CapturingAnswerModel("This is the revised answer.")
    verdict = FaithfulnessVerdict(True, "OK", raw_verdict="OK")
    result = await repair_unfaithful_answer(
        answer_mdl=mdl,
        original_answer="Original answer with all claims supported.",
        verdict=verdict,
    )
    assert result is None
    assert mdl.prompts == []


@pytest.mark.asyncio
async def test_repair_returns_none_when_model_is_none():
    """No repair pass when there's no model to call. The caller falls
    back to soft-notice on the original."""
    verdict = FaithfulnessVerdict(
        False, "unsupported claim X", unfaithful_spans=("unsupported claim X",)
    )
    result = await repair_unfaithful_answer(
        answer_mdl=None,
        original_answer="Original answer with bad claim X.",
        verdict=verdict,
    )
    assert result is None


@pytest.mark.asyncio
async def test_repair_calls_model_with_repair_prompt_when_verdict_rejected():
    """When verdict.passed is False, the repair model is called once with
    the original answer and the unfaithful reason rendered into the prompt.
    The returned text is the model's response, stripped of whitespace."""
    mdl = _CapturingAnswerModel(
        "Original answer without bad claim X.\n"
    )
    verdict = FaithfulnessVerdict(
        False,
        "bad claim X is not in evidence",
        unfaithful_spans=("bad claim X is not in evidence",),
        raw_verdict="REJECT: bad claim X is not in evidence",
    )
    result = await repair_unfaithful_answer(
        answer_mdl=mdl,
        original_answer="Original answer with bad claim X.",
        verdict=verdict,
    )
    assert result == "Original answer without bad claim X."
    assert len(mdl.prompts) == 1
    prompt = mdl.prompts[0]
    # Repair prompt must include the original answer and the unfaithful
    # reason so the model knows what to remove.
    assert "Original answer with bad claim X." in prompt
    assert "bad claim X" in prompt
    # Repair prompt must NOT permit the model to invent replacement
    # content from training knowledge.
    assert "training knowledge" in prompt.lower() or "do not replace" in prompt.lower()


@pytest.mark.asyncio
async def test_repair_returns_none_on_model_exception():
    """An exception in the repair model call is swallowed and the caller
    falls back to soft-notice on the original. Repair must NEVER crash
    the answer pipeline."""
    class _ExplodingRepair:
        async def async_chat(self, *_args, **_kwargs):
            raise RuntimeError("repair-model down")

    verdict = FaithfulnessVerdict(
        False, "bad claim", unfaithful_spans=("bad claim",)
    )
    result = await repair_unfaithful_answer(
        answer_mdl=_ExplodingRepair(),
        original_answer="Original answer.",
        verdict=verdict,
    )
    assert result is None


@pytest.mark.asyncio
async def test_repair_returns_none_when_model_returns_empty():
    """An empty repair (e.g. model output was just whitespace) returns
    None so the caller falls back to soft-notice on the original."""
    mdl = _CapturingAnswerModel("   \n  ")
    verdict = FaithfulnessVerdict(
        False, "bad claim", unfaithful_spans=("bad claim",)
    )
    result = await repair_unfaithful_answer(
        answer_mdl=mdl,
        original_answer="Original answer.",
        verdict=verdict,
    )
    assert result is None
    # Model was still called (we don't know it's empty until we call it).
    assert len(mdl.prompts) == 1


@pytest.mark.asyncio
async def test_dialog_pipeline_does_not_silently_swap_answer_on_repair_pass():
    """P14 contract lock (2026-05-22): the chat pipeline MUST NOT silently
    replace the original answer with a repaired one, even when the repaired
    answer passes the faithfulness verifier.

    Why: silently swapping violates `feedback_core_contracts.md` ("no
    hiding problems"). The user sees a "clean" answer and loses the
    information that the original was flagged. Worse, the repair prompt
    permits dropping entire sections, and `refs`/`turn_state`/
    `evidence_ledger`/`cited_indices` are computed from the ORIGINAL
    answer before any swap — silent swap → state divergence.

    The contract: when the verifier rejects, the user sees the ORIGINAL
    answer + a soft notice. `repair_unfaithful_answer` may still be
    called by explicit hard-retry callers (e.g. a future "auto-fix"
    button), but it MUST NOT be wired into the default chat pipeline.
    """
    # Static grep proof — the default chat pipeline at
    # `api/db/services/dialog_service.py::async_chat` must NOT call
    # `repair_unfaithful_answer`. If a future commit reintroduces the
    # silent-swap path, this test fails loudly.
    from pathlib import Path

    # __file__ → test/unit_test/api/db/services/test_answer_faithfulness.py
    # parents[5] = repo root
    dialog_service_path = Path(__file__).resolve().parents[5] / "api" / "db" / "services" / "dialog_service.py"
    text = dialog_service_path.read_text(encoding="utf-8")
    # Allowed: import + comment references. Forbidden: call site.
    call_lines = [
        line for line in text.splitlines()
        if "repair_unfaithful_answer(" in line
        and not line.lstrip().startswith("#")
        and "import" not in line
    ]
    assert not call_lines, (
        "`repair_unfaithful_answer` MUST NOT be called from "
        "`dialog_service.py::async_chat` (silent-swap contract "
        "violation). Found:\n" + "\n".join(call_lines)
    )


@pytest.mark.asyncio
async def test_repair_passes_each_unfaithful_span_to_prompt():
    """All unfaithful spans MUST be passed to the prompt, not just the
    first reason string. The verifier may report multiple flagged claims
    in a single REJECT response."""
    mdl = _CapturingAnswerModel("revised")
    verdict = FaithfulnessVerdict(
        False,
        "primary reason",
        unfaithful_spans=("claim A is not in evidence", "claim B is not in evidence"),
    )
    await repair_unfaithful_answer(
        answer_mdl=mdl,
        original_answer="Original with A and B.",
        verdict=verdict,
    )
    prompt = mdl.prompts[0]
    assert "claim A is not in evidence" in prompt
    assert "claim B is not in evidence" in prompt
