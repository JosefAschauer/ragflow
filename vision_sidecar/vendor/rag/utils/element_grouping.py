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
"""Dataset "Element grouping" mode, resolved for one document (invariant 147f).

Grouping is a DATASET decision: the toggle writes `chunk_token_num = 0` and an empty
`children_delimiter` to the dataset parser config (mirror of the web
`isElementGroupingActive`). A document's own parser_config is a per-document copy that the
per-document dialog can clamp (its chunk-size slider has min 1), so it must not be able to
opt a PDF out of grouping. With grouping on:

- PDF (the layout / vision parse path): always atomic — `chunk_token_num = 0`, no child
  delimiter, children off. `naive._resolve_pdf_atomic_chunk_token_num` still falls back to
  the non-grouping chunk size when the parser that actually ran stamped no reading-order
  ordinals (a non-Docling fallback), exactly as before.
- Every other type: the document's own `chunk_token_num` is honored (text-born types never
  group; `naive._clamp_nongrouping_chunk_token_num` still neutralizes an atomic 0 for them).

Both the chunking step and the enrichment eligibility gate read the SAME effective config,
so they can never disagree about whether a document groups.
"""

import re

_GROUPING_PDF_RE = re.compile(r"\.pdf$", re.IGNORECASE)


def is_element_grouping_active(kb_parser_config) -> bool:
    """Dataset grouping mode: atomic chunks and no child delimiter (web isElementGroupingActive)."""
    kb = kb_parser_config or {}
    try:
        atomic = int(kb.get("chunk_token_num")) == 0
    except (TypeError, ValueError):
        return False
    return atomic and str(kb.get("children_delimiter") or "") == ""


def grouping_effective_parser_config(parser_config, kb_parser_config, filename) -> dict:
    """The document's parser config with the dataset grouping mode applied (a copy; the
    persisted configs are untouched)."""
    effective = dict(parser_config or {})
    if is_element_grouping_active(kb_parser_config) and _GROUPING_PDF_RE.search(str(filename or "")):
        effective["chunk_token_num"] = 0
        effective["children_delimiter"] = ""
        effective["enable_children"] = False
    return effective
