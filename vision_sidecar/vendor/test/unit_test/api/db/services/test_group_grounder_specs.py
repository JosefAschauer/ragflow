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
"""Slice 7: a tier1 artifact-group GROUP enters the VLM grounder as ONE panel image
(display_image_id) occupying ONE slot and ONE [Region] locator — never N member crops,
no union rectangle, no extra page image. Off by default (no GROUPs unless enrichment on)."""

from api.db.services.vision_pipeline import (
    _build_prompt_image_specs,
    _direct_chunk_image_id,
    _glue_adjacent_region_crop_specs,
    _has_image_eligible_evidence,
    _image_eligible_chunk_indices,
    _multimodal_evidence_summary,
    _pages_per_chunk,
    _text_only_chunk_indices,
    _visual_pages_for_chunk,
)


def _group(gid="g1", doc="d1", panel="kb1-g1.display.v1"):
    return {"id": gid, "doc_id": doc, "vision_scope": "group", "artifact_group_id": gid,
            "display_image_id": panel, "image_id": "", "content_with_weight": "joined OCR"}


def _figure(cid="f1", doc="d1", img="kb1-fig", page=3):
    # A ranked figure chunk exposes its crop on `image_id` (search.py _build_ranked_chunk).
    return {"id": cid, "doc_id": doc, "image_id": img, "doc_type_kwd": "figure", "page_num_int": [page]}


# ---- 7b: exclusive one-panel emitter ----

def test_group_emits_exactly_one_stored_panel_spec():
    specs = _build_prompt_image_specs([_group()], max_images=10)
    assert len(specs) == 1
    s = specs[0]
    assert s["kind"] == "stored" and s["image_id"] == "kb1-g1.display.v1"
    assert s["artifact_group_id"] == "g1" and s["chunk_index"] == 0 and s["doc_id"] == "d1"
    assert "bbox" not in s and s.get("page_num") is None  # never a page/crop spec


def test_panelless_group_emits_no_spec():
    specs = _build_prompt_image_specs([_group(panel="")], max_images=10)
    assert specs == []  # OCR-only: no display panel -> no grounder image


def test_malformed_group_missing_gid_emits_no_panel():
    g = _group()
    g["artifact_group_id"] = ""  # broken GROUP
    assert _build_prompt_image_specs([g], max_images=10) == []


def test_group_takes_one_slot_beside_a_figure_and_does_not_starve_it():
    specs = _build_prompt_image_specs([_group(), _figure()], max_images=10)
    kinds = [(s.get("artifact_group_id") or s.get("image_id")) for s in specs]
    assert "g1" in kinds  # the GROUP panel is present as one spec
    # the figure still contributes (its page/crop specs), GROUP burned only one slot
    assert any(s.get("image_id") == "kb1-fig" or s.get("kind") in {"page", "page-crop", "stored"} for s in specs)


def test_two_groups_same_panel_id_stay_two_specs():
    # codex P0: two distinct GROUPs that (defensively) share a panel image_id must not
    # collapse into one spec — artifact_group_id is in the add_spec dedupe key.
    g2 = _group(gid="g2", doc="d2", panel="kb1-g1.display.v1")
    specs = _build_prompt_image_specs([_group(), g2], max_images=10)
    assert {s["artifact_group_id"] for s in specs} == {"g1", "g2"}


# ---- 7a: eligibility + text-only classification ----

def test_group_with_panel_is_image_eligible_and_not_text_only():
    chunks = [_group()]
    assert _has_image_eligible_evidence(_group(), {}) is True
    assert _text_only_chunk_indices(chunks) == []          # not [Text K]
    assert _image_eligible_chunk_indices(chunks) == [0]     # delegates to _has_image_eligible_evidence


def test_panelless_group_is_not_eligible_and_is_text_only():
    g = _group(panel="")
    assert _has_image_eligible_evidence(g, {}) is False
    assert _text_only_chunk_indices([g]) == [0]             # OCR-only -> [Text K]


def test_group_with_stray_image_id_but_no_panel_is_ocr_only():
    # codex P1: eligibility and the emitter must agree. A GROUP with a legacy image_id
    # but no display panel must be OCR-only ([Text K]) — NOT image-eligible-but-unemitted
    # (which would drop it from both the image stack AND the locator).
    g = _group(panel="")
    g["image_id"] = "kb1-stray"  # a stray legacy image id, no display panel
    assert _has_image_eligible_evidence(g, {}) is False
    assert _text_only_chunk_indices([g]) == [0]
    assert _build_prompt_image_specs([g], max_images=10) == []


def test_group_with_panel_but_no_gid_is_ocr_only():
    # codex P1: a panel but no artifact_group_id is malformed -> not emittable ->
    # OCR-only, and never a phantom image-eligible entry with no spec.
    g = _group()
    g["artifact_group_id"] = ""
    assert _has_image_eligible_evidence(g, {}) is False
    assert _text_only_chunk_indices([g]) == [0]
    assert _build_prompt_image_specs([g], max_images=10) == []


# ---- 7c: evidence summary (one artifact; no two-GROUP collapse) ----

def test_no_specs_summary_keeps_two_groups_distinct():
    # Two GROUPs, same doc, no page, empty image_id, scope=group -> only the 5th
    # (artifact_group_id) key element keeps them as two [Region] lines.
    summary = _multimodal_evidence_summary([_group(gid="g1"), _group(gid="g2")])
    assert summary.count("[Region ") == 2


def test_with_specs_summary_labels_group_as_one_artifact():
    specs = _build_prompt_image_specs([_group()], max_images=10)
    summary = _multimodal_evidence_summary([_group()], image_specs=specs)
    assert "(one artifact)" in summary and "scope=" not in summary  # not a per-page/scope breakdown


# ---- 7d: guarded page-image paths ----

def test_direct_chunk_image_id_refuses_group_panel():
    assert _direct_chunk_image_id(_group()) == ""          # panel never feeds page context / citation gold
    assert _direct_chunk_image_id(_figure()) == "kb1-fig"   # non-GROUP unaffected


def test_glue_skips_group_spec():
    # A GROUP spec (even if it somehow carried a bbox) must never be glued to a crop.
    # A header sliver above a table body in one page frame (invariant 208): the pair glues unless it is a GROUP.
    group_spec = {"kind": "stored", "image_id": "kb1-g1.display.v1", "artifact_group_id": "g1",
                  "vision_scope": "group", "page_num": 1, "bbox": [0, 0, 400, 20], "frame_image_id": "kb1-page"}
    crop_spec = {"kind": "page-crop", "image_id": "kb1-page", "page_num": 1, "doc_id": "d1", "bbox": [0, 22, 400, 200],
                 "frame_image_id": "kb1-page"}
    control = {k: v for k, v in group_spec.items() if k not in {"artifact_group_id", "vision_scope"}}
    assert len(_glue_adjacent_region_crop_specs([control, dict(crop_spec)], {})) == 1  # the pair does glue
    out = _glue_adjacent_region_crop_specs([group_spec, crop_spec], {})
    assert any(s.get("artifact_group_id") == "g1" for s in out)  # GROUP spec preserved, not unioned
    assert len(out) == 2  # nothing glued


# ---- budget: a GROUP is one unit ----

def test_group_visual_pages_is_single_none_entry():
    assert _visual_pages_for_chunk(_group(), {}) == [None]   # one slot, regardless of member pages
    assert _pages_per_chunk([_group()], {}) == [1]           # budget counts the GROUP as 1
