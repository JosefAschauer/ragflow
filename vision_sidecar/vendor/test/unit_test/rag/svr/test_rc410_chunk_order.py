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
"""RC-410, invariant 298 (docs/develop/audits/prodbug_round4_20261025/rc410_design_plan_20261204.md).

- Upload (D1, D2): both executor paths return the chunk list in creation order, whatever order the uploads finish in.
- Page order (D1b): a page vision point's text and source ids come from one list in chunk-start flow order
  (``vision_page_order``); a page without a full set of ordinals keeps creation order whole.
- ``vision_page_text`` never reorders; the edit-time resync replays the stored id order.
"""

import ast  # noqa: I001  (the stub import below must precede task_executor)
import asyncio
import inspect
import textwrap
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

# Imported first, as in test_rc357_quantization_defaulted.py: it installs the import stubs task_executor needs when this
# file runs alone (the umap/tensorflow chain).
from . import test_backfill_vision_frames_inv208  # noqa: F401
from rag.svr import task_executor
from rag.svr.task_executor_refactor import chunk_service as chunk_service_module
from rag.svr.task_executor_refactor.chunk_service import ChunkService
from rag.utils.vision_rag import VISION_SCOPE_FIELD, VISION_SCOPE_PAGE, VISION_SOURCE_CHUNK_IDS_FIELD, vision_page_order, vision_page_text

# ---------------------------------------------------------------------------
# Upload order (D1 refactored path, D2 legacy twin)
# ---------------------------------------------------------------------------

PATHS = ["refactored", "legacy"]


class _Uploads:
    """Gated storage calls: every image chunk waits on its own gate, so the test picks the completion order."""

    def __init__(self, module, failing=(), cancelling=()):
        self.module = module
        self.gates = {}
        self.finished = []
        self.failing = set(failing)
        self.cancelling = set(cancelling)

    def gate(self, key):
        return self.gates.setdefault(key, asyncio.Event())

    async def thread_pool_exec(self, fn, *args, **kwargs):
        if fn is self.module.img_id_exists:
            key = args[0]
            await self.gate(key).wait()
            if key in self.cancelling:
                raise asyncio.CancelledError()
            self.finished.append(key)
            return key not in self.failing
        return fn(*args, **kwargs)

    async def image2id(self, d, _put, objname, _kb_id):
        key = d.get("k")
        if key is None:  # the display-image holder
            d["img_id"] = f"{objname}-img"
            return
        await self.gate(key).wait()
        self.finished.append(key)
        d.pop("image", None)
        d["img_id"] = f"{objname}-img"

    async def release(self, keys):
        for key in keys:
            self.gate(key).set()
            for _ in range(20):
                await asyncio.sleep(0)

    def release_all(self):
        for gate in self.gates.values():
            gate.set()


def _install(monkeypatch, module, uploads):
    monkeypatch.setattr(module, "thread_pool_exec", uploads.thread_pool_exec)
    monkeypatch.setattr(module, "image2id", uploads.image2id)
    monkeypatch.setattr(module.settings, "STORAGE_IMPL", SimpleNamespace(obj_exist=lambda *_a, **_k: True, put=lambda *_a, **_k: None), raising=False)


def _start(path, monkeypatch, cks, uploads):
    """Start the upload stage of one path as a task; returns the task. The legacy path runs all of `build_chunks`
    around it with a stub chunker."""
    if path == "refactored":
        _install(monkeypatch, chunk_service_module, uploads)
        ctx = SimpleNamespace(doc_id="doc-1", kb_id="kb-1", pagerank=0, tenant_id="t-1", from_page=0, name="Book.pdf", location="Book.pdf")
        service = ChunkService(ctx=ctx)
        return asyncio.ensure_future(service._prepare_docs_and_upload(cks))

    _install(monkeypatch, task_executor, uploads)
    monkeypatch.setitem(task_executor.FACTORY, "naive", SimpleNamespace(chunk=lambda *_a, **_k: cks))
    monkeypatch.setattr(task_executor, "get_recording_context", lambda: MagicMock())
    monkeypatch.setattr(task_executor.File2DocumentService, "get_storage_address", lambda doc_id: ("bucket", "name"))

    async def _binary(*_a, **_k):
        return b"%PDF"

    monkeypatch.setattr(task_executor, "get_storage_binary", _binary)
    monkeypatch.setattr(task_executor, "merge_table_parser_config_from_kb", lambda task: {})
    monkeypatch.setattr(task_executor, "merge_ocr_parser_config_from_kb", lambda task, parser_config=None: parser_config or {})
    monkeypatch.setattr(task_executor, "chunk_limiter", asyncio.Semaphore(1))
    task = {
        "id": "task-1", "doc_id": "doc-1", "kb_id": "kb-1", "tenant_id": "t-1", "size": 1, "parser_id": "naive",
        "location": "Book.pdf", "name": "Book.pdf", "from_page": 0, "to_page": 10, "language": "English",
        "pagerank": 0, "parser_config": {}, "kb_parser_config": {}, "llm_id": "",
    }

    async def _run():
        docs, _binary_out = await task_executor.build_chunks(task, lambda *_a, **_k: None)
        return docs

    return asyncio.ensure_future(_run())


def _image_chunks(keys):
    return [{"content_with_weight": f"chunk {k}", "img_id": k} for k in keys]


async def _settle():
    for _ in range(20):
        await asyncio.sleep(0)


@pytest.mark.asyncio
@pytest.mark.parametrize("path", PATHS)
async def test_pin1_image_chunks_finishing_in_reverse_keep_the_input_order(monkeypatch, path):
    module = chunk_service_module if path == "refactored" else task_executor
    uploads = _Uploads(module)
    keys = ["a", "b", "c", "d"]
    running = _start(path, monkeypatch, _image_chunks(keys), uploads)
    await _settle()
    await uploads.release(list(reversed(keys)))
    docs = await running
    assert uploads.finished == list(reversed(keys)), "control: the uploads finished in reverse"
    assert None not in docs
    assert [d["img_id"] for d in docs] == keys


@pytest.mark.asyncio
@pytest.mark.parametrize("path", PATHS)
async def test_pin2_a_mixed_list_with_staggered_finishes_keeps_the_input_order(monkeypatch, path):
    module = chunk_service_module if path == "refactored" else task_executor
    uploads = _Uploads(module)
    cks = [
        {"content_with_weight": "stored image", "img_id": "s1"},
        {"content_with_weight": "plain text one"},
        {"content_with_weight": "new image", "image": object(), "k": "n1"},
        {"content_with_weight": "display image", "display_image": object()},
        {"content_with_weight": "second stored image", "img_id": "s2"},
        {"content_with_weight": "plain text two"},
    ]
    expected = [c["content_with_weight"] for c in cks]
    running = _start(path, monkeypatch, cks, uploads)
    await _settle()
    await uploads.release(["s2", "n1", "s1"])
    docs = await running
    assert uploads.finished == ["s2", "n1", "s1"]
    assert [d["content_with_weight"] for d in docs] == expected
    assert None not in docs


@pytest.mark.asyncio
@pytest.mark.parametrize("path", PATHS)
async def test_pin3_one_failing_upload_raises_and_returns_no_list(monkeypatch, path):
    module = chunk_service_module if path == "refactored" else task_executor
    uploads = _Uploads(module, failing={"b"})
    running = _start(path, monkeypatch, _image_chunks(["a", "b", "c"]), uploads)
    await _settle()
    await uploads.release(["b"])
    with pytest.raises(RuntimeError, match="Stale img_id=b"):
        await running
    uploads.release_all()
    await _settle()


@pytest.mark.asyncio
@pytest.mark.parametrize("path", PATHS)
async def test_pin21_a_parent_cancellation_propagates(monkeypatch, path):
    module = chunk_service_module if path == "refactored" else task_executor
    uploads = _Uploads(module)
    running = _start(path, monkeypatch, _image_chunks(["a", "b"]), uploads)
    await _settle()
    await uploads.release(["b"])
    assert uploads.finished == ["b"] and not running.done(), "control: the cancel lands inside the upload stage"
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    uploads.release_all()
    await _settle()


@pytest.mark.asyncio
@pytest.mark.parametrize("path", PATHS)
async def test_pin22_a_child_cancelled_error_passes_except_exception(monkeypatch, path):
    module = chunk_service_module if path == "refactored" else task_executor
    uploads = _Uploads(module, cancelling={"a"})
    running = _start(path, monkeypatch, _image_chunks(["a", "b"]), uploads)
    await _settle()
    await uploads.release(["a"])
    with pytest.raises(asyncio.CancelledError):
        await running
    uploads.release_all()
    await _settle()


class _Clock:
    """A ``datetime`` stand-in whose every ``now()`` is one tick later, so stamps are ordered by call order."""

    def __init__(self):
        self.tick = 0

    def now(self):
        self.tick += 1
        tick = self.tick
        return SimpleNamespace(timestamp=lambda: float(tick))


@pytest.mark.asyncio
@pytest.mark.parametrize("path", PATHS)
async def test_pin27_creation_stamps_follow_the_index_and_precede_the_upload_await(monkeypatch, path):
    """RC-410 U6 (invariant 299, F3 control): the page-point rebuild restores creation order from
    ``create_timestamp_flt``. That holds only if each chunk is stamped before its storage await: the tasks start FIFO
    in index order, so the stamps then follow the index whatever order the uploads finish in. A patched clock, not
    the real one: real stamps of one call can tie."""
    module = chunk_service_module if path == "refactored" else task_executor
    clock = _Clock()
    monkeypatch.setattr(module, "datetime", clock)
    uploads = _Uploads(module)
    keys = ["a", "b", "c", "d"]
    running = _start(path, monkeypatch, _image_chunks(keys), uploads)
    await _settle()
    gate_tick = clock.tick  # every upload is parked at its first await; none has finished
    await uploads.release(list(reversed(keys)))
    docs = await running
    assert uploads.finished == list(reversed(keys)), "control: the uploads finished in reverse"
    stamps = [d["create_timestamp_flt"] for d in docs]
    assert [d["img_id"] for d in docs] == keys
    assert stamps == sorted(stamps) and len(set(stamps)) == len(stamps), "stamps increase with the creation index"
    assert max(stamps) <= gate_tick, "every stamp is taken before the task's storage await"


# ---------------------------------------------------------------------------
# vision_page_order: the ordinal key, one pin per input cell
# ---------------------------------------------------------------------------


def _c(cid, order=..., sub=...):
    chunk = {"id": cid, "content_with_weight": f"text {cid}"}
    if order is not ...:
        chunk["chunk_order_int"] = order
    if sub is not ...:
        chunk["chunk_sub_ord_int"] = sub
    return chunk


def _ids(chunks):
    return [c["id"] for c in chunks]


def test_pin5_string_ordinals_sort_numerically():
    assert _ids(vision_page_order([_c("ten", "10"), _c("nine", "9")])) == ["nine", "ten"]


def test_pin6_sub_ordinal_breaks_a_tie_and_equal_keys_keep_creation_order():
    assert _ids(vision_page_order([_c("b", 5, 2), _c("a", 5, 1)])) == ["a", "b"]
    assert _ids(vision_page_order([_c("first", 5, 1), _c("second", 5, 1), _c("third", 5, 1)])) == ["first", "second", "third"]


def test_pin7_a_mixed_page_keeps_the_whole_input_order():
    chunks = [_c("t30", 30), _c("none"), _c("t10", 10)]
    assert _ids(vision_page_order(chunks)) == ["t30", "none", "t10"]


def test_pin8_a_page_without_ordinals_keeps_the_input_order():
    assert _ids(vision_page_order([_c("z"), _c("a"), _c("m")])) == ["z", "a", "m"]


def test_pin13_a_primary_ordinal_zero_counts_as_present():
    assert _ids(vision_page_order([_c("five", 5), _c("zero", 0)])) == ["zero", "five"]
    assert _ids(vision_page_order([_c("five", 5), _c("zero_str", "0")])) == ["zero_str", "five"]


def test_pin14_a_list_wrapped_ordinal_is_read_as_its_value():
    assert _ids(vision_page_order([_c("b", [20]), _c("a", ["10"])])) == ["a", "b"]


@pytest.mark.parametrize("bad", ["", "x", "1.5", None, [], float("inf"), float("nan")])
def test_pin15_an_unparseable_or_empty_ordinal_makes_the_page_fall_back(bad):
    assert _ids(vision_page_order([_c("t30", 30), _c("bad", bad), _c("t10", 10)])) == ["t30", "bad", "t10"]


def test_pin16_string_sub_ordinals_sort_numerically():
    assert _ids(vision_page_order([_c("ten", 5, "10"), _c("nine", 5, "9")])) == ["nine", "ten"]


def test_pin17_a_missing_sub_ordinal_ties_with_zero_and_creation_order_decides():
    assert _ids(vision_page_order([_c("explicit", 5, 0), _c("missing", 5)])) == ["explicit", "missing"]
    assert _ids(vision_page_order([_c("missing", 5), _c("explicit", 5, 0)])) == ["missing", "explicit"]
    assert _ids(vision_page_order([_c("one", 5, 1), _c("missing", 5)])) == ["missing", "one"], "missing is 0, not larger"


def test_pin17b_a_list_wrapped_sub_ordinal_is_read_and_an_unparseable_one_falls_back():
    assert _ids(vision_page_order([_c("b", 5, [2]), _c("a", 5, ["1"])])) == ["a", "b"]
    assert _ids(vision_page_order([_c("t30", 30), _c("bad", 5, "x"), _c("t10", 10)])) == ["t30", "bad", "t10"]
    assert _ids(vision_page_order([_c("t30", 30), _c("empty", 5, ""), _c("t10", 10)])) == ["t30", "empty", "t10"]
    assert _ids(vision_page_order([_c("t30", 30), _c("inf", 5, float("inf")), _c("t10", 10)])) == ["t30", "inf", "t10"]


def test_pin18_a_child_split_next_to_a_table_with_an_ordinal_falls_back():
    table = _c("table", 40, 0)
    children = [_c("child-1"), _c("child-2")]  # children_delimiter leaves both ordinals unset
    # child first, so "keyless chunks to the end" and "keyless chunks to the front" both differ from the fallback
    assert _ids(vision_page_order([children[0], table, children[1]])) == ["child-1", "table", "child-2"]


def test_pin19_a_picture_batch_with_a_sub_ordinal_above_zero_sorts_after_its_siblings():
    picture = _c("picture", 30, 2)
    assert _ids(vision_page_order([picture, _c("para-a", 30, 0), _c("para-b", 30, 1)])) == ["para-a", "para-b", "picture"]


def test_pin20_merged_prose_sorts_by_its_start_ordinal():
    import json

    prose = _c("prose", 10, 0)  # holds flow 10 and 30; chunk_order_int is the minimum tag-matched flow_ord
    prose["source_blocks_json"] = json.dumps([{"flow_ord": 10, "matched_by_tag": True}, {"flow_ord": 30, "matched_by_tag": True}])
    table = _c("table", 20, 0)
    table["source_blocks_json"] = json.dumps([{"flow_ord": 20, "matched_by_tag": True}])
    assert _ids(vision_page_order([table, prose])) == ["prose", "table"]


def test_vision_page_order_returns_a_new_list_and_leaves_the_input_alone():
    chunks = [_c("b", 2), _c("a", 1)]
    ordered = vision_page_order(chunks)
    assert ordered is not chunks and _ids(chunks) == ["b", "a"]
    fallback = [_c("x"), _c("y")]
    assert vision_page_order(fallback) is not fallback


# ---------------------------------------------------------------------------
# _build_vision_units: text and ids from one list (pins 4, 9, 10)
# ---------------------------------------------------------------------------


async def _units(monkeypatch, chunks, pages):
    async def _direct(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    async def _no_structural(*_a, **_k):
        return [], set()

    async def _no_regions(*_a, **_k):
        return []

    monkeypatch.setattr(task_executor, "thread_pool_exec", _direct)
    monkeypatch.setattr(task_executor, "_render_vision_units", lambda _binary, _task: ([(p, None, "pdf", f"fallback {p}") for p in pages], {}))
    monkeypatch.setattr(task_executor, "_frame_pages", lambda *_a, **_k: set())
    monkeypatch.setattr(task_executor, "_vision_page_dpi", lambda _task: 72)
    monkeypatch.setattr(task_executor, "_load_structural_region_vision_units", _no_structural)
    monkeypatch.setattr(task_executor, "_load_region_vision_units", _no_regions)
    monkeypatch.setattr(task_executor, "_native_prose_context_pages", lambda *_a: set())
    monkeypatch.setattr(task_executor, "vision_adaptive_scope", lambda _config: False)
    monkeypatch.setattr(task_executor, "_effective_vision_parser_config", lambda _task: {})
    monkeypatch.setattr(task_executor, "stamp_navigation_units", lambda _units, _chunks: 0)
    units, _scale = await task_executor._build_vision_units({"doc_id": "doc-1", "type": "doc"}, b"", chunks)
    return {u["page_num_int"][0]: u for u in units if u[VISION_SCOPE_FIELD] == VISION_SCOPE_PAGE}


def _pc(cid, pages, order=..., sub=...):
    chunk = _c(cid, order, sub)
    chunk["page_num_int"] = list(pages)
    return chunk


@pytest.mark.asyncio
async def test_pin4_a_table_emitted_first_lands_at_its_flow_position(monkeypatch):
    chunks = [_pc("table", [1], 30, 0), _pc("p10", [1], 10, 0), _pc("p20", [1], 20, 0)]
    page = (await _units(monkeypatch, chunks, [1]))[1]
    assert page[VISION_SOURCE_CHUNK_IDS_FIELD] == ["p10", "p20", "table"]
    assert page["content_with_weight"] == "text p10\ntext p20\ntext table"
    assert _ids(chunks) == ["table", "p10", "p20"], "the caller's chunk list keeps creation order"


@pytest.mark.asyncio
async def test_pin9_a_multi_page_chunk_is_sorted_on_both_of_its_pages(monkeypatch):
    chunks = [_pc("table", [2], 40, 0), _pc("span", [1, 2], 20, 0), _pc("p10", [1], 10, 0), _pc("p50", [2], 50, 0)]
    pages = await _units(monkeypatch, chunks, [1, 2])
    assert pages[1][VISION_SOURCE_CHUNK_IDS_FIELD] == ["p10", "span"]
    assert pages[2][VISION_SOURCE_CHUNK_IDS_FIELD] == ["span", "table", "p50"]


@pytest.mark.asyncio
async def test_pin10_text_order_equals_id_order_with_dedupe_and_fallback(monkeypatch):
    twin_a = _pc("twin-a", [1], 30, 0)
    twin_b = _pc("twin-b", [1], 10, 0)
    twin_a["content_with_weight"] = "Same  Text"
    twin_b["content_with_weight"] = "same text"
    chunks = [twin_a, _pc("p20", [1], 20, 0), twin_b]
    pages = await _units(monkeypatch, chunks, [1, 2])
    page = pages[1]
    assert page[VISION_SOURCE_CHUNK_IDS_FIELD] == ["twin-b", "p20", "twin-a"], "both ids are kept"
    assert page["content_with_weight"] == "same text\ntext p20", "one text part per normalised text, in id order"
    assert pages[2]["content_with_weight"] == "fallback 2" and pages[2][VISION_SOURCE_CHUNK_IDS_FIELD] == []


@pytest.mark.asyncio
async def test_pin7_e2e_a_mixed_page_keeps_creation_order_in_text_and_ids(monkeypatch):
    chunks = [_pc("table", [1], 30, 0), _pc("child", [1]), _pc("p10", [1], 10, 0)]
    page = (await _units(monkeypatch, chunks, [1]))[1]
    assert page[VISION_SOURCE_CHUNK_IDS_FIELD] == ["table", "child", "p10"]
    assert page["content_with_weight"] == "text table\ntext child\ntext p10"


# ---------------------------------------------------------------------------
# vision_page_text never reorders; the resync replays the stored id order (pin 11)
# ---------------------------------------------------------------------------


def test_pin11_vision_page_text_keeps_its_input_order():
    assert vision_page_text([_c("b", 20), _c("a", 10)]) == "text b\ntext a"


def test_pin11_the_resync_rebuilds_page_text_in_the_stored_id_order_and_writes_no_ids(monkeypatch):
    from api.db.services import document_service
    from rag.utils import vision_sparse

    updates = []
    stored_ids = ["late", "early"]  # stored order differs from the ordinal order
    points = {"page-1": {"id": "page-1", VISION_SCOPE_FIELD: "page", VISION_SOURCE_CHUNK_IDS_FIELD: stored_ids}}
    text_chunks = {
        "late": {"id": "late", "content_with_weight": "Late text.", "chunk_order_int": "20"},
        "early": {"id": "early", "content_with_weight": "Early text.", "chunk_order_int": "10"},
    }

    class _DocStoreConn:
        def index_exist(self, index_name, _dataset_id=None):
            return index_name == "ragflow_tenant-1_kb-1_vision"

        def search(self, fields, _highlight, condition, _match, _order, offset, _limit, index_name, kb_ids):
            return list(points.values()) if offset == 0 else []

        def get_fields(self, res, fields):
            return {p["id"]: {k: p[k] for k in fields if k in p} for p in res}

        def get(self, chunk_id, index_name, kb_ids):
            return text_chunks.get(chunk_id)

        def update(self, condition, values, index_name, dataset_id):
            updates.append((condition["id"], values))
            return True

    monkeypatch.setattr(document_service.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(document_service.settings, "docStoreConn", _DocStoreConn(), raising=False)
    monkeypatch.setattr(vision_sparse, "get_vision_sparse_model", lambda mode, _model_id=None: None)
    # Lab: the vendored resync reads the dataset with get_by_id (generations arrive with P-RC267).
    kb = SimpleNamespace(parser_config={"vision_sparse_mode": "off"})
    monkeypatch.setattr(document_service.KnowledgebaseService, "get_by_id", classmethod(lambda cls, _kb: (True, kb)))
    doc = SimpleNamespace(kb_id="kb-1", name="Book.pdf", parser_config={"vision_sparse_mode": "off"})

    assert document_service.DocumentService.sync_vision_points_to_chunk("tenant-1", doc, "late") is True
    (point_id, values), = updates
    assert point_id == "page-1"
    assert values["content_with_weight"] == "Late text.\nEarly text."
    assert VISION_SOURCE_CHUNK_IDS_FIELD not in values


# ---------------------------------------------------------------------------
# Wiring (pin 12)
# ---------------------------------------------------------------------------


def _calls(tree, name):
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == name]


def test_pin12_build_vision_units_orders_each_page_once_and_derives_text_and_ids_from_it():
    tree = ast.parse(textwrap.dedent(inspect.getsource(task_executor._build_vision_units)))
    order_calls = _calls(tree, "vision_page_order")
    assert len(order_calls) == 1
    assign = next(
        n for n in ast.walk(tree)
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "page_chunks" for t in n.targets)
        and isinstance(n.value, ast.DictComp)
    )
    assert assign.value.value is order_calls[0], "page_chunks is rebound to the ordered lists (the call is the value)"
    loop = next(n for n in ast.walk(tree) if isinstance(n, ast.For) and isinstance(n.iter, ast.Name) and n.iter.id == "rendered_units")
    assert assign.lineno < loop.lineno, "the order is applied before the page loop"
    (text_call,) = _calls(loop, "vision_page_text")
    assert isinstance(text_call.args[0], ast.Name) and text_call.args[0].id == "page_related_chunks"
    ids = [
        v for n in ast.walk(loop) if isinstance(n, ast.Dict)
        for k, v in zip(n.keys, n.values) if isinstance(k, ast.Name) and k.id == "VISION_SOURCE_CHUNK_IDS_FIELD"
    ]
    assert len(ids) == 1 and isinstance(ids[0], ast.ListComp)
    assert ids[0].generators[0].iter.id == "page_related_chunks"
    feed = [n for n in ast.walk(loop) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name) and n.func.value.id == "page_chunks" and n.func.attr == "get"]
    assert len(feed) == 1, "page_related_chunks is read from the ordered page_chunks"


def test_pin12_vision_page_text_does_not_sort():
    source = inspect.getsource(vision_page_text)
    assert "sorted(" not in source and ".sort(" not in source and "vision_page_order" not in source.split('"""')[-1]
