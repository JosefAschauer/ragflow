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
"""RC-346 (fork, D-D): ``knowledgebase.parser_config`` writers patch the row-locked current config
(``KnowledgebaseService.patch_parser_config``) instead of writing back a config read earlier.

Real models on a file-backed SQLite database (the harness of test_field_map_rc280.py). SQLite has no ``FOR UPDATE``,
so the lock protocol is pinned by an event log: these pins prove the locked read precedes the decision and the
write, not that a second writer blocks. A "concurrent save" is a write committed right after the caller's earlier
read (the window the old code lost). Record: docs/develop/audits/prodbug_round4_20261025/dd_parser_config_patch_20261129.md."""

import asyncio
import inspect
import json
import warnings
from types import SimpleNamespace

warnings.filterwarnings("ignore")

import peewee
import pytest
from peewee import SqliteDatabase

from api.db import db_models
from api.db.db_models import Document, Knowledgebase
from api.db.services import common_service, knowledgebase_service
from api.db.services.common_service import retry_db_operation
from api.db.services.knowledgebase_service import KnowledgebaseService

# Imported at collection time (under the ignore filter above): their third-party imports warn, and pytest's
# "error" filter would turn that warning into an error inside a test.
from api.apps.services import dataset_api_service  # noqa: E402
from rag.svr import task_executor  # noqa: E402
from rag.svr.task_executor_refactor import chunk_post_processor, task_handler  # noqa: E402


@pytest.fixture()
def db(monkeypatch, tmp_path):
    sqlite = SqliteDatabase(str(tmp_path / "rc346.db"))

    def _refuse(*_a, **_k):
        raise AssertionError("test reached the configured database server")

    monkeypatch.setattr(db_models.DB, "connect", _refuse)
    monkeypatch.setattr(peewee.Select, "for_update", lambda self, *_a, **_k: self)
    for module in (knowledgebase_service, common_service):
        monkeypatch.setattr(module, "DB", sqlite, raising=False)
    # The decorators bound the configured DB at import: rebind them to SQLite, keeping the retry of the helper.
    for name in ("get_by_id", "update_by_id", "get_or_none"):
        raw = inspect.getattr_static(CommonService_cls(), name)
        monkeypatch.setattr(KnowledgebaseService, name, classmethod(sqlite.connection_context()(inspect.unwrap(raw.__func__))))
    def _locked(cls, kb_id, mutate):
        return cls._patch_parser_config_txn(kb_id, mutate)

    monkeypatch.setattr(KnowledgebaseService, "_patch_parser_config_locked", classmethod(retry_db_operation(sqlite.connection_context()(_locked))))
    models = [Document, Knowledgebase]
    with sqlite.bind_ctx(models):
        sqlite.create_tables(models)
        try:
            yield sqlite
        finally:
            sqlite.close()


def CommonService_cls():
    return common_service.CommonService


@pytest.fixture()
def events(db, monkeypatch):
    log = []
    original_execute = db.execute_sql

    def _execute(sql, *args, **kwargs):
        verb = sql.split()[0].upper()
        if verb in ("SELECT", "UPDATE", "BEGIN", "COMMIT", "SAVEPOINT", "RELEASE"):
            log.append((verb, " ".join(sql.split())))
        return original_execute(sql, *args, **kwargs)

    monkeypatch.setattr(db, "execute_sql", _execute)

    def _for_update(self, *_a, **_k):
        log.append(("LOCK", self.model.__name__))
        return self

    monkeypatch.setattr(peewee.Select, "for_update", _for_update)
    return log


def _kb(parser_config, kb_id="kb", tenant_id="t-1"):
    Knowledgebase.create(id=kb_id, tenant_id=tenant_id, name=kb_id, embd_id="e", created_by="u", parser_config=parser_config)


def _config(kb_id="kb"):
    return Knowledgebase.get_by_id(kb_id).parser_config


def _concurrent_save_after(monkeypatch, name, key, value):
    """Make the caller's earlier read ``KnowledgebaseService.<name>`` be followed by a committed concurrent save."""
    original = getattr(KnowledgebaseService, name)

    def _read_then_concurrent_save(*args, **kwargs):
        result = original(*args, **kwargs)
        row = Knowledgebase.get_by_id("kb")
        pc = dict(row.parser_config)
        pc[key] = value
        Knowledgebase.update(parser_config=pc).where(Knowledgebase.id == "kb").execute()
        return result

    monkeypatch.setattr(KnowledgebaseService, name, _read_then_concurrent_save)


# ---- U0: the helper -------------------------------------------------------------------------------------------


def test_the_row_is_locked_before_it_is_read_and_written_in_one_transaction(events):
    _kb({"a": 1})
    events.clear()
    rows, config = KnowledgebaseService.patch_parser_config("kb", lambda c: {**c, "b": 2})
    assert (rows, config) == (1, {"a": 1, "b": 2})
    kinds = [k for k, _ in events]
    assert kinds[0] == "BEGIN" and kinds.count("BEGIN") == 1, kinds  # SQLite commits on the connection, not by SQL
    lock, select, update = kinds.index("LOCK"), kinds.index("SELECT"), kinds.index("UPDATE")
    assert lock < select < update, kinds


def test_a_save_committed_before_the_helper_runs_is_kept(db):
    _kb({"a": 1})
    stale = _config()
    Knowledgebase.update(parser_config={**stale, "concurrent": True}).where(Knowledgebase.id == "kb").execute()
    KnowledgebaseService.patch_parser_config("kb", lambda c: {**c, "mine": True})
    assert _config() == {"a": 1, "concurrent": True, "mine": True}


def test_none_from_the_mutator_writes_nothing(events):
    _kb({"a": 1})
    events.clear()
    assert KnowledgebaseService.patch_parser_config("kb", lambda c: None) == (0, {"a": 1})
    assert "UPDATE" not in [k for k, _ in events]


def test_a_missing_row_returns_no_config(db):
    assert KnowledgebaseService.patch_parser_config("absent", lambda c: c) == (0, None)


def test_a_non_dict_config_is_refused_and_a_falsy_one_reads_as_empty(db):
    _kb([1, 2], kb_id="list")
    with pytest.raises(TypeError):
        KnowledgebaseService.patch_parser_config("list", lambda c: c)
    _kb([], kb_id="empty")
    assert KnowledgebaseService.patch_parser_config("empty", lambda c: {**c, "k": 1}) == (1, {"k": 1})


def test_a_call_inside_an_open_transaction_is_refused_before_any_statement(events, db):
    _kb({"a": 1})
    events.clear()
    with db.atomic():
        with pytest.raises(RuntimeError, match="open transaction"):
            KnowledgebaseService.patch_parser_config("kb", lambda c: {**c, "b": 2})
    assert [k for k, _ in events if k in ("SELECT", "UPDATE", "LOCK")] == []
    assert _config() == {"a": 1}


def test_a_retry_reruns_the_mutator_on_a_fresh_read_and_reports_its_final_outcome(db, monkeypatch):
    _kb({"a": 1})
    seen = []
    real_update = KnowledgebaseService.update_by_id_in_transaction
    real_txn = KnowledgebaseService._patch_parser_config_txn
    attempts = []

    def _update_fails_once(pid, data):
        if len(attempts) == 1:
            raise peewee.OperationalError(1213, "Deadlock found when trying to get lock")
        return real_update(pid, data)

    def _txn(kb_id, mutate):
        attempts.append(1)
        if len(attempts) == 2:
            # Another writer committed between the failed attempt and the retry.
            Knowledgebase.update(parser_config={"a": 1, "enabled": True}).where(Knowledgebase.id == "kb").execute()
        return real_txn(kb_id, mutate)

    monkeypatch.setattr(KnowledgebaseService, "update_by_id_in_transaction", _update_fails_once)
    monkeypatch.setattr(KnowledgebaseService, "_patch_parser_config_txn", _txn)

    def _enable(config):
        seen.append(dict(config))
        return None if config.get("enabled") else {**config, "enabled": True}

    rows, config = KnowledgebaseService.patch_parser_config("kb", _enable)
    assert len(seen) == 2 and seen[1] == {"a": 1, "enabled": True}
    assert (rows, config) == (0, {"a": 1, "enabled": True})


def test_the_returned_config_is_a_copy_even_of_a_shared_stored_object(db, monkeypatch):
    """``JSONField.python_value`` can hand out one shared object (its class default); the old P3 body mutated it."""
    _kb({"a": {"n": 1}})
    shared = {"a": {"n": 1}}
    monkeypatch.setattr(type(Knowledgebase.parser_config), "python_value", lambda self, value: shared)
    _rows, config = KnowledgebaseService.patch_parser_config("kb", lambda c: None)
    assert config == shared and config is not shared
    config["a"]["n"] = 99
    assert shared == {"a": {"n": 1}}


# ---- P5 / P6 -------------------------------------------------------------------------------------------------


def test_p5_the_deep_merge_semantics_are_unchanged(db):
    _kb({"table_column_names": ["Name"], "nested": {"x": 1}})
    KnowledgebaseService.update_parser_config("kb", {"field_map": {"n_tks": "Name"}, "table_column_names": ["Age"], "nested": {"y": 2}})
    config = _config()
    assert config["field_map"] == {"n_tks": "Name"}
    assert sorted(config["table_column_names"]) == ["Age", "Name"]
    assert config["nested"] == {"x": 1, "y": 2}


def test_p5_a_save_committed_between_an_unlocked_read_and_the_write_survives(db, monkeypatch):
    """The old body read with ``get_by_id`` and wrote later; a save committed in between was lost."""
    _kb({"a": 1})
    real_patch = KnowledgebaseService.patch_parser_config

    def _save_then_patch(kb_id, mutate):
        Knowledgebase.update(parser_config={"a": 1, "concurrent": True}).where(Knowledgebase.id == kb_id).execute()
        return real_patch(kb_id, mutate)

    _concurrent_save_after(monkeypatch, "get_by_id", "concurrent", True)
    monkeypatch.setattr(KnowledgebaseService, "patch_parser_config", _save_then_patch)
    KnowledgebaseService.update_parser_config("kb", {"field_map": {"k": "v"}})
    assert _config() == {"a": 1, "concurrent": True, "field_map": {"k": "v"}}


def test_p5_a_missing_dataset_still_raises_lookup_error(db):
    with pytest.raises(LookupError):
        KnowledgebaseService.update_parser_config("absent", {"field_map": {}})


def test_p6_delete_field_map_keeps_other_keys_and_a_concurrent_save(db, monkeypatch):
    _kb({"field_map": {"k": "v"}, "a": 1})
    _concurrent_save_after(monkeypatch, "get_by_id", "concurrent", True)
    real_patch = KnowledgebaseService.patch_parser_config

    def _save_then_patch(kb_id, mutate):
        Knowledgebase.update(parser_config={**_config(), "concurrent": True}).where(Knowledgebase.id == kb_id).execute()
        return real_patch(kb_id, mutate)

    monkeypatch.setattr(KnowledgebaseService, "patch_parser_config", _save_then_patch)
    KnowledgebaseService.delete_field_map("kb")
    assert _config() == {"a": 1, "concurrent": True}
    with pytest.raises(LookupError):
        KnowledgebaseService.delete_field_map("absent")


# ---- the RAPTOR / GraphRAG section enable (P7-P10) ------------------------------------------------------------

RAPTOR_DEFAULTS = {"raptor": {"use_raptor": True, "prompt": "default"}}


def test_enable_applies_the_defaults_only_on_a_disabled_locked_config(db):
    _kb({"a": 1})
    assert KnowledgebaseService.enable_parser_config_section("kb", "raptor", "use_raptor", RAPTOR_DEFAULTS) == (1, {"a": 1, **RAPTOR_DEFAULTS})


def test_a_concurrent_enable_with_a_custom_prompt_is_not_replaced_by_the_defaults(db):
    custom = {"raptor": {"use_raptor": True, "prompt": "custom"}}
    _kb({"a": 1, **custom})
    assert KnowledgebaseService.enable_parser_config_section("kb", "raptor", "use_raptor", RAPTOR_DEFAULTS) == (0, {"a": 1, **custom})
    assert _config()["raptor"]["prompt"] == "custom"


class _Stop(Exception):
    pass


def _handler_ctx(write_interceptor=None):
    progress = []
    return SimpleNamespace(
        tenant_id="t-1", kb_id="kb", llm_id="llm", kb_parser_config={}, language="English", doc_id="d", doc_ids=["d"],
        write_interceptor=write_interceptor, progress_cb=lambda **kw: progress.append(kw), kg_limiter=asyncio.Semaphore(1),
        raw_task={}, recording_context=SimpleNamespace(record=lambda *a: None),
    ), progress


def _patch_handler_downstream(monkeypatch, task_handler, captured, offloaded):
    class _Bundle:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return object()

        def __exit__(self, *a):
            return False

    class _Raptor:
        def __init__(self, ctx):
            pass

        async def run_raptor_for_kb(self, kb_parser_config, **_kw):
            captured.append(kb_parser_config)
            raise _Stop()

    async def _graphrag(*, kb_parser_config, **_kw):
        captured.append(kb_parser_config)
        raise _Stop()

    real_offload = task_handler.thread_pool_exec

    async def _recording_offload(func, *args, **kwargs):
        offloaded.append(getattr(func, "__name__", str(func)))
        return await real_offload(func, *args, **kwargs)

    monkeypatch.setattr(task_handler, "thread_pool_exec", _recording_offload)
    monkeypatch.setattr(task_handler, "resolve_model_config", lambda *a, **k: {})
    monkeypatch.setattr(task_handler, "LLMBundle", _Bundle)
    monkeypatch.setattr(task_handler, "RaptorService", _Raptor, raising=False)
    monkeypatch.setattr(task_handler, "run_graphrag_for_kb", _graphrag, raising=False)


@pytest.mark.parametrize("section,flag,method", [("raptor", "use_raptor", "_run_raptor"), ("graphrag", "use_graphrag", "_run_graphrag")])
def test_the_task_start_keeps_a_concurrent_save_and_runs_with_the_locked_config(db, monkeypatch, section, flag, method):
    _kb({"a": 1})
    _concurrent_save_after(monkeypatch, "get_by_id", "concurrent", True)
    captured, offloaded = [], []
    _patch_handler_downstream(monkeypatch, task_handler, captured, offloaded)
    handler = object.__new__(task_handler.TaskHandler)
    handler._task_context, _progress = _handler_ctx()
    args = (object(), 8) if method == "_run_raptor" else (object(),)
    with pytest.raises(_Stop):
        asyncio.run(getattr(handler, method)(*args))
    stored = _config()
    assert stored["concurrent"] is True and stored[section][flag] is True
    assert captured == [stored], "the run must continue with the row-locked config"
    assert "enable_parser_config_section" in offloaded, "the locked write must run off the event loop"


@pytest.mark.parametrize("section,flag,method", [("raptor", "use_raptor", "_run_raptor"), ("graphrag", "use_graphrag", "_run_graphrag")])
def test_the_task_start_does_not_rewrite_a_section_enabled_meanwhile(db, monkeypatch, section, flag, method):
    _kb({"a": 1})
    custom = {flag: True, "custom": "kept"}
    _concurrent_save_after(monkeypatch, "get_by_id", section, custom)
    captured, offloaded = [], []
    _patch_handler_downstream(monkeypatch, task_handler, captured, offloaded)
    handler = object.__new__(task_handler.TaskHandler)
    handler._task_context, _progress = _handler_ctx()
    args = (object(), 8) if method == "_run_raptor" else (object(),)
    with pytest.raises(_Stop):
        asyncio.run(getattr(handler, method)(*args))
    assert _config()[section] == custom
    assert captured == [{"a": 1, section: custom}]


@pytest.mark.parametrize("method", ["_run_raptor", "_run_graphrag"])
def test_the_task_start_fails_when_the_dataset_row_is_gone_at_the_write(db, monkeypatch, method):
    _kb({"a": 1})
    original = KnowledgebaseService.get_by_id

    def _read_then_delete(*a, **k):
        result = original(*a, **k)
        Knowledgebase.delete().where(Knowledgebase.id == "kb").execute()
        return result

    monkeypatch.setattr(KnowledgebaseService, "get_by_id", _read_then_delete)
    captured, offloaded = [], []
    _patch_handler_downstream(monkeypatch, task_handler, captured, offloaded)
    handler = object.__new__(task_handler.TaskHandler)
    handler._task_context, progress = _handler_ctx()
    args = (object(), 8) if method == "_run_raptor" else (object(),)
    asyncio.run(getattr(handler, method)(*args))
    assert captured == [] and progress[-1]["prog"] == -1.0


@pytest.mark.parametrize("section,method", [("raptor", "_run_raptor"), ("graphrag", "_run_graphrag")])
def test_the_interceptor_branch_makes_no_database_write_and_uses_the_defaults(db, monkeypatch, section, method):
    _kb({"a": 1})
    captured, offloaded = [], []
    _patch_handler_downstream(monkeypatch, task_handler, captured, offloaded)
    intercepted = []
    interceptor = SimpleNamespace(intercept=lambda key: intercepted.append(key) or 1)
    handler = object.__new__(task_handler.TaskHandler)
    handler._task_context, _progress = _handler_ctx(interceptor)
    args = (object(), 8) if method == "_run_raptor" else (object(),)
    with pytest.raises(_Stop):
        asyncio.run(getattr(handler, method)(*args))
    assert intercepted == ["KnowledgebaseService.update_by_id"] and offloaded == []
    assert _config() == {"a": 1}
    assert captured[0]["a"] == 1 and captured[0][section]["use_" + section] is True


def test_inline_raptor_swallows_a_task_start_failure_unchanged():
    """Pre-existing (design r1 F3): the inline RAPTOR step logs any exception and the parent parse continues."""
    src = inspect.getsource(chunk_post_processor)
    body = src[src.index("async def _maybe_run_raptor"):]
    body = body[: body.index("\n    async def ", 10) if "\n    async def " in body[10:] else len(body)]
    assert "await handler._run_raptor(" in body and "except Exception" in body and "logging.exception" in body


# ---- the legacy executor (P9/P10) ----------------------------------------------------------------------------


@pytest.mark.parametrize("stored,expected_rows,recorded", [({"a": 1}, 1, [1]), ({"a": 1, "raptor": {"use_raptor": True}}, 0, [])])
def test_the_legacy_task_start_records_the_written_row_count_only(db, monkeypatch, stored, expected_rows, recorded):
    _kb(stored)
    records = []
    monkeypatch.setattr(task_executor, "get_recording_context",
                        lambda: SimpleNamespace(save_func_return_value=lambda key, value: records.append((key, value))))
    ok, config = asyncio.run(task_executor._enable_on_locked_config_recorded("kb", "raptor", "use_raptor", RAPTOR_DEFAULTS))
    assert ok is True and config == _config()
    assert records == [("KnowledgebaseService.update_by_id", r) for r in recorded]
    assert all(isinstance(v, int) for _k, v in records)


def test_the_legacy_task_start_records_zero_and_fails_for_a_missing_row(db, monkeypatch):
    records = []
    monkeypatch.setattr(task_executor, "get_recording_context",
                        lambda: SimpleNamespace(save_func_return_value=lambda key, value: records.append((key, value))))
    assert asyncio.run(task_executor._enable_on_locked_config_recorded("absent", "raptor", "use_raptor", RAPTOR_DEFAULTS)) == (False, None)
    assert records == [("KnowledgebaseService.update_by_id", 0)]


def test_the_legacy_raptor_and_graphrag_starts_use_the_locked_enable():
    src = inspect.getsource(task_executor.do_handle_task)
    assert src.count("await _enable_on_locked_config_recorded(kb.id, ") == 2
    assert 'KnowledgebaseService.update_by_id(kb.id, {"parser_config"' not in src


# ---- P3: the auto-metadata route ------------------------------------------------------------------------------


def test_p3_auto_metadata_keeps_a_concurrent_save_and_runs_off_the_loop(db, monkeypatch):
    _kb({"a": 1, "metadata": {"old": True}})
    _concurrent_save_after(monkeypatch, "get_or_none", "raptor", {"use_raptor": True})
    offloaded = []
    real_offload = dataset_api_service.thread_pool_exec

    async def _recording_offload(func, *args, **kwargs):
        offloaded.append(getattr(func, "__name__", str(func)))
        return await real_offload(func, *args, **kwargs)

    monkeypatch.setattr(dataset_api_service, "thread_pool_exec", _recording_offload)
    cfg = {"metadata": {"new": True}, "built_in_metadata": [{"key": "author"}]}
    assert asyncio.run(dataset_api_service.update_auto_metadata("kb", "t-1", cfg)) == (True, cfg)
    assert _config() == {"a": 1, "raptor": {"use_raptor": True}, "metadata": {"new": True}, "built_in_metadata": [{"key": "author"}]}
    assert offloaded == ["patch_parser_config"]


def test_p3_another_tenant_is_refused_without_a_write(db):
    _kb({"a": 1})
    ok, _msg = asyncio.run(dataset_api_service.update_auto_metadata("kb", "t-other", {"metadata": {}}))
    assert ok is False and _config() == {"a": 1}


# ---- P12: the repair script ------------------------------------------------------------------------------------


def _script():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[5] / "scripts" / "repair_parser_config_ext.py"
    spec = importlib.util.spec_from_file_location("repair_parser_config_ext_rc346", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _doc(doc_id, parser_config, kb_id="kb"):
    Document.create(id=doc_id, kb_id=kb_id, parser_id="naive", parser_config=parser_config, source_type="local",
                    type="pdf", created_by="u", name=doc_id, suffix="pdf")


def _doc_config(doc_id):
    return Document.get_by_id(doc_id).parser_config


def _apply(script, db, journal, changes):
    """``main --apply`` runs ``apply_changes``; returns each planned row's outcome in plan order."""
    report = script.apply_changes(db, {"document": Document, "knowledgebase": Knowledgebase}, changes, journal)
    skipped = {tuple(r): kind for kind in ("skipped_changed", "skipped_missing", "skipped_nothing_to_repair") for r in report[kind]}
    out = [skipped.get((t, rid), "applied") for t, rid, *_rest in changes]
    assert report["applied"] == out.count("applied")
    return out


def test_rc267_a_dataset_repair_that_would_change_a_vision_schema_key_is_refused(db):
    """RC-267 (D-D N3): folding ``ext`` into the top level must not change the vision settings of a dataset outside the
    settings route (no generation bump would guard it). Such a row is refused and reported; others are planned."""
    script = _script()
    _kb({"ext": {"vision_retrieval_id": "m@y"}, "enable_vision_rag": True}, kb_id="kb-vision")
    _kb({"ext": {"x": 1}, "vision_retrieval_id": "m@x"}, kb_id="kb-plain")
    _kb({"ext": {"vision_retrieval_id": "ignored"}, "vision_retrieval_id": "m@x"}, kb_id="kb-top-wins")
    refused = []
    changes = script.plan(Document, Knowledgebase, refused)
    assert [rid for _t, rid, _r in refused] == ["kb-vision"]
    assert {rid for t, rid, *_ in changes if t == "knowledgebase"} == {"kb-plain", "kb-top-wins"}


def test_p12_main_apply_runs_apply_changes():
    src = inspect.getsource(_script().main)
    assert "apply_changes(DB, models, changes, args.journal)" in src and "_apply_row" not in src


def test_p12_apply_skips_a_row_changed_after_planning_and_restore_leaves_it(db, tmp_path):
    script = _script()
    _kb({"ext": {"x": 1}, "a": 1})
    changes = script.plan(Document, Knowledgebase)
    Knowledgebase.update(parser_config={"ext": {"x": 1}, "a": 1, "later": True}).where(Knowledgebase.id == "kb").execute()
    journal = tmp_path / "j.jsonl"
    assert _apply(script, db, journal, changes) == ["skipped_changed"]
    report = script._restore(db, {"document": Document, "knowledgebase": Knowledgebase}, journal)
    assert report["unknown"] == [["knowledgebase", "kb"]] and report["restored"] == []
    assert _config() == {"ext": {"x": 1}, "a": 1, "later": True}


def test_p12_restore_reverts_an_unchanged_applied_row_and_skips_a_later_save(db, tmp_path):
    script = _script()
    _kb({"ext": {"x": 1}, "a": 1})
    _kb({"ext": {"y": 2}}, kb_id="kb2")
    changes = script.plan(Document, Knowledgebase)
    journal = tmp_path / "j.jsonl"
    assert _apply(script, db, journal, changes) == ["applied", "applied"]
    assert _config() == {"x": 1, "a": 1}
    Knowledgebase.update(parser_config={"y": 2, "layout_recognize": "DeepDOC"}).where(Knowledgebase.id == "kb2").execute()
    report = script._restore(db, {"document": Document, "knowledgebase": Knowledgebase}, journal)
    assert report["restored"] == [["knowledgebase", "kb"]] and report["skipped_changed"] == [["knowledgebase", "kb2"]]
    assert _config() == {"ext": {"x": 1}, "a": 1}
    assert _config("kb2") == {"y": 2, "layout_recognize": "DeepDOC"}


def test_p12_a_never_applied_row_equal_to_its_flattened_original_is_not_restored(db, tmp_path):
    """A user save through the document path flattens ``ext`` as the repair does (design r2-1 (iii))."""
    script = _script()
    _kb({"layout_recognize": "DeepDOC"})
    _doc("d1", {"ext": {"x": 1}})
    changes = script.plan(Document, Knowledgebase)
    journal = tmp_path / "j.jsonl"
    with open(journal, "x") as handle:
        script._journal_append(handle, {"intent": {"table": "document", "id": "d1", "original": changes[0][2]}})
    Document.update(parser_config={"x": 1}).where(Document.id == "d1").execute()
    report = script._restore(db, {"document": Document, "knowledgebase": Knowledgebase}, journal)
    assert report["unknown"] == [["document", "d1"]] and report["restored"] == []
    assert _doc_config("d1") == {"x": 1}


def test_p12_f_set_7_takes_the_dataset_layout_at_apply_time(db, tmp_path):
    script = _script()
    _kb({"layout_recognize": "DeepDOC"})
    _doc("d1", {"layout_recognize": False, "ext": {"layout_recognize": "Plain", "z": 1}})
    changes = script.plan(Document, Knowledgebase)
    assert changes[0][3]["layout_recognize"] == "DeepDOC"
    Knowledgebase.update(parser_config={"layout_recognize": "MinerU"}).where(Knowledgebase.id == "kb").execute()
    assert _apply(script, db, tmp_path / "j.jsonl", changes) == ["applied"]
    assert _doc_config("d1") == {"layout_recognize": "MinerU", "z": 1}


def test_p12_an_ext_key_that_collides_with_a_top_level_key_keeps_the_top_level_value(db, tmp_path):
    script = _script()
    _kb({"ext": {"a": "ext"}, "a": "top"})
    assert _apply(script, db, tmp_path / "j.jsonl", script.plan(Document, Knowledgebase)) == ["applied"]
    assert _config() == {"a": "top"}


@pytest.mark.parametrize("later", [{"x": True}, {"x": 1.0}, []])
def test_p12_restore_tells_json_distinct_values_apart(db, tmp_path, later):
    """``true``/``1``/``1.0`` and ``[]``/``{}`` are equal in Python; a later save that changed only that is kept."""
    script = _script()
    _kb({"ext": {"x": 1}})
    journal = tmp_path / "j.jsonl"
    assert _apply(script, db, journal, script.plan(Document, Knowledgebase)) == ["applied"]
    assert _config() == {"x": 1}
    Knowledgebase.update(parser_config=later).where(Knowledgebase.id == "kb").execute()
    report = script._restore(db, {"document": Document, "knowledgebase": Knowledgebase}, journal)
    assert report["skipped_changed"] == [["knowledgebase", "kb"]] and report["restored"] == []
    assert json.dumps(_config()) == json.dumps(later)


def test_p12_apply_tells_json_distinct_values_apart(db, tmp_path):
    script = _script()
    _kb({"ext": {"x": 1}, "flag": 1})
    changes = script.plan(Document, Knowledgebase)
    Knowledgebase.update(parser_config={"ext": {"x": 1}, "flag": True}).where(Knowledgebase.id == "kb").execute()
    assert _apply(script, db, tmp_path / "j.jsonl", changes) == ["skipped_changed"]


def test_p12_a_torn_last_journal_line_reads_as_unknown(db, tmp_path):
    script = _script()
    _kb({"ext": {"x": 1}})
    _kb({"ext": {"y": 2}}, kb_id="kb2")
    journal = tmp_path / "j.jsonl"
    assert _apply(script, db, journal, script.plan(Document, Knowledgebase)) == ["applied", "applied"]
    lines = journal.read_text().splitlines()
    journal.write_text("\n".join(lines[:3]) + "\n" + lines[3][:10])  # the crash cut the last "applied" line
    report = script._restore(db, {"document": Document, "knowledgebase": Knowledgebase}, journal)
    assert report["restored"] == [["knowledgebase", "kb"]] and report["unknown"] == [["knowledgebase", "kb2"]]
    assert report["torn_last_line"] == lines[3][:10]
    assert _config("kb2") == {"y": 2}
    bad = tmp_path / "bad.jsonl"
    bad.write_text("not json\n" + "\n".join(lines) + "\n")
    with pytest.raises(json.JSONDecodeError):
        script._restore(db, {"document": Document, "knowledgebase": Knowledgebase}, bad)


def test_p12_an_old_backup_file_is_refused(db, tmp_path):
    script = _script()
    _kb({"a": 1})
    old = tmp_path / "backup.json"
    old.write_text(json.dumps([{"table": "knowledgebase", "id": "kb", "parser_config": {"ext": {}}}]))
    with pytest.raises(ValueError, match="not an RC-346 journal"):
        script._restore(db, {"document": Document, "knowledgebase": Knowledgebase}, old)
    assert _config() == {"a": 1}


def test_p12_a_failure_part_way_leaves_the_earlier_rows_applied_and_journaled(db, tmp_path, monkeypatch):
    script = _script()
    _kb({"ext": {"x": 1}})
    _kb({"ext": {"y": 2}}, kb_id="kb2")
    changes = script.plan(Document, Knowledgebase)
    real_apply = script._apply_row
    calls = []

    def _second_fails(*args):
        calls.append(1)
        if len(calls) == 2:
            raise peewee.OperationalError(1205, "Lock wait timeout exceeded")
        return real_apply(*args)

    monkeypatch.setattr(script, "_apply_row", _second_fails)
    journal = tmp_path / "j.jsonl"
    with pytest.raises(peewee.OperationalError):
        _apply(script, db, journal, changes)
    assert _config() == {"x": 1} and _config("kb2") == {"ext": {"y": 2}}
    lines = [json.loads(line) for line in journal.read_text().splitlines()]
    assert [next(iter(e)) for e in lines] == ["intent", "applied", "intent"]
    report = script._restore(db, {"document": Document, "knowledgebase": Knowledgebase}, journal)
    assert report["restored"] == [["knowledgebase", "kb"]] and report["unknown"] == [["knowledgebase", "kb2"]]
