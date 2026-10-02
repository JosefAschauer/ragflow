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

from __future__ import annotations

from typing import Literal


JINA_V4_RETRIEVAL_PROFILE = "jina_v4_retrieval"
_JINA_V4_RETRIEVAL_MODEL_NAMES = {
    "jinaai/jina-embeddings-v4",
    "jinaai/jina-embeddings-v4-vllm-retrieval",
}


def normalize_profile_name(profile_name: str | None) -> str:
    return (profile_name or "").strip().lower()


def uses_explicit_jina_v4_retrieval_profile(profile_name: str | None) -> bool:
    return normalize_profile_name(profile_name) == JINA_V4_RETRIEVAL_PROFILE


def is_known_jina_v4_retrieval_model(model_name: str | None) -> bool:
    return (model_name or "").strip().lower() in _JINA_V4_RETRIEVAL_MODEL_NAMES


def is_jina_v4_retrieval_profile(profile_name: str | None, model_name: str | None) -> bool:
    normalized_profile = normalize_profile_name(profile_name)
    return normalized_profile == JINA_V4_RETRIEVAL_PROFILE or is_known_jina_v4_retrieval_model(model_name)


def format_retrieval_text(text: str, *, mode: Literal["query", "passage"]) -> str:
    prefix = "Query: " if mode == "query" else "Passage: "
    if text[: len(prefix)].lower() == prefix.lower():
        return text
    return f"{prefix}{text}"
