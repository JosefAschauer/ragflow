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
"""Invariant 204 (RC-27, 2026-10-25): doc-metadata reads never create a collection, and a dataset list that spans
tenants reads every tenant's collection.

Cells follow docs/develop/audits/prodbug_round4_20261025/enum_RC27.md (A1-A2, B1-B4, C1-C2)."""

from types import SimpleNamespace

import pytest

from api.db.db_models import DB, Knowledgebase
from api.db.services import doc_metadata_service
from api.db.services.doc_metadata_service import DocMetadataService
from common import settings

pytestmark = pytest.mark.p1

_KB_TENANT = {"kb-a1": "tenant-a", "kb-a2": "tenant-a", "kb-b1": "tenant-b"}


def _index(tenant_id):
    return f"ragflow_doc_meta_{tenant_id}"


class _TenantStore:
    """One doc-meta collection per tenant, ES-shaped results; records every search and create."""

    def __init__(self, rows_by_tenant):
        self.rows = {_index(t): rows for t, rows in rows_by_tenant.items()}
        self.searches = []
        self.created = []
        self.gets = []
        self.get_error = None

    def index_exist(self, index_name, _kb_id):
        return index_name in self.rows

    def get(self, doc_id, index_name, _kb_ids):
        self.gets.append(index_name)
        if self.get_error:
            raise self.get_error
        if index_name not in self.rows:  # the connector contract: a missing collection is None (Qdrant since inv 204)
            return None
        return next(({"meta_fields": r["meta"]} for r in self.rows[index_name] if r["id"] == doc_id), None)

    def create_doc_meta_idx(self, index_name):
        self.created.append(index_name)
        self.rows.setdefault(index_name, [])
        return True

    def search(self, select_fields, highlight_fields, condition, match_expressions, order_by, offset, limit,
               index_names, knowledgebase_ids, agg_fields=None, rank_feature=None):
        self.searches.append((index_names, list(knowledgebase_ids)))
        kbs = condition.get("kb_id")
        kbs = set(kbs if isinstance(kbs, list) else [kbs])
        ids = set(condition.get("id") or [])
        docs = [r for r in self.rows.get(index_names, []) if r["kb_id"] in kbs and (not ids or r["id"] in ids)]
        page = docs[offset: offset + limit]
        return {"hits": {"hits": [{"_id": r["id"], "_source": {"meta_fields": r["meta"]}} for r in page],
                         "total": {"value": len(docs)}}}


def _row(doc_id, kb_id, author):
    return {"id": doc_id, "kb_id": kb_id, "meta": {"author": author}}


@pytest.fixture
def store_for(monkeypatch):
    monkeypatch.setattr(DB, "connect", lambda *args, **kwargs: None)
    monkeypatch.setattr(DB, "close", lambda *args, **kwargs: None)
    monkeypatch.setattr(settings, "DOC_ENGINE_INFINITY", False)
    monkeypatch.setattr(settings, "DOC_ENGINE_GAUSSDB", False)
    def get_by_id(kb_id):  # peewee's: an unknown id raises
        if kb_id not in _KB_TENANT:
            raise Knowledgebase.DoesNotExist(kb_id)
        return SimpleNamespace(id=kb_id, tenant_id=_KB_TENANT[kb_id])

    monkeypatch.setattr(Knowledgebase, "get_by_id", get_by_id)

    def make(rows_by_tenant):
        store = _TenantStore(rows_by_tenant)
        monkeypatch.setattr(settings, "docStoreConn", store)
        return store

    return make


# ---- R1: a read never creates the collection ----

def test_a1_missing_collection_reads_empty_without_creating(store_for):
    store = store_for({})
    assert DocMetadataService.get_metadata_for_documents(["d1"], "kb-a1") == {}
    assert store.created == [] and store.searches == []


def test_a2_present_collection_is_searched(store_for):
    store = store_for({"tenant-a": [_row("d1", "kb-a1", "alice")]})
    assert DocMetadataService.get_metadata_for_documents(["d1"], "kb-a1") == {"d1": {"author": "alice"}}
    assert store.searches == [(_index("tenant-a"), ["kb-a1"])]


def test_a3_unknown_kb_reads_empty_without_creating(store_for):
    store = store_for({"tenant-a": [_row("d1", "kb-a1", "alice")]})
    assert DocMetadataService.get_metadata_for_documents(["d1"], "kb-gone") == {}
    assert DocMetadataService._search_metadata("kb-gone") == []
    assert store.created == [] and store.searches == []


# ---- R4: a per-document read on a tenant without a collection ----

class _DocQuery:
    def __init__(self, tenant_id):
        self.row = SimpleNamespace(knowledgebase=SimpleNamespace(tenant_id=tenant_id))

    def join(self, *_a, **_kw):
        return self

    def where(self, *_a, **_kw):
        return self

    def first(self):
        return self.row


def test_d1_document_read_without_a_collection_is_no_metadata(store_for, monkeypatch):
    store = store_for({"tenant-b": [_row("d9", "kb-b1", "carol")]})
    monkeypatch.setattr(doc_metadata_service.Document, "select", lambda *_a, **_kw: _DocQuery("tenant-a"))
    assert DocMetadataService.get_document_metadata_or_raise("d1") == {}
    assert store.gets == [_index("tenant-a")]  # no separate existence probe: it swallowed store errors (review r2 #1)


def test_d3_a_store_error_still_raises(store_for, monkeypatch):
    """invariant 162's contract for `_or_raise`: "metadata unreadable" is an error, not "no metadata"."""
    store = store_for({"tenant-b": [_row("d9", "kb-b1", "carol")]})
    store.get_error = RuntimeError("503 Service Unavailable")
    monkeypatch.setattr(doc_metadata_service.Document, "select", lambda *_a, **_kw: _DocQuery("tenant-b"))
    with pytest.raises(RuntimeError, match="503"):
        DocMetadataService.get_document_metadata_or_raise("d9")


def test_d2_document_read_with_a_collection_reads_it(store_for, monkeypatch):
    store = store_for({"tenant-b": [_row("d9", "kb-b1", "carol")]})
    monkeypatch.setattr(doc_metadata_service.Document, "select", lambda *_a, **_kw: _DocQuery("tenant-b"))
    assert DocMetadataService.get_document_metadata_or_raise("d9") == {"author": "carol"}
    assert store.gets == [_index("tenant-b")]


# ---- R2: get_flatted_meta_by_kbs reads every tenant ----

def test_b1_one_tenant_runs_one_search_over_all_its_kbs(store_for):
    store = store_for({"tenant-a": [_row("d1", "kb-a1", "alice"), _row("d2", "kb-a2", "bob")]})
    meta = DocMetadataService.get_flatted_meta_by_kbs(["kb-a1", "kb-a2"])
    assert meta == {"author": {"alice": ["d1"], "bob": ["d2"]}}
    assert store.searches == [(_index("tenant-a"), ["kb-a1", "kb-a2"])]


def test_b2_two_tenants_are_merged_each_from_its_own_collection(store_for):
    store = store_for({"tenant-a": [_row("d1", "kb-a1", "alice")], "tenant-b": [_row("d9", "kb-b1", "alice")]})
    meta = DocMetadataService.get_flatted_meta_by_kbs(["kb-a1", "kb-b1"])
    assert sorted(meta["author"]["alice"]) == ["d1", "d9"]
    assert sorted(store.searches) == [(_index("tenant-a"), ["kb-a1"]), (_index("tenant-b"), ["kb-b1"])]


def test_b3_a_tenant_without_a_collection_does_not_hide_the_others(store_for):
    store = store_for({"tenant-b": [_row("d9", "kb-b1", "carol")]})
    assert DocMetadataService.get_flatted_meta_by_kbs(["kb-a1", "kb-b1"]) == {"author": {"carol": ["d9"]}}
    assert store.created == []


def test_b4_an_unknown_kb_is_skipped(store_for):
    store_for({"tenant-b": [_row("d9", "kb-b1", "carol")]})
    assert DocMetadataService.get_flatted_meta_by_kbs(["kb-gone", "kb-b1"]) == {"author": {"carol": ["d9"]}}


# ---- R3: the push-down does not answer for one tenant of several ----

def test_c1_pushdown_over_two_tenants_falls_back(store_for):
    store_for({"tenant-b": [_row("d9", "kb-b1", "carol")]})
    filters = [{"key": "author", "op": "=", "value": "carol"}]
    assert DocMetadataService.filter_doc_ids_by_meta_pushdown(["kb-a1", "kb-b1"], filters) is None


def test_c2_pushdown_one_tenant_without_a_collection_matches_nothing(store_for):
    store_for({})
    filters = [{"key": "author", "op": "=", "value": "carol"}]
    assert DocMetadataService.filter_doc_ids_by_meta_pushdown(["kb-a1", "kb-a2"], filters) == []


def test_c3_pushdown_skips_an_unknown_kb(store_for):
    store_for({})
    filters = [{"key": "author", "op": "=", "value": "carol"}]
    assert DocMetadataService.filter_doc_ids_by_meta_pushdown(["kb-gone", "kb-a1"], filters) == []
