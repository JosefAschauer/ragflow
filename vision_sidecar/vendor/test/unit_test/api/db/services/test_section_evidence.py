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
    package, manifests = se.assemble_groups_sync(ranked, routed, catalog)
    assert [c["chunk_id"] for c in package] == ["h51", "hp", "fact1", "fact2", "hp2", "pow", "v"]
    assert [(m["routed"], m["anchor"]) for m in manifests] == [(True, None), (False, "pow")]
    assert package[5] is ranked[0]                                   # the ranked chunk itself, scores intact
    assert SECTION_GROUP_KEY not in package[-1]


def test_a_ranked_chunk_forms_its_group_from_positions_and_its_stored_row():
    # the retrieval shape: positions only — no page_num_int, no flow ordinal
    ranked = {"chunk_id": "pow", "doc_id": "yang", "positions": [[21, 10, 90, 300, 320]], "content_with_weight": "Ground",
              "similarity": 0.91}
    package, manifests = se.assemble_groups_sync([ranked], [], Catalog({"yang": YANG}))
    assert [c["chunk_id"] for c in package] == ["hp2", "pow"] and package[1] is ranked
    assert manifests[0]["anchor"] == "pow"


def test_a_chunk_already_in_the_package_is_not_repeated_by_a_later_group():
    unplaced = {"chunk_id": "fact1", "doc_id": "yang", "content_with_weight": "Place the dry herbs"}  # no page: stays single
    package, manifests = se.assemble_groups_sync([unplaced, ck("fact2", 21, 156, "Pour")], [], Catalog({"yang": YANG}))
    assert [c["chunk_id"] for c in package] == ["fact1", "hp", "fact2"]
    assert manifests[0]["expected"] == ["hp", "fact1", "fact2"]          # completeness still counts it (union)


def test_catalog_turn_groups_only_the_routed_section(docs):
    docs(["yang"])
    catalog = Catalog({"yang": YANG})
    package, manifests = se.assemble_groups_sync([ck("pow", 21, 171, "Ground")], [], catalog, group_selected=False)
    assert [c["chunk_id"] for c in package] == ["pow"] and manifests == []


def test_segment_lookup_failure_keeps_the_chunk_alone():
    package, manifests = se.assemble_groups_sync([ck("pow", 21, 171, "Ground")], [], Catalog({}, broken=["yang"]))
    assert [c["chunk_id"] for c in package] == ["pow"] and manifests == []


def test_completeness_is_a_union_and_drives_the_note(docs):
    docs(["yang"])
    catalog = Catalog({"yang": YANG})
    routed = resolve("5.1 Decoctions", catalog)
    _package, manifests = se.assemble_groups_sync([], routed, catalog)
    emission = [{"id": i, "status": "full"} for i in ("h51", "hp", "fact1", "fact2")] + [{"id": manifests[0]["id"], "status": "group:complete"}]
    report = se.group_completeness(manifests, emission)
    assert report[0]["status"] == "complete"
    assert se.unresolved_reference_items(routed, report) == []
    emission[3] = {"id": "fact2", "status": "dropped:group_over_budget"}
    emission[-1] = {"id": manifests[0]["id"], "status": "group:over_budget"}
    (item,) = se.unresolved_reference_items(routed, se.group_completeness(manifests, emission))
    assert item["status"] == "over_budget"
    note = se.render_unresolved_note([item, {"reference": "9.9 Foo", "status": "no_match", "candidates": []}])
    assert "5.1 Decoctions" in note and "9.9 Foo" in note and "too long" in note and "no heading" in note
    assert se.render_unresolved_reply([item]) == ""                  # over-budget is answered, not an empty reply
    assert "9.9 Foo" in se.render_unresolved_reply([{"reference": "9.9 Foo", "status": "no_match", "candidates": []}])
