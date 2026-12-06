"""PINNING (RC-442, invariant 307): the CancelFlagKeeper re-arms the cancel flag of every held task id.

A cancel writer sets `{id}-cancel` with a one-hour TTL. A phase with no cancel check that outlasted the TTL lost the
cancel. While an id is held, the keeper's own thread and client re-arm `EXPIRE key ttl` every interval; EXPIRE on a
missing key is a no-op, so renewal never creates a flag.

Cells (plan `plan_rc442_lost_cancel.md` r3): C1-C9 and C12-C14 here; C10, C11 and C15-C17 drive the executor in
`test_cancel_flag_keeper_executor.py`.
"""
import inspect
import logging
import socket
import threading
import time

import pytest

from rag.svr.cancel_flag_keeper import CancelFlagKeeper, make_keeper_client

TTL = 3600


def _key(task_id):
    return f"{task_id}-cancel"


class _Store:
    """A Redis keyspace with a settable clock: key -> (value, expires_at)."""

    def __init__(self):
        self.now = 0.0
        self.data = {}

    def set(self, key, value, ttl):
        self.data[key] = (value, self.now + ttl)

    def get(self, key):
        item = self.data.get(key)
        if item is None:
            return None
        value, expires_at = item
        if self.now >= expires_at:
            del self.data[key]
            return None
        return value

    def ttl(self, key):
        return self.data[key][1] - self.now if self.get(key) is not None else None

    def expire(self, key, ttl):
        if self.get(key) is None:
            return False
        self.data[key] = (self.data[key][0], self.now + ttl)
        return True


class _Pipe:
    def __init__(self, client):
        self.client = client
        self.ops = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def expire(self, key, ttl):
        self.ops.append((key, ttl))

    def set(self, key, value, ex=None):  # a real pipeline has it; renewal must never use it (C2)
        self.ops.append(("SET", key, ex))

    def _apply(self, op):
        if op[0] == "SET":
            self.client.store.set(op[1], "x", op[2] or 0)
            return True
        return self.client.store.expire(*op)

    def execute(self):
        self.client.executed.append(list(self.ops))
        if self.client.fail_next:
            self.client.fail_next -= 1
            raise ConnectionError("pipeline down")
        return [self._apply(op) for op in self.ops]


class _Client:
    def __init__(self, store, fail_next=0):
        self.store = store
        self.fail_next = fail_next
        self.executed = []
        self.transactions = []
        self.closed = 0

    def pipeline(self, transaction=True):
        self.transactions.append(transaction)
        return _Pipe(self)

    def close(self):
        self.closed += 1


class _Factory:
    def __init__(self, store, fail_calls=0, pipe_fail_first=0):
        self.store = store
        self.fail_calls = fail_calls
        self.pipe_fail_first = pipe_fail_first
        self.clients = []

    def __call__(self):
        if self.fail_calls:
            self.fail_calls -= 1
            raise ConnectionError("redis unreachable")
        fail = self.pipe_fail_first if not self.clients else 0
        client = _Client(self.store, fail_next=fail)
        self.clients.append(client)
        return client


def _keeper(store, interval=30.0, **kw):
    factory = _Factory(store, **kw)
    return CancelFlagKeeper(_key, TTL, factory, interval=interval), factory


def test_c1_held_flag_ttl_is_rearmed():
    store = _Store()
    store.set(_key("t1"), "x", TTL)
    keeper, _ = _keeper(store)
    keeper.hold("t1")
    store.now = 1000
    assert keeper.tick() == 1
    assert store.ttl(_key("t1")) == TTL


def test_c2_held_id_without_flag_creates_no_key():
    store = _Store()
    keeper, factory = _keeper(store)
    keeper.hold("t1")
    assert keeper.tick() == 0
    assert store.data == {}
    assert factory.clients[0].executed == [[(_key("t1"), TTL)]]


def test_c3_only_the_flagged_key_is_renewed_and_every_id_is_sent():
    store = _Store()
    store.set(_key("b"), "x", TTL)
    keeper, factory = _keeper(store)
    for task_id in ("a", "b", "c"):
        keeper.hold(task_id)
    store.now = 500
    assert keeper.tick() == 1
    assert set(store.data) == {_key("b")} and store.ttl(_key("b")) == TTL
    assert {k for k, _ in factory.clients[0].executed[0]} == {_key("a"), _key("b"), _key("c")}


def test_c4_a_failing_pipeline_drops_the_client_and_the_loop_survives(caplog):
    store = _Store()
    store.set(_key("t1"), "x", TTL)
    keeper, factory = _keeper(store, interval=0.02, pipe_fail_first=1)
    keeper.hold("t1")
    stop = threading.Event()
    with caplog.at_level(logging.WARNING):
        thread = keeper.start(stop)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not (len(factory.clients) >= 2 and factory.clients[1].executed):
            time.sleep(0.01)
        stop.set()
        thread.join(5)
    assert not thread.is_alive()
    assert any("renewal of 1 held task(s) failed" in r.getMessage() for r in caplog.records)
    assert factory.clients[0].closed == 1
    assert len(factory.clients) >= 2 and factory.clients[1].executed


def test_c5_no_held_ids_builds_no_client_and_sends_nothing():
    store = _Store()
    keeper, factory = _keeper(store)
    assert keeper.tick() == 0
    assert factory.clients == []


def test_c6_an_unreachable_redis_is_logged_and_a_later_tick_renews(caplog):
    store = _Store()
    store.set(_key("t1"), "x", TTL)
    keeper, factory = _keeper(store, fail_calls=1)
    keeper.hold("t1")
    with caplog.at_level(logging.WARNING):
        assert keeper.tick() == 0
    assert any("redis unreachable" in r.getMessage() for r in caplog.records)
    store.now = 100
    assert keeper.tick() == 1 and store.ttl(_key("t1")) == TTL


def test_c7_the_keeper_ttl_equals_the_writers_default_exp():
    from api.db.services.task_service import CANCEL_FLAG_TTL_SECONDS, cancel_flag_key
    from rag.utils.redis_conn import REDIS_CONN

    # RedisDB is wrapped by @singleton (the name is a factory function), so read the class off the instance.
    assert CANCEL_FLAG_TTL_SECONDS == inspect.signature(type(REDIS_CONN).set).parameters["exp"].default
    assert cancel_flag_key("abc") == "abc-cancel"


def test_c8_clock_end_to_end_with_has_canceled(monkeypatch):
    from api.db.services import task_service
    from api.db.services.task_service import CANCEL_FLAG_TTL_SECONDS, cancel_flag_key, has_canceled

    store = _Store()
    monkeypatch.setattr(task_service, "REDIS_CONN", store)
    keeper = CancelFlagKeeper(cancel_flag_key, CANCEL_FLAG_TTL_SECONDS, _Factory(store), interval=30.0)
    keeper.hold("t1")
    store.set(cancel_flag_key("t1"), "x", CANCEL_FLAG_TTL_SECONDS)  # the cancel arrives at t0 = 0
    last_renewal = None
    while store.now < 7200:
        store.now += 30
        if keeper.tick():
            last_renewal = store.now
    assert has_canceled("t1") is True
    keeper.release("t1")
    store.now = last_renewal + 3599
    assert has_canceled("t1") is True
    store.now = last_renewal + 3601
    assert has_canceled("t1") is False


def test_c9_the_holder_count():
    store = _Store()
    store.set(_key("t1"), "x", TTL)
    keeper, _ = _keeper(store)
    keeper.hold("t1")
    keeper.hold("t1")
    keeper.release("t1")
    assert keeper.held() == ["t1"] and keeper.tick() == 1
    keeper.release("t1")
    assert keeper.held() == [] and keeper._holders == {}
    assert keeper.tick() == 0
    keeper.release("t1")  # an extra release is ignored: no negative count
    assert keeper._holders == {}
    keeper.hold("t1")
    assert keeper.held() == ["t1"] and keeper.tick() == 1
    keeper.release("t1")
    assert keeper.held() == []


def test_c9_holding_releases_on_an_exception():
    keeper, _ = _keeper(_Store())
    with pytest.raises(RuntimeError):
        with keeper.holding("t1"):
            assert keeper.held() == ["t1"]
            raise RuntimeError("boom")
    assert keeper.held() == []


def test_c12_a_blocked_event_loop_does_not_stop_renewal():
    import asyncio

    store = _Store()
    store.set(_key("t1"), "x", TTL)
    keeper, factory = _keeper(store, interval=0.02)
    stop = threading.Event()
    thread = keeper.start(stop)

    async def blocked_handler():
        with keeper.holding("t1"):
            time.sleep(0.5)  # noqa: ASYNC251 -- the blocked loop is the cell: no coroutine runs meanwhile

    try:
        asyncio.run(blocked_handler())
    finally:
        stop.set()
        thread.join(5)
    renewals = sum(len(batch) for c in factory.clients for batch in c.executed)
    assert renewals >= 5


def _stalling_server():
    """A RESP server that answers connection setup (+OK per command) and never answers the EXPIRE pipeline.

    It buffers the byte stream and parses complete RESP arrays, so a command split across recv() calls is still one
    command."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    seen = []

    def next_command(buf):
        """(args, rest) for one complete `*N\\r\\n($len\\r\\n<data>\\r\\n)*N` array, or (None, buf)."""
        if not buf.startswith(b"*") or b"\r\n" not in buf:
            return None, buf
        head, rest = buf[1:].split(b"\r\n", 1)
        args = []
        for _ in range(int(head)):
            if b"\r\n" not in rest:
                return None, buf
            size_line, rest = rest.split(b"\r\n", 1)
            size = int(size_line[1:])
            if len(rest) < size + 2:
                return None, buf
            args.append(rest[:size])
            rest = rest[size + 2:]
        return args, rest

    def serve():
        try:
            conn, _ = srv.accept()
        except OSError:
            return
        buf = b""
        stalled = False
        with conn:
            while True:
                try:
                    data = conn.recv(65536)
                except OSError:
                    return
                if not data:
                    return
                buf += data
                while True:
                    args, buf = next_command(buf)
                    if args is None:
                        break
                    seen.append(args)
                    if args[0].upper() == b"EXPIRE":
                        stalled = True  # the stalled reply: this and every later command go unanswered
                    if not stalled:
                        conn.sendall(b"+OK\r\n")

    threading.Thread(target=serve, daemon=True).start()
    return srv, seen


def test_c13_a_stalled_reply_times_out_and_the_next_tick_recovers(caplog):
    srv, seen = _stalling_server()
    port = srv.getsockname()[1]
    store = _Store()
    store.set(_key("t1"), "x", TTL)
    params = {"host": "127.0.0.1", "port": port, "db": 0, "decode_responses": True}
    calls = []

    def factory():
        calls.append(1)
        if len(calls) == 1:
            return make_keeper_client(params, 0.3)
        return _Client(store)

    keeper = CancelFlagKeeper(_key, TTL, factory, interval=30.0)
    keeper.hold("t1")
    result = {}
    worker = threading.Thread(target=lambda: result.setdefault("n", keeper.tick()), daemon=True)
    started = time.monotonic()
    with caplog.at_level(logging.WARNING):
        worker.start()
        worker.join(5)
    elapsed = time.monotonic() - started
    try:
        assert not worker.is_alive(), "a stalled Redis must not block a tick past the socket timeout"
        assert any(a[0].upper() == b"EXPIRE" for a in seen), "the stall must be at the pipeline reply, after setup"
        # One read timeout (0.3 s) at the stalled reply: setup was answered at once.
        assert result["n"] == 0 and 0.25 <= elapsed < 1.5
        assert any("failed" in r.getMessage() and "imeout" in r.getMessage() for r in caplog.records)
        assert keeper._client is None
        assert keeper.tick() == 1
    finally:
        srv.close()


def test_c13_the_keeper_client_carries_timeouts_and_no_retry():
    client = make_keeper_client({"host": "127.0.0.1", "port": 6379, "db": 0, "decode_responses": True}, 7.0)
    kwargs = client.connection_pool.connection_kwargs
    assert kwargs["socket_timeout"] == 7.0 and kwargs["socket_connect_timeout"] == 7.0
    conn = client.connection_pool.make_connection()
    assert conn.retry._retries == 0


def test_c14_pipeline_shape():
    store = _Store()
    store.set(_key("a"), "x", TTL)
    store.set(_key("b"), "x", TTL)
    keeper, factory = _keeper(store)
    for task_id in ("a", "b", "c"):
        keeper.hold(task_id)
    assert keeper.tick() == 2
    client = factory.clients[0]
    assert client.transactions == [False]
    assert len(client.executed) == 1
    assert sorted(client.executed[0]) == [(_key("a"), TTL), (_key("b"), TTL), (_key("c"), TTL)]
