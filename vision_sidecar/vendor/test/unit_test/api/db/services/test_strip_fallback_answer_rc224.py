"""RC-224 (invariant 246): removing a fallback marker keeps the answer's own whitespace.

One pin per input shape against the code paths of ``_strip_fallback_answer_text``: no marker; a marker inline, on its
own line, in its own paragraph, at the start or end, alone; a marker split across lines; the configured
``empty_response`` marker; a marker followed by an indented line."""

import pytest

from api.db.services.vision_pipeline import _strip_fallback_answer_text

pytestmark = pytest.mark.p1

MARKER = "The answer you are looking for is not found in the knowledge base!"


@pytest.mark.parametrize(
    "answer",
    [
        "First paragraph.\n\nSecond paragraph.\n\nThird.",  # the RC-224 shape: paragraph breaks
        "Steps:\n1. One\n2. Two",  # single newlines
        "Code:\n\n```py\ndef f():\n    return 1\n\n\n\nx = 2\n```",  # indentation and blank lines in a fence
        "Line one  \nline two",  # a Markdown hard break (two trailing spaces)
        "$$\n\\begin{aligned} a &= b \\\\\n c &= d \\end{aligned}\n$$",  # display math lines
    ],
)
def test_answer_without_marker_is_unchanged(answer):
    assert _strip_fallback_answer_text(answer, {}) == answer


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (f"Before {MARKER} after.", "Before after."),  # inline: one space
        (f"Before.\n{MARKER}\nAfter.", "Before.\nAfter."),  # own line: one newline
        (f"Before.\n\n{MARKER}\n\nAfter.", "Before.\n\nAfter."),  # own paragraph: one paragraph break
        (f"Before. {MARKER}\n\nAfter.", "Before.\n\nAfter."),  # the stronger break of the two sides wins
        (f"Before.\n\n{MARKER} After.", "Before.\n\nAfter."),  # ... also when it is before the marker
        (f"{MARKER}\n\nAnswer.", "Answer."),  # at the start
        (f"Answer.\n\n{MARKER}", "Answer."),  # at the end
        (MARKER, ""),  # marker only
        ("Before. The answer you are looking for\nis NOT found in the knowledge base! After.", "Before. After."),
        (f"Intro.\n{MARKER}\n    indented code", "Intro.\n    indented code"),  # next line keeps its indentation
    ],
)
def test_marker_removal_keeps_the_strongest_surrounding_break(answer, expected):
    assert _strip_fallback_answer_text(answer, {}) == expected


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (f"A.\n\n{MARKER} {MARKER}\n\nB.", "A.\n\nB."),  # adjacent markers both go (sol r1 F1 variant)
        (f"A.\r\n\r\n{MARKER}\r\n\r\nB.", "A.\n\nB."),  # CRLF: the gap is normalised, the text kept
        (f"Para one {MARKER}\n\n{MARKER} para two.", "Para one\n\npara two."),  # sol r2 F1: the break between counts
        (f"Line one {MARKER}\n{MARKER} line two.", "Line one\nline two."),
    ],
)
def test_adjacent_markers_and_crlf(answer, expected):
    assert _strip_fallback_answer_text(answer, {}) == expected


@pytest.mark.parametrize("char", [chr(0), chr(0xE000)])  # NUL and the first private-use placeholder candidate
def test_answer_characters_are_never_taken_for_a_marker(char):
    """Sol r2 F2: the placeholder is chosen absent from the answer, so the answer's own characters survive."""
    answer = f"a{char}  b\n\nc"
    assert _strip_fallback_answer_text(answer, {}) == answer
    assert _strip_fallback_answer_text(f"{answer}\n\n{MARKER}", {}) == answer


def test_inline_code_at_line_start_is_not_a_fence():
    """Sol r2 F3: ```x``` opening a prose line does not toggle the fence state, so a later repeat is still deduped."""
    from api.db.services.vision_pipeline import _dedupe_repetitive_answer, _dedupe_repetitive_sentences

    para = "The formula tonifies qi and nourishes the blood of the patient."
    assert _dedupe_repetitive_answer(f"```x``` starts this line.\n\n{para}\n\n{para}") == f"```x``` starts this line.\n\n{para}"
    assert _dedupe_repetitive_sentences(f"```x``` starts this line.\n{para}\n{para}") == f"```x``` starts this line.\n{para}"


@pytest.mark.parametrize("ws", [" " * 20000, " \n" * 20000])
def test_long_whitespace_run_is_linear(ws):
    """Sol r1 F1: a leading ``\\s*`` group made the scan quadratic (16k pairs took 27 s). Synchronous in the event
    loop, so it must stay linear; a quadratic scan of 20k runs takes seconds, a linear one milliseconds."""
    import time

    start = time.perf_counter()
    # the run is not followed by the marker: a bare ``\s*`` lead retries from every position of it
    _strip_fallback_answer_text("A." + ws + "B. " + MARKER, {})
    assert time.perf_counter() - start < 1.0


def _decorate_chain(answer: str) -> str:
    """The decorate_answer order (dialog_service.py, ``refs`` branch): strip, block dedupe, sentence dedupe, normalize."""
    from api.db.services.vision_pipeline import (
        _dedupe_repetitive_answer,
        _dedupe_repetitive_sentences,
        _normalize_markdown_structure,
    )

    answer = _strip_fallback_answer_text(answer, {})
    answer = _dedupe_repetitive_answer(answer)
    answer = _dedupe_repetitive_sentences(answer)
    return _normalize_markdown_structure(answer)


@pytest.mark.parametrize(
    "answer",
    [
        # sol r1 F3: repeated short blocks (a sub-heading, a label, a rule) under different sections are structure
        "### Ginseng\n\n#### Dosage\n\nTake three grams daily [ID:1].\n\n### Licorice\n\n#### Dosage\n\nTake five grams daily [ID:2].",
        "## Herb A\n\n**Indications:**\n\nCough with thin phlegm [ID:1].\n\n## Herb B\n\n**Indications:**\n\nDry throat and thirst [ID:2].",
        "Part one of the answer here.\n\n---\n\nPart two of the answer here.\n\n---\n\nPart three of the answer here.",
        # a repeated heading long enough to pass the word gate is still structure
        "### Dosage and daily use\n\nHerb A is taken in the morning [ID:1].\n\n### Dosage and daily use\n\nHerb B is taken at night [ID:2].",
        # sol r1 F2/F3: fenced code keeps indentation, blank lines and repeated lines, and both fences
        "Code:\n\n```py\ndef f():\n    print('one two three four')\n\n    print('one two three four')\n```\n\nDone.",
        "Code:\n\n```\nfirst block of code here\n```\n\nText between.\n\n```\nfirst block of code here\n```",
        # sol r1 F2: nested list indentation and a hard break
        "Items:\n\n- Top item a\n  - nested b\n\nLine one  \nline two",
        # a table row keeps its cells even when a sentence repeats across them
        "| Herb | Note |\n| --- | --- |\n| A | Take with warm water daily. Take with warm water daily. |",
    ],
)
def test_decorate_chain_keeps_structure(answer):
    assert _decorate_chain(answer) == answer


def test_decorate_chain_still_dedupes_a_repeated_paragraph():
    para = "The formula tonifies qi and nourishes the blood of the patient [ID:1]."
    assert _decorate_chain(f"{para}\n\n{para}\n\nAnother point entirely here.") == f"{para}\n\nAnother point entirely here."


def test_configured_empty_response_is_a_marker():
    config = {"empty_response": "Nothing relevant found."}
    assert _strip_fallback_answer_text("Para one.\n\nNothing relevant found.\n\nPara two.", config) == "Para one.\n\nPara two."
