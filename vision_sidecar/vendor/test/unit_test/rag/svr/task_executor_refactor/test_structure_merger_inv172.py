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

"""Invariant 172 (B): every document-store call in the structure merger fails loudly.

A failed store call must raise (exception, a non-empty ``insert`` error list, ``False`` from
``update``/``refresh``). Then no build watermark is saved, no deletion marker is consumed, and the
task ends with ``progress(-1, ...)``. A missing watermark row is still a legitimate full build.
Uses an in-memory fake store and the real ``thread_pool_exec``.
"""

import json
from unittest.mock import MagicMock, patch

import pytest

from rag.svr.task_executor_refactor import dataset_structure_merger as dsm

KB = "kb1"
TENANT = "tenant1"
COMPILE = "ck"
TEMPLATE = "t1"


class FakeStore:
    """Minimal in-memory docStoreConn with failure injection keyed by (op, predicate)."""

    def __init__(self, rows=None):
        self.rows = {r["id"]: dict(r) for r in (rows or [])}
        self.fail = {}  # op -> callable(args) -> bool (raise) or an exception instance
        self.return_override = {}  # op -> value returned instead of the default
        self.calls = []

    # helpers
    def _maybe_fail(self, op, *args):
        rule = self.fail.get(op)
        if rule and rule(*args):
            raise RuntimeError(f"injected {op} failure")

    @staticmethod
    def _match(row, cond):
        for key, want in cond.items():
            if isinstance(want, dict):
                continue
            have = row.get(key)
            wants = want if isinstance(want, list) else [want]
            if isinstance(have, list):
                if not set(map(str, have)) & set(map(str, wants)):
                    return False
            elif have not in wants:
                return False
        return True

    def index_exist(self, *_a):
        return True

    def search(self, fields, _hl, cond, _m, _o, offset, limit, index, kbs):
        self.calls.append(("search", cond))
        self._maybe_fail("search", cond)
        hits = [r for r in self.rows.values() if self._match(r, cond)]
        return hits[offset : offset + limit]

    def get_fields(self, res, fields):
        return {r["id"]: {f: r[f] for f in fields if f in r} for r in res}

    def get(self, row_id, index, kbs):
        self.calls.append(("get", row_id))
        self._maybe_fail("get", row_id)
        return self.rows.get(row_id)

    def insert(self, rows, index, kb_id, refresh=True):
        self.calls.append(("insert", [r["id"] for r in rows]))
        self._maybe_fail("insert", rows)
        if "insert" in self.return_override and self.return_override["insert"](rows):
            return ["bulk insert error"]
        for r in rows:
            self.rows[r["id"]] = dict(r)
        return []

    def update(self, cond, new, index, kb_id):
        self.calls.append(("update", cond))
        self._maybe_fail("update", cond)
        if "update" in self.return_override:
            return self.return_override["update"](cond)
        ids = cond["id"] if isinstance(cond["id"], list) else [cond["id"]]
        for i in ids:
            self.rows[i].update(new)
        return True

    def delete(self, cond, index, kb_id):
        self.calls.append(("delete", cond))
        self._maybe_fail("delete", cond)
        doomed = [i for i, r in self.rows.items() if self._match(r, cond)]
        for i in doomed:
            del self.rows[i]
        return len(doomed)

    def refresh_idx(self, index):
        self.calls.append(("refresh", index))
        self._maybe_fail("refresh_idx", index)
        return self.return_override.get("refresh_idx", True)

    # inspection
    def meta_rows(self):
        return [r for r in self.rows.values() if r.get("knowledge_graph_kwd") == dsm._META_ROW_KWD]

    def marker_rows(self):
        return [r for r in self.rows.values() if r.get("knowledge_graph_kwd") == dsm._DELETION_META_KWD]

    def dataset_rows(self):
        return [r for r in self.rows.values() if r.get("scope_kwd") == "dataset"]

    def deleted(self):
        return [c for c in self.calls if c[0] == "delete"]


def _doc_entity(name="apple"):
    return {
        "id": f"doc-{name}",
        "knowledge_graph_kwd": "entity",
        "scope_kwd": "doc",
        "compile_kwd": COMPILE,
        "compilation_template_ids": [TEMPLATE],
        "name_kwd": name,
        "content_with_weight": json.dumps({"name": name, "type": "org", "description": "A company."}),
        "source_chunk_ids": ["c1"],
        "doc_id": "d1",
        "kb_id": KB,
        "create_timestamp_flt": 1000.0,
    }


def _marker(doc_id="dX"):
    return {"id": f"{dsm._DELETION_META_KWD}:{KB}:{doc_id}", "knowledge_graph_kwd": dsm._DELETION_META_KWD, "deleted_doc_id": doc_id, "kb_id": KB}


def _meta(ts=500.0):
    return {"id": dsm._meta_row_id(KB, COMPILE, TEMPLATE), "knowledge_graph_kwd": dsm._META_ROW_KWD, "build_timestamp_flt": ts, "kb_id": KB}


def _ctx():
    ctx = MagicMock()
    ctx.task_type = "structure"
    ctx.tenant_id = TENANT
    ctx.kb_id = KB
    ctx.id = "task1"
    ctx.language = "English"
    ctx.has_canceled_func = MagicMock(return_value=False)
    ctx.progress_cb = MagicMock()
    return ctx


async def _run(store, *, kb_found=True, get_saved=None):
    ctx = _ctx()
    kb = MagicMock(embd_id="e")
    saved_patch = (
        patch("api.db.services.compilation_template_service.CompilationTemplateService.get_saved", side_effect=get_saved)
        if get_saved is not None
        else patch("api.db.services.compilation_template_service.CompilationTemplateService.get_saved", return_value={"kind": "knowledge_graph"})
    )
    # The docStoreConn patch goes LAST: resolving the other patch targets imports api modules,
    # which can re-initialise common.settings and overwrite an earlier patch.
    with (
        patch("api.db.services.knowledgebase_service.KnowledgebaseService.get_by_id", return_value=(kb_found, kb if kb_found else None)),
        patch("api.apps.services.dataset_api_service.resolve_model_config", return_value=MagicMock()),
        patch("api.db.services.llm_service.LLMBundle", return_value=None),
        saved_patch,
        patch.object(dsm, "_disabled_doc_ids", return_value=set()),
        patch.object(dsm.settings, "docStoreConn", store, create=True),
    ):
        await dsm.run_structure_merge(ctx)
    return ctx.progress_cb


def _final(progress):
    return progress.call_args_list[-1].args


def _assert_failed(progress):
    assert _final(progress)[0] == -1, _final(progress)


@pytest.mark.asyncio
async def test_clean_merge_saves_watermark_and_consumes_markers():
    store = FakeStore([_doc_entity(), _marker()])
    progress = await _run(store)
    assert _final(progress)[0] == 1.0
    assert len(store.meta_rows()) == 1 and not store.marker_rows() and len(store.dataset_rows()) == 1


@pytest.mark.asyncio
async def test_missing_watermark_row_is_a_full_build_not_a_failure():
    store = FakeStore([_doc_entity()])
    progress = await _run(store)
    assert _final(progress)[0] == 1.0
    assert store.deleted(), "a missing meta row must still trigger the full-rebuild wipe"


@pytest.mark.asyncio
async def test_failed_watermark_read_fails_the_task_and_does_not_wipe_rows():
    store = FakeStore([_doc_entity(), _meta(), _marker()])
    store.fail["get"] = lambda row_id: row_id == _meta()["id"]
    progress = await _run(store)
    _assert_failed(progress)
    assert not store.deleted() and store.marker_rows()


@pytest.mark.asyncio
async def test_insert_error_list_fails_without_watermark_or_marker_consumption():
    store = FakeStore([_doc_entity(), _marker()])
    store.return_override["insert"] = lambda rows: rows[0].get("scope_kwd") == "dataset"
    progress = await _run(store)
    _assert_failed(progress)
    assert not store.meta_rows() and store.marker_rows()


@pytest.mark.asyncio
async def test_watermark_update_false_fails_and_keeps_markers():
    store = FakeStore([_doc_entity(), _meta(), _marker()])
    store.return_override["update"] = lambda cond: False
    progress = await _run(store)
    _assert_failed(progress)
    assert store.marker_rows()
    assert store.meta_rows()[0]["build_timestamp_flt"] == 500.0


@pytest.mark.asyncio
async def test_watermark_insert_error_list_fails():
    store = FakeStore([_doc_entity(), _marker()])
    store.return_override["insert"] = lambda rows: rows[0].get("knowledge_graph_kwd") == dsm._META_ROW_KWD
    progress = await _run(store)
    _assert_failed(progress)
    assert store.marker_rows()


@pytest.mark.asyncio
async def test_scan_search_exception_fails_without_watermark():
    store = FakeStore([_doc_entity(), _marker()])
    store.fail["search"] = lambda cond: cond.get("scope_kwd") == ["doc"]
    progress = await _run(store)
    _assert_failed(progress)
    assert not store.meta_rows() and store.marker_rows()


@pytest.mark.asyncio
async def test_collect_pairs_search_exception_ends_in_progress_minus_one_not_no_rows():
    store = FakeStore([_doc_entity()])
    store.fail["search"] = lambda cond: cond == {"knowledge_graph_kwd": ["entity"]}
    progress = await _run(store)
    _assert_failed(progress)
    assert "No doc_graph rows" not in _final(progress)[1]
    assert not store.deleted()


@pytest.mark.asyncio
async def test_embedding_bind_failure_ends_in_progress_minus_one():
    progress = await _run(FakeStore([_doc_entity()]), kb_found=False)
    _assert_failed(progress)


@pytest.mark.asyncio
async def test_marker_scan_failure_during_consumption_deletes_nothing_and_fails():
    store = FakeStore([_doc_entity(), _marker()])
    # Full rebuild skips the cleanup scan, so the first marker scan is the consumption scan.
    store.fail["search"] = lambda cond: cond.get("knowledge_graph_kwd") == [dsm._DELETION_META_KWD]
    progress = await _run(store)
    _assert_failed(progress)
    assert store.marker_rows()


@pytest.mark.asyncio
async def test_cleanup_marker_scan_failure_fails_and_keeps_markers():
    store = FakeStore([_doc_entity(), _meta(), _marker()])
    store.fail["search"] = lambda cond: cond.get("knowledge_graph_kwd") == [dsm._DELETION_META_KWD]
    progress = await _run(store)
    _assert_failed(progress)
    assert store.marker_rows()


@pytest.mark.asyncio
async def test_cleanup_pass2_search_failure_fails():
    store = FakeStore([_doc_entity(), _meta(), _marker()])
    store.fail["search"] = lambda cond: "doc_ids_kwd" in cond
    progress = await _run(store)
    _assert_failed(progress)
    assert store.marker_rows()


@pytest.mark.asyncio
async def test_cleanup_doc_ids_update_false_fails_and_keeps_markers():
    shared = {
        "id": "ds-shared",
        "knowledge_graph_kwd": "entity",
        "scope_kwd": "dataset",
        "compile_kwd": COMPILE,
        "compilation_template_ids": [TEMPLATE],
        "doc_ids_kwd": ["dX", "dY"],
        "kb_id": KB,
    }
    store = FakeStore([_doc_entity(), shared, _meta(), _marker()])
    store.return_override["update"] = lambda cond: False if cond.get("id") == ["ds-shared"] else True
    progress = await _run(store)
    _assert_failed(progress)
    assert store.marker_rows()


@pytest.mark.asyncio
async def test_full_rebuild_wipe_failure_fails():
    store = FakeStore([_doc_entity()])
    store.fail["delete"] = lambda cond: cond.get("scope_kwd") == ["dataset"]
    progress = await _run(store)
    _assert_failed(progress)
    assert not store.meta_rows()


@pytest.mark.asyncio
async def test_meta_row_delete_failure_in_full_rebuild_fails():
    store = FakeStore([_doc_entity()])
    store.fail["delete"] = lambda cond: "id" in cond and isinstance(cond["id"], list) and cond["id"] == [_meta()["id"]]
    progress = await _run(store)
    _assert_failed(progress)


@pytest.mark.asyncio
async def test_refresh_returning_false_fails_and_saves_no_watermark():
    store = FakeStore([_doc_entity(), _marker()])
    store.return_override["refresh_idx"] = False
    progress = await _run(store)
    _assert_failed(progress)
    assert not store.meta_rows() and store.marker_rows()


@pytest.mark.asyncio
async def test_refresh_exception_fails_and_saves_no_watermark():
    store = FakeStore([_doc_entity(), _marker()])
    store.fail["refresh_idx"] = lambda index: True
    progress = await _run(store)
    _assert_failed(progress)
    assert not store.meta_rows()


@pytest.mark.asyncio
async def test_watermark_is_saved_only_after_refresh():
    store = FakeStore([_doc_entity()])
    await _run(store)
    names = [c[0] for c in store.calls]
    refresh_at = names.index("refresh")
    meta_insert_at = max(i for i, c in enumerate(store.calls) if c[0] == "insert" and c[1] == [_meta()["id"]])
    assert refresh_at < meta_insert_at


@pytest.mark.asyncio
async def test_one_failed_template_does_not_stop_the_others_or_save_its_watermark():
    second = dict(_doc_entity("pear"), id="doc-pear", compile_kwd="ck2", compilation_template_ids=["t2"])
    store = FakeStore([_doc_entity(), second])
    store.return_override["insert"] = lambda rows: rows[0].get("compile_kwd") == COMPILE and rows[0].get("scope_kwd") == "dataset"
    progress = await _run(store)
    _assert_failed(progress)
    assert "failed:" in _final(progress)[1]
    saved = {r["compile_kwd"] for r in store.meta_rows()}
    assert saved == {"ck2"}


@pytest.mark.asyncio
async def test_template_lookup_exception_is_a_failure_not_ineligible():
    second = dict(_doc_entity("pear"), id="doc-pear", compile_kwd="ck2", compilation_template_ids=["t2"])
    store = FakeStore([_doc_entity(), second, _marker()])

    def _get_saved(template_id, tenant_id):
        if template_id == TEMPLATE:
            raise RuntimeError("template store down")
        return {"kind": "knowledge_graph"}

    progress = await _run(store, get_saved=_get_saved)
    _assert_failed(progress)
    assert "template lookup failed" in _final(progress)[1]
    assert store.marker_rows(), "shared deletion markers must survive a failed lookup"
    assert {r["compile_kwd"] for r in store.meta_rows()} == {"ck2"}  # the resolvable template still built


@pytest.mark.asyncio
async def test_all_lookups_failing_ends_minus_one_not_no_eligible_templates():
    store = FakeStore([_doc_entity(), _marker()])

    def _get_saved(template_id, tenant_id):
        raise RuntimeError("template store down")

    progress = await _run(store, get_saved=_get_saved)
    _assert_failed(progress)
    assert "No eligible templates" not in _final(progress)[1]
    assert store.marker_rows() and not store.meta_rows()


@pytest.mark.asyncio
async def test_missing_template_stays_legitimately_ineligible():
    for saved in (None, {}):
        progress = await _run(FakeStore([_doc_entity()]), get_saved=lambda template_id, tenant_id, saved=saved: saved)
        assert _final(progress)[0] == 1.0 and "No eligible templates" in _final(progress)[1]


@pytest.mark.asyncio
async def test_unclean_template_gets_no_watermark_and_ends_minus_one():
    store = FakeStore([_doc_entity(), _meta(), _marker()])
    with patch.object(dsm, "_cleanup_deleted_docs", return_value=False):
        progress = await _run(store)
    _assert_failed(progress)
    assert "cleanup incomplete" in _final(progress)[1]
    assert store.meta_rows()[0]["build_timestamp_flt"] == 500.0, "the old watermark must stay"
    assert store.marker_rows()


async def _run_with_cancel(store, cancel_on_call):
    """Run with a cancel flag that turns True from the Nth has_canceled_func call on."""
    calls = {"n": 0}

    def _canceled(_task_id):
        calls["n"] += 1
        return calls["n"] >= cancel_on_call

    ctx = _ctx()
    ctx.has_canceled_func = _canceled
    with (
        patch("api.db.services.knowledgebase_service.KnowledgebaseService.get_by_id", return_value=(True, MagicMock(embd_id="e"))),
        patch("api.apps.services.dataset_api_service.resolve_model_config", return_value=MagicMock()),
        patch("api.db.services.llm_service.LLMBundle", return_value=None),
        patch("api.db.services.compilation_template_service.CompilationTemplateService.get_saved", return_value={"kind": "knowledge_graph"}),
        patch.object(dsm, "_disabled_doc_ids", return_value=set()),
        patch.object(dsm.settings, "docStoreConn", store, create=True),
    ):
        await dsm.run_structure_merge(ctx)
    return ctx.progress_cb


@pytest.mark.asyncio
async def test_cancel_after_a_failed_template_ends_minus_one():
    second = dict(_doc_entity("pear"), id="doc-pear", compile_kwd="ck2", compilation_template_ids=["t2"])
    store = FakeStore([_doc_entity(), second, _marker()])
    store.return_override["insert"] = lambda rows: rows[0].get("compile_kwd") == COMPILE and rows[0].get("scope_kwd") == "dataset"
    progress = await _run_with_cancel(store, cancel_on_call=2)  # first template runs and fails, then cancel
    assert _final(progress)[0] == -1, _final(progress)
    assert "Cancelled" in _final(progress)[1] and "failed:" in _final(progress)[1]
    assert not store.meta_rows() and store.marker_rows()


@pytest.mark.asyncio
async def test_clean_cancel_keeps_its_current_behaviour():
    store = FakeStore([_doc_entity(), _marker()])
    progress = await _run_with_cancel(store, cancel_on_call=1)
    assert _final(progress) == (1.0, "Cancelled after 0/1 dataset graph(s).")
    assert not store.meta_rows() and store.marker_rows()


def test_record_doc_deletion_raises_on_insert_error_list():
    store = FakeStore()
    store.return_override["insert"] = lambda rows: True
    with patch.object(dsm.settings, "docStoreConn", store, create=True):
        with pytest.raises(RuntimeError):
            dsm.record_doc_deletion(TENANT, KB, "dZ")
