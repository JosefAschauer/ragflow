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
    def __init__(self, fail=None, points=0, exists=True, global_vector=False):
        self.calls = []
        self.fail = fail or set()
        self.points = points
        self.exists = exists
        self.global_vector = global_vector

    def vision_collection_state(self, collection):
        # RC-247 (invariant 262): the strict read the store steps use before a drop.
        self.calls.append(("state", collection))
        if "state" in self.fail:
            raise RuntimeError("qdrant down")
        return {"global_vector": self.global_vector, "points": self.points} if self.exists else None

    def delete_sparse_vectors_by_kb(self, collection, kb_id):
        self.calls.append(("sparse", collection))
        if "sparse" in self.fail:
            raise RuntimeError("qdrant down")
        return 1

    def set_vision_quantization(self, collection, mode):
        self.calls.append(("quant", collection, mode))
        if "quant" in self.fail:
            raise RuntimeError("qdrant down")
        return True

    def drop_vision_idx_if_empty(self, collection):
        self.calls.append(("drop", collection))
        if self.points:
            raise ValueError(f"vision collection {collection} still holds {self.points} point(s)")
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

    def get_or_none(**kwargs):
        if "name" in kwargs:
            return SimpleNamespace(id="other") if name_taken else None
        return kb

    monkeypatch.setattr(svc.KnowledgebaseService, "get_or_none", get_or_none)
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


# ---- F-SET-16: a failed store step refuses the update ----

@pytest.mark.asyncio
@pytest.mark.parametrize("failing,change", [("sparse", {"vision_sparse_mode": "sentence_transformers"}),
                                            ("quant", {"vision_quantization": "int8"})])
async def test_a_failed_store_step_refuses_and_saves_nothing(monkeypatch, failing, change):
    svc = _dataset_service(monkeypatch)
    store, written = _Store(fail={failing}), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION)), store, written)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": dict(change)})
    assert ok is False and "qdrant down" in message
    assert written == []


@pytest.mark.asyncio
async def test_successful_store_steps_then_the_row_write(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written = _Store(), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION)), store, written)
    ok, _ = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": {"vision_sparse_mode": "sentence_transformers", "vision_quantization": "int8"}})
    assert ok is True
    # The reversible quantization change runs before the irreversible sparse wipe.
    assert [c[0] for c in store.calls] == ["quant", "sparse", "sparse"]
    assert written and written[0]["parser_config"]["vision_quantization"] == "int8"


@pytest.mark.asyncio
async def test_a_failing_quantization_step_loses_no_sparse_vector(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written = _Store(fail={"quant"}), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION)), store, written)
    ok, _ = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": {"vision_sparse_mode": "sentence_transformers", "vision_quantization": "int8"}})
    assert ok is False
    assert [c[0] for c in store.calls] == ["quant"] and written == []


@pytest.mark.asyncio
async def test_an_empty_dataset_under_a_running_parse_is_not_reset(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written = _Store(), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION), chunk_num=0), store, written)
    monkeypatch.setattr(svc.DocumentService, "query", lambda **k: [object()] if k.get("run") == svc.TaskStatus.RUNNING else [], raising=False)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": {"vision_retrieval_id": "other@x"}})
    assert ok is False and "being parsed" in message
    assert store.calls == [] and written == []


# ---- F-SET-17: an empty dataset's stale per-KB collection is reset; a populated one refuses ----

@pytest.mark.asyncio
async def test_empty_dataset_vision_change_resets_its_own_collection(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written = _Store(), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION), chunk_num=0), store, written)
    ok, _ = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": {"vision_retrieval_id": "other@x"}})
    assert ok is True
    name = svc.vision_index_name("tenant-1", "kb-1")
    assert store.calls == [("state", name), ("drop", name)]


@pytest.mark.asyncio
async def test_empty_dataset_with_leftover_points_refuses(monkeypatch):
    svc = _dataset_service(monkeypatch)
    store, written = _Store(points=5), []
    _update_stubs(monkeypatch, svc, _kb(dict(VISION), chunk_num=0), store, written)
    ok, message = await svc.update_dataset("tenant-1", "kb-1", {"parser_config": {"vision_retrieval_id": "other@x"}})
    assert ok is False and "still holds 5 point(s)" in message
    assert written == []


def test_vision_schema_match_compares_vector_sizes():
    from rag.utils.qdrant_conn import QdrantConnection, VISION_DENSE_VECTOR_NAME, VISION_LATE_VECTOR_NAME

    conn = object.__new__(QdrantConnection)
    vec = SimpleNamespace(size=128, multivector_config=object())
    info = SimpleNamespace(config=SimpleNamespace(params=SimpleNamespace(vectors={VISION_DENSE_VECTOR_NAME: vec, VISION_LATE_VECTOR_NAME: vec})))
    conn.client = SimpleNamespace(get_collection=lambda _name: info)
    assert conn._vision_schema_matches("c", dense_vector_size=128, late_vector_size=128) is True
    assert conn._vision_schema_matches("c", dense_vector_size=2048, late_vector_size=2048) is False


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
