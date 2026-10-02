"""PINNING (invariant 149): the fail-fast orphan-task reaper settles a DEAD consumer's stuck
in-flight task to -1 so _sync_progress can FAIL+purge the doc and reparse unblocks. It must:
  - reap ONLY messages whose owner is dead (heartbeat stale), idle beyond the margin, not this
    consumer, and whose task row is still non-terminal (atomic settle — never clobber a completed 1.0);
  - settle the row BEFORE acking; and
  - NEVER re-add the message (no xadd — requeuing was the #8358 duplicate-task bug).
"""
import sys
import types
import warnings

warnings.filterwarnings("ignore")
sys.modules.setdefault("xgboost", types.ModuleType("xgboost"))

import time

from rag.svr import task_executor
from rag.utils.redis_conn import REDIS_CONN


class _FakeStreamClient:
    """Stands in for RedisDB.REDIS. Records xadd/xack; serves heartbeat scores via zrevrange."""
    def __init__(self, heartbeats):
        self._hb = heartbeats
        self.xadds = 0
        self.xacks = []

    def zrevrange(self, name, start, end, withscores=True):
        score = self._hb.get(task_executor._as_str(name))
        return [(name, score)] if score is not None else []

    def xadd(self, *a, **k):
        self.xadds += 1

    def xack(self, queue, group, msg_id):
        self.xacks.append(msg_id)


class _FakeRedisConn:
    def __init__(self, page, payloads, heartbeats):
        self._page = page
        self._payloads = payloads
        self.REDIS = _FakeStreamClient(heartbeats)
        self.reads = []
        self.acked = []

    def list_pending(self, queue, group, start="-", count=128):
        return list(self._page) if start == "-" else []

    def read_pending_payload(self, queue, msg_id):
        self.reads.append(msg_id)
        entry = self._payloads.get(msg_id)
        if entry == "RAISE":  # simulate a transient xrange/JSON error
            return False, None
        return True, entry

    def ack_message(self, queue, group, msg_id):
        self.acked.append(msg_id)
        return True


class _FakeTaskService:
    def __init__(self, settle_rows):
        self._rows = settle_rows  # {task_id: rows_updated}
        self.settled = []

    def settle_stalled_task(self, task_id, msg):
        self.settled.append(task_id)
        return self._rows.get(task_id, 0)


def _entry(consumer, msg_id, idle_ms):
    return {"consumer": consumer, "message_id": msg_id, "time_since_delivered": idle_ms}


def _wire(monkeypatch, page, payloads, heartbeats, settle_rows, min_idle_ms=1000):
    fake_redis = _FakeRedisConn(page, payloads, heartbeats)
    fake_ts = _FakeTaskService(settle_rows)
    monkeypatch.setattr(task_executor, "REDIS_CONN", fake_redis)
    monkeypatch.setattr(task_executor, "TaskService", fake_ts)
    monkeypatch.setattr(task_executor.settings, "get_svr_queue_names", lambda _t: ["q0"])
    monkeypatch.setattr(task_executor, "ORPHAN_REAP_MIN_IDLE_MS", min_idle_ms)
    monkeypatch.setattr(task_executor, "CONSUMER_NAME", "me")
    return fake_redis, fake_ts


def test_dead_consumer_stuck_task_is_settled_then_acked(monkeypatch):
    redis, ts = _wire(
        monkeypatch,
        page=[_entry("dead", "1-0", 5000)],
        payloads={"1-0": {"id": "task-A"}},
        heartbeats={"dead": None},  # no heartbeat -> dead
        settle_rows={"task-A": 1},
    )
    assert task_executor.reap_orphaned_tasks() == 1
    assert ts.settled == ["task-A"]
    assert redis.acked == ["1-0"], "message must be acked after settle"
    assert redis.REDIS.xadds == 0, "reaper must NEVER re-add (no #8358 duplicate)"


def test_live_consumer_is_never_reaped(monkeypatch):
    redis, ts = _wire(
        monkeypatch,
        page=[_entry("busy", "1-0", 999999)],
        payloads={"1-0": {"id": "task-A"}},
        heartbeats={"busy": time.time()},  # fresh heartbeat -> alive
        settle_rows={"task-A": 1},
    )
    assert task_executor.reap_orphaned_tasks() == 0
    assert ts.settled == []
    assert redis.acked == []


def test_self_consumer_skipped(monkeypatch):
    redis, ts = _wire(
        monkeypatch,
        page=[_entry("me", "1-0", 999999)],
        payloads={"1-0": {"id": "task-A"}},
        heartbeats={"me": None},
        settle_rows={"task-A": 1},
    )
    assert task_executor.reap_orphaned_tasks() == 0
    assert ts.settled == []


def test_idle_below_margin_skipped(monkeypatch):
    redis, ts = _wire(
        monkeypatch,
        page=[_entry("dead", "1-0", 100)],
        payloads={"1-0": {"id": "task-A"}},
        heartbeats={"dead": None},
        settle_rows={"task-A": 1},
    )
    assert task_executor.reap_orphaned_tasks() == 0
    assert redis.acked == []


def test_terminal_task_is_acked_but_not_counted(monkeypatch):
    # settle_stalled_task returns 0 (row already terminal) -> the atomic guard prevented a clobber;
    # the message is still acked to clear the dead PEL, but nothing is counted as settled.
    redis, ts = _wire(
        monkeypatch,
        page=[_entry("dead", "1-0", 5000)],
        payloads={"1-0": {"id": "done-task"}},
        heartbeats={"dead": None},
        settle_rows={"done-task": 0},
    )
    assert task_executor.reap_orphaned_tasks() == 0
    assert ts.settled == ["done-task"]  # attempted, guarded to no-op at write time
    assert redis.acked == ["1-0"]


def test_transient_read_error_is_not_acked(monkeypatch):
    # Finding 1 (v2): a transient read error (read_ok False) must NOT ack — else the un-settled task
    # is stranded permanently. The message stays in the PEL to retry next cycle.
    redis, ts = _wire(
        monkeypatch,
        page=[_entry("dead", "1-0", 5000)],
        payloads={"1-0": "RAISE"},
        heartbeats={"dead": None},
        settle_rows={},
    )
    assert task_executor.reap_orphaned_tasks() == 0
    assert ts.settled == [], "must not settle when the read failed"
    assert redis.acked == [], "must NOT ack a message whose read raised (retry next cycle)"


def test_read_pending_payload_never_readds_and_ack_uses_xack(monkeypatch):
    # Finding 5: exercise the REAL redis_conn helpers to lock the "never re-add" property.
    fake = _FakeStreamClient({})
    fake.xrange = lambda q, a, b: [(a, {"message": '{"id": "task-Z"}'})]
    monkeypatch.setattr(REDIS_CONN, "REDIS", fake)
    read_ok, payload = REDIS_CONN.read_pending_payload("q0", "1-0")
    assert read_ok is True and payload == {"id": "task-Z"}
    assert fake.xadds == 0, "read_pending_payload must not re-add"
    assert REDIS_CONN.ack_message("q0", "grp", "1-0") is True
    assert fake.xacks == ["1-0"]
    assert fake.xadds == 0, "ack path must not re-add"
