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
"""RC-267 U6 (invariant 291): API readers and deleters name the dataset's current vision generation.

Cells: each carrier with a generation (current + legacy), with ``None`` (row gone: legacy only); the search map
(each dataset its own generation, a gone row has no per-KB name, a read error propagates); the storage GC; the visual
graph loader; the restitch script path; and every API caller passing ``generation=`` from a strict read."""

import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from api.db.services import document_service
from api.db.services.document_service import DocumentService
from api.db.services.knowledgebase_service import KnowledgebaseService

_ROOT = Path(__file__).resolve().parents[5]
_PER_KB_G2 = "ragflow_t1_kb1_g2_vision"
_PER_KB_G0 = "ragflow_t1_kb1_vision"
_LEGACY = "ragflow_t1_vision"


class _Store:
    """Every per-KB name and the legacy name exist; each call is recorded as (op, collection, kb)."""

    def __init__(self):
        self.calls = []

    def index_exist(self, name, _kb=None):
        self.calls.append(("exist", name))
        return True

    def index_exist_strict(self, name, _kb=None):  # invariant 318 (C3-F5): F22, F25/F26 probe strictly
        self.calls.append(("exist", name))
        return True

    def delete(self, condition, name, kb):
        self.calls.append(("delete", name, kb))
        return 1

    def update(self, condition, value, name, kb):
        self.calls.append(("update", name, kb))
        return True

    def search(self, *args):
        self.calls.append(("search", args[7]))
        return []

    def get_fields(self, res, fields):
        return {}

    def touched(self):
        return [c[1] for c in self.calls if c[0] != "exist"]


@pytest.fixture
def store(monkeypatch):
    s = _Store()
    monkeypatch.setattr(document_service.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(document_service.settings, "docStoreConn", s, raising=False)
    return s


def test_names_follow_the_generation():
    assert DocumentService._vision_collection_names("t1", "kb1", generation=2) == [_PER_KB_G2, _LEGACY]
    assert DocumentService._vision_collection_names("t1", "kb1", generation=0) == [_PER_KB_G0, _LEGACY]


@pytest.mark.parametrize("call", [
    lambda: DocumentService._vision_collection_names("t1", "kb1"),
    lambda: DocumentService.delete_vision_points_by_doc_id("d1", "t1", "kb1"),
    lambda: DocumentService.update_vision_doc_availability("d1", "t1", "kb1", 0),
    lambda: DocumentService.delete_vision_regions_by_chunk_ids("t1", "kb1", ["c1"]),
    lambda: DocumentService.update_vision_regions_availability("t1", "kb1", ["c1"], 0),
    lambda: DocumentService.delete_chunk_images(SimpleNamespace(id="d1", kb_id="kb1"), "t1"),
], ids=["N4", "N5", "N6", "N7", "N8", "N10"])
def test_u12_each_carrier_without_a_generation_fails_closed(call):
    # The real module, not a whole-module stub: a missed caller fails loudly instead of naming generation 0.
    with pytest.raises(TypeError, match="generation"):
        call()


def test_u12_a_dataset_name_without_a_generation_fails_closed():
    from rag.utils.vision_rag import vision_index_name

    with pytest.raises(ValueError):
        vision_index_name("t1", "kb1")
    with pytest.raises(ValueError):
        vision_index_name("t1", "")
    assert vision_index_name("t1") == _LEGACY


def test_names_with_the_row_gone_are_legacy_only():
    assert DocumentService._vision_collection_names("t1", "kb1", generation=None) == [_LEGACY]


def test_names_without_a_dataset_id_are_legacy_only():
    assert DocumentService._vision_collection_names("t1", "", generation=2) == [_LEGACY]


@pytest.mark.parametrize("call", [
    lambda g: DocumentService.delete_vision_points_by_doc_id("d1", "t1", "kb1", generation=g),
    lambda g: DocumentService.update_vision_doc_availability("d1", "t1", "kb1", 0, generation=g),
    lambda g: DocumentService.delete_vision_regions_by_chunk_ids("t1", "kb1", ["c1"], generation=g),
    lambda g: DocumentService.update_vision_regions_availability("t1", "kb1", ["c1"], 0, generation=g),
    lambda g: DocumentService.delete_chunk_images(SimpleNamespace(id="d1", kb_id="kb1"), "t1", generation=g),
], ids=["N5-delete-doc", "N6-doc-availability", "N7-delete-regions", "N8-region-availability", "N10-chunk-images"])
def test_each_carrier_acts_on_its_generation_and_legacy(store, monkeypatch, call):
    monkeypatch.setattr(document_service.search, "index_name", lambda t: "text-index")
    monkeypatch.setattr(DocumentService, "_delete_image_objects", classmethod(lambda cls, ids: None))
    call(2)
    touched = [name for name in store.touched() if name != "text-index"]
    assert _PER_KB_G2 in touched and _LEGACY in touched
    assert _PER_KB_G0 not in touched


@pytest.mark.parametrize("call", [
    lambda: DocumentService.delete_vision_points_by_doc_id("d1", "t1", "kb1", generation=None),
    lambda: DocumentService.delete_chunk_images(SimpleNamespace(id="d1", kb_id="kb1"), "t1", generation=None),
], ids=["N5", "N10"])
def test_a_gone_dataset_touches_legacy_only(store, monkeypatch, call):
    monkeypatch.setattr(document_service.search, "index_name", lambda t: "text-index")
    monkeypatch.setattr(DocumentService, "_delete_image_objects", classmethod(lambda cls, ids: None))
    call()
    assert {name for name in store.touched() if name != "text-index"} == {_LEGACY}


# --- search map (N12, N21, N22) ---------------------------------------------------------------------------------

def test_search_names_each_dataset_with_its_own_generation(monkeypatch):
    from rag.nlp.search import Dealer

    monkeypatch.setattr(KnowledgebaseService, "get_vision_generations", classmethod(lambda cls, ids: {"kbA": 0, "kbB": 3}))
    assert Dealer._vision_collection_names(["t1"], ["kbA", "kbB", "kbGone"]) == [
        "ragflow_t1_kbA_vision", "ragflow_t1_kbB_g3_vision", "ragflow_t1_vision",
    ]


def test_search_lets_a_read_error_propagate(monkeypatch):
    from rag.nlp.search import Dealer

    def _down(cls, ids):
        raise RuntimeError("mysql down")

    monkeypatch.setattr(KnowledgebaseService, "get_vision_generations", classmethod(_down))
    with pytest.raises(RuntimeError, match="mysql down"):
        Dealer._vision_collection_names(["t1"], ["kbA"])


# --- storage GC (N11) -------------------------------------------------------------------------------------------

def test_gc_names_the_current_generation(monkeypatch):
    from api.db.services import storage_artifact_gc as gc

    monkeypatch.setattr(KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, kb: 5))
    assert gc._vision_collection_names("t1", "kb1") == ["ragflow_t1_kb1_g5_vision", _LEGACY]
    monkeypatch.setattr(KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, kb: None))
    assert gc._vision_collection_names("t1", "kb1") == [_LEGACY]


def test_gc_stops_on_a_read_error(monkeypatch):
    from api.db.services import storage_artifact_gc as gc

    def _down(cls, kb):
        raise RuntimeError("mysql down")

    monkeypatch.setattr(KnowledgebaseService, "get_vision_generation", classmethod(_down))
    with pytest.raises(RuntimeError):
        gc._vision_collection_names("t1", "kb1")


# --- visual graph (N14) -----------------------------------------------------------------------------------------

def test_visual_graph_loads_the_current_generation(monkeypatch):
    from common import settings
    from rag import visual_graph

    asked = []

    class _Client:
        def collection_exists(self, name):
            asked.append(name)
            return name == "ragflow_t1_kb1_g4_vision"

        def scroll(self, **kwargs):
            return [], None

    monkeypatch.setattr(settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, kb: 4))
    _client, used, legacy, points = visual_graph._load_vision_points(SimpleNamespace(client=_Client()), "t1", "kb1", lambda *a: None)
    assert used == "ragflow_t1_kb1_g4_vision" and legacy == _LEGACY and asked == ["ragflow_t1_kb1_g4_vision"]


def test_visual_graph_refuses_a_gone_dataset(monkeypatch):
    from common import settings
    from rag import visual_graph

    monkeypatch.setattr(settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, kb: None))
    with pytest.raises(RuntimeError, match="not found"):
        visual_graph._load_vision_points(SimpleNamespace(client=object()), "t1", "kb1", lambda *a: None)


# --- restitch (N20) ---------------------------------------------------------------------------------------------

def test_restitch_reads_the_current_generation(monkeypatch):
    from common import settings
    from rag.svr.task_executor_refactor import artifact_enrichment as ae

    asked = []

    async def _pass(fn, *a, **k):
        return fn(*a, **k)

    monkeypatch.setattr(ae, "thread_pool_exec", _pass)
    monkeypatch.setattr(ae.search, "index_name", lambda t: "text-index")
    monkeypatch.setattr(KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, kb: 6))
    monkeypatch.setattr(settings, "docStoreConn", SimpleNamespace(index_exist=lambda name, kb: asked.append(name) or False), raising=False)
    asyncio.run(ae.restitch_group_displays(tenant_id="t1", kb_id="kb1", doc_id="d1", commit=False))
    assert asked == ["text-index", "ragflow_t1_kb1_g6_vision"]


# --- API callers pass generation= from a strict read ------------------------------------------------------------

_CARRIERS = {
    "delete_vision_points_by_doc_id", "update_vision_doc_availability", "delete_vision_regions_by_chunk_ids",
    "update_vision_regions_availability", "delete_chunk_images",
}
# (file, enclosing function) -> number of carrier calls in it.
_API_CALLERS = {
    ("api/apps/canvas_app.py", "rerun"): 1,
    ("api/apps/restful_apis/agent_api.py", "rerun_agent"): 1,
    ("api/apps/restful_apis/chunk_api.py", "_delete_document_indexes_for_reparse"): 1,
    ("api/apps/restful_apis/chunk_api.py", "rm_chunk"): 3,
    ("api/apps/restful_apis/chunk_api.py", "update_chunk"): 1,
    ("api/apps/restful_apis/chunk_api.py", "_switch_sync"): 1,
    ("api/apps/restful_apis/document_api.py", "_delete_document_indexes_for_reparse"): 1,
    ("api/apps/services/document_api_service.py", "reset_document_for_reparse"): 2,
    ("api/apps/services/document_api_service.py", "apply_document_availability_to_stores"): 1,
    ("api/db/services/document_service.py", "_purge_document_chunks"): 2,
}


def _strict_sources(fn):
    """Names bound from ``KnowledgebaseService.get_vision_generation(...)`` inside ``fn``."""
    names = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and ast.unparse(node.value.func) == "KnowledgebaseService.get_vision_generation":
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
    return names


def _carrier_calls(fn):
    return [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _CARRIERS]


@pytest.mark.parametrize("site", sorted(_API_CALLERS), ids=lambda s: f"{s[0]}:{s[1]}")
def test_api_callers_pass_a_strictly_read_generation(site):
    path, name = site
    tree = ast.parse((_ROOT / path).read_text(encoding="utf-8"))
    fns = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
    assert len(fns) == 1, f"{path}:{name}"
    fn = fns[0]
    calls = _carrier_calls(fn)
    assert len(calls) == _API_CALLERS[site]
    strict = _strict_sources(fn)
    for call in calls:
        kw = {k.arg: k.value for k in call.keywords}
        assert "generation" in kw, f"{path}:{name}:{call.lineno} passes no generation"
        value = kw["generation"]
        direct = isinstance(value, ast.Call) and ast.unparse(value.func) == "KnowledgebaseService.get_vision_generation"
        bound = isinstance(value, ast.Name) and value.id in strict
        assert direct or bound, f"{path}:{name}:{call.lineno} generation is not a strict read"


# --- U10: the script enumerator filter and the navigation backfill re-check ---------------------------------------

def test_current_vision_collections_keeps_legacy_and_each_datasets_current_generation(monkeypatch):
    t, a, b, gone = "0" * 32, "a" * 32, "b" * 32, "c" * 32
    monkeypatch.setattr(KnowledgebaseService, "get_vision_generations", classmethod(lambda cls, ids: {a: 0, b: 2}))
    names = [f"ragflow_{t}_vision", f"ragflow_{t}_{a}_vision", f"ragflow_{t}_{a}_g1_vision", f"ragflow_{t}_{b}_vision",
             f"ragflow_{t}_{b}_g2_vision", f"ragflow_{t}_{gone}_vision", "ragflow_x_y_vision"]
    assert KnowledgebaseService.current_vision_collections(names) == [
        f"ragflow_{t}_vision", f"ragflow_{t}_{a}_vision", f"ragflow_{t}_{b}_g2_vision"]


def test_navigation_backfill_reads_the_generation_before_the_scan_and_compares_before_the_writes():
    tree = ast.parse((_ROOT / "scripts/backfill_navigation_kind.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef)
              and any(isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "set_payload_fields" for c in ast.walk(n)))
    lines = {}
    for node in ast.walk(fn):
        text = ast.unparse(node) if isinstance(node, (ast.Assign, ast.Call, ast.Compare)) else ""
        if isinstance(node, ast.Assign) and text.startswith("scanned_generation = KnowledgebaseService.get_vision_generation"):
            lines["read"] = node.lineno
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "_vision_collection_names":
            lines["scan"] = node.lineno
        elif isinstance(node, ast.Compare) and text == "KnowledgebaseService.get_vision_generation(kb.id) != scanned_generation":
            lines["recheck"] = node.lineno
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "set_payload_fields":
            lines["write"] = min(lines.get("write", node.lineno), node.lineno)
    assert lines["read"] < lines["scan"] < lines["recheck"] < lines["write"], lines
