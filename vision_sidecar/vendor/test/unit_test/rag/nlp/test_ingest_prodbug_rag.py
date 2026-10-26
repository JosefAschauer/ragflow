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
"""Invariant 183, ingestion side: F-D6-2 (deterministic sampling), F-R-3 (RAPTOR leaves), F-T-3 (failed LLM
answers are never cached), F-T-2 (TOC built from a snapshot). Each test failed before its fix."""

import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace

import common.settings  # noqa: F401
from rag.nlp import random_choices
from rag.nlp.search import Dealer

REPO_ROOT = Path(__file__).resolve().parents[4]


# ---- F-D6-2 ----

def test_random_choices_is_a_deterministic_stride_sample():
    items = list(range(100))
    assert random_choices(items, 4) == [0, 25, 50, 75]
    assert random_choices(items, 4) == random_choices(items, 4)
    assert random_choices([1, 2], 5) == [1, 2]
    assert random_choices([], 3) == []
    assert random_choices(list(range(300)), 200)[-1] == 298  # spread, not the front matter


# ---- F-R-3: RAPTOR leaves exclude the TOC row and summaries, skip disabled rows, and the cap is visible ----

class _Store:
    def __init__(self, rows):
        self.rows = rows
        self.conditions = []

    def search(self, fields, highlight, condition, exprs, order_by, offset, limit, index, kb_ids):
        self.conditions.append(condition)
        return self.rows[offset:offset + limit]

    def get_fields(self, res, fields):
        return {r["id"]: dict(r) for r in res}


def test_raptor_leaf_condition_excludes_toc_and_summaries_and_disabled_rows():
    store = _Store([{"id": f"c{i}"} for i in range(3)])
    dealer = Dealer.__new__(Dealer)
    dealer.dataStore = store
    dealer.chunk_list("d1", "t1", ["kb"], exclude_fields=("toc_kwd", "raptor_kwd"), available_only=True)
    assert store.conditions[0] == {"doc_id": "d1", "must_not": {"exists": ["artifact_group_kind", "toc_kwd", "raptor_kwd"]},
                                   "available_int": 1}
    store.conditions.clear()
    dealer.chunk_list("d1", "t1", ["kb"])
    assert store.conditions[0] == {"doc_id": "d1", "must_not": {"exists": "artifact_group_kind"}}  # other callers unchanged


def test_the_chunk_list_cap_is_never_silent(caplog):
    store = _Store([{"id": f"c{i}"} for i in range(300)])
    dealer = Dealer.__new__(Dealer)
    dealer.dataStore = store
    with caplog.at_level(logging.WARNING):
        rows = dealer.chunk_list("d1", "t1", ["kb"], max_count=256)
    assert len(rows) == 256
    assert "truncated at max_count=256" in caplog.text
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        dealer.chunk_list("d1", "t1", ["kb"], max_count=1024)
    assert "truncated" not in caplog.text


def test_retrieve_all_reads_a_qdrant_document_in_one_search(monkeypatch):
    # Qdrant scrolls the whole document on every search call, so 128-row pages would cost ~N²/128 reads.
    store = _Store([{"id": f"c{i}"} for i in range(1500)])
    dealer = Dealer.__new__(Dealer)
    dealer.dataStore = store
    monkeypatch.setattr(common.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    assert len(dealer.chunk_list("d1", "t1", ["kb"], retrieve_all=True)) == 1500
    assert len(store.conditions) == 1
    store.conditions.clear()
    monkeypatch.setattr(common.settings, "DOC_ENGINE_QDRANT", False, raising=False)
    assert len(dealer.chunk_list("d1", "t1", ["kb"], retrieve_all=True)) == 1500
    assert len(store.conditions) == 12  # other engines keep their paging


def test_raptor_loaders_pass_the_leaf_filter():
    for path in ("rag/svr/task_executor_refactor/raptor_service.py", "rag/svr/task_executor.py"):
        source = (REPO_ROOT / path).read_text()
        # operator decision 2026-10-16: no leaf cap, every leaf is read
        assert source.count("exclude_fields=RAPTOR_LEAF_EXCLUDED_FIELDS, available_only=True, retrieve_all=True)") == 2, path


# ---- F-T-3: a failed LLM answer is never cached, and a cached failure is never served ----

class _Redis:
    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value, exp=None):
        self.data[key] = value


def test_gen_json_does_not_cache_a_failed_call(monkeypatch):
    from rag.graphrag import utils as graph_utils
    from rag.prompts import generator

    redis = _Redis()
    monkeypatch.setattr(graph_utils, "REDIS_CONN", redis)
    answers = iter(["**ERROR**: ERROR_MAX_RETRIES - boom", "**ERROR**: again", '{"a": 1}'])

    async def chat(system, history, gen_conf=None):
        return next(answers)

    model = SimpleNamespace(llm_name="m", max_length=8192, async_chat=chat)
    assert asyncio.run(generator.gen_json("sys", "user", model)) is None
    assert redis.data == {}
    assert asyncio.run(generator.gen_json("sys", "user", model)) == {"a": 1}
    assert len(redis.data) == 1


def test_a_cached_failure_is_ignored(monkeypatch):
    import xxhash

    from rag.graphrag import utils as graph_utils

    redis = _Redis()
    monkeypatch.setattr(graph_utils, "REDIS_CONN", redis)
    graph_utils.set_llm_cache("m", "sys", "**ERROR**: boom", "user", {})
    assert redis.data == {}
    key = xxhash.xxh64(("m" + "sys" + "user" + "{}").encode("utf-8")).hexdigest()
    redis.set(key, b"**ERROR**: cached before the guard")
    assert graph_utils.get_llm_cache("m", "sys", "user", {}) is None


# ---- F-T-2: the TOC thread works on a snapshot ----

def test_the_toc_thread_gets_a_snapshot():
    handler = (REPO_ROOT / "rag/svr/task_executor_refactor/task_handler.py").read_text()
    assert "asyncio.to_thread(self._build_toc, ctx, [dict(c) for c in chunks], ctx.progress_cb)" in handler
    legacy = (REPO_ROOT / "rag/svr/task_executor.py").read_text()
    assert "asyncio.to_thread(build_TOC, task, [dict(c) for c in chunks], progress_callback)" in legacy


def test_a_snapshot_does_not_see_later_in_place_changes():
    chunks = [{"id": "c1", "content_with_weight": "x"}]
    snapshot = [dict(c) for c in chunks]
    chunks[0]["source_region_provenance"] = {"kind": "native"}
    chunks[0]["available_int"] = 0
    assert "source_region_provenance" not in snapshot[0] and "available_int" not in snapshot[0]
