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
"""Invariant 261 (RC-251, 2026-11-24): one reasoning predicate for a chat turn.

The body `reasoning` key wins when present, else the dialog's `prompt_config.reasoning`; a falsy value or one whose
`str().strip()` is "0" is off, the body value included. `rag_agent`, the `async_chat` DeepResearcher branch and the
`async_chat` follow-up retry gate all read `dialog_service.reasoning_enabled`. Design:
`docs/develop/audits/prodbug_round4_20261025/rc251_design_20261124.md`.

The harnesses live in the sibling modules (same directory, prepend import mode)."""

import pytest

import test_dialog_service_final_answer as fa
import test_dialog_service_nonstream_first_event as nf
from api.db.services import dialog_service
from api.db.services.dialog_service import reasoning_enabled

pytestmark = pytest.mark.p1

_ABSENT = object()


def _kwargs(body):
    return {} if body is _ABSENT else {"reasoning": body}


def _prompt_config(dialog):
    return {} if dialog is _ABSENT else {"reasoning": dialog}


# ---- unit cells (design table U1-U6) ----

def test_u1_no_body_key_and_no_dialog_value_is_off():
    assert reasoning_enabled({}, {}) is False


@pytest.mark.parametrize("dialog", [True, 1, "1", "2"])
def test_u2_no_body_key_takes_a_truthy_dialog_value(dialog):
    assert reasoning_enabled(_prompt_config(dialog), {}) is True


@pytest.mark.parametrize("dialog", [False, 0, "0", " 0 ", "", None])
def test_u3_no_body_key_and_an_off_dialog_value_is_off(dialog):
    assert reasoning_enabled(_prompt_config(dialog), {}) is False


@pytest.mark.parametrize("body", [False, 0, " 0 ", None, ""])
def test_u4_a_present_off_body_value_wins_over_a_dialog_with_reasoning_on(body):
    assert reasoning_enabled({"reasoning": True}, {"reasoning": body}) is False


def test_u4_body_string_zero_is_off_over_a_dialog_with_reasoning_on():
    """The lab's named cell: Go serves a body "0" only because the fork treats it as off."""
    assert reasoning_enabled({"reasoning": True}, {"reasoning": "0"}) is False


@pytest.mark.parametrize("dialog", [False, "0", _ABSENT])
@pytest.mark.parametrize("body", [True, 1, "1", "2"])
def test_u5_a_truthy_body_value_wins_over_a_dialog_with_reasoning_off(body, dialog):
    assert reasoning_enabled(_prompt_config(dialog), {"reasoning": body}) is True


def test_u6_a_dialog_without_prompt_config_is_off():
    assert reasoning_enabled(None, {}) is False


def test_u7_body_on_and_dialog_on_is_on():
    assert reasoning_enabled({"reasoning": True}, {"reasoning": True}) is True


def test_u8_body_off_and_dialog_off_is_off():
    assert reasoning_enabled({"reasoning": False}, {"reasoning": False}) is False


# ---- path pins (design table P1-P5) ----

class _RecordingResearcher:
    built = []

    def __init__(self, *_args, **_kwargs):
        _RecordingResearcher.built.append(True)

    async def research(self, _kbinfos, _question, _query, callback):
        await callback("<START_DEEP_RESEARCH>")
        await callback("<END_DEEP_RESEARCH>")


@pytest.fixture
def probes(monkeypatch):
    """Records DeepResearcher construction (site :1566) and calls of the retry decision (reached only when the
    :1898 gate lets reasoning-off turns through)."""
    fa.isolate_turn_database_reads(monkeypatch)
    monkeypatch.setattr(dialog_service, "_detect_symbol_domains", lambda _kb_ids: None)
    _RecordingResearcher.built = []
    monkeypatch.setattr(dialog_service, "DeepResearcher", _RecordingResearcher)
    retry_calls = []

    def _spy(**kwargs):
        retry_calls.append(kwargs)
        return False

    monkeypatch.setattr(dialog_service, "_should_retry_followup_retrieval", _spy)
    return retry_calls


def _drive(monkeypatch, *, body=_ABSENT, dialog=_ABSENT, entry="async_chat", stream=True):
    """`nf._turn` with the dialog value set and the body key forwarded as a kwarg, like `**req` in chat_api."""
    real_entry = getattr(dialog_service, entry)

    def _entry_with_body(dialog_, messages, stream=True, **kw):
        return real_entry(dialog_, messages, stream, **{**kw, **_kwargs(body)})

    monkeypatch.setattr(dialog_service, entry, _entry_with_body)
    if dialog is _ABSENT:
        # The harness dialog carries `reasoning: False`; an absent cell must drive a dialog without the key.
        real_make_dialog = fa._make_dialog

        def _make_dialog_without_reasoning(chat_mdl):
            made = real_make_dialog(chat_mdl)
            made.prompt_config = {k: v for k, v in made.prompt_config.items() if k != "reasoning"}
            return made

        monkeypatch.setattr(fa, "_make_dialog", _make_dialog_without_reasoning)
    prompt = {"refine_multiturn": True, **_prompt_config(dialog)}
    events = nf._turn(monkeypatch, stream=stream, entry=entry, **prompt)
    assert events and events[-1].get("final", True) is True
    return events


# (body, dialog) cells that are off. "string_zero_over_off" was on at cac685482 (`False or "0"`).
_OFF_CELLS = [
    pytest.param(False, True, id="P1_body_false_over_on"),
    pytest.param("0", True, id="P2_body_string_zero_over_on"),
    pytest.param(None, True, id="P2_body_none_over_on"),
    pytest.param(" 0 ", True, id="P2_body_padded_zero_over_on"),
    pytest.param(_ABSENT, "0", id="P3_no_body_dialog_string_zero"),
    pytest.param("0", False, id="P3_body_string_zero_over_off"),
    pytest.param(_ABSENT, _ABSENT, id="P3_no_body_no_dialog_value"),
]
_ON_CELLS = [
    pytest.param(1, False, id="P4_body_one_over_off"),
    pytest.param("2", "0", id="P4_body_level_over_dialog_string_zero"),
    pytest.param(_ABSENT, True, id="P5_no_body_dialog_on"),
]


@pytest.mark.parametrize("body,dialog", _OFF_CELLS)
def test_stream_off_cells_skip_deep_research_and_reach_the_retry_gate(monkeypatch, probes, body, dialog):
    _drive(monkeypatch, body=body, dialog=dialog)
    assert _RecordingResearcher.built == []
    assert len(probes) == 1


@pytest.mark.parametrize("body,dialog", _ON_CELLS)
def test_stream_on_cells_run_deep_research_and_skip_the_retry(monkeypatch, probes, body, dialog):
    _drive(monkeypatch, body=body, dialog=dialog)
    assert _RecordingResearcher.built == [True]
    assert probes == []


def _rag_agent_probes(monkeypatch):
    """`entered` records the reasoning kwarg each async_chat call receives; `agentic` records that rag_agent went past
    its predicate (the image check runs only on the agentic path; the stub model has no tools, so that path then
    falls back to async_chat, and the answer alone cannot tell the two apart)."""
    entered, agentic = [], []
    real_chat = dialog_service.async_chat
    real_has_images = dialog_service.message_has_image_attachments

    def _recording_chat(dialog_, messages, stream=True, **kw):
        entered.append(kw.get("reasoning", _ABSENT))
        return real_chat(dialog_, messages, stream, **kw)

    def _recording_has_images(message):
        agentic.append(True)
        return real_has_images(message)

    monkeypatch.setattr(dialog_service, "async_chat", _recording_chat)
    monkeypatch.setattr(dialog_service, "message_has_image_attachments", _recording_has_images)
    return entered, agentic


@pytest.mark.parametrize("body,dialog", _OFF_CELLS)
def test_p6_rag_agent_off_cells_route_straight_to_async_chat_without_deep_research(monkeypatch, probes, body, dialog):
    entered, agentic = _rag_agent_probes(monkeypatch)
    _drive(monkeypatch, body=body, dialog=dialog, entry="rag_agent", stream=False)
    assert agentic == []
    assert entered == [body]
    assert _RecordingResearcher.built == []


@pytest.mark.parametrize("body,dialog", _ON_CELLS)
def test_p7_rag_agent_on_cells_take_the_agentic_path(monkeypatch, probes, body, dialog):
    """Also the positive control for the agentic-path probe used by P6."""
    entered, agentic = _rag_agent_probes(monkeypatch)
    _drive(monkeypatch, body=body, dialog=dialog, entry="rag_agent", stream=False)
    assert agentic == [True]
    assert entered == [body]
