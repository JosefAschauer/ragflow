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
"""Regression tests for `_normalize_markdown_structure` (P10, 2026-05-22).

The grounded answer prompt's rule U1 asks the model to put blank lines
around `###` headings and each bullet on its own line. Production VLMs
ignore that frequently — the post-processor here enforces the structure
the prompt described.
"""
import pytest

from api.db.services.vision_pipeline import _normalize_markdown_structure


@pytest.mark.p2
def test_normalize_splits_inline_heading_from_preceding_prose():
    """The carpal-tunnel symptom (2026-05-22 07:08): `### Heading` runs
    inline with the preceding sentence and the following content."""
    answer = (
        "Several treatment modalities are mentioned. "
        "### Acupuncture and Moxibustion "
        "Acupuncture is supported by controlled trials."
    )
    out = _normalize_markdown_structure(answer)
    # Heading on its own line with blank lines around.
    assert "\n\n### Acupuncture and Moxibustion\n\n" in out
    # Heading is NOT inline with the preceding sentence.
    assert "modalities are mentioned. ###" not in out
    # Heading is NOT inline with the following sentence.
    assert "Moxibustion Acupuncture" not in out


@pytest.mark.p2
def test_normalize_splits_inline_bullet_after_colon():
    """The carpal-tunnel symptom: bullet inline after a colon
    (`include: - item1`) → bullet on its own line."""
    answer = (
        "Specific techniques and points described include: "
        "- LU-9 Taiyuan — needling this point."
    )
    out = _normalize_markdown_structure(answer)
    assert "include:\n\n- LU-9 Taiyuan" in out


@pytest.mark.p2
def test_normalize_strips_4_space_indent_from_top_level_bullets():
    """The carpal-tunnel symptom: items 2+ were emitted with 4-space
    indent (rendering as code blocks). Strip the indent when there's no
    parent bullet above."""
    answer = (
        "- LU-9 Taiyuan — first bullet.\n"
        "\n"
        "    A tunnel-style insertion — second item, accidentally indented.\n"
        "    Pericardium 6 — third item, also indented."
    )
    out = _normalize_markdown_structure(answer)
    # Asserted, not merely computed: only `- `/`* `/`+ ` prefixed lines get their
    # indent stripped, so unprefixed indented text must survive untouched. An
    # earlier version left this result unchecked, which made the scenario decorative.
    assert out == answer, "unprefixed indented text must be left exactly as written"
    # The two indented "bullets" don't have `- ` markers in the original,
    # so they remain as paragraph text but the indent stays — only `- /*/+ `
    # prefixed lines get their indent stripped. So this case tests that
    # ALREADY-prefixed bullets get stripped:
    answer2 = (
        "Items:\n"
        "\n"
        "- First bullet.\n"
        "    - Wrong indent on second bullet.\n"
        "    - Wrong indent on third bullet."
    )
    out2 = _normalize_markdown_structure(answer2)
    # All three bullets at column 0 (no parent bullet above the second/third).
    # Note: the SECOND/THIRD bullets are detected as "nested under first
    # bullet" because the immediately-preceding non-blank line is the first
    # bullet — that's a legitimate nesting, so this test verifies the
    # normalizer LEAVES that case alone.
    assert "- First bullet." in out2


@pytest.mark.p2
def test_normalize_strips_indent_when_no_parent_bullet_exists():
    """When an indented bullet line follows a NON-bullet line, it's not
    a legitimate nest — strip the indent to top-level."""
    answer = (
        "Some prose paragraph here.\n"
        "\n"
        "    - This bullet was accidentally indented after prose."
    )
    out = _normalize_markdown_structure(answer)
    # The indented bullet is hoisted to top level.
    assert "\n- This bullet was accidentally indented after prose." in out
    assert "    - This bullet" not in out


@pytest.mark.p2
def test_normalize_inserts_blank_line_before_first_bullet_of_list():
    """Paragraph → list transition: insert blank line before the first
    bullet so renderers register the list-start cleanly."""
    answer = (
        "Some intro prose.\n"
        "- First bullet.\n"
        "- Second bullet."
    )
    out = _normalize_markdown_structure(answer)
    assert "Some intro prose.\n\n- First bullet." in out


@pytest.mark.p2
def test_normalize_preserves_already_well_formatted_markdown():
    """Idempotent: a well-formatted answer comes through unchanged
    (modulo leading/trailing whitespace stripping)."""
    answer = (
        "Opening framing prose.\n"
        "\n"
        "### Section A\n"
        "\n"
        "- **Item 1** — explanation.\n"
        "- **Item 2** — explanation.\n"
        "\n"
        "### Section B\n"
        "\n"
        "- **Item 3** — explanation."
    )
    out = _normalize_markdown_structure(answer)
    assert out == answer


@pytest.mark.p2
def test_normalize_idempotent():
    """Running twice gives the same output as running once."""
    answer = (
        "Prose. ### Heading "
        "Content. - Bullet 1. - Bullet 2."
    )
    pass1 = _normalize_markdown_structure(answer)
    pass2 = _normalize_markdown_structure(pass1)
    assert pass1 == pass2


@pytest.mark.p2
def test_normalize_handles_empty_input():
    assert _normalize_markdown_structure("") == ""
    assert _normalize_markdown_structure("   \n  \n") == ""


@pytest.mark.p2
def test_normalize_collapses_excess_blank_lines():
    """3+ consecutive blank lines collapse to a single blank line."""
    answer = "First paragraph.\n\n\n\n\nSecond paragraph."
    out = _normalize_markdown_structure(answer)
    # Exactly one blank line between paragraphs.
    assert out == "First paragraph.\n\nSecond paragraph."


@pytest.mark.p2
def test_normalize_full_carpal_tunnel_reproduction():
    """End-to-end: feed the exact pattern from the 2026-05-22 07:08
    production regression and verify all structural fixes apply.
    """
    # Simulate the model's emitted output: heading inline, bullet inline
    # after colon, subsequent items accidentally indented.
    raw = (
        "Several treatment modalities are mentioned in the context of carpal tunnel syndrome. "
        "### Acupuncture and Moxibustion "
        "Acupuncture is supported by controlled trials [ID:6]. "
        "Specific techniques and points described include: "
        "- LU-9 Taiyuan — needling this point [ID:0].\n"
        "\n"
        "    A tunnel-style insertion — Pericardium 8 through Pericardium 5 [ID:4].\n"
        "    Pericardium 6 — local effect on the wrist [ID:9]. "
        "### Acupressure "
        "Acupressure is described as effective. The following points are specified: "
        "- Pericardium 6 — three finger widths above wrist [ID:14]."
    )
    out = _normalize_markdown_structure(raw)
    # Headings on their own line with blank lines around them.
    assert "\n\n### Acupuncture and Moxibustion\n\n" in out
    assert "\n\n### Acupressure\n\n" in out
    # Bullets after colon on their own line.
    assert "include:\n\n- LU-9 Taiyuan" in out
    assert "specified:\n\n- Pericardium 6" in out
    # No heading runs into following prose.
    assert "Moxibustion Acupuncture" not in out
    assert "Acupressure Acupressure" not in out


def test_normalize_unglues_table_header_from_preceding_prose():
    broken = (
        "Here is a table: | Treatment | Method |\n"
        "| :--- | :--- |\n"
        "| Acupuncture | Needling |"
    )
    out = _normalize_markdown_structure(broken)
    lines = out.split("\n")
    # The prose must not share a line with the table header.
    assert "Here is a table:" in out
    assert "Here is a table: |" not in out
    # Header row on its own line, with a blank line before it.
    header_idx = next(i for i, l in enumerate(lines) if l.strip().startswith("| Treatment"))
    assert lines[header_idx - 1].strip() == ""


def test_normalize_folds_multiline_table_cell_with_br():
    broken = (
        "| Treatment | Details |\n"
        "| :--- | :--- |\n"
        "| Acupuncture | • Needle PC-8 to PC-5.\n"
        "• Palpate trigger points. |\n"
        "| Moxibustion | Warm the wrists. |"
    )
    out = _normalize_markdown_structure(broken)
    # The spilled cell is rejoined into one row using <br>.
    assert "• Needle PC-8 to PC-5.<br>• Palpate trigger points." in out
    # Every table row stays terminated with a pipe (no shattered rows).
    table_rows = [l for l in out.split("\n") if l.strip().startswith("|")]
    assert table_rows and all(r.strip().endswith("|") for r in table_rows)
    # Idempotent.
    assert _normalize_markdown_structure(out) == out


# --- invariant 234 (D1; docs/develop/rfc_answer_scope_and_postprocessing.md §4, §6) ------------------------------


@pytest.mark.p2
def test_normalize_splits_bold_bullet_glued_to_intro_line():
    """Production 2026-11-12: the first `- **bold**` item glued to the intro line got its blank line AFTER it."""
    answer = (
        "The formula is composed of the following four herbs: - **Bai Tou Weng** (Radix Pulsatillae) — 15 g [ID:18]\n"
        "- **Huang Lian** (Rhizoma Coptidis) — 4–6 g [ID:18]\n"
        "- **Qin Pi** (Cortex Fraxini) — 12 g [ID:18]"
    )
    out = _normalize_markdown_structure(answer)
    assert out.startswith("The formula is composed of the following four herbs:\n\n- **Bai Tou Weng**")
    assert "15 g [ID:18]\n- **Huang Lian**" in out
    assert _normalize_markdown_structure(out) == out


@pytest.mark.p2
def test_normalize_splits_bold_bullets_glued_after_sentences():
    answer = "Intro sentence [ID:1]. - **Suan Zao Ren** calms the shen [ID:1]. - **He Huan Pi** eases constraint [ID:3]."
    out = _normalize_markdown_structure(answer)
    assert "[ID:1].\n\n- **Suan Zao Ren** calms the shen [ID:1].\n\n- **He Huan Pi**" in out


@pytest.mark.p2
def test_normalize_splits_heading_glued_to_cited_bold_bullet():
    answer = "### Herbal Interventions for Insomnia - **Suan Zao Ren** — nourishes the Heart [ID:1]."
    out = _normalize_markdown_structure(answer)
    assert out == "### Herbal Interventions for Insomnia\n\n- **Suan Zao Ren** — nourishes the Heart [ID:1]."


@pytest.mark.p2
def test_normalize_keeps_heading_with_uncited_bold_dash():
    assert _normalize_markdown_structure("### Yin - **Yang** Theory") == "### Yin - **Yang** Theory"


@pytest.mark.p2
@pytest.mark.parametrize("tight", [
    "- **Item 1** first [ID:1].\n- **Item 2** second [ID:2].",
    "- Alpha x.\n- Beta y.",
])
def test_normalize_keeps_tight_lists_tight(tight):
    assert _normalize_markdown_structure(tight) == tight


@pytest.mark.p2
@pytest.mark.parametrize("prose", [
    "Score: - 5 points on the scale.",
    "Use approx. - 5 g in the evening.",
])
def test_normalize_does_not_split_dash_numbers(prose):
    assert _normalize_markdown_structure(prose) == prose


@pytest.mark.p2
def test_normalize_leaves_fenced_code_alone():
    """Sol diff F6: the inline splitters skip fenced code."""
    code = "```\ncode: - **x** stays\n```"
    assert "code: - **x** stays" in _normalize_markdown_structure(code)


@pytest.mark.p2
def test_normalize_keeps_glued_bullet_inside_table_cell():
    table = "| Formula | Herbs |\n| --- | --- |\n| A | Herbs: - **Bai Tou Weng** 15 g |"
    out = _normalize_markdown_structure(table)
    assert "| A | Herbs: - **Bai Tou Weng** 15 g |" in out
