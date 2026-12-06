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
"""Invariant 182: settings write-path defects from the Go-lab catalogue (F-SET-1, 2, 3, 5, 6, 9, 10, 11, 12,
13, 14, 15, 16, 17; F-OCR-2, 3, 4, 5). Each test failed before its fix."""

import asyncio
import importlib.util
import inspect
import logging
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

import common.settings  # noqa: F401
from api.utils.api_utils import get_parser_config
from api.utils.validation_utils import CreateDatasetReq, ParserConfig, UpdateDatasetReq

HERE = Path(__file__).resolve().parent
REPO_ROOT = Path(__file__).resolve().parents[5]


def _dataset_service(monkeypatch):
    spec = importlib.util.spec_from_file_location("_settings_dataset_loader", HERE / "test_dataset_api_service.py")
    loader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loader)
    return loader._load_dataset_api_service_module(monkeypatch)


class _Store:
    """A fake Qdrant store with RC-267's reads. Every call is recorded; ``drop`` and ``wipe`` stay so that tests can
    assert the deleted behaviors (empty-collection drop, sparse wipe) never happen."""

    def __init__(self, fail=None, points=0, exists=True, global_vector=False, legacy_points=0):
        self.calls = []
        self.fail = fail or set()
        self.points = points
        self.exists = exists
        self.global_vector = global_vector
        self.legacy_points = legacy_points

    def counts(self):
        return sorted(c for c in self.calls if c[0] == "count")

    def count_points_exact(self, collection, kb_id=None):
        self.calls.append(("count", collection, kb_id))
        if "count" in self.fail:
            raise RuntimeError("qdrant down")
        if kb_id is not None:
            return self.legacy_points
        return self.points if self.exists else 0

    def collection_has_vision_global(self, collection):
        self.calls.append(("global", collection))
        if "global" in self.fail:
            raise RuntimeError("qdrant down")
        return self.global_vector

    def delete_sparse_vectors_by_kb(self, collection, kb_id):
        self.calls.append(("wipe", collection))
        return 1

    def set_vision_quantization(self, collection, mode):
        self.calls.append(("quant", collection, mode))
        if "quant" in self.fail:
            raise RuntimeError("qdrant down")
        return True

    def drop_vision_idx_if_empty(self, collection):
        self.calls.append(("drop", collection))
        return True

    def update(self, *args, **kwargs):
        self.calls.append(("update",))
        return True


def _kb(parser_config, chunk_num=3, name="a"):
    return SimpleNamespace(id="kb-1", tenant_id="tenant-1", name=name, parser_id="naive", pipeline_id="",
                           chunk_num=chunk_num, embd_id="embd-1", pagerank=0, parser_config=parser_config,
                           to_dict=lambda: {"id": "kb-1", "name": name})


def _update_stubs(monkeypatch, svc, kb, store, written, name_taken=False):
    import sys

    # The loader stubs vision_rag with a constant quantization; read it from the config instead.
    monkeypatch.setattr(sys.modules["rag.utils.vision_rag"], "vision_quantization",
                        lambda cfg=None: (cfg or {}).get("vision_quantization", "none"), raising=False)
    monkeypatch.setattr(svc.settings, "docStoreConn", store, raising=False)
    monkeypatch.setattr(svc, "_verify_vision_retrieval_selection", lambda *_a, **_k: None)
    monkeypatch.setattr(svc.KnowledgebaseService, "get_kb_by_id", lambda *_a, **_k: [kb])

    monkeypatch.setattr(svc.KnowledgebaseService, "get_or_none", lambda **_k: kb)
    # RC-172 G-1: the unlocked name check excludes the dataset's own row by id.
    monkeypatch.setattr(svc.KnowledgebaseService, "dataset_name_taken", lambda _tenant, _name, exclude_id=None: name_taken, raising=False)
    monkeypatch.setattr(svc.KnowledgebaseService, "update_by_id", lambda _id, data: written.append(data) or True)
    monkeypatch.setattr(svc.KnowledgebaseService, "get_by_id", lambda _id: (True, kb))
    monkeypatch.setattr(svc.DocumentService, "query", lambda **_k: [], raising=False)


VISION = {"enable_vision_rag": True, "vision_retrieval_id": "m@x", "vision_sparse_mode": "bm25", "vision_sparse_model_id": ""}


# ---- F-SET-9: a refused update performs no store step ----

@pytest.mark.asyncio
async def test_a_refused_update_changes_no_collection(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written = _Store(), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION)), store, written, name_taken=True)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {
        "name": "b", "parser_config": {"vision_sparse_mode": "sentence_transformers", "vision_quantization": "int8"}})
    assert ok is False and "already exists" in message
    assert store.calls == [] and written == []


# ---- RC-172 G-1: the unlocked name check compares in the database and excludes the own row by id ----

@pytest.mark.asyncio
@pytest.mark.parametrize("name, checked", [("b", True), ("Café", True), ("CAFE", True), ("Cafe", False)])
async def test_rc172_g1_name_precheck_excludes_the_own_row_by_id(monkeypatch, name, checked):
    # "Café" and "CAFE" equal the stored "Cafe" under MySQL's collation: a check by name alone finds the own row.
    svc = _dataset_service(monkeypatch)
    store, written, calls, checks = _Store(), [], [], []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION), name="Cafe"), store, written)
    monkeypatch.setattr(svc.KnowledgebaseService, "dataset_name_taken",
                        lambda tenant_id, new, exclude_id=None: checks.append((tenant_id, new, exclude_id)) or False, raising=False)
    _folder_stubs(monkeypatch, svc, calls)
    ok, _ = await svc.update_dataset("tenant-1", "kb-1", {"name": name})
    assert ok is True
    assert checks == ([("tenant-1", name, "kb-1")] if checked else [])
    assert calls[-1][0] == "rename_tx"  # the row transaction repeats the check under the tenant lock


# ---- RC-126: the name write renames the dataset's folders in one transaction ----

def _folder_stubs(monkeypatch, svc, calls, taken=False, refusal=None, kb=None):
    row_kb = kb or _kb(dict(VISION))

    def update_and_rename(kb_id, data, prepare=None):
        calls.append(("rename_tx", kb_id, dict(data)))
        if prepare is not None:
            # As production: prepare runs on the locked row; a refusal rolls the transaction back (0, refusal).
            row = SimpleNamespace(tenant_id=row_kb.tenant_id, parser_config=row_kb.parser_config,
                                  vision_generation=getattr(row_kb, "vision_generation", 0), name=row_kb.name)
            _data, prepare_refusal, bump_from = prepare(row, dict(data))
            if prepare_refusal:
                return 0, prepare_refusal
            if bump_from is not None:
                svc.KnowledgebaseService.bumps.append((kb_id, bump_from))
        return (0, refusal) if refusal else (1, None)

    monkeypatch.setattr(svc, "FileService", SimpleNamespace(
        dataset_folder_name_taken=lambda tenant_id, current, new: calls.append(("precheck", tenant_id, current, new)) or taken,
        update_dataset_and_rename_folders=update_and_rename))


@pytest.mark.asyncio
async def test_rc126_a_taken_folder_name_refuses_before_any_store_step(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written, calls = _Store(), [], []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION)), store, written)
    _folder_stubs(monkeypatch, svc, calls, taken=True)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {
        "name": "b", "parser_config": {"vision_sparse_mode": "sentence_transformers", "vision_quantization": "int8"}})
    assert ok is False and message == "Dataset folder name 'b' already exists"
    assert calls == [("precheck", "tenant-1", "a", "b")] and store.calls == [] and written == []


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["b", "A"])
async def test_rc126_a_name_write_goes_through_the_folder_transaction(monkeypatch, name):
    # "A" is a case-only change of "a": it is renamed too.
    svc = _dataset_service(monkeypatch)
    store, written, calls = _Store(), [], []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION)), store, written)
    _folder_stubs(monkeypatch, svc, calls)
    ok, _ = await svc.update_dataset("tenant-1", "kb-1", {"name": name})
    assert ok is True
    assert [c[0] for c in calls] == ["precheck", "rename_tx"] and calls[1][1] == "kb-1" and calls[1][2]["name"] == name
    assert written == []  # not through the plain row write


@pytest.mark.asyncio
async def test_rc126_the_current_name_sent_again_still_uses_the_transaction(monkeypatch):
    # The decision to rename is taken on the locked row, so the request's name always goes through the transaction.
    svc = _dataset_service(monkeypatch)
    store, written, calls = _Store(), [], []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION)), store, written)
    _folder_stubs(monkeypatch, svc, calls)
    ok, _ = await svc.update_dataset("tenant-1", "kb-1", {"name": "a"})
    assert ok is True and [c[0] for c in calls] == ["rename_tx"] and written == []


@pytest.mark.asyncio
async def test_rc126_a_refusal_inside_the_transaction_fails_the_update(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written, calls = _Store(), [], []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION)), store, written)
    _folder_stubs(monkeypatch, svc, calls, refusal="Dataset folder name 'b' already exists")
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"name": "b"})
    assert ok is False and message == "Dataset folder name 'b' already exists"


@pytest.mark.asyncio
async def test_rc126_an_update_without_a_name_keeps_the_plain_row_write(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written, calls = _Store(), [], []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION)), store, written)
    _folder_stubs(monkeypatch, svc, calls)
    ok, _ = await svc.update_dataset("tenant-1", "kb-1", {"description": "d"})
    assert ok is True and calls == [] and written and written[0]["description"] == "d"


# ---- RC-267: a failed store read or quantization step refuses the update and saves nothing ----

QUANT_REQ = {"parser_config": {"vision_quantization": "int8"}}


@pytest.mark.asyncio
@pytest.mark.parametrize("failing, points, change, expected", [
    ("count", 0, {"vision_sparse_mode": "sentence_transformers"}, "could not be read"),
])
async def test_a_failed_store_step_refuses_and_saves_nothing(monkeypatch, failing, points, change, expected):
    # RC-357: the "quant" cell is gone: no quantization call runs under the lock any more, so it cannot refuse a save
    # (test_an_in_place_quantization_save_makes_no_store_write_under_the_lock below).
    svc = _dataset_service(monkeypatch)
    store, written = _Store(fail={failing}, points=points), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION)), store, written)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": dict(change)})
    assert ok is False and "qdrant down" in message and expected in message
    assert written == [] and svc.KnowledgebaseService.bumps == []


def _record_converge_submits(monkeypatch):
    """RC-357: the harness registers a stub converge module (api.db.services is a stubbed package here); record its
    submits."""
    import sys

    from concurrent.futures import Future
    from types import SimpleNamespace

    submitted = []

    def submit(dataset_id):
        submitted.append(dataset_id)
        future = Future()
        future.set_result(SimpleNamespace(state="CONVERGED", mode=None, read=None, reason="stub"))
        return future

    monkeypatch.setattr(sys.modules["api.db.services.vision_quantization_converge"], "submit_vision_converge", submit)
    return submitted


@pytest.mark.asyncio
async def test_a_quantization_change_on_a_populated_collection_writes_nothing_under_the_lock_then_submits_c(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written = _Store(points=5), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION)), store, written)
    submitted = _record_converge_submits(monkeypatch)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": {"vision_quantization": "int8"}})
    assert ok is True, message
    name = svc.vision_index_name("tenant-1", "kb-1")
    # Two exact counts (current generation; legacy tenant-wide filtered by kb); RC-357: no quantization call under the
    # lock; the converge step C is submitted once after the commit and writes it (test_rc357_route.py).
    assert store.counts() == sorted([("count", name, None), ("count", svc.vision_index_name("tenant-1"), "kb-1")])
    assert store.calls[2:] == []
    assert written and written[0]["parser_config"]["vision_quantization"] == "int8"
    assert submitted == ["kb-1"]
    assert svc.KnowledgebaseService.bumps == []  # a populated generation is never bumped


@pytest.mark.asyncio
async def test_an_in_place_quantization_save_makes_no_store_write_under_the_lock(monkeypatch):
    # sol r1 R6: what this pins is "no write under the lock"; a failing post-commit write is pinned in
    # test_rc357_converge (7, 8) and test_rc357_route (13, 24).
    svc = _dataset_service(monkeypatch)
    store, written = _Store(points=5), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION)), store, written)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": {"vision_quantization": "int8"}})
    assert ok is True, message
    assert written and not any(c[0] == "quant" for c in store.calls)


@pytest.mark.asyncio
async def test_a_quantization_change_on_an_empty_generation_bumps_and_makes_no_quantization_call(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written = _Store(points=0), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION)), store, written)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", dict(QUANT_REQ))
    assert ok is True, message
    assert svc.KnowledgebaseService.bumps == [("kb-1", 0)]
    assert not any(c[0] in ("quant", "wipe", "drop") for c in store.calls)
    assert written[0]["parser_config"]["vision_quantization"] == "int8"


@pytest.mark.asyncio
async def test_a_sparse_change_on_a_populated_dataset_refuses_before_any_store_write(monkeypatch):
    # RC-267 S2/N-F: the sparse wipe is gone; a populated dataset keeps its vocabulary, so the change is refused,
    # and nothing (no quantization, no wipe) ran before the refusal.
    svc = _dataset_service(monkeypatch)
    store, written = _Store(points=5), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION)), store, written)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": {"vision_sparse_mode": "sentence_transformers", "vision_quantization": "int8"}})
    assert ok is False and "Vision sparse settings cannot change" in message
    assert not any(c[0] in ("quant", "wipe", "drop") for c in store.calls)
    assert written == [] and svc.KnowledgebaseService.bumps == []


@pytest.mark.asyncio
async def test_a_sparse_change_from_off_on_a_populated_dataset_is_allowed(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written = _Store(points=5), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION, vision_sparse_mode="off")), store, written)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": {"vision_sparse_mode": "bm25"}})
    assert ok is True, message
    assert written[0]["parser_config"]["vision_sparse_mode"] == "bm25"
    assert not any(c[0] in ("wipe", "drop") for c in store.calls) and svc.KnowledgebaseService.bumps == []


@pytest.mark.asyncio
async def test_an_empty_dataset_under_a_running_parse_is_not_bumped(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written = _Store(), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION), chunk_num=0), store, written)
    monkeypatch.setattr(svc, "_dataset_parse_active", lambda _id: True)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": {"vision_retrieval_id": "other@x"}})
    assert ok is False and "being parsed" in message
    assert written == [] and svc.KnowledgebaseService.bumps == []
    assert not any(c[0] in ("drop", "wipe") for c in store.calls)


# ---- RC-267: an empty current generation is bumped, never dropped; a populated one refuses a model change ----

@pytest.mark.asyncio
async def test_empty_dataset_vision_change_bumps_its_generation(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written = _Store(), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION), chunk_num=0), store, written)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": {"vision_retrieval_id": "other@x"}})
    assert ok is True, message
    assert svc.KnowledgebaseService.bumps == [("kb-1", 0)]
    assert written[0]["parser_config"]["vision_retrieval_id"] == "other@x"
    assert not any(c[0] in ("drop", "wipe") for c in store.calls), "the old collection is left in place, not dropped"


@pytest.mark.asyncio
async def test_the_counts_name_the_rows_current_generation_and_the_legacy_collection(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written = _Store(), []
    kb = _kb(dict(VISION), chunk_num=0)
    kb.vision_generation = 2
    _update_stubs(monkeypatch, svc, kb, store, written)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": {"vision_retrieval_id": "other@x"}})
    assert ok is True, message
    assert store.counts() == sorted([("count", "ragflow_tenant-1_kb-1_g2_vision", None), ("count", "ragflow_tenant-1_vision", "kb-1")])
    assert svc.KnowledgebaseService.bumps == [("kb-1", 2)]


@pytest.mark.asyncio
async def test_empty_dataset_with_leftover_points_refuses_a_model_change(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written = _Store(points=5), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION), chunk_num=0), store, written)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": {"vision_retrieval_id": "other@x"}})
    assert ok is False and "Cannot change vision retrieval model" in message and "5 vision point(s)" in message
    assert written == [] and svc.KnowledgebaseService.bumps == []


@pytest.mark.asyncio
async def test_legacy_points_of_the_dataset_also_refuse_a_model_change(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written = _Store(points=0, legacy_points=4), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION), chunk_num=0), store, written)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": {"vision_retrieval_id": "other@x"}})
    assert ok is False and "4 vision point(s)" in message
    assert written == [] and svc.KnowledgebaseService.bumps == []


@pytest.mark.asyncio
async def test_a_provider_suffix_change_on_a_populated_dataset_is_refused_before_any_store_read(monkeypatch):
    # RC-267 P-1: the FULL id is compared ("m@x" -> "m@y"), not the part before "@".
    svc = _dataset_service(monkeypatch)
    store, written = _Store(points=5), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION)), store, written)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": {"vision_retrieval_id": "m@y"}})
    assert ok is False and "Cannot change vision retrieval model from 'm@x' to 'm@y'" in message
    assert store.calls == [] and written == []


@pytest.mark.asyncio
async def test_a_vision_refusal_inside_the_name_transaction_fails_the_update(monkeypatch):
    # The name path hands the same prepare to the folder transaction: its refusal rolls the rename back.
    svc = _dataset_service(monkeypatch)
    store, written, calls = _Store(points=5), [], []
    kb = _kb(dict(VISION), chunk_num=0)
    _update_stubs(monkeypatch, svc, kb, store, written)
    _folder_stubs(monkeypatch, svc, calls, kb=kb)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"name": "b", "parser_config": {"vision_retrieval_id": "other@x"}})
    assert ok is False and "Cannot change vision retrieval model" in message
    assert [c[0] for c in calls] == ["precheck", "rename_tx"] and svc.KnowledgebaseService.bumps == []


@pytest.mark.asyncio
async def test_a_vision_bump_inside_the_name_transaction_is_recorded(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written, calls = _Store(points=0), [], []
    kb = _kb(dict(VISION), chunk_num=0)
    _update_stubs(monkeypatch, svc, kb, store, written)
    _folder_stubs(monkeypatch, svc, calls, kb=kb)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"name": "b", "parser_config": {"vision_retrieval_id": "other@x"}})
    assert ok is True, message
    assert svc.KnowledgebaseService.bumps == [("kb-1", 0)] and written == []


def test_vision_schema_match_compares_vector_sizes():
    from rag.utils.qdrant_conn import QdrantConnection, VISION_DENSE_VECTOR_NAME, VISION_LATE_VECTOR_NAME

    conn = object.__new__(QdrantConnection)
    vec = SimpleNamespace(size=128, multivector_config=object())
    info = SimpleNamespace(config=SimpleNamespace(params=SimpleNamespace(vectors={VISION_DENSE_VECTOR_NAME: vec, VISION_LATE_VECTOR_NAME: vec})))
    conn.client = SimpleNamespace(get_collection=lambda _name: info)
    assert conn._vision_schema_matches("c", dense_vector_size=128, late_vector_size=128) is True
    assert conn._vision_schema_matches("c", dense_vector_size=2048, late_vector_size=2048) is False


def test_aftermath_vision_schema_read_error_is_not_reported_as_a_stale_schema():
    """A failed collection read used to return False, and the task failed as a "stale schema" with advice to drop
    the collection. The real error now reaches the caller."""
    from rag.utils.qdrant_conn import QdrantConnection

    conn = object.__new__(QdrantConnection)

    def unavailable(_name):
        raise ConnectionError("qdrant unavailable")

    conn.client = SimpleNamespace(get_collection=unavailable)
    conn.index_exist = lambda *_a, **_k: True
    with pytest.raises(ConnectionError):
        conn._vision_schema_matches("c", dense_vector_size=128, late_vector_size=128)
    with pytest.raises(ConnectionError):
        conn.create_vision_idx("c", 128, 128)


def test_drop_vision_idx_if_empty_never_drops_data():
    from rag.utils.qdrant_conn import QdrantConnection

    conn = object.__new__(QdrantConnection)
    dropped = []
    conn._retry = lambda fn, **kw: fn(**kw)
    conn.index_exist = lambda name, dataset_id=None: True
    conn.client = SimpleNamespace(count=lambda **kw: SimpleNamespace(count=2), delete_collection=lambda **kw: dropped.append(kw))
    with pytest.raises(ValueError, match="still holds 2"):
        conn.drop_vision_idx_if_empty("ragflow_t_kb_vision")
    conn.client = SimpleNamespace(count=lambda **kw: SimpleNamespace(count=0), delete_collection=lambda **kw: dropped.append(kw))
    assert conn.drop_vision_idx_if_empty("ragflow_t_kb_vision") is True
    with pytest.raises(ValueError, match="not a vision collection"):
        conn.drop_vision_idx_if_empty("ragflow_t")


# ---- F-SET-4: an embedding-model change on a dataset with chunks must pass the compatibility check ----

def _embedding_stubs(monkeypatch, svc, checked, verdict):
    monkeypatch.setattr(svc, "verify_embedding_availability", lambda embd_id, tenant: (True, None))
    monkeypatch.setattr(svc.TenantModelService, "get_by_id", lambda embd_id: (True, object()), raising=False)

    def check(dataset_id, tenant_id, req):
        checked.append(req["embd_id"])
        return verdict

    monkeypatch.setattr(svc, "check_embedding", check)


@pytest.mark.asyncio
async def test_an_incompatible_embedding_model_is_refused_on_a_populated_dataset(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written, checked = _Store(), [], []
    _update_stubs(monkeypatch, svc, _kb({}), store, written)
    _embedding_stubs(monkeypatch, svc, checked, ("not_effective", {"message": "average similarity below 0.9"}))
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"embd_id": "other@x"})
    assert ok is False and "average similarity below 0.9" in message
    assert checked == ["other@x"] and written == []


@pytest.mark.asyncio
async def test_a_compatible_embedding_model_or_an_empty_dataset_is_accepted(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written, checked = _Store(), [], []
    _update_stubs(monkeypatch, svc, _kb({}), store, written)
    _embedding_stubs(monkeypatch, svc, checked, (True, {"summary": {}}))
    ok, _ = await svc.update_dataset("tenant-1", "kb-1", {"embd_id": "other@x"})
    assert ok is True and checked == ["other@x"]

    checked.clear()
    written.clear()
    _update_stubs(monkeypatch, svc, _kb({}, chunk_num=0), store, written)
    _embedding_stubs(monkeypatch, svc, checked, ("not_effective", {"message": "x"}))
    ok, _ = await svc.update_dataset("tenant-1", "kb-1", {"embd_id": "other@x"})
    assert ok is True and checked == []  # nothing stored, nothing to stay compatible with


@pytest.mark.asyncio
async def test_the_same_embedding_model_is_not_checked(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written, checked = _Store(), [], []
    _update_stubs(monkeypatch, svc, _kb({}), store, written)
    _embedding_stubs(monkeypatch, svc, checked, ("not_effective", {"message": "x"}))
    ok, _ = await svc.update_dataset("tenant-1", "kb-1", {"embd_id": "embd-1"})
    assert ok is True and checked == []

    # the same model named by its tenant-model id (kb.embd_id holds the model name)
    kb = _kb({})
    kb.tenant_embd_id = "tm-1"
    _update_stubs(monkeypatch, svc, kb, store, written)
    ok, _ = await svc.update_dataset("tenant-1", "kb-1", {"embd_id": "tm-1"})
    assert ok is True and checked == []


# ---- F-SET-5: a partial update keeps parent-child chunking ----

@pytest.mark.asyncio
async def test_partial_update_keeps_parent_child(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written = _Store(), []
    stored = {"enable_children": True, "children_delimiter": "\n", "parent_child": {"use_parent_child": True}}
    _update_stubs(monkeypatch, svc, _kb(stored), store, written)
    ok, _ = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": {"chunk_token_num": 256}})
    assert ok is True
    assert written[0]["parser_config"]["enable_children"] is True
    assert written[0]["parser_config"]["children_delimiter"] == "\n"


@pytest.mark.asyncio
async def test_the_settings_page_switching_child_chunking_off_still_clears_it(monkeypatch):
    # The UI payload (parser-config-utils.ts / ELEMENT_GROUPING_OFF_PATCH): enable_children false,
    # children_delimiter left at "\n", no parent_child. naive.chunk reads children_delimiter alone.
    svc = _dataset_service(monkeypatch)
    store, written = _Store(), []
    stored = {"enable_children": True, "children_delimiter": "\n", "parent_child": {"use_parent_child": True}}
    _update_stubs(monkeypatch, svc, _kb(stored), store, written)
    ok, _ = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": {"enable_children": False, "children_delimiter": "\n"}})
    assert ok is True
    assert written[0]["parser_config"]["children_delimiter"] == ""
    assert written[0]["parser_config"]["enable_children"] is False


# ---- F-SET-14: auto_metadata_config maps the model's fields ----

@pytest.mark.asyncio
async def test_auto_metadata_config_keeps_the_schema(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written = _Store(), []
    _update_stubs(monkeypatch, svc, _kb({}), store, written)
    schema = [{"key": "author", "type": "string"}]
    ok, _ = await svc.update_dataset("tenant-1", "kb-1", {"auto_metadata_config": {"metadata": schema, "built_in_metadata": []}})
    assert ok is True
    assert written[0]["parser_config"]["metadata"] == schema
    assert written[0]["parser_config"]["built_in_metadata"] == []
    assert "enable_metadata" not in written[0]["parser_config"]


# ---- F-SET-15: a create with a partial parser_config keeps the environment's defaults ----

def test_create_route_dumps_only_the_sent_parser_config_keys():
    source = (REPO_ROOT / "api/apps/restful_apis/dataset_api.py").read_text()
    assert 'validate_and_parse_json_request(request, CreateDatasetReq, exclude_unset=True)' in source
    sent = CreateDatasetReq(name="x", parser_config={"chunk_token_num": 256}).model_dump(by_alias=True, exclude_unset=True)
    assert sent["parser_config"] == {"chunk_token_num": 256}
    merged = get_parser_config("naive", sent["parser_config"])
    assert merged["chunk_token_num"] == 256
    assert merged["vision_sparse_mode"] == get_parser_config("naive", None)["vision_sparse_mode"]


# ---- F-SET-3: partial update with enable_vision_rag is valid; a create still needs the model ----

def test_partial_vision_update_is_valid_but_create_needs_a_model():
    UpdateDatasetReq(dataset_id=uuid.uuid1().hex, parser_config={"enable_vision_rag": True})
    with pytest.raises(ValidationError, match="vision_retrieval_id or tenant_vision_retrieval_id is required"):
        CreateDatasetReq(name="x", parser_config={"enable_vision_rag": True})
    CreateDatasetReq(name="x", parser_config={"enable_vision_rag": True, "vision_retrieval_id": "m@x"})


# ---- F-SET-2: typed fields inside ext are validated; unknown ext keys stay allowed ----

def test_typed_ext_fields_are_validated():
    ParserConfig(ext={"overlapped_percent": 0.05, "image_context_size": 64, "entity_types": ["x"]})
    ParserConfig(overlapped_percent=0.05)
    ParserConfig(overlapped_percent=20)
    with pytest.raises(ValidationError):
        ParserConfig(ext={"ocr": {"mode": "bogus"}})
    with pytest.raises(ValidationError):
        ParserConfig(ext={"chunk_token_num": "512"})
    with pytest.raises(ValidationError):
        ParserConfig(overlapped_percent=101)


# ---- F-SET-11: audio has defaults; an unknown method is a clear error ----

def test_audio_has_a_default_config():
    cfg = get_parser_config("audio", None)
    assert "enable_vision_rag" in cfg
    with pytest.raises(ValueError, match="Unknown chunk method"):
        get_parser_config("no-such-method", None)


# ---- F-SET-12 / F-SET-13: update_parser_config removes requested keys; RAPTOR survives a partial write ----

def _update_parser_config(monkeypatch, stored):
    from api.db.services.document_service import DocumentService

    written = []
    monkeypatch.setattr(DocumentService, "get_by_id", classmethod(lambda cls, _id: (True, SimpleNamespace(parser_config=stored))))
    monkeypatch.setattr(DocumentService, "update_by_id", classmethod(lambda cls, _id, data: written.append(data) or True))
    return DocumentService.__dict__["update_parser_config"].__func__.__wrapped__, DocumentService, written


def test_a_partial_write_keeps_raptor(monkeypatch):
    fn, cls, written = _update_parser_config(monkeypatch, {"raptor": {"use_raptor": True, "max_token": 512}, "x": 1})
    fn(cls, "d", {"enable_vision_rag": True})
    assert written[0]["parser_config"]["raptor"] == {"use_raptor": True, "max_token": 512}
    fn(cls, "d", {"raptor": {}})
    assert "raptor" not in written[1]["parser_config"]


def test_remove_keys_are_deleted_from_the_stored_row(monkeypatch):
    fn, cls, written = _update_parser_config(monkeypatch, {"artifact_enrichment_enabled": True, "ext": {"a": 1}, "x": 1})
    fn(cls, "d", {"x": 2}, remove_keys=["artifact_enrichment_enabled", "ext"])
    assert written[0]["parser_config"] == {"x": 2}


# ---- F-SET-6: a document's ext envelope is flattened, top level winning ----

def test_document_ext_is_flattened():
    from api.apps.services.document_api_service import merge_document_parser_config

    merged = merge_document_parser_config({"enable_metadata": False, "ext": {"enable_metadata": True, "toc_extraction": True}},
                                          {"ext": {"image_context_size": 64}}, None)
    assert "ext" not in merged
    assert merged == {"enable_metadata": False, "toc_extraction": True, "image_context_size": 64}


# ---- F-SET-1: a chunk-method change without settings keeps the stored settings ----

def test_chunk_method_change_keeps_stored_settings(monkeypatch):
    from api.apps.services import document_api_service as das

    written = []
    monkeypatch.setattr(das.DocumentService, "update_parser_config", lambda doc_id, cfg, remove_keys=None: written.append(cfg))
    monkeypatch.setattr(das, "reset_document_for_reparse", lambda *a, **k: None)
    stored = {"enable_vision_rag": True, "vision_retrieval_id": "m", "layout_recognize": "Docling", "chunk_token_num": 1024}
    doc = SimpleNamespace(id="d", parser_id="naive", pipeline_id=None, parser_config=stored)
    assert das.update_chunk_method({"chunk_method": "naive"}, doc, "t") is None
    cfg = written[0]
    assert cfg["enable_vision_rag"] is True and cfg["vision_retrieval_id"] == "m"
    assert cfg["layout_recognize"] == "Docling" and cfg["chunk_token_num"] == 1024
    assert "delimiter" in cfg  # missing defaults are still added


# ---- F-SET-10 / F-OCR-2: a refused reparse writes nothing ----

def test_a_refused_reparse_writes_no_config(monkeypatch):
    from api.apps.restful_apis import document_api
    from api.apps.services import document_api_service as das

    writes = []
    doc = SimpleNamespace(id="d", name="a.pdf", type="pdf", run="4", parser_id="naive", pipeline_id=None, parser_config={})

    async def _request():
        return {"parser_config": {"ocr_override": {"mode": "explicit", "languages": ["en"], "scan_policy": "auto"}}}

    monkeypatch.setattr(document_api, "get_request_json", _request)
    monkeypatch.setattr(document_api.KnowledgebaseService, "query", lambda **_k: [object()])
    monkeypatch.setattr(document_api.KnowledgebaseService, "get_by_id", lambda _id: (True, SimpleNamespace(id="kb")))
    monkeypatch.setattr(document_api.DocumentService, "query", lambda **_k: [doc])
    monkeypatch.setattr(document_api, "validate_document_update_fields", lambda *_a: (None, None))
    monkeypatch.setattr(document_api.DocumentService, "update_parser_config", lambda *a, **k: writes.append(a))
    monkeypatch.setattr(das.TaskService, "query", lambda **_k: [SimpleNamespace(id="t1")])

    from quart import Quart

    async def run():
        async with Quart(__name__).app_context():
            res = await inspect.unwrap(document_api.update_document)("tenant-1", "kb", "d")
            return await res.get_json()

    body = asyncio.run(run())
    assert "prior parse is still active" in body["message"]
    assert writes == []


# ---- F-OCR-3 / F-OCR-4 / F-OCR-5 ----

def test_a_generic_chinese_dataset_language_does_not_pick_a_han_variant():
    from deepdoc.parser.ocr_language import dataset_language_hint

    assert dataset_language_hint("Chinese") is None
    assert dataset_language_hint("Simplified Chinese") == "zh-Hans"
    assert dataset_language_hint("English") == "en"


def test_unknown_ocr_values_are_logged(caplog):
    from rag.utils.ocr_config import normalize_ocr_config

    with caplog.at_level(logging.WARNING):
        cfg = normalize_ocr_config({"mode": "bogus", "scan_policy": "sometimes"})
    assert cfg["mode"] == "auto" and cfg["scan_policy"] == "auto"
    assert "unknown mode 'bogus'" in caplog.text and "unknown scan_policy 'sometimes'" in caplog.text


def test_the_dead_ocr_provenance_attribute_is_gone():
    assert "ocr_provenance" not in (REPO_ROOT / "deepdoc/parser/docling_parser.py").read_text()
