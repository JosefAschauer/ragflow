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
"""Pin invariant 230 (W2/W4): a document parse never writes dataset structure rows.

Before invariant 230 a ``dataset_merge`` template's parse merged in dataset scope (W2, under the ``struct_merge``
lock) and then rebuilt the KB-wide dataset graph (W4). The explicit dataset structure merge (W5) now owns those
rows: every template merges in document scope, the runner makes no W4 call and queues nothing. Lives outside the
advanced_rag test directory, whose conftest replaces modules in sys.modules."""

import asyncio

import pytest

import common.settings  # noqa: F401  (resolves the settings/redis import cycle first)


async def _one_batch():
    yield [{"id": "c1", "content_with_weight": "Alpha founded Beta."}]


@pytest.mark.parametrize("dataset_merge", [True, False], ids=["dataset-merge-template", "doc-template"])
def test_a_parse_merges_in_document_scope_and_makes_no_w4_call(monkeypatch, dataset_merge):
    from rag.advanced_rag.knowlege_compile import runner

    scopes = []

    async def compile_structure_from_text(batch, *_a, **_k):
        return [{"id": "r1", "content_with_weight": "{}"}]

    async def merge_compiled_structures(docs, *_a, merge_scope=None, doc_storage_waiter=None, doc_storage_releaser=None, **_k):
        scopes.append(merge_scope)
        await doc_storage_waiter()
        await doc_storage_releaser()
        return {"inserted": len(docs)}

    async def no_nav(**_k):
        return None

    monkeypatch.setattr(runner, "compile_structure_from_text", compile_structure_from_text)
    monkeypatch.setattr(runner, "merge_compiled_structures", merge_compiled_structures)
    monkeypatch.setattr(runner, "_upsert_dataset_nav_from_page_index", no_nav)
    asyncio.run(
        runner.run_structure_compile_over_batches(
            active_templates=[("t1", {"kind": "knowledge_graph", "dataset_merge": dataset_merge})],
            chat_mdl_by_tid={"t1": object()},
            embedding_model=object(),
            tenant_id="tenant",
            kb_id="kb",
            doc_id="d1",
            doc_name="d1.pdf",
            language="English",
            chunk_batches=_one_batch(),
            progress_cb=lambda *_a, **_k: None,
        )
    )
    assert scopes and set(scopes) == {runner.MERGE_SCOPE_DOC}
    assert not hasattr(runner, "_rebuild_dataset_structure_graphs")
    assert not hasattr(runner, "rebuild_dataset_structure_graph_json")
