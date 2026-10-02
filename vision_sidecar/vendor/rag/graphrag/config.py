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
"""Provider-neutral GraphRAG extraction-limit resolution.

This module deliberately has no database, provider, or environment lookup.  A
caller supplies the registered/runtime model context and deployment ceilings so
the indexing path and dataset diagnostics use the same arithmetic.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

LEGACY_MAX_COMPLETION_TOKENS = 4096
LEGACY_MAX_PROMPT_TOKENS = 24576
LEGACY_MAX_CONCURRENT_REQUESTS = 4
LEGACY_AUTO_MAX_PARALLEL_DOCUMENTS = 4
LLM_BUNDLE_FALLBACK_CONTEXT = 8192
USABLE_CONTEXT_FRACTION = 0.92
PROMPT_RESERVE_TOKENS = 1024
AUTO_MAX_COMPLETION_TOKENS = 32768
AUTO_MAX_PROMPT_TOKENS = 262144


def _positive_int(value: Any) -> int | None:
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _nonnegative_int(value: Any, default: int) -> int:
    try:
        value = int(value)
    except (TypeError, ValueError):
        return default
    return value if value >= 0 else default


def _token_setting(config: Mapping[str, Any], key: str, legacy_default: int) -> tuple[int, str]:
    """Return the configured value and explicit mode without rewriting omission."""
    if key not in config or config.get(key) is None:
        return legacy_default, "legacy"
    value = _nonnegative_int(config.get(key), legacy_default)
    if value == 0:
        return 0, "auto"
    return value, "manual"


def resolve_graphrag_limits(
    configured: Mapping[str, Any] | None,
    *,
    actual_model_context: int | None,
    max_concurrent_chats: int,
    max_concurrent_process_and_extract_chunk: int,
    fallback_model_context: int = LLM_BUNDLE_FALLBACK_CONTEXT,
) -> dict[str, Any]:
    """Resolve the configured GraphRAG limits into JSON-safe effective limits.

    ``actual_model_context`` is normally ``LLMBundle.max_length`` at runtime or
    the registered model metadata in the dataset GET path.  Invalid values use
    the same 8192-token fallback provided by ``LLMBundle``; provider-specific
    branching belongs at neither call site.
    """
    config: Mapping[str, Any] = configured or {}
    registered_context = _positive_int(actual_model_context) or _positive_int(fallback_model_context) or LLM_BUNDLE_FALLBACK_CONTEXT
    configured_context = _nonnegative_int(config.get("entity_extract_context_window_tokens"), 0)
    if configured_context > 0:
        effective_context = min(configured_context, registered_context)
        context_mode = "manual"
    else:
        effective_context = registered_context
        context_mode = "model"

    usable_context = max(1, math.floor(effective_context * USABLE_CONTEXT_FRACTION))
    completion_configured, completion_mode = _token_setting(config, "entity_extract_max_completion_tokens", LEGACY_MAX_COMPLETION_TOKENS)
    completion_budget = max(1, usable_context - PROMPT_RESERVE_TOKENS)
    if completion_mode == "auto":
        effective_completion = max(
            1,
            min(
                max(512, effective_context // 4),
                AUTO_MAX_COMPLETION_TOKENS,
                completion_budget,
            ),
        )
    else:
        effective_completion = max(1, min(completion_configured, completion_budget))

    prompt_configured, prompt_mode = _token_setting(config, "entity_extract_max_prompt_tokens", LEGACY_MAX_PROMPT_TOKENS)
    prompt_budget = max(1, usable_context - effective_completion)
    if prompt_mode == "auto":
        effective_prompt = max(1, min(AUTO_MAX_PROMPT_TOKENS, prompt_budget))
    else:
        effective_prompt = max(1, min(prompt_configured, prompt_budget))

    deployment_chat_ceiling = _positive_int(max_concurrent_chats) or 1
    configured_requests, request_mode = _token_setting(config, "entity_extract_max_concurrent_requests", LEGACY_MAX_CONCURRENT_REQUESTS)
    if request_mode == "auto":
        # This key has always meant concurrency rather than token auto sizing:
        # zero delegates admission to the existing shared global chat limiter.
        request_mode = "deployment"
        effective_requests = deployment_chat_ceiling
    else:
        effective_requests = min(configured_requests, deployment_chat_ceiling)

    configured_documents = _nonnegative_int(config.get("entity_extract_max_parallel_documents"), 0)
    if configured_documents == 0:
        document_mode = "auto"
        effective_documents = min(LEGACY_AUTO_MAX_PARALLEL_DOCUMENTS, effective_requests)
    else:
        document_mode = "manual"
        effective_documents = min(configured_documents, effective_requests)

    return {
        "context": {
            "configured": configured_context,
            "mode": context_mode,
            "registered": registered_context,
            "effective": effective_context,
            "usable": usable_context,
        },
        "completion_tokens": {
            "configured": completion_configured,
            "mode": completion_mode,
            "effective": effective_completion,
        },
        "prompt_tokens": {
            "configured": prompt_configured,
            "mode": prompt_mode,
            "effective": effective_prompt,
        },
        "request_concurrency": {
            "configured": configured_requests,
            "mode": request_mode,
            "effective": max(1, effective_requests),
        },
        "parallel_documents": {
            "configured": configured_documents,
            "mode": document_mode,
            "effective": max(1, effective_documents),
        },
        "deployment_ceilings": {
            "MAX_CONCURRENT_CHATS": deployment_chat_ceiling,
            "MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK": _positive_int(max_concurrent_process_and_extract_chunk) or 1,
        },
        # The shared chat limiter is process-local. This explicit scope keeps
        # operators from interpreting the ceiling as endpoint-wide.
        "deployment_ceilings_scope": "per_executor_process",
    }
