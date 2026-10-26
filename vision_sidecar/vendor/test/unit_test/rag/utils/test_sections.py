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
"""Invariant 162: section anchors, bounds and members from the page-bearing outline — exact or unresolved."""
from rag.utils.sections import (
    align_page_anchors,
    heading_key,
    numbered_section_refs,
    outline_nodes,
    owning_span,
    section_members,
    split_heading,
)
from rag.utils.vision_rag import NAVIGATION_KIND_FIELD


def ck(cid, page, ordinal, text, doc="d1", **extra):
    return {"chunk_id": cid, "doc_id": doc, "page_num_int": [page],
            "chunk_order_int": None if ordinal is None else str(ordinal), "content_with_weight": text, **extra}


def node(o, title, depth, page):
    return {"ord": o, "title": title, "depth": depth, "page": page}


# Yang's "5 Form of administration" opening, as stored (pages 20-21)
NODES = [node(0, "Form of administration", 1, 20), node(1, "Decoctions", 2, 20), node(2, "Preparation", 3, 20),
         node(3, "Applications", 3, 21), node(4, "Powders", 2, 21), node(5, "Preparation", 3, 21),
         node(6, "Applications", 3, 21), node(7, "Pills", 2, 22)]
PAGES = {
    20: [ck("h5", 20, 151, "5 Form of administration"), ck("h51", 20, 152, "5.1 Decoctions"),
         ck("hp", 20, 153, "Preparation"), ck("fact1", 20, 154, "Place the dry herbal ingredients ...")],
    21: [ck("img", 21, 155, ""), ck("fact2", 21, 156, "Pour another 200 ml of cold water ..."),
         ck("ha", 21, 165, "Applications"), ck("app", 21, 166, "Decoction is the most common form ..."),
         ck("h52", 21, 169, "5.2 Powders"), ck("hp2", 21, 170, "Preparation"), ck("pow", 21, 171, "Ground ..."),
         ck("ha2", 21, 172, "Applications"), ck("pow2", 21, 173, "Powders can be used ...")],
    22: [ck("h53", 22, 174, "5.3 Pills")],
}


def ids(section):
    return section.member_ids


def test_heading_normalization():
    assert split_heading("5.1 Decoctions") == ("5.1", "decoctions")
    assert split_heading("12.3.4. Foo, bar") == ("12.3.4", "foobar")
    assert split_heading("Preparation:") == (None, "preparation")
    assert heading_key("5 Form of administration") == heading_key("Form of administration")


def test_outline_nodes_requires_the_page_bearing_form():
    assert outline_nodes([{"title": "A", "depth": 0}]) is None                  # pre-162 outline: not routable
    assert outline_nodes([{"ord": 0, "title": "A", "depth": 0}]) is None        # no bookmark resolved to a page
    assert outline_nodes([{"ord": 1, "title": "B", "depth": 0, "page": 3}, {"ord": 0, "title": "A", "depth": 0}])[0]["title"] == "A"


def test_sibling_headings_pair_in_reading_order():
    anchors = align_page_anchors([n for n in NODES if n["page"] == 21], PAGES[21])
    assert {o: u.chunk["chunk_id"] for o, u in anchors.items()} == {3: "ha", 4: "h52", 5: "hp2", 6: "ha2"}


def test_inline_bookmark_without_heading_chunk_does_not_shift_neighbours():
    # measured on Yang p22: §5.6 has "Preparation:" / "Applications:" bookmarks but no heading chunks
    nodes = [node(0, "Syrups", 2, 22), node(1, "Applications", 3, 22), node(2, "Distilled", 2, 22),
             node(3, "Applications:", 3, 22), node(4, "Alcohol", 2, 22), node(5, "Applications", 3, 22)]
    chunks = [ck("s", 22, 1, "5.4 Syrups"), ck("a1", 22, 2, "Applications"), ck("d", 22, 3, "5.6 Distilled"),
              ck("x", 22, 4, "Applications: text runs on"), ck("al", 22, 5, "5.7 Alcohol"), ck("a3", 22, 6, "Applications")]
    anchors = {o: u.chunk["chunk_id"] for o, u in align_page_anchors(nodes, chunks).items()}
    assert anchors == {0: "s", 1: "a1", 2: "d", 4: "al", 5: "a3"}          # node 3 stays unanchored


def test_ambiguous_or_unordered_headings_are_not_anchored():
    assert align_page_anchors([node(0, "Notes", 2, 5)], [ck("n1", 5, 1, "Notes"), ck("n2", 5, 2, "Notes")]) == {}
    assert align_page_anchors([node(0, "Notes", 2, 5), node(1, "Notes", 2, 5)], [ck("n1", 5, 1, "Notes")]) == {}
    no_order = [ck("a", 5, None, "Alpha"), ck("b1", 5, None, "Beta"), ck("b2", 5, None, "Beta")]
    anchors = align_page_anchors([node(0, "Alpha", 1, 5), node(1, "Beta", 1, 5), node(2, "Beta", 1, 5)], no_order)
    assert {o: u.chunk["chunk_id"] for o, u in anchors.items()} == {0: "a"}


def test_whole_section_keeps_subsections_and_stops_at_the_next_sibling():
    section = section_members("d1", NODES, 1, PAGES, whole_section=True, number="5.1")
    assert section.status == "resolved"
    assert ids(section) == ["h51", "hp", "fact1", "img", "fact2", "ha", "app"]


def test_segment_stops_at_the_next_bookmark_of_any_depth():
    assert ids(section_members("d1", NODES, 2, PAGES, whole_section=False)) == ["hp", "fact1", "img", "fact2"]


def test_navigation_chunks_are_never_members():
    pages = {**PAGES, 20: PAGES[20] + [ck("toc", 20, 160, "Contents ...", **{NAVIGATION_KIND_FIELD: "document_index"})]}
    assert "toc" not in ids(section_members("d1", NODES, 1, pages, whole_section=True))


def test_unresolved_instead_of_approximate():
    missing = {**PAGES, 21: PAGES[21] + [ck("child", 21, None, "a child split")]}
    assert section_members("d1", NODES, 1, missing, whole_section=True).status == "unresolved:missing_ordinal"
    unanchored = {**PAGES, 21: [c for c in PAGES[21] if c["chunk_id"] != "h52"]}
    assert section_members("d1", NODES, 1, unanchored, whole_section=True).status == "unresolved:unanchored"
    assert section_members("d1", NODES, 7, PAGES, whole_section=True).status == "unresolved:open_end"
    assert section_members("d1", NODES, 7, PAGES, whole_section=True).members == []


def test_owning_span_is_the_last_anchor_before_the_chunk_on_atomic_chunks():
    # an atomic chunk lies in exactly one segment: the span is that segment (invariant 201 keeps 162's answer)
    assert owning_span(NODES, ck("fact2", 21, 156, "Pour"), PAGES) == (2, 2)           # Decoctions > Preparation
    assert owning_span(NODES, ck("pow", 21, 171, "Ground"), PAGES) == (5, 5)           # Powders > Preparation
    assert owning_span(NODES, ck("hp", 20, 153, "Preparation"), PAGES) == (2, 2)       # a heading owns itself
    assert owning_span(NODES, ck("front", 19, 3, "Preface"), PAGES) is None
    assert owning_span(NODES, ck("child", 21, None, "x"), PAGES) is None


def test_numbered_section_refs_are_structural():
    (ref,) = numbered_section_refs("The chapter 5.1 Decoctions contains Preparation. I want its content")
    assert ref.number == "5.1" and ref.dotted and ref.text == "5.1 Decoctions contains Preparation"
    assert {"decoctions", "decoctionscontains"} <= ref.prefix_keys and "contains" not in ref.prefix_keys
    (plain,) = numbered_section_refs("take 3 cups of water")
    assert plain.number == "3" and not plain.dotted
    assert numbered_section_refs("no numbers here", "v2.5 build") == []
    two = numbered_section_refs("Compare 5.1 Decoctions and 5.1 Pills")
    assert [r.number for r in two] == ["5.1", "5.1"]
    assert "decoctions" in two[0].prefix_keys and "pills" in two[1].prefix_keys and "pills" not in two[0].prefix_keys
    merged = numbered_section_refs("Kapitel 5.1 Abkochungen", "chapter 5.1 Decoctions")
    assert len(merged) == 1 and {"abkochungen", "decoctions"} <= merged[0].prefix_keys
