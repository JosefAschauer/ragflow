"""RC-144 (invariant 242): runaway-repetition detector pins, one per input shape (design_RC144.md, pins 1-8)."""

import pytest

from common.text_repetition import SUBSTANTIVE_MIN_WORDS, RepetitionGuard, runaway_tail, trim_runaway

pytestmark = pytest.mark.p1

PREFIX = "The sources name these items for the question asked, in the order given by the evidence:\n"
GROUP = "- First item with its use and dosage [ID:3]; second item and its source [ID:4]; "


def test_inline_loop_fires_and_keeps_prefix_plus_one_copy():
    text = PREFIX + GROUP * 12  # one line, no sentence terminator (the R #35 shape)
    hit = runaway_tail(text)
    assert hit == (len(PREFIX) + len(GROUP), len(GROUP))
    trimmed, _ = trim_runaway(text)
    assert trimmed == PREFIX + GROUP


def test_block_loop_fires():
    block = "### Item group\n\n- An item that the evidence names, with its source [ID:7].\n- Another one [ID:8].\n\n"
    text = PREFIX + block * 6
    hit = runaway_tail(text)
    # the periodic tail may start at a rotation of the block (here one shared "\n" earlier)
    assert hit is not None and hit[1] == len(block)
    assert len(PREFIX) <= hit[0] <= len(PREFIX) + len(block)
    assert text.startswith(trim_runaway(text)[0])


def test_distinct_long_list_does_not_fire():
    text = PREFIX + "".join(f"- Item number {i} has its own distinct description {i * 7} [ID:{i}].\n" for i in range(400))
    assert runaway_tail(text) is None


def test_short_repeated_cells_do_not_fire():
    text = "Intro.\n" + "| yes " * 200
    assert runaway_tail(text) is None


@pytest.mark.parametrize("copies", [8, 16, 40])
def test_grouped_short_units_do_not_fire(copies):
    # r1 F8: a period that is a multiple of a short root must not pass the floor through grouping.
    assert runaway_tail("| yes |\n" * copies) is None
    assert runaway_tail("intro text here.\n" + "| yes |\n" * copies) is None


def test_single_repeat_with_redundant_below_kept_does_not_fire():
    sentence = "This exact sentence is repeated once by the model at the end. "
    text = PREFIX * 5 + "Some more distinct content follows here for the reader. " + sentence * 2
    assert runaway_tail(text) is None


def test_floor_is_the_dedupe_floor():
    from api.db.services.vision_pipeline import _DEDUP_MIN_WORDS

    assert SUBSTANTIVE_MIN_WORDS == _DEDUP_MIN_WORDS


def test_guard_checks_on_doubling_and_at_finish():
    text = PREFIX + GROUP * 12
    guard = RepetitionGuard()
    acc = ""
    fired = False
    for i in range(0, len(text), 9):
        acc += text[i:i + 9]
        if guard.feed(acc):
            fired = True
            break
    assert fired and guard.fired[1] == len(PREFIX) + len(GROUP)


def test_guard_final_check_catches_a_loop_cut_between_checks():
    # the provider cuts the loop after the last doubling check: finish() must still catch it.
    text = PREFIX + GROUP * 4  # redundant (3 copies) >= kept (prefix + 1 copy)
    guard = RepetitionGuard()
    guard.feed(text[: len(text) // 2 + 1])  # schedules the next check beyond the full text
    assert guard.feed(text) is False
    assert guard.finish(text) is True


def test_guard_error_is_no_fire(monkeypatch):
    import common.text_repetition as mod

    def boom(_text):
        raise RuntimeError("detector broke")

    monkeypatch.setattr(mod, "runaway_tail", boom)
    guard = RepetitionGuard()
    assert guard.feed("anything at all here") is False
    assert guard.fired is None
    assert trim_runaway("x y z")[1] is None
