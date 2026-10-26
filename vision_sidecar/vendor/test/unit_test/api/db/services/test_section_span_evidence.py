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
"""Invariant 201 (amends 162 (b)/(f)) on the real `PageChunks` over a Qdrant-like store: rows filed under every
page they cover, heading units parsed once into the side map, span ownership of ranked chunks, residual groups for
already-placed candidates, overlapping-span completeness, and one outcome record per examined chunk."""
import json

import pytest

import api.db.services.section_evidence as se
from rag.utils.sections import SECTION_GROUP_KEY, Section


class QdrantLikeStore:
    """Filter-only search as qdrant_conn does it: list conditions match any element; the total is exact."""

    SCROLL = 256

    def __init__(self, rows):
        self.rows = {r["id"]: r for r in rows}
        self.searches: list[dict] = []

    @staticmethod
    def _matches(row, condition):
        for key, want in condition.items():
            if key == "must_not":
                if any(field in row for field in want.get("exists", [])):
                    return False
                continue
            have = row.get(key)
            have = have if isinstance(have, list) else [have]
            want = want if isinstance(want, list) else [want]
            if not set(have) & set(want):
                return False
        return True

    def search(self, fields, highlight, condition, match_exprs, order_by, offset, limit, index_names, kb_ids):
        hits = [self.rows[k] for k in sorted(self.rows) if self._matches(self.rows[k], condition)]
        self.searches.append({"pages": list(condition["page_num_int"]), "fields": list(fields)})
        return {"rows": hits[offset:offset + limit], "total": len(hits)}

    def get_fields(self, res, fields):
        return {r["id"]: {k: v for k, v in r.items() if k in fields} for r in res["rows"]}

    def get_total(self, res):
        return res["total"]


def blocks_json(blocks):
    """(page, flow, text[, layout]) tuples → the stored `source_blocks_json` blob (tag-matched)."""
    return json.dumps([{"id": f"block-{i}", "text": b[2], "layout": b[3] if len(b) > 3 else "text",
                        "positions": [[b[0], 0, 100, 10 * i, 10 * i + 5]], "flow_ord": b[1], "matched_by_tag": True}
                       for i, b in enumerate(blocks)])


def row(cid, pages, ordinal, text, doc="d", blocks=None, **extra):
    pages = pages if isinstance(pages, list) else [pages]
    r = {"id": cid, "doc_id": doc, "kb_id": "kb", "available_int": 1, "page_num_int": pages,
         "chunk_order_int": str(ordinal), "content_with_weight": text, **extra}
    if blocks is not None:
        r["source_blocks_json"] = blocks_json(blocks)
    return r


def node(o, title, depth, page):
    return {"ord": o, "title": title, "depth": depth, "page": page}


def ranked(r):
    """The retrieval shape of a stored row: positions only (one per page it covers; no page_num_int, no flow ordinal)."""
    return {"chunk_id": r["id"], "doc_id": r["doc_id"], "positions": [[p, 0, 1, 0, 1] for p in dict.fromkeys(r["page_num_int"])],
            "content_with_weight": r["content_with_weight"]}


def outlined(nodes, doc="d"):
    return se.OutlinedDoc(doc, doc, nodes, se.PageChunks(doc, tenant_ids=["t"], kb_ids=["kb"]))


class Catalog:
    kb_ids = ["kb"]

    def __init__(self, docs):
        self.docs = docs

    def get(self, doc_id):
        return self.docs.get(doc_id)

    def page_searches(self):
        return sum(d.pages.searches for d in self.docs.values() if d is not None)


@pytest.fixture
def store(monkeypatch):
    from rag.nlp.search import Dealer

    def use(rows):
        fake = QdrantLikeStore(rows)
        monkeypatch.setattr(se.settings, "retriever", Dealer(fake), raising=False)
        return fake
    return use


@pytest.fixture
def docs(monkeypatch):
    def use(ids):
        monkeypatch.setattr(se, "_candidate_doc_ids", lambda kb_ids, doc_ids: list(ids))
    return use


def shape(package, manifests, outcomes=None):
    return ([(c["chunk_id"], c.get(SECTION_GROUP_KEY)) for c in package],
            [{k: m[k] for k in ("id", "anchor", "expected", "members", "routed")} for m in manifests])


def statuses(outcomes):
    return [(o["chunk"], o["status"], o["group"], o["member_of"]) for o in outcomes]


# The merged-chunk shape: Alpha's heading is its own row on page 1; Beta's heading is a BLOCK inside row x, which
# starts on page 1 and ends on page 2; Gamma's heading is a row on page 3.
NODES = [node(0, "Alpha", 1, 1), node(1, "Beta", 1, 2), node(2, "Gamma", 1, 3)]
ROWS = [row("hA", 1, 1, "Alpha"),
        row("x", [1, 2], 5, "\ntail of alpha\nBeta\nbeta body", blocks=[(1, 5, "tail of alpha"), (2, 6, "Beta", "section_header"), (2, 7, "beta body")]),
        row("y", 2, 8, "\nmore beta", blocks=[(2, 8, "more beta")]),
        row("hC", 3, 30, "Gamma")]


def test_a_spanning_row_is_filed_under_each_page_and_its_heading_anchors(store):
    # B3-3: fetched via page 2 alone, row x is filed under 2 (not dropped for starting on page 1) and Beta anchors
    fake = store(ROWS)
    pages = se.PageChunks("d", tenant_ids=["t"], kb_ids=["kb"])
    assert [c["chunk_id"] for c in pages.get(2)] == ["x", "y"]
    unit = se.anchor_of(NODES, 1, pages)
    assert unit.chunk["chunk_id"] == "x" and (unit.page, unit.flow) == (2, 6) and unit.text == "Beta"
    assert [s["pages"] for s in fake.searches] == [[2]] and "source_blocks_json" in fake.searches[0]["fields"]


def test_a_ranked_chunk_on_the_first_page_of_a_spanning_row_finds_its_row(store):
    # S7-17 + S7-15: ranked x (positions on page 1) → stored row under page 1 → span Alpha..Beta, members hA, x, y;
    # the segment prefetch widens from x's FIRST and LAST page to the neighbouring bookmark pages: one query
    fake = store(ROWS)
    candidate = ranked(ROWS[1])
    package, manifests, outcomes = se.assemble_groups_sync([candidate], [], Catalog({"d": outlined(NODES)}))
    assert [s["pages"] for s in fake.searches] == [[1, 2, 3]]
    assert shape(package, manifests) == (
        [("hA", "section:d:0-1"), ("x", "section:d:0-1"), ("y", "section:d:0-1")],
        [{"id": "section:d:0-1", "anchor": "x", "expected": ["hA", "x", "y"], "members": ["hA", "x", "y"], "routed": False}])
    assert manifests[0]["span"] == [0, 1] and manifests[0]["end_ord"] == 2 and manifests[0]["title"] == "Alpha"
    assert statuses(outcomes) == [("x", "grouped", "section:d:0-1", None)] and outcomes[0]["span"] == [0, 1]
    assert package[1] is candidate                                          # the ranked dict is the member (review r1)


def test_a_straddling_chunk_belongs_to_both_segments_and_appears_once(store):
    # S7-14 / S7-20a: y's group (Beta) includes the straddling x; x at its own rank forms Alpha..Beta with the
    # residual hA under its own id, anchor None, outcome `member_of` the earlier group
    store(ROWS)
    package, manifests, outcomes = se.assemble_groups_sync([ranked(ROWS[2]), ranked(ROWS[1])], [], Catalog({"d": outlined(NODES)}))
    assert shape(package, manifests) == (
        [("x", "section:d:1"), ("y", "section:d:1"), ("hA", "section:d:0-1")],
        [{"id": "section:d:1", "anchor": "y", "expected": ["x", "y"], "members": ["x", "y"], "routed": False},
         {"id": "section:d:0-1", "anchor": None, "expected": ["hA", "x", "y"], "members": ["hA"], "routed": False}])
    assert statuses(outcomes) == [("y", "grouped", "section:d:1", None), ("x", "grouped", "section:d:0-1", "section:d:1")]


def test_a_placed_candidate_adds_no_manifest_without_a_new_member(store):
    # S7-20b: x's span places hA, x, y; y's own span (Beta) has no member left → no second manifest, one group_anchor
    store(ROWS)
    package, manifests, outcomes = se.assemble_groups_sync([ranked(ROWS[1]), ranked(ROWS[2])], [], Catalog({"d": outlined(NODES)}))
    assert [m["id"] for m in manifests] == ["section:d:0-1"] and [c["chunk_id"] for c in package] == ["hA", "x", "y"]
    assert statuses(outcomes) == [("x", "grouped", "section:d:0-1", None), ("y", "member_of", None, "section:d:0-1")]
    assert outcomes[1]["span"] == [1, 1]


def test_a_span_whose_closing_is_unanchored_is_unresolved_without_a_range_fetch(store):
    # S7-16: no Gamma heading row → Beta's segment has no end; the segment prefetch (pages 2-3) is the only search
    fake = store(ROWS[:3])
    package, manifests, outcomes = se.assemble_groups_sync([ranked(ROWS[2])], [], Catalog({"d": outlined(NODES)}))
    assert shape(package, manifests) == ([("y", None)], [])
    assert statuses(outcomes) == [("y", "unresolved:unanchored", None, None)] and outcomes[0]["span"] == [1, 1]
    assert [s["pages"] for s in fake.searches] == [[2, 3]]


def test_an_unanchored_bookmark_before_the_chunk_start_skips_the_range_fetch(store):
    # S7-26 (store side): Foxtrot@1 anchored, Victor@5 without a heading unit, Whiskey's heading inside chunk w@10,
    # Zulu@11. The walk reaches Foxtrot (span F..W) but Foxtrot's closing bookmark Victor is cached and unanchored:
    # the span is unresolved before its 1..11 range is read — no query for pages 2-4 and 6-9
    rows = [row("hF", 1, 1, "Foxtrot"), *[row(f"b{p}", p, 10 * p, f"body {p}") for p in range(2, 10)],
            row("w", 10, 100, "", blocks=[(10, 100, "tail"), (10, 101, "Whiskey"), (10, 102, "body")]), row("hZ", 11, 110, "Zulu")]
    fake = store(rows)
    nodes = [node(0, "Foxtrot", 1, 1), node(1, "Victor", 1, 5), node(2, "Whiskey", 1, 10), node(3, "Zulu", 1, 11)]
    package, manifests, outcomes = se.assemble_groups_sync([ranked(rows[-2])], [], Catalog({"d": outlined(nodes)}))
    assert shape(package, manifests) == ([("w", None)], [])
    assert statuses(outcomes) == [("w", "unresolved:unanchored", None, None)] and outcomes[0]["span"] == [0, 2]
    assert [s["pages"] for s in fake.searches] == [[10, 11], [5], [1]]


def test_no_anchor_anywhere_leaves_the_chunk_alone_with_bounded_fetches(store, caplog):
    # B3-8: no title appears as a unit → owner None; the walk reads page 1 once (PB-5 batches), chunk alone
    fake = store([row("x", 1, 1, "", blocks=[(1, 1, "foo")]), row("y", 2, 2, "", blocks=[(2, 2, "bar")])])
    caplog.set_level("INFO")
    package, manifests, outcomes = se.assemble_groups_sync([ranked(fake.rows["y"])], [],
                                                           Catalog({"d": outlined([node(0, "Alpha", 1, 1), node(1, "Beta", 1, 2)])}))
    assert shape(package, manifests) == ([("y", None)], []) and statuses(outcomes) == [("y", "no_owner", None, None)]
    assert [s["pages"] for s in fake.searches] == [[2], [1]]
    assert "outcomes={'no_owner': 1}" in caplog.text


def test_repeated_page_numbers_file_a_row_once_per_page(store):
    # S7-11: positions repeat the page in page_num_int; the row is one entry per page and one member
    store([row("hA", 1, 1, "Alpha"), row("x", [2, 2, 2, 3, 3], 5, "", blocks=[(2, 5, "a"), (3, 6, "b")]), row("hB", 4, 9, "Beta")])
    pages = se.PageChunks("d", tenant_ids=["t"], kb_ids=["kb"])
    pages.prefetch([2, 3])
    assert [c["chunk_id"] for c in pages.get(2)] == ["x"] and [c["chunk_id"] for c in pages.get(3)] == ["x"]
    section = se.section_members("d", [node(0, "Alpha", 1, 1), node(1, "Beta", 1, 4)], 0, pages, whole_section=False)
    assert section.member_ids == ["hA", "x"]


def test_members_keep_the_ranked_shape_and_units_live_in_the_side_map(store):
    # S7-19: source_blocks_json is fetched and parsed once; the cached rows (the group members) do not carry it
    store(ROWS)
    pages = se.PageChunks("d", tenant_ids=["t"], kb_ids=["kb"])
    (x, y) = pages.get(2)
    assert "source_blocks_json" not in x and not any(k.startswith("_") for k in x)
    assert [(u.page, u.flow) for u in pages.units(x)] == [(1, 5), (2, 6), (2, 7)] and pages.units(x)[1].chunk is x
    assert [(u.page, u.flow) for u in pages.units(y)] == [(2, 8)]
    assert x["chunk_order_int"] == "5" and x["page_num_int"] == [1, 2] and x["chunk_id"] == x["id"] == "x"


def test_routing_confirms_the_number_from_the_heading_block(store, docs):
    # B3-9: the outline title carries no number, the heading block does → routed; without it → no_match
    # the merged chunk's own text starts with the lead-in, so only the heading BLOCK carries the number
    rows = [row("m", 3, 1, "\nLead-in\n5.1 Decoctions\nbody", blocks=[(3, 1, "Lead-in"), (3, 2, "5.1 Decoctions", "section_header"), (3, 3, "body")]),
            row("p", 4, 10, "5.2 Pills")]
    store(rows)
    docs(["d"])
    nodes = [node(0, "Decoctions", 1, 3), node(1, "Pills", 1, 4)]
    (res,) = se.resolve_references_sync(["5.1 Decoctions"], Catalog({"d": outlined(nodes)}), None)
    assert res.status == "routed" and res.section.member_ids == ["m"] and res.section.span == (0, 0)
    rows[0] = row("m", 3, 1, "\nLead-in\nDecoctions\nbody", blocks=[(3, 1, "Lead-in"), (3, 2, "Decoctions", "section_header"), (3, 3, "body")])
    store(rows)
    (res,) = se.resolve_references_sync(["5.1 Decoctions"], Catalog({"d": outlined(nodes)}), None)
    assert res.status == "no_match"


# Overlapping spans: a1 ends inside x (A's tail), x holds Beta and Gamma, y holds Gamma's tail and Delta, z is
# Delta's continuation, Epsilon closes. Candidates x then y → spans A..C and C..D sharing x and y.
OVERLAP_NODES = [node(0, "Alpha", 1, 1), node(1, "Beta", 1, 2), node(2, "Gamma", 1, 3), node(3, "Delta", 1, 4), node(4, "Epsilon", 1, 5)]
OVERLAP_ROWS = [row("hA", 1, 1, "Alpha"), row("a1", [1, 2], 2, "", blocks=[(1, 2, "a body"), (2, 3, "more a")]),
                row("x", [2, 3], 9, "", blocks=[(2, 9, "tail of a"), (2, 10, "Beta"), (2, 11, "b body"), (3, 12, "Gamma"), (3, 13, "g body")]),
                row("y", [3, 4], 14, "", blocks=[(3, 14, "g body 2"), (4, 20, "Delta"), (4, 21, "d body")]),
                row("z", 4, 22, "", blocks=[(4, 22, "d body 2")]), row("hE", 5, 30, "Epsilon")]


def test_overlapping_spans_report_completeness_as_a_union(store):
    # S7-21a/b: the later span emits only its residual member under its own id; its manifest expects the full span
    store(OVERLAP_ROWS)
    candidates = [ranked(OVERLAP_ROWS[2]), ranked(OVERLAP_ROWS[3])]
    package, manifests, outcomes = se.assemble_groups_sync(candidates, [], Catalog({"d": outlined(OVERLAP_NODES)}))
    assert shape(package, manifests) == (
        [("hA", "section:d:0-2"), ("a1", "section:d:0-2"), ("x", "section:d:0-2"), ("y", "section:d:0-2"), ("z", "section:d:2-3")],
        [{"id": "section:d:0-2", "anchor": "x", "expected": ["hA", "a1", "x", "y"], "members": ["hA", "a1", "x", "y"], "routed": False},
         {"id": "section:d:2-3", "anchor": None, "expected": ["x", "y", "z"], "members": ["z"], "routed": False}])
    # (a) budget holds both groups: both complete by the union over the prompt
    full = [{"id": i, "status": "full"} for i in ("hA", "a1", "x", "y", "z")]
    both = full + [{"id": "section:d:0-2", "status": "group:complete"}, {"id": "section:d:2-3", "status": "group:complete"}]
    assert [r["status"] for r in se.group_completeness(manifests, both)] == ["complete", "complete"]
    # (b) the first group is over budget: its members are dropped and its anchor x competes alone; the residual
    # group is emitted whole and is still INCOMPLETE — y never reached the prompt (the note is unchanged: it covers
    # routed references only)
    first_over = ([{"id": i, "status": "dropped:group_over_budget"} for i in ("hA", "a1", "y")] +
                  [{"id": "x", "status": "full"}, {"id": "z", "status": "full"},
                   {"id": "section:d:0-2", "status": "group:over_budget"}, {"id": "section:d:2-3", "status": "group:complete"}])
    report = se.group_completeness(manifests, first_over)
    assert [(r["status"], r["missing"]) for r in report] == [("incomplete", ["hA", "a1", "y"]), ("incomplete", ["y"])]
    assert se.unresolved_reference_items([], report) == []


def test_every_examined_chunk_leaves_an_outcome_record(store, caplog):
    # S7-24 / S7-24b: no stored row (no page), the same chunk again (already placed), unresolved, grouped
    store(ROWS[:3] + [row("hC", 3, 30, "Gamma")])
    no_row = {"chunk_id": "ghost", "doc_id": "d", "content_with_weight": "no page"}
    caplog.set_level("INFO")
    nodes = NODES + [node(3, "Delta", 1, 9)]                                   # Gamma's segment has no Delta heading
    package, manifests, outcomes = se.assemble_groups_sync(
        [no_row, ranked(ROWS[2]), dict(no_row), ranked(ROWS[3])], [], Catalog({"d": outlined(nodes)}))
    assert [c["chunk_id"] for c in package] == ["ghost", "x", "y", "hC"]
    assert statuses(outcomes) == [("ghost", "no_stored_row", None, None), ("y", "grouped", "section:d:1", None),
                                  ("ghost", "no_stored_row", None, None), ("hC", "unresolved:unanchored", None, None)]
    assert outcomes[3]["span"] == [2, 2] and outcomes[0]["doc_id"] == "d"
    assert "outcomes={'no_stored_row': 2, 'grouped': 1, 'unresolved:unanchored': 1}" in caplog.text


def test_group_ids_come_from_the_span():
    # S7-25
    assert se._group_id(Section(doc_id="d", node_ord=3, title="T", number=None, span=(3, 3))) == "section:d:3"
    assert se._group_id(Section(doc_id="d", node_ord=3, title="T", number=None, span=(3, 5))) == "section:d:3-5"
    manifest = se._manifest(Section(doc_id="d", node_ord=3, title="T", number="5.1", span=(3, 5), end_ord=6), routed=False, anchor=None)
    assert manifest["span"] == [3, 5] and manifest["end_ord"] == 6 and manifest["id"] == "section:d:3-5"
