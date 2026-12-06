"""RC-259 soft sites in the wiki compilers.

``wiki_refine_from_plan``: each page writer persists its draft (an encode and a store insert in workers). On a
default gather a cancel of the refine (a pipeline component's ``wait_for`` timeout) let it return at the first
settled writer while other drafts were still being written.

``_persist_changed_canonical_entities`` (``wiki_compile_incremental``): when one canonical update failed, the
default gather raised at once and the other updates (running and queued) went on detached while the task was marked
failed. They still complete (``cancel_on_error=False``), but the caller now resumes only after all ended.

Children block in REAL ``thread_pool_exec`` workers (bound at import, before this directory's conftest swaps the
module attribute for a synchronous fake): a cancelled real ``thread_pool_exec`` settles only when its worker ends.
"""

import asyncio
import inspect
import threading

import pytest

from common.misc_utils import thread_pool_exec as real_thread_pool_exec


@pytest.fixture
def wiki(monkeypatch):
    from rag.advanced_rag.knowlege_compile import wiki as module

    async def plan(_tenant_id, _kb_id):
        return {"pages": [{"slug": "a", "title": "A"}, {"slug": "b", "title": "B"}]}, "hash"

    async def nothing(*_args, **_kwargs):
        return {}

    async def empty_context(*_args, **_kwargs):
        return ""

    async def no_doc_ids(*_args, **_kwargs):
        return []

    async def no_persist(*_args, **_kwargs):
        return None

    monkeypatch.setattr(module, "_ensure_llm_bundle", lambda model, *_args, **_kwargs: model)
    monkeypatch.setattr(module, "_wiki_load_plan_resume", plan)
    monkeypatch.setattr(module, "_wiki_load_refine_resume", nothing)
    monkeypatch.setattr(module, "_wiki_assemble_evidence", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(module, "_wiki_collect_evidence_chunk_ids", lambda _evidence: [])
    monkeypatch.setattr(module, "_wiki_build_source_context", empty_context)
    monkeypatch.setattr(module, "_wiki_transform_links", lambda md, *_args, **_kwargs: (md, []))
    monkeypatch.setattr(module, "_wiki_collect_doc_ids", no_doc_ids)
    monkeypatch.setattr(module, "_wiki_extract_summary", lambda _md: "")
    monkeypatch.setattr(module, "_wiki_persist_draft", no_persist)
    return module


def _install_writer(monkeypatch, module, writer):
    async def write(plan_item, *_args, **_kwargs):
        return await writer(plan_item["slug"])

    monkeypatch.setattr(module, "_wiki_write_page_simple", write)


def _refine(module):
    return module.wiki_refine_from_plan(object(), object(), "t-1", "kb-1", max_workers=4)


def test_refine_a_failing_writer_raises_only_after_the_other_writer_ended(monkeypatch, wiki):
    """Error cell: writer "a" raises while writer "b" is inside its worker."""
    events = []
    gate = threading.Event()

    async def scenario():
        loop = asyncio.get_running_loop()
        in_worker = asyncio.Event()

        def work():
            loop.call_soon_threadsafe(in_worker.set)
            assert gate.wait(5)
            events.append("writer b ended")
            return "# B"

        async def writer(slug):
            if slug == "a":
                await in_worker.wait()
                raise RuntimeError("writer a failed")
            return await real_thread_pool_exec(work)

        _install_writer(monkeypatch, wiki, writer)
        threading.Timer(0.3, gate.set).start()
        try:
            await _refine(wiki)
        except RuntimeError as error:
            events.append(f"refine raised: {error}")

    asyncio.run(scenario())
    assert events == ["writer b ended", "refine raised: writer a failed"]


def test_refine_a_component_timeout_returns_only_after_every_writer_ended(monkeypatch, wiki):
    """Cancel cell through the real source's shape: ``ProcessBase.invoke`` wraps the component in
    ``asyncio.wait_for``. Writer "a" settles at once on the cancel, writer "b" is inside its worker."""
    events = []
    gate = threading.Event()
    state = {}

    async def scenario():
        loop = asyncio.get_running_loop()
        in_worker = asyncio.Event()

        def work():
            loop.call_soon_threadsafe(in_worker.set)
            assert gate.wait(5)
            events.append("writer b ended")
            return "# B"

        async def writer(slug):
            if slug == "a":
                await asyncio.Event().wait()
            return await real_thread_pool_exec(work)

        _install_writer(monkeypatch, wiki, writer)
        task = asyncio.create_task(asyncio.wait_for(_refine(wiki), timeout=0.2))
        async with asyncio.timeout(5):
            await in_worker.wait()
        await asyncio.sleep(0.5)  # past the timeout: on a default gather the refine has returned here
        state["held"] = not task.done()
        gate.set()
        try:
            async with asyncio.timeout(5):
                await task
        except TimeoutError:
            events.append("refine timed out")

    asyncio.run(scenario())
    assert state["held"] is True
    assert events == ["writer b ended", "refine timed out"]


@pytest.fixture
def wiki_incremental(monkeypatch):
    from rag.advanced_rag.knowlege_compile import wiki_incremental as module

    monkeypatch.setattr(module, "CANONICAL_PERSIST_CONCURRENT", 2)
    return module


def _item(name):
    return name, {"type": "concept", "aliases": [], "source_doc_ids": ["d"], "claim_count": 1, "source_chunk_ids": ["c"]}


def test_canonical_updates_a_failure_waits_for_the_running_and_the_queued_updates(monkeypatch, wiki_incremental):
    """Error cell: update "a" fails while "b" is inside its worker and "c" and "d" wait for a semaphore slot (two
    slots). The failure is raised only after "b" ended and "c" and "d" ran (queued updates still complete, as before
    RC-259). "c" takes the slot "a" frees; "d" is still queued when "a" fails."""
    events = []
    gate = threading.Event()

    async def scenario():
        loop = asyncio.get_running_loop()
        in_worker = asyncio.Event()

        def update_b():
            loop.call_soon_threadsafe(in_worker.set)
            assert gate.wait(5)
            events.append("update b ended")

        async def update(_tenant_id, _kb_id, name, *_args, **_kwargs):
            if name == "a":
                await in_worker.wait()
                raise RuntimeError("update a failed")
            if name == "b":
                await real_thread_pool_exec(update_b)
                return
            await asyncio.sleep(0)  # a real update awaits its worker: a cancel of the queued update lands here
            events.append(f"update {name} ran")

        monkeypatch.setattr(wiki_incremental, "_update_canonical_entity", update)
        threading.Timer(0.3, gate.set).start()
        try:
            await wiki_incremental._persist_changed_canonical_entities("t-1", "kb-1", [_item("a"), _item("b"), _item("c"), _item("d")])
        except RuntimeError as error:
            events.append(f"raised: {error}")

    asyncio.run(scenario())
    assert events[-1] == "raised: update a failed"
    assert sorted(events[:-1]) == ["update b ended", "update c ran", "update d ran"]


def test_canonical_updates_a_caller_cancel_returns_only_after_the_running_update_ended(monkeypatch, wiki_incremental):
    """Cancel cell (the only prod source is executor shutdown, which cancels the parent): "a" is inside its worker,
    "b" settles at once on the cancel, "c" is queued. The caller sees CancelledError only after "a"'s worker ended,
    and the queued update never runs."""
    events = []
    gate = threading.Event()
    state = {}

    async def scenario():
        loop = asyncio.get_running_loop()
        in_worker = asyncio.Event()

        def update_a():
            loop.call_soon_threadsafe(in_worker.set)
            assert gate.wait(5)
            events.append("update a ended")

        async def update(_tenant_id, _kb_id, name, *_args, **_kwargs):
            if name == "a":
                await real_thread_pool_exec(update_a)
                return
            if name == "b":
                await asyncio.Event().wait()
            events.append(f"update {name} ran")

        monkeypatch.setattr(wiki_incremental, "_update_canonical_entity", update)
        task = asyncio.create_task(wiki_incremental._persist_changed_canonical_entities("t-1", "kb-1", [_item("a"), _item("b"), _item("c")]))
        async with asyncio.timeout(5):
            await in_worker.wait()
        task.cancel()
        await asyncio.sleep(0.3)
        state["held"] = not task.done()
        gate.set()
        try:
            async with asyncio.timeout(5):
                await task
        except asyncio.CancelledError:
            events.append("cancelled")

    asyncio.run(scenario())
    assert state["held"] is True
    assert events == ["update a ended", "cancelled"]


def test_wiki_compile_incremental_persists_changed_rows_through_the_settling_helper(wiki_incremental):
    """Wiring: the parent hands its changed canonical rows to the helper; no default gather of updates is left."""
    source = inspect.getsource(wiki_incremental.wiki_compile_incremental)
    assert "await _persist_changed_canonical_entities(tenant_id, kb_id, changed_items)" in source
    assert "_update_changed" not in source
