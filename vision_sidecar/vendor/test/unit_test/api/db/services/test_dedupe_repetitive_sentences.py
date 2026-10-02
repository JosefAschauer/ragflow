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
"""Regression tests for `_dedupe_repetitive_sentences` (P9, 2026-05-22).

The original implementation flattened the entire answer into one space-
joined string, destroying Markdown structure. The fix preserves
newlines and blank lines so `###` headings, bullet lists, and
paragraph breaks survive the dedup pass.
"""
import pytest

from api.db.services.vision_pipeline import _dedupe_repetitive_sentences


@pytest.mark.p2
def test_dedupe_preserves_markdown_headings():
    """`### Heading` lines must survive with their surrounding blank lines."""
    answer = (
        "Opening paragraph.\n"
        "\n"
        "### Section A\n"
        "\n"
        "Section A content sentence.\n"
        "\n"
        "### Section B\n"
        "\n"
        "Section B content sentence."
    )
    out = _dedupe_repetitive_sentences(answer)
    assert "### Section A" in out
    assert "### Section B" in out
    # Blank line BEFORE the heading must be preserved so renderers parse it
    # as a heading and not as inline text.
    assert "\n\n### Section A" in out
    assert "\n\n### Section B" in out


@pytest.mark.p2
def test_dedupe_preserves_bullet_list_structure():
    """Each `- item` bullet must remain on its own line."""
    answer = (
        "Items follow:\n"
        "\n"
        "- First item description.\n"
        "- Second item description.\n"
        "- Third item description."
    )
    out = _dedupe_repetitive_sentences(answer)
    # Each bullet on its own line (not joined by spaces).
    assert "- First item description." in out
    assert "- Second item description." in out
    assert "- Third item description." in out
    # No bullet should be inline with another bullet's text.
    assert "description. - " not in out


@pytest.mark.p2
def test_dedupe_preserves_paragraph_separation():
    """Blank lines between paragraphs survive dedup."""
    answer = (
        "First paragraph sentence.\n"
        "\n"
        "Second paragraph sentence.\n"
        "\n"
        "Third paragraph sentence."
    )
    out = _dedupe_repetitive_sentences(answer)
    # Two consecutive newlines = blank line; preserved between paragraphs.
    assert "\n\n" in out
    assert out.count("\n\n") >= 2


@pytest.mark.p2
def test_dedupe_still_removes_repeated_within_line():
    """The original dedup behaviour: a substantial sentence (4+ words)
    repeated within the same line is collapsed. Short fragments (<4
    words) like `Hello world.` are exempt under P12 — multiple bullets
    legitimately share short citation suffixes."""
    answer = (
        "Pericardium six is located above the wrist crease. "
        "Pericardium six is located above the wrist crease. "
        "Goodbye."
    )
    out = _dedupe_repetitive_sentences(answer)
    # Second occurrence of the substantial sentence removed.
    assert out.count("Pericardium six is located") == 1
    assert "Goodbye." in out


@pytest.mark.p2
def test_dedupe_removes_repeated_across_lines():
    """A sentence repeated on a different line should still be deduped,
    so the dedup contract continues to hold globally — only newline
    structure is preserved."""
    answer = (
        "Acupuncture helps with carpal tunnel.\n"
        "\n"
        "Acupuncture helps with carpal tunnel.\n"
        "\n"
        "Different sentence here."
    )
    out = _dedupe_repetitive_sentences(answer)
    assert out.count("Acupuncture helps with carpal tunnel.") == 1
    assert "Different sentence here." in out


@pytest.mark.p2
def test_dedupe_empty_input_returns_empty():
    assert _dedupe_repetitive_sentences("") == ""


@pytest.mark.p2
def test_dedupe_preserves_citation_fragments_across_bullets():
    """P12 (2026-05-22): multiple bullets legitimately end with the same
    citation suffix like `(p. 496) Fig. 24.`. The sentence-level dedup
    used to drop the short fragments `(p.`, `496) Fig.`, `24.` after the
    first occurrence, truncating later bullets to `(p.`.

    Reproduction from the production answer dated 2026-05-22:
        - SHEN TONG ZHU YU TANG ... (p. 496) Fig. 24.   ← first, kept
        - FU YUAN HUO XUE TANG ... trauma (p.            ← truncated
        - QI LI SAN ... due to trauma (p.                ← truncated

    With the short-fragment gate (P12) the citation suffix passes
    through on every bullet."""
    answer = (
        "Herbal formulas for blood stasis include:\n"
        "\n"
        "- SHEN TONG ZHU YU TANG — Meridian Passage, relieves blood stasis (p. 496) Fig. 24.\n"
        "- FU YUAN HUO XUE TANG — Revive Health, indicated for trauma-induced stasis (p. 496) Fig. 24.\n"
        "- QI LI SAN — Seven-Thousandths Powder, for acute stasis (p. 496) Fig. 24."
    )
    out = _dedupe_repetitive_sentences(answer)
    # Every bullet keeps its full citation suffix.
    assert out.count("(p. 496)") == 3, (
        f"expected `(p. 496)` to appear 3 times (one per bullet); "
        f"got {out.count('(p. 496)')} in output:\n{out}"
    )
    assert out.count("Fig. 24.") == 3, (
        f"expected `Fig. 24.` to appear 3 times (one per bullet); "
        f"got {out.count('Fig. 24.')} in output:\n{out}"
    )
    # No bullet truncated to `(p.`.
    assert "remedy (p.\n" not in out
    assert "trauma (p.\n" not in out


@pytest.mark.p2
def test_dedupe_still_catches_whole_sentence_repetition():
    """The dedup contract for SUBSTANTIVE sentences (4+ words) still
    holds — only short fragments are exempt. A model echoing a 10-word
    sentence verbatim is still deduped."""
    answer = (
        "Acupuncture is supported by controlled trials for carpal tunnel syndrome. "
        "Acupuncture is supported by controlled trials for carpal tunnel syndrome. "
        "Pericardium 6 is located one and a half inches above the wrist crease."
    )
    out = _dedupe_repetitive_sentences(answer)
    assert out.count("Acupuncture is supported by controlled trials") == 1
    assert "Pericardium 6 is located" in out


@pytest.mark.p2
def test_dedupe_does_not_falsely_dedupe_due_to_shared_citation_suffix():
    """Two DIFFERENT substantive sentences that happen to end with the
    same `Fig. 24.` citation suffix must both be kept. The short-fragment
    gate ensures the shared citation doesn't poison the dedup `seen` map."""
    answer = (
        "Herb A relieves blood stasis in the meridians [ID:0]. Fig. 24. "
        "Herb B promotes circulation through the channels [ID:1]. Fig. 24."
    )
    out = _dedupe_repetitive_sentences(answer)
    assert "Herb A relieves blood stasis" in out
    assert "Herb B promotes circulation" in out
    assert out.count("Fig. 24.") == 2


@pytest.mark.p2
def test_dedupe_full_markdown_answer_structure_intact():
    """End-to-end regression: a structured carpal-tunnel-style answer
    keeps its headings, bullets, and section breaks after dedup."""
    answer = (
        "Carpal tunnel syndrome can be addressed through several approaches.\n"
        "\n"
        "### Acupuncture\n"
        "\n"
        "- **Pericardium 6** — located above the wrist crease [ID:0].\n"
        "- **Large Intestine 4** — Hegu point [ID:1].\n"
        "\n"
        "### Herbal Formulas\n"
        "\n"
        "- **Shen Tong Zhu Yu Tang** — Meridian Passage [ID:2].\n"
        "- **Fu Yuan Huo Xue Tang** — Revive Health [ID:3]."
    )
    out = _dedupe_repetitive_sentences(answer)
    # All structural markers survive.
    assert "### Acupuncture" in out
    assert "### Herbal Formulas" in out
    assert "- **Pericardium 6**" in out
    assert "- **Shen Tong Zhu Yu Tang**" in out
    # Blank line before each heading.
    assert "\n\n### Acupuncture" in out
    assert "\n\n### Herbal Formulas" in out
    # Bullets on their own lines.
    assert out.count("\n- ") >= 4
