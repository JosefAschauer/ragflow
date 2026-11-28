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
"""RC-259 soft sites in ``set_graph``: the node and the edge embedding batches.

Each child encodes in a ``thread_pool_exec`` worker. On a default gather, a cancel of ``set_graph`` (the
``_run_with_retry`` timeout of the merge or resolution phase, or the lease cancelling its owner) let the parent
resume at the first settled child: the next attempt then started its own encodes while the old ones still ran, and
on the last attempt the task released its ``kg_limiter`` permit and embedding bundle under them. ``gather_settled``
returns only after every child ended.

Cells, once for the node batch and once for the edge batch: error (a child raises while a sibling is inside its
worker); a user stop raised by the progress callback while the batch is built (before the gather owns any child);
cancel through the real ``_run_with_retry`` timeout.
"""

import asyncio
import threading

import networkx as nx
import pytest

from common.misc_utils import thread_pool_exec
from rag.graphrag import utils as graphrag_utils
from rag.graphrag.general.index import _run_with_retry
from rag.graphrag.utils import GraphChange, set_graph

pytestmark = pytest.mark.p2


class _Embedding:
    llm_name = "embd"


def _graph():
    graph = nx.Graph()
    for name in ("a", "b"):
        graph.add_node(name, source_id=["doc-1"], description=name)
    graph.add_edge("a", "b", source_id=["doc-1"], description="a-b", weight=1.0)
    graph.add_edge("b", "c", source_id=["doc-1"], description="b-c", weight=1.0)
    graph.nodes["c"].update(source_id=["doc-1"], description="c")
    graph.graph["source_id"] = ["doc-1"]
    return graph


def _change(kind):
    if kind == "node":
        return GraphChange(added_updated_nodes={"a", "b"})
    return GraphChange(added_updated_edges={("a", "b"), ("b", "c")})


def _install_children(monkeypatch, kind, child):
    """Route the batch's children to ``child(key)``; ``key`` is the node name or the edge's first endpoint."""
    monkeypatch.setattr(graphrag_utils, "_batch_embed_cache_misses", lambda _llm, keys: [False] * len(keys))

    async def node_child(_kb_id, _embd, name, _meta, _chunks, _nhop=None):
        await child(name)

    async def edge_child(_kb_id, _embd, from_name, _to_name, _meta, _chunks):
        await child(from_name)

    async def must_not_write(*_args, **_kwargs):
        raise AssertionError("set_graph must not reach the store in these cells")

    monkeypatch.setattr(graphrag_utils, "graph_node_to_chunk", node_child if kind == "node" else _unexpected)
    monkeypatch.setattr(graphrag_utils, "graph_edge_to_chunk", edge_child if kind == "edge" else _unexpected)
    monkeypatch.setattr(graphrag_utils, "persistent_store_exec", must_not_write)


async def _unexpected(*_args, **_kwargs):
    raise AssertionError("the other batch is empty in this cell")


@pytest.mark.parametrize("kind", ["node", "edge"])
def test_a_failing_child_raises_only_after_the_sibling_encode_ended(monkeypatch, kind):
    """Error cell: child "a" raises while child "b" is inside its encode worker."""
    events = []
    gate = threading.Event()

    async def scenario():
        loop = asyncio.get_running_loop()
        in_worker = asyncio.Event()

        def encode():
            loop.call_soon_threadsafe(in_worker.set)
            assert gate.wait(5)
            events.append("encode ended")

        async def child(key):
            if key == "a":
                await in_worker.wait()
                raise RuntimeError("encode failed")
            await thread_pool_exec(encode)

        _install_children(monkeypatch, kind, child)
        threading.Timer(0.3, gate.set).start()
        try:
            await set_graph("t-1", "kb-1", _Embedding(), _graph(), _change(kind), None)
        except RuntimeError as error:
            events.append(f"set_graph raised: {error}")

    asyncio.run(scenario())
    assert events == ["encode ended", "set_graph raised: encode failed"]


@pytest.mark.parametrize("kind", ["node", "edge"])
def test_a_stop_raised_by_the_progress_callback_starts_no_child(monkeypatch, kind):
    """Pre-gather cell: the batch reports progress every 100 items while it builds the batch, and the task
    executor's progress callback raises ``TaskCanceledException`` on a user stop. No child may start after that
    (the task row is already terminal)."""
    from common.exceptions import TaskCanceledException

    started = []

    async def child(key):
        started.append(key)

    _install_children(monkeypatch, kind, child)
    graph = nx.Graph()
    names = [f"n{i}" for i in range(11)]
    for name in names:
        graph.add_node(name, source_id=["doc-1"], description=name)
    for left, right in zip(names, names[1:]):
        graph.add_edge(left, right, source_id=["doc-1"], description=f"{left}-{right}", weight=1.0)
    graph.graph["source_id"] = ["doc-1"]
    if kind == "node":
        change = GraphChange(added_updated_nodes=set(names))
    else:
        change = GraphChange(added_updated_edges=set(zip(names, names[1:])))

    def callback(msg=""):
        if msg.startswith("Get embedding of"):
            raise TaskCanceledException("stopped by the user")

    async def scenario():
        with pytest.raises(TaskCanceledException):
            await set_graph("t-1", "kb-1", _Embedding(), graph, change, callback)
        for _ in range(5):
            await asyncio.sleep(0.01)

    asyncio.run(scenario())
    assert started == []


@pytest.mark.parametrize("kind", ["node", "edge"])
def test_a_timed_out_attempt_ends_its_encodes_before_the_retry_starts(monkeypatch, kind):
    """Cancel cell through the real source: ``_run_with_retry``'s ``wait_for`` timeout cancels attempt one while
    child "b" is inside its encode worker and child "a" settles at once. Attempt two must not start before that
    worker ended."""
    events = []
    gate = threading.Event()
    state = {"attempt": 0}

    async def scenario():
        loop = asyncio.get_running_loop()
        in_worker = asyncio.Event()

        def encode():
            loop.call_soon_threadsafe(in_worker.set)
            assert gate.wait(5)
            events.append("attempt one encode ended")

        async def child(key):
            if state["attempt"] > 1:
                return
            if key == "a":
                await asyncio.Event().wait()  # settles at once on the cancel
            await thread_pool_exec(encode)

        _install_children(monkeypatch, kind, child)

        async def attempt():
            state["attempt"] += 1
            if state["attempt"] > 1:
                events.append("attempt two started")
                return "done"
            await set_graph("t-1", "kb-1", _Embedding(), _graph(), _change(kind), None)

        task = asyncio.create_task(_run_with_retry("merge", attempt, attempts=2, timeout_seconds=0.2, backoff_seconds=0, backoff_max_seconds=0))
        async with asyncio.timeout(5):
            await in_worker.wait()
        await asyncio.sleep(0.5)  # past the timeout: on a default gather attempt two starts here
        state["held"] = "attempt two started" not in events
        gate.set()
        async with asyncio.timeout(5):
            return await task

    assert asyncio.run(scenario()) == "done"
    assert state["held"] is True
    assert events == ["attempt one encode ended", "attempt two started"]
