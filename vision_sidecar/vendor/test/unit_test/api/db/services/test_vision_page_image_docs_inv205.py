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
"""Invariant 205 (RC-29, 2026-10-25): no derived page image for a document that has no page images.

Page-scope vision units exist only for PDF and VISUAL documents (`task_executor._render_vision_units`). An EPUB's
vision units are regions with their own image, so a derived `vision::<doc>::<page>` id names an object that was never
stored: a failed load that also takes a `max_images` slot. Cells follow
docs/develop/audits/prodbug_round4_20261025/plan_RC29.md."""

import asyncio
import contextlib
from types import SimpleNamespace

import peewee
import pytest

from api.db.services import vision_pipeline as vp

pytestmark = pytest.mark.p1


def _derived(doc_id, kb_id, page):
    return vp._derived_vision_page_image_id({"doc_id": doc_id, "kb_id": kb_id}, page)


def _region(doc_id, page, image_id, *, pages=None):
    chunk = {"doc_id": doc_id, "kb_id": "kb-1", "id": f"{doc_id}-region-{page}", "page_num": page,
             "image_id": image_id, "vision_scope": "region"}
    if pages:
        chunk["page_num_int"] = pages
    return chunk


def _self_payload(chunk, page):
    """The region's own id resolved as its source (no separate source link), as stored for a region unit."""
    return {chunk["id"]: {"img_id": chunk["image_id"], "page_num_int": page,
                          "position_int": [[page, page - 1, page - 1, page - 1, page - 1]],
                          "content_with_weight": "Figure caption."}}


def _specs(chunks, payloads, page_image_doc_ids, max_images=4):
    return vp._build_prompt_image_specs(chunks, max_images=max_images, prefer_source_chunk_crops=True,
                                        source_chunk_payloads=payloads, query_terms={"figure"},
                                        page_image_doc_ids=page_image_doc_ids)


def _image_ids(specs):
    return [s["image_id"] for s in specs]


# ---- the builder ----

def test_s1_region_of_a_doc_without_page_images_is_its_own_image_only():
    chunk = _region("epub-1", 360, "epub-crop-360")
    specs = _specs([chunk], _self_payload(chunk, 360), page_image_doc_ids=set())
    assert specs == [{"kind": "stored", "image_id": "epub-crop-360", "page_num": 360}]


def test_s2_a_multi_page_region_still_yields_one_image():
    chunk = _region("epub-1", 359, "epub-crop-359", pages=[359, 360, 361, 362])
    specs = _specs([chunk], _self_payload(chunk, 359), page_image_doc_ids=set())
    assert _image_ids(specs) == ["epub-crop-359"]
    assert not any(_derived("epub-1", "kb-1", p) in _image_ids(specs) for p in (359, 360, 361, 362))


def test_s3_an_image_artifact_text_chunk_is_its_own_image_only():
    """An EPUB text chunk carrying a figure (`doc_type_kwd` image, no `vision_scope`): `_chunk_visual_scope` reads it
    as a region, and only page units are non-region, which exist for PDF / VISUAL documents only. Before: a derived
    page spec (a miss) plus the stored image."""
    chunk = {"doc_id": "epub-1", "kb_id": "kb-1", "id": "epub-text-12", "page_num": 12, "image_id": "epub-img-12",
             "doc_type_kwd": "image"}
    specs = _specs([chunk], {}, page_image_doc_ids=set())
    assert specs == [{"kind": "stored", "image_id": "epub-img-12", "page_num": 12}]


def test_s7_a_multi_page_artifact_chunk_is_not_repeated_per_page():
    """Plan review #2: the chunk's own image is not a page image of its other pages."""
    chunk = {"doc_id": "epub-1", "kb_id": "kb-1", "id": "epub-text-12", "page_num": 12, "page_num_int": [12, 13],
             "image_id": "epub-img-12", "doc_type_kwd": "image"}
    specs = _specs([chunk], {}, page_image_doc_ids=set())
    assert specs == [{"kind": "stored", "image_id": "epub-img-12", "page_num": 12}]


def test_s4_a_pdf_region_still_gets_its_derived_page():
    chunk = _region("pdf-1", 288, "pdf-crop-288")
    specs = _specs([chunk], _self_payload(chunk, 288), page_image_doc_ids={"pdf-1"})
    assert specs == [{"kind": "page", "image_id": _derived("pdf-1", "kb-1", 288), "page_num": 288},
                     {"kind": "stored", "image_id": "pdf-crop-288", "page_num": 288}]


def test_s5_unknown_page_image_docs_keep_the_derived_page():
    chunk = _region("doc-x", 288, "crop-288")
    specs = _specs([chunk], _self_payload(chunk, 288), page_image_doc_ids=None)
    assert specs[0] == {"kind": "page", "image_id": _derived("doc-x", "kb-1", 288), "page_num": 288}


def test_s6_the_epub_region_takes_one_slot_not_a_derived_miss():
    epub, pdf = _region("epub-1", 360, "epub-crop-360"), _region("pdf-1", 288, "pdf-crop-288")
    payloads = {**_self_payload(epub, 360), **_self_payload(pdf, 288)}
    specs = _specs([epub, pdf], payloads, page_image_doc_ids={"pdf-1"}, max_images=2)
    assert _image_ids(specs) == ["epub-crop-360", "pdf-crop-288"]


# ---- the document lookup ----

class _Query:
    def __init__(self, rows):
        self.rows = rows
        self.calls = 0

    def select(self, *_fields):
        self.calls += 1
        return self

    def where(self, *_conds):
        return list(self.rows)


def test_h1_only_pdf_and_visual_documents_have_page_images(monkeypatch):
    query = _Query([SimpleNamespace(id="a", type="pdf"), SimpleNamespace(id="b", type="visual"),
                    SimpleNamespace(id="c", type="doc"), SimpleNamespace(id="d", type="other")])
    monkeypatch.setattr(vp.Document, "select", query.select)
    monkeypatch.setattr(vp.DB, "connection_context", contextlib.nullcontext)
    assert asyncio.run(vp._page_image_doc_ids(["a", "b", "c", "d"])) == {"a", "b"}
    assert asyncio.run(vp._page_image_doc_ids([])) == set()
    assert query.calls == 1


# ---- the production callers pass the set ----

def test_c1_unit_enumeration_passes_the_documents_with_page_images(monkeypatch):
    """The delivery caller (invariant 231, B2b-2b: every grounding route enumerates through `enumerate_unit_specs`;
    `async_chat` reads the set once per turn with `_page_image_doc_ids_for_chunks`) hands the set to the builder."""
    seen = {}

    def build(chunks, **kwargs):
        seen["page_image_doc_ids"] = kwargs.get("page_image_doc_ids")
        return []

    monkeypatch.setattr(vp, "_build_prompt_image_specs", build)
    chunks = [_region("epub-1", 360, "epub-crop-360"), _region("pdf-1", 288, "pdf-crop-288")]
    vp.enumerate_unit_specs(chunks, units=[], page_clause=True, payloads={}, page_image_doc_ids={"pdf-1"},
                            page_frames={}, query_terms=None, prefer_source_chunk_crops=True)
    assert seen == {"page_image_doc_ids": {"pdf-1"}}


@pytest.mark.parametrize("caller", ["_prompt_image_ids"])
def test_c1_callers_pass_the_documents_with_page_images(monkeypatch, caller):
    from api.db.services.knowledgebase_service import KnowledgebaseService

    # RC-267: the frame read names each dataset's current vision generation.
    monkeypatch.setattr(KnowledgebaseService, "get_vision_generations", classmethod(lambda cls, ids: {k: 0 for k in ids}))
    seen = {}

    async def fetch(*_a, **_kw):
        return {}

    async def page_docs(doc_ids):
        seen["doc_ids"] = sorted(doc_ids)
        return {"pdf-1"}

    def build(chunks, **kwargs):
        seen["page_image_doc_ids"] = kwargs.get("page_image_doc_ids")
        return []

    monkeypatch.setattr(vp, "_fetch_source_chunk_fields", fetch)
    monkeypatch.setattr(vp, "_page_image_doc_ids", page_docs)
    monkeypatch.setattr(vp, "_build_prompt_image_specs", build)
    chunks = [_region("epub-1", 360, "epub-crop-360"), _region("pdf-1", 288, "pdf-crop-288")]
    # Invariant 231 (P4): the preflight takes no image bound.
    bound = {} if caller == "_prompt_image_ids" else {"max_images": 2}
    asyncio.run(getattr(vp, caller)(chunks, **bound, tenant_ids=["t"], kb_ids=["kb-1"],
                                    prefer_source_chunk_crops=True))
    assert seen == {"doc_ids": ["epub-1", "pdf-1"], "page_image_doc_ids": {"pdf-1"}}


def test_c2_a_database_error_keeps_the_derived_fallback(monkeypatch, caplog):
    async def page_docs(_doc_ids):
        raise peewee.OperationalError("mysql down")

    monkeypatch.setattr(vp, "_page_image_doc_ids", page_docs)
    assert asyncio.run(vp._page_image_doc_ids_for_chunks([_region("epub-1", 360, "c")])) is None
    assert "page-image document lookup failed" in caplog.text


def test_c3_any_other_error_raises(monkeypatch):
    """Diff review r2 #1: a code bug must not quietly restore derive-for-every-document."""
    async def page_docs(_doc_ids):
        raise AttributeError("renamed field")

    monkeypatch.setattr(vp, "_page_image_doc_ids", page_docs)
    with pytest.raises(AttributeError):
        asyncio.run(vp._page_image_doc_ids_for_chunks([_region("epub-1", 360, "c")]))
