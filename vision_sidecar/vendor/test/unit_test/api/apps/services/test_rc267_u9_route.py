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
"""RC-267 U9 (invariant 291): the dataset settings route bumps the vision generation under the row lock.

Cells (step 4 plan): each V7 input triggers a bump on 0 points; non-empty: model (full id, P-1) refused, S2 (old
sparse mode on) refused, off->on in place, stage to 3 without the global vector refused, quantization in place
(RC-357: no store write under the lock);
a count stall refuses within the deadline, twice in a row; only a 404 is "absent"; the compare-and-set miss refuses
and writes nothing; a D-D patch committed between the route's read and its save survives (re-merge on the locked
row); a rename together with a schema change bumps in the same transaction; a running parse refuses a bump."""

import threading
import time
import warnings
from types import SimpleNamespace

warnings.filterwarnings("ignore")

import peewee  # noqa: E402
import pytest  # noqa: E402
from peewee import SqliteDatabase  # noqa: E402

from api.apps.services import dataset_api_service as svc  # noqa: E402
from api.db import db_models  # noqa: E402
from api.db.db_models import File, Knowledgebase, Tenant  # noqa: E402
from api.db.services import common_service, file_service, knowledgebase_service  # noqa: E402
from api.db.services.knowledgebase_service import KnowledgebaseService  # noqa: E402

ON = {"enable_vision_rag": True, "vision_retrieval_id": "m@x", "vision_sparse_mode": "off", "vision_search_stages": 2}


class _Store:
    def __init__(self, current=0, legacy=0, has_global=False, stall=None, fail=None):
        self.current, self.legacy, self.has_global, self.stall, self.fail = current, legacy, has_global, stall, fail
        self.calls = []

    def count_points_exact(self, collection, kb_id=None):
        self.calls.append(("count", collection, kb_id))
        if self.stall is not None:
            self.stall.wait(5)
        if self.fail:
            raise self.fail
        return self.legacy if kb_id else self.current

    def collection_has_vision_global(self, collection):
        self.calls.append(("global", collection))
        return self.has_global

    def set_vision_quantization(self, collection, mode):
        self.calls.append(("quant", collection, mode))
        return True


def _decide(store, new, old=ON, generation=0):
    return svc._vision_save_decision(store, "t1", "kb1", generation, dict(old), {**old, **new})


# --- the decision ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("change", [
    {"enable_vision_rag": False},
    {"vision_retrieval_id": "m@y"},
    {"vision_quantization": "int8"},
    {"vision_sparse_mode": "bm25"},
    {"vision_sparse_model_id": "sp"},
    {"vision_search_stages": 3},
], ids=["enable", "model-provider-suffix", "quantization", "sparse-mode", "sparse-model", "stages"])
def test_each_v7_input_bumps_on_an_empty_generation(monkeypatch, change):
    monkeypatch.setattr(svc, "_dataset_parse_active", lambda _id: False)
    store = _Store(current=0, legacy=0)
    assert _decide(store, change) == (None, True)


@pytest.mark.parametrize("change", [{"vision_quantization": "int8"}, {"vision_search_stages": 3}])
def test_a_collection_level_change_that_keeps_vision_off_reads_nothing(change):
    """sol r1 F-C: vision off before and after, quantization/stages only: no Qdrant read, no bump, no refusal."""
    store = _Store(current=5, legacy=5)
    assert _decide(store, change, old={**ON, "enable_vision_rag": False}) == (None, False)
    assert store.calls == []


@pytest.mark.parametrize("change", [{"vision_retrieval_id": "n@x"}, {"vision_sparse_mode": "bm25", "vision_sparse_model_id": "sp"}])
def test_a_model_or_sparse_change_while_vision_is_off_is_still_decided(change):
    """sol r2 R2-2: disable, change the model, enable later: old and new would both name the new model then, so the
    non-empty refusal must happen at this save."""
    off = {**ON, "enable_vision_rag": False, "vision_sparse_mode": "bm25" if "vision_sparse_mode" in change else "off"}
    refusal, bump = _decide(_Store(current=3), change, old=off)
    assert bump is False and refusal and "cannot change" in refusal.lower()


def test_no_v7_change_reads_nothing(monkeypatch):
    store = _Store()
    assert _decide(store, {"chunk_token_num": 9}) == (None, False)
    assert store.calls == []


def test_the_counts_name_the_current_generation_and_the_owners_legacy(monkeypatch):
    monkeypatch.setattr(svc, "_dataset_parse_active", lambda _id: False)
    store = _Store()
    _decide(store, {"vision_quantization": "int8"}, generation=4)
    assert sorted(store.calls) == [("count", "ragflow_t1_kb1_g4_vision", None), ("count", "ragflow_t1_vision", "kb1")]


def test_p1_a_provider_suffix_change_on_a_non_empty_dataset_is_refused():
    refusal, bump = _decide(_Store(current=3), {"vision_retrieval_id": "m@y"})
    assert bump is False and "Cannot change vision retrieval model" in refusal


def test_model_change_with_only_legacy_points_is_refused():
    refusal, bump = _decide(_Store(current=0, legacy=2), {"vision_retrieval_id": "n@x"})
    assert bump is False and "2 vision point(s)" in refusal


@pytest.mark.parametrize("current, legacy", [(3, 0), (0, 4)])
def test_s2_a_sparse_change_from_an_active_mode_with_points_is_refused(current, legacy):
    refusal, bump = _decide(_Store(current=current, legacy=legacy), {"vision_sparse_mode": "sentence_transformers"},
                            old={**ON, "vision_sparse_mode": "bm25"})
    assert bump is False and "Vision sparse settings cannot change" in refusal


def test_nf_sparse_off_to_on_with_points_is_in_place():
    store = _Store(current=3)
    assert _decide(store, {"vision_sparse_mode": "bm25"}) == (None, False)
    assert not any(c[0] == "quant" for c in store.calls)


def test_stage_to_three_on_a_populated_collection_without_the_vector_is_refused():
    refusal, bump = _decide(_Store(current=3, has_global=False), {"vision_search_stages": 3})
    assert bump is False and "cannot change to 3" in refusal


def test_stage_to_three_on_a_populated_collection_with_the_vector_is_in_place():
    store = _Store(current=3, has_global=True)
    assert _decide(store, {"vision_search_stages": 3}) == (None, False)
    assert ("global", "ragflow_t1_kb1_vision") in store.calls


def test_quantization_on_a_populated_collection_writes_nothing_under_the_lock():
    """RC-357 (D1.1): the in-place save writes no quantization under the row lock; the converge step C writes it after
    the commit (test_rc357_route.py, pin 1). The store's writer stays on the fake so a call would be recorded."""
    store = _Store(current=3)
    assert _decide(store, {"vision_quantization": "int8"}) == (None, False)
    assert not any(c[0] == "quant" for c in store.calls)
    assert sorted(store.calls) == [("count", "ragflow_t1_kb1_vision", None), ("count", "ragflow_t1_vision", "kb1")]


def test_a_bump_under_a_running_parse_is_refused(monkeypatch):
    monkeypatch.setattr(svc, "_dataset_parse_active", lambda _id: True)
    refusal, bump = _decide(_Store(current=0), {"vision_quantization": "int8"})
    assert bump is False and refusal == svc._VISION_PARSE_ACTIVE


def test_a_count_error_refuses():
    refusal, bump = _decide(_Store(fail=RuntimeError("qdrant 500")), {"vision_quantization": "int8"})
    assert bump is False and "could not be read" in refusal and "qdrant 500" in refusal


def test_a_count_stall_refuses_within_the_deadline_twice_in_a_row(monkeypatch):
    monkeypatch.setattr(svc, "_VISION_STORE_DEADLINE_S", 0.3)
    release = threading.Event()
    try:
        for _ in range(2):
            started = time.monotonic()
            refusal, bump = _decide(_Store(stall=release), {"vision_quantization": "int8"})
            assert bump is False and "within" in refusal
            assert time.monotonic() - started < 1.0
    finally:
        release.set()


# --- only a 404 is "absent" --------------------------------------------------------------------------------------

def _qdrant_conn(count):
    from rag.utils.qdrant_conn import QdrantConnection

    conn = QdrantConnection.__new__(QdrantConnection)
    conn.client = SimpleNamespace(count=count)
    return conn


def test_count_points_exact_reads_404_as_zero_and_raises_otherwise():
    from qdrant_client.http.exceptions import UnexpectedResponse

    def _raise(status):
        def _count(**_k):
            raise UnexpectedResponse(status_code=status, reason_phrase="x", content=b"", headers={})
        return _count

    assert _qdrant_conn(_raise(404)).count_points_exact("c") == 0
    with pytest.raises(UnexpectedResponse):
        _qdrant_conn(_raise(500)).count_points_exact("c")
    seen = {}
    assert _qdrant_conn(lambda **k: seen.update(k) or SimpleNamespace(count=7)).count_points_exact("c", "kb1") == 7
    assert seen["exact"] is True and seen["count_filter"].must[0].key == "kb_id"


def test_drop_vision_collection_is_strict():
    """sol r1 F-A: only a confirmed absence after the delete is success; a 404 delete is "already gone"; any other
    error propagates (never read as dropped)."""
    from qdrant_client.http.exceptions import UnexpectedResponse
    from rag.utils.qdrant_conn import QdrantConnection

    def conn(delete, exists):
        c = QdrantConnection.__new__(QdrantConnection)
        c.client = SimpleNamespace(delete_collection=delete, collection_exists=exists)
        return c

    def raise_status(status):
        def _delete(**_k):
            raise UnexpectedResponse(status_code=status, reason_phrase="x", content=b"", headers={})
        return _delete

    name = "ragflow_t1_kb1_g2_vision"
    assert conn(lambda **_k: True, lambda **_k: False).drop_vision_collection(name) is True
    assert conn(raise_status(404), lambda **_k: False).drop_vision_collection(name) is True
    assert conn(lambda **_k: True, lambda **_k: True).drop_vision_collection(name) is False
    with pytest.raises(UnexpectedResponse):
        conn(raise_status(500), lambda **_k: False).drop_vision_collection(name)

    def exists_down(**_k):
        raise RuntimeError("qdrant down")

    with pytest.raises(RuntimeError):
        conn(lambda **_k: True, exists_down).drop_vision_collection(name)
    with pytest.raises(ValueError):
        conn(lambda **_k: True, lambda **_k: False).drop_vision_collection("ragflow_t1")


# --- the locked save on SQLite: compare-and-set, re-merge, rename + bump -----------------------------------------

@pytest.fixture()
def db(monkeypatch, tmp_path):
    sqlite = SqliteDatabase(str(tmp_path / "rc267_u9.db"))

    def _refuse(*_a, **_k):
        raise AssertionError("test reached the configured database server")

    monkeypatch.setattr(db_models.DB, "connect", _refuse)
    monkeypatch.setattr(peewee.Select, "for_update", lambda self, *_a, **_k: self)
    for module in (knowledgebase_service, common_service, file_service):
        monkeypatch.setattr(module, "DB", sqlite, raising=False)
    models = [Knowledgebase, Tenant, File]
    with sqlite.bind_ctx(models):
        sqlite.create_tables(models)
        Tenant.create(id="t1", name="t", llm_id="", embd_id="", asr_id="", img2txt_id="", rerank_id="", parser_ids="")
        Knowledgebase.create(id="kb1", tenant_id="t1", name="a", embd_id="e", created_by="u", parser_config=dict(ON), vision_generation=2)
        try:
            yield sqlite
        finally:
            sqlite.close()


def _bump_prepare(new_cfg):
    def prepare(row, data):
        data["parser_config"] = {**(row.parser_config or {}), **new_cfg}
        return data, None, int(row.vision_generation)
    return prepare


def test_the_bump_writes_the_config_and_the_next_generation(db):
    rows, refusal, _row = KnowledgebaseService.update_dataset_locked("kb1", {"parser_config": {}}, _bump_prepare({"vision_quantization": "int8"}))
    assert (rows, refusal) == (1, None)
    kb = Knowledgebase.get_by_id("kb1")
    assert kb.vision_generation == 3 and kb.parser_config["vision_quantization"] == "int8"


def test_a_compare_and_set_miss_refuses_and_writes_nothing(db, monkeypatch):
    def prepare(row, data):
        Knowledgebase.update(vision_generation=9).where(Knowledgebase.id == "kb1").execute()  # moved under our feet
        data["parser_config"] = {**row.parser_config, "vision_quantization": "int8"}
        return data, None, int(row.vision_generation)

    rows, refusal, _row = KnowledgebaseService.update_dataset_locked("kb1", {"parser_config": {}}, prepare)
    assert rows == 0 and "changed concurrently" in refusal
    kb = Knowledgebase.get_by_id("kb1")
    assert kb.vision_generation == 2 and "vision_quantization" not in kb.parser_config  # rolled back


def test_a_refusal_writes_nothing(db):
    rows, refusal, _row = KnowledgebaseService.update_dataset_locked("kb1", {"description": "d"}, lambda row, data: (data, "no", None))
    assert (rows, refusal) == (0, "no")
    kb = Knowledgebase.get_by_id("kb1")
    assert kb.vision_generation == 2 and kb.description is None


def test_an_in_place_save_keeps_the_generation(db):
    def prepare(row, data):
        return data, None, None

    rows, refusal, _row = KnowledgebaseService.update_dataset_locked("kb1", {"description": "d"}, prepare)
    assert (rows, refusal) == (1, None) and Knowledgebase.get_by_id("kb1").vision_generation == 2


def test_the_save_refuses_to_nest(db):
    with db.atomic():
        with pytest.raises(RuntimeError, match="outermost"):
            KnowledgebaseService.update_dataset_locked("kb1", {}, lambda row, data: (data, None, None))


def test_a_rename_with_a_schema_change_bumps_in_the_same_transaction(db, monkeypatch):
    monkeypatch.setattr(file_service.FileService, "_dataset_folder_rename_plan", classmethod(lambda cls, t, cur, new: ([], False)))
    monkeypatch.setattr(KnowledgebaseService, "dataset_name_taken_query",
                        classmethod(lambda cls, t, n, exclude_id=None: Knowledgebase.select().where(Knowledgebase.id == "none")))
    rows, refusal = file_service.FileService.update_dataset_and_rename_folders("kb1", {"name": "b", "parser_config": {}}, prepare=_bump_prepare({"vision_quantization": "int8"}))
    assert (rows, refusal) == (1, None)
    kb = Knowledgebase.get_by_id("kb1")
    assert (kb.name, kb.vision_generation, kb.parser_config["vision_quantization"]) == ("b", 3, "int8")


def test_a_taken_name_refuses_before_the_vision_decision(db, monkeypatch):
    """sol r1 F-F: the vision decision can change Qdrant in place (quantization); it runs only after the locked name
    and folder refusals."""
    Knowledgebase.create(id="kb2", tenant_id="t1", name="b", embd_id="e", created_by="u", parser_config={})
    monkeypatch.setattr(KnowledgebaseService, "dataset_name_taken_query",
                        classmethod(lambda cls, t, n, exclude_id=None: Knowledgebase.select().where(Knowledgebase.name == n)))
    called = []
    rows, refusal = file_service.FileService.update_dataset_and_rename_folders(
        "kb1", {"name": "b"}, prepare=lambda row, data: called.append(1) or (data, None, None))
    assert (rows, refusal) == (0, "Dataset name 'b' already exists") and called == []


def test_a_rename_with_a_vision_refusal_writes_nothing(db, monkeypatch):
    rows, refusal = file_service.FileService.update_dataset_and_rename_folders("kb1", {"name": "b"}, prepare=lambda row, data: (data, "refused", None))
    assert (rows, refusal) == (0, "refused")
    assert Knowledgebase.get_by_id("kb1").name == "a"


# --- the route: re-merge on the locked row (P1/P2 under D-D) -------------------------------------------------------

def _route(monkeypatch, store, locked_cfg=None):
    unlocked = SimpleNamespace(id="kb1", tenant_id="t1", name="a", parser_id="naive", pipeline_id="", chunk_num=0, embd_id="e",
                               pagerank=0, parser_config=dict(ON), to_dict=lambda: {"id": "kb1"})
    locked = SimpleNamespace(id="kb1", tenant_id="t1", name="a", parser_config=locked_cfg or dict(ON), vision_generation=0)
    written = []

    def update_dataset_locked(kb_id, data, prepare):
        data, refusal, bump_from = prepare(locked, dict(data))
        if refusal:
            return 0, refusal, locked
        written.append((data, bump_from))
        return 1, None, locked

    monkeypatch.setattr(svc.KnowledgebaseService, "get_kb_by_id", lambda *_a, **_k: [unlocked])
    monkeypatch.setattr(svc.KnowledgebaseService, "get_or_none", lambda **_k: unlocked)
    monkeypatch.setattr(svc.KnowledgebaseService, "update_dataset_locked", update_dataset_locked)
    monkeypatch.setattr(svc.KnowledgebaseService, "get_by_id", lambda _id: (True, unlocked))
    monkeypatch.setattr(svc, "_verify_vision_retrieval_selection", lambda *_a, **_k: None)
    monkeypatch.setattr(svc, "_propagate_vision_settings_to_unparsed_documents", lambda *_a, **_k: None)
    monkeypatch.setattr(svc.Connector2KbService, "link_connectors", lambda *_a, **_k: [])
    monkeypatch.setattr(svc, "_dataset_parse_active", lambda _id: False)
    monkeypatch.setattr(svc, "ensure_tenant_model_id_for_params", lambda _tenant, req: req)
    monkeypatch.setattr(svc.settings, "docStoreConn", store, raising=False)
    return written


@pytest.mark.asyncio
@pytest.mark.parametrize("current, refused", [(3, True), (0, False)])
async def test_pagerank_reaches_the_chunks_only_after_the_save(monkeypatch, current, refused):
    """sol r1 F-E: the vision refusals run inside the save, so the PageRank doc-store write must follow it; a refused
    update changes no store (F-SET-9)."""
    updates = []
    store = _Store(current=current)
    store.update = lambda *a, **k: updates.append(a) or True
    written = _route(monkeypatch, store)
    ok, _ = await svc.update_dataset("t1", "kb1", {"pagerank": 5, "parser_config": {"vision_retrieval_id": "n@x"}})
    assert ok is (not refused)
    assert (updates == []) is refused and (written == []) is refused


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["raises", "false"])
async def test_a_failed_pagerank_store_write_restores_the_row_so_a_retry_reaches_the_store(monkeypatch, failure):
    """sol r2 R2-1: the store write follows the save; when it fails, the row's PageRank is put back (a retry of the same
    request is then a change again) and the save reports the failure."""
    store = _Store(current=0)

    def _update(*_a, **_k):
        if failure == "raises":
            raise RuntimeError("es down")
        return False

    store.update = _update
    _route(monkeypatch, store)
    restored = []
    monkeypatch.setattr(svc.KnowledgebaseService, "update_by_id", lambda kb_id, data: restored.append((kb_id, data)) or 1)
    ok, message = await svc.update_dataset("t1", "kb1", {"pagerank": 5})
    assert ok is False and "was not applied" in message
    assert restored == [("kb1", {"pagerank": 0})]

@pytest.mark.asyncio
async def test_a_dd_patch_between_the_route_read_and_the_save_survives(monkeypatch):
    """The route merged the request onto its unlocked read; a D-D patch commits a key before the save. The save
    merges the request again onto the locked row, so the patched key survives (no full-config write-back)."""
    unlocked = SimpleNamespace(id="kb1", tenant_id="t1", name="a", parser_id="naive", pipeline_id="", chunk_num=0, embd_id="e",
                               pagerank=0, parser_config=dict(ON), to_dict=lambda: {"id": "kb1"})
    locked = SimpleNamespace(id="kb1", tenant_id="t1", name="a", parser_config={**ON, "metadata": {"patched": True}}, vision_generation=0)
    written = []

    def update_dataset_locked(kb_id, data, prepare):
        data, refusal, bump_from = prepare(locked, dict(data))
        written.append((data, bump_from))
        return (0, refusal, locked) if refusal else (1, None, locked)

    monkeypatch.setattr(svc.KnowledgebaseService, "get_kb_by_id", lambda *_a, **_k: [unlocked])
    monkeypatch.setattr(svc.KnowledgebaseService, "get_or_none", lambda **_k: unlocked)
    monkeypatch.setattr(svc.KnowledgebaseService, "update_dataset_locked", update_dataset_locked)
    monkeypatch.setattr(svc.KnowledgebaseService, "get_by_id", lambda _id: (True, unlocked))
    monkeypatch.setattr(svc, "_verify_vision_retrieval_selection", lambda *_a, **_k: None)
    monkeypatch.setattr(svc, "_propagate_vision_settings_to_unparsed_documents", lambda *_a, **_k: None)
    monkeypatch.setattr(svc.Connector2KbService, "link_connectors", lambda *_a, **_k: [])
    monkeypatch.setattr(svc, "_dataset_parse_active", lambda _id: False)
    store = _Store(current=0)
    monkeypatch.setattr(svc.settings, "docStoreConn", store, raising=False)
    # A team member saves (caller tenant "member"); the collections are the OWNER's (RC-247 D-4).
    ok, _ = await svc.update_dataset("member", "kb1", {"parser_config": {"vision_quantization": "int8"}})
    assert ok is True
    (data, bump_from), = written
    assert data["parser_config"]["metadata"] == {"patched": True}
    assert data["parser_config"]["vision_quantization"] == "int8" and bump_from == 0
    assert sorted(store.calls) == [("count", "ragflow_t1_kb1_vision", None), ("count", "ragflow_t1_vision", "kb1")]
