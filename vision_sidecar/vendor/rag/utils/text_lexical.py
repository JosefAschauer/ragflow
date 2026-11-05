#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#

"""Import-light TextRAG lexical-vector contract.

This module deliberately does not import ``common.settings``, model adapters,
or search.  It may be loaded while application settings are initialising.
"""

import hashlib
import math
import unicodedata
from typing import Any

from common.doc_store.doc_store_base import SparseVector
from rag.utils.vectorless_rows import is_vectorless_bookkeeping_row

TEXT_LEXICAL_VECTOR_NAME = "text_lexical"
TEXT_LEXICAL_GENERATION_FIELD = "text_lexical_generation_kwd"
# Mirrors FulltextQueryer's current text-field priority.  Changing this list,
# boosts, normalization, hash, or TF formula requires a new generation and an
# explicit migration; it is never silently backfilled at query time.
TEXT_LEXICAL_GENERATION = "rag_tokenizer-nfkc-blake2b32-logtf-v2"
TEXT_LEXICAL_SOURCE_FIELDS = (
    ("title_tks", 10.0),
    ("title_sm_tks", 5.0),
    ("important_kwd", 30.0),
    ("important_tks", 20.0),
    ("question_tks", 20.0),
    ("content_ltks", 2.0),
    ("content_sm_ltks", 1.0),
)
TEXT_LEXICAL_SOURCE_FIELD_NAMES = frozenset(name for name, _weight in TEXT_LEXICAL_SOURCE_FIELDS)


class TextLexicalEncoder:
    """Stable multilingual lexical encoder for ordinary TextRAG collections."""

    generation = TEXT_LEXICAL_GENERATION

    @staticmethod
    def _normalize_text(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, list):
            value = "\n".join(str(item) for item in value if item is not None)
        elif not isinstance(value, str):
            value = str(value)
        return unicodedata.normalize("NFKC", value)

    @staticmethod
    def _token_to_index(token: str) -> int:
        digest = hashlib.blake2b(token.encode("utf-8", "ignore"), digest_size=4).digest()
        return int.from_bytes(digest, byteorder="big", signed=False)

    @classmethod
    def _encode_weighted_parts(cls, parts: list[tuple[Any, float]]) -> SparseVector:
        # Deferred import keeps the module safe during common.settings startup.
        from rag.nlp import rag_tokenizer

        weights: dict[int, float] = {}
        for value, field_weight in parts:
            text = cls._normalize_text(value)
            if not text or field_weight <= 0:
                continue
            counts: dict[str, int] = {}
            for token in rag_tokenizer.tokenize(text).split():
                if token:
                    counts[token] = counts.get(token, 0) + 1
            for token, count in counts.items():
                index = cls._token_to_index(token)
                weights[index] = weights.get(index, 0.0) + field_weight * (1.0 + math.log1p(count))
        indices = sorted(weights)
        return SparseVector(indices=indices, values=[weights[index] for index in indices])

    @classmethod
    def encode_document(cls, payload: dict) -> SparseVector:
        return cls._encode_weighted_parts([(payload.get(field), weight) for field, weight in TEXT_LEXICAL_SOURCE_FIELDS])

    @classmethod
    def encode_query(cls, query: Any, symbol_alias_groups: list[list[str]] | None = None) -> SparseVector:
        from rag.nlp import rag_tokenizer

        parts: list[tuple[Any, float]] = [(query, 1.0)]
        seen_aliases: set[str] = set()
        for group in symbol_alias_groups or []:
            # The first item is the surface spelling already present in the
            # original query.  Encoding it again would make that spelling
            # twice as strong as each equivalent alias.  Add only the
            # alternate forms, deduplicated across concept groups.
            for alias in group[1:]:
                normalized = cls._normalize_text(alias).strip()
                dedupe_key = normalized.casefold()
                if not normalized or dedupe_key in seen_aliases:
                    continue
                seen_aliases.add(dedupe_key)
                token_count = len([token for token in rag_tokenizer.tokenize(normalized).split() if token])
                if token_count:
                    # An alias is one alternate spelling of a concept.  Split
                    # its unit query mass across its tokens so "du mai" does
                    # not outrank a single-token equivalent merely by being
                    # tokenized into two dimensions.
                    parts.append((normalized, 1.0 / token_count))
        return cls._encode_weighted_parts(parts)


def build_text_lexical_vector(payload: dict) -> SparseVector:
    # Invariant 228: a closed-set vector-less row is never read through this vector, and Qdrant's IDF statistics
    # cover every point of the collection, so its text would shift the scores of real chunks.
    if is_vectorless_bookkeeping_row(payload):
        return SparseVector(indices=[], values=[])
    return TextLexicalEncoder.encode_document(payload)


def build_text_lexical_query(query: Any, symbol_alias_groups: list[list[str]] | None = None) -> SparseVector:
    return TextLexicalEncoder.encode_query(query, symbol_alias_groups)
