"""A cancel raised by a wiki progress callback stops the wiki stage.

On the live path every wiki ``callback`` / ``progress`` is ``set_progress`` (through ``ctx.progress_cb``), which
raises ``TaskCanceledException`` once the task is cancelled; ``dataset_wiki_generator`` has no cancel check of its
own. The wiki stages wrapped each callback in ``except Exception: pass``, so a cancel was swallowed and the stage
(and its LLM calls) ran to the end. Any other callback failure is still logged and ignored.

Cells: helper (no callback / cancel / other error); REFINE stage-boundary report; REFINE per-page report from
inside a writer's ``finally`` under ``gather_settled`` (the sibling settles first, the cancel leaves the refine);
REFINE with a failing non-cancel callback; incremental entity matching; and a structural pin for every guarded
callback in ``wiki.py`` / ``wiki_incremental.py`` (MAP and REFINE A/B wrappers included).
"""

import ast
import asyncio
import logging
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[5]
KC = ROOT / "rag" / "advanced_rag" / "knowlege_compile"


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


def _refine(module, callback):
    return module.wiki_refine_from_plan(object(), object(), "t-1", "kb-1", max_workers=4, callback=callback)


def test_helper_no_callback_cancel_and_other_error(wiki, caplog):
    wiki._wiki_progress(None, 0.5, "nothing to report")

    def cancelled(_prog, _msg):
        raise wiki.TaskCanceledException("cancelled")

    with pytest.raises(wiki.TaskCanceledException):
        wiki._wiki_progress(cancelled, 0.5, "x")

    def broken(_prog, _msg):
        raise RuntimeError("progress store down")

    with caplog.at_level(logging.ERROR):
        wiki._wiki_progress(broken, 0.5, "still going")
    assert "wiki progress callback failed: still going" in caplog.text


def test_refine_cancel_at_the_stage_boundary_stops_before_any_writer(monkeypatch, wiki):
    written = []

    async def writer(slug):
        written.append(slug)
        return f"# {slug}"

    _install_writer(monkeypatch, wiki, writer)

    def callback(_prog, msg):
        if "loading plan" in msg:
            raise wiki.TaskCanceledException("cancelled")

    with pytest.raises(wiki.TaskCanceledException):
        asyncio.run(_refine(wiki, callback))
    assert written == []


def test_refine_cancel_at_a_page_report_settles_the_sibling_then_raises_the_cancel(monkeypatch, wiki):
    """The per-page report runs in writer a's ``finally``; writer b is still running. The cancel fails writer a,
    ``gather_settled`` cancels and awaits writer b, and the refine raises the TaskCanceledException itself."""
    events = []

    async def writer(slug):
        if slug == "a":
            return "# A"
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            events.append("writer b settled")
            raise
        return "# B"

    _install_writer(monkeypatch, wiki, writer)

    def callback(_prog, msg):
        if "pages completed" in msg:
            raise wiki.TaskCanceledException("cancelled")

    async def scenario():
        try:
            async with asyncio.timeout(3):
                await _refine(wiki, callback)
        except wiki.TaskCanceledException:
            events.append("refine raised the cancel")

    asyncio.run(scenario())
    assert events == ["writer b settled", "refine raised the cancel"]


def test_refine_other_callback_errors_are_ignored(monkeypatch, wiki):
    async def writer(slug):
        return f"# {slug}"

    _install_writer(monkeypatch, wiki, writer)

    def callback(_prog, _msg):
        raise RuntimeError("progress store down")

    pages = asyncio.run(_refine(wiki, callback))
    assert sorted(p["slug"] for p in pages) == ["a", "b"]


def test_incremental_entity_matching_propagates_a_cancel():
    from rag.advanced_rag.knowlege_compile import wiki_incremental as module

    def progress(_msg):
        raise module.TaskCanceledException("cancelled")

    with pytest.raises(module.TaskCanceledException):
        asyncio.run(module._wiki_match_entities([], {}, None, None, "t-1", "kb-1", False, progress=progress))


def test_plan_cancel_at_a_report_stops_the_plan(monkeypatch, wiki):
    async def reduce_hash(*_args):
        return "h"

    async def no_doc_ids(*_args):
        return []

    async def cached_plan(*_args):
        return {"pages": []}, "h"

    monkeypatch.setattr(wiki, "_wiki_load_reduce_input_hash", reduce_hash)
    monkeypatch.setattr(wiki, "_wiki_all_map_doc_ids", no_doc_ids)
    monkeypatch.setattr(wiki, "_wiki_load_plan_resume", cached_plan)

    def callback(_prog, _msg):
        raise wiki.TaskCanceledException("cancelled")

    with pytest.raises(wiki.TaskCanceledException):
        asyncio.run(wiki.wiki_plan_from_reduction(object(), object(), "t-1", "kb-1", callback=callback))


@pytest.mark.parametrize("runner", ["_wiki_mode_a_run", "_wiki_mode_b_run"])
def test_incremental_refine_writes_doc_page_source_in_a_finally(runner):
    """A cancel raised by a page report leaves ``_wiki_run_refine_tasks``; the deferred doc_page_source writes of
    the pages already written must still run (a rerun sees those pages unchanged and would not repair them)."""
    tree = ast.parse((KC / "wiki_incremental.py").read_text())
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == runner)

    def names(nodes):
        return {
            sub.func.id
            for node in nodes
            for sub in ast.walk(node)
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name)
        }

    tries = [n for n in ast.walk(fn) if isinstance(n, ast.Try) and "_wiki_run_refine_tasks" in names(n.body)]
    assert len(tries) == 1
    assert "_wiki_update_doc_page_source" in names(tries[0].finalbody)
    assert "_wiki_update_doc_page_source" not in names(tries[0].body)


PROGRESS_NAMES = {"callback", "progress", "_progress", "_wiki_progress"}


def _calls_progress(nodes):
    for node in nodes:
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id in PROGRESS_NAMES:
                return True
    return False


def _types(handler):
    if handler.type is None:
        return {"<bare>"}
    nodes = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return {n.id for n in nodes if isinstance(n, ast.Name)}


@pytest.mark.parametrize("name", ["wiki.py", "wiki_incremental.py", "_common.py"])
def test_every_guarded_progress_call_reraises_a_cancel_before_a_broad_handler(name):
    tree = ast.parse((KC / name).read_text())
    guarded, offenders = 0, []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try) or not _calls_progress(node.body):
            continue
        guarded += 1
        for handler in node.handlers:
            types = _types(handler)
            if "TaskCanceledException" in types:
                if not any(isinstance(s, ast.Raise) and s.exc is None for s in handler.body):
                    offenders.append(handler.lineno)
                break
            if types & {"Exception", "BaseException", "<bare>"}:
                if not any(isinstance(s, ast.Raise) and s.exc is None for s in handler.body):
                    offenders.append(handler.lineno)
                break
    assert guarded >= {"wiki.py": 4, "wiki_incremental.py": 6, "_common.py": 1}[name]
    assert offenders == []
