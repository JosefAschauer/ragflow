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
"""Invariant 308 (RC-443, RC-141): the skill generator never turns a failed run into a success.

``run_corpus2skill`` runs end to end with the real RAPTOR class (plan
``docs/develop/audits/aftermath_cleanup_20261204/plan_rc443_skill_raptor_abort.md``, cells C0-C12):

- the Raptor constructor takes only keywords the fork's class accepts (C0);
- the RAPTOR abort propagates out of both phases, after the siblings have settled (C2, C8, C11);
- zero summaries after failures fail the task; zero summaries without failures stay a quiet 1.0 (C1, C3-C6b);
- a partial result reports its failure count, and a mixed Phase-2 layer keeps the prior layer (C6c, C7, C9*);
- the chunk loader raises store errors only when asked (C6a, C6b, C12);
- a cancel seen after Phase 1 wins over the failure verdict (C13, from the diff review);
- invariant 312 (RC-460, plan ``plan_rc460_rc461_skill_clustering_and_loader_recovery.md``): a clustering error keeps
  the last finished layer and names itself before the summary count; a stop without reduction stays clean (D1-D4).

``RaptorAbortError`` is imported inside the cells, so the file collects on a tree without it (baselines)."""

import asyncio
import json
import re
import zlib
from types import SimpleNamespace

import numpy as np
import pytest

from common import settings
from rag.advanced_rag.knowlege_compile import raptor as raptor_mod
from rag.svr.task_executor_refactor import dataset_skill_generator as dsg
from rag.svr.task_executor_refactor import dataset_wiki_generator as dwg
from rag.svr.task_executor_refactor import task_handler as th

RUN_TIMEOUT = 10
ERROR_ANSWER = "**ERROR**: scripted provider failure"
LABEL_SYSTEM = "filesystem-safe cluster labels"


async def _direct(fn, *args, **kwargs):
    return fn(*args, **kwargs)


class _AsyncioProxy:
    """``raptor.asyncio`` with a ``sleep`` that only yields: ``_chat``'s retry back-off
    costs no wall time, and the global ``asyncio`` module is left untouched."""

    def __getattr__(self, name):
        return getattr(asyncio, name)

    @staticmethod
    async def sleep(_delay, result=None):
        await asyncio.sleep(0)
        return result


class Env:
    """Scripted chat models, embedder, documents, loader and recorders for one run."""

    def __init__(self):
        self.doc_script = {}  # doc id -> "ok" | "error" | "noevidence" | "slow"
        self.loader_script = {}  # doc id -> "chunks" | "empty" | "raise"
        self.cluster_script = {}  # first SUM id in the cluster content -> "ok" | "error" | "slow"
        self.gate_kinds = set()  # "doc" / "cluster": scripted errors of that kind wait for `started`
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        # The slow sibling's cleanup suspends until released, so a collector that does not drain is seen (C8, C11).
        self.cleanup_entered = asyncio.Event()
        self.cleanup_release = asyncio.Event()
        self.sibling = {"cancelled": False, "finalized": False}
        self.cancel_from_check = None  # has_canceled_func answers True from this call number on (1-based)
        self.cancel_checks = 0
        self.progress = []
        self.persisted = []
        self.embed_calls = []
        self.docs = []

    # ---- chat ----
    async def _maybe_gate(self, kind):
        if kind in self.gate_kinds:
            await self.started.wait()

    async def _slow(self):
        self.started.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.sibling["cancelled"] = True
            raise
        finally:
            self.cleanup_entered.set()
            await self.cleanup_release.wait()
            self.sibling["finalized"] = True

    def has_canceled(self, _task_id):
        self.cancel_checks += 1
        return self.cancel_from_check is not None and self.cancel_checks >= self.cancel_from_check

    async def chat(self, system, history, gen_conf):
        if LABEL_SYSTEM in system:
            return "scripted-label"
        doc = re.search(r"DOC:(\w+)", system)
        if doc:
            doc_id = doc.group(1)
            mode = self.doc_script.get(doc_id, "ok")
            if mode == "error":
                await self._maybe_gate("doc")
                return ERROR_ANSWER
            if mode == "noevidence":
                return "  \n "
            if mode == "slow":
                await self._slow()
            return f"Title {doc_id}\nSUM:{doc_id} summary of the document"
        sums = re.findall(r"SUM:(\w+)", system)
        assert sums, "a summary prompt must carry a DOC: or SUM: marker"
        mode = self.cluster_script.get(sums[0], "ok")
        if mode == "error":
            await self._maybe_gate("cluster")
            return ERROR_ANSWER
        if mode == "slow":
            await self._slow()
        return f"Cluster {sums[0]}\nCLU summary over {len(sums)} children"

    # ---- loader (fake; the C6 cells use the real one) ----
    async def loader(self, tenant_id, kb_id, doc_id, batch_size=64, raise_errors=False):
        mode = self.loader_script.get(doc_id, "chunks")
        if mode == "raise":
            if raise_errors:
                raise RuntimeError(f"store down for {doc_id}")
            return
        if mode == "empty":
            return
        yield [{"id": f"{doc_id}-c0", "doc_id": doc_id, "content_with_weight": f"DOC:{doc_id} body text"}]


class FakeChat:
    def __init__(self, env, llm_id):
        self.env = env
        self.llm_name = llm_id
        self.max_length = 100000

    async def async_chat(self, system, history, gen_conf):
        return await self.env.chat(system, history, gen_conf)


class FakeEmbedder:
    llm_name = "fake-embedder"

    def __init__(self, env):
        self.env = env

    def encode(self, texts):
        self.env.embed_calls.append(list(texts))
        vecs = [np.random.default_rng(zlib.crc32(t.encode())).random(8) for t in texts]
        return np.asarray(vecs), len(texts)


@pytest.fixture
def env(monkeypatch):
    from api.db.joint_services import tenant_model_service
    from api.db.services import llm_service
    from api.db.services.document_service import DocumentService

    e = Env()
    chats = {}

    def _bundle(tenant_id, config, lang=None):
        return chats.setdefault(config["llm_id"], FakeChat(e, config["llm_id"]))

    monkeypatch.setattr(raptor_mod, "get_llm_cache", lambda *a, **k: None)
    monkeypatch.setattr(raptor_mod, "set_llm_cache", lambda *a, **k: None)
    monkeypatch.setattr(raptor_mod, "get_embed_cache", lambda *a, **k: None)
    monkeypatch.setattr(raptor_mod, "set_embed_cache", lambda *a, **k: None)
    monkeypatch.setattr(raptor_mod, "asyncio", _AsyncioProxy())
    monkeypatch.setattr(raptor_mod, "thread_pool_exec", _direct)
    monkeypatch.setattr(dsg, "thread_pool_exec", _direct)
    monkeypatch.setattr(th, "thread_pool_exec", _direct)
    monkeypatch.setattr(DocumentService, "get_by_kb_id", lambda **kw: (list(e.docs), len(e.docs)), raising=False)
    monkeypatch.setattr(tenant_model_service, "resolve_model_config", lambda tenant_id, llm_type, llm_id: {"llm_id": llm_id})
    monkeypatch.setattr(llm_service, "LLMBundle", _bundle)
    monkeypatch.setattr(dwg, "_pipeline_compiler_llm_id", lambda pipeline_id: f"model-{pipeline_id}")

    async def _persist(rows, index, kb_id, progress):
        e.persisted.append(list(rows))
        return True

    monkeypatch.setattr(dsg, "_persist_skill_rows", _persist)
    yield e
    e.release.set()
    e.cleanup_release.set()


def _docs(env, n, pipelines=None):
    env.docs = [{"id": f"d{i}", "name": f"d{i}.pdf", "pipeline_id": (pipelines[i] if pipelines else "A")} for i in range(n)]
    return [d["id"] for d in env.docs]


def _fixed_clustering(monkeypatch, labels):
    def _clustering(self, embeddings, random_state, task_id=""):
        assert len(embeddings) == len(labels), "Phase-2 cells cluster exactly the scripted leaves"
        return len(set(labels)), list(labels)

    monkeypatch.setattr(raptor_mod.RecursiveAbstractiveProcessing4TreeOrganizedRetrieval, "clustering", _clustering)


def _ctx(env):
    return SimpleNamespace(
        tenant_id="t1",
        kb_id="kb1",
        id="task-308",
        language="English",
        progress_cb=lambda prog=None, msg="": env.progress.append((prog, msg)),
        has_canceled_func=env.has_canceled,
    )


def _run(env, loader=None):
    """Run the generator once (bounded). Returns (exception or None, sibling state when it ended)."""

    async def _main():
        try:
            await dsg.run_corpus2skill(_ctx(env), FakeEmbedder(env), loader or env.loader)
        except Exception as exc:  # noqa: BLE001 - the cell asserts the type
            return exc, dict(env.sibling)
        return None, dict(env.sibling)

    return asyncio.run(asyncio.wait_for(_main(), RUN_TIMEOUT))


def _run_settling(env):
    """Run with a slow sibling whose cleanup suspends (C8, C11). Returns (exception, whether the run was still
    pending while the sibling's cleanup was suspended, sibling state). A collector that raises without draining the
    cancelled sibling ends the run while the cleanup is suspended; a collector that never cancels it times out."""

    async def _main():
        run = asyncio.ensure_future(dsg.run_corpus2skill(_ctx(env), FakeEmbedder(env), env.loader))
        try:
            await env.cleanup_entered.wait()
            for _ in range(20):
                await asyncio.sleep(0)
            pending_during_cleanup = not run.done()
            env.cleanup_release.set()
            try:
                await run
            except Exception as exc:  # noqa: BLE001 - the cell asserts the type
                return exc, pending_during_cleanup, dict(env.sibling)
            return None, pending_during_cleanup, dict(env.sibling)
        finally:
            # On the timeout too: a detached sibling cancelled at loop shutdown must be able to finish its cleanup,
            # or asyncio.run never returns.
            env.release.set()
            env.cleanup_release.set()

    return asyncio.run(asyncio.wait_for(_main(), RUN_TIMEOUT))


def _assert_failed(env, exc, exc_type, message_part):
    assert isinstance(exc, exc_type), f"expected {exc_type.__name__}, got {exc!r}"
    assert message_part in str(exc)
    assert env.persisted == [], "a failed run must not persist"
    assert all(prog != 1.0 for prog, _ in env.progress), env.progress


def _final(env):
    assert env.progress, "no progress recorded"
    return env.progress[-1]


def _skill_rows(env):
    assert len(env.persisted) == 1
    return [r for r in env.persisted[0] if r.get("compile_kwd") == "skill"]


def _persisted_doc_ids(env):
    return {d for r in _skill_rows(env) for d in r["source_doc_ids"]}


# ---- C0: the constructor matches the fork's Raptor (RC-141) ----


def test_c0_two_documents_build_and_persist(env):
    ids = _docs(env, 2)
    exc, _ = _run(env)
    assert exc is None, repr(exc)
    assert _persisted_doc_ids(env) == set(ids)
    prog, msg = _final(env)
    assert prog == 1.0 and msg.startswith("skill: built") and "failure" not in msg


# ---- Phase 1: zero leaves ----


def test_c1_one_document_whose_model_errors_fails_the_task(env):
    _docs(env, 1)
    env.doc_script = {"d0": "error"}
    exc, _ = _run(env)
    _assert_failed(env, exc, RuntimeError, "no document summary was produced (1 failure(s))")


def test_c2_three_errors_on_one_model_raise_the_abort(env):
    from rag.advanced_rag.knowlege_compile.raptor import RaptorAbortError

    _docs(env, 3)
    env.doc_script = {"d0": "error", "d1": "error", "d2": "error"}
    exc, _ = _run(env)
    _assert_failed(env, exc, RaptorAbortError, "RAPTOR aborted after 3 errors")


def test_c3_errors_spread_over_two_models_fail_with_the_count(env):
    _docs(env, 4, pipelines=["A", "A", "B", "B"])
    env.doc_script = {f"d{i}": "error" for i in range(4)}
    exc, _ = _run(env)
    _assert_failed(env, exc, RuntimeError, "no document summary was produced (4 failure(s))")
    assert "RAPTOR aborted" not in str(exc)


def test_c4_documents_without_chunks_end_quietly(env):
    _docs(env, 2)
    env.loader_script = {"d0": "empty", "d1": "empty"}
    exc, _ = _run(env)
    assert exc is None, repr(exc)
    assert _final(env) == (1.0, "skill: no doc summaries produced")
    assert env.persisted == []


def test_c5_no_evidence_summaries_end_quietly(env):
    _docs(env, 2)
    env.doc_script = {"d0": "noevidence", "d1": "noevidence"}
    exc, _ = _run(env)
    assert exc is None, repr(exc)
    assert _final(env) == (1.0, "skill: no doc summaries produced")
    assert env.persisted == []
    assert env.embed_calls == []


# ---- C6: the real loader over a fake store ----


class FakeStore:
    """``index_exist`` True; the primary query carries ``must_not``, the recovery query does not."""

    def __init__(self, primary, recovery="empty"):
        self.primary = primary  # doc id -> "rows" | "empty" | "raise"
        self.recovery = recovery  # "empty" | "raise"
        self.queries = []

    def index_exist(self, index_name, kb_id):
        return True

    index_exist_strict = index_exist  # invariant 318: the probe under raise_errors

    def search(self, select_fields, highlight_fields, condition, match_expressions, order_by, offset, limit, index_names, kb_ids):
        doc_id = condition["doc_id"][0]
        kind = "primary" if "must_not" in condition else "recovery"
        self.queries.append((kind, doc_id, offset))
        if kind == "recovery":
            if self.recovery == "raise":
                raise RuntimeError("recovery query: store down")
            return {}
        mode = self.primary.get(doc_id, "rows")
        if mode == "raise":
            raise RuntimeError("primary query: store down")
        if mode == "empty" or offset > 0:
            return {}
        return {f"{doc_id}-c0": {"doc_id": doc_id, "content_with_weight": f"DOC:{doc_id} body text"}}

    def get_fields(self, res, fields):
        return res


def _real_loader():
    return th.TaskHandler._load_chunks_for_doc


def test_c6a_primary_query_errors_fail_the_task(env, monkeypatch):
    _docs(env, 2)
    store = FakeStore({"d0": "raise", "d1": "raise"})
    monkeypatch.setattr(settings, "docStoreConn", store, raising=False)
    exc, _ = _run(env, loader=_real_loader())
    _assert_failed(env, exc, RuntimeError, "no document summary was produced (2 failure(s))")
    assert sorted(store.queries) == [("primary", "d0", 0), ("primary", "d1", 0)], "both failures must come from the store query"


def test_c6b_recovery_query_errors_fail_the_task(env, monkeypatch):
    _docs(env, 2)
    store = FakeStore({"d0": "empty", "d1": "empty"}, recovery="raise")
    monkeypatch.setattr(settings, "docStoreConn", store, raising=False)
    exc, _ = _run(env, loader=_real_loader())
    _assert_failed(env, exc, RuntimeError, "no document summary was produced (2 failure(s))")
    assert {k for k, _, _ in store.queries} == {"primary", "recovery"}


def test_c6c_mixed_failures_build_and_report_the_count(env, monkeypatch):
    ids = _docs(env, 4)
    env.doc_script = {"d1": "error"}
    monkeypatch.setattr(settings, "docStoreConn", FakeStore({"d0": "raise"}), raising=False)
    exc, _ = _run(env, loader=_real_loader())
    assert exc is None, repr(exc)
    assert _persisted_doc_ids(env) == set(ids[2:])
    prog, msg = _final(env)
    assert prog == 1.0 and msg.endswith("; 2 summary failure(s)")


class ProbeFailStore(FakeStore):
    """Invariant 318 (C3-F5 Decision 5): the loader runs with ``raise_errors=True`` here, so its existence probe is
    strict; the probe raises for the documents in ``probe_raises``. ``index_exist`` must not be reached."""

    def __init__(self, probe_raises):
        super().__init__({})
        self.probe_raises = set(probe_raises)
        self._doc = None

    def index_exist(self, index_name, kb_id):
        raise AssertionError("invariant 318: the skill loader probes with index_exist_strict")

    def index_exist_strict(self, index_name, kb_id):
        if self._doc in self.probe_raises:
            raise RuntimeError("probe: store down")
        return True


def _probe_loader(store):
    real = _real_loader()

    def _loader(tenant_id, kb_id, doc_id, **kwargs):
        store._doc = doc_id
        return real(tenant_id, kb_id, doc_id, **kwargs)

    return _loader


def test_c6d_probe_failures_fail_the_task_with_no_leaf(env, monkeypatch):
    """C4's shape (no leaf) reached through a failed probe: the task fails, nothing is persisted."""
    _docs(env, 2)
    store = ProbeFailStore({"d0", "d1"})
    monkeypatch.setattr(settings, "docStoreConn", store, raising=False)
    exc, _ = _run(env, loader=_probe_loader(store))
    _assert_failed(env, exc, RuntimeError, "no document summary was produced (2 failure(s))")
    assert store.queries == [], "the probe raised before any chunk query"


def test_c6e_one_failed_probe_is_reported(env, monkeypatch):
    """C7's shape (one failed document) reached through a failed probe: counted and reported, not read as empty."""
    ids = _docs(env, 3)
    store = ProbeFailStore({"d1"})
    monkeypatch.setattr(settings, "docStoreConn", store, raising=False)
    exc, _ = _run(env, loader=_probe_loader(store))
    assert exc is None, repr(exc)
    assert _persisted_doc_ids(env) == {ids[0], ids[2]}
    prog, msg = _final(env)
    assert prog == 1.0 and msg.endswith("; 1 summary failure(s)")


def test_c7_one_failed_document_is_reported(env):
    ids = _docs(env, 3)
    env.doc_script = {"d1": "error"}
    exc, _ = _run(env)
    assert exc is None, repr(exc)
    assert _persisted_doc_ids(env) == {ids[0], ids[2]}
    prog, msg = _final(env)
    assert prog == 1.0 and msg.endswith("; 1 summary failure(s)")


# ---- Phase 2 ----

NINE_LEAVES_THREE_BUCKETS = [0, 0, 0, 1, 1, 1, 2, 2, 2]


def test_c8_a_cluster_abort_propagates_after_the_slow_sibling_settled(env, monkeypatch):
    from rag.advanced_rag.knowlege_compile.raptor import RaptorAbortError

    _docs(env, 11)
    env.doc_script = {"d0": "error", "d1": "error"}  # two counted errors on the only model
    # leaves d2..d10: bucket 0 = d2-d4, bucket 1 = d5-d7, bucket 2 = d8-d10
    _fixed_clustering(monkeypatch, NINE_LEAVES_THREE_BUCKETS)
    env.cluster_script = {"d2": "error", "d5": "slow"}
    env.gate_kinds = {"cluster"}
    exc, pending_during_cleanup, sibling = _run_settling(env)
    _assert_failed(env, exc, RaptorAbortError, "RAPTOR aborted after 3 errors")
    assert pending_during_cleanup, "the abort reached the caller while the cancelled sibling was still cleaning up"
    assert sibling == {"cancelled": True, "finalized": True}, "the slow sibling must settle before the abort reaches the caller"


def _roots_are_the_leaves(env, leaf_ids):
    rows = _skill_rows(env)
    assert all(r["depth_int"] == 0 for r in rows), "no summary layer may be persisted above a mixed layer"
    roots = [r for r in rows if not r["parent_kwd"]]
    assert len(roots) == len(leaf_ids) == len(rows)
    assert sorted(d for r in roots for d in r["source_doc_ids"]) == sorted(leaf_ids)


def test_c9_a_mixed_layer_keeps_the_prior_layer(env, monkeypatch):
    ids = _docs(env, 9)
    _fixed_clustering(monkeypatch, NINE_LEAVES_THREE_BUCKETS)
    env.cluster_script = {"d0": "error"}
    exc, _ = _run(env)
    assert exc is None, repr(exc)
    _roots_are_the_leaves(env, ids)
    prog, msg = _final(env)
    assert prog == 1.0 and msg.endswith("; 1 summary failure(s)")


def test_c9b_two_failed_buckets_keep_the_prior_layer_and_count_both(env, monkeypatch):
    ids = _docs(env, 9)
    _fixed_clustering(monkeypatch, [0, 0, 0, 0, 0, 1, 1, 1, 1])
    env.cluster_script = {"d0": "error", "d5": "error"}
    exc, _ = _run(env)
    assert exc is None, repr(exc)
    _roots_are_the_leaves(env, ids)
    prog, msg = _final(env)
    assert prog == 1.0 and msg.endswith("; 2 summary failure(s)")


def test_c9c_an_error_outside_the_counted_try_is_counted_by_the_generator(env, monkeypatch):
    ids = _docs(env, 9)
    _fixed_clustering(monkeypatch, NINE_LEAVES_THREE_BUCKETS)
    cls = raptor_mod.RecursiveAbstractiveProcessing4TreeOrganizedRetrieval
    original = cls._summarize_texts

    async def _summarize_texts(self, texts, callback=None, task_id=""):
        if any("SUM:d3 " in t for t in texts):
            raise ValueError("raised outside RAPTOR's counted try")
        return await original(self, texts, callback=callback, task_id=task_id)

    monkeypatch.setattr(cls, "_summarize_texts", _summarize_texts)
    exc, _ = _run(env)
    assert exc is None, repr(exc)
    _roots_are_the_leaves(env, ids)
    prog, msg = _final(env)
    assert prog == 1.0 and msg.endswith("; 1 summary failure(s)")


# ---- the typed abort ----


def test_c10_the_abort_is_a_runtime_error_with_the_old_message(env):
    from rag.advanced_rag.knowlege_compile.raptor import RaptorAbortError

    assert issubclass(RaptorAbortError, RuntimeError)
    model = FakeChat(env, "model-A")
    env.doc_script = {"x": "error"}
    r = raptor_mod.RecursiveAbstractiveProcessing4TreeOrganizedRetrieval(
        max_cluster=4, llm_model=model, embd_model=FakeEmbedder(env), prompt="{cluster_content}", max_errors=1
    )
    with pytest.raises(RaptorAbortError, match=r"^RAPTOR aborted after 1 errors\. Last error: "):
        asyncio.run(r._summarize_texts(["DOC:x body"], callback=None, task_id=""))
    assert r.error_count == 1


def test_c11_a_document_abort_propagates_after_the_slow_sibling_settled(env):
    from rag.advanced_rag.knowlege_compile.raptor import RaptorAbortError

    _docs(env, 4)
    env.doc_script = {"d0": "slow", "d1": "error", "d2": "error", "d3": "error"}
    env.gate_kinds = {"doc"}
    exc, pending_during_cleanup, sibling = _run_settling(env)
    _assert_failed(env, exc, RaptorAbortError, "RAPTOR aborted after 3 errors")
    assert pending_during_cleanup, "the abort reached the caller while the cancelled sibling was still cleaning up"
    assert sibling == {"cancelled": True, "finalized": True}, "the slow sibling must settle before the abort reaches the caller"


# ---- C12: the loader default keeps the wiki/structure contract ----


@pytest.mark.parametrize(
    "store, expected_kinds",
    [(FakeStore({"d0": "raise"}), ["primary"]), (FakeStore({"d0": "empty"}, recovery="raise"), ["primary", "recovery"])],
    ids=["primary-raises", "recovery-raises"],
)
def test_c12_the_loader_default_still_ends_quietly(store, expected_kinds, monkeypatch):
    monkeypatch.setattr(settings, "docStoreConn", store, raising=False)
    monkeypatch.setattr(th, "thread_pool_exec", _direct)

    async def _collect():
        return [b async for b in th.TaskHandler._load_chunks_for_doc("t1", "kb1", "d0", batch_size=64)]

    assert asyncio.run(_collect()) == []
    assert [k for k, _, _ in store.queries] == expected_kinds, "the raising query must be the one reached"


# ---- C13: a cancel at the end of Phase 1 wins over the failure verdict (diff review r1) ----


def test_c13_a_cancel_after_phase_one_wins_over_the_failure_verdict(env):
    _docs(env, 1)
    env.doc_script = {"d0": "error"}
    env.cancel_from_check = 2  # check 1 is the Phase-1 gate; check 2 follows Phase 1
    exc, _ = _run(env)
    assert exc is None, f"a cancelled run must not be reported as failed: {exc!r}"
    assert _final(env) == (-1, "skill: task has been canceled")
    assert env.persisted == []


# ---- Invariant 312 (RC-460): a clustering error is reported, not a clean success ----

CLUSTERING_ERROR = ValueError("scripted clustering failure")


def _scripted_clustering(monkeypatch, steps):
    """Call n takes ``steps[n]``: a label list to return, or an exception to raise. Returns the layer sizes seen."""
    seen = []

    def _clustering(self, embeddings, random_state, task_id=""):
        step = steps[len(seen)]
        seen.append(len(embeddings))
        if isinstance(step, BaseException):
            raise step
        assert len(embeddings) == len(step), "the scripted labels must match the layer"
        return len(set(step)), list(step)

    monkeypatch.setattr(raptor_mod.RecursiveAbstractiveProcessing4TreeOrganizedRetrieval, "clustering", _clustering)
    return seen


def test_d1_inv312_a_clustering_error_at_layer_zero_keeps_the_leaves_and_says_so(env, monkeypatch):
    ids = _docs(env, 9)
    seen = _scripted_clustering(monkeypatch, [CLUSTERING_ERROR])
    exc, _ = _run(env)
    assert exc is None, repr(exc)
    assert seen == [9]
    _roots_are_the_leaves(env, ids)
    prog, msg = _final(env)
    assert prog == 1.0 and msg.endswith("; clustering failed at layer 0"), msg
    assert "summary failure" not in msg, msg


def test_d2_inv312_a_clustering_error_at_layer_one_keeps_layer_one_and_says_so(env, monkeypatch):
    ids = _docs(env, 18)
    pairs = [i // 2 for i in range(18)]  # 9 buckets of two leaves: layer 1 still has more than SKILL_MAX_TOP_CLUSTERS
    seen = _scripted_clustering(monkeypatch, [pairs, CLUSTERING_ERROR])
    exc, _ = _run(env)
    assert exc is None, repr(exc)
    assert seen == [18, 9]
    rows = _skill_rows(env)
    roots = [r for r in rows if not r["parent_kwd"]]
    leaves = [r for r in rows if r["parent_kwd"]]
    assert len(rows) == 27, "9 layer-1 roots and their 18 leaves are all persisted"
    assert len(roots) == 9 and all(r["depth_int"] == 1 for r in roots), "the roots are the finished layer 1"
    assert sorted(d for r in roots for d in r["source_doc_ids"]) == sorted(ids)
    assert len(leaves) == 18 and all(r["depth_int"] == 0 for r in leaves)
    assert sorted(d for r in leaves for d in r["source_doc_ids"]) == sorted(ids), "18 distinct leaves, one per document"
    root_by_name = {r["skill_kwd"]: r for r in roots}
    for name, root in root_by_name.items():
        children = sorted(r["skill_kwd"] for r in leaves if r["parent_kwd"] == name)
        assert len(children) == 2 and children == sorted(root["children_kwd"]), "each root lists exactly its own leaves"
        child_docs = sorted(d for r in leaves if r["parent_kwd"] == name for d in r["source_doc_ids"])
        assert child_docs == sorted(root["source_doc_ids"])
    (skill_all,) = [r for r in env.persisted[0] if r.get("compile_kwd") == "skill_all"]
    tree = json.loads(skill_all["skill_with_weight"])
    assert sorted(n["skill_kwd"] for n in tree) == sorted(root_by_name)
    for n in tree:
        assert sorted(c["skill_kwd"] for c in n["children_kwd"]) == sorted(root_by_name[n["skill_kwd"]]["children_kwd"])
    prog, msg = _final(env)
    assert prog == 1.0 and msg.endswith("; clustering failed at layer 1"), msg
    assert "summary failure" not in msg, msg


def test_d3_inv312_a_clustering_error_and_a_summary_failure_are_both_reported(env, monkeypatch):
    ids = _docs(env, 10)
    env.doc_script = {"d0": "error"}
    seen = _scripted_clustering(monkeypatch, [CLUSTERING_ERROR])
    exc, _ = _run(env)
    assert exc is None, repr(exc)
    assert seen == [9]
    _roots_are_the_leaves(env, ids[1:])
    prog, msg = _final(env)
    assert prog == 1.0 and msg.endswith("; clustering failed at layer 0; 1 summary failure(s)"), msg


def test_d4_inv312_a_clustering_without_reduction_stays_a_clean_stop(env, monkeypatch):
    ids = _docs(env, 9)
    seen = _scripted_clustering(monkeypatch, [list(range(9))])
    exc, _ = _run(env)
    assert exc is None, repr(exc)
    assert seen == [9]
    _roots_are_the_leaves(env, ids)
    prog, msg = _final(env)
    assert prog == 1.0 and msg.startswith("skill: built") and "failed" not in msg and "failure" not in msg, msg
