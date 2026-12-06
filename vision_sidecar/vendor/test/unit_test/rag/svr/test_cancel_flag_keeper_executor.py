"""PINNING (RC-442, invariant 307): the executor holds every task it runs, and main runs the keeper on its own event.

C10: the real `handle_task` holds the task id for the whole run in every run mode and releases it after a normal
return, `TaskCanceledException`, `Exception`, `CancelledError`, and a raising inner `finally`.
C11: two concurrent runs of one id: the survivor stays held and its flag is still renewed.
C16: `main` starts the keeper on its own event (never `stop_event`), keeps renewing through the recycle drain and the
cancelled tasks, sets that event only after their gather, and the daemon thread exits.
C17: only the executor reaches the keeper: canvas code never holds; a canvas-debug dataflow Task is held.
"""
import sys
import types
import warnings

warnings.filterwarnings("ignore")
sys.modules.setdefault("xgboost", types.ModuleType("xgboost"))

import asyncio
import pathlib
import socket
import threading
import time

import pytest

from api.db.services.task_service import CANVAS_DEBUG_DOC_ID
from common.exceptions import TaskCanceledException
from rag.svr import task_executor
from rag.svr.cancel_flag_keeper import CancelFlagKeeper

REPO = pathlib.Path(__file__).resolve().parents[4]


class _Msg:
    def __init__(self):
        self.acked = 0
        self.held_at_ack = []

    def ack(self):
        self.acked += 1
        self.held_at_ack.append(task_executor.CANCEL_FLAG_KEEPER.held())


class _FakeTaskService:
    @staticmethod
    def settle_stalled_task(*_a, **_k):
        return 1


class _Store:
    def __init__(self):
        self.flags = set()
        self.renewed = []

    def expire(self, key, ttl):
        self.renewed.append(key)
        return key in self.flags


class _Pipe:
    def __init__(self, store):
        self.store, self.ops = store, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def expire(self, key, ttl):
        self.ops.append((key, ttl))

    def execute(self):
        return [self.store.expire(k, t) for k, t in self.ops]


class _Client:
    def __init__(self, store):
        self.store = store

    def pipeline(self, transaction=True):
        return _Pipe(self.store)

    def close(self):
        pass


def _fresh_keeper(monkeypatch, store=None, interval=30.0):
    store = store or _Store()
    keeper = CancelFlagKeeper(lambda i: f"{i}-cancel", 3600, lambda: _Client(store), interval=interval)
    monkeypatch.setattr(task_executor, "CANCEL_FLAG_KEEPER", keeper)
    return keeper, store


def _patch_run(monkeypatch, mode, body, task):
    msg = _Msg()

    async def collect():
        return msg, task

    async def run(*_a, **_k):
        await body()

    async def dry_run(*_a, **_k):
        return None

    monkeypatch.setenv("TE_RUN_MODE", mode)
    # The executor's module bookkeeping, restored after each test.
    monkeypatch.setattr(task_executor, "CURRENT_TASKS", {})
    monkeypatch.setattr(task_executor, "DONE_TASKS", task_executor.DONE_TASKS)
    monkeypatch.setattr(task_executor, "FAILED_TASKS", task_executor.FAILED_TASKS)
    monkeypatch.setattr(task_executor, "collect", collect)
    monkeypatch.setattr(task_executor.TaskManager, "run_refactored_task", run)
    monkeypatch.setattr(task_executor.TaskManager, "dry_run_task", dry_run)
    monkeypatch.setattr(task_executor, "do_handle_task", run)
    monkeypatch.setattr(task_executor, "TaskService", _FakeTaskService)
    monkeypatch.setattr(task_executor, "set_progress", lambda *a, **k: None)
    return msg


OUTCOMES = {
    "return": None,
    "canceled": TaskCanceledException("stop"),
    "exception": RuntimeError("boom"),
}


@pytest.mark.parametrize("mode", ["0", "1", "2"])
@pytest.mark.parametrize("outcome", list(OUTCOMES))
def test_c10_handle_task_holds_the_task_for_the_run_and_releases_it(monkeypatch, mode, outcome):
    keeper, _ = _fresh_keeper(monkeypatch)
    seen = []

    async def body():
        seen.append(keeper.held())
        if OUTCOMES[outcome] is not None:
            raise OUTCOMES[outcome]

    task = {"id": "t10", "task_type": "", "doc_id": "d1", "dataflow_id": "x"}
    msg = _patch_run(monkeypatch, mode, body, task)
    assert asyncio.run(task_executor.handle_task()) is True
    assert seen and all(s == ["t10"] for s in seen)
    assert keeper.held() == [] and msg.acked == 1 and msg.held_at_ack == [[]]


def test_c10_the_hold_spans_the_inner_finally_and_ends_before_the_ack(monkeypatch):
    keeper, _ = _fresh_keeper(monkeypatch)
    in_finally = []

    async def body():
        return None

    def record_pipeline_operation(**_k):
        in_finally.append(keeper.held())

    monkeypatch.setattr(task_executor.PipelineOperationLogService, "record_pipeline_operation",
                        staticmethod(record_pipeline_operation))
    msg = _patch_run(monkeypatch, "0", body, {"id": "t10", "task_type": "", "doc_id": "d1", "dataflow_id": ""})
    assert asyncio.run(task_executor.handle_task()) is True
    assert in_finally == [["t10"]]
    assert msg.acked == 1 and msg.held_at_ack == [[]]


def test_c10_a_cancelled_handler_releases_the_hold(monkeypatch):
    keeper, _ = _fresh_keeper(monkeypatch)
    seen = []

    async def body():
        seen.append(keeper.held())
        raise asyncio.CancelledError()

    msg = _patch_run(monkeypatch, "0", body, {"id": "t10", "task_type": "", "doc_id": "d1", "dataflow_id": "x"})
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(task_executor.handle_task())
    assert seen == [["t10"]] and keeper.held() == []
    assert msg.acked == 0  # a cancelled handler is not acked (unchanged): the message stays pending


def test_c10_a_raising_inner_finally_still_releases_the_hold(monkeypatch):
    keeper, _ = _fresh_keeper(monkeypatch)
    seen = []

    async def body():
        seen.append(keeper.held())

    def record_pipeline_operation(**_k):
        raise RuntimeError("operation log down")

    monkeypatch.setattr(task_executor.PipelineOperationLogService, "record_pipeline_operation",
                        staticmethod(record_pipeline_operation))
    # An empty dataflow_id takes the finally's fallible branch.
    msg = _patch_run(monkeypatch, "0", body, {"id": "t10", "task_type": "", "doc_id": "d1", "dataflow_id": ""})
    with pytest.raises(RuntimeError, match="operation log down"):
        asyncio.run(task_executor.handle_task())
    assert seen == [["t10"]] and keeper.held() == []
    assert msg.acked == 0  # pre-existing: a raising finally skips the ack (unchanged by RC-442)


def test_c11_two_concurrent_runs_of_one_id_keep_the_survivor_held(monkeypatch):
    from api.db.services import task_service

    keeper, store = _fresh_keeper(monkeypatch)
    flags = {}

    class _Redis:
        def get(self, key):
            return flags.get(key)

    monkeypatch.setattr(task_service, "REDIS_CONN", _Redis())
    task = {"id": "dup", "task_type": "", "doc_id": "d1", "dataflow_id": "x"}
    first_done = None
    survivor = {}

    async def scenario():
        nonlocal first_done
        first_done = asyncio.Event()
        calls = {"n": 0}

        async def body():
            calls["n"] += 1
            if calls["n"] == 2:
                return  # the second copy finishes at once
            await first_done.wait()  # the first copy survives it
            survivor["held"] = keeper.held()
            store.flags.add("dup-cancel")
            flags["dup-cancel"] = "x"  # a cancel arrives while only the survivor runs
            survivor["hits"] = keeper.tick()
            survivor["canceled"] = task_service.has_canceled("dup")

        _patch_run(monkeypatch, "0", body, task)
        second = asyncio.create_task(task_executor.handle_task())
        await asyncio.sleep(0)
        await task_executor.handle_task()
        first_done.set()
        await second

    asyncio.run(scenario())
    assert survivor == {"held": ["dup"], "hits": 1, "canceled": True}
    assert keeper.held() == []


class _RecordingKeeper(CancelFlagKeeper):
    def __init__(self, store):
        super().__init__(lambda i: f"{i}-cancel", 3600, lambda: _Client(store), interval=0.02)
        self.stop = None
        self.thread = None
        self.report_task = None
        self.report_cancelling_at_join = None

    def start(self, stop):
        self.stop = stop
        self.thread = super().start(stop)
        return _JoinProbe(self, self.thread)


class _JoinProbe:
    """The thread main joins: records whether the report task was already cancelled when the join began."""

    def __init__(self, keeper, thread):
        self.keeper, self.thread = keeper, thread

    def join(self, timeout=None):
        task = self.keeper.report_task
        self.keeper.report_cancelling_at_join = task.cancelling() if task is not None else None
        return self.thread.join(timeout)


def _patch_main(monkeypatch, task_manager, recycle_timeout):
    keeper = _RecordingKeeper(_Store())
    monkeypatch.setattr(task_executor, "CANCEL_FLAG_KEEPER", keeper)
    monkeypatch.setattr(task_executor, "stop_event", threading.Event())
    monkeypatch.setattr(task_executor, "CONSUMER_NAME", "task_executor_test_x")
    monkeypatch.setattr(task_executor, "MAX_TASKS_PER_WORKER", 1)
    monkeypatch.setattr(task_executor, "task_limiter", asyncio.Semaphore(1))
    monkeypatch.setattr(task_executor, "RECYCLE_SHUTDOWN_TIMEOUT", recycle_timeout)
    monkeypatch.setattr(task_executor, "show_configs", lambda: None)
    monkeypatch.setattr(task_executor.settings, "init_settings", lambda: None)
    monkeypatch.setattr(task_executor.settings, "check_and_install_torch", lambda: None)
    monkeypatch.setattr(task_executor.settings, "print_rag_settings", lambda: None)
    monkeypatch.setattr(task_executor.signal, "signal", lambda *a, **k: None)

    async def no_schema_wait():
        return None

    async def report_status():
        keeper.report_task = asyncio.current_task()
        await asyncio.Event().wait()

    monkeypatch.setattr(task_executor, "_wait_for_task_schema", no_schema_wait)
    monkeypatch.setattr(task_executor, "report_status", report_status)
    monkeypatch.setattr(task_executor, "task_manager", task_manager)
    return keeper


def _renewals(keeper):
    return len(keeper._store_ref.renewed)


def _run_main_with(monkeypatch, recycle_timeout, work, client_factory=None):
    """`work(keeper)` runs inside the task_manager after the recycle stop; returns what it observed."""
    observed = {}
    holder = {}

    async def task_manager():
        keeper = holder["keeper"]
        with keeper.holding("drain-task"):
            task_executor.stop_event.set()  # the recycle stop, as task_manager does
            task_executor.task_limiter.release()
            await work(keeper, observed)

    keeper = _patch_main(monkeypatch, task_manager, recycle_timeout)
    holder["keeper"] = keeper
    store = _Store()
    keeper._client_factory = client_factory or (lambda: _Client(store))
    keeper._store_ref = store

    async def run_main():
        holder["main"] = asyncio.current_task()
        observed["main_cancelled"] = False
        try:
            await task_executor.main()
        except asyncio.CancelledError:
            observed["main_cancelled"] = True

    observed["holder"] = holder
    started = time.monotonic()
    asyncio.run(run_main())
    observed["elapsed"] = time.monotonic() - started
    return keeper, observed


async def _watch(keeper, observed, seconds):
    before = _renewals(keeper)
    await asyncio.sleep(seconds)
    observed["renewed_during"] = _renewals(keeper) - before
    observed["stop_set_during"] = keeper.stop.is_set()


def test_c16_main_renews_through_the_recycle_drain(monkeypatch):
    async def work(keeper, observed):
        await _watch(keeper, observed, 0.3)

    keeper, observed = _run_main_with(monkeypatch, 30.0, work)
    assert keeper.stop is not None and keeper.stop is not task_executor.stop_event
    assert observed["renewed_during"] >= 3 and observed["stop_set_during"] is False
    assert keeper.stop.is_set()
    assert keeper.thread.daemon and not keeper.thread.is_alive()
    assert observed["elapsed"] < 5
    # The report task is cancelled before the exit waits on the keeper, so no heartbeat starts during the join.
    assert keeper.report_cancelling_at_join == 1


def test_c16_main_renews_while_cancelled_tasks_unwind(monkeypatch):
    async def work(keeper, observed):
        try:
            await asyncio.Event().wait()  # outlives the recycle grace, so main cancels it
        except asyncio.CancelledError:
            await _watch(keeper, observed, 0.3)  # the cancelled task's cleanup still runs
            raise

    keeper, observed = _run_main_with(monkeypatch, 0.05, work)
    assert observed["renewed_during"] >= 3 and observed["stop_set_during"] is False
    assert keeper.stop.is_set() and not keeper.thread.is_alive()


def test_c16_an_interrupted_shutdown_still_stops_the_keeper(monkeypatch):
    async def work(keeper, observed):
        await asyncio.sleep(0.1)  # main is now in the recycle drain's wait
        observed["holder"]["main"].cancel()
        await asyncio.Event().wait()

    keeper, observed = _run_main_with(monkeypatch, 30.0, work)
    assert observed["main_cancelled"] is True
    assert keeper.stop.is_set()
    keeper.thread.join(2)
    assert not keeper.thread.is_alive()
    assert observed["elapsed"] < 5


def test_c16_the_exit_waits_for_the_keeper_only_within_its_bound(monkeypatch):
    entered, release = threading.Event(), threading.Event()

    class _StalledPipe(_Pipe):
        def execute(self):
            entered.set()
            release.wait(10)  # a renewal in flight that outlasts the join bound
            return super().execute()

    class _StalledClient(_Client):
        def pipeline(self, transaction=True):
            return _StalledPipe(self.store)

    async def work(keeper, observed):
        observed["entered"] = await asyncio.to_thread(entered.wait, 5)  # a tick is now stalled in execute()

    keeper = None
    try:
        keeper, observed = _run_main_with(monkeypatch, 30.0, work, client_factory=lambda: _StalledClient(_Store()))
        assert observed["entered"] is True
        assert keeper.stop.is_set()
        assert keeper.thread.is_alive()  # still stalled: main returned without waiting for it
        assert observed["elapsed"] < 3  # the join bound is 3 intervals (60 ms here), not the 10 s stall
    finally:
        release.set()
        if keeper is not None and keeper.thread is not None:
            keeper.thread.join(5)


def test_c15_the_executor_keeper_never_touches_the_shared_client(monkeypatch):
    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    port = closed.getsockname()[1]
    closed.close()  # nothing listens: connection refused

    from rag.utils.redis_conn import REDIS_CONN

    touched = []

    class _TrappedRedisDB(type(REDIS_CONN)):
        """The real RedisDB class (so the real connection_params runs), with the shared client trapped."""

        def __open__(self):
            touched.append("__open__")

        @property
        def REDIS(self):
            touched.append("REDIS")
            return None

    trapped = object.__new__(_TrappedRedisDB)  # no __init__: it would open a client
    trapped.config = {"host": f"127.0.0.1:{port}", "db": 0}
    monkeypatch.setattr(task_executor, "REDIS_CONN", trapped)
    keeper = task_executor.CANCEL_FLAG_KEEPER  # the real executor keeper and its real client factory
    monkeypatch.setattr(keeper, "_client", None)
    built = keeper._client_factory()
    kwargs = built.connection_pool.connection_kwargs
    assert (kwargs["host"], kwargs["port"], kwargs["db"]) == ("127.0.0.1", port, 0)
    assert kwargs["socket_timeout"] == keeper.interval and kwargs["socket_connect_timeout"] == keeper.interval
    keeper.hold("c15-task")
    try:
        assert keeper.tick() == 0  # connection refused: logged and dropped
    finally:
        keeper.release("c15-task")
    assert keeper._client is None
    assert touched == []


def test_c15_the_executor_keeper_renews_the_writers_key_with_the_writers_ttl(monkeypatch):
    from api.db.services.task_service import CANCEL_FLAG_TTL_SECONDS, cancel_flag_key

    keeper = task_executor.CANCEL_FLAG_KEEPER  # production wiring: key function and TTL as constructed
    store = _Store()
    store.flags.add("c15-wired-cancel")
    sent = []

    class _RecordingPipe(_Pipe):
        def expire(self, key, ttl):
            sent.append((key, ttl))
            super().expire(key, ttl)

    class _RecordingClient(_Client):
        def pipeline(self, transaction=True):
            assert transaction is False
            return _RecordingPipe(self.store)

    monkeypatch.setattr(keeper, "_client_factory", lambda: _RecordingClient(store))
    monkeypatch.setattr(keeper, "_client", None)
    keeper.hold("c15-wired")
    try:
        assert keeper.tick() == 1
    finally:
        keeper.release("c15-wired")
    assert sent == [(cancel_flag_key("c15-wired"), CANCEL_FLAG_TTL_SECONDS)] == [("c15-wired-cancel", 3600)]


def test_c17_only_the_executor_reaches_the_keeper():
    import ast

    names = {"CANCEL_FLAG_KEEPER", "CancelFlagKeeper", "make_keeper_client"}
    modules = ("cancel_flag_keeper", "task_executor")  # the keeper, or the executor that holds tasks
    # Executor-process modules import helper functions from task_executor lazily; only its run entry points hold.
    entry_points = {"handle_task", "task_manager", "main", "collect", "CANCEL_FLAG_KEEPER"}

    def reaches(tree):
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom):
                mod = n.module or ""
                if mod.endswith("cancel_flag_keeper") or any(a.name in modules for a in n.names):
                    return True
                if mod.endswith(".task_executor") and any(a.name in entry_points or a.name == "*" for a in n.names):
                    return True
            if isinstance(n, ast.Import) and any(a.name.endswith(modules) for a in n.names):
                return True
            if isinstance(n, ast.Name) and n.id in names or isinstance(n, ast.Attribute) and n.attr in names:
                return True
        return False

    users = set()
    for top in ("agent", "api", "common", "deepdoc", "rag", "memory", "mcp", "plugin"):
        for path in (REPO / top).rglob("*.py") if (REPO / top).is_dir() else ():
            text = path.read_text(encoding="utf-8", errors="ignore")
            if not any(s in text for s in names | set(modules)):
                continue
            try:
                tree = ast.parse(text)
            except SyntaxError:
                continue
            if reaches(tree):
                users.add(path.relative_to(REPO).as_posix())
    # Only the executor itself (and its own entry point) reaches the keeper or the executor module; canvas, API and
    # memory code import neither, so a direct API canvas run cannot hold a task.
    assert users == {"rag/svr/task_executor.py"}, sorted(users)
    # Within the executor, the only keeper calls are the `holding` context in handle_task and main's start, at any
    # depth (nested functions and module level included).
    tree = ast.parse((REPO / "rag/svr/task_executor.py").read_text(encoding="utf-8"))
    all_calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                 and getattr(n.func.value, "id", "") == "CANCEL_FLAG_KEEPER"]
    sites = []
    for fn in tree.body:
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for n in ast.walk(fn):
                if n in all_calls:
                    sites.append((fn.name, n.func.attr))
    assert sorted(sites) == [("handle_task", "holding"), ("main", "start")] and len(all_calls) == 2


def test_c17_a_canvas_cancel_never_holds(monkeypatch):
    from agent import canvas as canvas_mod

    keeper, _ = _fresh_keeper(monkeypatch)
    holds = []
    monkeypatch.setattr(keeper, "hold", lambda task_id: holds.append(task_id))
    written = []

    class _Redis:
        def set(self, key, value, *a, **k):
            written.append(key)
            return True

    monkeypatch.setattr(canvas_mod, "REDIS_CONN", _Redis())
    c = object.__new__(canvas_mod.Canvas)
    c.task_id = "agent-1"
    c.cancel_task()
    assert written == ["agent-1-cancel"] and holds == [] and keeper.held() == []


def test_c17_a_canvas_debug_dataflow_task_is_held(monkeypatch):
    keeper, _ = _fresh_keeper(monkeypatch)
    seen = []

    async def body():
        seen.append(keeper.held())

    task = {"id": "flow-task", "task_type": "dataflow", "doc_id": CANVAS_DEBUG_DOC_ID, "dataflow_id": "flow-1"}
    _patch_run(monkeypatch, "0", body, task)
    assert asyncio.run(task_executor.handle_task()) is True
    assert seen == [["flow-task"]] and keeper.held() == []
