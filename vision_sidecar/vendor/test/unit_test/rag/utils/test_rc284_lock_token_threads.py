"""RC-284: a RedisDistributedLock acquired on one thread renews and reports ownership on another.

GraphRAG's lease acquires through ``thread_pool_exec(lock.acquire)`` and renews through
``thread_pool_exec(lock.renew)``; doc metadata checks ``lock.lock.owned()``. With valkey's
default ``thread_local=True`` the token lived only on the acquiring thread, so renewal from any
other worker thread answered False and the lease failed closed at its first renewal.
"""

import threading

import pytest

from rag.utils import redis_conn


class _Script:
    def __init__(self, result):
        self._result = result

    def __call__(self, keys=None, args=None, client=None):
        return self._result


class _Encoder:
    def encode(self, value):
        return value.encode() if isinstance(value, str) else value


class _FakeValkey:
    """Enough of a valkey client for Lock.acquire / extend / owned, with no server."""

    def __init__(self):
        self.values = {}

    def register_script(self, script):
        return _Script(1)

    def set(self, name, token, nx=False, px=None):
        if nx and name in self.values:
            return False
        self.values[name] = token
        return True

    def get(self, name):
        return self.values.get(name)

    def get_encoder(self):
        return _Encoder()


@pytest.fixture
def fake_redis(monkeypatch):
    client = _FakeValkey()
    # valkey caches its Lua scripts on the Lock class (sol review): start each test with an empty cache so the
    # fake registers its own, and let monkeypatch restore the real cache for later tests.
    for attr in ("lua_release", "lua_extend", "lua_reacquire"):
        monkeypatch.setattr(redis_conn.Lock, attr, None, raising=False)
    monkeypatch.setattr(redis_conn.REDIS_CONN, "REDIS", client, raising=False)
    monkeypatch.setattr(redis_conn.REDIS_CONN, "delete_if_equal", lambda key, value: None, raising=False)
    return client


def _on_other_thread(fn):
    out = {}

    def run():
        out["value"] = fn()

    worker = threading.Thread(target=run)
    worker.start()
    worker.join(timeout=10)
    assert not worker.is_alive()
    return out["value"]


def test_renew_on_another_thread_keeps_the_lease(fake_redis):
    lock = redis_conn.RedisDistributedLock("rc284", lock_value="owner-token", timeout=30)
    assert _on_other_thread(lock.acquire) is True
    assert _on_other_thread(lock.renew) is True
    assert lock.renew() is True


def test_owned_on_another_thread_sees_the_owner(fake_redis):
    lock = redis_conn.RedisDistributedLock("rc284-owned", lock_value="owner-token", timeout=30)
    assert _on_other_thread(lock.acquire) is True
    assert _on_other_thread(lock.lock.owned) is True


def test_spin_acquire_refresh_keeps_the_shared_token(fake_redis):
    import asyncio

    lock = redis_conn.RedisDistributedLock("rc284-spin", lock_value="owner-token", timeout=30)
    asyncio.run(lock.spin_acquire())
    assert _on_other_thread(lock.renew) is True
