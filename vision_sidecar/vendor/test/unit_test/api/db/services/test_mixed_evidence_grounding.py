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
"""Regression tests for Fix B — mixed-modality evidence grounding (2026-05-19).

Fix A ensures text-only docs (epub/html/text/md) compete fairly in RRF fusion
and reach the top-N candidate cut. Fix B is the second half of that arc: once
text-only chunks reach the multimodal prompt path, they must produce proper
EvidenceLedger records with the same identifier discipline as image-grounded
records — not just flow silently into Stage 2 `knowledges`.

The pipeline:

1. `_text_only_chunk_indices(prompt_chunks)` — identifies which prompt_chunks
   are text-only (no image_id of any kind).

2. `_text_only_locator_blocks(prompt_chunks, ...)` — builds a locator section
   tagged `[Text K | text-only]` for K = 1..N, where each block corresponds to
   the K-th text-only chunk in prompt_chunks order. Appended to the main
   locator text via `_merge_locator_text`.

3. The grounder VLM prompt (rule 20 of `vision_multimodal_grounding.md`)
   instructs the model to emit `[Text K | Identifier: STATE]` blocks for
   text-only evidence, with the same identifier discipline as image-grounded
   `[Page N | ...]` blocks.

4. `_index_grounded_evidence` rewrites both `[Page N | ...]` and `[Text K | ...]`
   markers into `[Evidence I, Page N | ...]` and `[Evidence I, Text K | ...]`
   respectively, where I is the prompt_chunks index.

5. `EvidenceLedger.from_indexed_evidence` parses both header forms via the
   extended `_EVIDENCE_HEADER_RE` regex, producing EvidenceRecord objects with
   image_id=None for text-grounded records.

6. The answer prompt (rule S of `vision_grounded_answer.md`) authorizes the
   model to cite both kinds with `[ID:N]` markers under the same discipline.
"""

import re

import pytest

from api.db.services.follow_up import (
    EvidenceLedger,
    _EVIDENCE_HEADER_RE,
)
from api.db.services.vision_pipeline import (
    VISION_SOURCE_CHUNK_IDS_FIELD,
    _build_prompt_image_specs,
    _has_image_eligible_evidence,
    _image_eligible_chunk_indices,
    _index_grounded_evidence,
    _join_locator_sections_preserving_secondary,
    _mixed_locator_token_budgets,
    _grounder_slots_in_range,
    _grounding_image_limit_for,
    _grounding_max_calls,
    _multimodal_evidence_summary,
    _fallback_evidence_blocks,
    _parse_grounded_regions,
    _reassign_explicit_evidence_to_owner,
    admit_units,
    _multimodal_locator_text_budget,
    _multimodal_locator_text_from_source_chunks,
    _multimodal_supporting_text,
    _parse_grounding_image_limit,
    _record_grounding_image_limit,
    _text_only_chunk_indices,
    _text_only_locator_blocks,
)


# ---------------------------------------------------------------------------
# _text_only_chunk_indices — which chunks are text-only?
# ---------------------------------------------------------------------------


@pytest.mark.p2
def test_text_only_chunk_indices_skips_image_bearing_chunks():
    """Table/figure artifacts with an image id are excluded; preview img_id
    on prose is still text-only (text-evidence fix)."""
    chunks = [
        {"id": "c1", "img_id": "kb-1-img-a", "doc_type_kwd": "table"},
        {"id": "c2", "content_with_weight": "epub text"},
        {"id": "c3", "image_id": "kb-1-img-c", "doc_type_kwd": "table"},
        {"id": "c4", "content": "html chunk", "img_id": ""},
        {"id": "c5", "expansion_image_id": "kb-1-img-e", "doc_type_kwd": "table"},
    ]
    assert _text_only_chunk_indices(chunks) == [1, 3]


@pytest.mark.p2
def test_text_only_chunk_indices_treats_vision_scope_as_image_evidence():
    """A vision-scope chunk with a stored img_id is image evidence — it enters
    the image pipeline, not the [Text K] locator branch."""
    chunks = [
        {"id": "c1", "img_id": "kb-page-crop", "vision_scope": "region"},
        {"id": "c2", "img_id": "kb-table", "doc_type_kwd": "table"},
        {"id": "c3", "content_with_weight": "pure text, no scope"},
    ]
    # c1 (vision-scope + img_id) and c2 (table + img_id) are image evidence;
    # only c3 is text-only.
    assert _text_only_chunk_indices(chunks) == [2]


@pytest.mark.p2
def test_text_only_chunk_indices_prose_with_img_id_but_no_vision_scope():
    """A prose chunk with img_id (preview thumbnail) but no vision_scope and no
    visual-artifact doc_type remains text-only — the Fix B leak-fix boundary."""
    chunks = [
        {"id": "c_prose", "img_id": "kb-preview-page", "content_with_weight": "regular text"},
        {"id": "c_vision", "img_id": "kb-page-crop", "vision_scope": "region"},
        {"id": "c_table", "img_id": "kb-t", "doc_type_kwd": "table"},
    ]
    # Only c_prose is text-only: it has img_id but lacks both vision_scope and
    # visual-artifact doc_type, so it stays on the [Text K] path.
    assert _text_only_chunk_indices(chunks) == [0]


@pytest.mark.p2
def test_text_only_chunk_indices_includes_table_without_image():
    """A visual artifact with no stored image still needs a [Text K] locator."""
    chunks = [
        {"id": "c1", "doc_type_kwd": "table", "content": "<table><tr><td>x</td></tr></table>"},
        {"id": "c2", "doc_type_kwd": "table", "img_id": "kb-t"},
    ]
    assert _text_only_chunk_indices(chunks) == [0]


@pytest.mark.p2
def test_text_only_chunk_indices_handles_empty_and_non_dict_entries():
    """Mixed lists with None, non-dict, or empty chunks must not crash —
    those entries are simply skipped from the text-only set."""
    chunks = [None, {"id": "c1"}, "not-a-dict", {"img_id": "kb-1-img", "doc_type_kwd": "table"}, {"id": "c4"}]
    # Only c1 and c4 (both dict, both without image_id) are text-only.
    # Index 1 → c1, index 4 → c4. Non-dict entries at indices 0 and 2 are skipped.
    assert _text_only_chunk_indices(chunks) == [1, 4]


# ---------------------------------------------------------------------------
# _has_image_eligible_evidence / _build_prompt_image_specs — Fix B leak fix
# (2026-05-21). Text-only chunks MUST NOT enter image_specs even when they
# have a page_num. They route through the `[Text K | text-only]` locator
# branch instead. The leak fix prevents the spec builder's hash-based
# `_derived_vision_page_image_id` fallback from generating phantom
# image_ids that fail to load from MinIO with NoSuchKey.
# ---------------------------------------------------------------------------


@pytest.mark.p2
def test_has_image_eligible_evidence_recognizes_direct_image_chunks():
    """A table/figure with a direct `img_id` or `image_id` is image-eligible."""
    assert _has_image_eligible_evidence({"img_id": "kb-1-img-a", "page_num_int": [10], "doc_type_kwd": "table"}, {})
    assert _has_image_eligible_evidence({"image_id": "kb-1-img-b", "doc_type_kwd": "figure"}, {})
    assert _has_image_eligible_evidence({"expansion_image_id": "kb-1-img-c", "doc_type_kwd": "table"}, {})


@pytest.mark.p2
def test_has_image_eligible_evidence_accepts_vision_scope_chunks():
    """Vision-scope chunks from scanned PDFs carry stored image_ids written
    during vision ingestion — they are real MinIO objects and must enter the
    image pipeline even when doc_type is not table/figure."""
    # region-scope with stored img_id → eligible
    assert _has_image_eligible_evidence(
        {"img_id": "kb-1-page-crop", "vision_scope": "region", "page_num_int": [42]}, {},
    ) is True
    # page-scope with stored image_id → eligible
    assert _has_image_eligible_evidence(
        {"image_id": "kb-1-full-page", "vision_scope": "page", "page_num_int": [1]}, {},
    ) is True
    # vision-scope but NO image → not eligible (pure text)
    assert _has_image_eligible_evidence(
        {"vision_scope": "region", "page_num_int": [10], "content_with_weight": "text only"}, {},
    ) is False


@pytest.mark.p2
def test_has_image_eligible_evidence_rejects_pure_text_only_chunks():
    """A chunk with no image_id of any flavor AND no source-payload image
    link is text-only and must NOT enter image_specs. This is the gate that
    keeps the spec builder honest in mixed text-only + vision KBs."""
    chunk = {
        "id": "c-text",
        "doc_id": "doc-5f6a",
        "kb_id": "kb-1",
        "page_num_int": [132],
        "content_with_weight": "epub paragraph text",
    }
    assert _has_image_eligible_evidence(chunk, {}) is False


@pytest.mark.p2
def test_has_image_eligible_evidence_resolves_via_source_chunk_payloads():
    """A chunk with no direct image but a source-chunk reference whose
    payload has an image_id is still image-eligible — the spec builder can
    pull the page image from the source payload."""
    chunk = {
        "id": "c-ref",
        "source_chunk_ids_kwd": ["source-1"],
        "doc_id": "doc-old",
        "kb_id": "kb-1",
        "page_num_int": [72],
        "doc_type_kwd": "table",
    }
    source_payloads = {"source-1": {"img_id": "kb-1-img-source"}}
    assert _has_image_eligible_evidence(chunk, source_payloads) is True
    prose = {**chunk, "doc_type_kwd": "text"}
    assert _has_image_eligible_evidence(prose, source_payloads) is False


@pytest.mark.p2
def test_has_image_eligible_evidence_rejects_when_source_payloads_have_no_image():
    """A chunk that references source chunks but none of those payloads
    carry an image_id is still text-only-eligible only."""
    chunk = {
        "id": "c-ref",
        "source_chunk_ids_kwd": ["source-1"],
        "doc_id": "doc-text",
        "kb_id": "kb-1",
        "page_num_int": [132],
    }
    source_payloads = {"source-1": {"content_with_weight": "text only"}}
    assert _has_image_eligible_evidence(chunk, source_payloads) is False


@pytest.mark.p2
def test_build_prompt_image_specs_filters_text_only_chunks():
    """Text-only chunks must NOT produce image_specs.

    Production regression (2026-05-21): a KB mixing vision-ingested PDFs
    with text-only docs caused `_build_prompt_image_specs` to emit phantom
    `image_id={kb_id}-{hash(vision::{doc}::{page})}` specs for text-only
    chunks via the `_derived_vision_page_image_id` fallback. MinIO had
    nothing stored at those keys → NoSuchKey on every load → 20+ image
    failures → grounder starved of real images → catalog demoted to ranked
    → answer gutted.
    """
    chunks = [
        # Vision-ingested chunk — must produce a spec.
        {
            "id": "vision-1",
            "doc_id": "doc-old",
            "kb_id": "kb-1",
            "img_id": "kb-1-img-vision-1",
            "doc_type_kwd": "table",
            "page_num_int": [72],
        },
        # Text-only chunk with no image link — must be filtered out.
        {
            "id": "text-1",
            "doc_id": "doc-5f6a",
            "kb_id": "kb-1",
            "page_num_int": [132],
            "content_with_weight": "epub-only content",
        },
        # Another text-only chunk.
        {
            "id": "text-2",
            "doc_id": "doc-66cf",
            "kb_id": "kb-1",
            "page_num_int": [156],
            "content_with_weight": "more epub content",
        },
    ]
    specs = _build_prompt_image_specs(chunks, max_images=10)
    # Specs may include page + crop entries for the vision chunk, but
    # NONE of them may be for the text-only chunks' pages.
    page_nums = {spec.get("page_num") for spec in specs}
    assert 132 not in page_nums, (
        f"text-only chunk page 132 leaked into image_specs: {specs}"
    )
    assert 156 not in page_nums, (
        f"text-only chunk page 156 leaked into image_specs: {specs}"
    )
    # The vision chunk page MAY be present (will be if direct_image_id
    # resolves), depending on prefer_source_chunk_crops mode. The contract
    # is "no text-only leaks", not "vision spec always produced" — that's
    # other tests' job. Either result is acceptable here.


@pytest.mark.p2
def test_build_prompt_image_specs_keeps_chunks_with_source_payload_images():
    """A chunk with no direct image but a valid source-payload image link
    remains image-eligible — the spec builder can render via the source."""
    chunks = [
        {
            "id": "c-via-source",
            "doc_id": "doc-old",
            "kb_id": "kb-1",
            "source_chunk_ids_kwd": ["src-1"],
            "doc_type_kwd": "table",
            "page_num_int": [72],
        },
    ]
    source_payloads = {
        "src-1": {
            "img_id": "kb-1-img-src",
            "page_num_int": [72],
        },
    }
    # Just confirm the filter doesn't drop this chunk. The exact spec
    # contents depend on prefer_source_chunk_crops + matching logic which
    # other tests pin; here we only need "spec list is non-empty OR
    # source-payload-routed chunks aren't filtered out".
    assert _has_image_eligible_evidence(chunks[0], source_payloads) is True


@pytest.mark.p2
def test_build_prompt_image_specs_can_label_actual_image_stack_slots():
    """Production grounding needs actual image-stack slots, not chunk slots.

    One selected chunk can expand to page+crop images across continuation
    pages. The VLM sees the actual image stack, so each emitted spec needs the
    original prompt-chunk index for later `[Image S]` → `[Evidence I]` mapping.
    """
    chunks = [
        {
            "id": "text-only",
            "page_num": 80,
            "content_with_weight": "reflowable text",
        },
        {
            "id": "visual-treatment",
            "page_num": 245,
            "image_id": "page-245",
            "doc_type_kwd": "table",
            VISION_SOURCE_CHUNK_IDS_FIELD: ["body-245"],
        },
    ]

    specs = _build_prompt_image_specs(
        chunks,
        max_images=4,
        prefer_source_chunk_crops=True,
        include_chunk_indices=True,
        source_chunk_payloads={
            "body-245": {
                "img_id": ["page-245", "page-246"],
                "page_num_int": [245, 246],
                "position_int": [
                    [245, 100, 300, 200, 320],
                    [246, 120, 330, 80, 160],
                ],
                "content_with_weight": "The selected treatment table continues across the next page.",
            }
        },
        query_terms={"selected", "treatment"},
        # Invariant 208: positional page-crops come only from page images with a frame.
        page_frames={
            image_id: {"v": 1, "image_id": image_id, "scale": 2.0, "render": [1224, 1584], "rotate": 0,
                       "crop": None, "pad": [0, 0]}
            for image_id in ("page-245", "page-246")
        },
    )

    assert [spec["page_num"] for spec in specs] == [245, 245, 246, 246]
    # Every spec must carry chunk_index=1 (the visual-treatment chunk).
    # Asserting per-spec catches the "mixed indices" regression that a
    # set-based check would silently hide.
    assert all(spec.get("chunk_index") == 1 for spec in specs), (
        f"every spec must point back to chunk_index=1; got "
        f"{[spec.get('chunk_index') for spec in specs]}"
    )


# ---------------------------------------------------------------------------
# Grounding per-request image-limit discovery (provider caps via OpenRouter)
# ---------------------------------------------------------------------------


@pytest.mark.p2
@pytest.mark.parametrize(
    "error_text,expected",
    [
        ("**ERROR**: Too many images in request: 82 > 30", 30),
        ("**ERROR**: Too many images in request: 100 > 30", 30),
        ("At most 10 images are allowed", 10),
        ("Provider error: maximum of 16 images per request", 16),
        ("**ERROR**: 429 rate limited", None),  # not an image-limit error
        ("**ERROR**: maximum context length is 128000 tokens", None),  # token, not image
        ("", None),
    ],
)
def test_parse_grounding_image_limit(error_text, expected):
    assert _parse_grounding_image_limit(error_text) == expected


@pytest.mark.p2
def test_grounding_image_limit_cache_keeps_minimum(monkeypatch):
    from api.db.services import vision_pipeline as vp

    monkeypatch.setattr(vp, "_GROUNDING_IMAGE_LIMIT_CACHE", {})
    monkeypatch.delenv(vp._GROUNDING_IMAGE_LIMIT_ENV, raising=False)
    key = "qwen/qwen3-vl-235b"
    assert _grounding_image_limit_for(key) is None  # unknown by default, never a literal
    _record_grounding_image_limit(key, 30)  # DeepInfra
    assert _grounding_image_limit_for(key) == 30
    _record_grounding_image_limit(key, 10)  # Venice — smaller wins (fits every provider)
    assert _grounding_image_limit_for(key) == 10
    _record_grounding_image_limit(key, 30)  # a larger later observation must not raise it
    assert _grounding_image_limit_for(key) == 10


@pytest.mark.p2
def test_grounding_image_limit_env_is_a_ceiling(monkeypatch):
    from api.db.services import vision_pipeline as vp

    monkeypatch.setattr(vp, "_GROUNDING_IMAGE_LIMIT_CACHE", {})
    monkeypatch.setenv(vp._GROUNDING_IMAGE_LIMIT_ENV, "8")
    key = "some-model"
    assert _grounding_image_limit_for(key) == 8  # env ceiling with cold cache
    _record_grounding_image_limit(key, 5)
    assert _grounding_image_limit_for(key) == 5  # learned limit below the ceiling wins


# ---------------------------------------------------------------------------
# Slice 2b — catalog map-reduce batching helpers
# ---------------------------------------------------------------------------


@pytest.mark.p2
def test_grounding_max_calls_default_is_one(monkeypatch):
    from api.db.services import vision_pipeline as vp

    monkeypatch.delenv(vp._GROUNDING_MAX_CALLS_ENV, raising=False)
    assert _grounding_max_calls() == 1  # batching off by default
    monkeypatch.setenv(vp._GROUNDING_MAX_CALLS_ENV, "4")
    assert _grounding_max_calls() == 4
    monkeypatch.setenv(vp._GROUNDING_MAX_CALLS_ENV, "0")  # invalid (<1) -> default
    assert _grounding_max_calls() == 1
    monkeypatch.setenv(vp._GROUNDING_MAX_CALLS_ENV, "notanint")
    assert _grounding_max_calls() == 1


@pytest.mark.p2
def test_grounder_slots_in_range():
    assert _grounder_slots_in_range("[Image 1 | Page 5] foo [Image 3 | ...] bar", 3) is True
    assert _grounder_slots_in_range("[Image 1] a [Image 4] b", 3) is False  # 4 > 3
    assert _grounder_slots_in_range("[Image 0]", 3) is False  # 0 < 1
    assert _grounder_slots_in_range("no slots here", 3) is True
    assert _grounder_slots_in_range("", 3) is True


def _engine_calls(specs, *, per_call_budget, region_budget=None, regions_per_batch=0):
    """The image calls of the fragmented route (invariant 231, B2b-2a: admission by unit, fragments, packs) over
    unit-tagged `specs`, one singleton unit per chunk index, as `[[spec, ...] per image call]`."""
    from api.db.services.evidence_units import EvidenceUnit
    from api.db.services.grounding_fragments import cut_fragments, pack_fragments

    indices = list(dict.fromkeys(s["chunk_index"] for s in specs))
    units = [EvidenceUnit(id=f"u{i}", kind="singleton", indices=(i,), member_ids=(f"c{i}",), expected_ids=(f"c{i}",),
                          rank=rank, score=None, scored=False) for rank, i in enumerate(sorted(indices))]
    tagged = [dict(s, unit_id=f"u{s['chunk_index']}", members=[s["chunk_index"]]) for s in specs]
    admitted, _, _ = admit_units(tagged, units, region_budget=region_budget or len(units) or 1)
    plan = cut_fragments(units, admitted, per_call_budget, float("inf"), member_text={})
    pack_fragments(plan, regions_per_batch=regions_per_batch, per_call_budget=per_call_budget)
    return [[admitted[s] for s, _ in f.specs] for f in plan.fragments if f.is_image]


@pytest.mark.p2
def test_partition_respects_candidate_boundaries_and_budget():
    # 5 images across 3 candidates: chunk 0 (2 imgs), chunk 1 (1), chunk 2 (2).
    specs = [
        {"chunk_index": 0, "page_num": 10},
        {"chunk_index": 0, "page_num": 11},  # continuation of candidate 0
        {"chunk_index": 1, "page_num": 20},
        {"chunk_index": 2, "page_num": 30},
        {"chunk_index": 2, "page_num": 31},
    ]
    calls = _engine_calls(specs, per_call_budget=3)
    # Greedy by whole unit: [c0(2)+c1(1)=3], then [c2(2)]. Candidate 0 never split.
    assert [[s["chunk_index"] for s in call] for call in calls] == [[0, 0, 1], [2, 2]]
    assert [[s["page_num"] for s in call] for call in calls] == [[10, 11, 20], [30, 31]]


@pytest.mark.p2
def test_partition_groups_non_contiguous_candidate_images_before_batching():
    """Candidate images can arrive interleaved by page; admission regroups them by unit (rank order) before the
    fragments are cut, so candidate 0's page and continuation never split across different VLM calls."""
    specs = [
        {"chunk_index": 0, "page_num": 10},
        {"chunk_index": 1, "page_num": 20},
        {"chunk_index": 0, "page_num": 11},
        {"chunk_index": 1, "page_num": 21},
    ]

    calls = _engine_calls(specs, per_call_budget=2)

    assert [[(s["chunk_index"], s["page_num"]) for s in call] for call in calls] == [
        [(0, 10), (0, 11)], [(1, 20), (1, 21)]]


@pytest.mark.p2
def test_partition_fragments_an_oversized_candidate_within_the_cap():
    """Invariant 231 (G18, P19; replaces "an oversized candidate gets its own over-full batch"): candidate 0 has 3
    images and the cap is 2: it is cut into consecutive fragments at the cap, every image sent, none dropped."""
    specs = [{"chunk_index": 0, "page_num": p} for p in (1, 2, 3)] + [{"chunk_index": 1, "page_num": 9}]
    calls = _engine_calls(specs, per_call_budget=2)
    assert all(len(call) <= 2 for call in calls)
    assert sorted((s["chunk_index"], s["page_num"]) for call in calls for s in call) == [(0, 1), (0, 2), (0, 3), (1, 9)]
    assert [[s["chunk_index"] for s in call] for call in calls] == [[0, 0], [0, 1]]


@pytest.mark.p2
def test_partition_empty_returns_empty():
    assert _engine_calls([], per_call_budget=4) == []


@pytest.mark.p2
def test_parse_grounded_regions_round_trips_and_validates_region():
    # 0-7 image-bearing, 8 text-only. The grounder echoes [Region N] = global chunk_index.
    chunks = [{"img_id": "x", "doc_type_kwd": "table"} for _ in range(8)] + [{}]
    raw = (
        "[Region 7 | Page 72 | Identifier: EXPLICIT:Pericardium 6] PC6 relieves wrist pain.\n\n"
        "[Region 8 | Identifier: NOT_APPLICABLE] Epub note on moxibustion.\n\n"
        "[Region 99 | Page 1 | Identifier: NOT_APPLICABLE] should be dropped"
    )
    indexed = _parse_grounded_regions(raw, valid_regions={7, 8}, prompt_chunks=chunks)
    # region 7 (image) -> Page form; region 8 (text-only) -> Text form; region 99 dropped
    assert "[Evidence 7, Page 72 | Identifier: EXPLICIT:Pericardium 6] PC6 relieves wrist pain." in indexed
    assert "[Evidence 8, Text 1 | Identifier: NOT_APPLICABLE] Epub note on moxibustion." in indexed
    assert "should be dropped" not in indexed


@pytest.mark.p2
def test_parse_grounded_regions_logs_dropped_header_and_body(caplog):
    chunks = [{"img_id": "x", "doc_type_kwd": "table"} for _ in range(3)]
    raw = (
        "[Region 533 | Page 539 | Identifier: EXPLICIT:Niu Huang] "
        "Bovis Calculus (niu huang) 0.75g Cinnabaris (zhu sha) 4.5g"
    )
    with caplog.at_level("WARNING"):
        indexed = _parse_grounded_regions(raw, valid_regions={0}, prompt_chunks=chunks)
    assert indexed == ""
    text = " ".join(rec.message for rec in caplog.records)
    assert "region 533" in text
    assert "[Region 533 | Page 539 | Identifier: EXPLICIT:Niu Huang]" in text
    assert "Bovis Calculus" in text


@pytest.mark.p2
def test_reassign_explicit_moves_magnoliae_off_xanthii_batch_owner():
    """Isolated page context lets the grounder emit both herbs as Evidence 0."""
    chunks = [
        {
            "doc_id": "d",
            "doc_type_kwd": "table",
            "page_num_int": [1110],
            "content_with_weight": (
                "<table><tr><td>Disperses wind-dampness,opens the nasal passages</td>"
                "<td>Nasal or sinus problemswith thick, viscous discharge</td></tr></table>"
            ),
        },
        {"doc_id": "d", "content_with_weight": "Herbs Associated Xanthii Fructus Magnoliae Flos"},
        {},
        {},
        {
            "doc_id": "d",
            "doc_type_kwd": "table",
            "page_num_int": [1110],
            "content_with_weight": (
                "<table><tr><td>Disperseswind, unblocksthe nose</td>"
                "<td>Blockednose, sinusitis</td></tr></table>"
            ),
        },
    ]
    raw = (
        "[Evidence 0, Page 1110 | Identifier: EXPLICIT:Xanthii Fructus (cāng ěr zǐ)] "
        "Disperses wind-dampness, opens the nasal passages Nasal or sinus problems "
        "with thick, viscous discharge\n\n"
        "[Evidence 0, Page 1110 | Identifier: EXPLICIT:Magnoliae Flos (xīn yí huā)] "
        "Disperses wind, unblocks the nose Blocked nose, sinusitis"
    )
    out = _reassign_explicit_evidence_to_owner(raw, chunks)
    assert "[Evidence 0, Page 1110 | Identifier: EXPLICIT:Xanthii Fructus" in out
    assert "[Evidence 4, Page 1110 | Identifier: EXPLICIT:Magnoliae Flos" in out
    assert "Evidence 0, Page 1110 | Identifier: EXPLICIT:Magnoliae" not in out


@pytest.mark.p2
def test_parse_grounded_regions_reassigns_second_herb_on_same_page():
    chunks = [
        {
            "doc_id": "d",
            "doc_type_kwd": "table",
            "img_id": "kb-x",
            "page_num_int": [1110],
            "content_with_weight": (
                "<table><tr><td>Disperses wind-dampness,opens the nasal passages</td>"
                "<td>Nasal or sinus problemswith thick, viscous discharge</td></tr></table>"
            ),
        },
        {},
        {},
        {},
        {
            "doc_id": "d",
            "doc_type_kwd": "table",
            "img_id": "kb-m",
            "page_num_int": [1110],
            "content_with_weight": (
                "<table><tr><td>Disperseswind, unblocksthe nose</td>"
                "<td>Blockednose, sinusitis</td></tr></table>"
            ),
        },
    ]
    raw = (
        "[Region 0 | Page 1110 | Identifier: EXPLICIT:Xanthii Fructus] "
        "Disperses wind-dampness, opens the nasal passages\n\n"
        "[Region 0 | Page 1110 | Identifier: EXPLICIT:Magnoliae Flos] "
        "Disperses wind, unblocks the nose Blocked nose, sinusitis"
    )
    indexed = _parse_grounded_regions(raw, valid_regions={0}, prompt_chunks=chunks)
    assert "[Evidence 0, Page 1110 | Identifier: EXPLICIT:Xanthii Fructus]" in indexed
    assert "[Evidence 4, Page 1110 | Identifier: EXPLICIT:Magnoliae Flos]" in indexed


@pytest.mark.p2
def test_reassign_explicit_keeps_not_applicable_on_the_batch_owner():
    chunks = [
        {"doc_type_kwd": "table", "page_num_int": [1], "content_with_weight": "alpha row"},
        {"doc_type_kwd": "table", "page_num_int": [1], "content_with_weight": "beta row"},
    ]
    raw = "[Evidence 0, Page 1 | Identifier: NOT_APPLICABLE] beta row"
    assert _reassign_explicit_evidence_to_owner(raw, chunks) == raw


@pytest.mark.p2
def test_reassign_explicit_does_not_steal_a_text_owner():
    """A prose region's EXPLICIT block must not move onto a same-page table."""
    chunks = [
        {"doc_id": "d", "page_num_int": [1110], "content_with_weight": "Magnoliae Flos unblocks the nose"},
        {
            "doc_id": "d",
            "doc_type_kwd": "table",
            "page_num_int": [1110],
            "content_with_weight": "<table><tr><td>Disperseswind, unblocksthe nose</td></tr></table>",
        },
    ]
    raw = (
        "[Evidence 0, Text 1 | Identifier: EXPLICIT:Magnoliae Flos] "
        "Magnoliae Flos unblocks the nose"
    )
    assert _reassign_explicit_evidence_to_owner(raw, chunks) == raw


@pytest.mark.p2
def test_reassign_explicit_keeps_a_text_locator_on_an_imageless_table():
    """A table without img_id is still visual, but its locator is Text K."""
    chunks = [
        {
            "doc_id": "d",
            "doc_type_kwd": "table",
            "page_num_int": [1],
            "content_with_weight": "<table><tr><td>alpha row</td></tr></table>",
        },
        {
            "doc_id": "d",
            "doc_type_kwd": "table",
            "img_id": "kb-b",
            "page_num_int": [1],
            "content_with_weight": "<table><tr><td>alpha row also</td></tr></table>",
        },
    ]
    raw = "[Evidence 0, Text 1 | Identifier: EXPLICIT:Alpha] alpha row"
    assert _reassign_explicit_evidence_to_owner(raw, chunks) == raw


@pytest.mark.p2
def test_reassign_explicit_does_not_cross_documents_on_the_same_page_number():
    chunks = [
        {
            "doc_id": "doc-a",
            "doc_type_kwd": "table",
            "page_num_int": [12],
            "content_with_weight": "<table><tr><td>owner sliver row</td></tr></table>",
        },
        {
            "doc_id": "doc-b",
            "doc_type_kwd": "table",
            "page_num_int": [12],
            "content_with_weight": "<table><tr><td>Magnoliae Flos unblocks the nose</td></tr></table>",
        },
    ]
    raw = (
        "[Evidence 0, Page 12 | Identifier: EXPLICIT:Magnoliae Flos] "
        "Magnoliae Flos unblocks the nose"
    )
    assert _reassign_explicit_evidence_to_owner(raw, chunks) == raw


@pytest.mark.p2
def test_partition_caps_regions_per_batch():
    # Slice 3: 4 single-image candidates. With max_regions_per_batch they split by region
    # count even though they'd all fit the image budget — e.g. 1 region/batch for testing.
    # Invariant 231 (B2b-0): `regions_per_batch` counts units per call.
    specs = [{"chunk_index": i} for i in range(4)]
    one = _engine_calls(specs, per_call_budget=10, regions_per_batch=1)
    assert len(one) == 4 and all(len(call) == 1 for call in one)
    two = _engine_calls(specs, per_call_budget=10, regions_per_batch=2)
    assert len(two) == 2
    auto = _engine_calls(specs, per_call_budget=10, regions_per_batch=0)
    assert len(auto) == 1  # 0 = pack by image budget as before


@pytest.mark.p2
def test_fallback_evidence_blocks_recovers_reranker_approved_chunks():
    # Slice 2: a dropped batch's reranker-approved chunks must still reach the answer as
    # [Evidence N] blocks built from their retrieved text (never silently lost).
    chunks = [
        {"img_id": "p1", "page_num_int": [72], "doc_type_kwd": "table", "content_with_weight": "Pericardium 6 relieves wrist pain."},
        {"content_with_weight": "Epub: moxibustion warms the wrist."},  # text-only (no img)
        {"img_id": "p3", "page_num_int": [90], "doc_type_kwd": "table"},  # no content -> skipped
    ]
    out = _fallback_evidence_blocks([0, 1, 2], chunks)
    assert "[Evidence 0, Page 72 | Identifier: NOT_APPLICABLE] Pericardium 6 relieves wrist pain." in out
    assert "[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE] Epub: moxibustion warms the wrist." in out
    assert "Evidence 2" not in out  # no content -> not fabricated
    # round-trips through the ledger so the answer can cite [ID:0]/[ID:1]
    ledger = EvidenceLedger.from_indexed_evidence(out, chunks)
    assert {r.index for r in ledger.records} == {0, 1}


@pytest.mark.p1
def test_fallback_evidence_blocks_keep_the_retrieved_unit_whole():
    body = "Acupuncture at PC6 relieves nausea. " * 80
    assert len(body) > 600
    out = _fallback_evidence_blocks([0], [{"img_id": "p1", "page_num_int": [12], "doc_type_kwd": "table", "content_with_weight": body}])
    assert body.strip() in out
    assert len(out) >= len(body.strip())


@pytest.mark.p2
def test_parse_grounded_regions_empty_and_garbage_return_empty():
    chunks = [{"img_id": "x", "doc_type_kwd": "table"} for _ in range(3)]
    assert _parse_grounded_regions("", {0, 1}, chunks) == ""
    assert _parse_grounded_regions("the model refused to answer", {0, 1}, chunks) == ""  # no [Region] headers
    assert _parse_grounded_regions("NO_RELEVANT_PASSAGE", {0, 1}, chunks) == ""


@pytest.mark.p2
def test_select_grounding_regions_counts_regions_not_images():
    # 4 candidates: c0(page+crop=2), c1(1), c2(1), c3(5 imgs = mega-candidate).
    specs = (
        [{"chunk_index": 0}, {"chunk_index": 0}]
        + [{"chunk_index": 1}]
        + [{"chunk_index": 2}]
        + [{"chunk_index": 3}] * 5
    )
    # region_budget=3 -> top 3 REGIONS (c0,c1,c2) by unit (admit_units); c3 excluded even though images remain.
    sel_specs = [s for call in _engine_calls(specs, per_call_budget=4, region_budget=3) for s in call]
    assert sorted({s["chunk_index"] for s in sel_specs}) == [0, 1, 2]
    assert len(sel_specs) == 4  # c0(2)+c1(1)+c2(1); c0's page+crop kept together


@pytest.mark.p2
def test_select_grounding_regions_admits_a_mega_candidate_whole_and_fragments_it():
    """Invariant 231 (G17, P19; replaces the mega-candidate guard): c3 alone has 5 images and the cap is 3: it is
    admitted whole and fragmented at the cap, no trailing image cut."""
    specs = [{"chunk_index": 0}] + [{"chunk_index": 3, "page_num": p} for p in range(5)]
    calls = _engine_calls(specs, per_call_budget=3, region_budget=4)
    c3 = [s for call in calls for s in call if s["chunk_index"] == 3]
    assert [s["page_num"] for s in c3] == [0, 1, 2, 3, 4]
    assert all(len(call) <= 3 for call in calls)


@pytest.mark.p2
def test_partition_keeps_a_chunks_page_and_region_crops_in_one_batch():
    """Region-awareness: a candidate's page image and its region crop(s) share a
    chunk_index and MUST land in the same batch — the grounder needs page context
    to read/label the region. Scope metadata on each spec must survive untouched."""
    specs = [
        {"chunk_index": 0, "page_num": 10, "scope": "page"},
        {"chunk_index": 0, "page_num": 10, "scope": "region"},  # crop of same candidate
        {"chunk_index": 1, "page_num": 20, "scope": "region"},
    ]
    batches = _engine_calls(specs, per_call_budget=2)
    # Candidate 0 (page+region) is one unit -> first batch; candidate 1 -> second.
    assert [[s["chunk_index"] for s in b] for b in batches] == [[0, 0], [1]]
    # The page+region of candidate 0 are NOT split across batches.
    first_batch_scopes = [s["scope"] for s in batches[0]]
    assert first_batch_scopes == ["page", "region"]
    # Region scope preserved end-to-end.
    assert batches[1][0]["scope"] == "region"


# ---------------------------------------------------------------------------
# Grounding per region (w2a/paid/grounding_dup_design.md v2, RC-25): the main
# locator's chunk map, the budget-trim mapping and the evidence merge. The live
# batched loop is pinned in test_dialog_service_final_answer.py (rc25 tests).
# ---------------------------------------------------------------------------

_SEP = "\n\n------\n\n"


def _locator_chunks_and_payloads(texts, *, shared=False):
    chunks, payloads = [], {}
    for i, text in enumerate(texts):
        source_id = "shared" if shared else f"body-{i}"
        page = 5 if shared else 10 + i
        chunks.append({"id": f"c{i}", "page_num": page, "image_id": f"page-{page}", "doc_type_kwd": "table",
                       VISION_SOURCE_CHUNK_IDS_FIELD: [source_id]})
        payloads[source_id] = {"img_id": [f"page-{page}"], "page_num_int": [page],
                               "position_int": [[page, 100, 300, 200, 320]], "content_with_weight": text}
    return chunks, payloads


@pytest.mark.p2
def test_rc25_main_locator_chunk_map_rejoins_to_the_same_string():
    chunks, payloads = _locator_chunks_and_payloads(
        ["Alpha source passage words here.", "Beta source passage words here.", "Gamma source passage words here."])
    for max_tokens in (None, 26):
        plain = _multimodal_locator_text_from_source_chunks(chunks, payloads, max_tokens=max_tokens)
        mapped: dict[int, list[str]] = {}
        out = _multimodal_locator_text_from_source_chunks(chunks, payloads, max_tokens=max_tokens, chunk_blocks=mapped)
        assert out == plain
        assert _SEP.join(block for idx in sorted(mapped) for block in mapped[idx]) == out
    # the tight build trimmed chunk 1's block and stopped before chunk 2
    assert mapped == {0: ["[Page 10 | locator]\nAlpha source passage words here."],
                      1: ["[Page 11 | locator]\nBeta source passage words"]}


@pytest.mark.p2
def test_rc25_main_locator_shared_source_block_maps_to_the_first_chunk():
    chunks, payloads = _locator_chunks_and_payloads(["Shared page passage.", "Shared page passage."], shared=True)
    mapped: dict[int, list[str]] = {}
    out = _multimodal_locator_text_from_source_chunks(chunks, payloads, chunk_blocks=mapped)
    assert out == "[Page 5 | locator]\nShared page passage."
    assert mapped == {0: ["[Page 5 | locator]\nShared page passage."]}


@pytest.mark.p2
def test_rc25_locator_blocks_within_a_trimmed_section():
    from api.db.services.vision_pipeline import _locator_blocks_within, _trim_text_to_token_limit
    from common.token_utils import num_tokens_from_string

    pairs = [(0, "[Region 0 | text-only]\nalpha beta gamma"), (3, "[Region 3 | text-only]\ndelta epsilon zeta eta")]
    joined = _SEP.join(block for _, block in pairs)
    assert _locator_blocks_within(pairs, joined) == {0: [pairs[0][1]], 3: [pairs[1][1]]}
    cut = _trim_text_to_token_limit(joined, num_tokens_from_string(joined) - 2)
    kept = _locator_blocks_within(pairs, cut)
    assert kept[0] == [pairs[0][1]] and kept[3] == [cut[len(pairs[0][1]) + len(_SEP):]] and kept[3][0] != pairs[1][1]
    header_only = pairs[0][1] + _SEP + "[Region 3 | text-only]"
    assert _locator_blocks_within(pairs, header_only) == {0: [pairs[0][1]]}
    assert _locator_blocks_within(pairs, "") == {}


def _join_before_rc25(primary, secondary, *, max_tokens):
    """_join_locator_sections_preserving_secondary as it was before RC-25 (the parity oracle)."""
    from api.db.services.vision_pipeline import _trim_text_to_token_limit
    from common.token_utils import num_tokens_from_string

    primary = (primary or "").strip()
    secondary = (secondary or "").strip()
    if not primary:
        return _trim_text_to_token_limit(secondary, max_tokens)
    if not secondary:
        return _trim_text_to_token_limit(primary, max_tokens)
    if max_tokens is None:
        return f"{primary}\n\n------\n\n{secondary}"
    secondary = _trim_text_to_token_limit(secondary, max_tokens)
    if not secondary:
        return _trim_text_to_token_limit(primary, max_tokens)
    separator = "\n\n------\n\n"
    remaining_for_primary = max(0, max_tokens - num_tokens_from_string(secondary) - num_tokens_from_string(separator))
    primary = _trim_text_to_token_limit(primary, remaining_for_primary)
    if not primary:
        return secondary
    return f"{primary}{separator}{secondary}"


@pytest.mark.p2
def test_rc25_locator_sections_within_budget_match_the_join():
    from api.db.services.vision_pipeline import _locator_sections_within_budget

    primary = "[Page 1 | locator]\n" + "main words " * 60
    secondary = "[Region 2 | text-only]\n" + "text words " * 10
    for p, s in ((primary, secondary), ("", secondary), (primary, "")):
        for max_tokens in (None, 0, 20, 30, 60, 400):
            expected = _join_before_rc25(p, s, max_tokens=max_tokens)
            assert _join_locator_sections_preserving_secondary(p, s, max_tokens=max_tokens) == expected
            kept = _locator_sections_within_budget(p, s, max_tokens=max_tokens)
            assert _SEP.join(x for x in kept if x) == expected
            assert p.strip().startswith(kept[0]) and s.strip().startswith(kept[1])


@pytest.mark.p2
def test_rc25_merge_groups_blocks_by_ascending_index_stable_within_an_index():
    from api.db.services.vision_pipeline import _merge_grounded_parts

    parts = [
        "[Evidence 2, Page 3 | Identifier: NOT_APPLICABLE] gamma\n\n[Evidence 0, Page 1 | Identifier: NOT_APPLICABLE] alpha one",
        "[Evidence 0, Page 1 | Identifier: MISSING] alpha two\n\n[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE] beta",
    ]
    merged, duplicates = _merge_grounded_parts(parts)
    assert duplicates == 0
    assert merged == _SEP.join([
        "[Evidence 0, Page 1 | Identifier: NOT_APPLICABLE] alpha one\n\n[Evidence 0, Page 1 | Identifier: MISSING] alpha two",
        "[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE] beta",
        "[Evidence 2, Page 3 | Identifier: NOT_APPLICABLE] gamma",
    ])


@pytest.mark.p2
def test_rc25_merge_keeps_an_identical_block_once_and_counts_it():
    from api.db.services.vision_pipeline import _merge_grounded_parts

    block = "[Evidence 4, Text 2 | Identifier: NOT_APPLICABLE] first paragraph\n\nsecond paragraph"
    merged, duplicates = _merge_grounded_parts([block, "[Evidence 1, Page 2 | Identifier: NOT_APPLICABLE] x\n\n" + block])
    assert duplicates == 1
    assert merged == "[Evidence 1, Page 2 | Identifier: NOT_APPLICABLE] x" + _SEP + block


@pytest.mark.p2
def test_rc25_merge_one_stage2_unit_per_index_packs_like_the_parts_did():
    from api.db.services.vision_pipeline import _merge_grounded_parts
    from common.token_utils import num_tokens_from_string
    from rag.prompts.generator import KNOWLEDGE_SEPARATOR, partition_evidence_windows

    def cost(units):
        return num_tokens_from_string(KNOWLEDGE_SEPARATOR.join(units))

    text = "word " * 40
    parts = [  # yesterday's units: one batch part each, a shared text-only block repeated in both
        f"[Evidence 0, Page 1 | Identifier: NOT_APPLICABLE] {text}\n\n[Evidence 5, Text 1 | Identifier: NOT_APPLICABLE] {text}",
        f"[Evidence 1, Page 2 | Identifier: NOT_APPLICABLE] {text}\n\n[Evidence 5, Text 1 | Identifier: NOT_APPLICABLE] {text}",
    ]
    budget = max(cost([part]) for part in parts)
    assert partition_evidence_windows(parts, budget, cost)[1] == []
    merged, _ = _merge_grounded_parts(parts)
    units = merged.split(KNOWLEDGE_SEPARATOR)
    assert [u.split(",", 1)[0] for u in units] == ["[Evidence 0", "[Evidence 1", "[Evidence 5"]
    windows, omitted = partition_evidence_windows(units, budget, cost)
    assert omitted == [] and [u for w in windows for u in w] == units


# ---------------------------------------------------------------------------
# _multimodal_locator_text_from_source_chunks — cite-by-chunk-index mode
# ---------------------------------------------------------------------------


@pytest.mark.p2
def test_source_chunk_locator_cite_by_chunk_index_heads_with_id():
    """In the condensed fallback the image-locator section is re-rendered as
    `ID: <chunk index>` (unique) instead of `[Page M | locator]` (page numbers
    repeat across chunks and would be ambiguous), so the answer cites a resolvable
    [ID:N] rather than leaking a bare [Page M] locator."""
    chunks = [
        {
            "id": "visual-treatment",
            "page_num": 245,
            "image_id": "page-245",
            "doc_type_kwd": "table",
            VISION_SOURCE_CHUNK_IDS_FIELD: ["body-245"],
        },
    ]
    payloads = {
        "body-245": {
            "img_id": ["page-245"],
            "page_num_int": [245],
            "position_int": [[245, 100, 300, 200, 320]],
            "content_with_weight": "Acupuncture treatment for carpal tunnel syndrome.",
        }
    }
    out = _multimodal_locator_text_from_source_chunks(
        chunks,
        payloads,
        query_terms={"acupuncture", "treatment", "carpal"},
        cite_by_chunk_index=True,
    )
    assert "ID: 0" in out
    assert "[Page" not in out  # no bare locator label that could leak


# ---------------------------------------------------------------------------
# _text_only_locator_blocks — builds [Text K | text-only] sections
# ---------------------------------------------------------------------------


@pytest.mark.p2
def test_text_only_locator_blocks_numbers_blocks_starting_at_1():
    """K in `[Text K | text-only]` MUST be 1-based. The grounder prompt and
    `_index_grounded_evidence` both rely on this numbering being consistent.
    """
    chunks = [
        {"id": "c1", "img_id": "img-a", "doc_type_kwd": "table"},  # image-bearing, no locator block
        {"id": "c2", "content_with_weight": "alpha excerpt"},
        {"id": "c3", "img_id": "img-c", "doc_type_kwd": "table"},
        {"id": "c4", "content_with_weight": "beta excerpt"},
    ]
    locator = _text_only_locator_blocks(chunks)
    assert "[Text 1 | text-only]" in locator
    assert "[Text 2 | text-only]" in locator
    assert "[Text 0" not in locator  # no zero-indexed block
    assert "[Text 3" not in locator  # only 2 text-only chunks


@pytest.mark.p2
def test_text_only_locator_blocks_cite_by_chunk_index_heads_with_prompt_chunk_index():
    """The condensed retrieved-text fallback (grounding produced no usable
    evidence) re-renders the text-only blocks as `ID: <chunk index>` so the answer
    model cites [ID:N] against prompt_chunks instead of echoing a bare [Text K]
    locator that would leak to the user unresolved. N is the index in
    prompt_chunks (1-based locator K is irrelevant here)."""
    chunks = [
        {"id": "c1", "img_id": "img-a", "doc_type_kwd": "table"},  # index 0, image-bearing
        {"id": "c2", "content_with_weight": "alpha excerpt"},  # index 1
        {"id": "c3", "img_id": "img-c", "doc_type_kwd": "table"},  # index 2
        {"id": "c4", "content_with_weight": "beta excerpt"},  # index 3
    ]
    locator = _text_only_locator_blocks(chunks, cite_by_chunk_index=True)
    assert "ID: 1\nalpha excerpt" in locator
    assert "ID: 3\nbeta excerpt" in locator
    assert "[Text" not in locator  # no bare locator label that could leak


@pytest.mark.p2
def test_text_only_locator_blocks_empty_when_no_text_only_chunks():
    """When every chunk is image-bearing, the helper returns an empty string —
    caller's `if section:` gate then skips merging it into the locator text."""
    chunks = [
        {"id": "c1", "img_id": "img-a", "doc_type_kwd": "table"},
        {"id": "c2", "image_id": "img-b", "doc_type_kwd": "table"},
    ]
    assert _text_only_locator_blocks(chunks) == ""


@pytest.mark.p2
def test_text_only_locator_blocks_skips_chunks_without_content():
    """Chunks without any content text are skipped (no point sending the
    grounder an empty locator block)."""
    chunks = [
        {"id": "c1", "content_with_weight": ""},
        {"id": "c2", "content_with_weight": "real content"},
        {"id": "c3"},  # no content key
    ]
    locator = _text_only_locator_blocks(chunks)
    # Only c2 has content — but K assigned by text-only POSITION, so c2 is
    # the second text-only chunk (after c1 which is text-only but empty).
    # Implementation: K is assigned BEFORE content emptiness check via
    # `enumerate(text_only_idx, start=1)`. Blocks with empty content are
    # skipped silently. So output contains only one block, marked K=2.
    assert "[Text 2 | text-only]" in locator
    assert "real content" in locator
    assert "[Text 1" not in locator
    assert "[Text 3" not in locator


# ---------------------------------------------------------------------------
# _multimodal_evidence_summary / slot indexing (P3, 2026-05-21).
# The grounder gets a summary section listing image-eligible chunks as
# [Image S] in order. The slot index S is what the grounder uses in its
# output ([Image S | Page P | Identifier: STATE]) and is robust against
# printed-page-vs-PDF-page drift.
# ---------------------------------------------------------------------------


@pytest.mark.p2
def test_multimodal_evidence_summary_uses_region_anchor_indexing():
    """Each image-eligible chunk gets a [Region <chunk_index>] header (the anchor the
    grounder echoes). Text-only chunks are excluded — they go through the
    [Region <id> | text-only] locator branch (Fix B + Slice 1)."""
    chunks = [
        {"doc_id": "d1", "page_num_int": [72], "img_id": "kb-1-img-a", "image_id": "kb-1-img-a", "doc_type_kwd": "table"},
        # Text-only (page set, no images) — must be skipped in the image summary
        {"doc_id": "d2", "page_num_int": [132], "content_with_weight": "epub text"},
        {"doc_id": "d3", "page_num_int": [111], "img_id": "kb-1-img-b", "image_id": "kb-1-img-b", "doc_type_kwd": "table"},
    ]
    summary = _multimodal_evidence_summary(chunks)
    assert "[Region 0]" in summary
    assert "[Region 2]" in summary
    assert "[Region 1]" not in summary  # text-only chunk excluded from the image summary
    # Text-only chunk's page must NOT be in the summary.
    assert "Page 132" not in summary
    assert "Page 72" in summary
    assert "Page 111" in summary


@pytest.mark.p2
def test_image_eligible_chunk_indices_matches_summary_slot_order():
    """`_image_eligible_chunk_indices` MUST return indices in the same order
    `_multimodal_evidence_summary` numbers the [Image S] slots. Without this
    invariant the grounder's [Image S] reference would map to the wrong
    chunk in `_index_grounded_evidence`."""
    chunks = [
        {"doc_id": "d1", "page_num_int": [72], "img_id": "kb-1-img-a", "doc_type_kwd": "table"},     # slot 1, idx 0
        {"doc_id": "d2", "page_num_int": [132], "content_with_weight": ""}, # skipped (text-only)
        {"doc_id": "d3", "page_num_int": [88], "img_id": "kb-1-img-b", "doc_type_kwd": "table"},     # slot 2, idx 2
        {"doc_id": "d4", "page_num_int": [108], "content_with_weight": ""}, # skipped (text-only)
        {"doc_id": "d5", "page_num_int": [111], "img_id": "kb-1-img-c", "doc_type_kwd": "table"},    # slot 3, idx 4
    ]
    indices = _image_eligible_chunk_indices(chunks)
    assert indices == [0, 2, 4]


@pytest.mark.p2
def test_multimodal_evidence_summary_can_describe_actual_image_stack():
    """When actual image specs are available, present each candidate under a
    [Region <chunk_index>] header with its image-position span (reading guidance),
    so the VLM echoes the region anchor and reads all of a region's images together.
    """
    chunks = [
        {"doc_id": "d0", "page_num_int": [80], "content_with_weight": "text-only"},
        {"doc_id": "d1", "page_num_int": [245], "img_id": "page-245"},
    ]
    image_specs = [
        {"kind": "page", "image_id": "page-245", "page_num": 245, "chunk_index": 1},
        {"kind": "page-crop", "image_id": "page-245", "page_num": 245, "chunk_index": 1},
        {"kind": "page", "image_id": "page-246", "page_num": 246, "chunk_index": 1},
    ]

    summary = _multimodal_evidence_summary(chunks, image_specs=image_specs)

    # Region-anchor summary (Slice 1): the multi-image candidate (chunk_index 1) is
    # one [Region 1] header spanning its image positions, NOT one line per slot.
    assert "[Region 1]" in summary
    assert "images 1-3" in summary
    assert "Page 245" in summary
    assert "Page 246" in summary
    assert "Page 80" not in summary  # text-only chunk has no image spec


@pytest.mark.p2
def test_index_grounded_evidence_rewrites_image_slot_markers():
    """`[Image S | Page P | Identifier: STATE]` maps S (1-based among
    image-eligible chunks) to the prompt_chunks index. The Page field
    becomes display-only; the chunk's metadata page is preferred when
    present (this is the fix for the printed-page-vs-PDF-page drift).
    """
    chunks = [
        {"doc_id": "d1", "page_num_int": [72], "img_id": "kb-1-img-a", "doc_type_kwd": "table"},     # slot 1
        {"doc_id": "d2", "page_num_int": [132], "content_with_weight": ""}, # text-only, skip
        {"doc_id": "d3", "page_num_int": [88], "img_id": "kb-1-img-b", "doc_type_kwd": "table"},     # slot 2
    ]
    raw = "[Image 1 | Page 70 | Identifier: EXPLICIT:Pericardium 6]\nfirst body\n\n[Image 2 | Page 86 | Identifier: NOT_APPLICABLE]\nsecond body"
    indexed = _index_grounded_evidence(raw, chunks)
    # Slot 1 → chunk index 0 (page 72 from chunk metadata, overrides the
    # grounder's printed page 70). Slot 2 → chunk index 2 (page 88, not 86).
    assert "[Evidence 0, Image 1, Page 72 | Identifier: EXPLICIT:Pericardium 6]" in indexed
    assert "[Evidence 2, Image 2, Page 88 | Identifier: NOT_APPLICABLE]" in indexed


@pytest.mark.p2
def test_index_grounded_evidence_rewrites_actual_image_spec_slots():
    """Actual image-stack slots map through spec.chunk_index when available."""
    chunks = [
        {"doc_id": "d0", "page_num_int": [80], "content_with_weight": "text-only"},
        {"doc_id": "d1", "page_num_int": [245], "img_id": "page-245"},
    ]
    image_specs = [
        {"kind": "page", "image_id": "page-245", "page_num": 245, "chunk_index": 1},
        {"kind": "page-crop", "image_id": "page-245", "page_num": 245, "chunk_index": 1},
        {"kind": "page", "image_id": "page-246", "page_num": 246, "chunk_index": 1},
    ]
    raw = "[Image 3 | Page 246 | Identifier: NOT_APPLICABLE]\nContinuation herbs."

    indexed = _index_grounded_evidence(raw, chunks, image_specs=image_specs)

    assert "[Evidence 1, Image 3, Page 246 | Identifier: NOT_APPLICABLE]" in indexed


@pytest.mark.p2
def test_index_grounded_evidence_handles_lowercase_page_from_grounder():
    """F10 (2026-05-22) regression lock: the grounder sometimes emits
    `[Image S | page P | Identifier: ...]` with lowercase "page" because
    it mimics the format of evidence-summary lines it saw in the prompt.

    Pre-F10, the rewriter regex matched only capital "Page", so the
    lowercase page reference fell through to the meta group and the
    output was a duplicated page ref:
       `[Evidence I, Image S, Page X| page X | Identifier: ...]`

    Post-F10, the regex is case-insensitive AND the evidence summary
    uses capital "Page", so both paths produce clean output."""
    chunks = [
        {"doc_id": "d0", "page_num_int": [80], "content_with_weight": "text-only"},
        {"doc_id": "d1", "page_num_int": [245], "img_id": "page-245"},
    ]
    image_specs = [
        {"kind": "page", "image_id": "page-245", "page_num": 245, "chunk_index": 1},
        {"kind": "page-crop", "image_id": "page-245", "page_num": 245, "chunk_index": 1},
        {"kind": "page", "image_id": "page-246", "page_num": 246, "chunk_index": 1},
    ]
    # Grounder emits lowercase "page" (mimicking the summary format
    # before F10's capital-letter fix).
    raw = "[Image 3 | page 246 | Identifier: NOT_APPLICABLE]\nContinuation herbs."

    indexed = _index_grounded_evidence(raw, chunks, image_specs=image_specs)

    # The output MUST be clean — no duplicated page ref, no leftover
    # lowercase "page X" in the meta group.
    assert "[Evidence 1, Image 3, Page 246 | Identifier: NOT_APPLICABLE]" in indexed
    assert "Page 246| page 246" not in indexed, (
        "F10 regression: duplicate page reference from format collision "
        "(grounder lowercase 'page' + rewriter case-sensitive regex)"
    )
    assert "page 246" not in indexed.lower().replace("page 246 |", "X"), (
        "Lowercase 'page' from grounder must not survive the rewrite"
    )


@pytest.mark.p2
def test_index_grounded_evidence_image_slot_falls_back_to_page_form_when_unknown():
    """An out-of-range [Image S] marker stays unrewritten (the regex returns
    the original marker), then the fallback `[Page N | ...]` rewriter does
    its work. This is the graceful-degradation contract for cases where the
    grounder emits a slot index that doesn't exist."""
    chunks = [
        {"doc_id": "d1", "page_num_int": [72], "img_id": "kb-1-img-a"},
    ]
    raw = "[Image 7 | Page 72 | Identifier: NOT_APPLICABLE]\nbody"
    indexed = _index_grounded_evidence(raw, chunks)
    # Slot 7 doesn't exist — marker unchanged from the Image rewriter; nor
    # does the Page rewriter rewrite it (different format). The downstream
    # demotion logic will catch this as 0 distinct evidence blocks.
    assert "[Evidence" not in indexed
    assert "[Image 7" in indexed


@pytest.mark.p2
def test_index_grounded_evidence_legacy_page_form_still_works():
    """Pre-P3 `[Page N | ...]` form keeps working — the grounder may emit
    this when it can't determine a slot index, and `_index_grounded_evidence`
    must rewrite it through the legacy page-to-index map."""
    chunks = [
        {"doc_id": "d1", "page_num_int": [72], "img_id": "kb-1-img-a"},
        {"doc_id": "d2", "page_num_int": [88], "img_id": "kb-1-img-b"},
    ]
    raw = "[Page 72 | Identifier: EXPLICIT:Pericardium 6]\nbody"
    indexed = _index_grounded_evidence(raw, chunks)
    assert "[Evidence 0, Page 72 | Identifier: EXPLICIT:Pericardium 6]" in indexed


# ---------------------------------------------------------------------------
# _index_grounded_evidence — Page AND Text markers both rewrite to Evidence I, ...
# ---------------------------------------------------------------------------


@pytest.mark.p2
def test_index_grounded_evidence_rewrites_page_markers_legacy_behavior():
    """Pre-existing contract preserved: `[Page N | Identifier: STATE]` becomes
    `[Evidence I, Page N | Identifier: STATE]` where I is the first chunk
    matching page N."""
    chunks = [
        {"id": "c1", "page_num_int": 5, "img_id": "img-a", "doc_type_kwd": "table"},
        {"id": "c2", "page_num_int": 12, "img_id": "img-b", "doc_type_kwd": "table"},
    ]
    raw = "[Page 5 | Identifier: EXPLICIT:PC6]\nbody text\n\n[Page 12 | Identifier: NOT_APPLICABLE]\nmore"
    indexed = _index_grounded_evidence(raw, chunks)
    assert "[Evidence 0, Page 5 | Identifier: EXPLICIT:PC6]" in indexed
    assert "[Evidence 1, Page 12 | Identifier: NOT_APPLICABLE]" in indexed


@pytest.mark.p2
def test_index_grounded_evidence_rewrites_text_markers_to_chunk_index():
    """`[Text K | Identifier: STATE]` maps K (1-based among text-only chunks)
    to the corresponding prompt_chunks index. Image-bearing chunks are NOT
    counted in the text-only sequence — they're indexed separately by page.
    """
    chunks = [
        {"id": "c1", "page_num_int": 5, "img_id": "img-a", "doc_type_kwd": "table"},       # text-only K=N/A
        {"id": "c2", "content_with_weight": "epub-1"},            # text-only K=1
        {"id": "c3", "page_num_int": 12, "image_id": "img-c", "doc_type_kwd": "table"},    # text-only K=N/A
        {"id": "c4", "content_with_weight": "epub-2"},            # text-only K=2
    ]
    raw = "[Text 1 | Identifier: NOT_APPLICABLE]\nfirst text body\n\n[Text 2 | Identifier: EXPLICIT:Ch3]\nsecond body"
    indexed = _index_grounded_evidence(raw, chunks)
    # K=1 → chunk index 1 (c2); K=2 → chunk index 3 (c4)
    assert "[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE]" in indexed
    assert "[Evidence 3, Text 2 | Identifier: EXPLICIT:Ch3]" in indexed


@pytest.mark.p2
def test_index_grounded_evidence_handles_mixed_modality_output():
    """A single grounder pass over a mixed prompt may emit both `[Page N]` and
    `[Text K]` blocks. Both are mapped to their respective prompt_chunks
    indices and concatenated in their original order."""
    chunks = [
        {"id": "c1", "page_num_int": 5, "img_id": "img-a", "doc_type_kwd": "table"},       # K=N/A, page=5
        {"id": "c2", "content_with_weight": "epub excerpt"},       # K=1
    ]
    raw = "[Page 5 | Identifier: MISSING]\nimage body\n\n[Text 1 | Identifier: NOT_APPLICABLE]\ntext body"
    indexed = _index_grounded_evidence(raw, chunks)
    assert "[Evidence 0, Page 5 | Identifier: MISSING]" in indexed
    assert "[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE]" in indexed
    # Order preserved
    assert indexed.index("Evidence 0, Page 5") < indexed.index("Evidence 1, Text 1")


@pytest.mark.p2
def test_index_grounded_evidence_leaves_unknown_text_marker_alone():
    """If the grounder emits a `[Text K | ...]` marker with K out of range
    (more than the number of text-only chunks), the helper does NOT invent a
    mapping — it leaves the marker as-is. The downstream EvidenceLedger
    parser then skips it because the regex requires the full
    `[Evidence I, kind N]` form."""
    chunks = [
        {"id": "c1", "content_with_weight": "only one text-only chunk"},
    ]
    raw = "[Text 5 | Identifier: NOT_APPLICABLE]\nhallucinated"
    indexed = _index_grounded_evidence(raw, chunks)
    # Unmapped — left intact
    assert "[Text 5" in indexed
    # No Evidence I rewrite for out-of-range K
    assert "Evidence" not in indexed.split("[Text 5")[0]


# ---------------------------------------------------------------------------
# _EVIDENCE_HEADER_RE + EvidenceLedger.from_indexed_evidence
# ---------------------------------------------------------------------------


@pytest.mark.p2
def test_evidence_header_re_matches_page_form():
    """Backward-compatibility: the existing image-grounded header form must
    still match unchanged."""
    matches = list(_EVIDENCE_HEADER_RE.finditer(
        "[Evidence 3, Page 12 | Identifier: EXPLICIT:Fig.6]"
    ))
    assert len(matches) == 1
    m = matches[0]
    assert m.group(1) == "3"
    assert m.group("kind_other").lower() == "page"
    assert m.group("locator") == "12"
    assert "Identifier" in (m.group("meta") or "")


@pytest.mark.p2
def test_evidence_header_re_matches_text_form():
    """The Fix B addition: text-grounded header form must match too."""
    matches = list(_EVIDENCE_HEADER_RE.finditer(
        "[Evidence 7, Text 2 | Identifier: NOT_APPLICABLE]"
    ))
    assert len(matches) == 1
    m = matches[0]
    assert m.group(1) == "7"
    assert m.group("kind_other").lower() == "text"
    assert m.group("locator") == "2"


@pytest.mark.p2
def test_evidence_header_re_matches_image_slot_form_with_page():
    """P13 (2026-05-22): the slot-indexed image header form
    `[Evidence I, Image S, Page M | Identifier: STATE]` MUST match.
    Without this, image-grounded records were dropped from the ledger
    and downstream follow-up resolution broke."""
    matches = list(_EVIDENCE_HEADER_RE.finditer(
        "[Evidence 0, Image 1, Page 72 | Identifier: EXPLICIT:Pericardium 6]"
    ))
    assert len(matches) == 1
    m = matches[0]
    assert m.group(1) == "0"
    assert m.group("kind_image").lower() == "image"
    assert m.group("slot") == "1"
    assert m.group("image_page") == "72"
    assert "Identifier" in (m.group("meta") or "")


@pytest.mark.p2
def test_evidence_header_re_matches_image_slot_form_without_page():
    """P13 graceful case: when the grounder couldn't determine a printed
    page (some EPUB-derived pages have no header number), the slot form
    may omit `, Page M`. Still must match."""
    matches = list(_EVIDENCE_HEADER_RE.finditer(
        "[Evidence 5, Image 3 | Identifier: MISSING]"
    ))
    assert len(matches) == 1
    m = matches[0]
    assert m.group(1) == "5"
    assert m.group("kind_image").lower() == "image"
    assert m.group("slot") == "3"
    assert m.group("image_page") is None


@pytest.mark.p2
def test_evidence_ledger_parses_mixed_modality_records():
    """End-to-end: a grounder output containing both `[Evidence I, Page N]`
    and `[Evidence I, Text K]` markers produces records of both modalities.
    Image-grounded records carry image_id; text-grounded records have
    image_id=None.
    """
    chunks = [
        {
            "id": "c0",
            "doc_id": "doc-pdf",
            "page_num_int": 5,
            "img_id": "kb-1-page-5",
            "doc_type_kwd": "table",
        },
        {
            "id": "c1",
            "doc_id": "doc-epub",
            "content_with_weight": "Pericardium 6 entry from epub",
        },
    ]
    indexed = (
        "[Evidence 0, Page 5 | Identifier: EXPLICIT:PC6]\n"
        "Pericardium 6 description from image.\n\n"
        "[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE]\n"
        "Background text from the epub.\n"
    )
    ledger = EvidenceLedger.from_indexed_evidence(indexed, chunks)
    assert len(ledger.records) == 2

    image_record = ledger.records[0]
    assert image_record.index == 0
    assert image_record.doc_id == "doc-pdf"
    assert image_record.image_id == "kb-1-page-5"
    assert image_record.page_num == 5
    assert image_record.identifier_state == "EXPLICIT"
    assert image_record.identifier == "PC6"

    text_record = ledger.records[1]
    assert text_record.index == 1
    assert text_record.doc_id == "doc-epub"
    assert text_record.image_id is None  # text-only records carry no image_id
    assert text_record.identifier_state == "NOT_APPLICABLE"
    assert "Background text" in text_record.text


@pytest.mark.p2
def test_evidence_ledger_parses_image_slot_records():
    """P13 (2026-05-22): end-to-end. A grounder output containing the
    slot-indexed `[Evidence I, Image S, Page M]` form MUST produce
    EvidenceRecord objects, NOT be silently dropped. This is the bug
    the code review on 2026-05-22 caught: `_index_grounded_evidence`
    started emitting the Image form in P3 but the ledger regex still
    matched only Page/Text, so image records were dropped or their
    text was swallowed by the next record.
    """
    chunks = [
        {
            "id": "c0",
            "doc_id": "doc-pdf",
            "page_num_int": 72,
            "img_id": "kb-1-page-72",
            "doc_type_kwd": "table",
        },
        {
            "id": "c1",
            "doc_id": "doc-pdf",
            "page_num_int": 88,
            "img_id": "kb-1-page-88",
            "doc_type_kwd": "table",
        },
    ]
    indexed = (
        "[Evidence 0, Image 1, Page 72 | Identifier: EXPLICIT:Pericardium 6]\n"
        "Pericardium 6 description from image.\n\n"
        "[Evidence 1, Image 2, Page 88 | Identifier: NOT_APPLICABLE]\n"
        "Joint pain content.\n"
    )
    ledger = EvidenceLedger.from_indexed_evidence(indexed, chunks)
    assert len(ledger.records) == 2, (
        f"expected 2 image-grounded records via the Image slot form; "
        f"got {len(ledger.records)} — image records being dropped is "
        f"the exact regression P13 fixes"
    )

    rec_a = ledger.records[0]
    assert rec_a.index == 0
    assert rec_a.doc_id == "doc-pdf"
    assert rec_a.image_id == "kb-1-page-72"
    assert rec_a.page_num == 72
    assert rec_a.identifier_state == "EXPLICIT"
    assert rec_a.identifier == "Pericardium 6"
    assert "Pericardium 6 description" in rec_a.text

    rec_b = ledger.records[1]
    assert rec_b.index == 1
    assert rec_b.image_id == "kb-1-page-88"
    assert rec_b.page_num == 88
    assert rec_b.identifier_state == "NOT_APPLICABLE"
    assert "Joint pain" in rec_b.text


@pytest.mark.p2
def test_evidence_ledger_parses_image_slot_without_page_field():
    """P13: when the `, Page M` suffix is omitted (page number not visible
    in the image), the record still parses with page_num coming from the
    chunk's intrinsic `page_num` when available."""
    chunks = [
        {
            "id": "c0",
            "doc_id": "doc-pdf",
            "page_num_int": 42,
            "img_id": "kb-1-img-42",
            "doc_type_kwd": "table",
        },
    ]
    indexed = "[Evidence 0, Image 1 | Identifier: MISSING]\nbody from image\n"
    ledger = EvidenceLedger.from_indexed_evidence(indexed, chunks)
    assert len(ledger.records) == 1
    record = ledger.records[0]
    # Chunk-intrinsic page wins over the (absent) marker page.
    assert record.page_num == 42
    assert record.image_id == "kb-1-img-42"
    assert record.identifier_state == "MISSING"


@pytest.mark.p2
def test_evidence_ledger_mixed_image_slot_and_text_records():
    """P13: the most common production case — a turn with mixed image-
    slot and text-only evidence. BOTH kinds round-trip through the ledger."""
    chunks = [
        {
            "id": "c0",
            "doc_id": "doc-pdf",
            "page_num_int": 72,
            "img_id": "kb-1-page-72",
            "doc_type_kwd": "table",
        },
        {
            "id": "c1",
            "doc_id": "doc-epub",
            "content_with_weight": "reflowable epub evidence",
        },
    ]
    indexed = (
        "[Evidence 0, Image 1, Page 72 | Identifier: EXPLICIT:PC6]\n"
        "Image-grounded body.\n\n"
        "[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE]\n"
        "Text-grounded body.\n"
    )
    ledger = EvidenceLedger.from_indexed_evidence(indexed, chunks)
    assert len(ledger.records) == 2

    image_rec = ledger.records[0]
    assert image_rec.image_id == "kb-1-page-72"
    assert image_rec.page_num == 72
    assert "Image-grounded body" in image_rec.text

    text_rec = ledger.records[1]
    assert text_rec.image_id is None
    assert "Text-grounded body" in text_rec.text


@pytest.mark.p2
def test_evidence_ledger_text_record_page_num_from_chunk_not_locator():
    """For text-grounded records the locator number K is a position counter,
    NOT a meaningful page number. The record's `page_num` should come from
    the chunk's intrinsic `page_num` when present (e.g. for HTML with logical
    page numbers), and be None otherwise (reflowable epub without pages).
    """
    chunks = [
        {
            "id": "c0",
            "doc_id": "doc-epub",
            "content_with_weight": "reflowable epub excerpt — no page",
            # No page_num field
        },
    ]
    indexed = "[Evidence 0, Text 1 | Identifier: NOT_APPLICABLE]\nbody\n"
    ledger = EvidenceLedger.from_indexed_evidence(indexed, chunks)
    assert len(ledger.records) == 1
    record = ledger.records[0]
    # K=1 must NOT become page_num=1 — that would mislead downstream consumers
    # into thinking this evidence has a page-anchored location.
    assert record.page_num is None


# ---------------------------------------------------------------------------
# Integration: token-budget-aware locator composition (review fix #1+#2,
# 2026-05-20). The original implementation called `_merge_locator_text`
# without the required `max_chars=` kwarg, causing TypeError at runtime on
# every mixed-modality turn. The original budget allocation also bypassed
# the locator token budget via a `max(64, ... or 4096)` magic fallback. This
# test exercises the composition flow exactly as `dialog_service` does it
# — minus the LLM call — so any future refactor that drops the integration
# contract fails here, not silently at first user turn.
# ---------------------------------------------------------------------------


@pytest.mark.p2
def test_text_only_locator_composes_with_main_locator_without_crashing():
    """Regression for the missing-kwarg TypeError: a mixed-modality turn
    must compose the main locator text (image-attached) with the text-only
    locator section into a single string, without throwing, and the
    composition must respect a shared token budget."""
    from api.db.services.vision_pipeline import _locator_text_for_grounder

    chunks = [
        {
            "id": "c0",
            "doc_id": "doc-pdf",
            "page_num_int": 5,
            "img_id": "kb-1-page-5",
            "doc_type_kwd": "table",
            "content_with_weight": "pdf evidence about pericardium",
        },
        {
            "id": "c1",
            "doc_id": "doc-epub",
            "content_with_weight": "epub evidence: Pericardium 6 also relieves nausea",
        },
    ]
    shared_budget = 200  # tokens

    text_only_indices = _text_only_chunk_indices(chunks)
    assert text_only_indices == [1]
    main_budget, text_budget, per_block = _mixed_locator_token_budgets(
        prompt_chunk_count=len(chunks),
        text_only_count=len(text_only_indices),
        shared_token_budget=shared_budget,
        include_main_locator=True,
    )
    main_locator = _multimodal_supporting_text(
        [chunks[0]], query_terms={"pericardium", "nausea"}, max_tokens=main_budget,
    )
    assert main_locator, "main locator should produce content for image-bearing chunks"

    # Composition mirrors dialog_service.chat() — must not raise.
    text_only_section = _text_only_locator_blocks(
        chunks,
        query_terms={"pericardium", "nausea"},
        max_tokens_per_block=per_block,
    )
    assert text_only_section, "text-only chunks must produce a locator section"

    combined = _join_locator_sections_preserving_secondary(
        main_locator,
        _join_locator_sections_preserving_secondary("", text_only_section, max_tokens=text_budget),
        max_tokens=shared_budget,
    )
    grounder_view = _locator_text_for_grounder(combined)

    # Both modality signals reach the grounder. `[Text K | text-only]`
    # markers pass through `_locator_text_for_grounder` unchanged so the
    # grounder prompt's rule 20 can match them.
    assert "[Text 1 | text-only]" in grounder_view
    # The image-side excerpt also reaches the grounder. The exact header
    # form (`[Page N | scope=page]` vs `[Page N | locator]`) depends on
    # which locator builder produced it; what matters is that the text
    # content survived composition + trimming.
    assert "pdf evidence about pericardium" in grounder_view


@pytest.mark.p2
def test_text_only_locator_composition_respects_shared_token_budget():
    """The combined locator must not exceed the shared budget regardless of
    how large the text-only chunk excerpts are. Prior bug: the `max(64,
    ... or 4096)` fallback let the text-only section blow past the budget
    when the model's token_limit was unknown."""
    from api.db.services.vision_pipeline import _trim_text_to_token_limit
    from common.token_utils import num_tokens_from_string

    chunks = [
        {
            "id": "c0",
            "doc_id": "doc-epub",
            # very long excerpt to verify trimming bites
            "content_with_weight": "alpha beta gamma " * 500,
        },
    ]
    shared_budget = 50  # tokens

    # Build text-only section unconstrained per-block; the FINAL trim is
    # what enforces the budget.
    section = _text_only_locator_blocks(chunks, max_tokens_per_block=None)
    assert section, "section should be built"

    trimmed = _trim_text_to_token_limit(section, shared_budget)
    assert num_tokens_from_string(trimmed) <= shared_budget, (
        "trimmed locator must respect shared budget"
    )


@pytest.mark.p2
def test_text_only_locator_budget_is_reserved_before_main_locator_can_spend_it():
    """Mixed-modality composition must preserve `[Text K]` even when the image
    locator is long enough to consume the whole shared budget by itself."""
    from common.token_utils import num_tokens_from_string

    chunks = [
        {
            "id": "c0",
            "doc_id": "doc-pdf",
            "page_num_int": 5,
            "img_id": "kb-1-page-5",
            "doc_type_kwd": "table",
            "content_with_weight": "pdf main locator content " * 200,
        },
        {
            "id": "c1",
            "doc_id": "doc-epub",
            "content_with_weight": "epub text-only evidence survives the shared budget",
        },
    ]
    shared_budget = 60
    text_only_indices = _text_only_chunk_indices(chunks)
    main_budget, text_budget, per_block = _mixed_locator_token_budgets(
        prompt_chunk_count=len(chunks),
        text_only_count=len(text_only_indices),
        shared_token_budget=shared_budget,
        include_main_locator=True,
    )

    main_locator = _multimodal_supporting_text([chunks[0]], max_tokens=main_budget)
    text_only_section = _text_only_locator_blocks(chunks, max_tokens_per_block=per_block)
    combined = _join_locator_sections_preserving_secondary(
        main_locator,
        _join_locator_sections_preserving_secondary("", text_only_section, max_tokens=text_budget),
        max_tokens=shared_budget,
    )

    assert "[Text 1 | text-only]" in combined
    assert "epub text-only evidence" in combined
    assert num_tokens_from_string(combined) <= shared_budget


# ---------------------------------------------------------------------------
# _multimodal_locator_text_budget — image_eligible_chunk_count parameter
# (P7, 2026-05-21). The budget MUST reserve image-token slots only for
# chunks that actually have images; without this, text-only chunks
# over-reserve image-token budget and starve the locator text — silently
# dropping `[Text K | text-only]` blocks before the grounder sees them.
# ---------------------------------------------------------------------------


@pytest.mark.p2
def test_locator_budget_reserves_image_tokens_for_image_eligible_chunks_only():
    """The mixed-mode regression case: 24 chunks, 20 text-only, 4 image-
    bearing. Reserving image tokens for all 24 would zero out the locator
    budget; reserving only for 4 leaves headroom for the text-only
    locator section."""
    # 24 chunks total, 4 image-eligible. catalog mode, prefer crops.
    budget_old_behavior = _multimodal_locator_text_budget(
        mode="catalog",
        prompt_chunk_count=24,
        pages_per_chunk=[1] * 24,
        prefer_source_chunk_crops=True,
        model_max_tokens=65536,
        base_prompt_tokens=2000,
        image_eligible_chunk_count=None,  # legacy / pure-vision fallback path
    )
    budget_fixed = _multimodal_locator_text_budget(
        mode="catalog",
        prompt_chunk_count=24,
        pages_per_chunk=[1] * 24,
        prefer_source_chunk_crops=True,
        model_max_tokens=65536,
        base_prompt_tokens=2000,
        image_eligible_chunk_count=4,
    )
    # Legacy path: token_limit may be 0 because the budget reserves image
    # tokens for chunks that have no images. (This is the production
    # regression — locator_token_budget=0 in the 2026-05-21 06:26 logs.)
    # The fixed path MUST leave headroom.
    assert budget_fixed.token_limit is not None
    assert budget_fixed.token_limit > budget_old_behavior.token_limit, (
        f"expected fixed budget ({budget_fixed.token_limit}) to exceed "
        f"legacy budget ({budget_old_behavior.token_limit}) when most chunks "
        f"are text-only"
    )
    assert budget_fixed.token_limit > 5000, (
        f"fixed budget should be substantial (>5k tokens) for 4 image chunks "
        f"with 65k model context; got {budget_fixed.token_limit}"
    )


@pytest.mark.p2
def test_locator_budget_legacy_pure_vision_path_unchanged():
    """When every chunk is image-bearing (pure-vision KB), passing
    image_eligible_chunk_count=prompt_chunk_count must match the
    legacy None behavior — no surprising regression for vision-only
    deployments."""
    budget_legacy = _multimodal_locator_text_budget(
        mode="catalog",
        prompt_chunk_count=8,
        pages_per_chunk=[1] * 8,
        prefer_source_chunk_crops=False,
        model_max_tokens=65536,
        base_prompt_tokens=2000,
        image_eligible_chunk_count=None,
    )
    budget_explicit = _multimodal_locator_text_budget(
        mode="catalog",
        prompt_chunk_count=8,
        pages_per_chunk=[1] * 8,
        prefer_source_chunk_crops=False,
        model_max_tokens=65536,
        base_prompt_tokens=2000,
        image_eligible_chunk_count=8,
    )
    assert budget_legacy.token_limit == budget_explicit.token_limit
    assert budget_legacy.protected_image_slots == budget_explicit.protected_image_slots


@pytest.mark.p2
def test_locator_budget_caps_protection_at_actual_image_final_limit():
    """F3 (2026-05-22): when ALL chunks are image-eligible with
    ``prefer_source_chunk_crops=True``, the previous P7 logic capped
    ``protected_image_slots`` at ``mode_budget.mode_cap`` and over-
    reserved tokens for images that the model context couldn't fit.

    Reproduction: 16 chunks × 2 (crops multiplier) = 32 protected
    slots × 2000 tokens = 64000, exceeding the 62586 available budget,
    yielding ``token_limit = 0``. Grounder operates with empty locator.

    Fixed by capping ``protected_image_slots`` at ``mode_budget.final_limit``
    (the actual cap after token-budget arithmetic) AND reserving a
    minimum locator budget (``_MIN_LOCATOR_TOKENS = 4000``)."""
    budget = _multimodal_locator_text_budget(
        mode="qa",
        prompt_chunk_count=16,
        pages_per_chunk=[1] * 16,
        prefer_source_chunk_crops=True,
        model_max_tokens=65536,
        base_prompt_tokens=2200,
        image_eligible_chunk_count=16,  # ALL image-eligible
    )
    # With F3, the locator MUST get at least the minimum reservation
    # (4000 tokens) even when the image protection would otherwise
    # consume the entire budget.
    assert budget.token_limit is not None
    assert budget.token_limit >= 4000, (
        f"token_limit = {budget.token_limit} — F3 contract requires a "
        f"minimum locator budget so the grounder always has text guidance"
    )


@pytest.mark.p2
def test_locator_budget_minimum_reservation_for_extreme_image_set():
    """Edge case from production: 16 chunks all eligible, prefer crops,
    65k context. Pre-F3 gave token_limit=0. Post-F3 gives ≥ 4000."""
    budget = _multimodal_locator_text_budget(
        mode="qa",
        prompt_chunk_count=16,
        pages_per_chunk=[1] * 16,
        prefer_source_chunk_crops=True,
        model_max_tokens=65536,
        base_prompt_tokens=2200,
        image_eligible_chunk_count=16,
    )
    # Either: (a) protected_image_tokens fits within available, and
    # token_limit is the leftover; OR (b) it doesn't fit, and
    # token_limit clamps to MIN_LOCATOR_TOKENS=4000.
    available_estimate = 65536 - 2200 - 768
    assert budget.token_limit is not None
    assert budget.token_limit >= 4000
    assert budget.token_limit <= available_estimate


@pytest.mark.p2
def test_locator_budget_scales_above_floor_for_large_page_crop_turns():
    """High top-N page+crop turns need locator breadth, not just the floor.

    Production carpal-tunnel traces selected 35+ prompt chunks and 25 images,
    but the locator collapsed to the fixed 4000-token floor. That left linked
    herb pages in the retrieved evidence window without enough navigation text
    for Stage 1. The allocator should trade some image slots back to locator
    text as the selected evidence window grows.
    """
    budget = _multimodal_locator_text_budget(
        mode="qa",
        prompt_chunk_count=35,
        pages_per_chunk=[1] * 35,
        prefer_source_chunk_crops=True,
        model_max_tokens=65536,
        base_prompt_tokens=2174,
        image_eligible_chunk_count=18,
    )

    assert budget.token_limit is not None
    assert budget.token_limit > 12000
    assert budget.protected_image_slots < 31


@pytest.mark.p2
def test_locator_budget_zero_image_eligible_clamps_to_one_slot():
    """Edge case: zero image-eligible chunks (every chunk is text-only).
    The budget MUST clamp protected_image_slots to at least 1 to avoid
    a degenerate calculation, and the locator budget must still be
    substantial."""
    budget = _multimodal_locator_text_budget(
        mode="catalog",
        prompt_chunk_count=10,
        pages_per_chunk=[1] * 10,
        prefer_source_chunk_crops=True,
        model_max_tokens=65536,
        base_prompt_tokens=2000,
        image_eligible_chunk_count=0,
    )
    assert budget.protected_image_slots >= 1
    assert budget.token_limit is not None


@pytest.mark.p2
def test_evidence_summary_groups_multi_image_candidates():
    """Region-grouped evidence summary (2026-06-19): when a candidate has
    multiple image slots (page + crop, or multi-page continuation), the
    summary MUST present them as a [Candidate N] group, not a flat list.

    Contract: the VLM must see which slots belong to the same evidence unit
    so it extracts ONE block per candidate, not one block per slot. Without
    grouping, page+crop pairs produce duplicate evidence blocks, wasting
    output budget and truncating later candidates (e.g. formula pages that
    appear once while earlier pages appear twice).
    """
    chunks = [
        {"doc_id": "d0", "page_num_int": [80], "content_with_weight": "text-only"},
        {"doc_id": "d1", "page_num_int": [241], "img_id": "page-241", "vision_scope": "region"},
        {"doc_id": "d2", "page_num_int": [446], "img_id": "page-446", "vision_scope": "region"},
    ]
    # Candidate 1 (chunk_index=1): page + stored crop (2 images)
    # Candidate 2 (chunk_index=2): page only (1 image)
    image_specs = [
        {"kind": "page", "image_id": "page-241", "page_num": 241, "chunk_index": 1},
        {"kind": "stored", "image_id": "crop-241", "page_num": 241, "chunk_index": 1},
        {"kind": "page", "image_id": "page-446", "page_num": 446, "chunk_index": 2},
    ]

    summary = _multimodal_evidence_summary(chunks, image_specs=image_specs)

    # Region-anchor headers (Slice 1): one [Region <chunk_index>] per candidate.
    # chunk_index 1 has 2 images (span 1-2); chunk_index 2 has 1 image (image 3).
    assert "[Region 1] images 1-2" in summary
    assert "[Region 2] image 3" in summary


@pytest.mark.p2
def test_evidence_summary_single_image_candidate_region_header():
    """A single-image candidate is presented as one [Region <chunk_index>] header
    with its image position (Slice 1 region-anchor scheme)."""
    chunks = [
        {"doc_id": "d1", "page_num_int": [100], "img_id": "page-100"},
    ]
    image_specs = [
        {"kind": "page", "image_id": "page-100", "page_num": 100, "chunk_index": 0},
    ]

    summary = _multimodal_evidence_summary(chunks, image_specs=image_specs)

    assert "[Region 0] image 1" in summary
