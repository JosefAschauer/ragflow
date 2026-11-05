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
"""Invariant 230: the dataset structure replace lists one pair's scope sorted on its unique ``structure_key_kwd``.

ES pages past ``MAX_RESULT_WINDOW`` with ``search_after`` on the caller's sort alone. Through the real
``ESConnection.search`` (client faked), a scope larger than the window is listed completely, every query sorts on
``structure_key_kwd`` ascending, and the listing past the window takes the ``search_after`` branch.
"""

from __future__ import annotations

import asyncio
import random
from unittest.mock import MagicMock

import common.settings  # noqa: F401  (resolves the settings/redis import cycle first)
from common import settings
from rag.utils import doc_store_replace, es_conn

KB = "kb1"
KEY = "structure_key_kwd"
SCOPE = {
    "kb_id": [KB],
    "scope_kwd": ["dataset"],
    "compile_kwd": ["ck"],
    "compilation_template_ids": ["t1"],
    "knowledge_graph_kwd": ["entity", "relation"],
}


def _class_behind_singleton(candidate):
    if isinstance(candidate, type):
        return candidate
    for cell in getattr(candidate, "__closure__", None) or ():
        if isinstance(cell.cell_contents, type):
            return cell.cell_contents
    raise RuntimeError(f"no class behind {candidate!r}")


class _FakeClient:
    """The ES search contract the adapter relies on: from+size may not pass the result window; ``sort`` orders the
    hits and each hit carries its sort values; ``search_after`` resumes strictly after them."""

    def __init__(self, rows):
        self.rows = rows
        self.queries: list[dict] = []

    def search(self, index_names, query, track_total_hits):
        self.queries.append(query)
        size = query.get("size", 10)
        start = query.get("from", 0)
        if "search_after" not in query and start + size > es_conn.MAX_RESULT_WINDOW:
            raise RuntimeError("illegal_argument_exception: Result window is too large")
        sort_fields = [next(iter(s)) for s in query.get("sort", [])]
        rows = self.rows
        if sort_fields:
            rows = sorted(rows, key=lambda r: tuple(r[f] for f in sort_fields))
        if "search_after" in query:
            after = tuple(query["search_after"])
            rows = [r for r in rows if tuple(r[f] for f in sort_fields) > after]
            start = 0
        page = rows[start : start + size]
        hits = [{"_id": r["id"], "_source": {"id": r["id"]}, **({"sort": [r[f] for f in sort_fields]} if sort_fields else {})} for r in page]
        return {"timed_out": False, "hits": {"hits": hits, "total": {"value": len(self.rows)}}}


def test_replace_listing_sorts_on_structure_key_and_lists_past_the_es_window(monkeypatch):
    total = es_conn.MAX_RESULT_WINDOW + 7
    rows = [{"id": f"row{i}", KEY: f"key-{i:06d}"} for i in range(total)]
    random.Random(230).shuffle(rows)
    client = _FakeClient(rows)
    conn = object.__new__(_class_behind_singleton(es_conn.ESConnection))
    conn.logger = MagicMock()
    conn._es_search_once = client.search
    monkeypatch.setattr(settings, "docStoreConn", conn, raising=False)

    listed = asyncio.run(doc_store_replace.list_row_ids(SCOPE, (KEY,), "ragflow_t", KB))

    assert listed == {r["id"] for r in rows}
    assert all(q.get("sort") == [{KEY: {"order": "asc", "unmapped_type": "keyword"}}] for q in client.queries)
    assert any("search_after" in q for q in client.queries)
