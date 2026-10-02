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
"""Structural metadata (the persisted PDF bookmark outline) is document STRUCTURE, not a document attribute:
it must never be rendered into an answer prompt block or a citation card. Measured 2026-09-26: Yang's
1,259-entry outline made one evidence block 37,614 tokens."""

OUTLINE = [{"title": f"Section {i}", "depth": i % 3} for i in range(500)]


def test_document_attributes_drops_only_structural_keys():
    from common.metadata_utils import STRUCTURAL_METADATA_KEYS, document_attributes

    assert "outline" in STRUCTURAL_METADATA_KEYS
    assert document_attributes({"outline": OUTLINE, "domain": "tcm", "author": "Yang"}) == {"domain": "tcm", "author": "Yang"}
    assert document_attributes(None) == {} and document_attributes("x") == {}


def test_kb_prompt_renders_attributes_but_not_the_outline(monkeypatch):
    import rag.prompts.generator as gen
    from api.db.services import doc_metadata_service, document_service

    monkeypatch.setattr(document_service.DocumentService, "get_by_ids",
                        classmethod(lambda cls, ids: [type("D", (), {"id": "d1"})()]))
    monkeypatch.setattr(doc_metadata_service.DocMetadataService, "get_document_metadata",
                        classmethod(lambda cls, i: {"outline": OUTLINE, "domain": "tcm"}))
    chunk = {"chunk_id": "c1", "doc_id": "d1", "content_with_weight": "Place the dry herbs in a pot.",
             "document_metadata": {"outline": OUTLINE, "author": "Yang"}}
    block = gen.kb_prompt({"chunks": [chunk]}, 1_000_000, budget_is_exact=True)[0]
    assert "domain: tcm" in block and "author: Yang" in block
    assert "outline" not in block and "Section 1" not in block
    assert len(block) < 400  # the block is the chunk plus a few attributes, not the book's outline


def test_citation_metadata_never_carries_the_outline(monkeypatch):
    from api.db.services import doc_metadata_service
    from api.utils.reference_metadata_utils import enrich_chunks_with_document_metadata

    monkeypatch.setattr(doc_metadata_service.DocMetadataService, "get_metadata_for_documents",
                        classmethod(lambda cls, ids, kb: {"d1": {"outline": OUTLINE, "domain": "tcm"}, "d2": {"outline": OUTLINE}}))
    chunks = [{"doc_id": "d1", "kb_id": "kb"}, {"doc_id": "d2", "kb_id": "kb"}]
    enrich_chunks_with_document_metadata(chunks)
    assert chunks[0]["document_metadata"] == {"domain": "tcm"}
    assert "document_metadata" not in chunks[1]  # nothing but structure → no metadata card
