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
"""Invariant 201 (amends 162 (b)): a bookmark anchors to a heading UNIT — a tag-matched Docling block of a stored
chunk, or the whole chunk when it has none — keyed (page, flow_ord); segments are bounded by unit positions, a
chunk is a member when its unit interval intersects the segment, and a ranked chunk owns the SPAN of the
segments it intersects. Pure functions, dict fixtures shaped like stored rows with `source_blocks_json`."""
import json

from rag.utils.sections import (
    HeadingUnit,
    align_page_anchors,
    anchor_of,
    chunk_interval,
    chunk_pages,
    chunk_units,
    owning_span,
    section_members,
)


def blocks_json(blocks):
    """(page, flow, text[, layout[, matched_by_tag]]) tuples → the stored `source_blocks_json` blob."""
    out = []
    for i, b in enumerate(blocks):
        page, flow, text = b[0], b[1], b[2]
        layout = b[3] if len(b) > 3 else "text"
        tag = b[4] if len(b) > 4 else True
        out.append({"id": f"block-{i}", "text": text, "layout": layout, "positions": [[page, 0, 100, 10 * i, 10 * i + 5]],
                    "flow_ord": flow, "matched_by_tag": tag})
    return json.dumps(out)


def ck(cid, pages, ordinal, text, blocks=None, **extra):
    pages = pages if isinstance(pages, list) else [pages]
    chunk = {"chunk_id": cid, "doc_id": "d", "page_num_int": pages,
             "chunk_order_int": None if ordinal is None else str(ordinal), "content_with_weight": text, **extra}
    if blocks is not None:
        chunk["source_blocks_json"] = blocks_json(blocks)
    return chunk


def node(o, title, depth, page):
    return {"ord": o, "title": title, "depth": depth, "page": page}


def by_page(*chunks):
    pages = {}
    for c in chunks:
        for p in chunk_pages(c):
            pages.setdefault(p, []).append(c)
    return pages


def pos(unit):
    return (unit.page, unit.flow)


# A 512-token-merged book: headings live INSIDE body chunks (the TCM shape). Reading order on pages 10-11:
#   m1 [10]:    Intro(100) | text | Analysis(103) | body a
#   img [10]:   a figure point chunk at flow 102 (no blocks), interleaved in m1's flow range
#   m2 [10,11]: more a (105) | Commentary(106) | body b | Dosage(108, page 11) | body c
#   m3 [11]:    body c2 (110) | Notes(111) | notes body
NODES = [node(0, "Intro", 1, 10), node(1, "Analysis", 2, 10), node(2, "Commentary", 2, 10), node(3, "Dosage", 2, 11),
         node(4, "Notes", 2, 11)]
M1 = ck("m1", 10, 100, "\nIntro\nSome text\nAnalysis\nbody a",
        blocks=[(10, 100, "Intro", "section_header"), (10, 101, "Some text"), (10, 103, "Analysis", "section_header"), (10, 104, "body a")])
IMG = ck("img", 10, 102, "", doc_type_kwd="image")
M2 = ck("m2", [10, 11], 105, "\nmore a\nCommentary\nbody b\nDosage\nbody c",
        blocks=[(10, 105, "more a"), (10, 106, "Commentary", "section_header"), (10, 107, "body b"),
                (11, 108, "Dosage", "section_header"), (11, 109, "body c")])
M3 = ck("m3", 11, 110, "\nbody c2\nNotes\nnotes body",
        blocks=[(11, 110, "body c2"), (11, 111, "Notes", "section_header"), (11, 112, "notes body")])
PAGES = by_page(M1, IMG, M2, M3)


def test_chunk_units_are_tagged_blocks_or_the_whole_chunk():
    units = chunk_units(M2)
    assert [pos(u) for u in units] == [(10, 105), (10, 106), (10, 107), (11, 108), (11, 109)]
    assert units[1].text == "Commentary" and units[1].chunk is M2
    (whole,) = chunk_units(IMG)
    assert isinstance(whole, HeadingUnit) and pos(whole) == (10, 102) and whole.text == ""
    assert chunk_interval(M2) == ((10, 105), (11, 109)) and chunk_interval(IMG) == ((10, 102), (10, 102))
    assert chunk_pages(ck("x", [3, 3, 4, 3], 1, "")) == [3, 4]
    assert chunk_pages({"positions": [[7, 0, 1, 0, 1], [8, 0, 1, 0, 1]]}) == [7, 8]


def test_a_heading_block_inside_a_merged_chunk_anchors():
    # B3-2: the bookmark anchors to the block, not to a whole chunk; the figure point chunk is owned by Intro
    analysis = anchor_of(NODES, 1, PAGES)
    assert analysis.chunk is M1 and pos(analysis) == (10, 103) and analysis.text == "Analysis"
    assert pos(anchor_of(NODES, 3, PAGES)) == (11, 108)                   # a block on the chunk's SECOND page
    assert owning_span(NODES, IMG, PAGES) == (0, 0)
    assert owning_span(NODES, M1, PAGES) == (0, 1)                          # Intro..Analysis both start inside m1


def test_a_segment_inside_one_chunk_resolves_with_that_member():
    # B3-6: Commentary → Dosage lies entirely inside m2
    section = section_members("d", NODES, 2, PAGES, whole_section=False)
    assert section.status == "resolved" and section.member_ids == ["m2"]
    assert section.span == (2, 2) and section.end_ord == 3
    # S7-14: m2 straddles Analysis/Commentary and Dosage/Notes too — it is a member of each
    assert section_members("d", NODES, 1, PAGES, whole_section=False).member_ids == ["m1", "m2"]
    assert section_members("d", NODES, 3, PAGES, whole_section=False).member_ids == ["m2", "m3"]
    assert section_members("d", NODES, 0, PAGES, whole_section=False).member_ids == ["m1", "img"]


def test_owning_span_covers_every_segment_the_chunk_intersects():
    # S7-15: m2 holds the tail of Analysis, all of Commentary and the head of Dosage → span Analysis..Dosage
    assert owning_span(NODES, M2, PAGES) == (1, 3)
    section = section_members("d", NODES, 1, PAGES, whole_section=False, last_index=3)
    assert section.status == "resolved" and section.member_ids == ["m1", "m2", "m3"]   # m3: Dosage's continuation
    assert section.span == (1, 3) and section.end_ord == 4
    assert owning_span(NODES, M3, PAGES) == (3, 4)


def test_an_unanchored_bookmark_before_the_chunk_start_makes_the_span_unresolved():
    # S7-26: "Missing" (no heading unit anywhere) sits between Analysis and m2's start: Analysis's segment ends
    # somewhere unknown before m2, so m2 cannot be owned by Analysis — never a guess
    nodes = NODES[:2] + [node(5, "Missing", 2, 10)] + NODES[2:]
    assert owning_span(nodes, M2, PAGES) == (1, 4)                          # the walk skips the unanchored bookmark ...
    section = section_members("d", nodes, 1, PAGES, whole_section=False, last_index=4)
    assert section.status == "unresolved:unanchored" and section.members == []   # ... and the start side rejects it
    # the single-segment form is unresolved for the same reason (today's rule)
    assert section_members("d", nodes, 1, PAGES, whole_section=False).status == "unresolved:unanchored"


def test_sibling_heading_blocks_pair_in_flow_order():
    # B3-4: two "Preparation" bookmarks on page 12 — blocks in ONE chunk, then in TWO chunks, then a count mismatch
    nodes = [node(0, "Powders", 2, 12), node(1, "Preparation", 3, 12), node(2, "Applications", 3, 12),
             node(3, "Preparation", 3, 12)]
    one = ck("s1", 12, 200, "", blocks=[(12, 200, "Powders"), (12, 201, "Preparation"), (12, 202, "x"),
                                         (12, 203, "Applications"), (12, 204, "y"), (12, 205, "Preparation")])
    anchors = align_page_anchors(nodes, [one])
    assert {o: pos(u) for o, u in anchors.items()} == {0: (12, 200), 1: (12, 201), 2: (12, 203), 3: (12, 205)}
    two_a = ck("s1", 12, 200, "", blocks=[(12, 200, "Powders"), (12, 201, "Preparation"), (12, 202, "x")])
    two_b = ck("s2", 12, 203, "", blocks=[(12, 203, "Applications"), (12, 204, "y"), (12, 205, "Preparation")])
    anchors = align_page_anchors(nodes, [two_b, two_a])                      # store order is not reading order
    assert {o: (u.chunk["chunk_id"], pos(u)) for o, u in anchors.items()} == {
        0: ("s1", (12, 200)), 1: ("s1", (12, 201)), 2: ("s2", (12, 203)), 3: ("s2", (12, 205))}
    short = ck("s1", 12, 200, "", blocks=[(12, 200, "Powders"), (12, 201, "Preparation"), (12, 203, "Applications")])
    anchors = align_page_anchors(nodes, [short])
    assert set(anchors) == {0, 1, 2} and pos(anchors[1]) == (12, 201)       # the bookmark without a unit stays unanchored


def test_an_overlapping_copy_of_a_block_is_not_a_second_candidate():
    # B3-5: merge overlap attaches the same block (page, flow) to two adjacent chunks → the earliest holder owns it
    nodes = [node(0, "Preparation", 3, 12)]
    early = ck("e", 12, 199, "", blocks=[(12, 199, "lead"), (12, 200, "Preparation")])
    late = ck("l", 12, 200, "", blocks=[(12, 200, "Preparation"), (12, 201, "body")])
    anchors = align_page_anchors(nodes, [late, early])
    assert anchors[0].chunk is early and pos(anchors[0]) == (12, 200)
    assert align_page_anchors(nodes, [early, late])[0].chunk is early


def test_a_title_inside_a_block_text_is_not_a_unit():
    # B3-7: the title appears inside a block's text — no unit has the title's whole text → unanchored, no search
    nodes = [node(0, "Analysis", 2, 10)]
    chunk = ck("m", 10, 100, "\nAnalysis of the formula follows", blocks=[(10, 100, "Analysis of the formula follows")])
    assert align_page_anchors(nodes, [chunk]) == {}
    assert owning_span(nodes, chunk, by_page(chunk)) is None


def test_flow_ordinals_are_keyed_by_page():
    # S7-10: flow_ord restarts per parse task; a page-1 unit must not serve a page-2 bookmark, whatever its flow
    nodes = [node(0, "Alpha", 1, 1), node(1, "Alpha", 1, 2)]
    c1 = ck("c1", [1, 2], 7, "", blocks=[(1, 7, "Alpha"), (2, 8, "body")])
    c2 = ck("c2", 2, 7, "", blocks=[(2, 7, "Other")])
    pages = by_page(c1, c2)
    assert pos(anchor_of(nodes, 0, pages)) == (1, 7)
    assert anchor_of(nodes, 1, pages) is None


def test_no_layout_filter():
    # S7-12: a block Docling labelled `text` whose whole text is the title anchors like a section_header
    nodes = [node(0, "Commentary", 2, 10)]
    chunk = ck("m", 10, 100, "", blocks=[(10, 100, "body"), (10, 101, "Commentary", "text"), (10, 102, "more")])
    assert pos(align_page_anchors(nodes, [chunk])[0]) == (10, 101)


def test_a_substring_matched_block_is_not_a_unit():
    # S7-13: a block attached by substring (matched_by_tag false) has a non-contiguous flow_ord → no unit
    nodes = [node(0, "Commentary", 2, 10)]
    chunk = ck("m", 10, 100, "", blocks=[(10, 100, "body"), (10, 300, "Commentary", "section_header", False)])
    assert [pos(u) for u in chunk_units(chunk)] == [(10, 100)]
    assert align_page_anchors(nodes, [chunk]) == {}


def test_a_row_without_an_ordinal_has_no_block_units():
    # S7-22: a child-split row clones the parent's blocks but carries no chunk_order_int → one whole-chunk unit
    # without a position (today's no-order rule), never block units
    nodes = [node(0, "Commentary", 2, 10), node(1, "Dosage", 2, 11)]
    child = ck("child", 10, None, "Commentary", blocks=[(10, 106, "Commentary", "section_header"), (10, 107, "body")])
    (unit,) = chunk_units(child)
    assert unit.flow is None and unit.text == "Commentary" and chunk_interval(child) is None
    anchors = align_page_anchors(nodes[:1], [child])                        # no-order branch: one bookmark, one unit
    assert anchors[0].chunk is child
    pages = by_page(child, ck("hd", 11, 1, "Dosage"))
    assert owning_span(nodes, child, pages) is None
    assert section_members("d", nodes, 0, pages, whole_section=False).status == "unresolved:missing_ordinal"


def test_a_body_block_equal_to_an_absent_heading_anchors_as_today():
    # S7-23 (accepted behaviour): with the real heading absent as a unit, a body block whose whole text is the title
    # anchors — exactly what the whole-chunk rule does on atomic chunking; with the heading present too → ambiguous
    nodes = [node(0, "Preparation", 3, 12)]
    only_body = ck("b", 12, 300, "", blocks=[(12, 300, "lead"), (12, 301, "Preparation", "text"), (12, 302, "rest")])
    assert pos(align_page_anchors(nodes, [only_body])[0]) == (12, 301)
    both = ck("b", 12, 300, "", blocks=[(12, 300, "Preparation", "section_header"), (12, 301, "Preparation", "text")])
    assert align_page_anchors(nodes, [both]) == {}


def test_members_are_deduplicated_across_the_pages_they_cover():
    # S7-11: a spanning row served under each of its pages is one member; repeated page numbers are one page
    nodes = [node(0, "Alpha", 1, 1), node(1, "Beta", 1, 3)]
    span = ck("x", [1, 1, 2, 2, 2], 1, "", blocks=[(1, 1, "Alpha"), (2, 2, "body")])
    beta = ck("hb", 3, 10, "Beta")
    pages = by_page(span, beta)
    assert [c["chunk_id"] for c in pages[1]] == ["x"] and [c["chunk_id"] for c in pages[2]] == ["x"]
    assert section_members("d", nodes, 0, pages, whole_section=False).member_ids == ["x"]
