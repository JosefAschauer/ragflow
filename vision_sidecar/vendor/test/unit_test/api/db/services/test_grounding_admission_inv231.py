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
"""Invariant 231, slice S-B (B2a): enumerate → admit → fragment on metadata, by unit (plan §4.4 B2 rows P*, T3).

The spec enumerator tags every spec with its unit and member set and keys its dedupe by unit (G11, G12); glue stays
inside one unit (G13); the page clause (U-P, G1) is one predicate shared with the invariant 196 count; admission
counts units (G16, G17) with no trailing cut, and a single call admits unit by unit (G10b); the parse path's
reassignment is restricted to the call's carried members while the index path keeps the whole package (G21b); the
preflight is an existence check with no image bound (P4). The eager loader's T3 went with the loader (B2b-2b, O-l):
§2.5 is pinned on `load_fragment_images` (T1/T2, `test_grounding_waves_inv231.py`).
One pin per row; each names the mutation it kills."""
import asyncio
import logging

import pytest

import api.db.services.grounding_fragments as gf
from api.db.services import vision_pipeline as vp
from api.db.services.evidence_units import EvidenceUnit
from rag.utils.vision_frame import VISION_CROP_VERSION_FIELD
from rag.utils.vision_rag import VISION_REGION_CHUNK_ID_FIELD

pytestmark = pytest.mark.p1


def unit(uid, *indices, rank=0):
    return EvidenceUnit(id=uid, kind="selected" if len(indices) > 1 else "singleton", indices=tuple(indices),
                        member_ids=tuple(f"c{i}" for i in indices), expected_ids=(), rank=rank, score=None,
                        scored=False)


def region(i, page, *, doc="doc-1", text="Figure text."):
    return {"id": f"c{i}", "doc_id": doc, "kb_id": "kb-1", "page_num": page, "image_id": f"crop-{i}",
            "vision_scope": "region", VISION_REGION_CHUNK_ID_FIELD: f"r{i}", VISION_CROP_VERSION_FIELD: 1,
            "content_with_weight": text}


def prose(i, page, *, doc="doc-1", text="Plain prose."):
    return {"id": f"c{i}", "doc_id": doc, "kb_id": "kb-1", "page_num": page, "content_with_weight": text}


def page_id(page, doc="doc-1"):
    return vp._derived_vision_page_image_id({"doc_id": doc, "kb_id": "kb-1"}, page)


def specs_for(chunks, units, *, page_clause=True, docs=("doc-1",), max_images=None):
    return vp._build_prompt_image_specs(chunks, max_images=max_images, prefer_source_chunk_crops=True,
                                        source_chunk_payloads={}, page_image_doc_ids=set(docs),
                                        units=units, page_clause=page_clause)


def shape(specs):
    return [(s["unit_id"], s["kind"], s["image_id"], tuple(s["members"])) for s in specs]


# --- P2, P3, P13, P20: the enumerator by unit ---------------------------------------------------------------


def test_mixed_group_is_one_unit_with_specs_in_s5_order_and_member_sets():
    """P2: a mixed group (visual + prose members) is one unit; specs in §5 order (members in flow order, page then
    crop), every spec tagged with the unit and the members it shows. Mutation: tag the unit per member predicate
    (the prose member's page under its own unit) → the unit splits → fails."""
    chunks = [region(0, 3), prose(1, 3), region(2, 4)]
    specs = specs_for(chunks, [unit("U", 0, 1, 2)])
    assert shape(specs) == [
        ("U", "page", page_id(3), (0, 1)),
        ("U", "stored", "crop-0", (0,)),
        ("U", "page", page_id(4), (2,)),
        ("U", "stored", "crop-2", (2,)),
    ]


def test_up_pages_deduped_in_unit_page_first_crop_after():
    """P3 (invariant 207 cell): under U-P a unit's pages are deduped inside the unit and every page precedes its
    member's crop. Mutation: emit the crop before the page → order fails; key the dedupe without the unit merge →
    the shared page appears twice → fails."""
    chunks = [region(0, 5), prose(1, 5), prose(2, 5)]
    specs = specs_for(chunks, [unit("U", 0, 1, 2)])
    assert [(s["kind"], s["image_id"]) for s in specs] == [("page", page_id(5)), ("stored", "crop-0")]
    assert specs[0]["members"] == [0, 1, 2]


def test_up_prose_singleton_gains_page_spec_and_reservation():
    """P13: under U-P a prose singleton with a stored page gains a page spec and counts in the invariant 196
    reservation (the same predicate). Mutation: exclude singletons from the clause → no spec, count 0 → fails."""
    chunks = [prose(0, 7)]
    specs = specs_for(chunks, [unit("c0", 0)])
    assert shape(specs) == [("c0", "page", page_id(7), (0,))]
    assert vp._image_eligible_chunk_indices(chunks, {}, page_clause=True, page_image_doc_ids={"doc-1"}) == [0]


def test_shared_page_once_per_unit_sent_to_each_unit():
    """P20 (G12): one page shared by two members of one unit is one spec with both members; shared by two units it
    is sent to each. Mutation: key the dedupe without the unit id → the second unit loses its page → fails."""
    chunks = [region(0, 9), region(1, 9), region(2, 9)]
    specs = specs_for(chunks, [unit("U1", 0, 1), unit("U2", 2, rank=1)], page_clause=False)
    pages = [(s["unit_id"], tuple(s["members"])) for s in specs if s["kind"] == "page"]
    assert pages == [("U1", (0, 1)), ("U2", (2,))]


def _stub_pages(monkeypatch, pages_by_id):
    monkeypatch.setattr(vp, "_visual_pages_for_chunk", lambda chunk, *_a, **_k: pages_by_id[chunk["id"]])


def test_merge_only_round_does_not_end_the_enumeration(monkeypatch):
    """Review F1 (G11): a page round whose only emissions are G12 merges is not the end of the pages; member 0's
    page 3 is still enumerated. Mutation: stop on a round with no new spec on the unbounded path → page 3 lost →
    fails."""
    _stub_pages(monkeypatch, {"c0": [1, 2, 3], "c1": [2]})
    specs = specs_for([prose(0, 1), prose(1, 2)], [unit("U", 0, 1)])
    assert [(s["image_id"], tuple(s["members"])) for s in specs] == [
        (page_id(1), (0,)), (page_id(2), (0, 1)), (page_id(3), (0,))]


def test_shared_continuation_page_sorts_under_the_earliest_member(monkeypatch):
    """Review F2 (RFC §5): a page first emitted by a later member and merged into by an earlier one sorts under the
    earlier member at its own page position: reading order 1, 2, 3, 4, 5. Mutation: sort by the first emitter's
    chunk index → 1, 3, 2, 4, 5 → fails."""
    _stub_pages(monkeypatch, {"c0": [1, 2, 3], "c1": [2], "c2": [4, 5]})
    specs = specs_for([prose(0, 1), prose(1, 2), prose(2, 4)], [unit("U", 0, 1, 2)])
    assert [s["image_id"] for s in specs] == [page_id(p) for p in (1, 2, 3, 4, 5)]


def test_no_units_keeps_todays_specs():
    """Default (no units): today's output, untagged, today's dedupe and today's bound (with one slot the crop takes
    the reserved last slot). Mutation: drop the bound when no units are given → the page takes the slot → fails."""
    chunks = [region(0, 9), region(1, 9)]
    build = dict(prefer_source_chunk_crops=True, source_chunk_payloads={}, page_image_doc_ids={"doc-1"})
    specs = vp._build_prompt_image_specs(chunks, max_images=2, **build)
    assert [(s["kind"], s["image_id"]) for s in specs] == [("page", page_id(9)), ("stored", "crop-0")]
    assert not any("unit_id" in s or "members" in s for s in specs)
    assert [(s["kind"], s["image_id"]) for s in vp._build_prompt_image_specs(chunks, max_images=1, **build)] == [
        ("stored", "crop-0")]


# --- P4, P5, P18, P27: eligibility and the page clause ---------------------------------------------------------


def test_unmarked_structural_sends_page():
    """P4 (invariant 208 cell on the unit path): an unmarked structural child sends the page only. Mutation: cut its
    stored crop anyway → a crop spec appears → fails."""
    chunk = region(0, 72)
    chunk.pop(VISION_CROP_VERSION_FIELD)
    chunk[VISION_REGION_CHUNK_ID_FIELD] = "parent::fig::72"
    specs = specs_for([chunk], [unit("c0", 0)], page_clause=False)
    assert [(s["kind"], s["image_id"]) for s in specs] == [("page", page_id(72))]


def test_page_clause_off_eligible_set_equals_b():
    """P5 (U-T, the production fallback): page clause off, the eligible set and the specs are B's. Mutation: leave
    the clause on → the prose member is eligible → set ⊃ B → fails."""
    chunks = [region(0, 3), prose(1, 3)]
    b_set = vp._image_eligible_chunk_indices(chunks, {})
    assert vp._image_eligible_chunk_indices(chunks, {}, page_clause=False, page_image_doc_ids={"doc-1"}) == b_set == [0]
    specs = specs_for(chunks, [unit("U", 0, 1)], page_clause=False)
    assert all(s["members"] == [0] for s in specs)


@pytest.mark.parametrize("chunks, expected", [
    pytest.param([prose(0, 3, doc="epub-1")], [], id="no-page-images-0"),
    pytest.param([prose(0, 3)], [0], id="up-page-1"),
    pytest.param([prose(0, None)], [], id="text-only-unit-no-page-0"),
    pytest.param([region(0, 3), region(1, 4)], [0, 1], id="two-eligible-singletons-2"),
])
def test_reservation_taken_before_admission_over_eligible_members(chunks, expected):
    """P18 (invariant 196, function cells): the reservation counts eligible MEMBERS by the shared predicate, before
    any admission; a document without page images and a member without a page reserve nothing; the spec builder
    shows exactly the eligible members. Mutation: drop the page requirement from `_page_clause_member` → the
    page-less prose member counts → fails. (The admitted-or-not / loaded-or-not cells are wiring, B2b.)"""
    eligible = vp._image_eligible_chunk_indices(chunks, {}, page_clause=True, page_image_doc_ids={"doc-1"})
    assert eligible == expected
    specs = specs_for(chunks, [unit(f"u{i}", i, rank=i) for i in range(len(chunks))])
    assert sorted({m for s in specs for m in s["members"]}) == expected


def test_page_specs_only_for_documents_with_page_images_at_both_callers():
    """P27 (invariant 205 at both callers): the page clause activates only for a document in the page-image set;
    an unknown set (None) never activates it. Mutation: treat None as "every document" → a page spec → fails."""
    chunks = [prose(0, 3, doc="epub-1"), prose(1, 3)]
    specs = specs_for(chunks, [unit("u0", 0), unit("u1", 1, rank=1)])
    assert [tuple(s["members"]) for s in specs] == [(1,)]
    assert vp._image_eligible_chunk_indices(chunks, {}, page_clause=True, page_image_doc_ids=None) == []
    none_specs = vp._build_prompt_image_specs(chunks, max_images=None, prefer_source_chunk_crops=True,
                                              source_chunk_payloads={}, page_image_doc_ids=None,
                                              units=[unit("u0", 0), unit("u1", 1, rank=1)], page_clause=True)
    assert none_specs == []


# --- P7, P19, P23, G10b: admission ----------------------------------------------------------------------------


def _big_unit_specs(n_pages=6):
    chunks = [region(i, 10 + i) for i in range(n_pages)]
    return chunks, specs_for(chunks, [unit("BIG", *range(n_pages))], page_clause=False)


def test_large_first_unit_enumerated_whole_admitted_whole_fragmented():
    """P7 (F1): a first unit over every limit is enumerated whole (`max_images=None`), admitted whole under a
    quota of 1, and fragmented at `per_call_budget`. Mutation: enumerate with a bound (`max_images=est_region_images`,
    here 4) → specs missing → fails."""
    chunks, specs = _big_unit_specs()
    assert len(specs) == 12  # 6 pages + 6 crops, no bound
    admitted, admitted_ids, rejected = vp.admit_units(specs, [unit("BIG", *range(6))], region_budget=1)
    assert admitted == specs and admitted_ids == ["BIG"] and rejected == []
    plan = gf.cut_fragments([unit("BIG", *range(6))], admitted, 5, 10_000,
                            member_text={i: c["content_with_weight"] for i, c in enumerate(chunks)})
    image_frags = [f for f in plan.fragments if f.is_image]
    assert len(image_frags) == 3 and sorted(s for f in image_frags for s, _ in f.specs) == list(range(12))


def test_over_cap_unit_becomes_fragments_not_one_overfull_batch():
    """P19 (G18; replaces the mega-candidate guard and the "own over-full batch" rule): an over-cap unit is admitted
    whole and cut into fragments of at most `per_call_budget`. Mutation: restore the guard (keep
    `unit_specs[:per_call_budget]`) → specs lost → fails."""
    chunks, specs = _big_unit_specs(3)
    admitted, _, _ = vp.admit_units(specs, [unit("BIG", 0, 1, 2)], region_budget=25)
    assert len(admitted) == 6
    plan = gf.cut_fragments([unit("BIG", 0, 1, 2)], admitted, 2, 10_000,
                            member_text={i: c["content_with_weight"] for i, c in enumerate(chunks)})
    assert [len(f.specs) for f in plan.fragments if f.is_image] == [2, 2, 2]


def test_cross_document_quota_counts_units():
    """P23 (G16): two documents compete for the quota by UNIT count over the complete enumeration. doc A has two
    singletons ranked first, doc B one 3-member unit; quota 2 → one unit per document. Mutation: take the flat rank
    slice (no per-document quota) → both A singletons → fails."""
    chunks = [region(0, 1, doc="A"), region(1, 2, doc="A"),
              region(2, 1, doc="B"), region(3, 2, doc="B"), region(4, 3, doc="B")]
    units = [unit("UA1", 0), unit("UA2", 1, rank=1), unit("UB", 2, 3, 4, rank=2)]
    specs = specs_for(chunks, units, page_clause=False, docs=("A", "B"))
    admitted, admitted_ids, rejected = vp.admit_units(specs, units, region_budget=2)
    assert admitted_ids == ["UA1", "UB"] and rejected == ["UA2"]
    assert len([s for s in admitted if s["unit_id"] == "UB"]) == 6  # the B unit whole


def test_single_call_admission_unit_by_unit_first_partial_rest_not_admitted():
    """G10b: a single call admits unit by unit in rank order; the first unit that does not fit is partial, later
    units are not admitted. Mutation: round-robin across units (today's fairness) → the second unit gets a slot →
    fails."""
    chunks = [region(0, 1), region(1, 2), region(2, 3)]
    units = [unit("U1", 0, 1), unit("U2", 2, rank=1)]
    specs = specs_for(chunks, units, page_clause=False)
    admitted, partial, rejected = vp.admit_units_single_call(specs, units, max_images=3)
    assert [s["unit_id"] for s in admitted] == ["U1", "U1", "U1"]
    assert partial == "U1" and rejected == ["U2"]


# --- P21: glue --------------------------------------------------------------------------------------------------


def _crop(unit_id, member, box):
    return {"kind": "page-crop", "image_id": "P", "page_num": 1, "bbox": box, "frame_image_id": "P",
            "chunk_index": member, "unit_id": unit_id, "members": [member]}


def test_glue_refused_across_units():
    """P21 (G13): two adjacent table-fragment crops glue only inside one unit; the glued spec carries both members.
    Mutation: glue by page only → the two units' crops merge → fails."""
    header, body = (100, 100, 500, 130), (100, 132, 500, 400)
    assert vp._bboxes_are_adjacent_table_fragments(header, body)
    across = vp._glue_adjacent_region_crop_specs([_crop("U1", 0, header), _crop("U2", 1, body)])
    assert len(across) == 2
    within = vp._glue_adjacent_region_crop_specs([_crop("U1", 0, header), _crop("U1", 1, body)])
    assert len(within) == 1 and within[0]["members"] == [0, 1]


# --- P16, P17: G21b ---------------------------------------------------------------------------------------------


def _visual(i, text):
    return {"id": f"c{i}", "doc_id": "d", "kb_id": "kb-1", "page_num": 4, "doc_type_kwd": "figure",
            "image_id": f"img-{i}", "content_with_weight": text}


_PAGE_CHUNKS = [_visual(0, "Ginger root dried slices"), _visual(1, "Cinnamon twig bark warming channels")]
_RAW = "[Region 0 | Page 4 | Identifier: EXPLICIT: Cinnamon twig] Cinnamon twig bark warming channels."


def test_parse_reassignment_restricted_to_carried_set_logs_outside_owner(caplog):
    """P16 (G21b parse path): a block whose owner (chunk 1) is outside the call's carried set stays on the parser's
    owner, logged. Mutation: pass all indices → the block moves to chunk 1 → fails."""
    assert vp.chunk_is_visual_artifact(_PAGE_CHUNKS[0])
    with caplog.at_level(logging.INFO):
        kept = vp._parse_grounded_regions(_RAW, {0}, _PAGE_CHUNKS, targets={0})
    assert kept.startswith("[Evidence 0,")
    assert "outside the call's carried members" in caplog.text


def test_index_path_targets_all_indices_unchanged():
    """P17 (G21b index path): `_index_grounded_evidence` keeps the whole-package search, passed explicitly; with no
    target set the parse path is today's too. Mutation: pass a carried set on the index path → the block stays on
    slot 1's chunk → fails."""
    assert vp._parse_grounded_regions(_RAW, {0}, _PAGE_CHUNKS).startswith("[Evidence 1,")
    raw = "[Image 1 | Page 4 | Identifier: EXPLICIT: Cinnamon twig] Cinnamon twig bark warming channels."
    assert vp._index_grounded_evidence(raw, _PAGE_CHUNKS).startswith("[Evidence 1,")


# --- P12: the preflight ---------------------------------------------------------------------------------------


def test_preflight_short_circuits_without_max_images(monkeypatch):
    """P11/P12 (P4): the preflight takes no image bound, stops at the first eligible spec and answers for a first
    unit larger than any budget. Mutation: enumerate everything (no short-circuit) → more than one spec built →
    fails; pass the caller's budget (0 here) → [] → fails."""
    seen = {}
    real = vp._build_prompt_image_specs

    def build(chunks, **kwargs):
        seen["max_images"] = kwargs.get("max_images")
        out = real(chunks, **kwargs)
        seen["built"] = len(out)
        return out

    monkeypatch.setattr(vp, "_build_prompt_image_specs", build)
    chunks = [region(i, 10 + i) for i in range(6)]
    ids = asyncio.run(vp._prompt_image_ids(chunks))
    assert ids and seen == {"max_images": 1, "built": 1}


def test_preflight_enumeration_error_is_false(monkeypatch, caplog):
    """P12: an enumeration error is logged with its traceback and the preflight is falsy (today's text path).
    Mutation: let it raise → the turn errors → fails; swallow it unlogged → no record → fails (review F3)."""
    def boom(*_a, **_kw):
        raise RuntimeError("enumerator down")

    monkeypatch.setattr(vp, "_build_prompt_image_specs", boom)
    with caplog.at_level(logging.ERROR):
        assert asyncio.run(vp._prompt_image_ids([region(0, 1)])) == []
    record = next(r for r in caplog.records if "multimodal preflight enumeration failed" in r.getMessage())
    assert record.exc_info and "enumerator down" in str(record.exc_info[1])
