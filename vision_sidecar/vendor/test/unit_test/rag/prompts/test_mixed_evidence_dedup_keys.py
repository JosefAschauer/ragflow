"""Pinning test (user hard acceptance, 2026-07-04): mixed same-doc evidence
must survive prompt dedup — a text chunk and a vision unit SHARING img_id
(the leg-B shape: unit built from the chunk's stored image) must produce
DISTINCT evidence keys so neither is dropped."""

import pytest

from rag.prompts.generator import _chunk_evidence_key


@pytest.mark.p1
def test_text_chunk_and_vision_unit_sharing_img_id_do_not_collide():
    text_chunk = {"doc_id": "d1", "id": "ck-text", "image_id": "shared-img", "page_num_int": [7]}
    vision_unit = {
        "doc_id": "d1",
        "id": "vision-unit",
        "image_id": "shared-img",
        "page_num_int": [7],
        "vision_hit": True,
        "vision_scope": "region",
        "source_branch": "vision",
    }
    key_text = _chunk_evidence_key(text_chunk)
    key_vision = _chunk_evidence_key(vision_unit)
    assert key_text != key_vision
    assert key_text[0] == "text" and key_vision[0] == "vision"
