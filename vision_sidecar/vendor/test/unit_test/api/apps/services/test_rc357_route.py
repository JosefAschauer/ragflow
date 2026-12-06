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
"""RC-357 U3: the settings route saves the row first, then the writer's thread submits the converge step C.

Real route module, real ``thread_pool_exec``, real converge module and executor; a fake store and a fake row read
(the database is refused). Cells (design pins / plan additions): 1 both paths; 2 refusal; 2b real deadlock-retried
rename writer submits once; 4 response text; 5 resend heals; 11 past the deadline; 12 cancel on both paths; 13 PageRank
failure + UNCONVERGED; 13b PageRank failure + C still running; 14c save without parser_config; 15 enable save;
21 C queued behind 4 busy workers (deadline; cancel); 22 writer raises after a landed commit; 22b the submit raises;
23 get_by_id fails; 24 the tail raises; S3 collection-level text."""

import asyncio
import logging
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

ON = {"enable_vision_rag": True, "vision_retrieval_id": "m@x", "vision_sparse_mode": "off", "vision_search_stages": 2}
INT8 = {"parser_config": {"vision_quantization": "int8"}}


def _conv():
    from api.db.services import vision_quantization_converge as conv

    return conv


def _recording_done_submit(submitted):
    """A submit stub that records the dataset and returns an already CONVERGED future (sol r1 R5: the route has no
    branch for a submit that returns None)."""
    from concurrent.futures import Future

    def submit(dataset_id):
        submitted.append(dataset_id)
        future = Future()
        future.set_result(SimpleNamespace(state="CONVERGED", mode=None, read=None, reason="stub"))
        return future

    return submit


class _World:
    """The dataset row (what the writer committed) and the Qdrant collections; one event log for both."""

    def __init__(self, cfg=None, points=3, collections=None):
        self.cfg = dict(ON if cfg is None else cfg)
        self.gen = 0
        self.points = points
        self.collections = {"ragflow_t1_kb1_vision": "none"} if collections is None else dict(collections)
        self.events = []
        self.write_takes = True
        self.read_error = None
        self.read_gate = None  # a threading.Event R waits on
        self.lock = threading.Lock()

    def log(self, *event):
        with self.lock:
            self.events.append(event)

    def kinds(self):
        return [e[0] for e in self.events]

    # the store
    def count_points_exact(self, collection, kb_id=None):
        self.log("count", collection, kb_id)
        return 0 if kb_id else self.points

    def collection_has_vision_global(self, collection):
        return False

    def vision_quantization_state(self, collection):
        self.log("R", collection)
        if self.read_gate is not None:
            assert self.read_gate.wait(10), "test gate never released"
        if self.read_error:
            raise self.read_error
        return self.collections.get(collection)

    def set_vision_quantization(self, collection, mode):
        self.log("W", collection, mode)
        if self.write_takes:
            self.collections[collection] = mode

    def update(self, *_a, **_k):
        return True

    # the converge step's row read
    def read_row(self, kb_id):
        self.log("row")
        return "t1", self.gen, dict(self.cfg)

    def locked_row(self):
        return SimpleNamespace(id="kb1", tenant_id="t1", name="a", parser_config=dict(self.cfg), vision_generation=self.gen)

    def commit(self, data):
        if isinstance(data.get("parser_config"), dict):
            self.cfg = dict(data["parser_config"])
        self.log("commit")


@pytest.fixture
def route(monkeypatch):
    """Returns (world, futures). Every C submitted in a test is driven to an end state before the patches go."""
    world = _World()
    conv = _conv()
    futures = []
    real_submit = conv.submit_vision_converge

    def _recording_submit(dataset_id):
        world.log("submit")
        future = real_submit(dataset_id)
        futures.append(future)
        return future

    def _refuse(*_a, **_k):
        raise AssertionError("test reached the configured database server")

    monkeypatch.setattr(db_models.DB, "connect", _refuse)
    monkeypatch.setattr(conv, "submit_vision_converge", _recording_submit)
    monkeypatch.setattr(conv, "_read_row", world.read_row)
    _stub_route(monkeypatch, world)
    yield world, futures
    if world.read_gate is not None:
        world.read_gate.set()
    for future in futures:
        future.result(timeout=10)


def _unlocked(world):
    return SimpleNamespace(id="kb1", tenant_id="t1", name="a", parser_id="naive", pipeline_id="", chunk_num=0, embd_id="e",
                           pagerank=0, parser_config=dict(world.cfg), to_dict=lambda: {"id": "kb1"})


def _stub_route(monkeypatch, world):
    def update_dataset_locked(kb_id, data, prepare):
        locked = world.locked_row()
        data, refusal, bump_from = prepare(locked, dict(data))
        world.log("prepared")
        if refusal:
            return 0, refusal, locked
        world.commit(data)
        return 1, None, locked

    def update_and_rename(kb_id, data, prepare=None):
        data, refusal, _bump = prepare(world.locked_row(), dict(data))
        world.log("prepared")
        if refusal:
            return 0, refusal
        world.commit(data)
        return 1, None

    monkeypatch.setattr(svc.KnowledgebaseService, "get_kb_by_id", lambda *_a, **_k: [_unlocked(world)])
    monkeypatch.setattr(svc.KnowledgebaseService, "get_or_none", lambda **_k: _unlocked(world))
    monkeypatch.setattr(svc.KnowledgebaseService, "update_dataset_locked", update_dataset_locked)
    monkeypatch.setattr(svc.KnowledgebaseService, "get_by_id", lambda _id: (True, _unlocked(world)))
    monkeypatch.setattr(svc.KnowledgebaseService, "dataset_name_taken", lambda *_a, **_k: False)
    monkeypatch.setattr(svc.KnowledgebaseService, "update_by_id", lambda *_a, **_k: 1)
    monkeypatch.setattr(svc.FileService, "dataset_folder_name_taken", lambda *_a, **_k: False)
    monkeypatch.setattr(svc.FileService, "update_dataset_and_rename_folders", update_and_rename)
    monkeypatch.setattr(svc, "_verify_vision_retrieval_selection", lambda *_a, **_k: None)
    monkeypatch.setattr(svc, "_propagate_vision_settings_to_unparsed_documents", lambda *_a, **_k: None)
    monkeypatch.setattr(svc.Connector2KbService, "link_connectors", lambda *_a, **_k: [])
    monkeypatch.setattr(svc, "_dataset_parse_active", lambda _id: False)
    monkeypatch.setattr(svc, "ensure_tenant_model_id_for_params", lambda _tenant, req: req)
    monkeypatch.setattr(svc.settings, "docStoreConn", world, raising=False)


def _req(path, extra=None):
    req = {"parser_config": dict((extra or INT8)["parser_config"])} if (extra or INT8).get("parser_config") else dict(extra)
    if path == "rename":
        req["name"] = "b"
    return req


PATHS = ["locked", "rename"]


_UNTIL_S = 10.0


async def _until(predicate, what):
    """A bounded wait on the event loop: fails the test instead of hanging when the awaited step never happens."""
    deadline = time.monotonic() + _UNTIL_S
    while not predicate():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        await asyncio.sleep(0.01)


# --- 1, 2: no store write under the lock; C writes after the commit ----------------------------------------------

@pytest.mark.parametrize("path", PATHS)
async def test_1_in_place_mode_change_converges_after_the_commit(route, path):
    world, futures = route
    ok, message = await svc.update_dataset("t1", "kb1", _req(path))
    assert ok is True, message
    kinds = world.kinds()
    assert "W" not in kinds[:kinds.index("commit")], "prepare made no store write"
    assert kinds.index("commit") < kinds.index("submit") < kinds.index("W")
    assert [e for e in world.events if e[0] == "W"] == [("W", "ragflow_t1_kb1_vision", "int8")]
    assert kinds[-1] == "R" and futures[0].result().state == "CONVERGED"


@pytest.mark.parametrize("path", PATHS)
async def test_2_a_refused_save_makes_no_write_and_submits_nothing(route, monkeypatch, path):
    world, futures = route
    world.points = 3
    ok, message = await svc.update_dataset("t1", "kb1", _req(path, {"parser_config": {"vision_retrieval_id": "n@x", "vision_quantization": "int8"}}))
    assert ok is False and "Cannot change vision retrieval model" in message
    assert "commit" not in world.kinds() and "W" not in world.kinds() and futures == []


# --- 4, 5: the response says saved-not-confirmed; a resend heals ------------------------------------------------

@pytest.mark.parametrize("path", PATHS)
async def test_4_r_raises_saved_could_not_be_confirmed_then_5_a_resend_heals(route, path):
    world, futures = route
    world.read_error = RuntimeError("qdrant 500")
    ok, message = await svc.update_dataset("t1", "kb1", _req(path))
    assert ok is False
    assert message.startswith("The settings were saved, but the vision collection's quantization could not be confirmed as 'int8'")
    assert "qdrant 500" in message and "Save again" in message
    assert world.cfg["vision_quantization"] == "int8", "the row is committed"
    # 5: the same request again (old == new now): C is state-triggered, so it heals.
    world.read_error = None
    ok, message = await svc.update_dataset("t1", "kb1", _req(path))
    assert ok is True, message
    assert world.collections["ragflow_t1_kb1_vision"] == "int8"


async def test_s3_collection_level_text_asks_for_an_operator_fix(route):
    world, _ = route
    world.collections["ragflow_t1_kb1_vision"] = "unknown-collection-level"
    ok, message = await svc.update_dataset("t1", "kb1", _req("locked"))
    assert ok is False and "needs an operator fix" in message and "Save again" not in message


# --- 11: past the deadline -----------------------------------------------------------------------------------

async def test_11_past_the_deadline_continues_and_a_later_unconverged_is_logged(route, monkeypatch, caplog):
    world, futures = route
    monkeypatch.setattr(svc, "_VISION_CONVERGE_DEADLINE_S", 0.2)
    world.read_gate = threading.Event()
    world.write_takes = False
    started = time.monotonic()
    with caplog.at_level(logging.ERROR):
        ok, message = await svc.update_dataset("t1", "kb1", _req("locked"))
        assert time.monotonic() - started < 5
        assert ok is False
        assert message == ("The settings were saved; the vision collection's quantization change to 'int8' was not confirmed "
                           "within 0.2 s and continues in the background.")
        world.read_gate.set()
        outcome = futures[0].result(timeout=10)
    assert outcome.state == "UNCONVERGED"
    assert any(r.levelno == logging.ERROR and "UNCONVERGED" in r.getMessage() for r in caplog.records)


# --- 12: a cancelled request still runs C ----------------------------------------------------------------------

@pytest.mark.parametrize("path", PATHS)
async def test_12_a_request_cancelled_after_the_writer_started_still_runs_c(route, monkeypatch, path):
    world, futures = route
    started, release = threading.Event(), threading.Event()
    if path == "locked":
        inner = svc.KnowledgebaseService.update_dataset_locked

        def blocking(kb_id, data, prepare):
            started.set()
            assert release.wait(10)
            return inner(kb_id, data, prepare)

        monkeypatch.setattr(svc.KnowledgebaseService, "update_dataset_locked", blocking)
    else:
        inner = svc.FileService.update_dataset_and_rename_folders

        def blocking(kb_id, data, prepare=None):
            started.set()
            assert release.wait(10)
            return inner(kb_id, data, prepare=prepare)

        monkeypatch.setattr(svc.FileService, "update_dataset_and_rename_folders", blocking)
    task = asyncio.create_task(svc.update_dataset("t1", "kb1", _req(path)))
    await _until(started.is_set, "the writer to start")
    task.cancel()
    await asyncio.sleep(0.05)
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(futures) == 1
    assert futures[0].result(timeout=10).state == "CONVERGED"
    assert world.collections["ragflow_t1_kb1_vision"] == "int8"


# --- 13, 13b, 23, 24: the other exits after the commit ----------------------------------------------------------

async def test_13_pagerank_failure_carries_cs_outcome(route, monkeypatch):
    world, futures = route
    world.write_takes = False
    world.update = lambda *_a, **_k: False
    ok, message = await svc.update_dataset("t1", "kb1", {"pagerank": 5, **_req("locked")})
    assert ok is False and message.startswith("PageRank 5 was not applied")
    assert "could not be confirmed as 'int8'" in message
    assert futures[0].result().state == "UNCONVERGED"


async def test_13b_pagerank_failure_while_c_still_runs_says_it_continues(route, monkeypatch):
    world, futures = route
    monkeypatch.setattr(svc, "_VISION_CONVERGE_DEADLINE_S", 0.2)
    world.read_gate = threading.Event()
    world.update = lambda *_a, **_k: False
    ok, message = await svc.update_dataset("t1", "kb1", {"pagerank": 5, **_req("locked")})
    assert ok is False and message.startswith("PageRank 5 was not applied") and "continues in the background" in message
    world.read_gate.set()
    assert futures[0].result(timeout=10).state == "CONVERGED"


async def test_13_pagerank_failure_with_c_converged_keeps_its_own_message(route):
    world, _ = route
    world.update = lambda *_a, **_k: False
    ok, message = await svc.update_dataset("t1", "kb1", {"pagerank": 5, **_req("locked")})
    assert ok is False and message.endswith("the other settings were saved. Retry.")


async def test_23_get_by_id_failure_carries_cs_text(route, monkeypatch):
    world, futures = route
    world.write_takes = False
    monkeypatch.setattr(svc.KnowledgebaseService, "get_by_id", lambda _id: (False, None))
    ok, message = await svc.update_dataset("t1", "kb1", _req("locked"))
    assert ok is False and message.startswith("Dataset updated failed") and "could not be confirmed as 'int8'" in message


async def test_24_a_raising_tail_propagates_and_c_still_ends_and_logs(route, monkeypatch, caplog):
    world, futures = route
    world.write_takes = False

    def boom(*_a, **_k):
        raise RuntimeError("propagation failed")

    monkeypatch.setattr(svc, "_propagate_vision_settings_to_unparsed_documents", boom)
    with caplog.at_level(logging.ERROR):
        with pytest.raises(RuntimeError, match="propagation failed"):
            await svc.update_dataset("t1", "kb1", _req("locked"))
        assert futures[0].result(timeout=10).state == "UNCONVERGED"
    assert any("UNCONVERGED" in r.getMessage() for r in caplog.records if r.levelno == logging.ERROR)


# --- 14c, 15: state-triggered ------------------------------------------------------------------------------------

async def test_14c_a_save_without_parser_config_runs_c(route):
    world, futures = route
    world.cfg["vision_quantization"] = "int8"  # row says int8, collection none (a split left by an earlier failure)
    ok, message = await svc.update_dataset("t1", "kb1", {"description": "d"})
    assert ok is True, message
    assert world.collections["ragflow_t1_kb1_vision"] == "int8" and len(futures) == 1


async def test_15_an_enable_save_brings_the_collection_to_the_rows_mode(route):
    world, futures = route
    world.cfg = {**ON, "enable_vision_rag": False, "vision_quantization": "binary"}
    world.collections["ragflow_t1_kb1_vision"] = "int8"
    ok, message = await svc.update_dataset("t1", "kb1", {"parser_config": {"enable_vision_rag": True}})
    assert ok is True, message
    assert world.collections["ragflow_t1_kb1_vision"] == "binary"
    assert [e for e in world.events if e[0] == "W"] == [("W", "ragflow_t1_kb1_vision", "binary")]


# --- 21: C queued behind 4 busy workers ------------------------------------------------------------------------

@pytest.mark.parametrize("end", ["deadline", "cancel"])
async def test_21_c_queued_behind_busy_workers_is_never_cancelled(route, monkeypatch, end):
    world, futures = route
    conv = _conv()
    monkeypatch.setattr(svc, "_VISION_CONVERGE_DEADLINE_S", 0.3 if end == "deadline" else 30)
    block = threading.Event()
    busy = [conv._VISION_CONVERGE_EXECUTOR.submit(block.wait, 10) for _ in range(4)]
    try:
        task = asyncio.create_task(svc.update_dataset("t1", "kb1", _req("locked")))
        try:
            await _until(lambda: futures, "the converge submit")
        except AssertionError:
            task.cancel()
            raise
        if end == "deadline":
            ok, message = await task
            assert ok is False and "continues in the background" in message
        else:
            await asyncio.sleep(0.1)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert not futures[0].cancelled() and not futures[0].done(), "still queued, not cancelled"
    finally:
        block.set()
    assert futures[0].result(timeout=10).state == "CONVERGED"
    assert world.collections["ragflow_t1_kb1_vision"] == "int8"
    for b in busy:
        b.result(timeout=10)


# --- 22, 22b: the writer raises after a landed commit; the submit raises ---------------------------------------

async def test_22_a_writer_that_raises_after_a_landed_commit_submits_nothing_and_a_resend_converges(route, monkeypatch):
    world, futures = route
    inner = svc.KnowledgebaseService.update_dataset_locked

    def lost_reply(kb_id, data, prepare):
        inner(kb_id, data, prepare)  # the commit landed
        raise peewee.OperationalError(2013, "Lost connection to MySQL server during query")

    monkeypatch.setattr(svc.KnowledgebaseService, "update_dataset_locked", lost_reply)
    with pytest.raises(peewee.OperationalError):
        await svc.update_dataset("t1", "kb1", _req("locked"))
    assert futures == [] and world.cfg["vision_quantization"] == "int8"
    monkeypatch.setattr(svc.KnowledgebaseService, "update_dataset_locked", inner)
    ok, message = await svc.update_dataset("t1", "kb1", _req("locked"))
    assert ok is True, message
    assert world.collections["ragflow_t1_kb1_vision"] == "int8"


async def test_22b_a_submit_that_raises_after_a_commit_is_saved_not_confirmed(route, monkeypatch):
    world, _ = route

    def broken_submit(_dataset_id):
        raise RuntimeError("cannot schedule new futures after shutdown")

    monkeypatch.setattr(_conv(), "submit_vision_converge", broken_submit)
    ok, message = await svc.update_dataset("t1", "kb1", _req("locked"))
    assert ok is False
    assert message.startswith("The settings were saved, but") and "cannot schedule new futures" in message
    assert world.cfg["vision_quantization"] == "int8"


async def test_a_future_that_raised_maps_to_unknown(route, monkeypatch):
    from concurrent.futures import Future

    def failed_future(_dataset_id):
        future = Future()
        future.set_exception(RuntimeError("worker died"))
        return future

    monkeypatch.setattr(_conv(), "submit_vision_converge", failed_future)
    ok, message = await svc.update_dataset("t1", "kb1", _req("locked"))
    assert ok is False and message.startswith("The settings were saved, but") and "worker died" in message


async def test_r4_a_future_that_fails_while_the_route_waits_maps_to_unknown_and_is_retrieved(route, monkeypatch):
    """sol r1 R4: the pool future fails while the route is in asyncio.wait. The text carries the error, and the
    asyncio wrapper's exception is retrieved (no "Future exception was never retrieved" at collection)."""
    import gc
    from concurrent.futures import Future

    holder = []  # the only reference the test keeps; cleared below so the futures can be collected

    def submit(_dataset_id):
        pending = Future()
        holder.append(pending)
        fired = threading.Event()

        def fail():
            pending.set_exception(RuntimeError("worker died late"))
            fired.set()

        holder.append(fired)
        threading.Timer(0.05, fail).start()
        return pending

    unretrieved = []
    loop = asyncio.get_running_loop()
    loop.set_exception_handler(lambda _loop, context: unretrieved.append(context))
    monkeypatch.setattr(_conv(), "submit_vision_converge", submit)
    try:
        ok, message = await svc.update_dataset("t1", "kb1", _req("locked"))
        assert holder[1].wait(5)
        await asyncio.sleep(0.05)  # let the wrapper's state copy run on the loop
        holder.clear()
        gc.collect()
        await asyncio.sleep(0)
    finally:
        loop.set_exception_handler(None)
    assert ok is False and message.startswith("The settings were saved, but") and "worker died late" in message
    assert [c for c in unretrieved if "never retrieved" in str(c.get("message", ""))] == []


async def test_a1_a_c_that_ends_between_the_done_reads_is_reported_as_continuing():
    """astra A1: done() is False at the route's read and True right after. The route must report the one state it
    read (still running: "continues in the background"), never "could not be confirmed (None)"."""
    from concurrent.futures import Future

    class _LateFuture(Future):
        def __init__(self):
            super().__init__()
            self.reads = 0

        def done(self):
            # read 1: before the wait; read 2: the route's post-wait read: still running, and C converges right after
            # it, so any later read sees it done (the double-read defect would then fall through to "(None)").
            self.reads += 1
            if self.reads == 2:
                self.set_result(SimpleNamespace(state="CONVERGED", mode="int8", read="int8", reason="ok"))
                return False
            return super().done()

    future = _LateFuture()
    handle = svc._ConvergeHandle(future, time.monotonic() - svc._VISION_CONVERGE_DEADLINE_S)
    text = await svc._converge_response_text(handle, {"enable_vision_rag": True, "vision_quantization": "int8"})
    assert text is not None and "continues in the background" in text, text
    assert "(None)" not in text


async def test_r1_a_save_without_parser_config_names_the_locked_rows_mode(route, monkeypatch):
    """sol r1 R1: a name-only save; the unlocked read saw 'none', another save committed 'int8' before the lock. The
    response names the locked row's mode (C's target), not the stale read's."""
    world, _ = route
    world.cfg = {**ON, "vision_quantization": "int8"}
    stale = SimpleNamespace(**{**vars(_unlocked(world)), "parser_config": dict(ON)})
    monkeypatch.setattr(svc.KnowledgebaseService, "get_or_none", lambda **_k: stale)

    def broken_submit(_dataset_id):
        raise RuntimeError("pool shut down")

    monkeypatch.setattr(_conv(), "submit_vision_converge", broken_submit)
    ok, message = await svc.update_dataset("t1", "kb1", {"name": "b"})
    assert ok is False and "could not be confirmed as 'int8'" in message, message


# --- 2b: the real deadlock-retried rename writer submits exactly once ------------------------------------------

@pytest.fixture()
def db(monkeypatch, tmp_path):
    sqlite = SqliteDatabase(str(tmp_path / "rc357.db"))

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
        Knowledgebase.create(id="kb1", tenant_id="t1", name="a", embd_id="e", created_by="u", parser_config=dict(ON), vision_generation=0)
        try:
            yield sqlite
        finally:
            sqlite.close()


def test_2b_a_deadlock_retried_rename_submits_c_once_and_prepare_writes_nothing(db, monkeypatch):
    monkeypatch.setattr(file_service.FileService, "_dataset_folder_rename_plan", classmethod(lambda cls, t, cur, new: ([], False)))
    monkeypatch.setattr(knowledgebase_service.KnowledgebaseService, "dataset_name_taken_query",
                        classmethod(lambda cls, t, n, exclude_id=None: Knowledgebase.select().where(Knowledgebase.id == "none")))
    monkeypatch.setattr(common_service.time, "sleep", lambda _s: None)
    store = _World(points=3)
    monkeypatch.setattr(svc, "_dataset_parse_active", lambda _id: False)
    submitted = []
    monkeypatch.setattr(_conv(), "submit_vision_converge", _recording_done_submit(submitted))
    attempts = []

    def prepare(row, data):
        attempts.append(1)
        refusal, bump = svc._vision_save_decision(store, row.tenant_id, "kb1", int(row.vision_generation), row.parser_config,
                                                  {**row.parser_config, "vision_quantization": "int8"})
        data["parser_config"] = {**row.parser_config, "vision_quantization": "int8"}
        if len(attempts) == 1:
            raise peewee.OperationalError(1213, "Deadlock found when trying to get lock")
        return data, refusal, None

    (rows, refusal), handle = svc._save_then_submit_converge(
        file_service.FileService.update_dataset_and_rename_folders, "kb1", {"name": "b", "parser_config": {}}, prepare=prepare)
    assert (rows, refusal) == (1, None) and len(attempts) == 2
    assert submitted == ["kb1"]
    assert not [e for e in store.events if e[0] == "W"], "neither attempt wrote the store under the lock"
    assert Knowledgebase.get_by_id("kb1").parser_config["vision_quantization"] == "int8"


@pytest.mark.parametrize("result", [(0, None), (0, None, None), (1, "refused"), (1, "refused", None)],
                         ids=["rename-no-row", "locked-no-row", "rename-refusal", "locked-refusal"])
def test_2_only_a_committed_result_submits(monkeypatch, result):
    """Committed = rows >= 1 and no refusal, for both writer shapes (2-tuple rename, 3-tuple locked)."""
    submitted = []
    monkeypatch.setattr(_conv(), "submit_vision_converge", _recording_done_submit(submitted))
    assert svc._save_then_submit_converge(lambda *_a, **_k: result, "kb1", {}) == (result, None)
    assert submitted == []
    committed = (True, None) if len(result) == 2 else (True, None, None)  # a stub's True counts as committed
    svc._save_then_submit_converge(lambda *_a, **_k: committed, "kb1", {})
    assert submitted == ["kb1"]


def test_2_a_rolled_back_rename_refusal_submits_nothing(db, monkeypatch):
    submitted = []
    monkeypatch.setattr(_conv(), "submit_vision_converge", _recording_done_submit(submitted))
    (rows, refusal), handle = svc._save_then_submit_converge(
        file_service.FileService.update_dataset_and_rename_folders, "kb1", {"name": "b"}, prepare=lambda row, data: (data, "refused", None))
    assert (rows, refusal, handle) == (0, "refused", None) and submitted == []
