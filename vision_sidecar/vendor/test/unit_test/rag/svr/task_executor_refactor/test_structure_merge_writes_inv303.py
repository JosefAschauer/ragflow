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
"""Invariant 303: every store write of the document structure merge fails loudly.

``docStoreConn.insert`` answers a refused write with an error list instead of raising (Qdrant and Elasticsearch
alike). ``_struct_doc_storage_dedup_batch`` checks that list at each of its four insert sites, and
``merge_compiled_structures`` no longer turns a failure into ``inserted = updated = 0``.

Uses the in-memory ``FakeStore``, real rows and scripted judge/merge/embedding fakes. The fake ignores the dense
match, so every incoming row meets the stored row of its kind, and the judge decides by name. Like the real stores
(``refresh=wait_for``, Qdrant ``wait=True``), a row written by the main write is visible to the relation search that
follows, so an incoming relation is rewritten at the stored-relation site (call 2) and again at the new-relation site
(call 3)."""

import asyncio
import json

import pytest

import common.settings  # noqa: F401  (resolves the settings/redis import cycle first)
from common.exceptions import TaskCanceledException
from rag.advanced_rag.knowlege_compile import structure as st
from test.unit_test.rag.svr.task_executor_refactor.structure_merge_harness import FakeStore, doc_row

VEC = [0.1, 0.2, 0.3, 0.4]


class EmbedDown(Exception):
    pass


class StoreDown(Exception):
    pass


def _payload(row):
    return json.loads(row["content_with_weight"])


class World:
    """One merge run: the store, the scripted judge and merge, the embedding and the graph rebuilds."""

    def __init__(self, monkeypatch, stored=(), dups=(), embed_fail_on=None):
        self.store = FakeStore(stored)
        self.dups = set(dups)
        self.embed_calls = 0
        self.embed_fail_on = embed_fail_on
        self.rebuilds = []
        self.cancel_pending = False
        self.fail_on = None
        self.failed_rows = None
        self.store_error = StoreDown("store connection lost")
        world = self

        real_insert = self.store.insert

        def insert(rows, *a, **k):
            if world.fail_on is not None and len(world.store.ops("insert")) + 1 == world.fail_on[0]:
                world.store.calls.append(("insert", [r["id"] for r in rows]))
                world.failed_rows = [dict(r) for r in rows]
                if world.fail_on[1] == "raise":
                    raise world.store_error
                return ["point rejected"]
            return real_insert(rows, *a, **k)

        self.store.insert = insert

        async def local_dedup(docs, *_a, **_k):
            return list(docs), 0

        async def judge(specs, _chat):
            return {spec["request_group_id"]: {i for i, d in enumerate(spec["incoming_docs"]) if st._struct_entity_name(d) in world.dups or _payload(d).get("type") in world.dups} for spec in specs}

        async def merge_group(current_doc, candidate_docs, _chat):
            payload = _payload(current_doc)
            if current_doc.get("knowledge_graph_kwd") == "entity":
                payload = {"name": "Canon", "type": "org", "description": "canonical description"}
            return [], payload

        async def embed(_mdl, texts):
            world.embed_calls += 1
            if world.embed_fail_on == world.embed_calls:
                raise EmbedDown("embedding service down")
            return [list(VEC) for _ in texts]

        async def rebuild(*args, **kwargs):
            world.rebuilds.append((args, kwargs))

        monkeypatch.setattr(common.settings, "docStoreConn", self.store)
        monkeypatch.setattr(st, "_struct_local_dedup_parallel", local_dedup)
        monkeypatch.setattr(st, "_struct_judge_doc_storage_group_batch", judge)
        monkeypatch.setattr(st, "_struct_merge_doc_storage_group", merge_group)
        monkeypatch.setattr(st, "_struct_embed", embed)
        monkeypatch.setattr(st, "rebuild_structure_graph_json", rebuild)

    def fail_insert_call(self, n, mode="refuse"):
        """The n-th insert call (1-based) is refused (error list) or raises ``StoreDown``; the others are stored."""
        self.fail_on = (n, mode)

    def inserts(self):
        return [ids for _, ids in self.store.ops("insert")]

    def cancel_check(self):
        if self.cancel_pending:
            self.cancel_pending = False  # one-shot: a later check would see no cancel
            return True
        return False

    def run(self, docs):
        return asyncio.run(
            st.merge_compiled_structures(
                docs,
                object(),
                object(),
                "tenant1",
                "kb1",
                compilation_template_id="t1",
                cancel_check=self.cancel_check,
                doc_name="d1.pdf",
            )
        )


def _old_entity():
    return doc_row("Old")


def _stored_relation():
    return doc_row("founded", kind="relation", src="Old", tgt="X")


def _expect(mode):
    return pytest.raises(StoreDown) if mode == "raise" else pytest.raises(RuntimeError, match="store refused")


def _failed_endpoints(w):
    """The relation endpoints carried by the failed write (it must be the alias rewrite, not any row)."""
    return [(_payload(r)["source"], _payload(r)["target"]) for r in w.failed_rows]


MODES = ["refuse", "raise"]


def test_aftermath_w1_refused_main_write_raises_and_rebuilds_no_graph(monkeypatch):
    w = World(monkeypatch)
    w.fail_insert_call(1)
    with pytest.raises(RuntimeError, match="store refused"):
        w.run([doc_row("Alpha")])
    assert w.rebuilds == []


def test_aftermath_w2_main_write_exception_propagates_and_stops(monkeypatch):
    monkeypatch.setattr(st, "_ES_DEDUP_INSERT_BATCH_SIZE", 1)
    w = World(monkeypatch)
    w.fail_insert_call(1, "raise")
    with pytest.raises(StoreDown) as raised:
        w.run([doc_row("Alpha"), doc_row("Beta")])
    assert raised.value is w.store_error
    assert len(w.inserts()) == 1
    assert w.rebuilds == []


def test_aftermath_w3_refused_canonical_write_publishes_no_alias(monkeypatch):
    old, relation = _old_entity(), _stored_relation()
    w = World(monkeypatch, stored=[old, relation], dups={"New"})
    w.fail_insert_call(1)
    with pytest.raises(RuntimeError, match="store refused"):
        w.run([doc_row("New")])
    assert w.inserts() == [[old["id"]]]
    assert _payload(w.store.rows[relation["id"]])["source"] == "Old"
    assert w.rebuilds == []


@pytest.mark.parametrize("mode", MODES)
def test_aftermath_w4_failed_stored_relation_rewrite_raises(monkeypatch, mode):
    old, relation = _old_entity(), _stored_relation()
    w = World(monkeypatch, stored=[old, relation], dups={"New"})
    w.fail_insert_call(2, mode)
    with _expect(mode):
        w.run([doc_row("New")])
    assert w.inserts() == [[old["id"]], [relation["id"]]]
    assert _failed_endpoints(w) == [("Canon", "X")]
    assert _payload(w.store.rows[old["id"]])["name"] == "Canon"  # call 1 was stored
    assert _payload(w.store.rows[relation["id"]])["source"] == "Old"
    assert w.rebuilds == []


@pytest.mark.parametrize("mode", MODES)
def test_aftermath_w5_failed_new_relation_rewrite_raises(monkeypatch, mode):
    old = _old_entity()
    incoming_relation = doc_row("acquired", kind="relation", src="New", tgt="Y")
    w = World(monkeypatch, stored=[old], dups={"New"})
    w.fail_insert_call(3, mode)
    with _expect(mode):
        w.run([doc_row("New"), incoming_relation])
    calls = w.inserts()
    assert sorted(calls[0]) == sorted([old["id"], incoming_relation["id"]])
    assert calls[1:] == [[incoming_relation["id"]], [incoming_relation["id"]]]
    assert _failed_endpoints(w) == [("Canon", "Y")]
    assert _payload(w.store.rows[old["id"]])["name"] == "Canon"  # call 1 was stored
    assert (_payload(w.store.rows[incoming_relation["id"]])["source"], _payload(w.store.rows[incoming_relation["id"]])["target"]) == ("Canon", "Y")  # call 2 was stored
    assert w.rebuilds == []


@pytest.mark.parametrize("mode", MODES)
def test_aftermath_w6_failed_merged_relation_rewrite_raises(monkeypatch, mode):
    old, relation = _old_entity(), _stored_relation()
    w = World(monkeypatch, stored=[old, relation], dups={"New", "founded"})
    w.fail_insert_call(3, mode)
    with _expect(mode):
        # Same endpoints as the stored relation (the dedup buckets relations by from/to entity), so it merges.
        w.run([doc_row("New"), doc_row("founded", kind="relation", src="Old", tgt="X", chunks=("c2",))])
    calls = w.inserts()
    assert sorted(calls[0]) == sorted([old["id"], relation["id"]])
    assert calls[1:] == [[relation["id"]], [relation["id"]]]
    assert _failed_endpoints(w) == [("Canon", "X")]
    assert _payload(w.store.rows[old["id"]])["name"] == "Canon"  # call 1 was stored
    assert (_payload(w.store.rows[relation["id"]])["source"], _payload(w.store.rows[relation["id"]])["target"]) == ("Canon", "X")  # call 2 was stored
    assert w.rebuilds == []


def test_aftermath_w7_one_shot_cancel_inside_the_batch_propagates(monkeypatch):
    w = World(monkeypatch)
    real_search = w.store.search

    def search(*a, **k):
        w.cancel_pending = True
        return real_search(*a, **k)

    w.store.search = search
    with pytest.raises(TaskCanceledException):
        w.run([doc_row("Alpha")])
    assert w.inserts() == []
    assert w.rebuilds == []


def test_aftermath_w8_stored_merge_reports_exact_counts_and_rebuilds(monkeypatch):
    w = World(monkeypatch, stored=[_old_entity()], dups={"New"})
    info = w.run([doc_row("New"), doc_row("Fresh")])
    assert (info["inserted"], info["updated"], info["graphs"]) == (1, 1, 1)
    assert w.rebuilds[0][0][2] == "d1"


def test_aftermath_w8b_stored_relation_rewrite_counts_as_updated(monkeypatch):
    w = World(monkeypatch, stored=[_old_entity(), _stored_relation()], dups={"New"})
    info = w.run([doc_row("New")])
    assert (info["inserted"], info["updated"]) == (0, 2)


def test_aftermath_w9_stored_relation_rewrite_embedding_error_propagates(monkeypatch):
    w = World(monkeypatch, stored=[_old_entity(), _stored_relation()], dups={"New"}, embed_fail_on=2)
    with pytest.raises(EmbedDown):
        w.run([doc_row("New")])
    assert w.rebuilds == []


def test_aftermath_w10_later_main_batch_refused_after_an_earlier_one_is_stored(monkeypatch):
    monkeypatch.setattr(st, "_ES_DEDUP_INSERT_BATCH_SIZE", 1)
    old, relation, fresh = _old_entity(), _stored_relation(), doc_row("Fresh")
    w = World(monkeypatch, stored=[old, relation], dups={"New"})
    w.fail_insert_call(2)
    with pytest.raises(RuntimeError, match="store refused"):
        w.run([doc_row("New"), fresh])
    assert w.inserts() == [[fresh["id"]], [old["id"]]]
    assert fresh["id"] in w.store.rows
    assert _payload(w.store.rows[relation["id"]])["source"] == "Old"


def test_aftermath_w11_new_relation_rewrite_embedding_error_propagates(monkeypatch):
    w = World(monkeypatch, stored=[_old_entity()], dups={"New"}, embed_fail_on=3)
    with pytest.raises(EmbedDown):
        w.run([doc_row("New"), doc_row("acquired", kind="relation", src="New", tgt="Y")])
    assert w.rebuilds == []


def _run_two_flushes(monkeypatch, fail_before_gate):
    """Two templates flush in sequence order; flush 1 fails while flush 2 waits at the ordering gate."""
    from rag.advanced_rag.knowlege_compile import runner

    class FlushDown(Exception):
        pass

    events = []

    async def compile_structure_from_text(batch, *_a, **_k):
        return [{"id": "r1", "content_with_weight": "{}"}]

    async def no_nav(**_k):
        return None

    async def one_batch():
        yield [{"id": "c1", "content_with_weight": "Alpha founded Beta."}]

    async def go():
        flush2_waiting = asyncio.Event()

        async def merge_compiled_structures(docs, *_a, compilation_template_id=None, doc_storage_waiter=None, doc_storage_releaser=None, **_k):
            if compilation_template_id == "t1":
                if not fail_before_gate:
                    await doc_storage_waiter()
                    events.append("t1 acquired")
                await flush2_waiting.wait()
                raise FlushDown("store refused the merged structure write")
            flush2_waiting.set()
            await doc_storage_waiter()
            events.append("t2 acquired")
            await doc_storage_releaser()
            return {"inserted": len(docs)}

        monkeypatch.setattr(runner, "merge_compiled_structures", merge_compiled_structures)
        await asyncio.wait_for(
            runner.run_structure_compile_over_batches(
                active_templates=[("t1", {"kind": "knowledge_graph"}), ("t2", {"kind": "knowledge_graph"})],
                chat_mdl_by_tid={"t1": object(), "t2": object()},
                embedding_model=object(),
                tenant_id="tenant",
                kb_id="kb",
                doc_id="d1",
                doc_name="d1.pdf",
                language="English",
                chunk_batches=one_batch(),
                progress_cb=lambda *_a, **_k: None,
            ),
            timeout=10,
        )

    monkeypatch.setattr(runner, "compile_structure_from_text", compile_structure_from_text)
    monkeypatch.setattr(runner, "_upsert_dataset_nav_from_page_index", no_nav)
    with pytest.raises(FlushDown):
        asyncio.run(go())
    return events


def test_aftermath_r1_runner_releases_the_gate_of_a_failed_flush(monkeypatch):
    events = _run_two_flushes(monkeypatch, fail_before_gate=False)
    assert events == ["t1 acquired", "t2 acquired"]


def test_aftermath_r2_runner_releases_the_gate_of_a_flush_that_failed_before_it(monkeypatch):
    events = _run_two_flushes(monkeypatch, fail_before_gate=True)
    assert events == ["t2 acquired"]
