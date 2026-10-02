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

from __future__ import annotations

import pytest

from api.db.services.reference_payload import (
    citation_text_for_chunk,
    sanitize_chunk_for_persistence,
    sanitize_prompt_image_specs_for_persistence,
    sanitize_reference_for_persistence,
    sanitize_turn_state_for_persistence,
)


@pytest.mark.p2
def test_sanitize_chunk_for_persistence_removes_runtime_only_fields():
    chunk = {
        "chunk_id": "ck1",
        "content_with_weight": "Meridian caption",
        "vector": [0.1, 0.2],
        "content_ltks": "meridian caption",
        "content_sm_ltks": "meridian caption",
    }

    sanitized = sanitize_chunk_for_persistence(chunk)

    assert sanitized == {
        "chunk_id": "ck1",
        "content_with_weight": "Meridian caption",
    }
    assert "vector" in chunk
    assert "content_ltks" in chunk


@pytest.mark.p2
def test_sanitize_turn_state_for_persistence_only_scrubs_selected_chunks():
    turn_state = {
        "mode": "reuse",
        "selected_chunks": [
            {
                "chunk_id": "ck1",
                "content": "caption",
                "vector": [1.0],
                "content_ltks": "caption",
            }
        ],
        "selected_doc_ids": ["d1"],
    }

    sanitized = sanitize_turn_state_for_persistence(turn_state)

    assert sanitized["mode"] == "reuse"
    assert sanitized["selected_doc_ids"] == ["d1"]
    assert sanitized["selected_chunks"] == [{"chunk_id": "ck1", "content": "caption"}]


@pytest.mark.p2
def test_sanitize_prompt_image_specs_for_persistence_keeps_stable_visual_identity_only():
    specs = [
        {
            "kind": "page",
            "image_id": "img-page",
            "page_num": "6",
            "data_uri": "data:image/png;base64,not-for-persistence",
        },
        {
            "kind": "page-crop",
            "image_id": "img-page",
            "page_num": 6,
            "bbox": ("10", "20", "110", "220"),
            "vector": [1.0],
        },
        {"kind": "page-crop", "image_id": "img-bad", "bbox": [10, 20, 5, 25]},
        {"kind": "unknown", "image_id": "img-unknown", "page_num": 1},
        {"kind": "stored", "image_id": "", "page_num": 1},
    ]

    sanitized = sanitize_prompt_image_specs_for_persistence(specs)

    assert sanitized == [
        {"kind": "page", "image_id": "img-page", "page_num": 6},
        {"kind": "page-crop", "image_id": "img-page", "page_num": 6, "bbox": [10, 20, 110, 220]},
    ]


@pytest.mark.p2
def test_sanitize_reference_for_persistence_scrubs_reference_chunks_and_turn_state():
    reference = {
        "chunks": [
            {
                "chunk_id": "ck1",
                "content_with_weight": "caption",
                "vector": [1.0],
            }
        ],
        "doc_aggs": [{"doc_id": "d1"}],
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck1",
                    "content_with_weight": "caption",
                    "content_ltks": "caption",
                }
            ],
            "selected_doc_ids": ["d1"],
            "prompt_image_specs": [
                {
                    "kind": "page-crop",
                    "image_id": "img-page",
                    "page_num": "6",
                    "bbox": [10, 20, 110, 220],
                    "data_uri": "data:image/png;base64,not-for-persistence",
                }
            ],
        },
        "multimodal_prompt_image_specs": [
            {
                "kind": "page",
                "image_id": "img-page",
                "page_num": 6,
                "content_ltks": "runtime-only",
            }
        ],
        "intent": {"mode": "reuse"},
    }

    sanitized = sanitize_reference_for_persistence(reference)

    assert sanitized["chunks"] == [{"chunk_id": "ck1", "content_with_weight": "caption"}]
    assert sanitized["turn_state"]["selected_chunks"] == [{"chunk_id": "ck1", "content_with_weight": "caption"}]
    assert sanitized["turn_state"]["prompt_image_specs"] == [
        {"kind": "page-crop", "image_id": "img-page", "page_num": 6, "bbox": [10, 20, 110, 220]}
    ]
    assert sanitized["multimodal_prompt_image_specs"] == [{"kind": "page", "image_id": "img-page", "page_num": 6}]
    assert sanitized["doc_aggs"] == [{"doc_id": "d1"}]
    assert sanitized["intent"] == {"mode": "reuse"}


@pytest.mark.p2
def test_citation_text_for_chunk_prefers_human_readable_runtime_text():
    assert citation_text_for_chunk({"content_with_weight": "Weighted"}) == "Weighted"
    assert citation_text_for_chunk({"content": "Content", "content_ltks": "tokens"}) == "Content"
    assert citation_text_for_chunk({"vision_expansion": "Visual", "content_ltks": "tokens"}) == "Visual"
    assert citation_text_for_chunk({"content_ltks": "tokens only"}) == "tokens only"
