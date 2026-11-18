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
"""Invariant 162: numbered-section routing (operator rule: exact number + whole title, one match) and the
final package of section groups."""
import pytest

import api.db.services.section_evidence as se
from rag.utils.sections import SECTION_GROUP_KEY


def ck(cid, page, ordinal, text, doc="yang"):
    return {"chunk_id": cid, "doc_id": doc, "page_num_int": [page], "chunk_order_int": str(ordinal), "content_with_weight": text}


def node(o, title, depth, page):
    return {"ord": o, "title": title, "depth": depth, "page": page}


class Pages(dict):
    def prefetch(self, pages):
        pass

    def get(self, page, default=None):
        return dict.get(self, page, [])


YANG = se.OutlinedDoc("yang", "Yang formulas", [
    node(0, "Form of administration", 1, 20), node(1, "Decoctions", 2, 20), node(2, "Preparation", 3, 20),
    node(3, "Powders", 2, 21), node(4, "Preparation", 3, 21), node(5, "Pills", 2, 22)], Pages({
        20: [ck("h5", 20, 151, "5 Form of administration"), ck("h51", 20, 152, "5.1 Decoctions"),
             ck("hp", 20, 153, "Preparation"), ck("fact1", 20, 154, "Place the dry herbs")],
        21: [ck("fact2", 21, 156, "Pour another 200 ml"), ck("h52", 21, 169, "5.2 Powders"),
             ck("hp2", 21, 170, "Preparation"), ck("pow", 21, 171, "Ground")],
        22: [ck("h53", 22, 174, "5.3 Pills")]}))
# another book with an unnumbered "Decoctions" heading: the title matches, the number does not
CHEN = se.OutlinedDoc("chen", "Chen", [node(0, "Decoctions", 1, 7), node(1, "Pills", 1, 8)], Pages({
    7: [ck("c1", 7, 1, "Decoctions", doc="chen"), ck("c2", 7, 2, "text", doc="chen")],
    8: [ck("c3", 8, 3, "Pills", doc="chen")]}))


class Catalog:
    kb_ids = ["kb"]

    def __init__(self, docs, broken=()):
        self.docs, self.broken = docs, set(broken)

    def get(self, doc_id):
        if doc_id in self.broken:
            raise OSError("metadata store down")
        return self.docs.get(doc_id)

    def page_searches(self):
        return sum(getattr(d.pages, "searches", 0) for d in self.docs.values() if d is not None)


@pytest.fixture
def docs(monkeypatch):
    def use(ids):
        monkeypatch.setattr(se, "_candidate_doc_ids", lambda kb_ids, doc_ids: list(ids))
    return use


def resolve(q, catalog):
    return se.resolve_references_sync([q], catalog, None)


def test_exact_number_and_title_routes_to_one_section(docs):
    docs(["yang", "chen", "plain"])
    (res,) = resolve("The chapter 5.1 Decoctions contains Preparation. I want its content", Catalog({"yang": YANG, "chen": CHEN}))
    assert res.status == "routed" and res.doc_name == "Yang formulas"
    assert res.section.member_ids == ["h51", "hp", "fact1", "fact2"]


def test_no_match_ambiguous_and_non_references(docs):
    docs(["yang"])
    assert resolve("What does chapter 9.9 Foo say?", Catalog({"yang": YANG}))[0].status == "no_match"
    assert resolve("5.2 Decoctions please", Catalog({"yang": YANG}))[0].status == "no_match"  # title right, number wrong
    assert resolve("take 3 cups of water", Catalog({"yang": YANG})) == []                      # not a section reference
    twin = se.OutlinedDoc("twin", "Twin", YANG.nodes, YANG.pages)
    docs(["yang", "twin"])
    res = resolve("5.1 Decoctions", Catalog({"yang": YANG, "twin": twin}))[0]
    assert res.status == "ambiguous" and len(res.candidates) == 2


def test_an_explicit_empty_scope_routes_nothing(monkeypatch):
    from api.db.services import document_service

    monkeypatch.setattr(document_service.DocumentService, "get_all_doc_ids_by_kb_ids",
                        classmethod(lambda cls, kb_ids: [{"id": "yang", "kb_id": "kb"}]))
    assert se.resolve_references_sync(["5.1 Decoctions"], Catalog({"yang": YANG}), None)[0].status == "routed"
    # retrieval honours doc_ids=[] as "no documents"; routing must not widen it to the whole KB
    (res,) = se.resolve_references_sync(["5.1 Decoctions"], Catalog({"yang": YANG}), [])
    assert res.status == "no_match"


def test_the_most_specific_whole_title_wins(docs):
    longer = se.OutlinedDoc("long", "Long", [node(0, "Decoctions Preparation", 2, 3), node(1, "Pills", 2, 4)], Pages({
        3: [ck("L1", 3, 1, "5.1 Decoctions Preparation", doc="long"), ck("L2", 3, 2, "text", doc="long")],
        4: [ck("L3", 4, 3, "5.2 Pills", doc="long")]}))
    docs(["yang", "long"])
    catalog = Catalog({"yang": YANG, "long": longer})
    (res,) = resolve("5.1 Decoctions Preparation steps", catalog)
    assert res.status == "routed" and res.doc_name == "Long"
    assert resolve("5.1 Decoctions please", catalog)[0].doc_name == "Yang formulas"


def test_fetched_members_carry_the_ranked_chunk_shape(monkeypatch):
    from rag.nlp.search import Dealer

    monkeypatch.setattr(se.settings, "retriever", Dealer(None), raising=False)
    member = se._as_chunk("fig1", {"doc_id": "yang", "docnm_kwd": "Yang", "kb_id": "kb", "img_id": "kb-fig1",
                                   "page_num_int": [21], "chunk_order_int": "155", "position_int": [[21, 1, 2, 3, 4]],
                                   "doc_type_kwd": "image", "display_img_id": "kb-crop", "display_position_int": [[21, 0, 9, 0, 9]],
                                   "artifact_label": "Figure 5.1", "content_with_weight": "Figure 5.1 Decoction pot"})
    assert member["chunk_id"] == member["id"] == "fig1" and member["image_id"] == "kb-fig1"
    assert member["display_image_id"] == "kb-crop" and member["artifact_label"] == "Figure 5.1"
    assert member["positions"] == [[21, 1, 2, 3, 4]] and member["chunk_order_int"] == "155" and member["page_num_int"] == [21]


def test_an_unreadable_document_makes_the_reference_an_error_not_a_match(docs):
    docs(["yang", "broken"])
    assert resolve("5.1 Decoctions", Catalog({"yang": YANG}, broken=["broken"]))[0].status == "error"


def test_package_routed_group_first_then_selection_groups_in_place(docs):
    docs(["yang"])
    catalog = Catalog({"yang": YANG, "chen": CHEN})
    routed = resolve("5.1 Decoctions", catalog)
    ranked = [ck("pow", 21, 171, "Ground"), ck("fact2", 21, 156, "Pour another 200 ml"), {"chunk_id": "v", "doc_id": "x"}]
    package, manifests, _outcomes = se.assemble_groups_sync(ranked, routed, catalog)
    assert [c["chunk_id"] for c in package] == ["h51", "hp", "fact1", "fact2", "hp2", "pow", "v"]
    assert [(m["routed"], m["anchor"]) for m in manifests] == [(True, None), (False, "pow")]
    assert package[5] is ranked[0]                                   # the ranked chunk itself, scores intact
    assert SECTION_GROUP_KEY not in package[-1]


def test_a_ranked_chunk_forms_its_group_from_positions_and_its_stored_row():
    # the retrieval shape: positions only — no page_num_int, no flow ordinal
    ranked = {"chunk_id": "pow", "doc_id": "yang", "positions": [[21, 10, 90, 300, 320]], "content_with_weight": "Ground",
              "similarity": 0.91}
    package, manifests, _outcomes = se.assemble_groups_sync([ranked], [], Catalog({"yang": YANG}))
    assert [c["chunk_id"] for c in package] == ["hp2", "pow"] and package[1] is ranked
    assert manifests[0]["anchor"] == "pow"


def test_a_chunk_already_in_the_package_is_not_repeated_by_a_later_group():
    unplaced = {"chunk_id": "fact1", "doc_id": "yang", "content_with_weight": "Place the dry herbs"}  # no page: stays single
    package, manifests, _outcomes = se.assemble_groups_sync([unplaced, ck("fact2", 21, 156, "Pour")], [], Catalog({"yang": YANG}))
    assert [c["chunk_id"] for c in package] == ["fact1", "hp", "fact2"]
    assert manifests[0]["expected"] == ["hp", "fact1", "fact2"]          # completeness still counts it (union)


def test_catalog_turn_groups_only_the_routed_section(docs):
    docs(["yang"])
    catalog = Catalog({"yang": YANG})
    package, manifests, _outcomes = se.assemble_groups_sync([ck("pow", 21, 171, "Ground")], [], catalog, group_selected=False)
    assert [c["chunk_id"] for c in package] == ["pow"] and manifests == []


def test_segment_lookup_failure_keeps_the_chunk_alone():
    package, manifests, _outcomes = se.assemble_groups_sync([ck("pow", 21, 171, "Ground")], [], Catalog({}, broken=["yang"]))
    assert [c["chunk_id"] for c in package] == ["pow"] and manifests == []


def test_completeness_is_a_union_and_drives_the_note(docs):
    docs(["yang"])
    catalog = Catalog({"yang": YANG})
    routed = resolve("5.1 Decoctions", catalog)
    _package, manifests, _outcomes = se.assemble_groups_sync([], routed, catalog)
    emission = [{"id": i, "status": "full"} for i in ("h51", "hp", "fact1", "fact2")] + [{"id": manifests[0]["id"], "status": "group:complete"}]
    report = se.group_completeness(manifests, emission)
    assert report[0]["status"] == "complete"
    assert se.unresolved_reference_items(routed, report) == []
    # invariant 231 D1(b): the unit that did not fit is `unit:not_sent` (no anchor-alone fallback)
    emission[3] = {"id": "fact2", "status": "dropped:unit_not_sent"}
    emission[-1] = {"id": manifests[0]["id"], "status": "unit:not_sent"}
    (item,) = se.unresolved_reference_items(routed, se.group_completeness(manifests, emission))
    assert item["status"] == "over_budget"
    note = se.render_unresolved_note([item, {"reference": "9.9 Foo", "status": "no_match", "candidates": []}])
    assert "5.1 Decoctions" in note and "9.9 Foo" in note and "too long" in note and "no heading" in note
    assert se.render_unresolved_reply([item]) == ""                  # over-budget is answered, not an empty reply
    assert "9.9 Foo" in se.render_unresolved_reply([{"reference": "9.9 Foo", "status": "no_match", "candidates": []}])


# ---- section walk page fetches (design: docs/develop/audits/vision_critical_path_20261018/w2a/
# section_prefetch_design.md v2.1). The real PageChunks over a store that behaves like Qdrant's filter-only path.

class QdrantLikeStore:
    """Filter-only search as qdrant_conn does it: every match is read in 256-row scrolls, THEN cut to the
    window; list conditions match any element; the total is exact. Records each search."""

    SCROLL = 256

    def __init__(self, rows, *, fail_searches=(), short_requery=False):
        self.rows = {r["id"]: r for r in rows}
        self.fail_searches, self.short_requery = set(fail_searches), short_requery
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
        number = len(self.searches)
        hits = [self.rows[k] for k in sorted(self.rows) if self._matches(self.rows[k], condition)]
        self.searches.append({"pages": list(condition["page_num_int"]), "limit": limit,
                              "scrolls": max(1, -(-len(hits) // self.SCROLL))})
        if number in self.fail_searches:
            raise OSError("store unavailable")
        window = hits[offset:offset + limit]
        if self.short_requery and limit > self.SCROLL:
            window = window[:-1]
        return {"rows": window, "total": len(hits)}

    def get_fields(self, res, fields):
        return {r["id"]: {k: v for k, v in r.items() if k in fields} for r in res["rows"]}

    def get_total(self, res):
        return res["total"]


def row(cid, pages, ordinal, text, doc="d", **extra):
    pages = pages if isinstance(pages, list) else [pages]
    return {"id": cid, "doc_id": doc, "kb_id": "kb", "available_int": 1, "page_num_int": pages,
            "chunk_order_int": str(ordinal), "content_with_weight": text, **extra}


@pytest.fixture
def store(monkeypatch):
    from rag.nlp.search import Dealer

    def use(rows, **kwargs):
        fake = QdrantLikeStore(rows, **kwargs)
        monkeypatch.setattr(se.settings, "retriever", Dealer(fake), raising=False)
        return fake
    return use


def outlined(nodes, doc="d"):
    return se.OutlinedDoc(doc, doc, nodes, se.PageChunks(doc, tenant_ids=["t"], kb_ids=["kb"]))


def shape(package, manifests, outcomes=None):
    return ([(c["chunk_id"], c.get(SECTION_GROUP_KEY)) for c in package],
            [{k: m[k] for k in ("id", "anchor", "expected", "members", "routed")} for m in manifests])


def ranked(r):
    """The retrieval shape of a stored row: positions only (no page_num_int, no flow ordinal)."""
    return {"chunk_id": r["id"], "doc_id": r["doc_id"], "positions": [[r["page_num_int"][0], 0, 1, 0, 1]],
            "content_with_weight": r["content_with_weight"]}


def coverage_pages(fake, first_walk_search):
    return [s["pages"] for s in fake.searches[first_walk_search:]]


# k unanchored bookmarks: A@1 anchored, U2..U8 and N@9 without a heading chunk, Z@12 anchored; chunk on page 10
WALK_NODES = [node(0, "Alpha", 1, 1), *[node(i - 1, f"Upsilon {i}", 1, i) for i in range(2, 9)],
              node(8, "Nu", 1, 9), node(9, "Zeta", 1, 12)]
WALK_ROWS = [row("hA", 1, 1, "Alpha"), row("a1", 1, 2, "alpha body"),
             *[row(f"u{p}", p, 10 * p, f"body {p}") for p in range(2, 11)], row("hZ", 12, 200, "Zeta")]


def test_a_chunk_spanning_two_pages_is_filed_under_each_page_whatever_the_batches(store):
    # invariant 201 (amends 162 f): a row is filed under EVERY page it covers, once per page, only by the call that
    # fetched that page — the content of get(p) does not depend on how pages were grouped into calls
    fake = store([row("x", [5, 6], 1, "spans"), row("y", 6, 2, "six")])
    pages = se.PageChunks("d", tenant_ids=["t"], kb_ids=["kb"])
    pages.prefetch([5])
    pages.prefetch([6])
    assert [c["chunk_id"] for c in pages.get(5)] == ["x"] and [c["chunk_id"] for c in pages.get(6)] == ["x", "y"]
    # a cache filled by routing (a section range), then assembly's fetch reaching the chunk's second page
    fake = store([row("x", [5, 6], 1, "spans"), row("y", 7, 2, "seven")])
    pages = se.PageChunks("d", tenant_ids=["t"], kb_ids=["kb"])
    pages.prefetch(range(4, 6))
    pages.prefetch([6, 7])
    assert [c["chunk_id"] for c in pages.get(5)] == ["x"] and [c["chunk_id"] for c in pages.get(6)] == ["x"]
    assert len(fake.searches) == 2
    # the same two rows fetched in one call are filed once under each page
    pages = se.PageChunks("d", tenant_ids=["t"], kb_ids=["kb"])
    pages.prefetch([5, 6, 7])
    assert [[c["chunk_id"] for c in pages.get(p)] for p in (5, 6, 7)] == [["x"], ["x"], ["y"]]


def test_membership_is_read_only():
    pages = se.PageChunks("d", tenant_ids=["t"], kb_ids=["kb"])
    assert 3 not in pages and None not in pages   # no store needed: nothing is fetched
    pages._pages[3] = []
    assert 3 in pages and "3" in pages


def test_window_of_256_and_more_reads_every_row(store):
    for total, searches, scrolls in ((256, 1, [1]), (257, 2, [2, 2]), (600, 2, [3, 3])):
        fake = store([row(f"r{i:04d}", 1, i, "x") for i in range(total)])
        pages = se.PageChunks("d", tenant_ids=["t"], kb_ids=["kb"])
        assert len(pages.get(1)) == total
        assert (len(fake.searches), [s["scrolls"] for s in fake.searches]) == (searches, scrolls)
        assert pages.searches == searches


def test_an_empty_page_costs_one_search_and_is_cached(store):
    fake = store([row("r", 2, 1, "x")])
    pages = se.PageChunks("d", tenant_ids=["t"], kb_ids=["kb"])
    assert pages.get(3) == [] and pages.get(3) == []
    assert [(s["pages"], s["scrolls"]) for s in fake.searches] == [([3], 1)]


def test_nearest_bookmark_anchored_makes_no_coverage_fetch(store, caplog):
    rows = [row("hA", 1, 1, "Alpha"), row("hB", 5, 50, "Beta"), row("b1", 6, 60, "beta body"),
            row("hC", 9, 90, "Gamma")]
    fake = store(rows)
    doc = outlined([node(0, "Alpha", 1, 1), node(1, "Beta", 1, 5), node(2, "Gamma", 1, 9)])
    caplog.set_level("INFO")
    package, manifests, _outcomes = se.assemble_groups_sync([ranked(rows[2])], [], Catalog({"d": doc}))
    assert shape(package, manifests)[0] == [("hB", "section:d:1"), ("b1", "section:d:1")]
    assert [s["pages"] for s in fake.searches] == [[5, 6, 7, 8, 9]]       # the segment prefetch only
    assert "walk coverage prefetches=0 pages=0; page searches=1" in caplog.text


def test_k_unanchored_bookmarks_cost_doubling_batches_not_one_query_each(store, caplog):
    fake = store(WALK_ROWS)
    caplog.set_level("INFO")
    package, manifests, _outcomes = se.assemble_groups_sync([ranked(WALK_ROWS[-2])], [], Catalog({"d": outlined(WALK_NODES)}))
    # owner Alpha; its closing bookmark (Upsilon 2) is unanchored: the segment is unresolved, the chunk alone
    assert shape(package, manifests) == ([("u10", None)], [])
    # segment prefetch 9..12, then the walk's misses in its own order: 1, 2, 4, then the 1 page left (was 8 queries)
    assert coverage_pages(fake, 0) == [[9, 10, 11, 12], [8], [6, 7], [2, 3, 4, 5], [1]]
    assert "walk coverage prefetches=4 pages=8; page searches=5" in caplog.text


def test_a_short_walk_on_a_large_outline_fetches_what_the_walk_reads(store):
    # bookmarks every 10 pages up to 500 (anchored), U@600 without a heading chunk, Z@700; chunk on page 650
    nodes = [node(i, f"Heading {i}", 1, 10 * (i + 1)) for i in range(50)] + [node(50, "Upsilon", 1, 600),
                                                                               node(51, "Zeta", 1, 700)]
    rows = [row(f"h{i}", 10 * (i + 1), i, f"Heading {i}") for i in range(50)] + [
        row("u", 600, 600, "upsilon body"), row("c", 650, 650, "chunk"), row("hZ", 700, 700, "Zeta")]
    fake = store(rows)
    package, manifests, _outcomes = se.assemble_groups_sync([ranked(rows[-2])], [], Catalog({"d": outlined(nodes)}))
    assert shape(package, manifests) == ([("c", None)], [])               # closing bookmark U unanchored
    # today: segment, one lazy page, and the 500..600 range for an unresolved section (3 searches)
    assert coverage_pages(fake, 0) == [list(range(600, 701)), [500]]


def test_closing_page_uncached_and_anchored_is_fetched_as_today(store):
    # non-monotonic outline A@2, B@100, U@4, C@6; chunk on page 5
    rows = [row("hA", 2, 20, "Alpha"), row("a1", 3, 30, "alpha"), row("u1", 4, 40, "four"),
            row("c5", 5, 50, "five"), row("hC", 6, 60, "Gamma"), row("hB", 100, 1000, "Beta")]
    fake = store(rows)
    doc = outlined([node(0, "Alpha", 1, 2), node(1, "Beta", 1, 100), node(2, "Upsilon", 1, 4), node(3, "Gamma", 1, 6)])
    package, manifests, _outcomes = se.assemble_groups_sync([ranked(rows[3])], [], Catalog({"d": doc}))
    assert shape(package, manifests) == NON_MONOTONIC_GOLDEN
    assert coverage_pages(fake, 0) == [[4, 5, 6], [2], [3, *range(7, 101)]]


# assemble_groups_sync output of the fork code (b004497f4) for the fixture above
NON_MONOTONIC_GOLDEN = (
    [("hA", "section:d:0"), ("a1", "section:d:0"), ("u1", "section:d:0"), ("c5", "section:d:0"), ("hC", "section:d:0")],
    [{"id": "section:d:0", "anchor": "c5", "expected": ["hA", "a1", "u1", "c5", "hC"],
      "members": ["hA", "a1", "u1", "c5", "hC"], "routed": False}])


def test_each_walk_doubles_from_one(store):
    fake = store(WALK_ROWS)
    candidates = [ranked(WALK_ROWS[2]), ranked(WALK_ROWS[-2])]           # pages 2 and 10
    se.assemble_groups_sync(candidates, [], Catalog({"d": outlined(WALK_NODES)}))
    # page 2's walk misses page 1; page 10's walk starts again at one page: 1, 2, then the 2 left
    assert coverage_pages(fake, 0) == [[2, 3, 9, 10, 11, 12], [1], [8], [6, 7], [4, 5]]


def test_short_walks_of_several_candidates_fetch_at_most_twice_what_they_read(store):
    # anchored filler F@1..40, then per k = 1..5: H@100k-20 anchored, U@100k-10 without a heading chunk,
    # Z@100k+1; a chunk on page 100k. Each walk reads exactly one uncached page (its H).
    nodes = [node(i, f"Filler {i}", 1, i) for i in range(1, 41)]
    rows = [row(f"f{i}", i, i, f"Filler {i}") for i in range(1, 41)]
    for k in range(1, 6):
        base = len(nodes)
        nodes += [node(base, f"Heading {k}", 1, 100 * k - 20), node(base + 1, f"Upsilon {k}", 1, 100 * k - 10),
                  node(base + 2, f"Zeta {k}", 1, 100 * k + 1)]
        rows += [row(f"h{k}", 100 * k - 20, 1000 * k, f"Heading {k}"), row(f"u{k}", 100 * k - 10, 1000 * k + 1, "body"),
                 row(f"c{k}", 100 * k, 1000 * k + 2, "chunk")]
    fake = store(rows)
    candidates = [ranked(r) for r in rows if r["id"].startswith("c")]
    out = shape(*se.assemble_groups_sync(candidates, [], Catalog({"d": outlined(nodes)})))
    assert out == ([(f"c{k}", None) for k in range(1, 6)], [])           # the fork's output (closing U unanchored)
    assert coverage_pages(fake, 1) == [[100 * k - 20] for k in range(1, 6)]


def test_a_row_that_fails_to_convert_during_coverage_caches_nothing(store, monkeypatch):
    # reading order Alpha@1, Zeta@10, Beta@2, Upsilon@3; chunk on page 4; Beta's heading row fails to convert
    rows = [row("hAl", 1, 1, "Alpha"), row("hB", 2, 2, "Beta"), row("u", 3, 3, "three"), row("c", 4, 4, "chunk"),
            row("hZ", 10, 10, "Zeta")]
    store(rows)
    as_chunk = se._as_chunk

    def converting(cid, payload):
        if cid == "hB":
            raise ValueError("unreadable row")
        return as_chunk(cid, payload)
    monkeypatch.setattr(se, "_as_chunk", converting)
    doc = outlined([node(0, "Alpha", 1, 1), node(1, "Zeta", 1, 10), node(2, "Beta", 1, 2), node(3, "Upsilon", 1, 3)])
    out = shape(*se.assemble_groups_sync([ranked(rows[3])], [], Catalog({"d": doc})))
    assert out == ([("c", None)], [])                                     # the fork's output: kept alone
    assert 2 not in doc.pages


def test_a_bookmark_page_that_is_not_a_number_before_the_owner_is_never_read(store):
    rows = [row("hA", 1, 1, "Alpha"), row("a1", 2, 2, "alpha body"), row("c", 3, 3, "chunk"), row("hB", 5, 5, "Beta")]
    store(rows)
    doc = outlined([node(0, "Preface", 1, "ii"), node(1, "Alpha", 1, 1), node(2, "Beta", 1, 5)])
    out = shape(*se.assemble_groups_sync([ranked(rows[2])], [], Catalog({"d": doc})))
    assert out == ([("hA", "section:d:1"), ("a1", "section:d:1"), ("c", "section:d:1")],   # the fork's output
                   [{"id": "section:d:1", "anchor": "c", "expected": ["hA", "a1", "c"], "members": ["hA", "a1", "c"],
                     "routed": False}])


# reading order A@1, C@50 (anchored), then U5..U8 without a heading chunk; chunk on page 10: the walk misses
# pages 7, 6, 5 and 1, the owner is A, and its segment closes at the anchored C@50 — the chunk is grouped
FAIL_NODES = [node(0, "Alpha", 1, 1), node(1, "Gamma", 1, 50), *[node(i - 3, f"Upsilon {i}", 1, i) for i in range(5, 9)]]


def fail_rows(per_page=1):
    return [row("hA", 1, 1, "Alpha"), row("a1", 2, 2, "alpha"),
            *[row(f"u{p}-{i:03d}", p, 10 * p + i, f"body {p}") for p in range(5, 9) for i in range(per_page)],
            row("c", 10, 100, "chunk"), row("hC", 50, 500, "Gamma")]


def test_a_failed_coverage_is_tried_once_and_the_walk_completes_lazily(store, caplog):
    fake = store(fail_rows(), fail_searches={1})                          # the first coverage fetch
    package, manifests, _outcomes = se.assemble_groups_sync([ranked(fail_rows()[-2])], [], Catalog({"d": outlined(FAIL_NODES)}))
    assert [m["anchor"] for m in manifests] == ["c"] and "c" in manifests[0]["members"]
    assert coverage_pages(fake, 0) == [list(range(8, 51)), [7], [7], [6], [5], [1], [2, 3, 4]]
    assert caplog.text.count("walk coverage failed for doc d") == 1


def test_a_short_requery_during_coverage_is_logged_and_the_walk_completes(store, caplog):
    rows = fail_rows(per_page=150)
    fake = store(rows, short_requery=True)
    package, manifests, _outcomes = se.assemble_groups_sync([ranked(rows[-2])], [], Catalog({"d": outlined(FAIL_NODES)}))
    assert [m["anchor"] for m in manifests] == ["c"] and len(manifests[0]["members"]) == 2 + 600 + 1
    # coverage [7] then [6, 5] (300 rows: the sized re-query comes back short), then plain page fetches
    assert [s["pages"] for s in fake.searches][1:] == [[7], [5, 6], [5, 6], [6], [5], [1], [2, 3, 4]]
    assert caplog.text.count("walk coverage failed for doc d") == 1 and "returned 299 of 300" in caplog.text


def test_no_fetch_without_an_outline_or_on_a_catalog_turn(store):
    fake = store(WALK_ROWS)
    chunk = ranked(WALK_ROWS[-2])
    assert se.assemble_groups_sync([chunk], [], Catalog({"d": None}))[0] == [chunk]
    assert se.assemble_groups_sync([chunk], [], Catalog({"d": outlined(WALK_NODES)}), group_selected=False)[0] == [chunk]
    assert se.assemble_groups_sync([], [], Catalog({"d": outlined(WALK_NODES)})) == ([], [], [])
    assert fake.searches == []


# The batch-dependent duplicate (part 1, an intentional difference from the fork): A@1, B@2, U@3, C@5 with B's
# heading chunk spanning pages 2-3; chunks on pages 5 and 1. The fork stores B's heading twice (fetched via
# page 2, then via page 3 by the walk), B unanchors and no group forms: ([("c1", None), ("a1", None)], []).
DUPLICATE_ROWS = [row("hA", 1, 1, "Alpha"), row("a1", 1, 2, "alpha body"), row("hB", [2, 3], 3, "Beta"),
                  row("u1", 3, 5, "three"), row("c1", 5, 8, "five")]
DUPLICATE_NODES = [node(0, "Alpha", 1, 1), node(1, "Beta", 1, 2), node(2, "Upsilon", 1, 3), node(3, "Gamma", 1, 5)]


def test_a_heading_spanning_two_pages_anchors_whatever_the_batches(store):
    store(DUPLICATE_ROWS)
    candidates = [ranked(DUPLICATE_ROWS[4]), ranked(DUPLICATE_ROWS[1])]
    out = shape(*se.assemble_groups_sync(candidates, [], Catalog({"d": outlined(DUPLICATE_NODES)})))
    assert out == ([("c1", None), ("hA", "section:d:0"), ("a1", "section:d:0")],
                   [{"id": "section:d:0", "anchor": "a1", "expected": ["hA", "a1"], "members": ["hA", "a1"],
                     "routed": False}])


# Routing then assembly on one catalog, two documents, several candidates (fork output, b004497f4)
EQUIV_YANG_ROWS = [row(c["chunk_id"], c["page_num_int"], int(c["chunk_order_int"]), c["content_with_weight"], doc="yang")
                   for page in sorted(YANG.pages) for c in YANG.pages[page]]
EQUIV_ROWS = EQUIV_YANG_ROWS + [{**r, "doc_id": "walk"} for r in WALK_ROWS] + [
    {**r, "doc_id": "nm", "id": "nm-" + r["id"]} for r in
    (row("hA", 2, 20, "Alpha"), row("a1", 3, 30, "alpha"), row("u1", 4, 40, "four"), row("c5", 5, 50, "five"),
     row("hC", 6, 60, "Gamma"), row("hB", 100, 1000, "Beta"))]
EQUIV_GOLDEN = (
    [("h51", "section:yang:1"), ("hp", "section:yang:1"), ("fact1", "section:yang:1"), ("fact2", "section:yang:1"),
     ("hp2", "section:yang:4"), ("pow", "section:yang:4"), ("nm-hA", "section:nm:0"), ("nm-a1", "section:nm:0"),
     ("nm-u1", "section:nm:0"), ("nm-c5", "section:nm:0"), ("nm-hC", "section:nm:0"), ("u10", None), ("u3", None),
     ("h53", None)],
    [{"id": "section:yang:1", "anchor": None, "expected": ["h51", "hp", "fact1", "fact2"],
      "members": ["h51", "hp", "fact1", "fact2"], "routed": True},
     {"id": "section:yang:4", "anchor": "pow", "expected": ["hp2", "pow"], "members": ["hp2", "pow"], "routed": False},
     {"id": "section:nm:0", "anchor": "nm-c5", "expected": ["nm-hA", "nm-a1", "nm-u1", "nm-c5", "nm-hC"],
      "members": ["nm-hA", "nm-a1", "nm-u1", "nm-c5", "nm-hC"], "routed": False}])


def test_routing_then_assembly_equals_the_fork(store, docs):
    store(EQUIV_ROWS)
    catalog = Catalog({"yang": outlined(YANG.nodes, "yang"), "walk": outlined(WALK_NODES, "walk"),
                           "nm": outlined([node(0, "Alpha", 1, 2), node(1, "Beta", 1, 100), node(2, "Upsilon", 1, 4),
                                           node(3, "Gamma", 1, 6)], "nm")})
    docs(["yang", "walk", "nm"])
    routed = resolve("5.1 Decoctions", catalog)
    by_id = {r["id"]: r for r in EQUIV_ROWS}
    candidates = [ranked(by_id[i]) for i in ("pow", "nm-c5", "u10", "fact1", "u3", "nm-a1", "fact2", "h53")]
    out = shape(*se.assemble_groups_sync(candidates, routed, catalog))
    assert out == EQUIV_GOLDEN
