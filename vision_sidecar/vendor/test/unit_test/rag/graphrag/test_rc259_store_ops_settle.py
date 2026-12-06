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
"""RC-259 at the GraphRAG write path.

``insert_chunks_bounded`` used a default gather: when one batch failed, batches
still queued on the semaphore started later, after the caller's lease had
drained and released. And ``_run_with_retry`` started the next attempt (which
deletes and rewrites the graph rows) while shielded store operations of the
failed attempt were still running.
"""

import asyncio
import threading
from pathlib import Path

import pytest

from rag.graphrag import utils as graphrag_utils
from rag.graphrag.general import index as graphrag_index
from rag.graphrag.general.index import _RenewingLockLease, _run_with_retry
from rag.graphrag.utils import insert_chunks_bounded, persistent_store_exec

pytestmark = pytest.mark.p2

REPO = Path(__file__).resolve().parents[4]


class _RenewedLock:
    timeout = 1

    @staticmethod
    def renew():
        return True


def test_s2_a_failed_insert_batch_starts_no_queued_batch(monkeypatch):
    """Three one-chunk batches, one in flight at a time. The first fails every attempt: once the error is raised, no
    batch starts or is still running, however long the caller goes on."""
    inserted = []

    class _Store:
        @staticmethod
        def insert(batch, _index, _kb_id):
            inserted.append(batch[0]["id"])
            return ["boom"] if batch[0]["id"] == "c0" else []

    real_sleep = asyncio.sleep

    async def no_backoff(_seconds):
        await real_sleep(0)

    monkeypatch.setattr(graphrag_utils, "_INSERT_BULK_SIZE", 1)
    monkeypatch.setattr(graphrag_utils, "_INSERT_CONCURRENCY", 1)
    monkeypatch.setattr(graphrag_utils.settings, "docStoreConn", _Store(), raising=False)
    monkeypatch.setattr(graphrag_utils.search, "index_name", lambda tenant_id: f"idx_{tenant_id}")

    async def scenario():
        monkeypatch.setattr(graphrag_utils.asyncio, "sleep", no_backoff)
        try:
            with pytest.raises(Exception, match="Insert chunk error"):
                await insert_chunks_bounded([{"id": "c0"}, {"id": "c1"}, {"id": "c2"}], "tenant", "kb")
        finally:
            monkeypatch.setattr(graphrag_utils.asyncio, "sleep", real_sleep)
        at_raise = list(inserted)
        await real_sleep(0.1)  # a detached sibling would insert here
        return at_raise, list(inserted)

    at_raise, later = asyncio.run(scenario())
    # The failing batch hands its semaphore slot to c1 before the error reaches the parent, so c1 may have
    # started; it has ended when the error is raised. Nothing starts or runs afterwards, and c2 never starts.
    assert later == at_raise
    assert at_raise[:3] == ["c0", "c0", "c0"]
    assert "c2" not in later


def test_s3_a_retry_starts_only_after_the_failed_attempts_store_writes_ended():
    """Attempt one submits a store write under the lease and fails while the write still runs in its worker.
    Attempt two must not start before that write ended."""
    events = []
    gate = threading.Event()
    state = {"attempt": 0}

    async def scenario():
        loop = asyncio.get_running_loop()
        write_started = asyncio.Event()

        def slow_write():
            loop.call_soon_threadsafe(write_started.set)
            assert gate.wait(5)
            events.append("write ended")

        async def attempt():
            state["attempt"] += 1
            if state["attempt"] == 1:
                state["write"] = asyncio.ensure_future(persistent_store_exec(slow_write))
                await write_started.wait()
                raise RuntimeError("attempt one failed")
            events.append("attempt two started")
            return "done"

        async def owner():
            async with _RenewingLockLease(_RenewedLock(), "test lock", renewal_interval_seconds=0.01):
                return await _run_with_retry("merge", attempt, attempts=2, timeout_seconds=0, backoff_seconds=0, backoff_max_seconds=0)

        task = asyncio.create_task(owner())
        async with asyncio.timeout(5):
            await write_started.wait()
        await asyncio.sleep(0.05)  # without the drain, attempt two starts here
        state["attempt_two_waited"] = state["attempt"] == 1
        gate.set()
        async with asyncio.timeout(5):
            result = await task
        await asyncio.wait({state["write"]})
        return result

    assert asyncio.run(scenario()) == "done"
    assert state["attempt_two_waited"] is True
    assert events == ["write ended", "attempt two started"]


def test_s3c_a_cancel_during_the_retry_drain_ends_the_retry_after_the_write_ended():
    """The owner is cancelled while ``_run_with_retry`` drains the failed attempt's write: no second attempt, and
    the cancel propagates only after the write ended."""
    events = []
    gate = threading.Event()
    state = {"attempt": 0}

    async def scenario():
        loop = asyncio.get_running_loop()
        write_started = asyncio.Event()

        def slow_write():
            loop.call_soon_threadsafe(write_started.set)
            assert gate.wait(5)
            events.append("write ended")

        async def attempt():
            state["attempt"] += 1
            state["write"] = asyncio.ensure_future(persistent_store_exec(slow_write))
            await write_started.wait()
            raise RuntimeError("attempt failed")

        async def owner():
            try:
                async with _RenewingLockLease(_RenewedLock(), "test lock", renewal_interval_seconds=0.01):
                    return await _run_with_retry("merge", attempt, attempts=3, timeout_seconds=0, backoff_seconds=0, backoff_max_seconds=0)
            finally:
                events.append("owner left the lease")

        task = asyncio.create_task(owner())
        async with asyncio.timeout(5):
            await write_started.wait()
        await asyncio.sleep(0.05)  # the owner is in the retry drain
        task.cancel()
        await asyncio.sleep(0.05)
        state["held"] = not task.done()
        gate.set()
        async with asyncio.timeout(5):
            await asyncio.wait({task})
        await asyncio.wait({state["write"]})
        return task.cancelled()

    assert asyncio.run(scenario()) is True
    assert state["held"] is True
    assert state["attempt"] == 1
    assert events == ["write ended", "owner left the lease"]


def test_s3b_a_retry_without_an_active_lease_is_not_held():
    """Without an active lease there is nothing to drain: the retry goes ahead at once."""
    state = {"attempt": 0}

    async def attempt():
        state["attempt"] += 1
        if state["attempt"] == 1:
            raise RuntimeError("attempt one failed")
        return "done"

    async def scenario():
        return await _run_with_retry("extract", attempt, attempts=2, timeout_seconds=0, backoff_seconds=0, backoff_max_seconds=0)

    assert asyncio.run(scenario()) == "done"


@pytest.mark.parametrize(
    "path, line, count",
    [
        ("api/apps/restful_apis/agent_api.py", "results = await gather_settled(*(thread_pool_exec(FileService.upload_info, tenant_id, file_obj) for file_obj in file_objs))", 1),
        ("agent/canvas.py", "                await gather_settled(*tasks)", 1),
        ("rag/llm/chat_model.py", "results = await gather_settled(*[_exec_tool(tc) for tc in ", 4),
        ("rag/graphrag/utils.py", "    await gather_settled(*(asyncio.create_task(_one(o)) for o in range(0, total, _INSERT_BULK_SIZE)))", 1),
        ("rag/svr/task_executor_refactor/chunk_post_processor.py", "        await gather_settled(\n            run_document_structure_compile(handler, embedding_model),\n            _maybe_run_raptor(),\n            cancel_on_error=False,\n        )", 1),
        ("rag/graphrag/general/index.py", "        await drain_tracked_store_operations()\n        if wait > 0:", 1),
    ],
)
def test_s1_the_resource_holding_sites_use_gather_settled(path, line, count):
    """Wiring pin for the sites whose parents release what the children use (RC-259 rows R1-R8). The helper's
    behaviour is pinned in ``test/unit_test/common/test_rc259_gather_settled.py``."""
    source = (REPO / path).read_text(encoding="utf-8")
    assert source.count(line) == count


def test_s1b_no_tool_batch_is_left_on_a_default_gather():
    source = (REPO / "rag/llm/chat_model.py").read_text(encoding="utf-8")
    assert "asyncio.gather(*[_exec_tool(" not in source
    assert graphrag_index.drain_tracked_store_operations is graphrag_utils.drain_tracked_store_operations
