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
"""Pin invariant 202 (a): a failed dataset structure graph rebuild is reported in the task's progress log.

The rebuild runs after a document's chunks are stored, so it does not fail the parse. It used to be logged to the
server log only, so a user saw a finished parse over a stale dataset graph. Lives outside the advanced_rag test
directory, whose conftest replaces modules in sys.modules."""

import asyncio

import pytest

import common.settings  # noqa: F401  (resolves the settings/redis import cycle first)
from common.exceptions import TaskCanceledException


def _run(runner, monkeypatch, rebuild, cancel=lambda: False):
    messages = []
    monkeypatch.setattr(runner, "rebuild_dataset_structure_graph_json", rebuild)
    monkeypatch.setattr(runner.CompilationTemplateService, "get_saved", staticmethod(lambda *_a: {"kind": "knowledge_graph"}))
    failed = asyncio.run(runner._rebuild_dataset_structure_graphs(
        active_templates=[("t1", {}), ("t2", {})],
        merge_scope_by_tid={"t1": runner.MERGE_SCOPE_DATASET, "t2": "doc"},
        compile_kwds_by_tid={"t1": {"ck_b", "ck_a"}, "t2": {"ck_c"}},
        tenant_id="tenant", kb_id="kb", progress_cb=lambda msg="", **_k: messages.append(msg), cancel_check=cancel,
    ))
    return failed, messages


def test_a_failed_rebuild_is_reported_and_the_others_still_run(monkeypatch):
    from rag.advanced_rag.knowlege_compile import runner

    ran = []

    async def rebuild(tenant, kb, compile_kwd, **_kw):
        ran.append(compile_kwd)
        if compile_kwd == "ck_a":
            raise RuntimeError("store refused the batch")

    failed, messages = _run(runner, monkeypatch, rebuild)
    assert failed == ["ck_a"] and ran == ["ck_a", "ck_b"]  # ck_c's template is document-scope
    assert any("FAILED (compile_kwd=ck_a): store refused the batch" in m and "stale" in m for m in messages)


def test_a_healthy_rebuild_reports_no_failure(monkeypatch):
    from rag.advanced_rag.knowlege_compile import runner

    async def rebuild(*_a, **_kw):
        return {}

    failed, messages = _run(runner, monkeypatch, rebuild)
    assert failed == [] and not any("FAILED" in m for m in messages)


def test_cancellation_still_propagates(monkeypatch):
    from rag.advanced_rag.knowlege_compile import runner

    async def rebuild(*_a, **_kw):
        raise TaskCanceledException("cancelled")

    with pytest.raises(TaskCanceledException):
        _run(runner, monkeypatch, rebuild)
