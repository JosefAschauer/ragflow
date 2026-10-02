#
#  Copyright 2024 The InfiniFlow Authors. All Rights Reserved.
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

"""Unit tests for chunk_post_processor keyword sanitization."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from rag.svr.task_executor_refactor.chunk_post_processor import (
    _ES_KEYWORD_MAX_TERM_BYTES,
    _parser_config_compilation_template_group_ids,
    _sanitize_keyword_term,
    extract_keywords,
    run_tree_templates,
)
from test.unit_test.rag.svr.task_executor_refactor.conftest import make_task_context


class TestSanitizeKeywordTerm:
    """Tests for _sanitize_keyword_term."""

    def test_returns_small_term_as_is(self):
        assert _sanitize_keyword_term("hello") == ["hello"]

    def test_trims_whitespace(self):
        assert _sanitize_keyword_term("  world  ") == ["world"]

    def test_drops_empty_term(self):
        assert _sanitize_keyword_term("   ") == []

    def test_truncates_oversized_whitespace_term(self):
        oversized = "word " * 20000
        pieces = _sanitize_keyword_term(oversized)
        assert len(pieces) == 1
        assert len(pieces[0].encode("utf-8")) <= _ES_KEYWORD_MAX_TERM_BYTES
        assert pieces[0].startswith("word")

    def test_truncates_oversized_single_word(self):
        oversized = "x" * 40000
        pieces = _sanitize_keyword_term(oversized)
        assert len(pieces) == 1
        assert len(pieces[0].encode("utf-8")) == _ES_KEYWORD_MAX_TERM_BYTES

    def test_preserves_multi_byte_characters(self):
        oversized = "中" * 20000
        pieces = _sanitize_keyword_term(oversized)
        assert len(pieces) == 1
        assert len(pieces[0].encode("utf-8")) == _ES_KEYWORD_MAX_TERM_BYTES

    def test_truncation_stops_at_character_boundary(self):
        # 32766 is divisible by 3, so forcing a boundary just before a
        # multi-byte character proves we are not slicing raw bytes.
        term = "a" * (_ES_KEYWORD_MAX_TERM_BYTES - 2) + "中"
        pieces = _sanitize_keyword_term(term)
        assert len(pieces) == 1
        assert "中" not in pieces[0]
        assert len(pieces[0].encode("utf-8")) < _ES_KEYWORD_MAX_TERM_BYTES


class TestExtractKeywords:
    """Tests for extract_keywords."""

    @pytest.mark.asyncio
    async def test_extract_keywords_from_cache(self):
        ctx = make_task_context(parser_config={"auto_keywords": 2})
        docs = [{"content_with_weight": "some content"}]

        with (
            patch(
                "rag.svr.task_executor_refactor.chunk_post_processor.resolve_model_config",
                return_value=MagicMock(),
            ),
            patch("rag.svr.task_executor_refactor.chunk_post_processor.LLMBundle") as MockBundle,
            patch(
                "rag.svr.task_executor_refactor.chunk_post_processor.get_llm_cache",
                return_value="key1, key2",
            ),
            patch(
                "rag.svr.task_executor_refactor.chunk_post_processor.set_llm_cache",
            ),
            patch(
                "rag.svr.task_executor_refactor.chunk_post_processor.rag_tokenizer.tokenize",
                return_value="tokenized",
            ) as mock_tokenize,
        ):
            chat_model = MagicMock()
            chat_model.llm_name = "mock"
            chat_model.__enter__ = MagicMock(return_value=chat_model)
            chat_model.__exit__ = MagicMock(return_value=False)
            MockBundle.return_value = chat_model

            await extract_keywords(docs, ctx)

        assert docs[0]["important_kwd"] == ["key1", "key2"]
        assert docs[0]["important_tks"] == "tokenized"
        mock_tokenize.assert_called_once_with("key1 key2")

    @pytest.mark.asyncio
    async def test_extract_keywords_avoids_oversized_terms(self):
        ctx = make_task_context(parser_config={"auto_keywords": 2})
        huge = "x" * 40000
        docs = [{"content_with_weight": "some content"}]

        with (
            patch(
                "rag.svr.task_executor_refactor.chunk_post_processor.resolve_model_config",
                return_value=MagicMock(),
            ),
            patch("rag.svr.task_executor_refactor.chunk_post_processor.LLMBundle") as MockBundle,
            patch(
                "rag.svr.task_executor_refactor.chunk_post_processor.get_llm_cache",
                return_value=huge,
            ),
            patch(
                "rag.svr.task_executor_refactor.chunk_post_processor.set_llm_cache",
            ),
            patch(
                "rag.svr.task_executor_refactor.chunk_post_processor.rag_tokenizer.tokenize",
            ) as mock_tokenize,
        ):
            chat_model = MagicMock()
            chat_model.llm_name = "mock"
            chat_model.__enter__ = MagicMock(return_value=chat_model)
            chat_model.__exit__ = MagicMock(return_value=False)
            MockBundle.return_value = chat_model

            await extract_keywords(docs, ctx)

        assert len(docs[0]["important_kwd"]) == 1
        assert len(docs[0]["important_kwd"][0].encode("utf-8")) == _ES_KEYWORD_MAX_TERM_BYTES
        mock_tokenize.assert_called_once()


@pytest.mark.asyncio
async def test_tree_template_preserves_canonical_raptor_knobs():
    progress_cb = MagicMock()
    handler = SimpleNamespace(
        _task_context=SimpleNamespace(
            tenant_id="tenant-1",
            kb_id="kb-1",
            doc_id="doc-1",
            id="task-1",
            progress_cb=progress_cb,
        ),
    )
    embedding_model = MagicMock()
    embedding_model.encode.return_value = ([[0.1, 0.2]], 2)
    raptor_cfg = {
        "clustering_threshold": 0.42,
        "threshold": 0.1,
        "clustering_method": "ahc",
        "tree_builder": "raptor",
        "max_token": 333,
        "max_cluster": 17,
    }

    with (
        patch(
            "rag.svr.task_executor_refactor.chunk_post_processor.load_chunks_with_vec",
            new=AsyncMock(return_value=[("source text", [0.1, 0.2], "chunk-1")]),
        ),
        patch(
            "rag.svr.task_executor_refactor.raptor_service.RaptorService.build_doc_tree",
            new=AsyncMock(return_value=None),
        ) as build_doc_tree,
    ):
        await run_tree_templates(
            handler,
            [("template-1", {"raptor": raptor_cfg})],
            {"template-1": MagicMock()},
            embedding_model,
            "example.pdf",
            # Upstream #19156: tree templates run through the doc's LLM pool.
            MagicMock(wrap=lambda mdl, **_kw: mdl),
        )

    kwargs = build_doc_tree.await_args.kwargs
    assert kwargs["raptor_config"]["clustering_threshold"] == 0.42
    assert "threshold" not in kwargs["raptor_config"]
    assert kwargs["raptor_config"]["max_token"] == 333
    assert kwargs["raptor_config"]["max_cluster"] == 17
    assert kwargs["tree_builder"] == "raptor"
    assert kwargs["clustering_method"] == "ahc"
    # Invariant 164c: RaptorService reads raptor_config["ext"]; it must still be passed.
    assert kwargs["raptor_config"]["ext"] == {}


def test_template_group_ids_still_read_from_legacy_ext():
    # Invariant 164c: the fork keeps accepting the ext form (upstream #19272 dropped it).
    assert _parser_config_compilation_template_group_ids({"ext": {"compilation_template_group_id": ["g1", "g2"]}}) == ["g1", "g2"]
    assert _parser_config_compilation_template_group_ids({"compilation_template_group_id": ["g3"], "ext": {"compilation_template_group_id": ["g1"]}}) == ["g3"]
