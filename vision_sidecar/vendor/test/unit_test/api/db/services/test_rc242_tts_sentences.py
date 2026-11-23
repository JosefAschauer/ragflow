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
"""RC-242 (invariant 257): TTS speaks the whole text, sentence by sentence, with no length cap.

Design and cells: docs/develop/audits/prodbug_round4_20261025/rc242_design_20261123.md.
"""

import ast
import asyncio
import binascii
import logging
import threading
from pathlib import Path

import pytest

from api.db.services import dialog_service
from rag.utils import tts_cache

LONG = " ".join(f"Sentence number {i} explains a point in full." for i in range(40))


class _FakeTTS:
    """Records each provider call; the audio is the hex-safe UTF-8 of the text, so joins are checkable."""

    def __init__(self, fail_on=None, model_id=None):
        self.seen = []
        self.fail_on = fail_on
        self.threads = []
        if model_id:
            self.model_config = {"id": model_id}

    def tts(self, text):
        self.seen.append(text)
        self.threads.append(threading.get_ident())
        if self.fail_on is not None and len(self.seen) == self.fail_on:
            raise RuntimeError("provider refused")
        yield text.encode("utf-8")


def _hex(text):
    return binascii.hexlify(text.encode("utf-8")).decode("utf-8")


# --- P1 / P2 / P3: the whole text reaches the provider ------------------------------------------------------------


def test_p1_short_single_sentence_is_one_call():
    """Mutant: split on every character -> more than one call."""
    mdl = _FakeTTS()
    assert tts_cache.synthesize_text(mdl, "Hello there.") == tts_cache.synthesize_with_cache(_FakeTTS(), "Hello there.")
    assert mdl.seen == ["Hello there."]


def test_p2_long_answer_is_spoken_whole_in_order():
    """The red probe text. Mutant: the 500-character cap restored in clean_tts_text."""
    mdl = _FakeTTS()
    out = dialog_service.tts(mdl, LONG)
    assert len(mdl.seen) == 40
    assert "".join(mdl.seen).replace(" ", "") == LONG.replace(" ", "")
    assert out == "".join(_hex(s) for s in mdl.seen)


def test_p3_one_long_sentence_without_terminator_goes_whole():
    """Mutant: cap restored -> the provider gets 500 characters."""
    text = "word " * 300
    mdl = _FakeTTS()
    dialog_service.tts(mdl, text)
    assert mdl.seen == [text.strip()] and len(mdl.seen[0]) > 500


def test_p9_markdown_lines_without_punctuation_are_separate_pieces():
    """R2-1. Mutant: clean_tts_text collapses newlines again -> one piece."""
    text = "Overview\n- first point\n- second point\n\n| a | b |\n|---|---|\n| 1 | 2 |"
    mdl = _FakeTTS()
    dialog_service.tts(mdl, text)
    assert mdl.seen == ["Overview", "- first point", "- second point", "| a | b ||---|---|", "| 1 | 2 |"]


# --- P4: the split rule -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Really?! Ok.", ["Really?!", "Ok."]),
        ("什么？！好。", ["什么？！", "好。"]),
        ("A. B.", ["A.", "B."]),
        ("Wait? Yes! No.", ["Wait?", "Yes!", "No."]),
        ("他说：“好。”然后走了。", ["他说：“好。”", "然后走了。"]),
        ('Hi." Next.', ['Hi." Next.']),
        ("...", ["..."]),
        ("! Then go.", ["!Then go."]),
        ("", []),
        ("   ", []),
    ],
)
def test_p4_split_rule(text, expected):
    """Mutants: re.split (drops terminators); step 4 skipped ('!' alone); empty input gives ['']."""
    assert tts_cache.split_tts_sentences(text) == expected


# --- P5: one failed sentence -> no audio, named ---------------------------------------------------------------------


def test_p5_failed_sentence_after_a_success_gives_none_and_names_it(caplog):
    """Mutant: partial join of the sentences that worked."""
    mdl = _FakeTTS(fail_on=2)
    with caplog.at_level(logging.ERROR):
        assert tts_cache.synthesize_text(mdl, "One. Two. Three.") is None
    assert mdl.seen == ["One.", "Two."]
    assert any("sentence 2 of 3" in r.getMessage() for r in caplog.records)


# --- P6: the canvas copy ------------------------------------------------------------------------------------------


def test_p6_canvas_speaks_an_over_long_sentence_whole():
    """Mutant: the canvas cap restored."""
    from agent.canvas import Canvas

    text = "word " * 300
    mdl = _FakeTTS()
    Canvas.tts(None, mdl, text)
    assert mdl.seen == [text.strip()]


def test_p6b_canvas_keeps_line_breaks_as_piece_ends():
    """Mutant: the canvas clean_tts_text collapses newlines again -> one piece."""
    from agent.canvas import Canvas

    mdl = _FakeTTS()
    Canvas.tts(None, mdl, "Overview\n- first point\n- second point")
    assert mdl.seen == ["Overview", "- first point", "- second point"]


# --- P7: off the event loop, at every site ------------------------------------------------------------------------


def test_p7a_helper_runs_tts_off_the_loop_and_inline_without_model(monkeypatch):
    """Mutant: the helper calls tts directly (same thread as the loop)."""
    calls = []
    monkeypatch.setattr(dialog_service, "tts", lambda mdl, text: calls.append((mdl, threading.get_ident())) or "aa")

    async def drive():
        loop_thread = threading.get_ident()
        assert await dialog_service._tts_async(object(), "Hi.") == "aa"
        assert await dialog_service._tts_async(None, "Hi.") == "aa"
        return loop_thread

    loop_thread = asyncio.run(drive())
    assert calls[0][1] != loop_thread
    assert calls[1] == (None, loop_thread)


def test_p7b_every_site_awaits_the_helper():
    """Mutants: any one site reverted to tts(...), or a helper call left without await."""
    tree = ast.parse(Path(dialog_service.__file__).read_text(encoding="utf-8"))
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    direct, helper = [], []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "tts":
                direct.append(node)
            elif node.func.id == "_tts_async":
                helper.append(node)
    helper_def = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_tts_async")
    inside_helper = {id(n) for n in ast.walk(helper_def)}
    assert [n.lineno for n in direct if id(n) not in inside_helper] == []
    assert len(helper) == 10
    assert all(isinstance(parents[n], ast.Await) for n in helper)


# --- P8: one cache entry per sentence -----------------------------------------------------------------------------


def test_p8_each_sentence_has_its_own_cache_entry(monkeypatch):
    """Mutant: the whole text is one cache key."""
    store = {}

    class _Redis:
        def get(self, key):
            return store.get(key)

        def set(self, key, value, exp=None):
            store[key] = value

    monkeypatch.setattr(tts_cache, "REDIS_CONN", _Redis())
    mdl = _FakeTTS(model_id="m1")
    tts_cache.synthesize_text(mdl, "Same line. Other line. Same line.")
    assert mdl.seen == ["Same line.", "Other line."]
    assert len(store) == 2
