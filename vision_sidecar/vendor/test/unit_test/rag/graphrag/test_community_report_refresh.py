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

import asyncio

import pytest

import rag.graphrag.general.index as index_module
from rag.graphrag.general.extractor import GraphRAGExtractionError


def test_non_qdrant_report_refresh_fails_before_mutating(monkeypatch):
    inserted = False

    async def insert(*_args, **_kwargs):
        nonlocal inserted
        inserted = True

    monkeypatch.setattr(index_module, "insert_chunks_bounded", insert)
    monkeypatch.setattr(index_module.settings, "docStoreConn", type("Store", (), {"db_type": lambda _self: "elasticsearch"})())

    with pytest.raises(GraphRAGExtractionError, match="requires the Qdrant"):
        asyncio.run(index_module._replace_community_reports([], "tenant", "kb", lambda **_kwargs: None))

    assert not inserted


def test_qdrant_refresh_uses_uncapped_scroll_filter_and_preserves_new_ids(monkeypatch):
    deleted_conditions = []
    searches = []

    async def insert(*_args, **_kwargs):
        return None

    class Store:
        @staticmethod
        def db_type():
            return "qdrant"

        @staticmethod
        def delete(condition, _index, _kb_id):
            deleted_conditions.append(condition)
            return 10_005

        @staticmethod
        def search(_fields, _highlight, condition, _match, _order, offset, limit, _index, _kb_ids):
            searches.append((condition, offset, limit))
            return {"hits": {"total": {"value": 0}, "hits": []}}

        @staticmethod
        def get_total(result):
            return result["hits"]["total"]["value"]

    async def direct_call(function, *args, **kwargs):
        return function(*args, **kwargs)

    monkeypatch.setattr(index_module, "insert_chunks_bounded", insert)
    monkeypatch.setattr(index_module.settings, "docStoreConn", Store())
    monkeypatch.setattr(index_module, "thread_pool_exec", direct_call)

    asyncio.run(
        index_module._replace_community_reports(
            [{"id": "keep-a"}, {"id": "keep-b"}],
            "tenant",
            "kb",
            lambda **_kwargs: None,
        )
    )

    expected = {
        "knowledge_graph_kwd": ["community_report"],
        "must_not": {"id": ["keep-a", "keep-b"]},
    }
    assert deleted_conditions == [expected]
    assert searches == [(expected, 0, 1)]


def test_qdrant_report_refresh_fails_if_stale_rows_remain(monkeypatch):
    async def insert(*_args, **_kwargs):
        return None

    class Store:
        @staticmethod
        def db_type():
            return "qdrant"

        @staticmethod
        def delete(_condition, _index, _kb_id):
            return 0

        @staticmethod
        def search(*_args, **_kwargs):
            return {"hits": {"total": {"value": 1}, "hits": [{"_id": "stale"}]}}

        @staticmethod
        def get_total(result):
            return result["hits"]["total"]["value"]

    async def direct_call(function, *args, **kwargs):
        return function(*args, **kwargs)

    monkeypatch.setattr(index_module, "insert_chunks_bounded", insert)
    monkeypatch.setattr(index_module.settings, "docStoreConn", Store())
    monkeypatch.setattr(index_module, "thread_pool_exec", direct_call)

    with pytest.raises(GraphRAGExtractionError, match="stale community reports remain"):
        asyncio.run(index_module._replace_community_reports([{"id": "keep"}], "tenant", "kb", lambda **_kwargs: None))
