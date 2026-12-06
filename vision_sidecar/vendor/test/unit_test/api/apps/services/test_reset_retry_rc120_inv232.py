#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
"""RC-120 / RC-121 (invariant 232): a document PATCH whose reset fails part-way can be completed by a retry.

The reset writes every field a retry's planner reads (parser_id, pipeline_id, parser_config) last, after every
fallible cleanup, in one transaction that locks the row and checks it is still UNSTART; the PATCH runs its resets
before the metadata, rename and config writes and hands each reset its config write. The database here is an
in-memory row and a fake transaction, never the container's MySQL."""

import ast
import importlib.util
import os
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from common.constants import TaskStatus

REPO = Path(os.environ.get("INV232_SOURCE_ROOT") or Path(__file__).resolve().parents[5])
_SOURCE = Path(__file__).resolve().parents[5] / "api" / "apps" / "services" / "document_api_service.py"
_SPEC = importlib.util.spec_from_file_location("document_api_service_rc120", _SOURCE)
svc = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(svc)

pytestmark = pytest.mark.p1


# --- an in-memory document row behind the locked transaction ------------------------------------------------


class _Field:
    def __eq__(self, other):
        return other

    __hash__ = object.__hash__


class _Store:
    """The document row, its task rows and a transaction that rolls both back on an exception."""

    def __init__(self, row, tasks):
        self.row = row
        self.tasks = tasks
        self.updates = []
        self.transactions = 0
        self.in_tx = False
        self.events = []

    @contextmanager
    def atomic(self):
        self.transactions += 1
        saved_row, saved_tasks = dict(vars(self.row)), list(self.tasks)
        self.in_tx = True
        try:
            yield
        except BaseException:
            vars(self.row).clear()
            vars(self.row).update(saved_row)
            self.tasks = saved_tasks
            raise
        finally:
            self.in_tx = False


def _fake_document(store):
    class _Query:
        def where(self, _doc_id):
            return self

        def for_update(self):
            store.events.append("lock_document")
            return self

        def first(self):
            return SimpleNamespace(**vars(store.row)) if store.row else None

    class _Update:
        def __init__(self, fields):
            self.fields = fields

        def where(self, _doc_id):
            return self

        def execute(self):
            store.updates.append(dict(self.fields))
            for key, value in self.fields.items():
                setattr(store.row, key, value)
            return 1

    return SimpleNamespace(id=_Field(), run=_Field(), select=lambda *_cols: _Query(), update=lambda **fields: _Update(fields))


def _fake_task(store):
    class _Query:
        def where(self, _doc_id):
            return self

        def for_update(self):
            store.events.append("lock_tasks")
            return self

        def __iter__(self):
            return iter([SimpleNamespace(**vars(t)) for t in store.tasks])

    return SimpleNamespace(id=_Field(), doc_id=_Field(), task_type=_Field(), progress=_Field(), select=lambda *_cols: _Query())


def _task(task_id, task_type, progress):
    return SimpleNamespace(id=task_id, task_type=task_type, progress=progress)


def _harness(monkeypatch, *, vision_failures=0, meta_failures=0, stamp_running=False, tasks=None, run=TaskStatus.DONE.value,
             delete_rows_raises=False):
    row = SimpleNamespace(id="doc-1", kb_id="kb-1", run=run, parser_id="naive", pipeline_id="",
                          parser_config={"chunk_token_num": 7, "ext": {"legacy": 1}})
    store = _Store(row, list(tasks or []))
    calls = {"vision": 0, "meta": 0}

    def update_in_transaction(_doc_id, fields):
        assert store.in_tx, "the UNSTART write must be inside the reset's transaction"
        store.events.append("unstart")
        for key, value in fields.items():
            setattr(row, key, value)
        return 1

    def delete_rows(task_ids):
        assert store.in_tx, "the row delete must be inside the reset's transaction"
        store.events.append("delete_rows")
        if delete_rows_raises:
            raise RuntimeError("row delete failed")
        store.tasks = [t for t in store.tasks if t.id not in set(task_ids)]
        return len(task_ids)

    def flag(_doc):
        assert not store.in_tx, "the lease flag is Redis, outside the transaction"
        store.events.append("flag")

    def query(**_k):
        # A connection context inside the open transaction raises in production (closing it there is refused).
        if store.in_tx:
            raise RuntimeError("connection context inside a transaction")
        return list(store.tasks)

    def delete_vision(*_a, **_k):
        store.events.append("vision_delete")
        calls["vision"] += 1
        if calls["vision"] <= vision_failures:
            raise RuntimeError("vision delete failed")

    def delete_meta(*_a, **_k):
        calls["meta"] += 1
        if stamp_running:
            row.run = TaskStatus.RUNNING.value  # a parse started during the reset
        return calls["meta"] > meta_failures

    def update_by_id(*_a, **_k):
        raise AssertionError("the reset's first write is update_by_id_in_transaction (C3)")

    from api.db.services import doc_metadata_service

    monkeypatch.setattr(svc, "DB", store)
    monkeypatch.setattr(svc, "Document", _fake_document(store))
    monkeypatch.setattr(svc, "Task", _fake_task(store))
    monkeypatch.setattr(svc.TaskService, "query", query)
    monkeypatch.setattr(svc.DocumentService, "update_by_id", update_by_id)
    monkeypatch.setattr(svc.DocumentService, "update_by_id_in_transaction", update_in_transaction)
    monkeypatch.setattr(svc.DocumentService, "delete_task_rows_in_transaction", delete_rows)
    monkeypatch.setattr(svc.DocumentService, "flag_lease_holder_for_reparse", flag)
    monkeypatch.setattr(svc, "release_reparse_counters", lambda _doc_id: store.events.append("release_counters"))
    monkeypatch.setattr(svc.settings, "docStoreConn", SimpleNamespace(index_exist=lambda *_a: False), raising=False)
    monkeypatch.setattr(svc.DocumentService, "delete_vision_points_by_doc_id", delete_vision)
    monkeypatch.setattr(doc_metadata_service.DocMetadataService, "delete_document_metadata", delete_meta)
    monkeypatch.setattr(svc.DocumentService, "delete_chunk_images", lambda *_a, **_k: None)
    # RC-267: the reset reads the dataset's vision generation once for both vision deletes.
    monkeypatch.setattr(svc.KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, kb_id: 0))
    return row, store


def _doc(row):
    return SimpleNamespace(id=row.id, kb_id=row.kb_id, run=row.run, parser_id=row.parser_id,
                           pipeline_id=row.pipeline_id, parser_config=dict(row.parser_config))


OVERRIDE = {"ocr_override": {"scan_policy": "force"}}


# --- the reset ----------------------------------------------------------------------------------------------------


DONE_ROWS = [_task("page-1", "", 1.0), _task("page-2", None, 1.0), _task("raptor-1", "raptor", 1.0)]


def test_config_reset_failing_after_the_cleanups_leaves_the_old_config_and_the_retry_writes_it(monkeypatch):
    # C3 pin 7: a store wipe that raises leaves UNSTART with no task rows (seeded first, checked gone).
    row, store = _harness(monkeypatch, vision_failures=1, tasks=DONE_ROWS)
    with pytest.raises(RuntimeError):
        svc.reset_document_for_reparse(_doc(row), "tenant-1", parser_config=OVERRIDE)
    assert row.parser_config == {"chunk_token_num": 7, "ext": {"legacy": 1}}
    assert row.run == TaskStatus.UNSTART.value  # the failed reset stays visible as unparsed
    assert store.tasks == []
    assert svc.reset_document_for_reparse(_doc(row), "tenant-1", parser_config=OVERRIDE) is None
    assert row.parser_config["ocr_override"] == {"scan_policy": "force"} and row.parser_config["chunk_token_num"] == 7


def test_method_switch_failing_after_the_cleanups_leaves_the_old_method_and_the_retry_writes_it(monkeypatch):
    # C3 pin 8: a cleanup that fails by its return value; the rows are gone after the first attempt, and the
    # retry wipes the stores again.
    row, store = _harness(monkeypatch, meta_failures=1, tasks=DONE_ROWS)
    result = svc.reset_document_for_reparse(_doc(row), "tenant-1", parser_id="book", pipeline_id="")
    assert result["message"] == "Failed to clean document metadata before reparsing."
    assert row.parser_id == "naive"
    assert store.tasks == [] and row.run == TaskStatus.UNSTART.value
    assert svc.reset_document_for_reparse(_doc(row), "tenant-1", parser_id="book", pipeline_id="") is None
    assert row.parser_id == "book"
    assert store.events.count("vision_delete") == 2


def test_a_parse_started_during_the_reset_is_refused_and_nothing_is_written(monkeypatch):
    row, store = _harness(monkeypatch, stamp_running=True)
    result = svc.reset_document_for_reparse(_doc(row), "tenant-1", parser_id="book", parser_config=OVERRIDE)
    assert result["message"] == "Document doc-1: a parse started during the reset; stop it and retry."
    assert store.updates == [] and row.parser_id == "naive" and "ocr_override" not in row.parser_config


def test_the_check_runs_with_nothing_to_write(monkeypatch):
    row, store = _harness(monkeypatch, stamp_running=True)
    result = svc.reset_document_for_reparse(_doc(row), "tenant-1")
    assert result["message"] == "Document doc-1: a parse started during the reset; stop it and retry."
    assert store.transactions == 2  # C3's first write (UNSTART + row delete), then this locked check


def test_remove_keys_alone_are_written(monkeypatch):
    row, _ = _harness(monkeypatch)
    assert svc.reset_document_for_reparse(_doc(row), "tenant-1", remove_keys=["ext"]) is None
    assert row.parser_config == {"chunk_token_num": 7}


def test_the_locked_write_stamps_update_time_and_date(monkeypatch):
    row, store = _harness(monkeypatch)
    assert svc.reset_document_for_reparse(_doc(row), "tenant-1", pipeline_id="") is None
    (fields,) = store.updates
    assert set(fields) == {"pipeline_id", "update_time", "update_date"}


def test_planner_fields_are_never_in_the_first_row_write(monkeypatch):
    row, _ = _harness(monkeypatch, vision_failures=1)
    first = []
    real = svc.DocumentService.update_by_id_in_transaction
    monkeypatch.setattr(svc.DocumentService, "update_by_id_in_transaction",
                        lambda doc_id, fields: first.append(dict(fields)) or real(doc_id, fields))
    with pytest.raises(RuntimeError):
        svc.reset_document_for_reparse(_doc(row), "tenant-1", parser_id="book", pipeline_id="p-1", parser_config=OVERRIDE)
    assert first == [{"progress": 0, "progress_msg": "", "run": TaskStatus.UNSTART.value}]


# --- C3 (invariant 317): the first write deletes the task rows, under the locks, refusing an in-flight parse --------


def test_the_first_write_deletes_every_task_row_in_one_transaction_in_lock_order(monkeypatch):
    # Pins 4 and 3c: the lease flag before the transaction; the task rows locked before the document; the UNSTART
    # write and the row delete inside it, before any store wipe; the precondition applied to the rows read there
    # without opening a connection context (the harness's TaskService.query raises inside the transaction).
    row, store = _harness(monkeypatch, tasks=DONE_ROWS)
    assert svc.reset_document_for_reparse(_doc(row), "tenant-1", pipeline_id="") is None
    assert store.events[:6] == ["flag", "lock_tasks", "lock_document", "unstart", "delete_rows", "release_counters"]
    assert store.tasks == []


IN_FLIGHT = [
    ("chunking", _task("page-1", "", 0.5)),
    ("untyped", _task("page-1", None, 0.0)),
    ("dataflow", _task("df-1", "dataflow", 0.05)),
]


@pytest.mark.parametrize("label,in_flight", IN_FLIGHT, ids=[c[0] for c in IN_FLIGHT])
def test_an_in_flight_ingestion_row_refuses_the_reset_with_nothing_written(monkeypatch, label, in_flight):
    # Pin 3b: the PATCH read DONE, but an ingestion row is in flight now. Its worker would write into the stores
    # this reset wipes and never notice its row was gone, so the reset refuses before anything changes.
    row, store = _harness(monkeypatch, tasks=[_task("page-0", "", 1.0)])
    stale = _doc(row)
    store.tasks.append(in_flight)
    result = svc.reset_document_for_reparse(stale, "tenant-1", pipeline_id="")
    assert result["message"] == "Document doc-1: a parse of this document is still in flight; stop it and wait before reparsing."
    assert [t.id for t in store.tasks] == ["page-0", in_flight.id]
    assert row.run == TaskStatus.DONE.value
    assert "unstart" not in store.events and "delete_rows" not in store.events
    assert "release_counters" not in store.events and "vision_delete" not in store.events


def test_a_fresh_running_document_under_a_stale_done_read_is_refused(monkeypatch):
    # Pin 3b: the guard runs again on the row read under the lock, not on the caller's copy.
    row, store = _harness(monkeypatch, tasks=[_task("page-0", "", 1.0)])
    stale = _doc(row)
    row.run = TaskStatus.RUNNING.value
    result = svc.reset_document_for_reparse(stale, "tenant-1", pipeline_id="")
    assert result["message"] == "Document doc-1: the prior parse is still active or being cleaned; stop it and wait before reparsing."
    assert [t.id for t in store.tasks] == ["page-0"] and "vision_delete" not in store.events


def test_an_in_flight_additive_row_does_not_refuse_the_reset(monkeypatch):
    # Control: step A already flagged the additive run; only an ingestion row blocks.
    row, store = _harness(monkeypatch, tasks=[_task("page-0", "", 1.0), _task("raptor-1", "raptor", 0.4)])
    assert svc.reset_document_for_reparse(_doc(row), "tenant-1", pipeline_id="") is None
    assert store.tasks == [] and row.run == TaskStatus.UNSTART.value


def test_a_failed_row_delete_rolls_back_the_unstart_write_and_wipes_nothing(monkeypatch):
    # Pin 5: the UNSTART write and the row delete commit together or not at all; no store is touched.
    row, store = _harness(monkeypatch, tasks=DONE_ROWS, delete_rows_raises=True)
    result = svc.reset_document_for_reparse(_doc(row), "tenant-1", pipeline_id="")
    assert result["message"] == "Document doc-1: the reset could not start; nothing was changed, retry."
    assert row.run == TaskStatus.DONE.value and [t.id for t in store.tasks] == [t.id for t in DONE_ROWS]
    assert "release_counters" not in store.events and "vision_delete" not in store.events


@pytest.mark.parametrize("reset_kwargs", [{"pipeline_id": ""}, {"parser_id": "naive", "pipeline_id": ""}],
                         ids=["patch-pipeline-id-empty", "same-method-chunk-method-over-a-pipeline"])
def test_an_unchanged_digest_reset_leaves_no_row_for_the_next_parse_to_reuse(monkeypatch, reset_kwargs):
    # Pin 6 (C3-F2): both unchanged-digest PATCH paths reset without changing the chunking digest; a non-vision
    # parse would then reuse a completed row's chunk ids over the wiped index. Positive control: the rows the reset
    # found ARE reusable; after the reset there is none.
    from api.db.services.task_service import reuse_prev_task_chunks

    done = SimpleNamespace(id="page-1", task_type="", progress=1.0, from_page=0, to_page=12, digest="d1", chunk_ids="c1 c2")
    row, store = _harness(monkeypatch, tasks=[done])
    before = [dict(vars(t)) for t in store.tasks]
    assert reuse_prev_task_chunks({"from_page": 0, "to_page": 12, "digest": "d1"}, before, {}) == 2
    assert svc.reset_document_for_reparse(_doc(row), "tenant-1", **reset_kwargs) is None
    after = [dict(vars(t)) for t in store.tasks]
    assert reuse_prev_task_chunks({"from_page": 0, "to_page": 12, "digest": "d1"}, after, {}) == 0


@pytest.mark.parametrize("run", [TaskStatus.DONE.value, TaskStatus.UNSTART.value])
def test_a_reset_over_failed_ingestion_rows_deletes_them(monkeypatch, run):
    # Pin 9: -1 rows are not in flight; the reset leaves no row behind for a settle pass to finish.
    row, store = _harness(monkeypatch, run=run, tasks=[_task("page-1", "", -1), _task("page-2", "", 1.0)])
    assert svc.reset_document_for_reparse(_doc(row), "tenant-1", pipeline_id="") is None
    assert store.tasks == [] and row.run == TaskStatus.UNSTART.value


# --- update_chunk_method hands its reset the write (G1, G3) ----------------------------------------------------------


def _chunk_method_calls(monkeypatch):
    resets, writes = [], []
    monkeypatch.setattr(svc, "reset_document_for_reparse", lambda doc, tenant, **kw: resets.append(kw) or None)
    monkeypatch.setattr(svc.DocumentService, "update_parser_config", lambda *a, **kw: writes.append((a, kw)))
    return resets, writes


def _cm_doc(parser_id="naive", pipeline_id="", config=None):
    return SimpleNamespace(id="doc-1", parser_id=parser_id, pipeline_id=pipeline_id,
                           parser_config=config if config is not None else {"chunk_token_num": 7})


def test_method_change_reset_carries_the_patch_config_and_its_remove_keys(monkeypatch):
    resets, writes = _chunk_method_calls(monkeypatch)
    req = {"chunk_method": "book", "parser_config": {"chunk_token_num": 9}}
    assert svc.update_chunk_method(req, _cm_doc(), "tenant-1", remove_keys=["ext"]) is None
    assert resets == [{"parser_id": "book", "pipeline_id": "", "parser_config": {"chunk_token_num": 9}, "remove_keys": ["ext"]}]
    assert writes == []


def test_a_later_reset_carries_the_write_instead(monkeypatch):
    resets, writes = _chunk_method_calls(monkeypatch)
    req = {"chunk_method": "naive", "parser_config": {"chunk_token_num": 9}}
    assert svc.update_chunk_method(req, _cm_doc(pipeline_id="p-1"), "tenant-1", remove_keys=["ext"], carry_config=False) is None
    assert resets == [{"pipeline_id": ""}] and writes == []


def test_method_defaults_ride_the_reset_and_are_not_written_twice(monkeypatch):
    resets, writes = _chunk_method_calls(monkeypatch)
    req = {"chunk_method": "book"}
    doc = _cm_doc(config={"chunk_token_num": 7, "ext": {"legacy": 1}})
    assert svc.update_chunk_method(req, doc, "tenant-1") is None
    (kw,) = resets
    assert kw["remove_keys"] == ["ext"] and kw["parser_config"]["chunk_token_num"] == 7
    assert writes == []


def test_method_defaults_without_a_reset_are_written_directly(monkeypatch):
    resets, writes = _chunk_method_calls(monkeypatch)
    assert svc.update_chunk_method({"chunk_method": "naive"}, _cm_doc(), "tenant-1") is None
    assert resets == [] and len(writes) == 1


def test_method_defaults_without_a_reset_are_handed_back_when_deferred(monkeypatch):
    # Sol review: the PATCH makes this write after its metadata and rename, as before RC-120.
    resets, writes = _chunk_method_calls(monkeypatch)
    deferred = []
    doc = _cm_doc(config={"chunk_token_num": 7, "ext": {"legacy": 1}})
    assert svc.update_chunk_method({"chunk_method": "naive"}, doc, "tenant-1", deferred_defaults=deferred) is None
    assert resets == [] and writes == []
    ((config, keys),) = deferred
    assert keys == ["ext"] and config["chunk_token_num"] == 7


# --- the PATCH route's order (AST) -----------------------------------------------------------------------------------


def _update_document():
    tree = ast.parse((REPO / "api/apps/restful_apis/document_api.py").read_text())
    return next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "update_document")


def _calls(func, name):
    return [n for n in ast.walk(func) if isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", None)) == name]


def test_the_patch_resets_before_its_metadata_rename_and_config_writes():
    func = _update_document()
    (stop,) = _calls(func, "stop_additive_runs_for_reparse")
    resets = [*_calls(func, "reset_document_for_reparse"), *_calls(func, "update_chunk_method")]
    (rename,) = _calls(func, "update_document_name_only")
    config_writes = _calls(func, "update_parser_config")
    writes = [*_calls(func, "update_document_metadata"), rename, *config_writes]
    assert len(resets) == 4 and len(writes) == 4
    assert stop.lineno < min(r.lineno for r in resets)
    assert max(r.lineno for r in resets) < min(w.lineno for w in writes)
    assert rename.lineno < min(w.lineno for w in config_writes)


def test_every_patch_reset_carries_the_config_write():
    func = _update_document()
    for call in _calls(func, "reset_document_for_reparse"):
        assert any(kw.arg is None and ast.unparse(kw.value) == "carried" for kw in call.keywords), ast.unparse(call)
    (chunk_method,) = _calls(func, "update_chunk_method")
    kwargs = {kw.arg: ast.unparse(kw.value) for kw in chunk_method.keywords}
    assert kwargs == {"remove_keys": "parser_config_remove_keys", "carry_config": "not reset_again",
                      "deferred_defaults": "deferred_defaults"}


def test_the_route_writes_the_config_itself_only_without_a_reset():
    func = _update_document()
    parents = {child: parent for parent in ast.walk(func) for child in ast.iter_child_nodes(parent)}
    writes = _calls(func, "update_parser_config")
    assert len(writes) == 2  # the PATCH's own config, and the deferred chunk-method defaults
    for write in writes:
        node = write
        while not isinstance(node, ast.If):
            node = parents[node]
        assert ast.unparse(node.test) == "not reparse_needed"
