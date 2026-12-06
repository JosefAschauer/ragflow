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
"""Slice 3b-2: per-document artifact-enrichment queue builder + skip-queue guards
+ reparse-stale version clear. Off by default; every path a strict no-op with the
gate off (uses the REAL gate function with empty configs, not a mocked False)."""

import warnings
from types import SimpleNamespace

warnings.filterwarnings("ignore")


def _install_queue_harness(monkeypatch, kb_parser_config, tasks, locks=(), vision_generation=0):
    """Wire DocumentService._maybe_queue_artifact_enrichment against in-memory
    state. ``locks`` = Redis keys currently held. Returns (inserted, queued) capture lists."""
    from api.db.services import document_service
    from api.db.services.document_service import DocumentService
    from api.db.services import task_service

    inserted = []
    queued = []

    monkeypatch.setattr(
        document_service.KnowledgebaseService, "get_by_id",
        lambda _id: (True, SimpleNamespace(parser_config=kb_parser_config, vision_generation=vision_generation)),
    )
    monkeypatch.setattr(task_service.TaskService, "query", staticmethod(lambda **_k: list(tasks)))
    monkeypatch.setattr(document_service, "bulk_insert_into_db", lambda _model, rows, _replace: inserted.extend(rows))
    held = set(locks)
    monkeypatch.setattr(
        document_service,
        "REDIS_CONN",
        SimpleNamespace(
            queue_product=lambda name, message: queued.append((name, message)) or True,
            REDIS=SimpleNamespace(exists=lambda key: int(key in held)),
        ),
    )
    monkeypatch.setattr(document_service.settings, "get_svr_queue_name", lambda priority, suffix: f"q:{priority}:{suffix}")
    # begin2parse must NEVER be called by the queue builder (it would flip run).
    monkeypatch.setattr(DocumentService, "begin2parse", lambda *a, **k: (_ for _ in ()).throw(AssertionError("begin2parse must not be called by the enrichment queue builder")))
    return inserted, queued


def test_gate_off_by_default_does_not_queue(monkeypatch):
    """Empty configs -> REAL is_artifact_enrichment_enabled_for_doc returns False
    -> nothing queued. (Not a mocked-False: proves the default-off wiring.)"""
    from api.db.services.document_service import DocumentService

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", parser_config={}, artifact_enrichment_version=None)
    inserted, queued = _install_queue_harness(monkeypatch, kb_parser_config={}, tasks=[])
    DocumentService._maybe_queue_artifact_enrichment({"id": "doc-1"}, doc)
    assert inserted == [] and queued == []


def test_gate_on_queues_one_common_stream_task(monkeypatch):
    """Gate on, no stored version, no in-flight row -> exactly one enrichment task
    queued onto the `common` stream with task_type set and progress 0."""
    from api.db.services.document_service import DocumentService

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", parser_config={}, artifact_enrichment_version=None)
    inserted, queued = _install_queue_harness(monkeypatch, kb_parser_config={"artifact_enrichment_enabled": True}, tasks=[])
    DocumentService._maybe_queue_artifact_enrichment({"id": "doc-1", "priority": 0}, doc)

    assert len(inserted) == 1 and len(queued) == 1
    name, msg = queued[0]
    assert name.endswith(":common")  # NOT a typed stream
    assert msg["task_type"] == "artifact_enrichment"
    assert msg["doc_id"] == "doc-1"
    assert msg["progress"] == 0.0
    assert "doc_ids" not in msg  # per-document, not KB fan-out


def test_rc267_enrichment_task_carries_the_generation_of_the_row_it_decided_on(monkeypatch):
    """RC-267 T3: the stamp comes from the dataset row the gate read (its settings and its generation together)."""
    from api.db.services.document_service import DocumentService

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", parser_config={}, artifact_enrichment_version=None)
    inserted, _queued = _install_queue_harness(monkeypatch, kb_parser_config={"artifact_enrichment_enabled": True}, tasks=[], vision_generation=5)
    DocumentService._maybe_queue_artifact_enrichment({"id": "doc-1", "priority": 0}, doc)
    assert inserted[0]["vision_generation"] == 5


def test_gate_on_skips_when_version_already_current(monkeypatch):
    """Skip-queue #1: stored version == current analysis version -> no re-queue."""
    from api.db.services.document_service import DocumentService
    from common.constants import ARTIFACT_ENRICHMENT_ANALYSIS_VERSION

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", parser_config={}, artifact_enrichment_version=ARTIFACT_ENRICHMENT_ANALYSIS_VERSION)
    inserted, queued = _install_queue_harness(monkeypatch, kb_parser_config={"artifact_enrichment_enabled": True}, tasks=[])
    DocumentService._maybe_queue_artifact_enrichment({"id": "doc-1"}, doc)
    assert inserted == [] and queued == []


def test_gate_on_skips_when_enrichment_in_flight(monkeypatch):
    """Skip-queue #2: a non-terminal (0 / 0.05 / None) enrichment row already in
    flight blocks a re-queue."""
    from api.db.services.document_service import DocumentService

    for prog in (0.0, 0.05, None):
        doc = SimpleNamespace(id="doc-1", kb_id="kb-1", parser_config={}, artifact_enrichment_version=None)
        tasks = [SimpleNamespace(task_type="artifact_enrichment", progress=prog)]
        inserted, queued = _install_queue_harness(monkeypatch, kb_parser_config={"artifact_enrichment_enabled": True}, tasks=tasks)
        DocumentService._maybe_queue_artifact_enrichment({"id": "doc-1"}, doc)
        assert inserted == [] and queued == [], f"progress={prog!r} should be in-flight"


def test_held_enrichment_lock_blocks_requeue_even_with_only_terminal_rows(monkeypatch):
    """Skip-queue #3 (2026-09-23): a restart kills the worker, its row goes terminal, but its
    lock lease still runs. Every task queued then abandoned at the lock (-1) and was re-queued
    on the next poll — 2,171 tasks for one doc in 6 minutes. The held lock must block the queue."""
    from api.db.services.document_service import DocumentService
    from rag.utils.vision_rag import artifact_enrichment_lock_key

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", parser_config={}, artifact_enrichment_version=None)
    tasks = [SimpleNamespace(task_type="artifact_enrichment", progress=-1)]
    inserted, queued = _install_queue_harness(
        monkeypatch, kb_parser_config={"artifact_enrichment_enabled": True}, tasks=tasks,
        locks={artifact_enrichment_lock_key("kb-1", "doc-1")},
    )
    DocumentService._maybe_queue_artifact_enrichment({"id": "doc-1"}, doc)
    assert inserted == [] and queued == []

    # the same doc with the lease gone queues exactly one task again
    inserted, queued = _install_queue_harness(
        monkeypatch, kb_parser_config={"artifact_enrichment_enabled": True}, tasks=tasks, locks=(),
    )
    DocumentService._maybe_queue_artifact_enrichment({"id": "doc-1"}, doc)
    assert len(inserted) == 1 and len(queued) == 1


def test_gate_on_requeues_when_only_terminal_rows(monkeypatch):
    """Terminal enrichment rows (progress -1 failed / 1 done) do NOT block a new
    queue: after a failure or a stale-version completion the builder allows a
    re-run. (The unbounded loop is prevented separately by get_unfinished_docs,
    which does not re-select a DONE doc whose only task row is progress==-1.)"""
    from api.db.services.document_service import DocumentService

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", parser_config={}, artifact_enrichment_version=None)
    tasks = [
        SimpleNamespace(task_type="artifact_enrichment", progress=-1),
        SimpleNamespace(task_type="artifact_enrichment", progress=1),
        SimpleNamespace(task_type="chunk", progress=1),
    ]
    inserted, queued = _install_queue_harness(monkeypatch, kb_parser_config={"artifact_enrichment_enabled": True}, tasks=tasks)
    DocumentService._maybe_queue_artifact_enrichment({"id": "doc-1"}, doc)
    assert len(queued) == 1


def test_doc_level_optout_beats_kb_on(monkeypatch):
    """RAW-config precedence via the real gate: doc opt-out (False) wins over
    KB-on, so nothing is queued for an opted-out doc even in an enabled KB."""
    from api.db.services.document_service import DocumentService

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", parser_config={"artifact_enrichment_enabled": False}, artifact_enrichment_version=None)
    inserted, queued = _install_queue_harness(monkeypatch, kb_parser_config={"artifact_enrichment_enabled": True}, tasks=[])
    DocumentService._maybe_queue_artifact_enrichment({"id": "doc-1"}, doc)
    assert inserted == [] and queued == []


# ---- begin2parse reparse-stale version clear ----

def _capture_begin2parse_info(monkeypatch):
    from api.db.services.document_service import DocumentService

    captured = {}

    class _Expr:
        def __and__(self, _o):
            return self

        def __or__(self, _o):
            return self

    class _Field(_Expr):
        def __eq__(self, _o):
            return _Expr()

        def __ne__(self, _o):
            return _Expr()

        def is_null(self, _v):
            return _Expr()

    class _Q:
        def where(self, *_a):
            return self

        def execute(self):
            return 1

    class _Model:
        id = _Field()
        run = _Field()

        @staticmethod
        def update(info):
            captured["info"] = info
            return _Q()

    monkeypatch.setattr(DocumentService, "model", _Model)
    # RC-51 (invariant 216) side effect, pinned in test_enrichment_decisions_cleanup_inv216.py.
    monkeypatch.setattr(DocumentService, "get_knowledgebase_id", classmethod(lambda cls, _d: "kb-1"))
    monkeypatch.setattr(DocumentService, "drop_artifact_enrichment_vlm_decisions", staticmethod(lambda *_a: None))
    return captured


def test_begin2parse_clears_enrichment_version_on_real_parse(monkeypatch):
    """Reparse-stale (RFC §4): a real parse start (keep_progress=False) clears the
    stored analysis version so the freshly parsed content re-enriches."""
    from api.db.services.document_service import DocumentService

    captured = _capture_begin2parse_info(monkeypatch)
    DocumentService.begin2parse("doc-1", keep_progress=False)
    assert captured["info"]["artifact_enrichment_version"] == ""


def test_begin2parse_keeps_enrichment_version_for_raptor_graph(monkeypatch):
    """keep_progress=True (raptor/graphrag/mindmap) is NOT a reparse and must NOT
    clear the enrichment version (or the doc's own tail tasks would wipe it)."""
    from api.db.services.document_service import DocumentService

    captured = _capture_begin2parse_info(monkeypatch)
    DocumentService.begin2parse("doc-1", keep_progress=True)
    assert "artifact_enrichment_version" not in captured["info"]


# ---- review A / finding 1: failed-enrichment resweep (selection re-fires the guarded queue) ----

def test_resweep_requeues_failed_enrichment_on_done_doc(monkeypatch):
    """A DONE doc with only a terminal (-1) enrichment task + a stale version is re-queued by the
    resweep — get_unfinished_docs would never re-select it. The queue guards still run."""
    from api.db.services.document_service import DocumentService
    from common.constants import TaskStatus

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", run=TaskStatus.DONE.value, parser_config={}, artifact_enrichment_version=None)
    inserted, queued = _install_queue_harness(
        monkeypatch, kb_parser_config={"artifact_enrichment_enabled": True},
        tasks=[SimpleNamespace(task_type="artifact_enrichment", progress=-1)],
    )
    monkeypatch.setattr(DocumentService, "get_docs_needing_enrichment_resweep", classmethod(lambda cls: [{"id": "doc-1"}]))
    monkeypatch.setattr(DocumentService, "get_by_id", staticmethod(lambda _id: (True, doc)))
    DocumentService._resweep_artifact_enrichment()
    assert len(queued) == 1 and queued[0][1]["task_type"] == "artifact_enrichment"


def test_resweep_skips_reparsing_doc(monkeypatch):
    """A doc that started reparsing since selection (run != DONE) is left to its own run — the
    resweep must not queue enrichment for it (reparse TOCTOU narrowing)."""
    from api.db.services.document_service import DocumentService
    from common.constants import TaskStatus

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", run=TaskStatus.RUNNING.value, parser_config={}, artifact_enrichment_version=None)
    inserted, queued = _install_queue_harness(
        monkeypatch, kb_parser_config={"artifact_enrichment_enabled": True},
        tasks=[SimpleNamespace(task_type="artifact_enrichment", progress=-1)],
    )
    monkeypatch.setattr(DocumentService, "get_docs_needing_enrichment_resweep", classmethod(lambda cls: [{"id": "doc-1"}]))
    monkeypatch.setattr(DocumentService, "get_by_id", staticmethod(lambda _id: (True, doc)))
    DocumentService._resweep_artifact_enrichment()
    assert queued == []


def test_resweep_swallows_per_doc_exception(monkeypatch):
    """A fetch error on one doc must not break the poll (non-fatal)."""
    from api.db.services.document_service import DocumentService

    def _boom(_id):
        raise RuntimeError("db hiccup")

    monkeypatch.setattr(DocumentService, "get_docs_needing_enrichment_resweep", classmethod(lambda cls: [{"id": "doc-1"}]))
    monkeypatch.setattr(DocumentService, "get_by_id", staticmethod(_boom))
    DocumentService._resweep_artifact_enrichment()  # must not raise


# ---- config-change backfill: _enrichment_eligible_kbs selection (no reparse needed) ----

def test_eligible_kbs_selects_enrichment_or_heading_enabled_with_expected_version():
    """A KB with enrichment (or heading-prefix) enabled at the KB level is eligible for backfill,
    paired with the version an INHERITING doc should carry once enriched; a KB that enabled neither
    is excluded. This is what lets 'enable on my existing dataset' re-enrich without a reparse."""
    from api.db.services.document_service import DocumentService
    from rag.utils.vision_rag import expected_artifact_enrichment_version

    kbs = [
        SimpleNamespace(id="kb-enrich", parser_config={"artifact_enrichment_enabled": True}),
        SimpleNamespace(id="kb-heading", parser_config={"artifact_heading_prefix_enabled": True}),
        SimpleNamespace(id="kb-off", parser_config={"artifact_enrichment_enabled": False}),
        SimpleNamespace(id="kb-none", parser_config={}),
    ]
    eligible = dict(DocumentService._enrichment_eligible_kbs(kbs))
    assert set(eligible) == {"kb-enrich", "kb-heading"}
    # the paired version is the KB-inherit expected (what a stale inheriting doc is compared against)
    assert eligible["kb-enrich"] == expected_artifact_enrichment_version(None, {"artifact_enrichment_enabled": True})
    assert eligible["kb-heading"] == expected_artifact_enrichment_version(None, {"artifact_heading_prefix_enabled": True})
    assert eligible["kb-heading"].endswith(".hp1")


def test_resweep_backfills_version_stale_doc_after_config_change(monkeypatch):
    """The end-to-end intent: a DONE doc selected by the resweep (stale version from a config change,
    NO failed task) is re-queued by the guarded helper — no reparse involved."""
    from api.db.services.document_service import DocumentService
    from common.constants import TaskStatus

    doc = SimpleNamespace(id="doc-9", kb_id="kb-1", run=TaskStatus.DONE.value, parser_config={}, artifact_enrichment_version="3")
    inserted, queued = _install_queue_harness(
        monkeypatch,
        kb_parser_config={"artifact_enrichment_enabled": True, "artifact_enrichment_vlm_model": "qwen-vl"},
        tasks=[],  # no failed task — pure config-change backfill
    )
    monkeypatch.setattr(DocumentService, "get_docs_needing_enrichment_resweep", classmethod(lambda cls: [{"id": "doc-9"}]))
    monkeypatch.setattr(DocumentService, "get_by_id", staticmethod(lambda _id: (True, doc)))
    DocumentService._resweep_artifact_enrichment()
    assert len(queued) == 1  # stored "3" != expected "3.vlm1.<hash>" -> re-queued without a reparse


# ---- per-doc override RESET: delete enrichment keys so the doc inherits the dataset ----

def test_apply_enrichment_override_reset_removes_only_allowlisted_keys():
    from api.db.services.document_service import DocumentService
    pc = {"artifact_enrichment_enabled": False, "artifact_enrichment_vlm_model": "qwen-vl",
          "artifact_heading_prefix_enabled": True, "chunk_token_num": 512}
    removed = DocumentService.apply_enrichment_override_reset(
        pc, ["artifact_enrichment_enabled", "artifact_heading_prefix_enabled", "chunk_token_num"])
    assert removed is True
    # the two enrichment keys are deleted (inherit dataset); a non-allowlisted key is NOT touched
    assert "artifact_enrichment_enabled" not in pc
    assert "artifact_heading_prefix_enabled" not in pc
    assert pc["chunk_token_num"] == 512  # never deletes outside the allowlist
    assert pc["artifact_enrichment_vlm_model"] == "qwen-vl"  # not in the reset list


def test_apply_enrichment_override_reset_noop_when_empty():
    from api.db.services.document_service import DocumentService
    pc = {"artifact_enrichment_enabled": True}
    assert DocumentService.apply_enrichment_override_reset(pc, []) is False
    assert DocumentService.apply_enrichment_override_reset(pc, None) is False
    assert pc == {"artifact_enrichment_enabled": True}  # untouched


def test_reset_then_trigger_backfills_on_inherit(monkeypatch):
    # End-to-end shape: a doc had a per-doc opt-out; resetting it (delete key) is a CHANGE vs old ->
    # the trigger fires and the guarded helper re-enriches under the (now-inherited) dataset setting.
    from api.db.services.document_service import DocumentService
    from common.constants import TaskStatus
    old_pc = {"artifact_enrichment_enabled": False}
    new_pc = dict(old_pc)
    DocumentService.apply_enrichment_override_reset(new_pc, ["artifact_enrichment_enabled"])
    assert new_pc == {}  # key removed -> inherit
    # The doc was opted OUT, so it was never enriched -> version empty. Reset -> inherits dataset ON.
    doc = _doc(TaskStatus.DONE.value, new_pc, version=None, kb_pc={"artifact_enrichment_enabled": True})
    inserted, queued = _install_trigger_harness(monkeypatch, doc, tasks=[])
    DocumentService.trigger_enrichment_backfill_on_config_change("doc-1", old_pc, new_pc)
    assert len(queued) == 1  # reset -> inherits dataset ON, version stale -> re-enriched, no reparse


# ---- per-doc override: write-site backfill trigger (config change re-enriches without reparse) ----

def _install_trigger_harness(monkeypatch, doc, tasks):
    """Wire trigger_enrichment_backfill_on_config_change: get_by_id returns the (post-write) doc, and
    the queue harness captures whether _maybe_queue actually enqueues."""
    from api.db.services.document_service import DocumentService
    inserted, queued = _install_queue_harness(
        monkeypatch, kb_parser_config=doc._kb_pc, tasks=tasks)
    monkeypatch.setattr(DocumentService, "get_by_id", staticmethod(lambda _id: (True, doc)))
    return inserted, queued


def _doc(run, parser_config, version=None, kb_pc=None):
    d = SimpleNamespace(id="doc-1", kb_id="kb-1", run=run, parser_config=parser_config,
                        artifact_enrichment_version=version, priority=0)
    d._kb_pc = kb_pc if kb_pc is not None else {}
    return d


def test_trigger_requeues_when_enrichment_key_changed_on_done_doc(monkeypatch):
    from api.db.services.document_service import DocumentService
    from common.constants import TaskStatus
    # doc now carries a per-doc VLM model override (persisted); KB has enrichment on.
    doc = _doc(TaskStatus.DONE.value, {"artifact_enrichment_vlm_model": "qwen-vl"}, version="3",
               kb_pc={"artifact_enrichment_enabled": True})
    inserted, queued = _install_trigger_harness(monkeypatch, doc, tasks=[])
    DocumentService.trigger_enrichment_backfill_on_config_change(
        "doc-1", old_parser_config={}, new_parser_config={"artifact_enrichment_vlm_model": "qwen-vl"})
    assert len(queued) == 1  # override change on a DONE doc -> re-enriched, no reparse


def test_trigger_noop_when_no_enrichment_key_changed(monkeypatch):
    from api.db.services.document_service import DocumentService
    from common.constants import TaskStatus
    # version is STALE (None) + enrichment enabled, so IF the change-detection guard were dropped the
    # trigger WOULD queue — this makes the guard load-bearing (a non-enrichment-key change must NOT
    # re-enqueue on every doc save).
    doc = _doc(TaskStatus.DONE.value, {"chunk_token_num": 512}, version=None,
               kb_pc={"artifact_enrichment_enabled": True})
    inserted, queued = _install_trigger_harness(monkeypatch, doc, tasks=[])
    DocumentService.trigger_enrichment_backfill_on_config_change(
        "doc-1", old_parser_config={"chunk_token_num": 256}, new_parser_config={"chunk_token_num": 512})
    assert queued == []  # only a non-enrichment key changed -> no re-queue despite stale version


def test_trigger_noop_when_doc_not_done(monkeypatch):
    from api.db.services.document_service import DocumentService
    from common.constants import TaskStatus
    doc = _doc(TaskStatus.RUNNING.value, {"artifact_enrichment_enabled": True},
               kb_pc={"artifact_enrichment_enabled": True})
    inserted, queued = _install_trigger_harness(monkeypatch, doc, tasks=[])
    DocumentService.trigger_enrichment_backfill_on_config_change(
        "doc-1", old_parser_config={}, new_parser_config={"artifact_enrichment_enabled": True})
    assert queued == []  # mid-parse: its own settle enriches the fresh content


def test_trigger_doc_optout_change_safely_no_ops(monkeypatch):
    from api.db.services.document_service import DocumentService
    from common.constants import TaskStatus
    # doc opts OUT at the doc level; the guarded helper declines (disabled) -> no queue, no raise.
    doc = _doc(TaskStatus.DONE.value, {"artifact_enrichment_enabled": False},
               kb_pc={"artifact_enrichment_enabled": True})
    inserted, queued = _install_trigger_harness(monkeypatch, doc, tasks=[])
    DocumentService.trigger_enrichment_backfill_on_config_change(
        "doc-1", old_parser_config={}, new_parser_config={"artifact_enrichment_enabled": False})
    assert queued == []


def test_eligible_kbs_empty_when_none_enabled():
    """No enrichment/heading-enabled KB -> no eligible tuples -> the resweep query short-circuits to
    [] (steady-state no-op; the selection never scans docs when nothing is enabled)."""
    from api.db.services.document_service import DocumentService

    kbs = [SimpleNamespace(id="kb-off", parser_config={"artifact_enrichment_enabled": False}),
           SimpleNamespace(id="kb-none", parser_config={})]
    assert DocumentService._enrichment_eligible_kbs(kbs) == []
