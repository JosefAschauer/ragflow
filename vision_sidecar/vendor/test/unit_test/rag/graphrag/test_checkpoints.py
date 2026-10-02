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

import pytest

from rag.graphrag import checkpoints


class _FakeRedisClient:
    def __init__(self, conn):
        self.conn = conn
        self.expirations = {}
        self.scan_counts = []

    def expire(self, key, ttl):
        self.expirations[key] = ttl
        return True

    def get(self, key):
        return self.conn.values.get(key)

    def incr(self, key):
        value = int(self.conn.values.get(key, 0)) + 1
        self.conn.values[key] = str(value)
        return value

    def pipeline(self, transaction=True):
        assert transaction is True
        return _FakeRedisPipeline(self.conn)

    def sscan_iter(self, key, count=None):
        self.scan_counts.append((key, count))
        yield from self.conn.sets.get(key, set())


class _FakeRedisPipeline:
    def __init__(self, conn):
        self.conn = conn
        self.commands = []

    def set(self, key, value, ex=None):
        self.commands.append(("set", key, value, ex))
        return self

    def sadd(self, key, member):
        self.commands.append(("sadd", key, member))
        return self

    def expire(self, key, ttl):
        self.commands.append(("expire", key, ttl))
        return self

    def execute(self):
        if self.conn.fail_pipeline:
            raise RuntimeError("redis transaction failed")
        for command in self.commands:
            match command:
                case ("set", key, value, ttl):
                    self.conn.values[key] = value
                    if ttl is not None:
                        self.conn.REDIS.expire(key, ttl)
                case ("sadd", key, member):
                    self.conn.sets.setdefault(key, set()).add(member)
                case ("expire", key, ttl):
                    self.conn.REDIS.expire(key, ttl)
        return [True] * len(self.commands)


class _FakeRedisConn:
    def __init__(self):
        self.values = {}
        self.sets = {}
        self.REDIS = _FakeRedisClient(self)
        self.fail_set = False
        self.fail_pipeline = False

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value, exp=3600):
        if self.fail_set:
            return False
        self.values[key] = value
        self.REDIS.expire(key, exp)
        return True

    def sadd(self, key, member):
        self.sets.setdefault(key, set()).add(member)
        return True

    def smembers(self, key):
        raise AssertionError("checkpoint code must use sscan_iter instead of smembers")

    def delete(self, key):
        self.values.pop(key, None)
        self.sets.pop(key, None)
        return True


@pytest.fixture
def fake_redis(monkeypatch):
    fake = _FakeRedisConn()
    monkeypatch.setattr(checkpoints, "REDIS_CONN", fake)
    return fake


@pytest.mark.p1
def test_checkpoint_keys_are_stable():
    first = checkpoints.community_checkpoint_key("1", "2", ["B", "A"])
    second = checkpoints.community_checkpoint_key("1", "2", ["A", "B"])
    assert first == second

    pairs = [("alpha", "alfa"), ("beta", "bata")]
    reversed_pairs = list(reversed(pairs))
    assert checkpoints.resolution_checkpoint_key("entity", pairs) == checkpoints.resolution_checkpoint_key("entity", reversed_pairs)

    internally_reversed_pairs = [("alfa", "alpha"), ("bata", "beta")]
    assert checkpoints.resolution_checkpoint_key("entity", pairs) == checkpoints.resolution_checkpoint_key("entity", internally_reversed_pairs)


@pytest.mark.p1
@pytest.mark.asyncio
async def test_load_checkpoints_reads_redis_index(fake_redis, monkeypatch):
    await checkpoints.save_checkpoint("tenant-1", "kb-1", checkpoints.COMMUNITY_CHECKPOINT, "k1", {"value": 1})
    await checkpoints.save_checkpoint("tenant-1", "kb-1", checkpoints.COMMUNITY_CHECKPOINT, "k2", {"value": 2})
    await checkpoints.save_checkpoint("tenant-1", "kb-2", checkpoints.COMMUNITY_CHECKPOINT, "k3", {"value": 3})

    thread_pool_calls = []

    async def _fake_thread_pool_exec(func, *args, **kwargs):
        thread_pool_calls.append((func, args, kwargs))
        return func(*args, **kwargs)

    monkeypatch.setattr(checkpoints, "thread_pool_exec", _fake_thread_pool_exec)

    loaded = await checkpoints.load_checkpoints("tenant-1", "kb-1", checkpoints.COMMUNITY_CHECKPOINT, page_size=1)

    assert loaded == {"k1": {"value": 1}, "k2": {"value": 2}}
    assert thread_pool_calls == [
        (
            checkpoints._load_checkpoints_sync,
            ("tenant-1", "kb-1", checkpoints.COMMUNITY_CHECKPOINT, 1),
            {},
        )
    ]
    assert fake_redis.REDIS.scan_counts[-1] == (
        "graphrag:checkpoint:tenant-1:kb-1:graphrag_checkpoint_community:keys",
        1,
    )


@pytest.mark.p2
@pytest.mark.asyncio
async def test_save_checkpoint_degrades_on_redis_failure(fake_redis):
    fake_redis.fail_pipeline = True

    saved = await checkpoints.save_checkpoint("tenant-1", "kb-1", checkpoints.RESOLUTION_CHECKPOINT, "key-1", {"ok": True})

    assert saved is False
    assert fake_redis.values == {}
    assert fake_redis.sets == {}


@pytest.mark.p2
@pytest.mark.asyncio
async def test_cleanup_checkpoints_deletes_redis_stage_keys(fake_redis):
    await checkpoints.save_checkpoint("tenant-1", "kb-1", checkpoints.RESOLUTION_CHECKPOINT, "k1", {"value": 1})
    await checkpoints.save_checkpoint("tenant-1", "kb-1", checkpoints.RESOLUTION_CHECKPOINT, "k2", {"value": 2})
    await checkpoints.save_checkpoint("tenant-1", "kb-1", checkpoints.COMMUNITY_CHECKPOINT, "k3", {"value": 3})

    cleaned = await checkpoints.cleanup_checkpoints("tenant-1", "kb-1", checkpoints.RESOLUTION_CHECKPOINT, page_size=1)

    assert cleaned is True
    assert await checkpoints.load_checkpoints("tenant-1", "kb-1", checkpoints.RESOLUTION_CHECKPOINT) == {}
    assert await checkpoints.load_checkpoints("tenant-1", "kb-1", checkpoints.COMMUNITY_CHECKPOINT) == {"k3": {"value": 3}}
    assert (
        "graphrag:checkpoint:tenant-1:kb-1:graphrag_checkpoint_resolution:keys",
        1,
    ) in fake_redis.REDIS.scan_counts


@pytest.mark.p1
def test_checkpoint_generation_retries_raw_redis_get_after_a_transient_failure(monkeypatch):
    class _FailingRedis:
        calls = 0

        def get(self, _key):
            self.calls += 1
            raise ConnectionError("temporary redis disconnect")

    class _WorkingRedis:
        calls = 0

        def get(self, _key):
            self.calls += 1
            return b"3"

    first = _FailingRedis()
    second = _WorkingRedis()

    class _RotatingRedisConn:
        reads = 0

        @property
        def REDIS(self):
            self.reads += 1
            return first if self.reads == 1 else second

    redis_conn = _RotatingRedisConn()
    monkeypatch.setattr(checkpoints, "REDIS_CONN", redis_conn)

    assert checkpoints.checkpoint_generation("tenant-1", "kb-1") == 3
    assert (redis_conn.reads, first.calls, second.calls) == (2, 1, 1)


@pytest.mark.p1
def test_checkpoint_generation_fails_closed_after_second_raw_redis_get_failure(monkeypatch):
    class _FailingRedis:
        calls = 0

        def get(self, _key):
            self.calls += 1
            raise ConnectionError("persistent redis disconnect")

    redis_client = _FailingRedis()
    monkeypatch.setattr(checkpoints, "REDIS_CONN", type("RedisConn", (), {"REDIS": redis_client})())

    with pytest.raises(RuntimeError, match="Redis generation read failed"):
        checkpoints.checkpoint_generation("tenant-1", "kb-1")
    assert redis_client.calls == 2


@pytest.mark.p1
@pytest.mark.asyncio
async def test_generation_zero_preserves_legacy_checkpoint_keys_and_pause_reuse(fake_redis):
    checkpoint_type = checkpoints.EXTRACTION_CHECKPOINT
    assert checkpoints.checkpoint_generation("tenant-1", "kb-1") == 0
    assert checkpoints._checkpoint_index_key("tenant-1", "kb-1", checkpoint_type) == "graphrag:checkpoint:tenant-1:kb-1:graphrag_checkpoint_extraction_v1:keys"
    assert checkpoints._checkpoint_data_key("tenant-1", "kb-1", checkpoint_type, "resume") == "graphrag:checkpoint:tenant-1:kb-1:graphrag_checkpoint_extraction_v1:resume"

    await checkpoints.save_checkpoint("tenant-1", "kb-1", checkpoint_type, "resume", {"leaf": 1})

    # A pause does not advance generation, so the ordinary resumable path is
    # byte-for-byte compatible with the legacy namespace.
    assert checkpoints.checkpoint_generation("tenant-1", "kb-1") == 0
    assert await checkpoints.load_checkpoints("tenant-1", "kb-1", checkpoint_type) == {"resume": {"leaf": 1}}


@pytest.mark.p1
@pytest.mark.asyncio
async def test_full_rebuild_generation_isolates_all_checkpoint_types_and_late_stale_saves(fake_redis):
    checkpoint_types = (
        checkpoints.EXTRACTION_CHECKPOINT,
        checkpoints.RESOLUTION_CHECKPOINT,
        checkpoints.COMMUNITY_CHECKPOINT,
    )
    for checkpoint_type in checkpoint_types:
        assert await checkpoints.save_checkpoint("tenant-1", "kb-1", checkpoint_type, "old", {"generation": 0})

    generation = checkpoints.advance_checkpoint_generation("tenant-1", "kb-1")

    assert generation == 1
    for checkpoint_type in checkpoint_types:
        # Every old type is invisible to the full rebuild, even with the same
        # content fingerprint/checkpoint key.
        assert await checkpoints.load_checkpoints("tenant-1", "kb-1", checkpoint_type, generation=generation) == {}
        assert await checkpoints.save_checkpoint(
            "tenant-1",
            "kb-1",
            checkpoint_type,
            "late-stale-save",
            {"generation": 0},
            generation=0,
        )
        assert await checkpoints.load_checkpoints("tenant-1", "kb-1", checkpoint_type, generation=generation) == {}
        assert await checkpoints.save_checkpoint(
            "tenant-1",
            "kb-1",
            checkpoint_type,
            "new",
            {"generation": generation},
            generation=generation,
        )
        assert await checkpoints.load_checkpoints("tenant-1", "kb-1", checkpoint_type, generation=generation) == {"new": {"generation": generation}}

    # A pause/resume after this rebuild does not advance again: it reuses the
    # current generation's checkpoints, never the pre-rebuild generation zero
    # values above.
    assert checkpoints.checkpoint_generation("tenant-1", "kb-1") == generation
    assert await checkpoints.load_checkpoints(
        "tenant-1",
        "kb-1",
        checkpoints.RESOLUTION_CHECKPOINT,
        generation=checkpoints.checkpoint_generation("tenant-1", "kb-1"),
    ) == {"new": {"generation": generation}}

    # Cleanup is generation-scoped too: a stale worker cannot erase the new
    # build's checkpoints by running its old completion cleanup late.
    assert await checkpoints.cleanup_checkpoints("tenant-1", "kb-1", checkpoints.EXTRACTION_CHECKPOINT, generation=0)
    assert await checkpoints.load_checkpoints("tenant-1", "kb-1", checkpoints.EXTRACTION_CHECKPOINT, generation=generation) == {"new": {"generation": generation}}
    assert await checkpoints.cleanup_checkpoints("tenant-1", "kb-1", checkpoints.EXTRACTION_CHECKPOINT, generation=generation)
    assert await checkpoints.load_checkpoints("tenant-1", "kb-1", checkpoints.EXTRACTION_CHECKPOINT, generation=generation) == {}
