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
"""Invariant 231, slice S-B (B2b-1): sizing by unit, the unit locator and its cost, stored text, the fallback per
position run, the per-member block split and the single call's reserved last slot (plan §4.4c rows D*, S1, T*, M1,
L*, P*, F*, B1, R6*). No production caller yet (B2b-2 wires them); every default keeps today's output.
One pin per row; each names the mutation it kills."""
import hashlib
import logging
import re

import pytest

import api.db.services.grounding_fragments as gf
from api.db.services import vision_pipeline as vp
from api.db.services.evidence_units import EvidenceUnit
from common.token_utils import num_tokens_from_string
from rag.prompts.generator import PROMPT_JINJA_ENV, VISION_MULTIMODAL_GROUNDING_PROMPT, _split_evidence_units
from test.benchmark.eu_harness import checks

pytestmark = pytest.mark.p1


def unit(uid, *indices, rank=0, score=None):
    return EvidenceUnit(id=uid, kind="selected" if len(indices) > 1 else "singleton", indices=tuple(indices),
                        member_ids=tuple(f"c{i}" for i in indices), expected_ids=(), rank=rank, score=score,
                        scored=score is not None)


# --- D: G4 text-share divisors -----------------------------------------------------------------------------------


def _today_shares(*, prompt_chunk_count, text_only_count, shared_token_budget, include_main_locator):
    """A frozen copy of `_mixed_locator_token_budgets` at `ce793f873`."""
    if shared_token_budget is None:
        return None, None, None
    budget = max(0, int(shared_token_budget))
    if budget <= 0 or text_only_count <= 0:
        return budget, 0, 0
    text_only_count = max(0, int(text_only_count))
    prompt_chunk_count = max(1, int(prompt_chunk_count))
    if not include_main_locator:
        return 0, budget, (budget + text_only_count - 1) // text_only_count
    text_budget = min(budget, max(0, (budget * text_only_count + prompt_chunk_count - 1) // prompt_chunk_count))
    per = (text_budget + text_only_count - 1) // text_only_count if text_budget > 0 else 0
    return max(0, budget - text_budget), text_budget, per


def test_text_shares_divide_by_units_when_given():
    """D1: a 3-member text-only group and one image singleton are chunk counts (4, 3) and unit counts (2, 1); with the
    unit counts the shares are the arithmetic over (2, 1). Mutation: keep `text_only_count` when the unit count is
    given → the per-block share differs → fails."""
    got = vp._mixed_locator_token_budgets(prompt_chunk_count=4, text_only_count=3, shared_token_budget=1000,
                                          include_main_locator=True, prompt_unit_count=2, text_only_unit_count=1)
    assert got == (500, 500, 500)
    assert got != vp._mixed_locator_token_budgets(prompt_chunk_count=4, text_only_count=3, shared_token_budget=1000,
                                                  include_main_locator=True)


def test_text_shares_without_unit_counts_are_todays():
    """D2: without unit counts the helper is today's, over a grid. Mutation: default the unit counts to 1 → fails."""
    for budget in (None, 0, 1, 7, 1000, 4096):
        for chunks in (0, 1, 2, 5):
            for text_only in (0, 1, 3, 5):
                for main in (True, False):
                    kw = dict(prompt_chunk_count=chunks, text_only_count=text_only, shared_token_budget=budget,
                              include_main_locator=main)
                    assert vp._mixed_locator_token_budgets(**kw) == _today_shares(**kw), kw


def test_two_image_members_reserve_2_divisor_1_spec_budget_their_specs():
    """D3 (P14, RFC F3): two image-bearing members of one unit reserve 2 image slots (members, invariant 196); for the
    G4 shares that unit counts once. Beside a text-only singleton: units (2, 1), members (3, 1). Mutations: count units
    for the reservation → 1 slot → fails; divide the shares by members → the text share is 300, not 450 → fails."""
    reservation = vp._multimodal_locator_text_budget("qa", prompt_chunk_count=3, pages_per_chunk=[1, 1, 1],
                                                     image_eligible_chunk_count=2)
    assert reservation.protected_image_slots == 2
    by_unit = vp._mixed_locator_token_budgets(prompt_chunk_count=3, text_only_count=1, shared_token_budget=900,
                                              include_main_locator=True, prompt_unit_count=2, text_only_unit_count=1)
    by_member = vp._mixed_locator_token_budgets(prompt_chunk_count=3, text_only_count=1, shared_token_budget=900,
                                                include_main_locator=True)
    assert by_unit == (450, 450, 450) and by_member == (600, 300, 300)


def test_one_unit_count_without_the_other_is_refused():
    """D4: the two unit counts come together. Mutation: accept one alone → no error → fails."""
    with pytest.raises(ValueError):
        vp._mixed_locator_token_budgets(prompt_chunk_count=3, text_only_count=1, shared_token_budget=900,
                                        include_main_locator=True, prompt_unit_count=2)


# --- S1: G6a relevance sizing ------------------------------------------------------------------------------------


def test_relevance_sizing_over_units_scored_only_unscored_qualify_ceiling_clamps():
    """S1 (P25): three high-score members of one group and two singletons. Over units the group counts once; over
    chunks (units=None, today) each member counts. Mutation: size over the member chunks when units are given → 4 →
    fails."""
    chunks = [{"similarity": 0.9}, {"similarity": 0.9}, {"similarity": 0.9}, {"similarity": 0.2},
              {"similarity": 0.85}]
    units = [unit("g", 0, 1, 2, score=0.9), unit("s3", 3, rank=1, score=0.2), unit("s4", 4, rank=2, score=0.85)]
    assert vp.relevance_sized_region_budget(chunks, ceiling=25, min_relative=0.5, units=units) == 2
    assert vp.relevance_sized_region_budget(chunks, ceiling=25, min_relative=0.5) == 4
    unscored = units + [unit("u", 5, rank=3)]
    assert vp.relevance_sized_region_budget(chunks, ceiling=25, min_relative=0.5, units=unscored) == 3
    assert vp.relevance_sized_region_budget(chunks, ceiling=1, min_relative=0.5, units=unscored) == 1


# --- T: byte-faithful interval text ------------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "First paragraph here.\n\nSecond paragraph.",            # paragraphs
    "A b. A b. C d.",                                       # sentences, one repeated
    "line one\nline two\n  line three",                     # lines
    "one block without a stop",                             # a single block
    "Same.\n\nSame.\n\nOther. Same.",                       # repeats across paragraphs and sentences
])
def test_position_spans_recover_every_piece_in_order(text):
    """T1: every splitter path's pieces are found at increasing offsets, repeats included. Mutation: search from 0
    instead of the cursor → the repeated piece maps to the first → offsets not increasing → fails."""
    text = text.strip()
    positions = _split_evidence_units(text)
    spans = gf.position_spans(text, positions)
    assert [text[a:b] for a, b in spans] == positions
    assert all(spans[k][1] <= spans[k + 1][0] for k in range(len(spans) - 1))


def _plan(texts, budget=1000, cost=gf.default_locator_cost, units=None, specs=()):
    units = units or [unit(f"u{m}", m, rank=m) for m in texts]
    return gf.cut_fragments(units, list(specs), 4, budget, member_text=texts, locator_cost=cost)


def test_render_is_the_stored_slice_with_breaks():
    """T2: an interval renders as the stored text from its first position's start to its last's end, so a paragraph
    break between positions stays. Mutation: join the positions with a space → fails."""
    text = "One. Two.\n\nThree."
    plan = _plan({0: text})
    assert plan.positions[0] == ["One.", "Two.", "Three."]
    assert gf.fragment_text_items([(0, (0, 3))], plan) == [(0, text)]
    assert gf.fragment_text_items([(0, (1, 3))], plan) == [(0, "Two.\n\nThree.")]


def test_position_not_in_text_raises():
    """T3: a position the text does not hold is a bug, raised. Mutation: return an empty span → no error → fails."""
    with pytest.raises(ValueError):
        gf.position_spans("abc", ["x"])


# --- M1: the stored-text accessor --------------------------------------------------------------------------------


def test_member_stored_text_prefers_content_with_weight_and_strips():
    """M1: `member_stored_text` is what `_fallback_evidence_blocks` renders. Mutation: prefer `content` → fails."""
    chunk = {"content_with_weight": "  stored  ", "content": "other"}
    assert vp.member_stored_text(chunk) == "stored"
    assert vp.member_stored_text({"content": " c "}) == "c"
    assert vp.member_stored_text({}) == ""
    assert vp._fallback_evidence_blocks([0], [dict(chunk, page_num_int=[3], img_id="p")]).endswith(" stored")


# --- L: the unit locator -----------------------------------------------------------------------------------------


GROUP_ITEMS = [(4, "Figure 2 shows the root."), (5, "The root is warm.\n\nIt is sweet."), (6, "A note.")]
GROUP_KW = dict(unit_of={4: "g1", 5: "g1", 6: "g1"},
                meta={"g1": {"title": "Dang Gui", "number": "2.1", "pages": [193, 194]}},
                member_page={4: 193, 5: 194, 6: None}, text_only={5})


def test_unit_locator_format_and_harness_parse():
    """L1: one header, then each member's block (page member, text-only member, member with no page) with its stored
    text; the harness finds every position inside the member's own block under its unit. Mutation: drop the unit
    header → the harness reads the regions outside any unit → fails."""
    rendered = vp.render_unit_locator(GROUP_ITEMS, **GROUP_KW)
    assert rendered == (
        "[Section unit g1 | Dang Gui (2.1) | pages 193, 194]\n\n"
        "[Region 4 | page 193]\nFigure 2 shows the root.\n\n"
        "[Region 5 | text-only]\nThe root is warm.\n\nIt is sweet.\n\n"
        "[Region 6]\nA note.")
    for m, text in GROUP_ITEMS:
        for piece in _split_evidence_units(text):
            assert checks.position_covered(rendered, "g1", m, piece), (m, piece)


def test_unit_locator_two_units_headers_once_in_rank_order_members_in_flow_order():
    """L2: a packed call: each unit's header once, units in first-appearance (rank) order, members in item order.
    Mutation: order the units by id → `a` before `z` → fails."""
    items = [(0, "Zed one."), (1, "Zed two."), (2, "Alpha.")]
    rendered = vp.render_unit_locator(items, unit_of={0: "z", 1: "z", 2: "a"}, meta={}, member_page={},
                                      text_only={0, 1, 2})
    headers = re.findall(r"(?m)^\[(Section unit \S+|Region \d+)", rendered)
    assert headers == ["Section unit z]", "Region 0", "Region 1", "Section unit a]", "Region 2"]
    assert "\n\n------\n\n[Section unit a]" in rendered


def test_unit_locator_cost_is_the_rendered_token_count():
    """L3: the cost is the token count of the rendered locator, headers included; with it a member fits a call at
    exactly that budget and not at one less. Mutation: price the member text without the headers → the one-over
    budget still holds the whole member → fails."""
    kw = dict(unit_of={0: "u0"}, meta={"u0": {"title": "Section title words", "pages": [7]}}, member_page={0: 7},
              text_only={0})
    cost = vp.unit_locator_cost(**kw)
    text = "Alpha beta gamma. Delta epsilon zeta.\n\nEta theta."
    assert cost([(0, text)]) == num_tokens_from_string(vp.render_unit_locator([(0, text)], **kw))
    exact = cost([(0, text)])
    fits = _plan({0: text}, budget=exact, cost=cost, units=[unit("u0", 0)])
    over = _plan({0: text}, budget=exact - 1, cost=cost, units=[unit("u0", 0)])
    assert [f.text for f in fits.fragments] == [((0, (0, 3)),)]
    assert [f.text for f in over.fragments] != [((0, (0, 3)),)]


def test_unit_header_title_number_pages_and_absent_fields():
    """L4: pages as given (reading order, not sorted); no title or number → no segment. Mutation: sort the pages →
    fails."""
    one = vp.render_unit_locator([(0, "x")], unit_of={0: "u"}, meta={"u": {"pages": [5, 4]}}, member_page={0: 5},
                                 text_only=set())
    assert one.splitlines()[0] == "[Section unit u | pages 5, 4]"
    bare = vp.render_unit_locator([(0, "x")], unit_of={0: "u"}, meta={}, member_page={}, text_only=set())
    assert bare.splitlines()[0] == "[Section unit u]"


def test_singleton_unit_renders_its_own_header():
    """L5 (O2): a singleton is rendered under its own header, so the harness's unit key finds it. Mutation: headers
    for groups only → no header → the harness check fails."""
    rendered = vp.render_unit_locator([(3, "Solo text.")], unit_of={3: "chunk-3"}, meta={}, member_page={3: 2},
                                      text_only=set())
    assert rendered.startswith("[Section unit chunk-3]\n")
    assert checks.position_covered(rendered, "chunk-3", 3, "Solo text.")


def test_unit_locator_headers_start_lines_and_body_literals_do_not_split():
    """L6 (review F1): header literals inside a member's stored text mid-line stay in that member's block. Mutation:
    unanchor the harness header regex → the body's `[Region 9]` opens a block → the member loses the text → fails."""
    text = "See [Region 9] and [Section unit X] in the margin."
    rendered = vp.render_unit_locator([(1, text)], unit_of={1: "u"}, meta={}, member_page={}, text_only={1})
    assert all(line.startswith(("[Section unit", "[Region")) for line in rendered.splitlines() if line.startswith("["))
    assert checks.position_covered(rendered, "u", 1, text)


# --- P: the grounder-prompt rule ---------------------------------------------------------------------------------


_RULE = re.compile(r"\{% if unit_locator %\}.*?\{% endif %\}", re.S)
# sha256 of the render of `vision_multimodal_grounding.md` at `ce793f873` (before B2b-1) with the kwargs below.
_RENDER_BEFORE_B2B1 = {False: "115201814bca4dc8b476d466916fef530e18853386f5f6435119b8dfab7aaed2",
                       True: "12e9becf14e714e92157d22a1b097f9c57f12150869484a72e59f8b6ef0888fb"}


@pytest.mark.parametrize("text_only_call", [False, True])
def test_grounder_prompt_without_unit_locator_is_todays(text_only_call):
    """P1: without `unit_locator` the grounder prompt renders byte for byte as it did before B2b-1 (a frozen hash;
    sol diff review: a self-referential witness would follow any edit outside the conditional), and as the source
    with the rule excised. Mutation: put the rule outside the conditional → fails."""
    kw = dict(mode="qa", question="q", evidence_summary="s", locator_text="l", text_only_call=text_only_call)
    assert len(_RULE.findall(VISION_MULTIMODAL_GROUNDING_PROMPT)) == 1
    excised = _RULE.sub("", VISION_MULTIMODAL_GROUNDING_PROMPT)
    rendered = PROMPT_JINJA_ENV.from_string(VISION_MULTIMODAL_GROUNDING_PROMPT).render(**kw)
    assert hashlib.sha256(rendered.encode()).hexdigest() == _RENDER_BEFORE_B2B1[text_only_call]
    assert rendered == PROMPT_JINJA_ENV.from_string(excised).render(**kw)
    assert "Section unit" not in rendered


def test_grounder_prompt_unit_rule_present_when_set():
    """P2: with `unit_locator` the section-unit rule is in the prompt. Mutation: drop the rule → fails."""
    rendered = PROMPT_JINJA_ENV.from_string(VISION_MULTIMODAL_GROUNDING_PROMPT).render(
        mode="qa", question="q", evidence_summary="s", locator_text="l", unit_locator=True)
    assert "[Section unit U | ...]" in rendered and "never copy it into your output" in rendered


# --- F: the fallback per position run ----------------------------------------------------------------------------


def _fallback_fixture():
    chunks = [{"content_with_weight": "Prose one. Prose two.\n\nProse three."},
              {"content_with_weight": "Fig caption.\n\nFig body.", "img_id": "p", "page_num_int": [12],
               "doc_type_kwd": "figure"}]
    texts = {m: vp.member_stored_text(c) for m, c in enumerate(chunks)}
    spans = {m: gf.position_spans(t, _split_evidence_units(t)) for m, t in texts.items()}
    return chunks, texts, spans


def test_fallback_full_run_equals_fallback_evidence_blocks():
    """F1: a run over all of a member's positions is today's fallback block for that member (text-only and page
    members). Mutation: build the run text by joining the positions with a space → fails."""
    chunks, texts, spans = _fallback_fixture()
    text_only = vp._text_only_chunk_indices(chunks)
    out = vp.fallback_run_blocks([(0, (0, 3)), (1, (0, 2))], chunks, member_text=texts, spans=spans,
                                 text_only=text_only)
    assert out[0] == [vp._fallback_evidence_blocks([0], chunks)]
    assert out[1] == [vp._fallback_evidence_blocks([1], chunks)]


def test_fallback_partial_runs_are_stored_slices_one_block_each():
    """F2: two runs of one member are two blocks under that member's key, both headed with its index, each the stored
    slice; the merge groups them under that index. Mutation: merge the runs into one block → fails."""
    chunks, texts, spans = _fallback_fixture()
    out = vp.fallback_run_blocks([(0, (0, 1)), (0, (2, 3))], chunks, member_text=texts, spans=spans,
                                 text_only=[0])
    assert out == {0: ["[Evidence 0, Text 1 | Identifier: NOT_APPLICABLE] Prose one.",
                       "[Evidence 0, Text 1 | Identifier: NOT_APPLICABLE] Prose three."]}
    merged, duplicates = vp._merge_grounded_parts(out[0])
    assert merged == "\n\n".join(out[0]) and duplicates == 0


def test_fallback_header_class_from_the_passed_text_only_set():
    """F3: a prose member that is not text-only in the turn (a U-P page spec) gets the page header the grounder saw.
    Mutation: recompute the text-only set from the chunks → `Text 1` → fails."""
    chunks = [{"content_with_weight": "Prose.", "page_num_int": [4]}]
    spans = {0: [(0, 6)]}
    assert vp._text_only_chunk_indices(chunks) == [0]
    out = vp.fallback_run_blocks([(0, (0, 1))], chunks, member_text={0: "Prose."}, spans=spans, text_only=[])
    assert out == {0: ["[Evidence 0, Page 4 | Identifier: NOT_APPLICABLE] Prose."]}


# --- B1: the per-member block split ------------------------------------------------------------------------------


def test_split_indexed_blocks_cells(caplog):
    """B1: two indices → two keys; a repeated index joined by a blank line, an exact repeat kept once; text before
    the first header dropped and warned; no header → {}. Mutation: key the blocks by order → fails."""
    a = "[Evidence 3, Page 2 | Identifier: NOT_APPLICABLE] alpha"
    b = "[Evidence 1, Text 1 | Identifier: MISSING] beta\n\nmore beta"
    c = "[Evidence 3, Page 2 | Identifier: NOT_APPLICABLE] gamma"
    with caplog.at_level(logging.WARNING):
        out = vp.split_indexed_blocks(f"stray\n{a}\n\n{b}\n\n{c}\n\n{a}")
    assert out == {3: f"{a}\n\n{c}", 1: b}
    assert "outside any evidence block" in caplog.text
    assert vp.split_indexed_blocks("no header here") == {}


# --- R6: the single call's reserved last slot --------------------------------------------------------------------


def _spec(kind, member, page, **extra):
    return dict({"kind": kind, "image_id": f"{kind}-{member}-{page}", "page_num": page, "unit_id": "U",
                 "members": [member]}, **extra)


R6_UNITS = [unit("U", 0, 1)]


@pytest.mark.parametrize("crop_kind", ["page-crop", "stored"])
def test_single_call_last_slot_takes_the_ordinary_crop(crop_kind):
    """R6a: one slot left, the next spec is a page with its ordinary crop → the crop takes the slot. Mutation: a bare
    prefix → the page is admitted and the crop not → fails."""
    specs = [_spec("page", 0, 1), _spec(crop_kind, 0, 1), _spec("page", 1, 2), _spec(crop_kind, 1, 2)]
    admitted, partial, _ = vp.admit_units_single_call(specs, R6_UNITS, max_images=3)
    assert admitted == [specs[0], specs[1], specs[3]] and partial == "U"


def test_single_call_last_slot_keeps_the_page_before_a_grounded_crop():
    """R6b: a grounded crop never takes its page's slot (invariant 207). Mutation: ignore `grounded` → fails."""
    specs = [_spec("page", 0, 1), _spec("page-crop", 0, 1), _spec("page", 1, 2),
             _spec("page-crop", 1, 2, grounded=True)]
    admitted, _, _ = vp.admit_units_single_call(specs, R6_UNITS, max_images=3)
    assert admitted == specs[:3]


def test_single_call_two_slots_admit_page_and_crop():
    """R6c: two slots left in a partial unit admit the page and its crop; the spec after the cut is a crop, but the
    last admitted spec is not its page. Mutation: swap whenever the spec after the cut is a crop → the admitted crop
    is replaced → fails."""
    specs = [_spec("page", 0, 1), _spec("page-crop", 0, 1), _spec("page", 1, 2), _spec("page-crop", 1, 2),
             _spec("stored", 1, 2)]
    admitted, partial, _ = vp.admit_units_single_call(specs, R6_UNITS, max_images=4)
    assert admitted == specs[:4] and partial == "U"


@pytest.mark.parametrize("crop", [_spec("page-crop", 1, 3), _spec("page-crop", 0, 2)],
                         ids=["equal-members-other-page", "other-member-same-page"])
def test_single_call_last_slot_page_when_the_crop_does_not_pair(crop):
    """R6d (review F4): a crop that is not the page's own (another page, or another member's) does not take its slot.
    Mutations: drop the `page_num` test → the first cell admits the crop → fails; drop the `members` test → the
    second does → fails."""
    specs = [_spec("page", 0, 1), _spec("page-crop", 0, 1), _spec("page", 1, 2), crop]
    admitted, _, _ = vp.admit_units_single_call(specs, R6_UNITS, max_images=3)
    assert admitted == specs[:3]
