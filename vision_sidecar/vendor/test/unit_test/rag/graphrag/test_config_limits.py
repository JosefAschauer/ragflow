#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
"""Pure GraphRAG limit-resolution contracts."""

from rag.graphrag.config import resolve_graphrag_limits


def resolve(config=None, context=32768, chats=10, chunks=10):
    return resolve_graphrag_limits(
        config or {},
        actual_model_context=context,
        max_concurrent_chats=chats,
        max_concurrent_process_and_extract_chunk=chunks,
    )


def test_omitted_values_retain_legacy_token_and_concurrency_behavior():
    limits = resolve()

    assert limits["context"] == {
        "configured": 0,
        "mode": "model",
        "registered": 32768,
        "effective": 32768,
        "usable": 30146,
    }
    assert limits["completion_tokens"] == {"configured": 4096, "mode": "legacy", "effective": 4096}
    assert limits["prompt_tokens"] == {"configured": 24576, "mode": "legacy", "effective": 24576}
    assert limits["request_concurrency"] == {"configured": 4, "mode": "legacy", "effective": 4}
    assert limits["parallel_documents"] == {"configured": 0, "mode": "auto", "effective": 4}


def test_auto_tokens_apply_the_context_safety_rules_and_named_auto_ceilings():
    limits = resolve(
        {
            "entity_extract_max_completion_tokens": 0,
            "entity_extract_max_prompt_tokens": 0,
        },
        context=131072,
    )

    assert limits["completion_tokens"] == {"configured": 0, "mode": "auto", "effective": 32768}
    assert limits["prompt_tokens"] == {"configured": 0, "mode": "auto", "effective": 87818}


def test_manual_token_overrides_have_no_static_upper_maximum_but_remain_context_bounded():
    limits = resolve(
        {
            "entity_extract_max_completion_tokens": 40000,
            "entity_extract_max_prompt_tokens": 270000,
        },
        context=500000,
    )

    assert limits["completion_tokens"]["mode"] == "manual"
    assert limits["completion_tokens"]["effective"] == 40000
    assert limits["prompt_tokens"]["mode"] == "manual"
    assert limits["prompt_tokens"]["effective"] == 270000


def test_context_override_cannot_exceed_registered_model_context():
    limits = resolve({"entity_extract_context_window_tokens": 65536}, context=32768)

    assert limits["context"]["configured"] == 65536
    assert limits["context"]["mode"] == "manual"
    assert limits["context"]["effective"] == 32768


def test_auto_parallel_documents_preserves_the_legacy_four_document_ceiling():
    deployment_only = resolve({"entity_extract_max_concurrent_requests": 0}, chats=10)
    explicit_eight = resolve({"entity_extract_max_concurrent_requests": 8}, chats=10)

    assert deployment_only["request_concurrency"]["effective"] == 10
    assert deployment_only["parallel_documents"] == {"configured": 0, "mode": "auto", "effective": 4}
    assert explicit_eight["request_concurrency"]["effective"] == 8
    assert explicit_eight["parallel_documents"] == {"configured": 0, "mode": "auto", "effective": 4}


def test_manual_parallel_documents_is_bounded_by_effective_request_concurrency():
    limits = resolve(
        {
            "entity_extract_max_concurrent_requests": 3,
            "entity_extract_max_parallel_documents": 99,
        },
        chats=10,
        chunks=7,
    )

    assert limits["parallel_documents"] == {"configured": 99, "mode": "manual", "effective": 3}
    assert limits["deployment_ceilings"] == {
        "MAX_CONCURRENT_CHATS": 10,
        "MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK": 7,
    }
    assert limits["deployment_ceilings_scope"] == "per_executor_process"
