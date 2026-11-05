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
"""Identity of parsed document chunks (invariant 156)."""

import json

import xxhash


def chunk_identity(text, doc_id, positions=None, ordinal=None) -> str:
    """Chunk id = hash of its text, its document and WHERE it is in the document.

    Upstream hashed text + doc id only, so identical text at different places in one document got
    the same id and every occurrence but the last was overwritten. With atomic chunks (Element
    grouping) that erased every repeated short heading — Yang lost 2,161 of 9,026 chunks
    (2026-09-24). "Where" is the chunk's positions (PDF geometry) AND its ordinal in the upload
    list: positions alone are not unique — child chunks split from one parent inherit the parent's
    positions (gpt-6-astra review), and text-born formats have no geometry at all. Deterministic
    for a given parse."""
    ident = str(text or "") + str(doc_id)
    if positions:
        ident += json.dumps([[int(v) for v in pos] for pos in positions])
    if ordinal is not None:
        ident += f"\x00{ordinal}"
    return xxhash.xxh64(ident.encode("utf-8", "surrogatepass")).hexdigest()


def parse_chunk_id(chunk: dict, doc_id, ordinal=None) -> str:
    """`chunk_identity` of a parser chunk (`content_with_weight` + `position_int`)."""
    return chunk_identity(chunk.get("content_with_weight"), doc_id, chunk.get("position_int"), ordinal)


def dataflow_chunk_id(chunk: dict, doc_id, ordinal) -> str:
    """`chunk_identity` of an ingestion-pipeline chunk (`text` + `positions`)."""
    return chunk_identity(chunk.get("text"), doc_id, chunk.get("positions"), ordinal)


# Invariant 227 (RC-11): marks a stored parent row. A parent carries a dense vector and is stored with available_int=0;
# availability writers that reach a document's rows (the document toggle, the chunk list offering switch targets)
# exclude rows with this field, as they exclude the TOC row by `toc_kwd`.
MOTHER_KIND_FIELD = "mom_kwd"
MOTHER_KIND = "mom"


def mother_chunk_id(mother_text: str, doc_id) -> str:
    """Parent ("mother") chunk id. Upstream hashed the parent text ALONE, so two documents with
    the same parent text overwrote each other's parent across documents. Within one document the
    same parent text is still one parent (children share it) — that de-duplication is intended."""
    return xxhash.xxh64((str(mother_text or "") + "\x00" + str(doc_id)).encode("utf-8", "surrogatepass")).hexdigest()
