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
import warnings
from types import SimpleNamespace

import pytest

warnings.filterwarnings(
    "ignore",
    message="pkg_resources is deprecated as an API.*",
    category=UserWarning,
)
warnings.filterwarnings(
    "ignore",
    message="\\[Errno 13\\] Permission denied\\.  joblib will operate in serial mode",
    category=UserWarning,
)

from api.db.services import document_service


class _FakeOrderField:
    def desc(self):
        return self

    def asc(self):
        return self


class _FakeField:
    def __eq__(self, other):
        return self

    def in_(self, other):
        return self

    def not_in(self, other):
        return self


class _FakeQuery:
    def __init__(self, docs):
        self._all = list(docs)
        self._current = list(docs)

    def join(self, *args, **kwargs):
        return self

    def where(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def count(self):
        return len(self._all)

    def paginate(self, page, page_size):
        if page and page_size:
            start = (page - 1) * page_size
            end = start + page_size
            self._current = self._all[start:end]
        return self

    def dicts(self):
        return list(self._current)


@pytest.fixture
def metadata_calls(monkeypatch):
    sample_docs = [
        {"id": "doc-1"},
        {"id": "doc-2"},
        {"id": "doc-3"},
    ]

    model = SimpleNamespace(
        select=lambda *args, **kwargs: _FakeQuery(sample_docs),
        id=_FakeField(),
        kb_id=_FakeField(),
        name=_FakeField(),
        suffix=_FakeField(),
        run=_FakeField(),
        type=_FakeField(),
        created_by=_FakeField(),
        pipeline_id=_FakeField(),
        getter_by=lambda *_args, **_kwargs: _FakeOrderField(),
    )

    monkeypatch.setattr(document_service.DB, "connect", lambda *args, **kwargs: None)
    monkeypatch.setattr(document_service.DB, "close", lambda *args, **kwargs: None)
    monkeypatch.setattr(document_service.DocumentService, "model", model)
    monkeypatch.setattr(
        document_service.DocumentService,
        "get_cls_model_fields",
        classmethod(lambda cls: []),
    )

    calls = []

    def _fake_get_metadata_for_documents(cls, doc_ids, kb_id):
        calls.append((doc_ids, kb_id))
        return {doc_id: {"source_url": f"url-{doc_id}"} for doc_id in (doc_ids or [])}

    monkeypatch.setattr(
        document_service.DocMetadataService,
        "get_metadata_for_documents",
        classmethod(_fake_get_metadata_for_documents),
    )

    return calls


@pytest.mark.p2
def test_get_list_fetches_metadata_for_page_document_ids(metadata_calls):
    docs, count = document_service.DocumentService.get_list(
        "kb-1",
        1,
        2,
        "create_time",
        True,
        "",
        None,
        None,
    )

    assert count == 3
    assert [doc["id"] for doc in docs] == ["doc-1", "doc-2"]
    assert docs[0]["meta_fields"]["source_url"] == "url-doc-1"
    assert metadata_calls == [(["doc-1", "doc-2"], "kb-1")]


@pytest.mark.p2
def test_get_by_kb_id_fetches_metadata_for_page_document_ids(metadata_calls):
    docs, count = document_service.DocumentService.get_by_kb_id(
        "kb-1",
        2,
        1,
        "create_time",
        True,
        "",
        [],
        [],
        [],
        return_empty_metadata=False,
    )

    assert count == 3
    assert [doc["id"] for doc in docs] == ["doc-2"]
    assert docs[0]["meta_fields"]["source_url"] == "url-doc-2"
    assert metadata_calls == [(["doc-2"], "kb-1")]


@pytest.mark.p2
def test_get_by_kb_id_return_empty_metadata_keeps_dataset_wide_lookup(metadata_calls, monkeypatch):
    def _fake_get_metadata_for_documents(cls, doc_ids, kb_id):
        metadata_calls.append((doc_ids, kb_id))
        return {"doc-1": {"source_url": "url-doc-1"}} if doc_ids is None else {}

    monkeypatch.setattr(
        document_service.DocMetadataService,
        "get_metadata_for_documents",
        classmethod(_fake_get_metadata_for_documents),
    )

    docs, count = document_service.DocumentService.get_by_kb_id(
        "kb-1",
        1,
        2,
        "create_time",
        True,
        "",
        [],
        [],
        [],
        return_empty_metadata=True,
    )

    assert count == 3
    assert docs[0]["meta_fields"] == {}
    assert metadata_calls == [(None, "kb-1")]


@pytest.mark.p2
def test_delete_vision_points_by_doc_id_cleans_per_kb_and_legacy(monkeypatch):
    calls = []

    class _DocStoreConn:
        def index_exist(self, index_name, _dataset_id=None):
            return index_name in {"ragflow_tenant-1_kb-1_vision", "ragflow_tenant-1_vision"}

        def delete(self, condition, index_name, dataset_id):
            calls.append((condition, index_name, dataset_id))
            if index_name == "ragflow_tenant-1_vision" and dataset_id == "kb-1":
                return 0
            return 1

    monkeypatch.setattr(document_service.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(document_service.settings, "docStoreConn", _DocStoreConn(), raising=False)

    deleted = document_service.DocumentService.delete_vision_points_by_doc_id("doc-1", "tenant-1", "kb-1", generation=0)

    assert deleted == 2
    assert calls == [
        ({"doc_id": "doc-1"}, "ragflow_tenant-1_kb-1_vision", "kb-1"),
        ({"doc_id": "doc-1"}, "ragflow_tenant-1_vision", "kb-1"),
        ({"doc_id": "doc-1"}, "ragflow_tenant-1_vision", None),
    ]


@pytest.mark.p2
def test_delete_vision_points_by_doc_id_can_raise_on_cleanup_failure(monkeypatch):
    class _DocStoreConn:
        def index_exist(self, index_name, _dataset_id=None):
            return index_name in {"ragflow_tenant-1_kb-1_vision", "ragflow_tenant-1_vision"}

        def delete(self, condition, index_name, dataset_id):
            if index_name == "ragflow_tenant-1_vision" and dataset_id is None:
                raise RuntimeError("boom")
            if index_name == "ragflow_tenant-1_vision" and dataset_id == "kb-1":
                return 0
            return 1

    monkeypatch.setattr(document_service.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(document_service.settings, "docStoreConn", _DocStoreConn(), raising=False)

    with pytest.raises(RuntimeError, match="Vision delete by doc_id failed"):
        document_service.DocumentService.delete_vision_points_by_doc_id(
            "doc-1",
            "tenant-1",
            "kb-1",
            raise_on_error=True,
            generation=0,
        )


@pytest.mark.p2
def test_update_vision_doc_availability_updates_per_kb_and_legacy(monkeypatch):
    calls = []

    class _DocStoreConn:
        def index_exist(self, index_name, _dataset_id=None):
            return index_name in {"ragflow_tenant-1_kb-1_vision", "ragflow_tenant-1_vision"}

        def update(self, condition, values, index_name, dataset_id):
            calls.append((condition, values, index_name, dataset_id))
            if index_name == "ragflow_tenant-1_vision" and dataset_id == "kb-1":
                return False
            return True

    monkeypatch.setattr(document_service.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(document_service.settings, "docStoreConn", _DocStoreConn(), raising=False)

    updated = document_service.DocumentService.update_vision_doc_availability(
        "doc-1", "tenant-1", "kb-1", 0, generation=0
    )

    assert updated is True
    assert calls == [
        ({"doc_id": "doc-1"}, {"available_int": 0}, "ragflow_tenant-1_kb-1_vision", "kb-1"),
        ({"doc_id": "doc-1"}, {"available_int": 0}, "ragflow_tenant-1_vision", "kb-1"),
        ({"doc_id": "doc-1"}, {"available_int": 0}, "ragflow_tenant-1_vision", None),
    ]


@pytest.mark.p2
def test_update_vision_doc_availability_returns_false_on_exception(monkeypatch):
    calls = []

    class _DocStoreConn:
        def index_exist(self, index_name, _dataset_id=None):
            return index_name in {"ragflow_tenant-1_kb-1_vision", "ragflow_tenant-1_vision"}

        def update(self, condition, values, index_name, dataset_id):
            calls.append((condition, values, index_name, dataset_id))
            if index_name == "ragflow_tenant-1_vision" and dataset_id is None:
                raise RuntimeError("boom")
            if index_name == "ragflow_tenant-1_vision" and dataset_id == "kb-1":
                return False
            return True

    monkeypatch.setattr(document_service.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(document_service.settings, "docStoreConn", _DocStoreConn(), raising=False)

    updated = document_service.DocumentService.update_vision_doc_availability(
        "doc-1", "tenant-1", "kb-1", 0, generation=0
    )

    assert updated is False
    assert calls == [
        ({"doc_id": "doc-1"}, {"available_int": 0}, "ragflow_tenant-1_kb-1_vision", "kb-1"),
        ({"doc_id": "doc-1"}, {"available_int": 0}, "ragflow_tenant-1_vision", "kb-1"),
        ({"doc_id": "doc-1"}, {"available_int": 0}, "ragflow_tenant-1_vision", None),
    ]


@pytest.mark.p2
def test_delete_vision_regions_by_chunk_ids_uses_source_chunk_ids_field(monkeypatch):
    calls = []

    class _DocStoreConn:
        def index_exist_strict(self, index_name, _dataset_id=None):  # invariant 318 (C3-F5, F22)
            return index_name in {"ragflow_tenant-1_kb-1_vision", "ragflow_tenant-1_vision"}

        def delete(self, condition, index_name, dataset_id):
            calls.append((condition, index_name, dataset_id))
            if index_name == "ragflow_tenant-1_vision" and dataset_id == "kb-1":
                return 0
            return 1

    monkeypatch.setattr(document_service.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(document_service.settings, "docStoreConn", _DocStoreConn(), raising=False)

    deleted = document_service.DocumentService.delete_vision_regions_by_chunk_ids(
        "tenant-1", "kb-1", ["chunk-1", "chunk-2", "chunk-1"], generation=0
    )

    assert deleted is True
    assert calls == [
        ({document_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-1", "chunk-2"]}, "ragflow_tenant-1_kb-1_vision", "kb-1"),
        ({document_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-1", "chunk-2"]}, "ragflow_tenant-1_vision", "kb-1"),
        ({document_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-1", "chunk-2"]}, "ragflow_tenant-1_vision", None),
    ]


@pytest.mark.p2
def test_update_vision_regions_availability_uses_source_chunk_ids_and_surfaces_failures(monkeypatch):
    calls = []

    class _DocStoreConn:
        def index_exist(self, index_name, _dataset_id=None):
            return index_name in {"ragflow_tenant-1_kb-1_vision", "ragflow_tenant-1_vision"}

        def update(self, condition, values, index_name, dataset_id):
            calls.append((condition, values, index_name, dataset_id))
            if index_name == "ragflow_tenant-1_vision" and dataset_id is None:
                raise RuntimeError("boom")
            if index_name == "ragflow_tenant-1_vision" and dataset_id == "kb-1":
                return False
            return True

    monkeypatch.setattr(document_service.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(document_service.settings, "docStoreConn", _DocStoreConn(), raising=False)

    updated = document_service.DocumentService.update_vision_regions_availability(
        "tenant-1", "kb-1", ["chunk-7", "chunk-8"], 0, generation=0
    )

    assert updated is False
    assert calls == [
        ({document_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-7", "chunk-8"]}, {"available_int": 0}, "ragflow_tenant-1_kb-1_vision", "kb-1"),
        ({document_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-7", "chunk-8"]}, {"available_int": 0}, "ragflow_tenant-1_vision", "kb-1"),
        ({document_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-7", "chunk-8"]}, {"available_int": 0}, "ragflow_tenant-1_vision", None),
    ]


def _vision_resync_fixture(monkeypatch, *, update_result=True, generation_reads=None):
    """A per-KB vision collection holding the three kinds of point chunk-7 feeds:
    its region, the page it shares with chunk-6, and a structural child crop.

    ``generation_reads``: the dataset's ``vision_generation`` per strict read, in order (RC-267); 0 once used up."""
    from rag.utils import vision_rag, vision_sparse

    updates, sparse_inputs = [], []
    points = {
        "region-7": {"id": "region-7", vision_rag.VISION_SCOPE_FIELD: "region",
                     vision_rag.VISION_REGION_CHUNK_ID_FIELD: "chunk-7",
                     vision_rag.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-7"]},
        "page-3": {"id": "page-3", vision_rag.VISION_SCOPE_FIELD: "page",
                   vision_rag.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-6", "chunk-7"]},
        "child-7": {"id": "child-7", vision_rag.VISION_SCOPE_FIELD: "region",
                    vision_rag.VISION_REGION_CHUNK_ID_FIELD: "chunk-7::b1::3",
                    vision_rag.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-7"]},
    }
    text_chunks = {
        "chunk-6": {"id": "chunk-6", "content_with_weight": "Page three opens here."},
        "chunk-7": {"id": "chunk-7", "content_with_weight": "Edited caption.", "content_ltks": "edit caption",
                    "important_kwd": ["figure"]},
    }

    class _DocStoreConn:
        def index_exist(self, index_name, _dataset_id=None):
            return index_name == "ragflow_tenant-1_kb-1_vision"

        def search(self, fields, _highlight, condition, _match, _order, offset, _limit, index_name, kb_ids):
            assert condition == {vision_rag.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-7"]}
            return list(points.values()) if offset == 0 else []

        def get_fields(self, res, fields):
            return {p["id"]: {k: p[k] for k in fields if k in p} for p in res}

        def get(self, chunk_id, index_name, kb_ids):
            assert index_name == "ragflow_tenant-1"
            return text_chunks.get(chunk_id)

        def update(self, condition, values, index_name, dataset_id):
            updates.append((condition["id"], values, index_name, dataset_id))
            return update_result

    class _SparseModel:
        def encode(self, texts):
            sparse_inputs.extend(texts)
            return [{"indices": [len(t)], "values": [1.0]} for t in texts], 0

    monkeypatch.setattr(document_service.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(document_service.settings, "docStoreConn", _DocStoreConn(), raising=False)
    monkeypatch.setattr(vision_sparse, "get_vision_sparse_model",
                        lambda mode, _model_id=None: _SparseModel() if mode == "bm25" else None)
    reads = list(generation_reads or [])

    def _next_generation():
        return reads.pop(0) if reads else 0

    # The dataset's vision settings win over the document's snapshot, as at ingestion; RC-267 (sol r1 F-G): they come
    # with the generation from one strict read (None = the row is gone).
    def _state(cls, _kb_id):
        generation = _next_generation()
        return None if generation is None else ({"vision_sparse_mode": "bm25"}, generation)

    monkeypatch.setattr(document_service.KnowledgebaseService, "get_vision_state", classmethod(_state))
    monkeypatch.setattr(document_service.KnowledgebaseService, "get_vision_generation",
                        classmethod(lambda cls, _kb_id: _next_generation()))
    doc = SimpleNamespace(kb_id="kb-1", name="Book.pdf", parser_config={"vision_sparse_mode": "off"})
    return doc, updates, sparse_inputs


@pytest.mark.p2
def test_editing_a_chunk_resyncs_its_vision_region_and_page_points(monkeypatch):
    doc, updates, sparse_inputs = _vision_resync_fixture(monkeypatch)

    assert document_service.DocumentService.sync_vision_points_to_chunk("tenant-1", doc, "chunk-7") is True

    by_point = {point_id: values for point_id, values, _index, _kb in updates}
    assert set(by_point) == {"region-7", "page-3"}, "a structural child keeps its own block OCR text"
    region, page = by_point["region-7"], by_point["page-3"]
    assert region["content_with_weight"] == "Edited caption."
    assert region["content_ltks"] == "edit caption"
    assert region["important_kwd"] == ["figure"]
    assert page["content_with_weight"] == "Page three opens here.\nEdited caption."
    assert sparse_inputs == ["Book.pdf\nEdited caption.", "Book.pdf\nPage three opens here.\nEdited caption."]
    assert region["q_sparse_vec"] and page["q_sparse_vec"], "the vision sparse vector is re-encoded"


@pytest.mark.p2
def test_vision_resync_reports_a_failed_point_update(monkeypatch):
    doc, _updates, _inputs = _vision_resync_fixture(monkeypatch, update_result=False)
    assert document_service.DocumentService.sync_vision_points_to_chunk("tenant-1", doc, "chunk-7") is False


@pytest.mark.p2
def test_vision_resync_reports_an_unavailable_sparse_model_instead_of_raising(monkeypatch):
    from rag.utils import vision_sparse

    doc, updates, _inputs = _vision_resync_fixture(monkeypatch)

    def _missing_model(*_args, **_kwargs):
        raise ValueError("vision_sparse_model_id is required")

    monkeypatch.setattr(vision_sparse, "get_vision_sparse_model", _missing_model)
    assert document_service.DocumentService.sync_vision_points_to_chunk("tenant-1", doc, "chunk-7") is False
    assert updates == []


@pytest.mark.p2
def test_vision_resync_reads_legacy_points_with_and_without_kb_id(monkeypatch):
    from rag.utils import vision_rag

    doc, updates, _inputs = _vision_resync_fixture(monkeypatch)
    region = {"id": "legacy-region", vision_rag.VISION_SCOPE_FIELD: "region",
              vision_rag.VISION_REGION_CHUNK_ID_FIELD: "chunk-7", vision_rag.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-7"]}
    page = {"id": "legacy-page", vision_rag.VISION_SCOPE_FIELD: "page",
            vision_rag.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-7"]}
    conn = document_service.settings.docStoreConn
    monkeypatch.setattr(type(conn), "index_exist", lambda self, name, _kb=None: name == "ragflow_tenant-1_vision")
    # The kb-tagged pass finds the region; only the kb-less pass finds the older page point.
    monkeypatch.setattr(type(conn), "search",
                        lambda self, fields, _h, _c, _m, _o, offset, _l, _index, kb_ids: [] if offset else ([region] if kb_ids else [page]))

    assert document_service.DocumentService.sync_vision_points_to_chunk("tenant-1", doc, "chunk-7") is True
    assert {point_id for point_id, *_rest in updates} == {"legacy-region", "legacy-page"}
    # RC-267 V10: the legacy collection gets the text, never a sparse vector of the current generation's vocabulary.
    assert all("q_sparse_vec" not in values for _pid, values, *_rest in updates)


@pytest.mark.p2
def test_rc267_resync_writes_the_generation_it_read(monkeypatch):
    doc, updates, _inputs = _vision_resync_fixture(monkeypatch, generation_reads=[2, 2, 2])
    conn = document_service.settings.docStoreConn
    monkeypatch.setattr(type(conn), "index_exist", lambda self, name, _kb=None: name == "ragflow_tenant-1_kb-1_g2_vision")
    assert document_service.DocumentService.sync_vision_points_to_chunk("tenant-1", doc, "chunk-7") is True
    assert {index for _pid, _values, index, _kb in updates} == {"ragflow_tenant-1_kb-1_g2_vision"}
    assert all("q_sparse_vec" in values for _pid, values, *_rest in updates)


@pytest.mark.p2
def test_rc267_resync_refuses_when_the_generation_changed_before_a_write(monkeypatch):
    # First read 0 (names the collection), then the re-read before the first write sees a bump to 1.
    doc, updates, _inputs = _vision_resync_fixture(monkeypatch, generation_reads=[0, 1])
    assert document_service.DocumentService.sync_vision_points_to_chunk("tenant-1", doc, "chunk-7") is False
    assert updates == []


@pytest.mark.p2
def test_rc267_resync_with_the_dataset_row_gone_touches_legacy_only(monkeypatch):
    doc, updates, _inputs = _vision_resync_fixture(monkeypatch, generation_reads=[None])
    conn = document_service.settings.docStoreConn
    seen = []
    monkeypatch.setattr(type(conn), "index_exist", lambda self, name, _kb=None: seen.append(name) or False)
    document_service.DocumentService.sync_vision_points_to_chunk("tenant-1", doc, "chunk-7")
    assert seen == ["ragflow_tenant-1_vision"]


@pytest.mark.p2
def test_rc267_resync_lets_a_generation_read_error_propagate(monkeypatch):
    doc, _updates, _inputs = _vision_resync_fixture(monkeypatch)

    def _down(cls, _kb_id):
        raise RuntimeError("mysql down")

    # sol r1 F-G: the settings + generation read is strict; no fallback to the document snapshot's sparse model.
    monkeypatch.setattr(document_service.KnowledgebaseService, "get_vision_state", classmethod(_down))
    monkeypatch.setattr(document_service.KnowledgebaseService, "get_by_id",
                        classmethod(lambda cls, _kb_id: (_ for _ in ()).throw(AssertionError("swallowing read used"))))
    with pytest.raises(RuntimeError, match="mysql down"):
        document_service.DocumentService.sync_vision_points_to_chunk("tenant-1", doc, "chunk-7")
