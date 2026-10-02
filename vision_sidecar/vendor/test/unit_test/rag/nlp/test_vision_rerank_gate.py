"""Vision-rerank threshold-gate behaviour.

Verifies that the relative-score gate inside `_rerank_vision_candidates`
drops candidates whose late-interaction (MaxSim) score is below
`min_relative_score * top_score`. This is the structural defence against
off-topic vision pages flowing into the answer context for text-leaning
questions when a vision rerank model is configured.
"""

from __future__ import annotations

from contextlib import contextmanager
from io import BytesIO
from unittest.mock import patch

import numpy as np
import pytest

from rag.nlp.search import Dealer
from rag.utils.vision_rag import (
    VISION_SCOPE_FIELD,
    VISION_RERANK_MIN_RELATIVE_DEFAULT,
    vision_rerank_min_relative,
)


class _FakeRerankModel:
    """Returns predetermined scores for whatever images it's handed."""

    def __init__(self, scores: list[float], llm_name: str = "fake-vision-rerank"):
        self._scores = scores
        self.model_config = {"llm_name": llm_name}

    def score_visual_query_images(self, _query: str, images):
        return np.asarray(self._scores[: len(images)], dtype=np.float64), 0


def _candidate(img_id: str) -> dict:
    return {"id": img_id, "payload": {"img_id": img_id}, "score": 0.0}


@contextmanager
def _patched_image_loading(loader_returns):
    """Patch out the storage + image loader so the rerank fn can iterate.

    `loader_returns` is a list aligned with the candidates passed in;
    each entry is either a pseudo-image object (truthy) or None to signal
    "skip this candidate".
    """
    image_iter = iter(loader_returns)

    def _fake_id2image(_img_id, _storage_get):
        try:
            return next(image_iter)
        except StopIteration:
            return None

    async def _fake_thread_pool_exec(fn, *args):
        return fn(*args)

    with patch("rag.nlp.search.id2image", _fake_id2image), \
         patch("rag.nlp.search.thread_pool_exec", _fake_thread_pool_exec), \
         patch("rag.nlp.search.settings") as mock_settings:
        mock_settings.STORAGE_IMPL.get = lambda *_a, **_kw: BytesIO()
        yield


@pytest.mark.asyncio
async def test_gate_drops_low_relative_candidates():
    """0.6 cut on scores [10, 8, 5, 3] → keep 10, 8 (both ≥ 6); drop 5, 3."""
    dealer = Dealer.__new__(Dealer)
    candidates = [_candidate(f"img-{i}") for i in range(4)]
    images = [BytesIO() for _ in candidates]

    with _patched_image_loading(images):
        rerank_mdl = _FakeRerankModel([10.0, 8.0, 5.0, 3.0])
        result = await dealer._rerank_vision_candidates(
            "any question", candidates, rerank_mdl, min_relative_score=0.6
        )

    surviving_ids = [c["id"] for c in result]
    assert surviving_ids == ["img-0", "img-1"], (
        f"expected only candidates ≥ 0.6 * top_score (=6) to survive; got {surviving_ids}"
    )
    assert all(c.get("vision_rerank_score", 0.0) >= 6.0 for c in result)


@pytest.mark.asyncio
async def test_gate_disabled_at_zero_keeps_all():
    """min_relative=0 disables the gate; ordering by score is preserved."""
    dealer = Dealer.__new__(Dealer)
    candidates = [_candidate(f"img-{i}") for i in range(3)]
    images = [BytesIO() for _ in candidates]

    with _patched_image_loading(images):
        rerank_mdl = _FakeRerankModel([10.0, 1.0, 0.5])
        result = await dealer._rerank_vision_candidates(
            "any question", candidates, rerank_mdl, min_relative_score=0.0
        )

    assert [c["id"] for c in result] == ["img-0", "img-1", "img-2"]


@pytest.mark.asyncio
async def test_gate_keeps_skipped_image_candidates_at_tail():
    """Candidates with no loadable image bypass scoring and still appear,
    appended after the gated set so retrieval recall isn't lost on
    storage hiccups."""
    dealer = Dealer.__new__(Dealer)
    candidates = [_candidate(f"img-{i}") for i in range(3)]
    # First two load; third returns None → skipped, appended at tail
    loader_returns = [BytesIO(), BytesIO(), None]

    with _patched_image_loading(loader_returns):
        rerank_mdl = _FakeRerankModel([10.0, 4.0])  # 4.0 < 0.6 * 10 = 6
        result = await dealer._rerank_vision_candidates(
            "any question", candidates, rerank_mdl, min_relative_score=0.6
        )

    surviving_ids = [c["id"] for c in result]
    assert surviving_ids == ["img-0", "img-2"], (
        f"expected gated top-1 + skipped tail; got {surviving_ids}"
    )


@pytest.mark.asyncio
async def test_no_rerank_model_is_passthrough():
    dealer = Dealer.__new__(Dealer)
    candidates = [_candidate(f"img-{i}") for i in range(2)]
    result = await dealer._rerank_vision_candidates(
        "q", candidates, vision_rerank_mdl=None, min_relative_score=0.6
    )
    assert result is candidates


def test_helper_clamps_and_defaults():
    """The llm_setting helper coerces, clamps, and defaults safely."""
    assert vision_rerank_min_relative({}) == VISION_RERANK_MIN_RELATIVE_DEFAULT
    assert vision_rerank_min_relative({"vision_rerank_min_relative": "0.7"}) == 0.7
    assert vision_rerank_min_relative({"vision_rerank_min_relative": 1.5}) == 1.0
    assert vision_rerank_min_relative({"vision_rerank_min_relative": -0.2}) == 0.0
    assert vision_rerank_min_relative({"vision_rerank_min_relative": "oops"}) == \
        VISION_RERANK_MIN_RELATIVE_DEFAULT


def test_ranked_chunk_keeps_canonical_and_display_artifact_identity_separate():
    dealer = Dealer.__new__(Dealer)
    chunk = {
        "content_ltks": "figure tokens",
        "content_with_weight": "figure text",
        "kb_id": "kb-1",
        "img_id": "canonical-image",
        "position_int": [[1, 2, 3, 4, 5]],
        "display_img_id": "display-image",
        "display_position_int": [[1, 6, 7, 8, 9]],
        "artifact_label": "Figure 7",
        "artifact_relation": "neighbor-caption",
        "artifact_relation_ver": 1,
    }

    ranked = dealer._build_ranked_chunk("chunk-1", chunk, 0.9, 0.8, 0.7, None)

    assert ranked["image_id"] == "canonical-image"
    assert ranked["positions"] == [[1, 2, 3, 4, 5]]
    assert ranked["display_image_id"] == "display-image"
    assert ranked["display_positions"] == [[1, 6, 7, 8, 9]]
    assert ranked["artifact_label"] == "Figure 7"


def test_vision_merge_propagates_paired_canonical_and_display_positions():
    dealer = Dealer.__new__(Dealer)
    ranked = {
        "image_id": "canonical-image",
        "positions": [[1, 2, 3, 4, 5]],
        "artifact_relation_ver": 1,
    }
    vision_candidate = {
        "payload": {
            "doc_id": "doc-1",
            "img_id": "vision-canonical-image",
            "position_int": [[1, 10, 30, 40, 50]],
            "display_img_id": "vision-display-image",
            "display_position_int": [[1, 6, 7, 8, 9]],
            "artifact_label": "Figure 7",
            "artifact_relation": "neighbor-caption",
            "artifact_relation_ver": 2,
        }
    }

    merged = dealer._merge_vision_payload_into_ranked_chunk(ranked, vision_candidate, {})

    assert merged["image_id"] == "vision-canonical-image"
    assert merged["positions"] == [[1, 10, 30, 40, 50]]
    assert merged["display_image_id"] == "vision-display-image"
    assert merged["display_positions"] == [[1, 6, 7, 8, 9]]
    assert merged["artifact_relation_ver"] == 2


@pytest.mark.parametrize("source", ["vision", "page_sparse"])
@pytest.mark.parametrize("has_source", [True, False])
def test_vision_hydration_keeps_crop_ocr_geometry_and_provenance_together(source, has_source):
    dealer = Dealer.__new__(Dealer)
    payload = {
        "img_id": "caption-crop", "content_with_weight": "Caption only",
        "content_ltks": "caption only", "doc_type_kwd": "caption",
        "position_int": [[54, 10, 325, 20, 75]], "page_num_int": [54],
        VISION_SCOPE_FIELD: "region", "source_chunk_ids_kwd": ["source-text"],
        "vision_region_chunk_id_kwd": "source-text::caption::54",
    }
    text = {"content_with_weight": "Several unrelated paragraphs", "content_ltks": "paragraphs",
            "kb_id": "kb", "img_id": "other-crop", "display_img_id": "other-companion",
            "artifact_label": "Unrelated title", "position_int": [[53, 0, 100, 0, 900]]}
    candidate = {"id": "vision-point", "source": source, "payload": payload}
    ranked = dealer._hydrate_non_text_candidate(candidate, {"source-text": text} if has_source else {})
    assert ranked["content_with_weight"] == "Caption only"
    assert ranked["positions"] == payload["position_int"]
    assert ranked["image_id"] == "caption-crop"
    assert ranked["doc_type_kwd"] == "caption"
    assert ranked["display_image_id"] == ""
    assert ranked["artifact_label"] == ""
    assert ranked["source_chunk_ids_kwd"] == ["source-text"]
    assert ranked["vision_region_chunk_id_kwd"] == "source-text::caption::54"
    assert ranked["source_branch"] == source
    assert ranked["vision_scope"] == "region"
    assert ranked["chunk_id"] == ("source-text" if has_source else "vision-point")


def test_vision_merge_does_not_borrow_missing_ocr_from_different_image():
    dealer = Dealer.__new__(Dealer)
    ranked = {"image_id": "source-image", "content_with_weight": "Unrelated paragraphs",
              "positions": [[1, 0, 100, 0, 100]], "display_image_id": "source-companion"}
    merged = dealer._merge_vision_payload_into_ranked_chunk(ranked, {"payload": {"img_id": "new-crop"}}, {})
    assert merged["content_with_weight"] == ""
    assert merged["positions"] == []
    assert merged["display_image_id"] == ""


def test_vision_hydration_does_not_borrow_a_source_image_when_selected_payload_has_none():
    dealer = Dealer.__new__(Dealer)
    source = {"image_id": "unrelated-image", "content_with_weight": "source text"}
    merged = dealer._apply_vision_payload(source, {VISION_SCOPE_FIELD: "region", "content_with_weight": "selected OCR"})
    assert merged["image_id"] == ""
    assert merged["content_with_weight"] == "selected OCR"
    assert merged["vision_scope"] == "region"


def test_same_image_missing_ocr_does_not_fall_back_to_source_paragraphs():
    dealer = Dealer.__new__(Dealer)
    merged = dealer._apply_vision_payload(
        {"image_id": "crop", "content_with_weight": "source paragraphs"}, {"img_id": "crop"}
    )
    assert merged["content_with_weight"] == ""


def test_native_text_candidate_keeps_its_text_and_has_no_invented_vision_provenance():
    dealer = Dealer.__new__(Dealer)
    ranked = dealer._build_ranked_chunk("native", {"content_with_weight": "native prose", "content_ltks": "native prose", "kb_id": "kb"}, 1, 1, 1, None)
    assert ranked["content_with_weight"] == "native prose"
    assert ranked["modality"] == "text"
    assert ranked["source_branch"] == "text"
    assert ranked["vision_scope"] == ""
    assert ranked["image_id"] == ""
