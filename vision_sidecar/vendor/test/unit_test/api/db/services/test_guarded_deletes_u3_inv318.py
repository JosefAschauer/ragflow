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
"""Invariant 318 (C3-F5 Phase A, unit U3): the API non-route delete sites probe with ``index_exist_strict``.

Per site: present → delete, absent → skip and success, probe raises → the site's failure state. Swallow edits get a
cell where the inner operation (not the probe) raises. Stores are stubs; MinIO's own swallows (B2) are unit U5.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from api.db.services import document_service
from api.db.services.document_service import DocumentService

TENANT, KB = "t1", "kb1"
TEXT = "ragflow_t1"
V_GEN, V_LEGACY = "ragflow_t1_kb1_g2_vision", "ragflow_t1_vision"


class StoreDown(Exception):
    pass


class _Store:
    """``exists`` maps a collection to True / False / an exception; ``rows`` maps it to image-id rows (one page);
    ``search_error`` maps it to a scan exception."""

    def __init__(self, exists, rows=None, search_error=None, delete_error=None):
        self.exists, self.rows = exists, rows or {}
        self.search_error, self.delete_error = search_error or {}, delete_error or {}
        self.calls = []

    def index_exist(self, *_a, **_k):
        raise AssertionError("invariant 318: a U3 site probes with index_exist_strict")

    def index_exist_strict(self, name, _kb=None):
        self.calls.append(("exist", name))
        outcome = self.exists.get(name, False)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def search(self, _fields, _hl, _cond, _match, _order, offset, _limit, name, _kbs):
        self.calls.append(("search", name, offset))
        if name in self.search_error:
            raise self.search_error[name]
        return self.rows.get(name, {}) if offset == 0 else {}

    def get_fields(self, res, _fields):
        return res

    def delete(self, condition, name, kb):
        self.calls.append(("delete", name, kb))
        if name in self.delete_error:
            raise self.delete_error[name]
        return 1


@pytest.fixture
def qdrant(monkeypatch):
    monkeypatch.setattr(document_service.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(DocumentService, "_vision_collection_names", classmethod(lambda cls, t, kb, *, generation: [V_GEN, V_LEGACY]))


def _install(monkeypatch, store):
    monkeypatch.setattr(document_service.settings, "docStoreConn", store, raising=False)
    return store


def _storage(monkeypatch, fail=()):
    removed, attempted = [], []

    def obj_exist(bucket, name):
        attempted.append(f"{bucket}-{name}")
        if f"{bucket}-{name}" in fail:
            raise StoreDown(f"storage down for {bucket}-{name}")
        return True

    storage = SimpleNamespace(obj_exist=obj_exist, rm=lambda bucket, name: removed.append(f"{bucket}-{name}"))
    monkeypatch.setattr(document_service.settings, "STORAGE_IMPL", storage, raising=False)
    return removed, attempted


DOC = SimpleNamespace(id="d1", kb_id=KB)
TEXT_ROWS = {"c1": {"img_id": "b-text1"}, "c2": {"display_img_id": "b-text2"}}
VISION_ROWS = {"v1": {"img_id": "b-vis1"}}


# ---------------------------------------------------------------- S8 _delete_image_objects


def test_s8_every_id_is_attempted_then_the_failures_raise(monkeypatch):
    removed, attempted = _storage(monkeypatch, fail={"b-2"})
    with pytest.raises(RuntimeError, match=r"1 image object\(s\) were not deleted: b-2"):
        DocumentService._delete_image_objects(["b-1", "b-2", "b-3"])
    assert attempted == ["b-1", "b-2", "b-3"]
    assert removed == ["b-1", "b-3"]


def test_s8_all_deleted_does_not_raise(monkeypatch):
    removed, _ = _storage(monkeypatch)
    DocumentService._delete_image_objects(["b-1", "bad-id-without-object", "nodash"])
    assert removed == ["b-1", "bad-id-without-object"]


# ---------------------------------------------------------------- F25 / F26 / S10 delete_chunk_images (+ R2-1)


def test_f25_f26_present_collections_are_scanned_and_their_images_deleted(monkeypatch, qdrant):
    store = _install(monkeypatch, _Store({TEXT: True, V_GEN: True, V_LEGACY: False}, rows={TEXT: TEXT_ROWS, V_GEN: VISION_ROWS}))
    removed, _ = _storage(monkeypatch)
    DocumentService.delete_chunk_images(DOC, TENANT, generation=2)
    assert removed == ["b-text1", "b-text2", "b-vis1"]
    assert ("search", V_LEGACY, 0) not in store.calls


def test_f25_absent_text_index_skips_its_scan(monkeypatch, qdrant):
    store = _install(monkeypatch, _Store({TEXT: False, V_GEN: True}, rows={V_GEN: VISION_ROWS}))
    removed, _ = _storage(monkeypatch)
    DocumentService.delete_chunk_images(DOC, TENANT, generation=2)
    assert removed == ["b-vis1"]
    assert not any(c[0] == "search" and c[1] == TEXT for c in store.calls)


LEGACY_ROWS = {"l1": {"img_id": "b-leg1"}}


@pytest.mark.parametrize(
    "store_kwargs",
    [
        {"exists": {TEXT: StoreDown("text probe down"), V_GEN: True, V_LEGACY: True}},
        {"exists": {TEXT: True, V_GEN: True, V_LEGACY: True}, "search_error": {TEXT: StoreDown("text scan down")}},
    ],
    ids=["text-probe-raises", "text-scan-raises"],
)
def test_r2_1_a_text_failure_still_scans_vision_deletes_its_ids_then_raises(monkeypatch, qdrant, store_kwargs):
    store = _install(monkeypatch, _Store(rows={V_GEN: VISION_ROWS, V_LEGACY: LEGACY_ROWS}, **store_kwargs))
    removed, _ = _storage(monkeypatch)
    with pytest.raises(StoreDown, match="text (probe|scan) down"):
        DocumentService.delete_chunk_images(DOC, TENANT, generation=2)
    assert removed == ["b-vis1", "b-leg1"]
    assert ("search", V_GEN, 0) in store.calls and ("search", V_LEGACY, 0) in store.calls


@pytest.mark.parametrize(
    "store_kwargs",
    [
        {"exists": {TEXT: True, V_GEN: StoreDown("vision probe down"), V_LEGACY: True}},
        {"exists": {TEXT: True, V_GEN: True, V_LEGACY: True}, "search_error": {V_GEN: StoreDown("vision scan down")}},
    ],
    ids=["generation-probe-raises", "generation-scan-raises"],
)
def test_r2_1_a_failed_collection_still_reaches_its_sibling_then_raises(monkeypatch, qdrant, store_kwargs):
    rows = {TEXT: TEXT_ROWS, V_GEN: VISION_ROWS, V_LEGACY: LEGACY_ROWS}
    store = _install(monkeypatch, _Store(rows=rows, **store_kwargs))
    removed, _ = _storage(monkeypatch)
    with pytest.raises(StoreDown, match="vision (probe|scan) down"):
        DocumentService.delete_chunk_images(DOC, TENANT, generation=2)
    assert removed == ["b-text1", "b-text2", "b-leg1"]
    assert ("search", V_LEGACY, 0) in store.calls


class _SecondPageFails(_Store):
    """The generation collection answers page 0 with rows, then its page-1 scan fails."""

    def search(self, _fields, _hl, _cond, _match, _order, offset, _limit, name, _kbs):
        if name == V_GEN and offset > 0:
            self.calls.append(("search", name, offset))
            raise StoreDown("generation page 2 down")
        return super().search(_fields, _hl, _cond, _match, _order, offset, _limit, name, _kbs)


def test_r2_1a_ids_from_a_failing_collections_earlier_pages_are_deleted(monkeypatch, qdrant):
    store = _SecondPageFails({TEXT: False, V_GEN: True, V_LEGACY: True}, rows={V_GEN: VISION_ROWS, V_LEGACY: LEGACY_ROWS})
    _install(monkeypatch, store)
    removed, _ = _storage(monkeypatch)
    with pytest.raises(StoreDown, match="generation page 2 down"):
        DocumentService.delete_chunk_images(DOC, TENANT, generation=2)
    assert ("search", V_GEN, 1000) in store.calls and ("search", V_LEGACY, 0) in store.calls
    assert removed == ["b-vis1", "b-leg1"]


def test_r2_1_both_vision_collections_fail_text_ids_deleted_first_error_raised(monkeypatch, qdrant):
    store = _Store({TEXT: True, V_GEN: StoreDown("generation down"), V_LEGACY: StoreDown("legacy down")}, rows={TEXT: TEXT_ROWS})
    _install(monkeypatch, store)
    removed, _ = _storage(monkeypatch)
    with pytest.raises(StoreDown, match="generation down"):
        DocumentService.delete_chunk_images(DOC, TENANT, generation=2)
    assert removed == ["b-text1", "b-text2"]


def test_s8_an_object_already_gone_is_skipped_without_a_raise(monkeypatch):
    removed = []
    storage = SimpleNamespace(obj_exist=lambda bucket, name: name != "gone", rm=lambda bucket, name: removed.append(f"{bucket}-{name}"))
    monkeypatch.setattr(document_service.settings, "STORAGE_IMPL", storage, raising=False)
    DocumentService._delete_image_objects(["b-gone", "b-here"])
    assert removed == ["b-here"]


def test_r2_1_a_failing_cleanup_does_not_mask_the_original_error(monkeypatch, qdrant, caplog):
    _install(monkeypatch, _Store({TEXT: True, V_GEN: StoreDown("vision probe down")}, rows={TEXT: TEXT_ROWS}))
    removed, attempted = _storage(monkeypatch, fail={"b-text1"})
    with caplog.at_level("WARNING"):
        with pytest.raises(StoreDown, match="vision probe down"):
            DocumentService.delete_chunk_images(DOC, TENANT, generation=2)
    assert attempted == ["b-text1", "b-text2"] and removed == ["b-text2"]
    assert "Image cleanup after a failed scan of document d1 also failed" in caplog.text


def test_s8_through_delete_chunk_images_a_storage_failure_raises(monkeypatch, qdrant):
    _install(monkeypatch, _Store({TEXT: True}, rows={TEXT: TEXT_ROWS}))
    _storage(monkeypatch, fail={"b-text2"})
    with pytest.raises(RuntimeError, match="b-text2"):
        DocumentService.delete_chunk_images(DOC, TENANT, generation=2)


# ---------------------------------------------------------------- purge (R2-1 caller)


def _purge(monkeypatch, store):
    from api.db.services.knowledgebase_service import KnowledgebaseService
    from api.db.services.task_service import TaskService

    _install(monkeypatch, store)
    filters = []
    monkeypatch.setattr(KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, kb: 2))
    monkeypatch.setattr(DocumentService, "detach_document_qdrant_ownership", lambda *_a, **_k: True)
    monkeypatch.setattr(DocumentService, "delete_vision_points_by_doc_id", lambda *_a, **_k: 0)
    monkeypatch.setattr(document_service.DocMetadataService, "delete_document_metadata", lambda *_a: True)
    monkeypatch.setattr(TaskService, "filter_delete", lambda f: filters.append(f))
    return DocumentService._purge_document_chunks(DOC, TENANT), filters


def test_r2_1_purge_deletes_text_images_reports_failure_and_keeps_task_rows(monkeypatch, qdrant):
    store = _Store({TEXT: True, V_GEN: StoreDown("vision probe down")}, rows={TEXT: TEXT_ROWS})
    removed, _ = _storage(monkeypatch)
    ok, filters = _purge(monkeypatch, store)
    assert ok is False and filters == []
    assert removed == ["b-text1", "b-text2"]
    assert ("delete", TEXT, KB) in store.calls  # the text delete still runs (its own try)


# ---------------------------------------------------------------- F22 delete_vision_regions_by_chunk_ids (D10)


def test_f22_probe_raise_is_a_failed_collection_and_the_sibling_still_runs(monkeypatch, qdrant):
    store = _install(monkeypatch, _Store({V_GEN: StoreDown("probe down"), V_LEGACY: True}))
    assert DocumentService.delete_vision_regions_by_chunk_ids(TENANT, KB, ["c1"], generation=2) is False
    assert ("delete", V_LEGACY, KB) in store.calls
    assert not any(c[0] == "delete" and c[1] == V_GEN for c in store.calls)


def test_f22_absent_collections_are_skipped_with_success(monkeypatch, qdrant):
    store = _install(monkeypatch, _Store({V_GEN: False, V_LEGACY: True}))
    assert DocumentService.delete_vision_regions_by_chunk_ids(TENANT, KB, ["c1"], generation=2) is True
    assert [c for c in store.calls if c[0] == "delete"] == [("delete", V_LEGACY, KB)]


def test_f22_a_delete_raise_is_still_a_failed_collection(monkeypatch, qdrant):
    store = _install(monkeypatch, _Store({V_GEN: True, V_LEGACY: True}, delete_error={V_GEN: StoreDown("delete down")}))
    assert DocumentService.delete_vision_regions_by_chunk_ids(TENANT, KB, ["c1"], generation=2) is False
    assert ("delete", V_LEGACY, KB) in store.calls


# ---------------------------------------------------------------- F28 detach_document_qdrant_ownership


@pytest.fixture
def no_nav(monkeypatch):
    from rag.advanced_rag.knowlege_compile import dataset_nav

    monkeypatch.setattr(dataset_nav, "remove_dataset_nav_doc_sync", lambda *_a: None)


def test_f28_probe_raises_out_of_detach(monkeypatch, no_nav):
    store = _install(monkeypatch, _Store({TEXT: StoreDown("probe down")}))
    with pytest.raises(StoreDown):
        DocumentService.detach_document_qdrant_ownership(DOC, TENANT)
    assert not any(c[0] == "search" for c in store.calls)


def test_f28_absent_index_returns_true_without_a_scan(monkeypatch, no_nav):
    store = _install(monkeypatch, _Store({TEXT: False}))
    assert DocumentService.detach_document_qdrant_ownership(DOC, TENANT) is True
    assert not any(c[0] == "search" for c in store.calls)


def test_f28_purge_turns_a_probe_raise_into_cleanup_not_ok(monkeypatch, qdrant, no_nav):
    from api.db.services.knowledgebase_service import KnowledgebaseService
    from api.db.services.task_service import TaskService

    _install(monkeypatch, _Store({TEXT: StoreDown("probe down")}))
    monkeypatch.setattr(KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, kb: 2))
    monkeypatch.setattr(DocumentService, "delete_chunk_images", lambda *_a, **_k: None)
    monkeypatch.setattr(DocumentService, "delete_vision_points_by_doc_id", lambda *_a, **_k: 0)
    monkeypatch.setattr(document_service.DocMetadataService, "delete_document_metadata", lambda *_a: True)
    filters = []
    monkeypatch.setattr(TaskService, "filter_delete", lambda f: filters.append(f))
    assert DocumentService._purge_document_chunks(DOC, TENANT) is False
    assert filters == []


# ---------------------------------------------------------------- S6 / S13 (user_account_service, F71 callers)


@pytest.fixture
def uas(monkeypatch):
    from api.db.joint_services import user_account_service as module

    for name in [n for n in vars(module) if n.endswith("Service")]:
        monkeypatch.setattr(module, name, MagicMock())
    module.DocMetadataService._get_doc_meta_index_name.return_value = "ragflow_doc_meta_t1"
    return module


def _drop_result(monkeypatch, outcome):
    drops = []

    def delete_idx(name, kb):
        drops.append((name, kb))
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    from common import settings

    monkeypatch.setattr(settings, "docStoreConn", SimpleNamespace(delete_idx=delete_idx, delete=lambda *_a: 0), raising=False)
    return drops


@pytest.mark.parametrize(
    "outcome, warned",
    [(True, False), (None, False), (False, True), (StoreDown("probe down"), True)],
    ids=["dropped", "absent", "drop-failed", "probe-raises"],
)
def test_s13_delete_user_data_reports_a_metadata_table_left_behind(monkeypatch, uas, outcome, warned):
    usr = SimpleNamespace(id="u1", is_active="0", is_superuser=False)
    uas.UserService.filter_by_id.side_effect = lambda _id: usr
    uas.UserTenantService.get_user_tenant_relation_by_user_id.side_effect = lambda _id: [{"id": "ut", "tenant_id": "t1", "role": "owner"}]
    uas.KnowledgebaseService.get_kb_ids.side_effect = lambda _id: []
    drops = _drop_result(monkeypatch, outcome)
    result = uas.delete_user_data("u1")
    assert result["success"] is True, result
    assert drops == [("ragflow_doc_meta_t1", "")]
    assert ("Warning: Failed to delete metadata table" in result["message"]) is warned
    assert ("Deleted metadata table ragflow_doc_meta_t1" in result["message"]) is not warned


@pytest.mark.parametrize("outcome", [True, None, False, StoreDown("probe down")], ids=["dropped", "absent", "drop-failed", "probe-raises"])
def test_s6_registration_rollback_logs_a_failed_drop_and_still_rolls_back(monkeypatch, uas, caplog, outcome):
    uas.UserService.save.side_effect = RuntimeError("create failed")
    drops = _drop_result(monkeypatch, outcome)
    with caplog.at_level("ERROR"):
        with pytest.raises(RuntimeError, match="create failed"):
            uas.create_new_user({"nickname": "n", "email": "e@x", "password": "p"})
    assert drops == [("ragflow_doc_meta_t1", "")]
    assert uas.UserService.delete_by_id.called, "the rollback reaches its last step"
    logged = "was not dropped" in caplog.text or "probe down" in caplog.text
    assert logged is (outcome is False or isinstance(outcome, Exception))
