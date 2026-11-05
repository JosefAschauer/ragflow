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
"""Invariant 230 (R18, design_RC12d_core.md C4): KB-wide compiled expansion reads the dataset rows of the KB's
published templates and the document rows of every other template, loads dataset-row chunks through the KB, and
alternates the EMITTED chunks of the two partitions. Document queries are unchanged.

The fake store honours list filters, scalar equality, ``id`` lists and ``must_not`` (each key rejects on match), and
returns ONLY the requested fields, so ``scope_kwd`` reaches the loader choice only because the projection asks for it.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import common.settings  # noqa: F401  (resolves the settings/redis import cycle first)
from common import settings
from api.db.services.knowledgebase_service import KnowledgebaseService
from rag.advanced_rag.harness.tools import compiled_expansion as ce
from rag.nlp import search as nlp_search
from rag.utils.qdrant_conn import QdrantConnection

KB = "kb1"
TENANT = "tenant1"
KIND = "knowledge_graph"


# ---- fake store ---------------------------------------------------------------------------------------------------


def _value_matches(have, want) -> bool:
    wants = want if isinstance(want, list) else [want]
    if isinstance(have, list):
        return bool(set(map(str, have)) & set(map(str, wants)))
    return have is not None and str(have) in set(map(str, wants))


class FakeStore:
    def __init__(self, rows):
        self.rows = [dict(r) for r in rows]
        self.searches: list[dict] = []
        self.id_loads: list[list[str]] = []

    def _match(self, row, cond) -> bool:
        for key, want in cond.items():
            if key == "must_not":
                for sub_key, sub_want in want.items():
                    if _value_matches(row.get(sub_key), sub_want):
                        return False
                continue
            if not _value_matches(row.get(key), want):
                return False
        return True

    def search(self, fields, _hl, cond, exprs, _order, offset, limit, _idx, kb_ids):
        self.searches.append(dict(cond))
        if "id" in cond:
            self.id_loads.append(list(cond["id"]))
        hits = [r for r in self.rows if r.get("kb_id") in kb_ids and self._match(r, cond)]
        if exprs:
            # Text/vector seeds: only rows marked as query hits.
            hits = [r for r in hits if r.get("_seed")]
        return [{f: r[f] for f in fields if f in r} | {"__id": r["id"]} for r in hits[offset : offset + limit]]

    def get_fields(self, res, fields):
        return {r["__id"]: {f: r[f] for f in fields if f in r} for r in res}

    def structure_searches(self):
        return [c for c in self.searches if "knowledge_graph_kwd" in c]


def _graph(prefix: str, *, template: str, scope: str | None, doc_id: str, chunks: list[str]) -> list[dict]:
    """seed entity --relation--> neighbour entity whose source chunks are ``chunks``."""
    base = {"kb_id": KB, "compilation_template_ids": [template], "compilation_template_kind_kwd": KIND, "doc_id": doc_id}
    if scope is not None:
        base["scope_kwd"] = scope
    seed, nb = f"{prefix}seed", f"{prefix}nb"
    return [
        {**base, "id": f"{prefix}-e1", "knowledge_graph_kwd": "entity", "name_kwd": seed, "_seed": True,
         "content_with_weight": json.dumps({"name": seed}), "source_chunk_ids": []},
        {**base, "id": f"{prefix}-r1", "knowledge_graph_kwd": "relation", "from_entity_kwd": seed, "to_entity_kwd": nb,
         "content_with_weight": "{}"},
        {**base, "id": f"{prefix}-e2", "knowledge_graph_kwd": "entity", "name_kwd": nb,
         "content_with_weight": json.dumps({"name": nb}), "source_chunk_ids": list(chunks)},
    ]


def _chunk(cid: str, doc_id: str) -> dict:
    return {"id": cid, "kb_id": KB, "doc_id": doc_id, "docnm_kwd": f"{doc_id}.pdf", "content_with_weight": f"text {cid}"}


DOCS = {"d1", "d2", "d3"}


def _tools():
    return SimpleNamespace(embed_mdl=None, _resolve_doc_tenant=lambda doc_id: (KB, TENANT) if doc_id in DOCS else None)


@pytest.fixture
def env(monkeypatch):
    """Install a store and a published set; record loader calls."""
    state = SimpleNamespace(published=[], published_reads=0, kb_loads=[], doc_loads=[])

    def _published(kb_id):
        state.published_reads += 1
        return [{"template_id": t, "compile_kwd": "ck", "kind": KIND} for t in state.published]

    monkeypatch.setattr(KnowledgebaseService, "get_structure_published", staticmethod(_published))
    real_kb, real_doc = ce._load_chunks_for_kb, ce._load_chunks_for_doc

    async def _kb(kb_id, tenant_id, chunk_ids):
        state.kb_loads.append(list(chunk_ids))
        return await real_kb(kb_id, tenant_id, chunk_ids)

    async def _doc(tools, doc_id, chunk_ids):
        state.doc_loads.append((doc_id, list(chunk_ids)))
        return await real_doc(tools, doc_id, chunk_ids)

    monkeypatch.setattr(ce, "_load_chunks_for_kb", _kb)
    monkeypatch.setattr(ce, "_load_chunks_for_doc", _doc)

    def install(rows):
        store = FakeStore(rows)
        monkeypatch.setattr(settings, "docStoreConn", store, raising=False)
        state.store = store
        return store

    state.install = install
    return state


async def _expand(tools=None, *, doc_ids=None, max_chunks=5):
    return await ce._expand_compiled_strategy(
        tools or _tools(), KB, TENANT, doc_ids, "q", set(), template_kind=KIND, max_chunks=max_chunks
    )


def _ids(chunks):
    return [c["chunk_id"] for c in chunks]


def _stage(cond) -> str:
    if cond["knowledge_graph_kwd"] == ["relation"]:
        return "fwd" if "from_entity_kwd" in cond else "bwd"
    return "neighbour" if "name_kwd" in cond else "seed"


# ---- partition conditions -----------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_empty_published_set_runs_one_doc_row_search_per_stage(env):
    env.install(
        _graph("doc", template="t1", scope="doc", doc_id="d1", chunks=["c1"])
        + _graph("ds", template="t1", scope="dataset", doc_id=KB, chunks=["x1"])
        + [_chunk("c1", "d1"), _chunk("x1", "d2")]
    )
    out = await _expand()
    conds = env.store.structure_searches()
    assert sorted(_stage(c) for c in conds) == ["bwd", "fwd", "neighbour", "seed"]
    assert all(c["must_not"] == {"scope_kwd": ["dataset"]} for c in conds)
    # Dataset rows never seed, so their chunk never appears.
    assert _ids(out) == ["c1"]


@pytest.mark.asyncio
async def test_published_set_partitions_all_four_stages_and_no_template_comes_from_both_scopes(env):
    env.published = ["t1"]
    env.install(
        _graph("pubds", template="t1", scope="dataset", doc_id=KB, chunks=["a1"])
        + _graph("pubdoc", template="t1", scope="doc", doc_id="d1", chunks=["a2"])
        + _graph("unpubdoc", template="t2", scope="doc", doc_id="d1", chunks=["b1"])
        + _graph("unpubds", template="t2", scope="dataset", doc_id=KB, chunks=["b2"])
        + [_chunk(c, "d1") for c in ("a1", "a2", "b1", "b2")]
    )
    out = await _expand()
    conds = env.store.structure_searches()
    dataset = [c for c in conds if c.get("scope_kwd") == ["dataset"]]
    doc = [c for c in conds if "must_not" in c]
    assert len(conds) == 8
    assert sorted(_stage(c) for c in dataset) == ["bwd", "fwd", "neighbour", "seed"]
    assert sorted(_stage(c) for c in doc) == ["bwd", "fwd", "neighbour", "seed"]
    assert all(c["compilation_template_ids"] == ["t1"] for c in dataset)
    assert all(c["must_not"] == {"scope_kwd": ["dataset"], "compilation_template_ids": ["t1"]} for c in doc)
    # t1 only from its dataset rows, t2 only from its document rows; dataset partition first.
    assert _ids(out) == ["a1", "b1"]


@pytest.mark.asyncio
async def test_published_template_with_sources_in_two_documents_returns_the_real_chunks_of_both(env):
    env.published = ["t1"]
    env.install(
        _graph("ds", template="t1", scope="dataset", doc_id=KB, chunks=["c1", "c2"])
        + [_chunk("c1", "d1"), _chunk("c2", "d2")]
    )
    out = await _expand()
    assert _ids(out) == ["c1", "c2"]
    assert [c["doc_id"] for c in out] == ["d1", "d2"]
    assert env.kb_loads and not env.doc_loads


@pytest.mark.asyncio
async def test_a_row_without_scope_kwd_goes_to_the_document_loader(env):
    env.install(_graph("legacy", template="t1", scope=None, doc_id="d1", chunks=["c1"]) + [_chunk("c1", "d1")])
    out = await _expand()
    assert _ids(out) == ["c1"]
    assert env.doc_loads == [("d1", ["c1"])] and not env.kb_loads


@pytest.mark.asyncio
async def test_published_set_is_reread_on_every_call_of_a_reused_tools_instance(env):
    env.install(
        _graph("ds", template="t1", scope="dataset", doc_id=KB, chunks=["x1"])
        + _graph("doc", template="t1", scope="doc", doc_id="d1", chunks=["c1"])
        + [_chunk("x1", "d2"), _chunk("c1", "d1")]
    )
    tools = _tools()
    assert _ids(await _expand(tools)) == ["c1"]
    env.published = ["t1"]  # a build completed in between
    assert _ids(await _expand(tools)) == ["x1"]
    assert env.published_reads == 2


# ---- chunk selection: alternate emitted chunks ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_both_partitions_contribute_alternating_dataset_first(env):
    env.published = ["t1"]
    env.install(
        _graph("ds", template="t1", scope="dataset", doc_id=KB, chunks=["d1c", "d2c", "d3c", "d4c"])
        + _graph("doc", template="t2", scope="doc", doc_id="d1", chunks=["c1", "c2"])
        + [_chunk(c, "d2") for c in ("d1c", "d2c", "d3c", "d4c")]
        + [_chunk("c1", "d1"), _chunk("c2", "d1")]
    )
    out = await _expand(max_chunks=3)
    assert _ids(out) == ["d1c", "c1", "d2c"]


def _loaders(monkeypatch, known: set[str]):
    loads: list[list[str]] = []

    async def _kb(kb_id, tenant_id, cids):
        loads.append(list(cids))
        return [{"chunk_id": c, "doc_id": "d1"} for c in cids if c in known]

    async def _doc(tools, doc_id, cids):
        loads.append(list(cids))
        return [{"chunk_id": c, "doc_id": doc_id} for c in cids if c in known]

    monkeypatch.setattr(ce, "_load_chunks_for_kb", _kb)
    monkeypatch.setattr(ce, "_load_chunks_for_doc", _doc)
    return loads


def _ds(*cids):
    return [(c, ("dataset", "")) for c in cids]


def _doc(*cids):
    return [(c, ("doc", "d1")) for c in cids]


@pytest.mark.asyncio
async def test_asymmetric_missing_prefix_still_lets_both_partitions_emit(monkeypatch):
    _loaders(monkeypatch, {"D", "C1", "C2"})
    out = await ce._interleave_chunks(None, KB, TENANT, [_ds("missing1", "missing2", "D"), _doc("C1", "C2")], set(), 2)
    assert _ids(out) == ["D", "C1"]


@pytest.mark.asyncio
async def test_overlapping_prefix_emits_the_shared_chunk_once_and_loads_it_once(monkeypatch):
    loads = _loaders(monkeypatch, {"x", "d", "c"})
    seen: set[str] = set()
    out = await ce._interleave_chunks(None, KB, TENANT, [_ds("x", "d"), _doc("x", "c")], seen, 2)
    assert _ids(out) == ["x", "c"]
    assert sum(batch.count("x") for batch in loads) == 1
    assert seen == {"x", "c"}


@pytest.mark.asyncio
async def test_a_chunk_one_partition_loaded_ahead_is_not_reloaded_when_the_other_emits_it(monkeypatch):
    loads = _loaders(monkeypatch, {"d", "x", "c"})
    out = await ce._interleave_chunks(None, KB, TENANT, [_ds("d", "x"), _doc("x", "c")], set(), 2)
    assert _ids(out) == ["d", "x"]
    assert sum(batch.count("x") for batch in loads) == 1


@pytest.mark.asyncio
async def test_a_partition_that_runs_out_lets_the_other_continue_alone(monkeypatch):
    _loaders(monkeypatch, {"D", "C1", "C2", "C3"})
    out = await ce._interleave_chunks(None, KB, TENANT, [_ds("D"), _doc("C1", "C2", "C3")], set(), 4)
    assert _ids(out) == ["D", "C1", "C2", "C3"]


@pytest.mark.asyncio
async def test_max_chunks_one_takes_the_dataset_partitions_first_usable_chunk(monkeypatch):
    _loaders(monkeypatch, {"D", "C1"})
    out = await ce._interleave_chunks(None, KB, TENANT, [_ds("missing", "D"), _doc("C1")], set(), 1)
    assert _ids(out) == ["D"]


# ---- unchanged paths ------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_document_query_is_unpartitioned_and_reads_no_published_set(env):
    env.published = ["t1"]
    env.install(_graph("doc", template="t1", scope="doc", doc_id="d1", chunks=["c1"]) + [_chunk("c1", "d1")])
    out = await _expand(doc_ids=["d1"])
    assert _ids(out) == ["c1"]
    assert env.published_reads == 0
    assert all("must_not" not in c and "scope_kwd" not in c for c in env.store.structure_searches())
    assert env.doc_loads == [("d1", ["c1"])] and not env.kb_loads


@pytest.mark.asyncio
async def test_wiki_page_strategy_still_loads_through_the_document_loader(env):
    env.install(
        [{"id": "w1", "kb_id": KB, "compile_kwd": "wiki_page", "available_int": 1, "doc_id": "d1", "_seed": True,
          "content_with_weight": "page", "source_chunk_ids": ["c1"]}, _chunk("c1", "d1")]
    )
    out = await ce._expand_wiki_page_strategy(_tools(), KB, TENANT, None, "q", set(), compile_kwd="wiki_page")
    assert _ids(out) == ["c1"]
    assert env.doc_loads == [("d1", ["c1"])] and not env.kb_loads and env.published_reads == 0


# ---- engine filter builders: a two-key must_not rejects on EITHER key ----------------------------------------------

def _two_key():
    # A fresh dict per use: the ES adapter adds ``kb_id`` to the condition it is given.
    return {"must_not": {"scope_kwd": ["dataset"], "compilation_template_ids": ["t1"]}}


def _class_behind_singleton(candidate):
    if isinstance(candidate, type):
        return candidate
    for cell in getattr(candidate, "__closure__", None) or ():
        if isinstance(cell.cell_contents, type):
            return cell.cell_contents
    raise RuntimeError(f"no class behind {candidate!r}")


def _es_must_not(condition) -> list:
    from rag.utils import es_conn

    conn = object.__new__(_class_behind_singleton(es_conn.ESConnection))
    conn.logger = MagicMock()
    sent = {}

    def capture(index_names, q, **_kw):
        sent["q"] = q
        return {"hits": {"hits": [], "total": {"value": 0}}}

    conn._es_search_once = capture
    conn._search_with_search_after = lambda index_names, q, offset, limit: capture(index_names, q)
    conn.search(["id"], [], condition, [], nlp_search.OrderByExpr(), 0, 10, ["ragflow_t"], [KB])
    return sent["q"]["query"]["bool"].get("must_not", [])


def test_es_two_key_must_not_builds_one_terms_clause_per_key():
    must_not = _es_must_not(_two_key())
    assert {"terms": {"scope_kwd": ["dataset"]}} in must_not
    assert {"terms": {"compilation_template_ids": ["t1"]}} in must_not


@pytest.mark.parametrize(
    "payload, kept",
    [
        ({"scope_kwd": "dataset", "compilation_template_ids": ["t1"]}, False),
        ({"scope_kwd": "dataset", "compilation_template_ids": ["t2"]}, False),
        ({"scope_kwd": "doc", "compilation_template_ids": ["t1"]}, False),
        ({"scope_kwd": "doc", "compilation_template_ids": ["t2"]}, True),
        ({"compilation_template_ids": ["t2"]}, True),
    ],
)
def test_qdrant_two_key_must_not_rejects_a_row_matching_either_key(payload, kept):
    assert QdrantConnection._matches_condition("pt", payload, _two_key()) is kept


def test_qdrant_two_key_must_not_builds_one_field_condition_per_key():
    conn = QdrantConnection.__new__(QdrantConnection)
    flt = conn._build_filter(_two_key(), [], "ragflow_t")
    keys = sorted(c.key for c in (flt.must_not or []))
    assert keys == ["compilation_template_ids", "scope_kwd"]
