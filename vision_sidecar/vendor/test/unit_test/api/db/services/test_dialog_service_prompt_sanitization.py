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
import types
import json

import pytest

from api.db.services import dialog_service


def _page_frame(image_id: str) -> dict:
    """Invariant 208: an untrimmed, unpadded 144-dpi page image (2 px per point, US Letter)."""
    return {"v": 1, "image_id": image_id, "scale": 2.0, "render": [1224, 1584], "rotate": 0, "crop": None, "pad": [0, 0]}


@pytest.mark.p2
def test_structural_prompt_selection_mode_prefers_contiguous_pages_over_single_region_outlier():
    chunks = [
        {"doc_id": "doc-1", "page_num": 5, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 5, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-5"},
        {"doc_id": "doc-1", "page_num": 6, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 18, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
    ]
    prior_chunks = [
        {"doc_id": "doc-1", "page_num": 5},
        {"doc_id": "doc-1", "page_num": 6},
    ]
    prior_weight = dialog_service._compute_prior_weight(chunks, prior_chunks)

    assert dialog_service._structural_prompt_selection_mode(
        chunks,
        max_chunks=4,
        symbol_sensitive_query=False,
        prior_chunks=prior_chunks,
        query_terms={"example", "house", "division"},
        prior_weight=prior_weight,
    ) == "factual"


@pytest.mark.p2
def test_expand_query_with_symbols_adds_symbol():
    # Domain-scoped since the symbol-map contract (invariant #43): None = OFF.
    result = dialog_service._expand_query_with_symbols("example of Sagittarius", domains={"astrology"})
    assert "♐" in result
    assert result.startswith("example of Sagittarius")
    unchanged = dialog_service._expand_query_with_symbols("example of Sagittarius")
    assert unchanged == "example of Sagittarius"


@pytest.mark.p2
def test_expand_query_with_symbols_adds_name_for_bare_symbol():
    result = dialog_service._expand_query_with_symbols("horoscope with ♐ rising", domains={"astrology"})
    assert "sagittarius" in result.lower() or "Sagittarius" in result


@pytest.mark.p2
def test_expand_query_with_symbols_no_duplicates():
    result = dialog_service._expand_query_with_symbols("Sagittarius ♐ chart")
    # Both are already present, no expansion should be appended
    tokens = result.split()
    assert tokens.count("♐") == 1


@pytest.mark.p2
def test_expand_query_with_symbols_empty_passthrough():
    assert dialog_service._expand_query_with_symbols("") == ""
    assert dialog_service._expand_query_with_symbols("hello world") == "hello world"


@pytest.mark.p2
def test_symbol_sensitive_expansion_requires_query_signal():
    chunks = [{"content_with_weight": "Ascendant in 19 degrees \u2648 and cusp XI in \u264f"}]

    assert dialog_service._needs_symbol_sensitive_expansion("What is this example about?", chunks) is False
    assert dialog_service._needs_symbol_sensitive_expansion("What symbol is shown for the ascendant?", chunks) is True


@pytest.mark.p2
def test_system_prompt_sanitizer_removes_exact_fallback_instruction():
    prompt_config = {
        "empty_response": "Sorry! No relevant content was found in the knowledge base!",
    }
    system_prompt = (
        "When information is available: Summarize the content to give a detailed answer. "
        "When the knowledge base contains related but not exact information, synthesize an answer from the available context.\n"
        "Only when no relevant information exists at all: Respond with \"The answer you are looking for is not found in the knowledge base!\"\n"
        "this is the knowledge base:\n"
        "{knowledge}\n"
    )

    sanitized = dialog_service._sanitize_system_prompt(system_prompt, prompt_config)

    assert "The answer you are looking for is not found in the knowledge base!" not in sanitized
    assert "synthesize an answer from the available context" in sanitized
    assert "this is the knowledge base:" in sanitized


@pytest.mark.p2
def test_resolve_dialog_model_config_prefers_llm_id_over_stale_tenant_llm_id(monkeypatch):
    dialog = types.SimpleNamespace(
        tenant_id="tenant-1",
        llm_id="gemini-2.5-pro___OpenAI-API@OpenAI-API-Compatible",
        tenant_llm_id=84,
    )

    monkeypatch.setattr(
        dialog_service.TenantLLMService,
        "llm_id2llm_type",
        lambda llm_id: "chat" if llm_id else None,
    )
    monkeypatch.setattr(
        dialog_service.TenantLLMService,
        "get_model_config",
        lambda tenant_id, llm_type, llm_name=None: {
            "id": 101,
            "llm_name": "gemini-2.5-pro___OpenAI-API",
            "llm_factory": "OpenAI-API-Compatible",
            "model_type": "chat",
        },
    )
    monkeypatch.setitem(
        dialog_service._resolve_dialog_model_config.__globals__,
        "get_model_config_by_id",
        lambda _tenant_id, _model_type, tenant_llm_id: {
            "id": int(tenant_llm_id),
            "llm_name": "openbmb/MiniCPM-V-2_6-int4___VLLM",
            "llm_factory": "VLLM",
            "model_type": "image2text",
        },
    )

    resolved = dialog_service._resolve_dialog_model_config(dialog)

    assert resolved["id"] == 101
    assert resolved["model_type"] == "chat"


@pytest.mark.p2
def test_resolve_dialog_model_config_prefers_tenant_llm_id_when_name_is_stale_but_type_matches(monkeypatch):
    dialog = types.SimpleNamespace(
        tenant_id="tenant-1",
        llm_id="old-chat-name@OpenAI",
        tenant_llm_id=84,
    )

    monkeypatch.setattr(
        dialog_service.TenantLLMService,
        "llm_id2llm_type",
        lambda llm_id: "chat" if llm_id else None,
    )
    monkeypatch.setattr(
        dialog_service.TenantLLMService,
        "get_model_config",
        lambda tenant_id, llm_type, llm_name=None: (_ for _ in ()).throw(LookupError("stale llm_id")),
    )
    monkeypatch.setitem(
        dialog_service._resolve_dialog_model_config.__globals__,
        "get_model_config_by_id",
        lambda _tenant_id, _model_type, tenant_llm_id: {
            "id": int(tenant_llm_id),
            "llm_name": "renamed-chat-runtime",
            "llm_factory": "OpenAI",
            "model_type": "chat",
        },
    )

    resolved = dialog_service._resolve_dialog_model_config(dialog)

    assert resolved["id"] == 84
    assert resolved["llm_name"] == "renamed-chat-runtime"


@pytest.mark.p2
def test_resolve_dialog_model_config_prefers_exact_llm_id_even_when_stale_tenant_llm_id_has_same_type(monkeypatch):
    dialog = types.SimpleNamespace(
        tenant_id="tenant-1",
        llm_id="gemini-2.5-pro___OpenAI-API@OpenAI-API-Compatible",
        tenant_llm_id=84,
    )
    monkeypatch.setattr(
        dialog_service.settings,
        "FACTORY_LLM_INFOS",
        [
            {"name": "OpenAI-API-Compatible", "llm": []},
            {"name": "VLLM", "llm": []},
        ],
        raising=False,
    )

    monkeypatch.setattr(
        dialog_service.TenantLLMService,
        "llm_id2llm_type",
        lambda llm_id: "image2text" if llm_id else None,
    )
    monkeypatch.setattr(
        dialog_service.TenantLLMService,
        "get_model_config",
        lambda tenant_id, llm_type, llm_name=None: {
            "id": 101,
            "llm_name": "gemini-2.5-pro___OpenAI-API",
            "llm_factory": "OpenAI-API-Compatible",
            "model_type": "image2text",
        },
    )
    monkeypatch.setitem(
        dialog_service._resolve_dialog_model_config.__globals__,
        "get_model_config_by_id",
        lambda _tenant_id, _model_type, tenant_llm_id: {
            "id": int(tenant_llm_id),
            "llm_name": "openbmb/MiniCPM-V-2_6-int4___VLLM",
            "llm_factory": "VLLM",
            "model_type": "image2text",
        },
    )

    resolved = dialog_service._resolve_dialog_model_config(dialog)

    assert resolved["id"] == 101
    assert resolved["llm_name"] == "gemini-2.5-pro___OpenAI-API"


@pytest.mark.p2
def test_resolve_dialog_model_config_ignores_tenant_llm_id_without_model_type(monkeypatch):
    dialog = types.SimpleNamespace(
        tenant_id="tenant-1",
        llm_id="chat-name@OpenAI",
        tenant_llm_id=84,
    )

    monkeypatch.setattr(
        dialog_service.TenantLLMService,
        "llm_id2llm_type",
        lambda llm_id: "chat" if llm_id else None,
    )
    monkeypatch.setattr(
        dialog_service.TenantLLMService,
        "get_model_config",
        lambda tenant_id, llm_type, llm_name=None: {
            "id": 101,
            "llm_name": "chat-name",
            "llm_factory": "OpenAI",
            "model_type": "chat",
        },
    )
    monkeypatch.setitem(
        dialog_service._resolve_dialog_model_config.__globals__,
        "get_model_config_by_id",
        lambda _tenant_id, _model_type, tenant_llm_id: {
            "id": int(tenant_llm_id),
            "llm_name": "chat-name",
            "llm_factory": "OpenAI",
        },
    )

    resolved = dialog_service._resolve_dialog_model_config(dialog)

    assert resolved["id"] == 101


@pytest.mark.asyncio
@pytest.mark.p2
async def test_async_multimodal_chat_uses_message_transport_for_chat_models():
    class StubModel:
        def __init__(self):
            self.model_config = {
                "llm_name": "gemini-2.5-pro",
                "llm_factory": "Gemini",
                "model_type": "chat",
            }
            self.calls = []

        async def async_chat(self, system, history, gen_conf, **kwargs):
            self.calls.append((system, history, gen_conf, kwargs))
            return "ok"

    mdl = StubModel()
    history = [{"role": "user", "content": "Read the relevant passage."}]

    result = await dialog_service._async_multimodal_chat(
        mdl,
        "system prompt",
        history,
        {"temperature": 0},
        ["data:image/png;base64,AAAA"],
    )

    assert result == "ok"
    assert len(mdl.calls) == 1
    system, sent_history, _gen_conf, kwargs = mdl.calls[0]
    assert system == "system prompt"
    assert kwargs == {}
    assert isinstance(sent_history[-1]["content"], list)
    assert any("inline_data" in block for block in sent_history[-1]["content"])


@pytest.mark.asyncio
@pytest.mark.p2
async def test_async_multimodal_chat_uses_chat_message_images_for_openai_compatible_image_models():
    class StubModel:
        def __init__(self):
            self.model_config = {
                "llm_name": "qwen2-vl",
                "llm_factory": "OpenAI-API-Compatible",
                "model_type": "image2text",
            }
            self.calls = []

        async def async_chat(self, system, history, gen_conf, **kwargs):
            self.calls.append((system, history, gen_conf, kwargs))
            return "ok"

    mdl = StubModel()
    history = [{"role": "user", "content": "Read the relevant passage."}]

    result = await dialog_service._async_multimodal_chat(
        mdl,
        "system prompt",
        history,
        {"temperature": 0},
        ["data:image/png;base64,AAAA"],
    )

    assert result == "ok"
    assert len(mdl.calls) == 1
    _system, sent_history, _gen_conf, kwargs = mdl.calls[0]
    assert kwargs == {}
    assert isinstance(sent_history[-1]["content"], list)
    assert any(
        "inline_data" in block or block.get("type") == "image_url"
        for block in sent_history[-1]["content"]
    )


@pytest.mark.asyncio
@pytest.mark.p2
async def test_async_multimodal_chat_prefers_chat_transport_when_dialog_llm_type_is_chat():
    class StubModel:
        def __init__(self):
            self.model_config = {
                "llm_name": "gemini-2.5-pro___OpenAI-API",
                "llm_factory": "OpenAI-API-Compatible",
                "model_type": "",
            }
            self.calls = []

        async def async_chat(self, system, history, gen_conf, **kwargs):
            self.calls.append((system, history, gen_conf, kwargs))
            return "ok"

    mdl = StubModel()
    history = [{"role": "user", "content": "Read the relevant passage."}]

    result = await dialog_service._async_multimodal_chat(
        mdl,
        "system prompt",
        history,
        {"temperature": 0},
        ["data:image/png;base64,AAAA"],
        llm_type="chat",
    )

    assert result == "ok"
    assert len(mdl.calls) == 1
    _system, sent_history, _gen_conf, kwargs = mdl.calls[0]
    assert kwargs == {}
    assert isinstance(sent_history[-1]["content"], list)


@pytest.mark.asyncio
@pytest.mark.p2
async def test_async_multimodal_chat_does_not_let_image_kwarg_adapters_mutate_history():
    class MutatingImageKwargModel:
        def __init__(self):
            self.model_config = {
                "llm_name": "local-vision",
                "llm_factory": "Ollama",
                "model_type": "image2text",
            }

        async def async_chat(self, system, history, gen_conf, **kwargs):
            history.insert(0, {"role": "system", "content": system})
            history[-1]["content"] = {"mutated_with": list(kwargs.get("images") or [])}
            return "ok"

    mdl = MutatingImageKwargModel()
    history = [{"role": "user", "content": "Extract the relevant visible evidence."}]

    result = await dialog_service._async_multimodal_chat(
        mdl,
        "system prompt",
        history,
        {"temperature": 0},
        ["data:image/png;base64,AAAA"],
    )

    assert result == "ok"
    assert history == [{"role": "user", "content": "Extract the relevant visible evidence."}]


# Grounding request timeout (w2a/paid/grounding_timeout_design.md, RC-24): one wall-clock
# wait on the whole grounder call, on both transports.
_CHAT_TRANSPORT = {"llm_name": "qwen-vl", "llm_factory": "OpenAI", "model_type": "chat"}
_IMAGES_TRANSPORT = {"llm_name": "local-vision", "llm_factory": "Ollama", "model_type": "image2text"}


class _TimedGrounder:
    """Answers "ok" after `reply_after` seconds; `None` stalls (bounded at 3 s, so code without the timeout fails
    these pins instead of hanging the run, answering "late")."""

    def __init__(self, model_config, reply_after=None):
        self.model_config = model_config
        self.reply_after = reply_after
        self.calls = []
        self.cancelled = False

    async def async_chat(self, system, history, gen_conf, **kwargs):
        import asyncio

        self.calls.append(kwargs)
        try:
            if self.reply_after is None:
                await asyncio.sleep(3)
                return "late"
            await asyncio.sleep(self.reply_after)
            return "ok"
        except asyncio.CancelledError:
            self.cancelled = True
            raise


async def _timed_multimodal_chat(mdl, **kwargs):
    return await dialog_service._async_multimodal_chat(
        mdl,
        "system prompt",
        [{"role": "user", "content": "Extract the relevant visible evidence."}],
        {"temperature": 0},
        ["data:image/png;base64,AAAA"],
        **kwargs,
    )


@pytest.mark.asyncio
@pytest.mark.p2
@pytest.mark.parametrize("model_config, images_kwarg", [(_CHAT_TRANSPORT, False), (_IMAGES_TRANSPORT, True)],
                         ids=["chat_transport", "images_transport"])
async def test_async_multimodal_chat_times_out_a_stalled_grounder(model_config, images_kwarg, caplog):
    import logging
    import time

    from api.db.services.vision_pipeline import GROUNDING_TIMEOUT_ERROR_PREFIX

    mdl = _TimedGrounder(model_config)
    started = time.monotonic()
    with caplog.at_level(logging.WARNING):
        result = await _timed_multimodal_chat(mdl, timeout_seconds=0.1)
    elapsed = time.monotonic() - started

    assert GROUNDING_TIMEOUT_ERROR_PREFIX == "**ERROR**: grounding request timed out after "
    assert result == "**ERROR**: grounding request timed out after 0.1s"
    assert 0.1 <= elapsed < 1.0
    assert mdl.cancelled
    assert ("images" in mdl.calls[0]) is images_kwarg
    assert any(r.levelno == logging.WARNING and "Grounding request timed out after 0.1s" in r.getMessage()
               for r in caplog.records)


@pytest.mark.asyncio
@pytest.mark.p2
async def test_async_multimodal_chat_returns_a_reply_inside_the_timeout_unchanged():
    mdl = _TimedGrounder(_IMAGES_TRANSPORT, reply_after=0)
    assert await _timed_multimodal_chat(mdl, timeout_seconds=5) == "ok"
    assert not mdl.cancelled


@pytest.mark.asyncio
@pytest.mark.p2
async def test_async_multimodal_chat_without_timeout_waits_for_a_slow_reply():
    mdl = _TimedGrounder(_IMAGES_TRANSPORT, reply_after=0.3)
    assert await _timed_multimodal_chat(mdl, timeout_seconds=None) == "ok"
    assert not mdl.cancelled


@pytest.mark.asyncio
@pytest.mark.p2
async def test_async_multimodal_chat_propagates_an_outside_cancellation():
    import asyncio

    mdl = _TimedGrounder(_IMAGES_TRANSPORT)
    task = asyncio.ensure_future(_timed_multimodal_chat(mdl, timeout_seconds=30))
    while not mdl.calls:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert mdl.cancelled


@pytest.mark.asyncio
@pytest.mark.p2
async def test_async_multimodal_chat_does_not_convert_a_timeout_error_raised_inside_the_call():
    class _RaisingGrounder:
        model_config = _IMAGES_TRANSPORT

        async def async_chat(self, system, history, gen_conf, **kwargs):
            raise TimeoutError("raised by the model client")

    with pytest.raises(TimeoutError, match="raised by the model client"):
        await _timed_multimodal_chat(_RaisingGrounder(), timeout_seconds=600)


@pytest.mark.p2
def test_top_visual_hits_for_expansion_prefers_region_over_page():
    chunks = [
        {
            "doc_id": "doc-1",
            "page_num": 5,
            "image_id": "page-img",
            "vision_scope": "page",
            "vision_hit": True,
            "source_branch": "vision+text",
        },
        {
            "doc_id": "doc-1",
            "page_num": 5,
            "image_id": "region-img",
            "vision_scope": "region",
            "vision_hit": True,
            "source_branch": "vision+text",
        },
    ]

    selected = dialog_service._top_visual_hits_for_expansion(chunks, limit=2)

    assert len(selected) == 1
    assert selected[0]["image_id"] == "region-img"


@pytest.mark.p2
def test_top_visual_hits_handles_list_page_numbers():
    chunks = [
        {
            "doc_id": "doc-1",
            "page_num": [5],
            "image_id": "page-img",
            "vision_scope": "page",
            "vision_hit": True,
            "source_branch": "vision+text",
        },
        {
            "doc_id": "doc-1",
            "page_num": [5],
            "image_id": "region-img",
            "vision_scope": "region",
            "vision_hit": True,
            "source_branch": "vision+text",
        },
    ]

    selected = dialog_service._top_visual_hits_for_expansion(chunks, limit=2)

    assert len(selected) == 1
    assert selected[0]["image_id"] == "region-img"


@pytest.mark.p2
def test_top_visual_hits_expand_from_top_fused_order():
    chunks = [
        {"doc_id": "doc-1", "page_num": 5, "image_id": "img-5", "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 6, "image_id": "img-6", "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 17, "image_id": "img-17", "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 3, "image_id": "img-3", "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
    ]

    selected = dialog_service._top_visual_hits_for_expansion(chunks, limit=2)

    assert [chunk["page_num"] for chunk in selected] == [5, 6]


@pytest.mark.p2
def test_ranked_prompt_selection_preserves_fused_order_when_no_structural_mode_applies():
    chunks = [
        {"doc_id": "doc-1", "page_num": 12, "content_with_weight": "First", "source_branch": "vision+text", "vision_hit": True},
        {"doc_id": "doc-2", "page_num": 6, "content_with_weight": "Second", "source_branch": "vision+text", "vision_hit": True},
        {"doc_id": "doc-3", "page_num": 17, "content_with_weight": "Third", "source_branch": "vision+text", "vision_hit": True},
    ]

    selected, selection_mode = dialog_service._select_prompt_evidence(
        chunks,
        symbol_sensitive_query=False,
        max_chunks=3,
    )

    assert selection_mode == "ranked"
    assert [chunk["page_num"] for chunk in selected] == [12, 6, 17]


@pytest.mark.p2
def test_child_collapse_stays_off_for_top_vision_backed_chunks():
    chunks = [
        {"page_num": 5, "image_id": "img-5", "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"page_num": 6, "image_id": "img-6", "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"page_num": 17, "image_id": "img-17", "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"page_num": 3, "image_id": "img-3", "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
    ]

    should_collapse = dialog_service._should_collapse_children_to_parents(
        chunks,
        prefer_vision_regions=False,
    )

    assert should_collapse is False


@pytest.mark.p2
def test_retrieval_prefers_visual_expansion_for_top_visual_hits():
    chunks = [
        {"doc_id": "doc-1", "page_num": 5, "image_id": "img-1", "vision_scope": "page", "vision_hit": True},
        {"doc_id": "doc-1", "page_num": 5, "content_with_weight": "related text only"},
    ]

    assert dialog_service._retrieval_prefers_visual_expansion(chunks) is True


@pytest.mark.p2
def test_top_visual_hits_use_attached_region_for_expansion():
    chunks = [
        {
            "doc_id": "doc-1",
            "page_num": 5,
            "image_id": "page-img",
            "expansion_image_id": "region-img",
            "expansion_scope": "region",
            "vision_scope": "page",
            "vision_hit": True,
            "source_branch": "vision+text",
        },
    ]

    selected = dialog_service._top_visual_hits_for_expansion(chunks, limit=2, prefer_attached_regions=True)

    assert len(selected) == 1
    assert dialog_service._visual_hit_key(selected[0], prefer_attached_region=True) == ("region", "doc-1", 5, "region-img")


@pytest.mark.p2
def test_top_visual_hits_keep_page_winner_for_non_visual_queries():
    chunks = [
        {
            "doc_id": "doc-1",
            "page_num": 5,
            "image_id": "page-img",
            "expansion_image_id": "region-img",
            "expansion_scope": "region",
            "vision_scope": "page",
            "vision_hit": True,
            "source_branch": "vision+text",
        },
    ]

    selected = dialog_service._top_visual_hits_for_expansion(chunks, limit=2, prefer_attached_regions=False)

    assert len(selected) == 1
    assert dialog_service._visual_hit_key(selected[0], prefer_attached_region=False) == ("page", "doc-1", 5)


@pytest.mark.p2
def test_visual_expansion_prefers_attached_regions_from_selected_chunks():
    chunks = [
        {"doc_id": "doc-1", "page_num": 20, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-20"},
        {"doc_id": "doc-1", "page_num": 20, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text", "image_id": "page-20"},
        {"doc_id": "doc-1", "page_num": 21, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-21"},
        {"doc_id": "doc-1", "page_num": 21, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text", "image_id": "page-21"},
        {"doc_id": "doc-1", "page_num": 23, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-23"},
    ]

    selected = dialog_service._top_visual_hits_for_expansion(
        chunks,
        limit=3,
        prefer_attached_regions=True,
    )

    assert [(chunk["page_num"], chunk["vision_scope"]) for chunk in selected] == [
        (20, "region"),
        (21, "region"),
        (23, "region"),
    ]


@pytest.mark.p2
def test_passage_extraction_query_detection():
    assert dialog_service._is_passage_extraction_query("can you expand the full text for this example?") is True
    assert dialog_service._is_passage_extraction_query("please quote the exact passage about Bagdad") is True
    assert dialog_service._is_passage_extraction_query("can you extract the exaple text?") is True
    assert dialog_service._is_passage_extraction_query("please extract the example paragraph") is True
    assert dialog_service._is_passage_extraction_query("can you cite the according paragraph please?") is True
    assert dialog_service._is_passage_extraction_query("extract thge according text please") is True
    assert dialog_service._is_passage_extraction_query("is there a example for ecliptical house division, calculated on Bagdad?") is False


@pytest.mark.p2
def test_structural_prompt_selection_mode_detects_diverse_visual_results():
    # Four region pages with rank-weighted mass [1, 0.5, 0.333, 0.25] give
    # perplexity ≈ 3.46 — above the > 3.0 effective-pages gate that catalog
    # mode requires. Three equally ranked region pages would only reach 2.71
    # (intentionally below the gate, since one peak with a diffuse tail can
    # easily land in the 2.x band without being real enumeration).
    chunks = [
        {"doc_id": "doc-1", "page_num": 25, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-25"},
        {"doc_id": "doc-1", "page_num": 28, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-28"},
        {"doc_id": "doc-1", "page_num": 31, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-31"},
        {"doc_id": "doc-1", "page_num": 34, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-34"},
    ]

    assert dialog_service._structural_prompt_selection_mode(
        chunks,
        max_chunks=4,
        symbol_sensitive_query=False,
        query_terms={"figures", "spherical", "division"},
    ) == "catalog"


@pytest.mark.p2
def test_structural_prompt_selection_mode_keeps_dense_text_qa_out_of_catalog():
    chunks = [
        {"doc_id": "doc-1", "page_num": 142, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 142, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-142"},
        {"doc_id": "doc-1", "page_num": 142, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-142b"},
        {"doc_id": "doc-2", "page_num": 72, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-72"},
    ]

    assert dialog_service._structural_prompt_selection_mode(
        chunks,
        max_chunks=4,
        symbol_sensitive_query=False,
        query_terms={"accupuncture", "points", "used", "nausea"},
    ) == "ranked"


@pytest.mark.p2
def test_structural_prompt_selection_mode_blocks_catalog_on_followup_continuation():
    # Same chunk shape as the "detects_diverse_visual_results" case — it would
    # normally trigger catalog — but the planner has already classified this
    # turn as a continuation (local_expand), so catalog enumeration is the
    # wrong mode. Expect a demotion to ranked.
    chunks = [
        {"doc_id": "doc-1", "page_num": 25, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-25"},
        {"doc_id": "doc-1", "page_num": 28, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-28"},
        {"doc_id": "doc-1", "page_num": 31, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-31"},
        {"doc_id": "doc-1", "page_num": 34, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-34"},
    ]

    for mode in ("local_expand", "label_resolve", "compare", "reuse"):
        assert dialog_service._structural_prompt_selection_mode(
            chunks,
            max_chunks=4,
            symbol_sensitive_query=False,
            query_terms={"figures", "spherical", "division"},
            follow_up_mode=mode,
        ) == "ranked", f"catalog must be blocked on follow_up_mode={mode}"

    # Sanity: the same shape with fresh / unset still reaches catalog.
    assert dialog_service._structural_prompt_selection_mode(
        chunks,
        max_chunks=4,
        symbol_sensitive_query=False,
        query_terms={"figures", "spherical", "division"},
        follow_up_mode="fresh",
    ) == "catalog"


@pytest.mark.p2
def test_local_expand_with_pinned_prior_chunks_uses_pin_plus_fresh_gate():
    from api.db.services.follow_up import FollowUpPlan
    from api.db.services.vision_toggles import VisionToggleState

    gate, reason, resolved, unresolved = dialog_service._compute_retrieval_gate(
        toggle_state=VisionToggleState(
            grounding_enabled=True,
            text_rerank_enabled=False,
            vision_rerank_enabled=False,
            refine_multiturn_enabled=True,
            conversation_memory_enabled=True,
            faithfulness_check_enabled=True,
        ),
        follow_up_plan=FollowUpPlan(
            mode="local_expand",
            rewrite_query="do you have more on herbs?",
            skip_retrieval=False,
            pin_prior=True,
            carry_prior_to_prompt=True,
            hard_doc_ids=(),
            soft_doc_ids=(),
            must_include_chunk_ids=("ck-herbs",),
            must_include_image_ids=(),
            artifact_refs=(),
            need_multimodal=False,
            reason="continuation",
        ),
        pinned_prior_chunks=[{"chunk_id": "ck-herbs", "content_with_weight": "prior herb evidence"}],
        prior_ledger=None,
    )

    assert gate == "pin_plus_fresh"
    assert reason == "local_expand_prior_evidence"
    assert resolved == []
    assert unresolved == []


@pytest.mark.p2
def test_sparse_spread_catalog_signal_fires_when_mean_cosine_below_threshold(monkeypatch):
    from api.db.services import vision_pipeline

    monkeypatch.setattr(vision_pipeline, "_mean_pairwise_sparse_cosine", lambda _window: 0.12)
    chunks = [
        {"doc_id": "doc-1", "page_num": 25, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-25",
         "content_with_weight": "Figure 1 Aries chart"},
        {"doc_id": "doc-1", "page_num": 28, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-28",
         "content_with_weight": "Figure 2 Lunar eclipse diagram"},
        {"doc_id": "doc-1", "page_num": 31, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-31",
         "content_with_weight": "Figure 3 Mercury retrograde table"},
    ]

    assert dialog_service._structural_prompt_selection_mode(
        chunks,
        max_chunks=4,
        symbol_sensitive_query=False,
        query_terms={"figures", "examples"},
    ) == "catalog"


@pytest.mark.p2
def test_sparse_spread_keeps_topic_coherent_chunks_out_of_catalog(monkeypatch):
    from api.db.services import vision_pipeline

    monkeypatch.setattr(vision_pipeline, "_mean_pairwise_sparse_cosine", lambda _window: 0.45)
    chunks = [
        {"doc_id": "doc-1", "page_num": 142, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-142a",
         "content_with_weight": "P6 Neiguan acupuncture for nausea"},
        {"doc_id": "doc-1", "page_num": 142, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-142b",
         "content_with_weight": "PC6 Pericardium needling for nausea"},
        {"doc_id": "doc-2", "page_num": 72, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-72",
         "content_with_weight": "Pericardium 6 Neiguan for nausea and vomiting"},
        {"doc_id": "doc-2", "page_num": 73, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-73",
         "content_with_weight": "Neiguan electroacupuncture postoperative nausea"},
    ]

    assert dialog_service._structural_prompt_selection_mode(
        chunks,
        max_chunks=4,
        symbol_sensitive_query=False,
        query_terms={"acupuncture", "points", "nausea"},
    ) == "ranked"


@pytest.mark.p2
def test_sparse_spread_still_requires_minimum_source_pages(monkeypatch):
    from api.db.services import vision_pipeline

    monkeypatch.setattr(vision_pipeline, "_mean_pairwise_sparse_cosine", lambda _window: 0.05)
    chunks = [
        {"doc_id": "doc-1", "page_num": 142, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-142",
         "content_with_weight": "Single region page only"},
        {"doc_id": "doc-1", "page_num": 142, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text",
         "content_with_weight": "Same page, page-scope"},
    ]

    assert dialog_service._structural_prompt_selection_mode(
        chunks,
        max_chunks=4,
        symbol_sensitive_query=False,
        query_terms={"anything"},
    ) == "ranked"


@pytest.mark.p2
def test_prior_reference_chunks_are_returned_as_raw_chunks():
    prior_reference = {
        "chunks": [
            {"doc_id": "doc-1", "page_num": 5, "content_with_weight": "Bagdad example"},
            {"doc_id": "doc-1", "page_num": 6, "content_with_weight": "Bagdad continuation"},
        ]
    }

    chunks = dialog_service._prior_reference_chunks(prior_reference)

    assert [chunk["page_num"] for chunk in chunks] == [5, 6]
    chunks[0]["page_num"] = 99
    assert prior_reference["chunks"][0]["page_num"] == 5


@pytest.mark.p2
def test_anchored_doc_ids_respect_current_doc_scope():
    prior_chunks = [
        {"doc_id": "doc-1", "page_num": 25},
        {"doc_id": "doc-2", "page_num": 8},
    ]

    anchored = dialog_service._anchored_doc_ids(prior_chunks, ["doc-2", "doc-3"])

    assert anchored == ["doc-2"]


@pytest.mark.p2
def test_fuse_retrieval_chunks_boosts_anchored_neighborhood_pages():
    global_chunks = [
        {"doc_id": "doc-1", "page_num": 9, "chunk_id": "g9"},
        {"doc_id": "doc-1", "page_num": 4, "chunk_id": "g4"},
        {"doc_id": "doc-1", "page_num": 20, "chunk_id": "g20"},
        {"doc_id": "doc-1", "page_num": 23, "chunk_id": "g23"},
    ]
    anchored_chunks = [
        {"doc_id": "doc-1", "page_num": 23, "chunk_id": "a23"},
        {"doc_id": "doc-1", "page_num": 25, "chunk_id": "a25"},
        {"doc_id": "doc-1", "page_num": 27, "chunk_id": "a27"},
    ]
    prior_chunks = [
        {"doc_id": "doc-1", "page_num": 25},
        {"doc_id": "doc-1", "page_num": 28},
    ]

    fused = dialog_service._fuse_retrieval_chunks(
        global_chunks,
        anchored_chunks,
        prior_chunks=prior_chunks,
    )

    fused_pages = [chunk["page_num"] for chunk in fused[:4]]
    assert 23 in fused_pages
    assert 25 in fused_pages
    assert fused_pages.index(23) < fused_pages.index(9)


@pytest.mark.p2
def test_section_page_cluster_from_payloads_prefers_shared_heading_pages():
    chunks = [
        {
            "doc_id": "doc-1",
            "page_num": 21,
            "chunk_id": "c21",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["s21"],
        },
        {
            "doc_id": "doc-1",
            "page_num": 23,
            "chunk_id": "c23",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["s23"],
        },
        {
            "doc_id": "doc-1",
            "page_num": 25,
            "chunk_id": "c25",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["s25"],
        },
        {
            "doc_id": "doc-1",
            "page_num": 5,
            "chunk_id": "c5",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["s5"],
        },
    ]
    payloads = {
        "s21": {
            "source_blocks_json": json.dumps(
                [
                    {"text": "5.2 CAMPANUS", "layout": "section_header", "positions": [[21, 0, 0, 100, 20]]}
                ]
            )
        },
        "s23": {
            "source_blocks_json": json.dumps(
                [
                    {"text": "5.3 HALY ABENRAGEL", "layout": "section_header", "positions": [[23, 0, 0, 100, 20]]},
                    {"text": "5 Spherical House Systems", "layout": "title", "positions": [[23, 0, 20, 100, 40]]},
                ]
            )
        },
        "s25": {
            "source_blocks_json": json.dumps(
                [
                    {"text": "5.4 REGIOMONTANUS", "layout": "section_header", "positions": [[25, 0, 0, 100, 20]]},
                    {"text": "5 Spherical House Systems", "layout": "title", "positions": [[25, 0, 20, 100, 40]]},
                ]
            )
        },
        "s5": {
            "source_blocks_json": json.dumps(
                [
                    {"text": "Ecliptical house divisions", "layout": "title", "positions": [[5, 0, 0, 100, 20]]}
                ]
            )
        },
    }

    pages = dialog_service._section_page_cluster_from_payloads(
        chunks,
        payloads,
        query_terms={"spherical", "systems"},
        max_chunks=4,
    )

    assert pages == [("doc-1", 23), ("doc-1", 25)]


@pytest.mark.p2
def test_select_prompt_evidence_uses_section_pages_when_available():
    chunks = [
        {"doc_id": "doc-1", "page_num": 5, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 21, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 23, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 25, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
    ]

    selected, selection_mode = dialog_service._select_prompt_evidence(
        chunks,
        symbol_sensitive_query=False,
        max_chunks=2,
        section_pages=[("doc-1", 23), ("doc-1", 25)],
    )

    assert selection_mode == "ranked"
    assert [(chunk["doc_id"], chunk["page_num"]) for chunk in selected] == [
        ("doc-1", 23),
        ("doc-1", 25),
    ]


@pytest.mark.p2
def test_select_prompt_evidence_prefers_contiguous_factual_pages():
    chunks = [
        {"doc_id": "doc-1", "page_num": 5, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 6, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 17, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 18, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
    ]
    prior_chunks = [
        {"doc_id": "doc-1", "page_num": 5},
        {"doc_id": "doc-1", "page_num": 6},
    ]
    prior_weight = dialog_service._compute_prior_weight(chunks[:2], prior_chunks)

    selected, selection_mode = dialog_service._select_prompt_evidence(
        chunks,
        symbol_sensitive_query=False,
        max_chunks=4,
        prior_chunks=prior_chunks,
        query_terms={"example", "house", "division"},
        prior_weight=prior_weight,
    )

    assert selection_mode == "factual"
    assert [chunk["page_num"] for chunk in selected] == [5, 6]


@pytest.mark.p2
def test_select_prompt_evidence_prefers_regions_for_symbol_sensitive_queries():
    chunks = [
        {"doc_id": "doc-1", "page_num": 5, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text", "image_id": "page-img"},
        {"doc_id": "doc-1", "page_num": 5, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-img"},
        {"doc_id": "doc-1", "page_num": 6, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text", "image_id": "page-6"},
    ]

    selected, selection_mode = dialog_service._select_prompt_evidence(
        chunks,
        symbol_sensitive_query=True,
        max_chunks=4,
    )

    assert selection_mode == "visual"
    assert [(chunk["page_num"], chunk["vision_scope"]) for chunk in selected[:2]] == [(5, "region"), (5, "page")]


@pytest.mark.p2
def test_select_prompt_evidence_falls_back_to_ranked_chunks_when_results_are_not_structural_cluster():
    chunks = [
        {"doc_id": "doc-1", "page_num": 12, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-2", "page_num": 4, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-3", "page_num": 9, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
    ]

    selected, selection_mode = dialog_service._select_prompt_evidence(
        chunks,
        symbol_sensitive_query=False,
        max_chunks=2,
    )

    assert selection_mode == "ranked"
    assert [(chunk["doc_id"], chunk["page_num"]) for chunk in selected] == [("doc-1", 12), ("doc-2", 4)]


@pytest.mark.p2
def test_select_prompt_evidence_keeps_fresh_ranked_query_in_retrieval_order():
    chunks = [
        {
            "doc_id": "doc-1",
            "page_num": 142,
            "vision_scope": "page",
            "vision_hit": True,
            "source_branch": "vision+text",
            "image_id": "page-142",
            "content_with_weight": "Acupuncture points for arthritis and rheumatoid arthritis.",
        },
        {
            "doc_id": "doc-1",
            "page_num": 142,
            "vision_scope": "region",
            "vision_hit": True,
            "source_branch": "vision+text",
            "image_id": "region-142",
            "content_with_weight": "",
        },
        {
            "doc_id": "doc-1",
            "page_num": 142,
            "vision_scope": "region",
            "vision_hit": True,
            "source_branch": "vision+text",
            "image_id": "region-142b",
            "content_with_weight": "",
        },
        {
            "doc_id": "doc-2",
            "page_num": 72,
            "vision_scope": "region",
            "vision_hit": True,
            "source_branch": "vision+text",
            "image_id": "region-72",
            "content_with_weight": "",
        },
        {
            "doc_id": "doc-1",
            "page_num": 141,
            "vision_scope": "region",
            "vision_hit": True,
            "source_branch": "vision+text",
            "image_id": "region-141",
            "content_with_weight": "Acupuncture points for osteoarthritis.",
        },
    ]

    selected, selection_mode = dialog_service._select_prompt_evidence(
        chunks,
        symbol_sensitive_query=False,
        max_chunks=3,
        query_terms={"accupuncture", "points", "used", "nausea"},
    )

    assert selection_mode == "ranked"
    assert [chunk["page_num"] for chunk in selected] == [142, 142, 142]


@pytest.mark.p2
def test_topic_page_cluster_prefers_dense_local_catalog_pages():
    chunks = [
        {"doc_id": "doc-1", "page_num": 28, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 20, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 25, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 23, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 10, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 29, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 33, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 1, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 22, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
        {"doc_id": "doc-1", "page_num": 27, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
    ]

    preferred_pages = dialog_service._topic_page_cluster(chunks, max_chunks=4)

    assert ("doc-1", 23) in preferred_pages
    assert ("doc-1", 25) in preferred_pages
    assert all(page >= 20 for _, page in preferred_pages[:4])


@pytest.mark.p2
def test_select_prompt_evidence_keeps_competing_cluster_for_broadening_follow_up():
    chunks = [
        {"doc_id": "doc-1", "page_num": 5, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text", "image_id": "img-5", "content_with_weight": "Example ecliptical house division"},
        {"doc_id": "doc-1", "page_num": 4, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "img-4", "content_with_weight": "Figure for ecliptical house division"},
        {"doc_id": "doc-1", "page_num": 3, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text", "image_id": "img-3", "content_with_weight": "Baghdad example"},
        {"doc_id": "doc-1", "page_num": 23, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text", "image_id": "img-23", "content_with_weight": "Figure 3: spherical house division"},
        {"doc_id": "doc-1", "page_num": 25, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text", "image_id": "img-25", "content_with_weight": "Figure 4: spherical house division example"},
        {"doc_id": "doc-1", "page_num": 27, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text", "image_id": "img-27", "content_with_weight": "Figure 5: spherical house division comparison"},
        {"doc_id": "doc-1", "page_num": 28, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "img-28", "content_with_weight": "Comparison table for spherical house division"},
    ]
    prior_chunks = [
        {"doc_id": "doc-1", "page_num": 4, "vision_scope": "page"},
        {"doc_id": "doc-1", "page_num": 5, "vision_scope": "page"},
    ]
    prior_weight = dialog_service._compute_prior_weight(chunks, prior_chunks)

    selected, selection_mode = dialog_service._select_prompt_evidence(
        chunks,
        symbol_sensitive_query=False,
        max_chunks=3,
        prior_chunks=prior_chunks,
        query_terms={"spherical", "house", "division"},
        prior_weight=prior_weight,
    )

    selected_pages = [chunk["page_num"] for chunk in selected]
    assert selection_mode != "factual"
    assert any(page in selected_pages for page in (23, 25, 27, 28))
    assert len(selected_pages) == 3


@pytest.mark.p2
def test_select_prompt_evidence_normalizes_string_page_numbers_for_cluster_membership():
    chunks = [
        {"doc_id": "doc-1", "page_num": "5", "vision_scope": "page", "vision_hit": True, "content_with_weight": "Example ecliptical house division"},
        {"doc_id": "doc-1", "page_num": "4", "vision_scope": "region", "vision_hit": True, "content_with_weight": "Figure for ecliptical house division"},
        {"doc_id": "doc-1", "page_num": "23", "vision_scope": "page", "vision_hit": True, "content_with_weight": "Figure 3: spherical house division"},
        {"doc_id": "doc-1", "page_num": "25", "vision_scope": "page", "vision_hit": True, "content_with_weight": "Figure 4: spherical house division example"},
        {"doc_id": "doc-1", "page_num": "27", "vision_scope": "page", "vision_hit": True, "content_with_weight": "Figure 5: spherical house division comparison"},
    ]
    prior_chunks = [
        {"doc_id": "doc-1", "page_num": "4"},
        {"doc_id": "doc-1", "page_num": "5"},
    ]

    selected, _selection_mode = dialog_service._select_prompt_evidence(
        chunks,
        symbol_sensitive_query=False,
        max_chunks=3,
        prior_chunks=prior_chunks,
        query_terms={"spherical", "house", "division"},
        prior_weight=dialog_service._compute_prior_weight(chunks, prior_chunks),
    )

    selected_pages = [chunk["page_num"] for chunk in selected]
    assert any(page in selected_pages for page in ("23", "25", "27"))


@pytest.mark.p2
def test_assess_prompt_evidence_flags_low_coverage_for_missed_competitor_cluster():
    candidate_chunks = [
        {"doc_id": "doc-1", "page_num": 5, "content_with_weight": "Example ecliptical house division"},
        {"doc_id": "doc-1", "page_num": 4, "content_with_weight": "Figure for ecliptical house division"},
        {"doc_id": "doc-1", "page_num": 23, "content_with_weight": "Figure 3: spherical house division"},
        {"doc_id": "doc-1", "page_num": 25, "content_with_weight": "Figure 4: spherical house division example"},
    ]
    selected = candidate_chunks[:2]

    assessment = dialog_service._assess_prompt_evidence(
        selected,
        candidate_chunks,
        query_terms={"spherical", "house", "division"},
        max_chunks=3,
    )

    assert not assessment.sufficient
    assert assessment.coverage < 0.45


@pytest.mark.p2
def test_select_prompt_evidence_return_diagnostics_exposes_cluster_support():
    chunks = [
        {"doc_id": "doc-1", "page_num": 5, "vision_scope": "page", "vision_hit": True, "content_with_weight": "Example ecliptical house division"},
        {"doc_id": "doc-1", "page_num": 4, "vision_scope": "region", "vision_hit": True, "content_with_weight": "Figure for ecliptical house division"},
        {"doc_id": "doc-1", "page_num": 23, "vision_scope": "page", "vision_hit": True, "content_with_weight": "Figure 3: spherical house division"},
        {"doc_id": "doc-1", "page_num": 25, "vision_scope": "page", "vision_hit": True, "content_with_weight": "Figure 4: spherical house division example"},
    ]
    prior_chunks = [{"doc_id": "doc-1", "page_num": 4}, {"doc_id": "doc-1", "page_num": 5}]

    _selected, selection_mode, diagnostics = dialog_service._select_prompt_evidence(
        chunks,
        symbol_sensitive_query=False,
        max_chunks=3,
        prior_chunks=prior_chunks,
        query_terms={"spherical", "house", "division"},
        prior_weight=dialog_service._compute_prior_weight(chunks, prior_chunks),
        return_diagnostics=True,
    )

    assert selection_mode in {"ranked", "catalog"}
    assert diagnostics.cluster_analysis.primary_support > 0
    assert diagnostics.evidence_assessment.available_support >= diagnostics.evidence_assessment.selected_support


@pytest.mark.p2
def test_should_retry_followup_retrieval_requires_weak_evidence_and_query_variant():
    evidence_assessment = dialog_service._assess_prompt_evidence(
        [
            {"doc_id": "doc-1", "page_num": 5, "content_with_weight": "Example ecliptical house division"},
            {"doc_id": "doc-1", "page_num": 4, "content_with_weight": "Figure for ecliptical house division"},
        ],
        [
            {"doc_id": "doc-1", "page_num": 5, "content_with_weight": "Example ecliptical house division"},
            {"doc_id": "doc-1", "page_num": 4, "content_with_weight": "Figure for ecliptical house division"},
            {"doc_id": "doc-1", "page_num": 23, "content_with_weight": "Figure 3: spherical house division"},
            {"doc_id": "doc-1", "page_num": 25, "content_with_weight": "Figure 4: spherical house division example"},
        ],
        query_terms={"spherical", "house", "division"},
        max_chunks=3,
    )

    assert dialog_service._should_retry_followup_retrieval(
        latest_query="do you have also example figures on spherical house division?",
        retrieval_query="example figures for ecliptical house division calculated on Baghdad",
        selection_mode="ranked",
        prior_weight=0.73,
        evidence_assessment=evidence_assessment,
        cross_languages_enabled=False,
    )
    assert not dialog_service._should_retry_followup_retrieval(
        latest_query="do you have also example figures on spherical house division?",
        retrieval_query="do you have also example figures on spherical house division?",
        selection_mode="ranked",
        prior_weight=0.73,
        evidence_assessment=evidence_assessment,
        cross_languages_enabled=False,
    )


@pytest.mark.p2
def test_selected_prompt_image_ids_preserve_order_and_limit():
    chunks = [
        {"page_num": 5, "image_id": "page-5"},
        {"page_num": 6, "image_id": "page-6"},
        {"page_num": 6, "image_id": "page-6"},
        {"page_num": 7, "expansion_image_id": "page-7"},
    ]

    selected = dialog_service._selected_prompt_image_ids(chunks, max_units=2)

    assert selected == ["page-5", "page-6"]


@pytest.mark.p2
def test_multimodal_source_chunk_ids_prioritize_matched_then_supporting_ids():
    chunk = {
        "chunk_id": "chunk-5",
        "id": "chunk-5",
        dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-5a", "chunk-5b"],
        "expansion_source_chunk_ids": ["chunk-5b", "chunk-5c"],
    }

    assert dialog_service._multimodal_source_chunk_ids(chunk) == [
        "chunk-5a",
        "chunk-5b",
        "chunk-5c",
        "chunk-5",
    ]


@pytest.mark.p2
def test_resolved_prompt_image_ids_prioritize_page_context_then_crops():
    chunks = [
        {
            "page_num": 5,
            "chunk_id": "chunk-5",
            "image_id": "page-5",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-5a"],
        },
        {
            "page_num": 6,
            "chunk_id": "chunk-6",
            "image_id": "page-6",
        },
    ]

    selected = dialog_service._resolved_prompt_image_ids(
        chunks,
        max_images=3,
        prefer_source_chunk_crops=True,
        source_chunk_payloads={
            "chunk-5": {"img_id": "crop-5", "page_num_int": 5},
            "chunk-6": {"img_id": "crop-6", "page_num_int": 6},
        },
    )

    assert selected == ["page-5", "page-6", "crop-5"]


@pytest.mark.p2
def test_resolved_prompt_image_ids_fallback_to_page_when_crop_missing():
    chunks = [
        {
            "page_num": 5,
            "chunk_id": "chunk-5",
            "image_id": "page-5",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-5a"],
        }
    ]

    selected = dialog_service._resolved_prompt_image_ids(
        chunks,
        max_images=1,
        prefer_source_chunk_crops=True,
        source_chunk_payloads={},
    )

    assert selected == ["page-5"]


@pytest.mark.p2
def test_resolved_prompt_image_ids_use_source_page_for_region_context():
    chunks = [
        {
            "page_num": 72,
            "chunk_id": "chunk-72",
            "image_id": "region-72",
            "vision_scope": "region",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["text-72"],
        }
    ]

    selected = dialog_service._resolved_prompt_image_ids(
        chunks,
        max_images=2,
        prefer_source_chunk_crops=True,
        source_chunk_payloads={
            "text-72": {
                "img_id": "page-72",
                "page_num_int": 72,
                "position_int": [[72, 100, 320, 200, 360]],
            }
        },
    )

    assert selected == ["page-72", "region-72"]


@pytest.mark.p2
def test_multimodal_locator_text_prefers_source_chunk_payloads():
    chunks = [
        {
            "page_num": 5,
            "chunk_id": "chunk-5",
            "image_id": "page-5",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-5a"],
        }
    ]

    locator_text = dialog_service._multimodal_locator_text_from_source_chunks(
        chunks,
        {
            "chunk-5": {
                "content_with_weight": "The example refers to a Horoscope with Ascendant in 19 degrees.",
                "page_num_int": 5,
            }
        },
        max_chars=500,
    )

    assert "[Page 5 | locator]" in locator_text
    assert "Ascendant in 19 degrees" in locator_text


@pytest.mark.p2
def test_multimodal_locator_text_filters_mismatched_source_chunk_pages():
    chunks = [
        {
            "page_num": 5,
            "chunk_id": "chunk-5",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-3", "chunk-5a"],
        }
    ]

    locator_text = dialog_service._multimodal_locator_text_from_source_chunks(
        chunks,
        {
            "chunk-3": {
                "content_with_weight": "Unrelated page 3 text",
                "page_num_int": 3,
            },
            "chunk-5a": {
                "content_with_weight": "Bagdad page 5 text",
                "page_num_int": 5,
            },
        },
        max_chars=500,
    )

    assert "Unrelated page 3 text" not in locator_text
    assert "Bagdad page 5 text" in locator_text


@pytest.mark.p2
def test_multimodal_locator_text_accepts_multpage_source_chunk_and_labels_selected_page():
    chunks = [
        {
            "page_num": 5,
            "chunk_id": "chunk-5",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-356"],
        }
    ]

    locator_text = dialog_service._multimodal_locator_text_from_source_chunks(
        chunks,
        {
            "chunk-356": {
                "content_with_weight": "Bagdad example spanning several pages",
                "page_num_int": [3, 5, 6],
            },
        },
        max_chars=500,
    )

    assert "[Page 5 | locator]" in locator_text
    assert "Bagdad example spanning several pages" in locator_text


@pytest.mark.p2
def test_multimodal_locator_text_prefers_best_matching_source_chunk_within_selected_page():
    chunks = [
        {
            "page_num": 5,
            "chunk_id": "caption-5",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["caption-5", "body-5"],
        }
    ]

    locator_text = dialog_service._multimodal_locator_text_from_source_chunks(
        chunks,
        {
            "caption-5": {
                "content_with_weight": "Figure 2: Ecliptical house divisions (example).",
                "page_num_int": 5,
            },
            "body-5": {
                "content_with_weight": "Since for the latitude of Bagdad, the above Ascendant results in a Medium Coeli...",
                "page_num_int": 5,
            },
        },
        query_terms={"bagdad", "latitude"},
        max_chars=500,
    )

    assert "latitude of Bagdad" in locator_text
    assert "Figure 2" not in locator_text


@pytest.mark.p2
def test_multimodal_locator_text_obeys_token_budget():
    chunks = [
        {
            "page_num": page,
            "chunk_id": f"chunk-{page}",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: [f"source-{page}"],
        }
        for page in range(1, 5)
    ]
    payloads = {
        f"source-{page}": {
            "content_with_weight": "nausea " + ("long locator passage " * 80),
            "page_num_int": page,
        }
        for page in range(1, 5)
    }

    locator_text = dialog_service._multimodal_locator_text_from_source_chunks(
        chunks,
        payloads,
        query_terms={"nausea"},
        max_tokens=60,
    )

    assert dialog_service.num_tokens_from_string(locator_text) <= 60


@pytest.mark.p2
def test_best_locator_excerpt_focuses_on_matching_sentence_window():
    text = (
        "Gil Brand quotes the carmen astrologicum of Dorotheus Sidonius with a random example. "
        "For the Arabian astrologers, note that Messahalah uses the counted houses simultaneously with another system. "
        "The example refers to a Horoscope with Ascendant in 19 degrees. "
        "Since for the latitude of Bagdad, the above Ascendant results in a Medium Coeli of about 4 degrees and a cusp XI of about 29 degrees, "
        "the division method could be the Eutokios method. "
        "The equal houses start with the Ascendant."
    )

    excerpt = dialog_service._best_locator_excerpt(text, {"bagdad", "division", "ecliptical"})

    assert "latitude of Bagdad" in excerpt
    assert "The example refers to a Horoscope" in excerpt
    assert "Dorotheus Sidonius" not in excerpt


@pytest.mark.p2
def test_best_locator_excerpt_prefers_rare_question_terms_over_repeated_generic_headings():
    text = (
        "Select points. These are Zusanli (ST 36) and Zhongwan (Ren 12). "
        "Acupuncture for headache. Select points. Migraine: Taiyang (Extra 1), Fengchi (GB 20). "
        "Acupuncture for stomachache. Acute gastritis is expressed mainly as epigastric pain or upset, nausea, and vomiting. "
        "Long-term treatment and watching one's diet are necessary."
    )

    excerpt = dialog_service._best_locator_excerpt(
        text,
        dialog_service._query_terms("what accupuncture points can be used for nausea?"),
    )

    assert "nausea, and vomiting" in excerpt
    assert "Acupuncture for headache" not in excerpt


@pytest.mark.p2
def test_multimodal_grounding_prompt_requires_distinct_option_blocks_for_broad_questions():
    assert (
        "extract each distinct relevant block instead of stopping after the first sufficient match"
        in dialog_service.VISION_MULTIMODAL_GROUNDING_PROMPT
    )
    assert "For `catalog` mode" in dialog_service.VISION_MULTIMODAL_GROUNDING_PROMPT
    assert (
        "Do not stop after the first sufficient block"
        in dialog_service.VISION_MULTIMODAL_GROUNDING_PROMPT
    )
    assert "For `qa` or `catalog` mode" in dialog_service.VISION_MULTIMODAL_GROUNDING_PROMPT


@pytest.mark.p2
def test_grounded_answer_prompt_requires_enumerating_distinct_relevant_options():
    assert (
        "include the distinct relevant set rather than only the first matching item"
        in dialog_service.VISION_GROUNDED_ANSWER_PROMPT
    )
    assert (
        "Synthesize the relevant evidence comprehensively rather than collapsing to a single best hit"
        in dialog_service.VISION_GROUNDED_ANSWER_PROMPT
    )
    assert "Sound like a careful professional in that domain" in dialog_service.VISION_GROUNDED_ANSWER_PROMPT
    assert "Briefly explain each relevant item using only the evidence" in dialog_service.VISION_GROUNDED_ANSWER_PROMPT


@pytest.mark.p2
def test_grounded_answer_prompt_uses_ragflow_citation_markers():
    prompt = dialog_service.VISION_GROUNDED_ANSWER_PROMPT

    assert "[ID:N]" in prompt
    assert "placing `[ID:N]`" in prompt
    assert "placing `[N]`" not in prompt


@pytest.mark.p2
def test_grounded_answer_prompt_forbids_generic_substitution_for_identified_items():
    """The answer model must use explicit identifiers from the evidence and must
    not paper over a missing identifier with a generic placeholder.
    """
    prompt = dialog_service.VISION_GROUNDED_ANSWER_PROMPT
    assert "Name discipline" in prompt
    assert "Identifier: EXPLICIT:<id>" in prompt
    assert "never substitute a generic noun phrase or placeholder" in prompt
    assert "Identifier: MISSING" in prompt
    assert "no explicit identifier is available" in prompt
    assert "Identifier: NOT_APPLICABLE" in prompt
    forbidden_fragments = (
        "proper noun, code, label, romanized form",
        '"a particular item"',
        '"a certain one"',
        '"a traditional one"',
        '"a specific point"',
    )
    for fragment in forbidden_fragments:
        assert fragment not in prompt, f"prompt should stay structural, found {fragment!r}"


@pytest.mark.p2
def test_grounded_answer_prompt_preserves_artifact_labels_with_citations():
    prompt = dialog_service.VISION_GROUNDED_ANSWER_PROMPT

    assert "preserve that label in the same clause" in prompt
    assert "citation is claim-local" in prompt
    assert "Do not replace visible artifact labels with only the numeric `[ID:N]` citation marker" in prompt
    assert "Preserve the label when it identifies the cited evidence" in prompt


@pytest.mark.p2
def test_preserve_grounded_reference_labels_repairs_dropped_fig_label_without_injecting_identifier():
    ledger = dialog_service.EvidenceLedger.from_indexed_evidence(
        "[Evidence 6, Page 72 | Identifier: EXPLICIT:Pericardium 6] "
        "Fig. 6. Pericardium 6 settles Stomach Qi downward to disperse nausea.",
        [{} for _ in range(7)],
    )

    answer = dialog_service._preserve_grounded_reference_labels(
        "Acupuncture can settle Stomach Qi downward to disperse nausea [ID:6].",
        ledger,
    )

    assert "(Fig. 6) [ID:6]" in answer
    assert "Pericardium 6 [ID:6]" not in answer


@pytest.mark.p2
def test_preserve_grounded_reference_labels_never_injects_non_artifact_identifiers():
    ledger = dialog_service.EvidenceLedger.from_indexed_evidence(
        "[Evidence 1, Page 102 | Identifier: EXPLICIT:gé gēn] "
        "Actions and indications for a herb monograph.",
        [{}, {}],
    )

    answer = dialog_service._preserve_grounded_reference_labels(
        "The available evidence does not identify a specific formula for this condition [ID:1].",
        ledger,
    )

    assert "gé gēn" not in answer
    assert answer.endswith("[ID:1].")


@pytest.mark.p2
def test_repair_grounded_citation_alignment_replaces_wrong_valid_id_before_label_injection():
    ledger = dialog_service.EvidenceLedger.from_indexed_evidence(
        "[Evidence 2, Page 72 | Identifier: EXPLICIT:Pericardium 6] "
        "Fig. 20. Pericardium 6 is useful for carpal tunnel syndrome causing a painful wrist. "
        "[Evidence 4, Page 245 | Identifier: NOT_APPLICABLE] "
        "Fig. 24. Feng Shi Pian and Feng Shi Xiao Tong Pian are herbal formulas listed for carpal tunnel syndrome.",
        [{} for _ in range(5)],
    )

    answer, cited = dialog_service._repair_grounded_citation_alignment(
        "Feng Shi Pian and Feng Shi Xiao Tong Pian are listed as formulas [ID:2].",
        ledger,
    )
    answer = dialog_service._preserve_grounded_reference_labels(answer, ledger)

    assert answer == "Feng Shi Pian and Feng Shi Xiao Tong Pian are listed as formulas (Fig. 24) [ID:4]."
    assert cited == {4}


@pytest.mark.p2
def test_repair_grounded_citation_alignment_keeps_supported_valid_id():
    ledger = dialog_service.EvidenceLedger.from_indexed_evidence(
        "[Evidence 2, Page 72 | Identifier: EXPLICIT:Pericardium 6] "
        "Fig. 20. Pericardium 6 is useful for carpal tunnel syndrome causing a painful wrist. "
        "[Evidence 4, Page 245 | Identifier: NOT_APPLICABLE] "
        "Fig. 24. Feng Shi Pian and Feng Shi Xiao Tong Pian are herbal formulas listed for carpal tunnel syndrome.",
        [{} for _ in range(5)],
    )

    answer, cited = dialog_service._repair_grounded_citation_alignment(
        "Pericardium 6 is useful for carpal tunnel syndrome causing a painful wrist [ID:2].",
        ledger,
    )

    assert answer == "Pericardium 6 is useful for carpal tunnel syndrome causing a painful wrist [ID:2]."
    assert cited == {2}


@pytest.mark.p2
def test_repair_grounded_citation_alignment_replaces_wrong_text_evidence_id():
    ledger = dialog_service.EvidenceLedger.from_indexed_evidence(
        "[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE] "
        "Acupressure on Pericardium 6 can relieve wrist pain. "
        "[Evidence 3, Text 2 | Identifier: NOT_APPLICABLE] "
        "Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies for the Deficiency of Blood pattern.",
        [{} for _ in range(4)],
    )

    answer, cited = dialog_service._repair_grounded_citation_alignment(
        "Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies for the Deficiency of Blood pattern [ID:1].",
        ledger,
    )

    assert answer == "Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies for the Deficiency of Blood pattern [ID:3]."
    assert cited == {3}


@pytest.mark.p2
def test_repair_grounded_citation_alignment_preserves_citations_missing_from_partial_ledger():
    ledger = dialog_service.EvidenceLedger.from_indexed_evidence(
        "[Evidence 0, Text 1 | Identifier: NOT_APPLICABLE] "
        "Acupressure on Pericardium 6 can relieve wrist pain.",
        [{}],
    )

    answer, cited = dialog_service._repair_grounded_citation_alignment(
        "A different retrieved text snippet also supports this claim [ID:2].",
        ledger,
    )

    assert answer == "A different retrieved text snippet also supports this claim [ID:2]."
    assert cited == {2}


@pytest.mark.p2
def test_preserve_grounded_reference_labels_selects_matching_label_from_multi_label_block():
    ledger = dialog_service.EvidenceLedger.from_indexed_evidence(
        "[Evidence 1, Page 245 | Identifier: NOT_APPLICABLE] "
        "Fig. 22. Feng Shi Pian is listed as a wind-damp formula. "
        "Fig. 23. Gui Pi Wan is listed under a separate deficiency pattern.",
        [{}, {}],
    )

    answer = dialog_service._preserve_grounded_reference_labels(
        "Gui Pi Wan is listed under a separate deficiency pattern [ID:1].",
        ledger,
    )

    assert answer == "Gui Pi Wan is listed under a separate deficiency pattern (Fig. 23) [ID:1]."


@pytest.mark.p2
def test_preserve_grounded_reference_labels_does_not_guess_when_multi_label_block_is_ambiguous():
    ledger = dialog_service.EvidenceLedger.from_indexed_evidence(
        "[Evidence 1, Page 245 | Identifier: NOT_APPLICABLE] "
        "Fig. 22. Feng Shi Pian is listed as a formula. "
        "Fig. 23. Gui Pi Wan is listed as a formula.",
        [{}, {}],
    )

    answer = dialog_service._preserve_grounded_reference_labels(
        "A formula is listed [ID:1].",
        ledger,
    )

    assert answer == "A formula is listed [ID:1]."


@pytest.mark.p2
def test_multimodal_grounding_prompt_requires_extracting_item_identifiers():
    """The grounder must include an explicit identifier when the image shows
    one, without enumerating domain examples.
    """
    prompt = dialog_service.VISION_MULTIMODAL_GROUNDING_PROMPT
    rule8 = next(line for line in prompt.splitlines() if line.startswith("8. "))
    assert "identifier state" in rule8
    assert "Every `qa` or `catalog` block header" in rule8
    assert "EXPLICIT:<id>" in prompt
    assert "MISSING" in prompt
    assert "NOT_APPLICABLE" in prompt
    assert "scan the full page image and locator text" in prompt
    assert "do not mark the item `MISSING`" in prompt
    assert "start the extracted block with that heading/title/caption" in prompt
    assert "Do not output only the functional description" in prompt
    forbidden_fragments = (
        "coded entry",
        "named entity",
        "romanized form",
        "parenthetical translation",
    )
    for fragment in forbidden_fragments:
        assert fragment not in rule8, f"rule 8 should stay structural, found {fragment!r}"


@pytest.mark.p2
def test_multimodal_grounding_prompt_preserves_artifact_labels_as_labels():
    prompt = dialog_service.VISION_MULTIMODAL_GROUNDING_PROMPT

    assert "artifact label can identify the item" in prompt
    assert "include the visible label with the block" in prompt
    assert "Preserve artifact labels as labels" in prompt


@pytest.mark.p2
def test_grounded_answer_prompt_requires_visible_item_names():
    prompt = dialog_service.VISION_GROUNDED_ANSWER_PROMPT

    assert "visible heading/title/caption naming the item" in prompt
    assert "do not answer with only the functional description" in prompt


@pytest.mark.p2
def test_domain_answer_guidance_uses_metadata_label_only():
    """The guidance object should provide only structured domain context; the
    human-readable answer contract belongs in the prompt template.
    """
    guidance = dialog_service._domain_answer_guidance(
        "what options are available for nausea?",
        {"TCM"},
    )

    assert guidance["domain_context"] == "TCM"
    assert set(guidance) == {"domain_context"}


@pytest.mark.p2
def test_domain_professional_style_suffix_renders_template_not_python_strings():
    """The answer-style suffix prose must come from the prompt .md template,
    not be reconstructed in Python — enforces feedback_prompts_in_md_files.
    """
    from rag.prompts.generator import VISION_ANSWER_CONTRACT_SUFFIX_PROMPT

    suffix = dialog_service._domain_professional_style_suffix(
        "what options are available for nausea?",
        {"TCM"},
    )

    template_first_line = VISION_ANSWER_CONTRACT_SUFFIX_PROMPT.splitlines()[0].strip()
    assert template_first_line in suffix, "suffix must include the template's leading rule"
    assert "Domain context: TCM" in suffix
    assert "Match the technical register" in suffix
    assert "Synthesize the relevant evidence comprehensively" in suffix
    assert suffix.startswith("\n\n"), "suffix must keep the leading blank-line separator"


@pytest.mark.p2
def test_select_prompt_evidence_ignores_prior_chunks_when_prior_weight_is_zero():
    query_terms = dialog_service._query_terms("How to help with bone issues, eg Osteoporosis?")
    chunks = [
        {
            "chunk_id": "bone-632",
            "doc_id": "doc-bone",
            "page_num": 632,
            "vision_scope": "page",
            "source_branch": "vision+text",
            "content_with_weight": (
                "Herbal osteoporosis treatments in Traditional Chinese medicine (TCM) are available "
                "and can be effective in relieving some of the symptoms of osteoporosis."
            ),
        },
        {
            "chunk_id": "bone-246",
            "doc_id": "doc-bone",
            "page_num": 246,
            "vision_scope": "page",
            "source_branch": "vision+text",
            "content_with_weight": (
                "INTRODUCTION Osteoporosis is the most common metabolic bone disease."
            ),
        },
        {
            "chunk_id": "nausea-72",
            "doc_id": "doc-nausea",
            "page_num": 72,
            "vision_scope": "page",
            "source_branch": "vision+text",
            "content_with_weight": (
                "Pericardium 6 is used for nausea, morning sickness and vomiting."
            ),
        },
    ]
    prior_chunks = [
        {
            "chunk_id": "nausea-72",
            "doc_id": "doc-nausea",
            "page_num": 72,
            "content_with_weight": "Pericardium 6 is used for nausea.",
        }
    ]

    selected, selection_mode = dialog_service._select_prompt_evidence(
        chunks,
        symbol_sensitive_query=False,
        max_chunks=2,
        prior_chunks=prior_chunks,
        query_terms=query_terms,
        prior_weight=0.0,
    )

    assert selection_mode == "ranked"
    assert [chunk["page_num"] for chunk in selected] == [632, 246]


@pytest.mark.p2
def test_source_chunk_crop_bbox_is_page_specific_for_multpage_chunk():
    payload = {
        "position_int": [
            [5, 100, 300, 200, 320],
            [5, 110, 320, 340, 420],
            [6, 120, 330, 80, 160],
        ]
    }

    bbox_5 = dialog_service._source_chunk_crop_bbox(payload, 5)
    bbox_6 = dialog_service._source_chunk_crop_bbox(payload, 6)

    assert bbox_5 == (76, 176, 344, 444)
    assert bbox_6 == (96, 56, 354, 184)


@pytest.mark.p2
def test_source_chunk_crop_bbox_prefers_excerpt_local_slice():
    payload = {
        "content_with_weight": (
            "Earlier unrelated paragraph. "
            "The example refers to a Horoscope with Ascendant in 19 degrees. "
            "Since for the latitude of Bagdad, the above Ascendant results in a Medium Coeli of about 4 degrees."
        ),
        "position_int": [
            [5, 100, 320, 120, 180],
            [5, 100, 320, 200, 260],
            [5, 100, 320, 420, 520],
        ],
    }

    bbox = dialog_service._source_chunk_crop_bbox(
        payload,
        5,
        excerpt="The example refers to a Horoscope with Ascendant in 19 degrees. Since for the latitude of Bagdad...",
    )

    assert bbox == (76, 96, 344, 544)


@pytest.mark.p2
def test_build_prompt_image_specs_pairs_crops_with_page_context():
    chunks = [
        {
            "page_num": 5,
            "image_id": "page-5",
            "vision_scope": "page",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["body-56"],
        },
        {
            "page_num": 6,
            "image_id": "page-6",
            "vision_scope": "page",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["body-56"],
        },
    ]

    specs = dialog_service._build_prompt_image_specs(
        chunks,
        max_images=4,
        prefer_source_chunk_crops=True,
        source_chunk_payloads={
            "body-56": {
                "page_num_int": [5, 6],
                "position_int": [
                    [5, 100, 300, 200, 320],
                    [6, 120, 330, 80, 160],
                ],
                "content_with_weight": "Since for the latitude of Bagdad, the division method could be the Eutokios method.",
            }
        },
        query_terms={"bagdad", "division"},
        page_frames={"page-5": _page_frame("page-5"), "page-6": _page_frame("page-6")},
    )

    # Invariant 208: point boxes × 2, then the 24 px margin in pixels.
    assert specs == [
        {"kind": "page", "image_id": "page-5", "page_num": 5},
        {"kind": "page-crop", "image_id": "page-5", "page_num": 5, "bbox": (176, 376, 624, 664), "frame_image_id": "page-5"},
        {"kind": "page", "image_id": "page-6", "page_num": 6},
        {"kind": "page-crop", "image_id": "page-6", "page_num": 6, "bbox": (216, 136, 684, 344), "frame_image_id": "page-6"},
    ]


@pytest.mark.p2
def test_build_prompt_image_specs_expands_single_multpage_source_chunk():
    chunks = [
        {
            "page_num": 5,
            "image_id": "page-5",
            "vision_scope": "page",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["body-56"],
        },
    ]

    specs = dialog_service._build_prompt_image_specs(
        chunks,
        max_images=4,
        prefer_source_chunk_crops=True,
        source_chunk_payloads={
            "body-56": {
                "img_id": ["page-5", "page-6"],
                "page_num_int": [5, 6],
                "position_int": [
                    [5, 100, 300, 200, 320],
                    [6, 120, 330, 80, 160],
                ],
                "content_with_weight": "The matched passage begins on page 5 and continues on page 6.",
            }
        },
        query_terms={"matched", "continues"},
        page_frames={"page-5": _page_frame("page-5"), "page-6": _page_frame("page-6")},
    )

    assert specs == [
        {"kind": "page", "image_id": "page-5", "page_num": 5},
        {"kind": "page-crop", "image_id": "page-5", "page_num": 5, "bbox": (176, 376, 624, 664), "frame_image_id": "page-5"},
        {"kind": "page", "image_id": "page-6", "page_num": 6},
        {"kind": "page-crop", "image_id": "page-6", "page_num": 6, "bbox": (216, 136, 684, 344), "frame_image_id": "page-6"},
    ]


@pytest.mark.p2
def test_build_prompt_image_specs_skips_continuation_page_without_indexed_image():
    """Continuation pages whose images were never independently indexed must
    NOT be emitted via derived `vision::<doc_id>::<page>` ids — those ids
    resolve to MinIO NoSuchKey and waste grounder budget slots while leaving
    the corresponding evidence-ledger artifact_labels empty (which is why
    answers fall back to bare `[N]` instead of `Fig. N`).

    Source chunks that legitimately span multiple indexed pages must carry an
    explicit per-page `img_id` list — see
    test_build_prompt_image_specs_expands_single_multpage_source_chunk above.
    """
    chunks = [
        {
            "doc_id": "doc-a",
            "kb_id": "kb-a",
            "page_num": 5,
            "image_id": "page-5",
            "vision_scope": "page",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["body-56"],
        },
    ]

    specs = dialog_service._build_prompt_image_specs(
        chunks,
        max_images=4,
        prefer_source_chunk_crops=True,
        source_chunk_payloads={
            # Source has no img_id at all — neither page 5 nor page 6 is
            # independently indexed via this payload. The chunk's own
            # `image_id` covers page 5 (the primary page) only.
            "body-56": {
                "page_num_int": [5, 6],
                "position_int": [
                    [5, 100, 300, 200, 320],
                    [6, 120, 330, 80, 160],
                ],
                "content_with_weight": "The matched passage begins on page 5 and continues on page 6.",
            }
        },
        query_terms={"matched", "continues"},
        page_frames={"page-5": _page_frame("page-5"), "kb-a-9f48f708712f9af9": _page_frame("kb-a-9f48f708712f9af9")},
    )

    # Page 5 gets primary specs. Page 6 now correctly receives a
    # page-context image via _derived_vision_page_image_id — the hash
    # formula matches image2id at ingestion time for every rendered page.
    assert specs == [
        {"kind": "page", "image_id": "page-5", "page_num": 5},
        {"kind": "page-crop", "image_id": "page-5", "page_num": 5, "bbox": (176, 376, 624, 664), "frame_image_id": "page-5"},
        {"kind": "page", "image_id": "kb-a-9f48f708712f9af9", "page_num": 6},
        {"kind": "page-crop", "image_id": "kb-a-9f48f708712f9af9", "page_num": 6, "bbox": (216, 136, 684, 344),
         "frame_image_id": "kb-a-9f48f708712f9af9"},
    ]


@pytest.mark.p2
def test_build_prompt_image_specs_distributes_budget_fairly_across_chunks():
    """Multi-page expansion in one chunk must not starve other chunks.

    Top-N is the evidence-unit cap, not the image cap. With three distinct
    chunks each on different pages, even when the first chunk's source spans
    multiple pages and budget is constrained, every chunk must get its
    primary page+crop before any chunk gets a second page.
    """
    chunks = [
        {
            "page_num": 5,
            "image_id": "page-5",
            "vision_scope": "page",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["body-5-7"],
        },
        {
            "page_num": 12,
            "image_id": "page-12",
            "vision_scope": "page",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["body-12"],
        },
        {
            "page_num": 30,
            "image_id": "page-30",
            "vision_scope": "page",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["body-30"],
        },
    ]

    specs = dialog_service._build_prompt_image_specs(
        chunks,
        max_images=6,  # exactly enough for 3 chunks * (page + crop)
        prefer_source_chunk_crops=True,
        source_chunk_payloads={
            "body-5-7": {
                "img_id": ["page-5", "page-6", "page-7"],
                "page_num_int": [5, 6, 7],
                "position_int": [
                    [5, 100, 300, 200, 320],
                    [6, 100, 300, 200, 320],
                    [7, 100, 300, 200, 320],
                ],
                "content_with_weight": "The matched passage starts here and continues across pages.",
            },
            "body-12": {
                "img_id": "page-12",
                "page_num_int": 12,
                "position_int": [[12, 100, 300, 200, 320]],
                "content_with_weight": "Pericardium 6 is named in this passage and treats nausea.",
            },
            "body-30": {
                "img_id": "page-30",
                "page_num_int": 30,
                "position_int": [[30, 100, 300, 200, 320]],
                "content_with_weight": "Stomach 36 is the canonical point for harmonising the middle.",
            },
        },
        query_terms={"matched", "pericardium", "stomach"},
        page_frames={image_id: _page_frame(image_id) for image_id in ("page-5", "page-12", "page-30")},
    )

    pages = [spec["page_num"] for spec in specs]
    # Round-robin: pages 5, 12, 30 emitted in pass 1 (page+crop each) before
    # any continuation page from chunk 1 is touched.
    assert pages.count(5) == 2
    assert pages.count(12) == 2
    assert pages.count(30) == 2
    assert all(p in {5, 12, 30} for p in pages)


@pytest.mark.p2
def test_build_prompt_image_specs_expands_multipage_when_budget_allows():
    """When the budget is generous enough for all chunks' pages, multi-page
    expansion happens in pass 2 after every chunk has its primary page."""
    chunks = [
        {
            "page_num": 5,
            "image_id": "page-5",
            "vision_scope": "page",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["body-5-6"],
        },
        {
            "page_num": 12,
            "image_id": "page-12",
            "vision_scope": "page",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["body-12"],
        },
    ]

    specs = dialog_service._build_prompt_image_specs(
        chunks,
        max_images=8,
        prefer_source_chunk_crops=True,
        source_chunk_payloads={
            "body-5-6": {
                "img_id": ["page-5", "page-6"],
                "page_num_int": [5, 6],
                "position_int": [
                    [5, 100, 300, 200, 320],
                    [6, 100, 300, 200, 320],
                ],
                "content_with_weight": "The matched passage starts on page 5 and continues onto page 6.",
            },
            "body-12": {
                "img_id": "page-12",
                "page_num_int": 12,
                "position_int": [[12, 100, 300, 200, 320]],
                "content_with_weight": "Pericardium 6 is named here and is used for nausea.",
            },
        },
        query_terms={"matched", "pericardium"},
    )

    pages = [spec["page_num"] for spec in specs]
    # Pass 1: page 5 (page+crop), page 12 (page+crop). Pass 2: page 6 expansion.
    assert 5 in pages
    assert 12 in pages
    assert 6 in pages  # multi-page expansion still works


@pytest.mark.p2
def test_build_prompt_image_specs_region_chunk_falls_back_to_derived_page_when_source_self_references():
    """Region chunks where `source_chunk_ids_kwd` is missing fall back to the
    chunk's own id, so `_ranked_source_chunk_matches(...)` returns a payload
    whose img_id is the region's own crop. The page context spec must NOT use
    that same image — it must derive a stable page-unit id so the page and
    crop point at different images. Without this, both specs collapse to the
    same crop and the UI loses the figure crop / page context distinction.
    """
    derived = dialog_service._derived_vision_page_image_id(
        {"doc_id": "doc-a", "kb_id": "kb-a"}, 288
    )
    chunks = [
        {
            "doc_id": "doc-a",
            "kb_id": "kb-a",
            "id": "region-chunk-288",
            "page_num": 288,
            "image_id": "stored-region-image-288",
            "vision_scope": "region",
        }
    ]

    specs = dialog_service._build_prompt_image_specs(
        chunks,
        max_images=2,
        prefer_source_chunk_crops=True,
        source_chunk_payloads={
            # Self-lookup payload (chunk's own id resolved as source). Its
            # img_id is the region's own crop, which the page-context resolver
            # must reject in favour of the derived page id.
            "region-chunk-288": {
                "img_id": "stored-region-image-288",
                "page_num_int": 288,
                "position_int": [[288, 100, 320, 200, 360]],
                "content_with_weight": "Pericardium 6 figure caption.",
            }
        },
        query_terms={"pericardium"},
    )

    assert specs == [
        {"kind": "page", "image_id": derived, "page_num": 288},
        {"kind": "stored", "image_id": "stored-region-image-288", "page_num": 288},
    ]


@pytest.mark.p2
def test_build_prompt_image_specs_uses_source_page_context_for_region_chunks():
    """For region-scope chunks (figure crops), the page spec is the full source
    page (so the grounder can read surrounding context), but the crop spec
    uses the chunk's pre-cropped stored image_id rather than a bbox over the
    page. The UI resolves spec.image_id directly to the displayed image; if we
    emitted bbox-over-page, the UI would render the full page rather than the
    figure crop."""
    chunks = [
        {
            "page_num": 72,
            "image_id": "region-72",
            "vision_scope": "region",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["text-72"],
        }
    ]

    specs = dialog_service._build_prompt_image_specs(
        chunks,
        max_images=2,
        prefer_source_chunk_crops=True,
        source_chunk_payloads={
            "text-72": {
                "img_id": "page-72",
                "page_num_int": 72,
                "position_int": [[72, 100, 320, 200, 360]],
                "content_with_weight": "The point treats nausea by settling Stomach Qi downward.",
            }
        },
        query_terms={"nausea", "stomach"},
    )

    assert specs == [
        {"kind": "page", "image_id": "page-72", "page_num": 72},
        {"kind": "stored", "image_id": "region-72", "page_num": 72},
    ]


@pytest.mark.p2
def test_build_prompt_image_specs_keeps_region_crop_when_no_bbox_available():
    chunks = [
        {
            "page_num": 72,
            "image_id": "region-72",
            "vision_scope": "region",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["text-72"],
        }
    ]

    specs = dialog_service._build_prompt_image_specs(
        chunks,
        max_images=2,
        prefer_source_chunk_crops=True,
        source_chunk_payloads={
            "text-72": {
                "img_id": "page-72",
                "page_num_int": 72,
                "content_with_weight": "The point treats nausea by settling Stomach Qi downward.",
            }
        },
        query_terms={"nausea", "stomach"},
    )

    assert specs == [
        {"kind": "page", "image_id": "page-72", "page_num": 72},
        {"kind": "stored", "image_id": "region-72", "page_num": 72},
    ]


@pytest.mark.p2
def test_build_prompt_image_specs_prefers_crop_when_only_one_slot_remains():
    chunks = [
        {
            "page_num": 5,
            "image_id": "page-5",
            "vision_scope": "page",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["body-5"],
        }
    ]

    specs = dialog_service._build_prompt_image_specs(
        chunks,
        max_images=1,
        prefer_source_chunk_crops=True,
        source_chunk_payloads={
            "body-5": {
                "page_num_int": 5,
                "position_int": [[5, 100, 300, 200, 320]],
                "content_with_weight": "The exact matched passage is visible in this block.",
            }
        },
        query_terms={"matched", "passage"},
        page_frames={"page-5": _page_frame("page-5")},
    )

    assert specs == [
        {
            "kind": "page-crop",
            "image_id": "page-5",
            "page_num": 5,
            "bbox": (176, 376, 624, 664),
            "frame_image_id": "page-5",
        }
    ]


@pytest.mark.p2
def test_multimodal_locator_text_keeps_multpage_chunk_for_each_selected_page():
    chunks = [
        {
            "page_num": 5,
            "chunk_id": "body-56",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["body-56", "tail-6"],
        },
        {
            "page_num": 6,
            "chunk_id": "body-56",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["body-56", "tail-6"],
        },
    ]

    locator_text = dialog_service._multimodal_locator_text_from_source_chunks(
        chunks,
        {
            "body-56": {
                "content_with_weight": (
                    "The example refers to a Horoscope with Ascendant in 19 degrees. "
                    "Since for the latitude of Bagdad, the above Ascendant results in a Medium Coeli of about 4 degrees."
                ),
                "page_num_int": [5, 6],
            },
            "tail-6": {
                "content_with_weight": "From the beginning of section III.10 Of Length of Life...",
                "page_num_int": 6,
            },
        },
        query_terms={"bagdad", "division"},
        max_chars=1000,
    )

    assert "[Page 5 | locator]" in locator_text
    assert "[Page 6 | locator]" in locator_text
    assert "latitude of Bagdad" in locator_text
    assert "From the beginning of section III.10" not in locator_text


@pytest.mark.p2
def test_resolved_prompt_image_ids_skip_mismatched_source_chunk_crops():
    chunks = [
        {
            "page_num": 5,
            "chunk_id": "chunk-5",
            "image_id": "page-5",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-3", "chunk-5a"],
        },
        {
            "page_num": 6,
            "chunk_id": "chunk-6",
            "image_id": "page-6",
        },
    ]

    selected = dialog_service._resolved_prompt_image_ids(
        chunks,
        max_images=3,
        prefer_source_chunk_crops=True,
        source_chunk_payloads={
            "chunk-3": {"img_id": "crop-3", "page_num_int": 3},
            "chunk-5a": {"img_id": "crop-5", "page_num_int": 5},
        },
    )

    assert selected == ["page-5", "page-6", "crop-5"]


@pytest.mark.p2
def test_resolved_prompt_image_ids_keep_multpage_crop_if_selected_page_is_in_span():
    chunks = [
        {
            "page_num": 5,
            "chunk_id": "chunk-5",
            "image_id": "page-5",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-356"],
        },
        {
            "page_num": 6,
            "chunk_id": "chunk-6",
            "image_id": "page-6",
        },
    ]

    selected = dialog_service._resolved_prompt_image_ids(
        chunks,
        max_images=3,
        prefer_source_chunk_crops=True,
        source_chunk_payloads={
            "chunk-356": {"img_id": "crop-356", "page_num_int": [3, 5, 6]},
        },
    )

    assert selected == ["page-5", "page-6", "crop-356"]


@pytest.mark.p2
def test_resolved_prompt_image_ids_choose_best_matching_crop_for_query():
    chunks = [
        {
            "page_num": 5,
            "chunk_id": "caption-5",
            "image_id": "page-5",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["caption-5", "body-5"],
        },
        {
            "page_num": 6,
            "chunk_id": "body-6",
            "image_id": "page-6",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["body-6"],
        },
    ]

    selected = dialog_service._resolved_prompt_image_ids(
        chunks,
        max_images=4,
        prefer_source_chunk_crops=True,
        source_chunk_payloads={
            "caption-5": {"img_id": "crop-caption-5", "page_num_int": 5, "content_with_weight": "Figure 2"},
            "body-5": {"img_id": "crop-body-5", "page_num_int": 5, "content_with_weight": "Bagdad house division example"},
            "body-6": {"img_id": "crop-body-6", "page_num_int": 6, "content_with_weight": "Medium Coeli of Bagdad and cusp XI"},
        },
        query_terms={"bagdad", "division"},
    )

    assert selected == ["page-5", "page-6", "crop-body-5", "crop-body-6"]


@pytest.mark.p2
def test_build_prompt_image_specs_prefers_structural_block_bbox_when_available():
    chunks = [
        {
            "page_num": 5,
            "image_id": "page-5",
            "vision_scope": "page",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-5"],
        }
    ]

    specs = dialog_service._build_prompt_image_specs(
        chunks,
        max_images=2,
        prefer_source_chunk_crops=True,
        source_chunk_payloads={
            "chunk-5": {
                "page_num_int": 5,
                "position_int": [[5, 50, 450, 40, 760]],
                "content_with_weight": "Broad page OCR context that is not the best local match.",
                "source_blocks_json": json.dumps(
                    [
                        {
                            "id": "bagdad-block",
                            "text": "Since for the latitude of Bagdad, the division method could be the Eutokios method.",
                            "layout": "text",
                            "positions": [[5, 100, 300, 200, 320]],
                        }
                    ]
                ),
            }
        },
        query_terms={"bagdad", "division"},
        page_frames={"page-5": _page_frame("page-5")},
    )

    assert specs == [
        {"kind": "page", "image_id": "page-5", "page_num": 5},
        {"kind": "page-crop", "image_id": "page-5", "page_num": 5, "bbox": (176, 376, 624, 664), "frame_image_id": "page-5"},
    ]


@pytest.mark.p2
def test_build_prompt_image_specs_falls_back_to_page_when_crop_missing():
    chunks = [
        {
            "page_num": 5,
            "image_id": "page-5",
            "vision_scope": "page",
            dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["chunk-5"],
        }
    ]

    specs = dialog_service._build_prompt_image_specs(
        chunks,
        max_images=2,
        prefer_source_chunk_crops=True,
        source_chunk_payloads={
            "chunk-5": {
                "page_num_int": 5,
                "position_int": [],
                "content_with_weight": "",
            }
        },
        query_terms={"bagdad", "division"},
    )

    assert specs == [
        {"kind": "page", "image_id": "page-5", "page_num": 5},
    ]


@pytest.mark.p2
def test_llm_generation_config_strips_vision_settings_but_keeps_user_generation_controls():
    config = dialog_service._llm_generation_config(
        {
            "temperature": 0.2,
            "top_p": 0.8,
            "vision_multimodal_answer": True,
            "vision_rrf_k": 60,
            "temperatureEnabled": True,
        }
    )

    assert config == {"temperature": 0.2, "top_p": 0.8}


@pytest.mark.p2
def test_merge_locator_text_keeps_primary_and_adds_page_context():
    # `_merge_locator_text` is no longer re-exported from `dialog_service`
    # (the integration call site was replaced with token-budget-aware
    # composition in review fix #1+#2, 2026-05-20). The helper still lives
    # in `vision_pipeline` and is tested directly.
    from api.db.services.vision_pipeline import _merge_locator_text

    merged = _merge_locator_text(
        "[Page 5 | locator]\nBagdad example",
        "[Page 5 | scope=page]\nFull page OCR context",
        max_chars=500,
    )

    assert "Bagdad example" in merged
    assert "Full page OCR context" in merged


@pytest.mark.p2
def test_multimodal_prefers_source_chunk_crops_for_grounded_modes_and_catalog_regions():
    assert dialog_service._multimodal_prefers_source_chunk_crops(
        multimodal_answer_mode="qa",
        prompt_chunks=[{"page_num": 5, "vision_scope": "page"}],
        symbol_sensitive_expansion=False,
    ) is True
    assert dialog_service._multimodal_prefers_source_chunk_crops(
        multimodal_answer_mode="catalog",
        prompt_chunks=[{"page_num": 5, "vision_scope": "page"}],
        symbol_sensitive_expansion=False,
    ) is False
    assert dialog_service._multimodal_prefers_source_chunk_crops(
        multimodal_answer_mode="catalog",
        prompt_chunks=[{"page_num": 5, "vision_scope": "region"}],
        symbol_sensitive_expansion=False,
    ) is True
    assert dialog_service._multimodal_prefers_source_chunk_crops(
        multimodal_answer_mode="qa",
        prompt_chunks=[{"page_num": 5, "vision_scope": "region"}],
        symbol_sensitive_expansion=False,
    ) is True
    assert dialog_service._multimodal_prefers_source_chunk_crops(
        multimodal_answer_mode="extraction",
        prompt_chunks=[{"page_num": 5, "vision_scope": "region"}],
        symbol_sensitive_expansion=False,
    ) is True
    assert dialog_service._multimodal_prefers_source_chunk_crops(
        multimodal_answer_mode="qa",
        prompt_chunks=[{"page_num": 5, "vision_scope": "page"}],
        symbol_sensitive_expansion=True,
    ) is False
    assert dialog_service._multimodal_prefers_source_chunk_crops(
        multimodal_answer_mode="qa",
        prompt_chunks=[{"page_num": 5, "vision_scope": "region"}],
        symbol_sensitive_expansion=True,
    ) is True


@pytest.mark.p2
def test_multimodal_image_limit_scales_for_page_and_crop_context():
    # 2 chunks * multiplier 2 (page+crop) * pages-per-chunk hint 3 = 12
    assert dialog_service._multimodal_image_limit(
        "qa",
        prompt_chunk_count=2,
        prefer_source_chunk_crops=True,
    ) == 12
    # 4 chunks * multiplier 1 (page only) * pages-per-chunk hint 3 = 12
    assert dialog_service._multimodal_image_limit(
        "catalog",
        prompt_chunk_count=4,
        prefer_source_chunk_crops=False,
    ) == 12


@pytest.mark.p2
def test_multimodal_image_limit_caps_to_token_budget():
    # Mode multiplier alone would allow 30 images; token budget caps it.
    # 16384 - 4000 prompt - 512 reserve - 256 safety = 11616 / 2000 = 5.
    assert dialog_service._multimodal_image_limit(
        "catalog",
        prompt_chunk_count=15,
        prefer_source_chunk_crops=True,
        model_max_tokens=16384,
        text_prompt_tokens=4000,
    ) == 5


@pytest.mark.p2
def test_multimodal_image_budget_reports_budget_trimming():
    budget = dialog_service._multimodal_image_budget(
        "catalog",
        prompt_chunk_count=15,
        prefer_source_chunk_crops=True,
        model_max_tokens=16384,
        text_prompt_tokens=4000,
    )

    # mode_cap reserves room for multi-page evidence (15 chunks * 2 (page+crop) * 3 pages-per-chunk hint).
    # The spec builder still caps to the actual number of pages each chunk has.
    assert budget.mode_cap == 90
    assert budget.budget_cap == 5
    assert budget.final_limit == 5
    assert budget.trimmed_by_budget is True


@pytest.mark.p2
def test_multimodal_image_budget_uses_exact_pages_when_provided():
    budget = dialog_service._multimodal_image_budget(
        "qa",
        prompt_chunk_count=10,
        pages_per_chunk=[1, 1, 2, 1, 1, 1, 1, 2, 1, 1],
        prefer_source_chunk_crops=True,
    )

    # 12 pages total * multiplier 2 = 24
    assert budget.mode_cap == 24
    assert budget.final_limit == 24


@pytest.mark.p2
def test_multimodal_locator_text_budget_reserves_protected_image_slots():
    budget = dialog_service._multimodal_locator_text_budget(
        "catalog",
        prompt_chunk_count=4,
        pages_per_chunk=[1, 1, 1, 1],
        prefer_source_chunk_crops=False,
        model_max_tokens=10000,
        base_prompt_tokens=1000,
    )

    # 10000 - 1000 - response/safety reserve (768) leaves 8232 tokens.
    # Four protected image slots cost 8000 tokens. Pre-F3 the locator
    # got the leftover 232 tokens, which is too small for any usable
    # locator text. F3 (2026-05-22) reserves a minimum locator budget
    # (_MIN_LOCATOR_TOKENS = 4000) so the grounder always has text
    # guidance — at this budget profile, locator wins 4000 over the
    # would-be leftover.
    assert budget.protected_image_slots == 4
    assert budget.protected_image_tokens == 8000
    assert budget.token_limit == 4000, (
        f"F3 contract: locator must get at least the minimum reservation "
        f"(4000 tokens) when image protection would otherwise leave the "
        f"grounder operating blind; got {budget.token_limit}"
    )
    assert budget.limited_by_context is True


@pytest.mark.p2
def test_multimodal_locator_text_budget_has_no_limit_when_model_context_unknown():
    budget = dialog_service._multimodal_locator_text_budget(
        "qa",
        prompt_chunk_count=2,
        prefer_source_chunk_crops=True,
        model_max_tokens=0,
        base_prompt_tokens=1000,
    )

    assert budget.token_limit is None
    assert budget.protected_image_slots == 4
    assert budget.limited_by_context is False


@pytest.mark.p2
def test_multimodal_image_limit_returns_zero_when_prompt_overflows_context():
    # Prompt already eats the whole window — no room for any image.
    assert dialog_service._multimodal_image_limit(
        "qa",
        prompt_chunk_count=4,
        prefer_source_chunk_crops=False,
        model_max_tokens=4096,
        text_prompt_tokens=4096,
    ) == 0


@pytest.mark.p2
def test_multimodal_image_limit_keeps_mode_cap_when_budget_is_generous():
    # Generous context: budget cap >> mode cap. Mode cap wins.
    # 2 chunks * multiplier 2 * pages-per-chunk hint 3 = 12.
    assert dialog_service._multimodal_image_limit(
        "qa",
        prompt_chunk_count=2,
        prefer_source_chunk_crops=True,
        model_max_tokens=131072,
        text_prompt_tokens=2000,
    ) == 12


@pytest.mark.p2
def test_vision_answer_expansion_runs_only_when_multimodal_is_not_active():
    assert dialog_service._should_run_vision_answer_expansion(
        expansion_enabled=True,
        multimodal_final_answer_active=False,
        symbol_sensitive_expansion=False,
        retrieval_visual_expansion=True,
    ) is True
    assert dialog_service._should_run_vision_answer_expansion(
        expansion_enabled=True,
        multimodal_final_answer_active=True,
        symbol_sensitive_expansion=False,
        retrieval_visual_expansion=True,
    ) is False


@pytest.mark.p2
def test_multimodal_answer_mode_switches_between_qa_catalog_and_extraction():
    assert dialog_service._multimodal_answer_mode(passage_extraction_query=False, selection_mode="ranked") == "qa"
    assert dialog_service._multimodal_answer_mode(passage_extraction_query=False, selection_mode="catalog") == "catalog"
    assert dialog_service._multimodal_answer_mode(passage_extraction_query=True, selection_mode="catalog") == "extraction"
    assert dialog_service._multimodal_image_limit("qa", prompt_chunk_count=0) == 0
    # multiplier 1 * pages-per-chunk hint 3 = 3 per chunk
    assert dialog_service._multimodal_image_limit("qa", prompt_chunk_count=3) == 9
    assert dialog_service._multimodal_image_limit("catalog", prompt_chunk_count=4) == 12
    # multiplier 2 (page+crop) * pages-per-chunk hint 3 = 6 per chunk
    assert dialog_service._multimodal_image_limit("qa", prompt_chunk_count=2, prefer_source_chunk_crops=True) == 12


@pytest.mark.p2
def test_multimodal_evidence_summary_stays_page_grounded():
    # Slice 1 (2026-06-21): the summary now headers image-eligible chunks as
    # [Region <chunk_index>] (the anchor the grounder echoes). Chunks need an
    # `img_id` to be image-eligible (otherwise routed to the text-only locator).
    chunks = [
        {"page_num": 5, "vision_scope": "page", "source_branch": "vision+text", "img_id": "kb-1-img-a"},
        {"page_num": 6, "vision_scope": "region", "source_branch": "vision+text", "img_id": "kb-1-img-b"},
    ]

    summary = dialog_service._multimodal_evidence_summary(chunks)

    assert "[Region 0] Page 5 | scope=page | source=vision+text" in summary
    assert "[Region 1] Page 6 | scope=region | source=vision+text" in summary


@pytest.mark.p2
def test_multimodal_evidence_summary_has_no_hidden_default_cap():
    chunks = [
        {
            "page_num": page,
            "vision_scope": "region",
            "source_branch": "vision+text",
            "img_id": f"kb-1-img-{page}",
        }
        for page in range(1, 9)
    ]

    summary = dialog_service._multimodal_evidence_summary(chunks)

    assert "[Region 0] Page 1 | scope=region | source=vision+text" in summary
    assert "[Region 7] Page 8 | scope=region | source=vision+text" in summary


@pytest.mark.p2
def test_clean_multimodal_grounded_text_strips_think_and_code_fence():
    raw = "<think>locating</think>\n```text\n[Page 5]\nBagdad example text\n```"

    cleaned = dialog_service._clean_multimodal_grounded_text(raw)

    assert cleaned == "[Page 5]\nBagdad example text"


@pytest.mark.p2
def test_clean_multimodal_grounded_text_treats_no_relevant_marker_as_empty():
    assert dialog_service._clean_multimodal_grounded_text("NO_RELEVANT_PASSAGE") == ""


@pytest.mark.p2
def test_clean_multimodal_grounded_text_treats_marker_only_output_as_empty():
    raw = "[Page 5 | locator] [Page 5 | locator] [Page 4 | locator]"

    assert dialog_service._clean_multimodal_grounded_text(raw) == ""


@pytest.mark.p2
def test_clean_multimodal_grounded_text_rejects_sparse_output_disjoint_from_locator():
    raw = "Yes"
    locator = "Osteoporosis is treated with herbal decoction formulas."

    assert dialog_service._clean_multimodal_grounded_text(raw, locator_text=locator) == ""


@pytest.mark.p2
def test_clean_multimodal_grounded_text_keeps_sparse_output_sharing_locator_tokens():
    raw = "Osteoporosis."
    locator = "Osteoporosis treatment requires long-term herbal support."

    assert (
        dialog_service._clean_multimodal_grounded_text(raw, locator_text=locator)
        == "Osteoporosis."
    )


@pytest.mark.p2
def test_clean_multimodal_grounded_text_rejects_alphabetical_index_line():
    """Index pages survive vision recall when the topic word literally
    appears in the alphabetical index. The grounder then returns a one-line
    'Topic — pagenum' entry, which has no body content the answer model can
    ground in. Reject these."""
    raw = "[Section 1] [Topic — 69]"
    locator = "[no locator text available]"

    assert dialog_service._clean_multimodal_grounded_text(raw, locator_text=locator) == ""


@pytest.mark.p2
def test_clean_multimodal_grounded_text_rejects_multi_line_index_block():
    raw = "Topic A — 12\nTopic B ............ 14, 17\nTopic C – 22"

    assert dialog_service._clean_multimodal_grounded_text(raw) == ""


@pytest.mark.p2
def test_clean_multimodal_grounded_text_keeps_body_text_with_page_numbers():
    """A real body sentence that mentions page numbers must NOT be confused
    with an index entry."""
    raw = "The patient presented with persistent symptoms over 14 days, see also Section 3."

    assert raw in dialog_service._clean_multimodal_grounded_text(raw, locator_text=raw)


@pytest.mark.p2
def test_clean_multimodal_grounded_text_rejects_preamble_only_output():
    """The grounder occasionally emits a meta-introducer with nothing after
    the colon. Treat as no-evidence so the answer pipeline doesn't ground on
    an empty preamble (live failure: model answered 'Yes' to a 'what' question
    because the only grounded text was 'The relevant visible evidence is as
    follows:')."""
    for raw in (
        "The relevant visible evidence is as follows:",
        "Here is the extracted text:",
        "From the images, the relevant content is listed below:",
        "Based on the images, the evidence shown is:",
    ):
        assert dialog_service._clean_multimodal_grounded_text(raw) == "", raw


@pytest.mark.p2
def test_clean_multimodal_grounded_text_keeps_preamble_with_real_content_after():
    raw = "The relevant evidence is as follows: Pericardium 6 (P6) is used for nausea relief."

    cleaned = dialog_service._clean_multimodal_grounded_text(raw)
    assert "Pericardium 6" in cleaned


@pytest.mark.p2
def test_clean_multimodal_grounded_text_strips_section_marker_for_substance_check():
    """`[Section N]` markers should be excluded from substance count, just
    like `[Page N]` markers, so they don't inflate token counts past the
    floor that triggers locator-disjoint rejection."""
    raw = "[Section 2] aaaa"
    locator = "completely unrelated locator text content"

    assert dialog_service._clean_multimodal_grounded_text(raw, locator_text=locator) == ""


@pytest.mark.p2
def test_locator_text_for_grounder_replaces_bracket_template_with_prose():
    """The grounder must not be handed locator text whose header is shaped
    like its required output `[Page N]`. Convert to a parenthesised hint so
    the model can't echo the bracket template back as if it were its own
    extracted evidence."""
    locator = "[Page 72 | locator] Many of you might have used this point in another context."
    out = dialog_service._locator_text_for_grounder(locator)
    assert "[Page 72 | locator]" not in out
    assert "(navigation hint — page 72)" in out
    assert "Many of you might have used this point" in out


@pytest.mark.p2
def test_locator_text_for_grounder_preserves_empty_input():
    assert dialog_service._locator_text_for_grounder("") == ""


@pytest.mark.p2
def test_multimodal_insufficient_visible_evidence_varies_by_mode():
    assert "relevant figures or examples" in dialog_service._multimodal_insufficient_visible_evidence("catalog")
    assert "relevant passage" in dialog_service._multimodal_insufficient_visible_evidence("extraction")


@pytest.mark.p2
def test_multimodal_grounding_failure_answer_falls_back_to_text_for_non_extraction_modes():
    assert dialog_service._multimodal_grounding_failure_answer("catalog") is None
    assert dialog_service._multimodal_grounding_failure_answer("qa") is None
    assert "relevant passage" in dialog_service._multimodal_grounding_failure_answer("extraction")


@pytest.mark.p2
def test_index_grounded_evidence_replaces_page_markers():
    """[Page N] markers are replaced with [Evidence I, Page N] using chunk index."""
    prompt_chunks = [
        {"doc_id": "doc-1", "page_num": 5},
        {"doc_id": "doc-1", "page_num": 6},
    ]
    evidence = "[Page 5] The ecliptical example.\n[Page 6] Continuation."
    indexed = dialog_service._index_grounded_evidence(evidence, prompt_chunks)
    assert "[Evidence 0, Page 5]" in indexed
    assert "[Evidence 1, Page 6]" in indexed
    assert "[Page 5]" not in indexed


@pytest.mark.p2
def test_index_grounded_evidence_replaces_locator_page_markers():
    prompt_chunks = [
        {"doc_id": "doc-1", "page_num": 5},
        {"doc_id": "doc-1", "page_num": 6},
    ]
    evidence = "[Page 5 | locator] Matching passage.\n[Page 6 | nearby] Continuation."
    indexed = dialog_service._index_grounded_evidence(evidence, prompt_chunks)
    assert "[Evidence 0, Page 5]" in indexed
    assert "[Evidence 1, Page 6]" in indexed
    assert "[Page 5 | locator]" not in indexed


@pytest.mark.p2
def test_index_grounded_evidence_preserves_identifier_state():
    prompt_chunks = [{"doc_id": "doc-1", "page_num": 6}]
    evidence = "[Page 6 | Identifier: EXPLICIT:P6] Point text."

    indexed = dialog_service._index_grounded_evidence(evidence, prompt_chunks)

    assert "[Evidence 0, Page 6 | Identifier: EXPLICIT:P6]" in indexed


@pytest.mark.p2
def test_index_grounded_evidence_preserves_unknown_pages():
    """Pages not in prompt_chunks are left unchanged."""
    prompt_chunks = [{"doc_id": "doc-1", "page_num": 5}]
    evidence = "[Page 5] Known. [Page 99] Unknown."
    indexed = dialog_service._index_grounded_evidence(evidence, prompt_chunks)
    assert "[Evidence 0, Page 5]" in indexed
    assert "[Page 99]" in indexed


@pytest.mark.p2
def test_index_grounded_evidence_empty_inputs():
    assert dialog_service._index_grounded_evidence("", []) == ""
    assert dialog_service._index_grounded_evidence(None, []) is None
    assert dialog_service._index_grounded_evidence("no markers", []) == "no markers"
    assert "answer is not clearly visible" in dialog_service._multimodal_insufficient_visible_evidence("qa")


@pytest.mark.p2
def test_repair_bad_citation_formats_normalizes_bare_numeric_markers():
    answer, idx = dialog_service.repair_bad_citation_formats(
        "Acupuncture helps nausea [1]. Ondansetron is also used [ID:2]. Unknown [9].",
        {"chunks": [{}, {}, {}]},
        set(),
    )

    assert "nausea [ID:1]" in answer
    assert "used [ID:2]" in answer
    assert "Unknown [9]" in answer
    assert idx == {1, 2}


@pytest.mark.p2
def test_repair_bad_citation_formats_splits_combined_id_markers():
    answer, idx = dialog_service.repair_bad_citation_formats(
        "Pericardium 6 is relevant [ID:70, ID:20]. Partial [ID:101, ID:2]. Unknown [ID:101, ID:102].",
        {"chunks": [{} for _ in range(100)]},
        set(),
    )

    assert "[ID:70] [ID:20]" in answer
    assert "[ID:70, ID:20]" not in answer
    assert "Partial [ID:2]" in answer
    assert "[ID:101, ID:2]" not in answer
    assert "[ID:101, ID:102]" not in answer
    assert idx == {70, 20, 2}


@pytest.mark.p2
def test_repair_bad_citation_formats_drops_invalid_id_markers_but_keeps_bare_numbers():
    answer, idx = dialog_service.repair_bad_citation_formats(
        "Invalid model citation [ID:70]. Bare bracketed number [9].",
        {"chunks": [{} for _ in range(3)]},
        set(),
    )

    assert "[ID:70]" not in answer
    assert "Bare bracketed number [9]" in answer
    assert idx == set()


@pytest.mark.p2
def test_repair_bad_citation_formats_does_not_rewrite_bare_numeric_lists():
    answer, idx = dialog_service.repair_bad_citation_formats(
        "The range is [1, 2], not a citation list.",
        {"chunks": [{} for _ in range(10)]},
        set(),
    )

    assert "range is [1, 2]" in answer
    assert idx == set()


@pytest.mark.p2
def test_multimodal_generation_config_defaults_temperature_zero():
    assert dialog_service._multimodal_generation_config({}) == {"temperature": 0.0}
    assert dialog_service._multimodal_generation_config({"temperature": 0.2, "top_p": 0.9}) == {
        "temperature": 0.2,
        "top_p": 0.9,
    }


@pytest.mark.p2
def test_fuse_retrieval_chunks_proximity_and_multi_branch_dominate():
    """Chunks appearing in both branches and near prior pages rank highest."""
    global_chunks = [
        {"doc_id": "doc-1", "page_num": 5, "chunk_id": "g5"},
        {"doc_id": "doc-1", "page_num": 23, "chunk_id": "g23"},
    ]
    anchored_chunks = [
        {"doc_id": "doc-1", "page_num": 23, "chunk_id": "a23"},
        {"doc_id": "doc-1", "page_num": 25, "chunk_id": "a25"},
    ]
    prior_chunks = [
        {"doc_id": "doc-1", "page_num": 23},
    ]

    fused = dialog_service._fuse_retrieval_chunks(
        global_chunks, anchored_chunks, prior_chunks=prior_chunks,
    )
    fused_pages = [c["page_num"] for c in fused]
    # Page 23 appears in both branches and is closest to prior — should be first
    assert fused_pages[0] == 23


@pytest.mark.p2
def test_compute_prior_weight_zero_when_no_prior():
    """No prior chunks → weight 0.0 (first turn)."""
    current = [{"doc_id": "doc-1", "page_num": 5, "chunk_id": "c5"}]
    assert dialog_service._compute_prior_weight(current, None) == 0.0
    assert dialog_service._compute_prior_weight(current, []) == 0.0


@pytest.mark.p2
def test_compute_prior_weight_floor_when_no_doc_overlap():
    """Different documents from prior → minimum floor weight, not zero."""
    current = [
        {"doc_id": "doc-2", "page_num": 10, "chunk_id": "c10"},
        {"doc_id": "doc-3", "page_num": 1, "chunk_id": "c1"},
    ]
    prior = [
        {"doc_id": "doc-1", "page_num": 5},
        {"doc_id": "doc-1", "page_num": 6},
    ]
    weight = dialog_service._compute_prior_weight(current, prior)
    assert weight == dialog_service._PRIOR_WEIGHT_FLOOR
    assert weight > 0


@pytest.mark.p2
def test_compute_prior_weight_high_for_same_pages():
    """Same documents, very close pages → high weight."""
    current = [
        {"doc_id": "doc-1", "page_num": 5, "chunk_id": "c5"},
        {"doc_id": "doc-1", "page_num": 6, "chunk_id": "c6"},
        {"doc_id": "doc-1", "page_num": 5, "chunk_id": "c5b"},
        {"doc_id": "doc-1", "page_num": 7, "chunk_id": "c7"},
    ]
    prior = [
        {"doc_id": "doc-1", "page_num": 5},
        {"doc_id": "doc-1", "page_num": 6},
    ]
    weight = dialog_service._compute_prior_weight(current, prior)
    assert weight > 0.8


@pytest.mark.p2
def test_compute_prior_weight_low_for_distant_same_doc():
    """Same document but distant pages should stay near the floor."""
    current = [
        {"doc_id": "doc-1", "page_num": 23, "chunk_id": "c23"},
        {"doc_id": "doc-1", "page_num": 25, "chunk_id": "c25"},
        {"doc_id": "doc-1", "page_num": 27, "chunk_id": "c27"},
        {"doc_id": "doc-2", "page_num": 1, "chunk_id": "c1"},
    ]
    prior = [
        {"doc_id": "doc-1", "page_num": 5},
        {"doc_id": "doc-1", "page_num": 6},
    ]
    weight = dialog_service._compute_prior_weight(current, prior)
    assert weight < 0.3
    high_overlap_weight = dialog_service._compute_prior_weight(
        [{"doc_id": "doc-1", "page_num": 5, "chunk_id": "x"}], prior,
    )
    assert weight < high_overlap_weight


# --- Regression: Multi-turn conversational sequences ---


def _make_chunk(doc_id, page_num, chunk_id=None, content=""):
    """Helper to build chunk dicts for regression tests."""
    cid = chunk_id or f"c-{doc_id}-{page_num}"
    c = {"doc_id": doc_id, "page_num": page_num, "chunk_id": cid}
    if content:
        c["content_with_weight"] = content
    return c


@pytest.mark.p2
class TestMultiTurnRegressionSequence:
    """Exercises the contract acceptance criteria as a multi-turn sequence.

    Simulates the conversational flow through _compute_prior_weight,
    _apply_prior_cluster_bias, and _select_prompt_evidence.
    """

    # Shared document structure: doc-1 has pages 5-6 (ecliptical), 19-28 (spherical figures)
    DOC_ID = "doc-1"

    def _ecliptical_chunks(self):
        return [
            _make_chunk(self.DOC_ID, 5, content="Example ecliptical house division calculated on Baghdad"),
            _make_chunk(self.DOC_ID, 6, content="Continuation of ecliptical calculation"),
        ]

    def _spherical_chunks(self):
        return [
            _make_chunk(self.DOC_ID, 19, content="Figure 1: Regiomontanus houses"),
            _make_chunk(self.DOC_ID, 21, content="Figure 2: Campanus houses"),
            _make_chunk(self.DOC_ID, 23, content="Figure 3: Placidus houses"),
            _make_chunk(self.DOC_ID, 25, content="Figure 4: Koch houses"),
            _make_chunk(self.DOC_ID, 27, content="Figure 5: Topocentric houses"),
            _make_chunk(self.DOC_ID, 28, content="Figure 6: Comparison table"),
        ]

    def test_turn1_factual_no_prior(self):
        """Turn 1: first query, no prior — weight is 0.0."""
        current = self._ecliptical_chunks()
        weight = dialog_service._compute_prior_weight(current, None)
        assert weight == 0.0

    def test_turn2_same_pages_high_weight(self):
        """Turn 2: retrieval returns same pages — high weight."""
        prior = self._ecliptical_chunks()
        current = [
            _make_chunk(self.DOC_ID, 5),
            _make_chunk(self.DOC_ID, 6),
            _make_chunk(self.DOC_ID, 5, chunk_id="c-dup-5"),
        ]
        weight = dialog_service._compute_prior_weight(current, prior)
        assert weight > 0.8

    def test_turn2_different_pages_still_has_local_bias(self):
        """Turn 2: nearby pages remain a meaningful continuation."""
        prior = self._ecliptical_chunks()  # pages 5-6
        current = [
            _make_chunk(self.DOC_ID, 7),
            _make_chunk(self.DOC_ID, 8),
            _make_chunk("doc-2", 1),
        ]
        weight = dialog_service._compute_prior_weight(current, prior)
        assert weight > 0.45

    def test_turn3_distant_pages_low_weight(self):
        """Turn 3: topic broadening inside the same PDF should not look like strong continuity."""
        prior = self._ecliptical_chunks()  # prior was pages 5-6
        current = self._spherical_chunks()  # new retrieval returns pages 19-28
        weight = dialog_service._compute_prior_weight(current, prior)
        assert weight < 0.3
        close_weight = dialog_service._compute_prior_weight(
            self._ecliptical_chunks(), prior,
        )
        assert weight < close_weight

    def test_turn5_nearby_pages_high_weight(self):
        """Turn 5: nearby pages in same document — high weight."""
        prior = [_make_chunk(self.DOC_ID, 23)]
        current = [
            _make_chunk(self.DOC_ID, 21),
            _make_chunk(self.DOC_ID, 23),
            _make_chunk(self.DOC_ID, 25),
            _make_chunk(self.DOC_ID, 27),
        ]
        weight = dialog_service._compute_prior_weight(current, prior)
        assert weight > 0.6

    def test_turn6_fresh_topic_floor_weight(self):
        """Turn 6: completely different document — floor weight only."""
        prior = self._spherical_chunks()  # prior was pages 19-28
        current = [
            _make_chunk("doc-2", 1),
            _make_chunk("doc-2", 2),
            _make_chunk("doc-3", 10),
        ]
        weight = dialog_service._compute_prior_weight(current, prior)
        assert weight == dialog_service._PRIOR_WEIGHT_FLOOR

    # Removed test_prior_cluster_bias_prefers_nearby_pages (2026-06-23): follow-up
    # retrieval no longer re-ranks fresh candidates by proximity to the prior turn's
    # documents. Every KB document is scored by the same measures, so a relevant passage
    # in a DIFFERENT document of the same domain is not suppressed by an already-fetched
    # doc. prior_weight is retained only for downstream evidence-selection continuity
    # (see test_prompt_selection_preserves_new_cluster_on_broadening_follow_up below).

    def test_prompt_selection_preserves_new_cluster_on_broadening_follow_up(self):
        prior = self._ecliptical_chunks()
        chunks = [
            _make_chunk(self.DOC_ID, 5, content="Example ecliptical house division"),
            _make_chunk(self.DOC_ID, 4, content="Figure 1 for ecliptical house division"),
            _make_chunk(self.DOC_ID, 3, content="Baghdad calculation example"),
            _make_chunk(self.DOC_ID, 23, content="Figure 3: spherical house division"),
            _make_chunk(self.DOC_ID, 25, content="Figure 4: spherical house division example"),
            _make_chunk(self.DOC_ID, 27, content="Figure 5: spherical house division comparison"),
        ]
        weight = dialog_service._compute_prior_weight(chunks, prior)

        selected, selection_mode = dialog_service._select_prompt_evidence(
            chunks,
            symbol_sensitive_query=False,
            max_chunks=3,
            prior_chunks=prior,
            query_terms={"spherical", "house", "division"},
            prior_weight=weight,
        )

        selected_pages = [chunk["page_num"] for chunk in selected]
        assert selection_mode != "factual"
        assert any(page in selected_pages for page in (23, 25, 27))


@pytest.mark.p2
def test_get_models_prefers_tenant_embedding_and_vision_rerank_ids(monkeypatch):
    dialog = types.SimpleNamespace(
        tenant_id="tenant-1",
        kb_ids=["kb-1", "kb-2"],
        rerank_id="",
        prompt_config={},
        llm_setting={"tenant_vision_rerank_id": 202},
    )
    kbs = [
        types.SimpleNamespace(embd_id="shared-runtime@VLLM", tenant_embd_id=101, tenant_id="tenant-1"),
        types.SimpleNamespace(embd_id="shared-runtime@VLLM", tenant_embd_id=101, tenant_id="tenant-1"),
    ]
    config_by_id = {
        101: {
            "id": 101,
            "llm_name": "shared-runtime",
            "llm_factory": "VLLM",
            "model_type": "embedding",
        },
        202: {
            "id": 202,
            "llm_name": "shared-runtime",
            "llm_factory": "VLLM",
            "model_type": "vision_rerank",
        },
        303: {
            "id": 303,
            "llm_name": "chat-model",
            "llm_factory": "OpenAI",
            "model_type": "chat",
        },
    }
    bundle_calls = []
    lookup_calls = []

    class _Bundle:
        def __init__(self, tenant_id, model_config, **_kwargs):
            self.tenant_id = tenant_id
            self.model_config = model_config
            bundle_calls.append((tenant_id, model_config["id"], model_config["model_type"]))

        def __bool__(self):
            return True

    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _kb_ids: kbs)
    monkeypatch.setattr(dialog_service, "_resolve_dialog_model_config", lambda _dialog: config_by_id[303])
    monkeypatch.setattr(
        dialog_service,
        "get_model_config_by_id",
        lambda _tenant_id, _model_type, model_id: config_by_id[int(model_id)],
    )

    def _unexpected_lookup(*args):
        lookup_calls.append(args)
        raise AssertionError(f"Unexpected name-based lookup: {args}")

    monkeypatch.setattr(dialog_service, "get_model_config_by_type_and_name", _unexpected_lookup)
    monkeypatch.setattr(dialog_service, "LLMBundle", _Bundle)

    kbs_result, embd_mdl, rerank_mdl, chat_mdl, tts_mdl, vision_rerank_mdl = dialog_service.get_models(dialog)

    assert kbs_result == kbs
    assert rerank_mdl is None
    assert tts_mdl is None
    assert embd_mdl.model_config["id"] == 101
    assert chat_mdl.model_config["id"] == 303
    assert vision_rerank_mdl.model_config["id"] == 202
    assert bundle_calls == [
        ("tenant-1", 101, "embedding"),
        ("tenant-1", 303, "chat"),
        ("tenant-1", 202, "vision_rerank"),
    ]
    assert lookup_calls == []


@pytest.mark.p2
def test_is_vlm_capable_true_for_image2text_model_type():
    from api.db.services import vision_pipeline

    model = types.SimpleNamespace(model_config={"llm_name": "MiniCPM-V", "model_type": "image2text"})
    assert vision_pipeline._is_vlm_capable(model) is True


class _FakeQuery:
    def __init__(self, row):
        self._row = row

    def first(self):
        return self._row


@pytest.mark.p2
def test_is_vlm_capable_true_for_chat_model_with_image2text_tag(monkeypatch):
    from api.db.services import vision_pipeline
    from api.db.services import llm_service

    model = types.SimpleNamespace(model_config={"llm_name": "gemini-2.5-pro", "model_type": "chat"})
    monkeypatch.setattr(
        llm_service.LLMService,
        "query",
        classmethod(lambda cls, **_kw: _FakeQuery(types.SimpleNamespace(tags="LLM,CHAT,1M,IMAGE2TEXT"))),
    )
    assert vision_pipeline._is_vlm_capable(model) is True


@pytest.mark.p2
def test_is_vlm_capable_false_when_db_query_raises(monkeypatch):
    from api.db.services import vision_pipeline
    from api.db.services import llm_service

    class _BrokenQuery:
        def first(self):
            raise RuntimeError("DB unavailable")

    model = types.SimpleNamespace(model_config={"llm_name": "gemini-2.5-pro", "model_type": "chat"})
    monkeypatch.setattr(
        llm_service.LLMService,
        "query",
        classmethod(lambda cls, **_kw: _BrokenQuery()),
    )
    assert vision_pipeline._is_vlm_capable(model) is False


@pytest.mark.p2
def test_is_vlm_capable_false_when_db_query_returns_none(monkeypatch):
    from api.db.services import vision_pipeline
    from api.db.services import llm_service

    model = types.SimpleNamespace(model_config={"llm_name": "gemini-2.5-pro", "model_type": "chat"})
    monkeypatch.setattr(
        llm_service.LLMService,
        "query",
        classmethod(lambda cls, **_kw: _FakeQuery(None)),
    )
    assert vision_pipeline._is_vlm_capable(model) is False


@pytest.mark.p2
def test_is_vlm_capable_false_for_none_model():
    from api.db.services import vision_pipeline

    assert vision_pipeline._is_vlm_capable(None) is False


@pytest.mark.p2
def test_resolve_grounder_model_prefers_per_dialog_vision_grounding_id(monkeypatch):
    from api.db.services import vision_pipeline

    dialog = types.SimpleNamespace(
        tenant_id="tenant-1",
        llm_setting={"vision_grounding_id": "qwen2.5-vl-72b@OpenAI-API-Compatible"},
    )
    chat_mdl = types.SimpleNamespace(
        model_config={"llm_name": "openbmb/MiniCPM-V", "model_type": "image2text"}
    )

    grounder_config = {
        "id": 7,
        "llm_name": "qwen2.5-vl-72b",
        "llm_factory": "OpenAI-API-Compatible",
        "model_type": "image2text",
    }

    def _fake_lookup(tenant_id, model_name):
        assert tenant_id == "tenant-1"
        assert model_name == "qwen2.5-vl-72b@OpenAI-API-Compatible"
        return grounder_config

    class _Bundle:
        def __init__(self, tenant_id, model_config, **_kwargs):
            self.tenant_id = tenant_id
            self.model_config = model_config

    import api.db.joint_services.tenant_model_service as tm_module
    monkeypatch.setattr(tm_module, "get_text_generation_model_config_by_name", _fake_lookup)
    monkeypatch.setattr(vision_pipeline, "LLMBundle", _Bundle)

    resolved = vision_pipeline._resolve_grounder_model(dialog, chat_mdl)
    assert resolved.model_config is grounder_config
    assert resolved.tenant_id == "tenant-1"


@pytest.mark.p2
def test_resolve_grounder_model_prefers_tenant_model_uuid(monkeypatch):
    from api.db.services import vision_pipeline
    import api.db.joint_services.tenant_model_service as tm_module

    model_id = "1234567890abcdef1234567890abcdef"
    dialog = types.SimpleNamespace(
        tenant_id="tenant-1",
        llm_setting={
            "vision_grounding_id": model_id,
            "tenant_vision_grounding_id": model_id,
        },
    )
    grounder_config = {
        "id": model_id,
        "llm_name": "qwen2.5-vl-72b",
        "model_type": "image2text",
    }
    monkeypatch.setattr(
        tm_module,
        "get_model_config_by_id",
        lambda tenant_id, model_type, tenant_model_id: grounder_config,
    )
    monkeypatch.setattr(
        tm_module,
        "get_text_generation_model_config_by_name",
        lambda *_args: pytest.fail("name fallback used despite tenant model UUID"),
    )
    monkeypatch.setattr(
        vision_pipeline,
        "LLMBundle",
        lambda tenant_id, model_config, **_kwargs: types.SimpleNamespace(
            tenant_id=tenant_id, model_config=model_config
        ),
    )

    resolved = vision_pipeline._resolve_grounder_model(dialog, object())
    assert resolved.model_config is grounder_config


@pytest.mark.p2
def test_resolve_grounder_model_rejects_non_vlm_explicit_override(monkeypatch, caplog):
    """A `vision_grounding_id` configured to a text-only model must be
    rejected and fall back to the tenant default rather than silently
    accepted. Without this guard, text-only chat models pass the `images`
    kwarg through and produce fabricated structured output, looking like
    successful grounding."""
    from api.db.services import vision_pipeline

    dialog = types.SimpleNamespace(
        tenant_id="tenant-1",
        llm_setting={"vision_grounding_id": "deepseek-V4@OpenAI-API-Compatible"},
    )
    # chat_mdl is a text-only chat model (not VLM-capable on its own)
    chat_mdl = types.SimpleNamespace(model_config={"llm_name": "deepseek-V4", "model_type": "chat"})

    text_only_grounder_config = {
        "id": 8,
        "llm_name": "deepseek-V4",
        "llm_factory": "OpenAI-API-Compatible",
        "model_type": "chat",
    }
    tenant_default_image2text = {
        "id": 9,
        "llm_name": "gemini-2.5-pro",
        "llm_factory": "OpenAI-API-Compatible",
        "model_type": "image2text",
    }

    def _fake_lookup(tenant_id, model_name):
        return text_only_grounder_config

    def _fake_tenant_default(tenant_id, llm_type):
        return tenant_default_image2text

    class _Bundle:
        def __init__(self, tenant_id, model_config, **_kwargs):
            self.tenant_id = tenant_id
            self.model_config = model_config

    import api.db.joint_services.tenant_model_service as tm_module
    monkeypatch.setattr(tm_module, "get_text_generation_model_config_by_name", _fake_lookup)
    monkeypatch.setattr(vision_pipeline, "get_tenant_default_model_by_type", _fake_tenant_default)
    monkeypatch.setattr(vision_pipeline, "LLMBundle", _Bundle)
    # Bypass the LLMService row lookup inside `_is_vlm_capable` by ensuring
    # the chat model_type doesn't equal image2text — the function then takes
    # the lookup path which will return False for a row-less model.
    monkeypatch.setattr(
        vision_pipeline,
        "_is_vlm_capable",
        lambda model: str((getattr(model, "model_config", {}) or {}).get("model_type", "")).lower() == "image2text",
    )

    with caplog.at_level("WARNING"):
        resolved = vision_pipeline._resolve_grounder_model(dialog, chat_mdl)

    assert resolved is not None
    assert resolved.model_config is tenant_default_image2text
    assert any("not VLM-capable" in rec.message for rec in caplog.records)


@pytest.mark.p2
def test_resolve_grounder_model_returns_chat_mdl_when_vlm_capable(monkeypatch):
    from api.db.services import vision_pipeline

    dialog = types.SimpleNamespace(tenant_id="tenant-1", llm_setting={})
    chat_mdl = types.SimpleNamespace(model_config={"llm_name": "MiniCPM-V", "model_type": "image2text"})

    def _unexpected_default(*_args, **_kwargs):
        raise AssertionError("Should not look up tenant default when chat_mdl is VLM-capable")

    monkeypatch.setattr(vision_pipeline, "get_tenant_default_model_by_type", _unexpected_default)

    resolved = vision_pipeline._resolve_grounder_model(dialog, chat_mdl)
    assert resolved is chat_mdl


@pytest.mark.p2
def test_resolve_grounder_model_falls_back_to_tenant_image2text_default(monkeypatch):
    from api.db.services import vision_pipeline
    from api.db.services import llm_service

    dialog = types.SimpleNamespace(tenant_id="tenant-1", llm_setting={})
    chat_mdl = types.SimpleNamespace(model_config={"llm_name": "text-only-chat", "model_type": "chat"})

    monkeypatch.setattr(
        llm_service.LLMService,
        "query",
        classmethod(lambda cls, **_kw: _FakeQuery(types.SimpleNamespace(tags="LLM,CHAT,128k"))),
    )

    default_config = {"id": 9, "llm_name": "MiniCPM-V", "llm_factory": "VLLM", "model_type": "image2text"}
    monkeypatch.setattr(vision_pipeline, "get_tenant_default_model_by_type", lambda _t, _m: default_config)

    class _Bundle:
        def __init__(self, tenant_id, model_config, **_kwargs):
            self.tenant_id = tenant_id
            self.model_config = model_config

    monkeypatch.setattr(vision_pipeline, "LLMBundle", _Bundle)

    resolved = vision_pipeline._resolve_grounder_model(dialog, chat_mdl)
    assert resolved.model_config is default_config


@pytest.mark.p2
def test_resolve_grounder_model_returns_none_when_no_vlm_available(monkeypatch):
    from api.db.services import vision_pipeline
    from api.db.services import llm_service

    dialog = types.SimpleNamespace(tenant_id="tenant-1", llm_setting={})
    chat_mdl = types.SimpleNamespace(model_config={"llm_name": "text-only-chat", "model_type": "chat"})

    monkeypatch.setattr(
        llm_service.LLMService,
        "query",
        classmethod(lambda cls, **_kw: _FakeQuery(types.SimpleNamespace(tags="LLM,CHAT,128k"))),
    )

    def _raise(*_args, **_kwargs):
        raise Exception("No default IMAGE2TEXT model is set.")

    monkeypatch.setattr(vision_pipeline, "get_tenant_default_model_by_type", _raise)

    assert vision_pipeline._resolve_grounder_model(dialog, chat_mdl) is None


@pytest.mark.p2
def test_resolve_answer_model_returns_chat_mdl():
    from api.db.services import vision_pipeline

    chat_mdl = types.SimpleNamespace(model_config={"llm_name": "gpt-4o", "model_type": "chat"})
    assert vision_pipeline._resolve_answer_model(chat_mdl) is chat_mdl
    assert vision_pipeline._resolve_answer_model(None) is None


def test_repair_collapses_repeated_identical_markers():
    """A marker echoed many times ("[ID:10] [ID:10] …") collapses to one;
    distinct markers are untouched (2026-07-13, German-probe artifact)."""
    from api.db.services.dialog_service import repair_bad_citation_formats

    kbinfos = {"chunks": [{} for _ in range(30)]}
    idx: set = set()
    answer = "BL-23 helps " + " ".join(["[ID:10]"] * 15) + ". Also [ID:9] [ID:18] [ID:9]."
    repaired, _ = repair_bad_citation_formats(answer, kbinfos, idx)
    assert repaired.count("[ID:10]") == 1
    # non-adjacent repeats of different markers are preserved as written
    assert repaired.count("[ID:9]") == 2 and "[ID:18]" in repaired


def test_collapse_repeated_citation_markers_is_reusable_post_attribution():
    """The claim-attribution pass REWRITES the answer after
    repair_bad_citation_formats has run, and can re-emit one marker per claim
    span ("[ID:31]" x9 reached a live answer). The collapse must therefore be a
    reusable helper applied to the attribution output too — not a private step
    of the initial repair."""
    from api.db.services.dialog_service import collapse_repeated_citation_markers

    assert collapse_repeated_citation_markers("x [ID:31] [ID:31] [ID:31].") == "x [ID:31]."
    # distinct markers and legitimate re-citations are untouched
    assert (
        collapse_repeated_citation_markers("a [ID:1] [ID:2] b [ID:1]")
        == "a [ID:1] [ID:2] b [ID:1]"
    )
    assert collapse_repeated_citation_markers("") == ""


def test_finalize_attributed_citations_collapses_before_restoring_artifact_label():
    """Artifact labels must not separate a repeated marker run before collapse."""
    from api.db.services.dialog_service import finalize_attributed_citations

    ledger = dialog_service.EvidenceLedger.from_indexed_evidence(
        "[Evidence 1, Page 17 | Identifier: NOT_APPLICABLE] "
        "Table 17.1 lists BL-15 for sleep.",
        [{}, {}],
    )

    answer = finalize_attributed_citations(
        "BL-15 helps sleep [ID:1] [ID:1] [ID:1].",
        ledger,
    )

    assert answer == "BL-15 helps sleep (Table 17.1) [ID:1]."
    assert answer.count("Table 17.1") == 1
    assert answer.count("[ID:1]") == 1
