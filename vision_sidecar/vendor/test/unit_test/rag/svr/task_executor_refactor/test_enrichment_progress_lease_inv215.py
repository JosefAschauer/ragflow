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
"""Invariant 215 (RC-43, RC-44): an artifact enrichment run reports stage progress and a throttled
in-stage heartbeat, and a run that meets a held document lease names the holder; the lease value
stays unique per execution, so a duplicate delivery of one task id never takes over a live lease.

The lease pins run the real ``RedisDistributedLock`` and valkey ``Lock`` over an in-memory Redis
(the container's Redis is production; nothing is written there)."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from rag.svr.task_executor_refactor import task_handler as th
from rag.svr.task_executor_refactor.task_handler import TaskHandler
from test.unit_test.rag.svr.task_executor_refactor.conftest import make_task_context

_TH = "rag.svr.task_executor_refactor.task_handler"


# ---------------------------------------------------------------- in-memory Redis


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class _FakeRedis:
    """What valkey's Lock and RedisDB.delete_if_equal use: set nx/px, get, pttl, the scripts."""

    def __init__(self):
        self.data = {}  # key -> [value bytes, ttl ms]

    def get_encoder(self):
        return SimpleNamespace(encode=lambda v: v if isinstance(v, bytes) else str(v).encode())

    def set(self, name, value, nx=False, px=None):
        if nx and name in self.data:
            return None
        self.data[name] = [value if isinstance(value, bytes) else str(value).encode(), px]
        return True

    def get(self, name):
        entry = self.data.get(name)
        return entry[0] if entry else None

    def pttl(self, name):
        entry = self.data.get(name)
        return -2 if entry is None else (entry[1] if entry[1] is not None else -1)

    def _matches(self, name, token):
        token = token if isinstance(token, bytes) else str(token).encode()
        return name in self.data and self.data[name][0] == token

    def release(self, keys, args, client=None):
        if self._matches(keys[0], args[0]):
            del self.data[keys[0]]
            return 1
        return 0

    def extend(self, keys, args, client=None):
        if not self._matches(keys[0], args[0]):
            return 0
        self.data[keys[0]][1] = int(args[1])
        return 1


@pytest.fixture
def redis(monkeypatch):
    from valkey.lock import Lock

    from rag.utils import redis_conn

    fake = _FakeRedis()
    conn = SimpleNamespace(
        REDIS=fake,
        get=fake.get,
        delete_if_equal=lambda key, value: bool(fake.release([key], [value])),
    )
    monkeypatch.setattr(redis_conn, "REDIS_CONN", conn)
    monkeypatch.setattr(Lock, "lua_release", fake.release)
    monkeypatch.setattr(Lock, "lua_extend", fake.extend)
    monkeypatch.setattr(Lock, "lua_reacquire", fake.extend)
    return fake


@pytest.fixture(autouse=True)
def _dataset_at_generation_zero(monkeypatch):
    # RC-267: the enrichment run reads the dataset's vision generation strictly; the mock task is stamped 0.
    monkeypatch.setattr(th.KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, kb_id: 0))


def _done_doc():
    return SimpleNamespace(id="doc_1", run="3", process_begin_at="gen-1", artifact_enrichment_version="")


# ---------------------------------------------------------------- RC-44 lease


@pytest.mark.asyncio
async def test_l1_the_lease_value_names_the_task_and_differs_per_execution():
    values = []

    def _lock(key, **kw):
        values.append(kw.get("lock_value"))
        return MagicMock(acquire=MagicMock(return_value=False))

    for _ in range(2):
        ctx = make_task_context(task_type="artifact_enrichment", doc_id="doc_1")
        with patch(f"{_TH}.DocumentService") as mock_ds, patch(f"{_TH}.RedisDistributedLock", side_effect=_lock), \
                patch(f"{_TH}._enrichment_lease_holder", return_value="held"):
            mock_ds.get_by_id.return_value = (True, _done_doc())
            await TaskHandler(ctx=ctx)._run_artifact_enrichment()
    assert all(v.startswith("task_1:") for v in values) and values[0] != values[1]


@pytest.mark.asyncio
async def test_l2_l3_a_held_lease_is_named_and_a_duplicate_delivery_does_not_take_it_over(redis):
    from rag.utils.redis_conn import RedisDistributedLock
    from rag.utils.vision_rag import artifact_enrichment_lock_key

    key = artifact_enrichment_lock_key("kb_1", "doc_1")
    live = RedisDistributedLock(key, lock_value="task_1:aaaa", timeout=1800, blocking_timeout=0)
    assert live.acquire()

    ctx = make_task_context(task_type="artifact_enrichment", doc_id="doc_1")  # the same task id, delivered again
    load = AsyncMock()
    with patch(f"{_TH}.DocumentService") as mock_ds, patch(f"{_TH}.load_ordered_chunks_for_enrichment", new=load):
        mock_ds.get_by_id.return_value = (True, _done_doc())
        await TaskHandler(ctx=ctx)._run_artifact_enrichment()

    msg = ctx.progress_cb.call_args.kwargs["msg"]
    assert ctx.progress_cb.call_args.kwargs["prog"] == -1
    assert "held by task_1:aaaa" in msg and "expires in 1800 s" in msg
    load.assert_not_awaited()
    assert redis.get(key) == b"task_1:aaaa" and live.renew()  # the live run keeps its lease


def test_l4_a_lease_gone_before_the_read_is_reported_as_just_ended(redis):
    assert "just ended" in th._enrichment_lease_holder("no-such-key")


# ---------------------------------------------------------------- RC-43 progress


@pytest.fixture
def run_env(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(th.time, "monotonic", clock)
    ctx = make_task_context(
        task_type="artifact_enrichment", doc_id="doc_1",
        kb_parser_config={"artifact_enrichment_enabled": True, "artifact_enrichment_vlm_model": "vl",
                          "artifact_heading_prefix_enabled": True},
    )
    ctx.has_canceled_func = MagicMock(return_value=False)
    return ctx, clock


async def _full_run(ctx, lane, writer):
    group = {"artifact_group_id": "g1", "member_ids": ["c1", "c2"], "artifact_group_kind": "section", "artifact_group_n": 2}
    with patch(f"{_TH}.DocumentService") as mock_ds, \
            patch(f"{_TH}.load_ordered_chunks_for_enrichment", new=AsyncMock(return_value=[{"id": "c1"}, {"id": "c2"}])), \
            patch(f"{_TH}.discover_artifact_groups", return_value=([group], {})), \
            patch(f"{_TH}.discover_abstain_candidates", return_value=[{"member_ids": ["c1", "c2"]}]), \
            patch(f"{_TH}.adjudicate_abstain_candidates", new=lane), \
            patch(f"{_TH}.build_and_index_ordinary_groups", new=writer), \
            patch(f"{_TH}.probe_group_gc_indexes", return_value={}), \
            patch(f"{_TH}.gc_stale_group_points", new=AsyncMock(return_value=set())), \
            patch(f"{_TH}.gc_stale_member_stamps", new=AsyncMock(return_value=0)), \
            patch(f"{_TH}.reembed_heading_prefixes_for_doc", new=AsyncMock(return_value=(0, 0, 0))), \
            patch.object(TaskHandler, "_bind_embedding_model", new=AsyncMock(return_value=(MagicMock(), 1024))), \
            patch(f"{_TH}.RedisDistributedLock") as mock_lock:
        mock_lock.return_value.acquire.return_value = True
        mock_lock.return_value.renew.return_value = True
        mock_ds.get_by_id.return_value = (True, _done_doc())
        mock_ds.update_by_id.return_value = True
        await TaskHandler(ctx=ctx)._run_artifact_enrichment()


def _calls(ctx):
    return [(c.kwargs.get("prog", c.args[0] if c.args else None), c.kwargs.get("msg", c.args[1] if len(c.args) > 1 else "")) for c in ctx.progress_cb.call_args_list]


def test_p1_stage_progress_climbs_below_one_until_the_final_report(run_env):
    ctx, _ = run_env
    asyncio.run(_full_run(ctx, AsyncMock(return_value=set()), AsyncMock(return_value=1)))
    progs = [p for p, _ in _calls(ctx)]
    assert progs == [0.10, 0.20, 0.60, 0.90, 1.0]


def test_p2_p3_heartbeat_is_throttled_and_resets_per_stage_and_skips_boundaries(run_env):
    ctx, clock = run_env

    async def _lane(**kw):
        for _ in range(100):
            kw["cancel_check"]()  # 100 units inside 30 s: no heartbeat
        clock.now += 30
        kw["cancel_check"]()  # the 101st after 30 s: one heartbeat
        kw["cancel_check"]()  # right after a heartbeat: none (the throttle clock moved)
        clock.now += 40  # time passes before the next stage report, which must reset the clock
        return set()

    async def _writer(**kw):
        kw["cancel_check"]()  # the stage report reset the clock: no heartbeat
        clock.now += 31
        kw["cancel_check"]()  # one heartbeat, counted from this stage
        clock.now += 100  # the GC and stamp boundary checks follow: no stage, no heartbeat
        return 1

    asyncio.run(_full_run(ctx, _lane, _writer))
    beats = [(p, m) for p, m in _calls(ctx) if "started" in (m or "")]
    assert beats == [
        (0.20, "Artifact enrichment: VLM adjudication: 101 started"),
        (0.60, "Artifact enrichment: GROUP writing: 2 started"),
    ]
    assert _calls(ctx)[-1][0] == 1.0
