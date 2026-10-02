#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#
"""Import-light contracts for GraphRAG's prompt and dense-admission slice."""

import ast
import asyncio
import inspect
import textwrap
from pathlib import Path
from types import SimpleNamespace

import networkx as nx
import pytest

import rag.graphrag.general.extractor as extractor_module
import rag.graphrag.general.index as index_module
from common.token_utils import num_tokens_from_string
from rag.graphrag.checkpoints import stable_checkpoint_key
from rag.graphrag.general.extractor import (
    Extractor,
    GraphRAGOutputTruncated,
)
from rag.graphrag.general.graph_extractor import GraphExtractor as GeneralGraphExtractor
from rag.graphrag.general.index import (
    _extraction_checkpoint_fingerprint,
    _request_concurrency_log_limit,
    resolve_entities,
    run_graphrag_for_kb,
)
from rag.graphrag.light.graph_extractor import GraphExtractor as LightGraphExtractor


class _LLM:
    llm_name = "fake"
    max_length = 32768


def _dense_table(rows: int = 32) -> str:
    return "".join(f"{index}|herb-{index}|clears heat\n" for index in range(rows))


def _result(content: str):
    return {content: [{"description": content}]}, {}, len(content)


def test_compact_prompts_keep_distinct_real_parser_contracts():
    general = GeneralGraphExtractor(_LLM(), entity_types=["person", "organization"], prompt_profile="compact")
    light = LightGraphExtractor(_LLM(), entity_types=["person", "organization"], prompt_profile="compact")

    general_nodes, general_edges = general._entities_and_relations(
        "chunk",
        [
            '"entity"<|>"Mina"<|>"person"<|>"Mina joined Harbor Labs."',
            '"relationship"<|>"Harbor Labs"<|>"Mina"<|>"Mina joined Harbor Labs."<|>8',
        ],
        "<|>",
    )
    light_nodes, light_edges = light._entities_and_relations(
        "chunk",
        [
            '"entity"<|>"Mina"<|>"person"<|>"Mina joined Harbor Labs."',
            '"relationship"<|>"Harbor Labs"<|>"Mina"<|>"Mina joined Harbor Labs."<|>"employment"<|>8',
        ],
        "<|>",
    )

    assert set(general_nodes) == {"MINA"}
    assert set(general_edges) == {("HARBOR LABS", "MINA")}
    assert set(light_nodes) == {"MINA"}
    assert set(light_edges) == {("HARBOR LABS", "MINA")}
    assert general._extraction_prompt.count('"relationship"') >= 2
    assert '"content_keywords"' not in light._entity_extract_prompt
    for prompt in (general._extraction_prompt, light._entity_extract_prompt):
        assert "{completion_delimiter}" in prompt
        assert "{tuple_delimiter}" in prompt
        assert "person,organization" not in prompt  # types are runtime variables, not a hard-coded taxonomy


@pytest.mark.parametrize(
    ("extractor_type", "language_instruction", "relationship_format"),
    [
        (
            GeneralGraphExtractor,
            "Write entity names and descriptions in the language of the source text.",
            'Relationship: ("relationship"<|>"source"<|>"target"<|>"one-sentence source-grounded relationship evidence"<|><integer strength from 1 to 10 based on how directly the source states the relation>)##',
        ),
        (
            LightGraphExtractor,
            "Descriptions are one sentence. Use Spanish for\nentity names and descriptions.",
            'Relationship: ("relationship"<|>"source"<|>"target"<|>"source-grounded evidence"<|>"keywords"<|><integer strength from 1 to 10 based on how directly the source states the relation>)##',
        ),
    ],
)
def test_compact_prompt_renders_stable_instructions_glossary_then_source_once(monkeypatch, extractor_type, language_instruction, relationship_format):
    extractor = extractor_type(_LLM(), language="Spanish", entity_types=["person", "organization"], prompt_profile="compact", max_gleanings=0)
    source = "Zora catalogued the Quasar Archive."
    glossary = "Glossary: Harbor Labs => HL"
    captured = []

    async def capture(system, history, *_args, **_kwargs):
        captured.append(system or history[-1]["content"])
        return '("entity"<|>"Mina"<|>"person"<|>"Mina joined Harbor Labs.")<|COMPLETE|>'

    monkeypatch.setattr(extractor, "_chunk_glossary_prefix", lambda _content: glossary)
    monkeypatch.setattr(extractor, "_async_chat", capture)

    asyncio.run(extractor._extract_single_content("chunk", source))

    prompt = captured[0]
    assert prompt.count(glossary) == 1
    assert prompt.count(source) == 1
    example_marker = "---Example---" if extractor_type is LightGraphExtractor else "-Example-"
    assert prompt.index(example_marker) < prompt.index(glossary) < prompt.index(source)
    assert "person,organization" in prompt
    assert "<|COMPLETE|>" in prompt and "<|>" in prompt
    assert language_instruction in prompt
    assert relationship_format in prompt


def test_compact_real_templates_are_deterministically_smaller_than_legacy():
    source = _dense_table(8)
    general_legacy = GeneralGraphExtractor(_LLM(), entity_types=["person", "organization"], prompt_profile="legacy")
    general_compact = GeneralGraphExtractor(_LLM(), entity_types=["person", "organization"], prompt_profile="compact")
    light_legacy = LightGraphExtractor(_LLM(), entity_types=["person", "organization"], prompt_profile="legacy")
    light_compact = LightGraphExtractor(_LLM(), entity_types=["person", "organization"], prompt_profile="compact")

    general_variables = {
        **general_legacy._prompt_variables,
        "input_text": source,
        "glossary": "",
    }
    rendered_general_legacy = general_legacy._extraction_prompt.format(**general_variables)
    rendered_general_compact = general_compact._extraction_prompt.format(**general_variables)
    rendered_light_legacy = light_legacy._entity_extract_prompt.format(**light_legacy._context_base, input_text=source)
    rendered_light_compact = light_compact._entity_extract_prompt.format(**light_compact._context_base, glossary="", input_text=source)

    assert num_tokens_from_string(rendered_general_compact) < num_tokens_from_string(rendered_general_legacy)
    assert num_tokens_from_string(rendered_light_compact) < num_tokens_from_string(rendered_light_legacy)


def test_dense_pre_admission_splits_before_a_parent_call_and_reconstructs_source():
    source = _dense_table()
    calls = []
    extractor = Extractor(None, pre_admission_split_mode="dense", dense_source_token_budget=20)
    assert extractor._dense_pre_admission_reason(source) == "tabular_rows"

    async def extract_once(_chunk_key, content, _task_id):
        calls.append(content)
        return _result(content)

    asyncio.run(extractor._extract_with_splitting("source", source, extract_once, checkpoint_scope="doc"))

    assert len(calls) > 1
    assert source not in calls
    assert "".join(calls) == source


def test_dense_mode_leaves_ordinary_prose_on_the_legacy_admission_path():
    source = textwrap.fill("This is ordinary prose without structural records. " * 160, width=80)
    assert len(source.splitlines()) >= 12
    assert all(len(line) <= 80 for line in source.splitlines())
    calls = []
    extractor = Extractor(None, pre_admission_split_mode="dense", dense_source_token_budget=20)

    async def extract_once(_chunk_key, content, _task_id):
        calls.append(content)
        return _result(content)

    # This crosses the line-count guard. A short-record heuristic would make
    # this branch return a reason and pre-split ordinary wrapped prose.
    assert extractor._dense_pre_admission_reason(source) is None
    asyncio.run(extractor._extract_with_splitting("source", source, extract_once))

    assert calls == [source]


def test_checkpoint_fingerprint_preserves_default_identity_and_suffixes_semantics():
    base_args = (
        "graphrag-extraction-v1",
        GeneralGraphExtractor.__module__,
        GeneralGraphExtractor.__name__,
        "fake",
        32768,
        "English",
        ["organization", "person"],
        ["tcm"],
        0,
        4096,
        24576,
        "",
        0,
    )

    def fingerprint(llm=None, **overrides):
        context_window_tokens = overrides.pop("context_window_tokens", 0)
        return _extraction_checkpoint_fingerprint(
            GeneralGraphExtractor,
            llm or _LLM(),
            "English",
            ["person", "organization"],
            {"tcm"},
            0,
            4096,
            24576,
            "",
            context_window_tokens,
            **overrides,
        )

    old_key = stable_checkpoint_key(*base_args)
    assert fingerprint() == old_key
    assert fingerprint(dense_source_token_budget=7777) == old_key
    # The established manual/legacy identity continues to include the same
    # model context and explicit dataset-context inputs as before this change.
    assert fingerprint(context_window_tokens=16384) != old_key
    assert fingerprint(llm=type("LongerLLM", (_LLM,), {"max_length": 65536})()) != old_key
    assert fingerprint(prompt_profile="compact") != old_key
    assert fingerprint(pre_admission_split_mode="dense", dense_source_token_budget=2048) != old_key
    assert fingerprint(pre_admission_split_mode="dense", dense_source_token_budget=1024) != fingerprint(pre_admission_split_mode="dense", dense_source_token_budget=2048)


def test_auto_checkpoint_fingerprint_is_distinct_and_tracks_resolved_tokens():
    legacy = _extraction_checkpoint_fingerprint(
        GeneralGraphExtractor,
        _LLM(),
        "English",
        ["person", "organization"],
        {"tcm"},
        0,
        4096,
        24576,
        "",
        0,
    )
    auto_for_32k = _extraction_checkpoint_fingerprint(
        GeneralGraphExtractor,
        _LLM(),
        "English",
        ["person", "organization"],
        {"tcm"},
        0,
        0,
        0,
        "",
        0,
        completion_mode="auto",
        prompt_mode="auto",
        resolved_completion_tokens=8192,
        resolved_prompt_tokens=22000,
    )
    auto_for_64k = _extraction_checkpoint_fingerprint(
        GeneralGraphExtractor,
        _LLM(),
        "English",
        ["person", "organization"],
        {"tcm"},
        0,
        0,
        0,
        "",
        0,
        completion_mode="auto",
        prompt_mode="auto",
        resolved_completion_tokens=16384,
        resolved_prompt_tokens=44000,
    )

    assert auto_for_32k != legacy
    assert auto_for_32k != auto_for_64k


def test_request_concurrency_log_keeps_deployment_mode_visible():
    assert _request_concurrency_log_limit({"mode": "deployment", "effective": 10}) == "global"
    assert _request_concurrency_log_limit({"mode": "legacy", "effective": 4}) == "4"
    assert "max_parallel_docs" not in inspect.signature(run_graphrag_for_kb).parameters


def test_resolution_receives_description_consolidation_mode(monkeypatch):
    captured = {}

    class FakeResolution:
        def __init__(self, _llm, **kwargs):
            captured.update(kwargs)

        async def __call__(self, graph, *_args, **_kwargs):
            change = SimpleNamespace(removed_nodes=set(), removed_edges=set())
            return SimpleNamespace(graph=graph, change=change)

    async def empty_checkpoints(*_args, **_kwargs):
        return {}

    async def no_op(*_args, **_kwargs):
        return None

    monkeypatch.setattr(index_module, "EntityResolution", FakeResolution)
    monkeypatch.setattr(index_module, "load_checkpoints", empty_checkpoints)
    monkeypatch.setattr(index_module, "cleanup_checkpoints", no_op)
    monkeypatch.setattr(index_module, "set_graph", no_op)

    asyncio.run(
        resolve_entities(
            nx.Graph(),
            set(),
            "tenant",
            "kb",
            None,
            _LLM(),
            object(),
            lambda **_kwargs: None,
            description_consolidation_mode="deterministic",
        )
    )

    assert captured["description_consolidation_mode"] == "deterministic"
    run_tree = ast.parse(inspect.getsource(run_graphrag_for_kb))
    resolution_calls = [node for node in ast.walk(run_tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "resolve_entities"]
    assert len(resolution_calls) == 1
    mode_keywords = [keyword for keyword in resolution_calls[0].keywords if keyword.arg == "description_consolidation_mode"]
    assert len(mode_keywords) == 1
    assert isinstance(mode_keywords[0].value, ast.Name)
    assert mode_keywords[0].value.id == "entity_extract_description_consolidation_mode"


def test_dense_unsplittable_leaf_falls_back_to_the_existing_request_path(monkeypatch):
    source = _dense_table(8)
    calls = []
    extractor = Extractor(None, pre_admission_split_mode="dense", dense_source_token_budget=5)
    monkeypatch.setattr(extractor, "_split_content", lambda _content: None)

    async def extract_once(_chunk_key, content, _task_id):
        calls.append(content)
        return _result(content)

    asyncio.run(extractor._extract_with_splitting("source", source, extract_once))

    assert calls == [source]


def test_dense_pre_admission_respects_cancellation(monkeypatch):
    extractor = Extractor(None, pre_admission_split_mode="dense", dense_source_token_budget=5)
    monkeypatch.setattr(extractor_module, "has_canceled", lambda _task_id: True)

    async def extract_once(*_args):  # pragma: no cover - cancellation must win
        raise AssertionError("cancelled extraction reached the model")

    with pytest.raises(Exception, match="cancelled"):
        asyncio.run(extractor._extract_with_splitting("source", _dense_table(8), extract_once, task_id="cancelled"))


def test_dense_checkpoint_resume_and_profile_fingerprint_do_not_cross_reuse():
    source = _dense_table(12)
    checkpoints = {}
    first_calls = []

    async def save(key, payload):
        checkpoints[key] = payload
        return True

    async def first_extract(_chunk_key, content, _task_id):
        first_calls.append(content)
        return _result(content)

    legacy = Extractor(
        None,
        prompt_profile="legacy",
        pre_admission_split_mode="dense",
        dense_source_token_budget=12,
        extraction_checkpoints=checkpoints,
        save_extraction_checkpoint=save,
        extraction_checkpoint_fingerprint="profile:legacy|dense:12",
    )
    asyncio.run(legacy._extract_with_splitting("source", source, first_extract, checkpoint_scope="doc"))
    assert first_calls

    resumed_calls = []

    async def resumed_extract(_chunk_key, content, _task_id):
        resumed_calls.append(content)
        return _result(content)

    resumed = Extractor(
        None,
        prompt_profile="legacy",
        pre_admission_split_mode="dense",
        dense_source_token_budget=12,
        extraction_checkpoints=checkpoints,
        save_extraction_checkpoint=save,
        extraction_checkpoint_fingerprint="profile:legacy|dense:12",
    )
    asyncio.run(resumed._extract_with_splitting("source", source, resumed_extract, checkpoint_scope="doc"))
    assert resumed_calls == []

    compact_calls = []

    async def compact_extract(_chunk_key, content, _task_id):
        compact_calls.append(content)
        return _result(content)

    compact = Extractor(
        None,
        prompt_profile="compact",
        pre_admission_split_mode="dense",
        dense_source_token_budget=12,
        extraction_checkpoints=checkpoints,
        save_extraction_checkpoint=save,
        extraction_checkpoint_fingerprint="profile:compact|dense:12",
    )
    asyncio.run(compact._extract_with_splitting("source", source, compact_extract, checkpoint_scope="doc"))
    assert compact_calls


def test_dense_and_reactive_splitting_coexist_without_a_parent_call():
    source = _dense_table(20)
    calls = []
    extractor = Extractor(None, pre_admission_split_mode="dense", dense_source_token_budget=20)

    async def extract_once(_chunk_key, content, _task_id):
        calls.append(content)
        if len(calls) == 1:
            raise GraphRAGOutputTruncated("fake capped output", response_tokens=20, completion_cap=20)
        return _result(content)

    result = asyncio.run(extractor._extract_with_splitting("source", source, extract_once))

    assert source not in calls
    assert len(calls) > 2
    assert result[2] > 0


def test_deterministic_description_consolidation_is_lossless_for_nodes_and_edges():
    long_unicode = "漢字 café " * 1200
    extractor = Extractor(None, description_consolidation_mode="deterministic")
    description = f"first<SEP>{long_unicode}<SEP>first<SEP>{long_unicode}"

    merged = asyncio.run(extractor._handle_entity_relation_summary("ENTITY", description))
    assert merged == f"first<SEP>{long_unicode}"
    assert len(merged) > 512

    rows = []
    asyncio.run(
        extractor._merge_nodes(
            "ENTITY",
            [
                {"entity_type": "category", "description": description, "source_id": "one"},
                {"entity_type": "category", "description": "first", "source_id": "two"},
            ],
            rows,
        )
    )
    asyncio.run(
        extractor._merge_edges(
            "A",
            "B",
            [
                {"weight": 1, "description": description, "keywords": ["k"], "source_id": "one"},
                {"weight": 1, "description": "first", "keywords": ["k"], "source_id": "two"},
            ],
            rows,
        )
    )
    assert rows[0]["description"] == f"first<SEP>{long_unicode}"
    assert rows[1]["description"] == f"first<SEP>{long_unicode}"


def test_info_logs_do_not_embed_history_or_light_source_prefixes():
    source = Path("rag/llm/chat_model.py").read_text(encoding="utf-8")
    light_source = Path("rag/graphrag/light/graph_extractor.py").read_text(encoding="utf-8")

    assert 'logging.debug("[HISTORY]"' in source
    assert 'logging.info("[HISTORY]"' not in source
    assert 'logging.debug("[HISTORY STREAMLY]"' in source
    assert 'logging.info("[HISTORY STREAMLY]"' not in source
    assert "content[:25]" not in light_source
