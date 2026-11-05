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
"""Invariant 229 (RC-12 (c)): structure-compile entity/relation rows are structure-API rows.

They share `knowledge_graph_kwd` entity/relation with GraphRAG and visual-graph rows but carry `compile_kwd`. KG
legs, ranked retrieval, the GraphRAG wipe and edge delete, and the visual-graph alignment exclude them. Import-light
on purpose (the API service and harnesses that stub `rag.nlp` load it); `rag.nlp.search` re-exports it.
"""

import logging
import threading

# The `knowledge_graph_kwd` values a structure compile writes as per-entity/per-relation rows.
STRUCTURE_GRAPH_ROW_KINDS = ("entity", "relation")

# Engines whose adapter expresses the structure-row exclusions (`must_not` absence of `compile_kwd`). A positive list:
# OceanBase/SeekDB keep `compile_kwd` in `extra` and drop the predicate. Infinity expresses the absence; its adapter
# logs every `must_not` equality it drops on its own.
ENGINES_EXPRESSING_STRUCTURE_EXCLUSION = frozenset({"elasticsearch", "opensearch", "qdrant", "infinity"})

_unexpressed_exclusions_warned: set[tuple[str, str]] = set()
_unexpressed_exclusions_lock = threading.Lock()


def warn_if_structure_exclusion_unexpressed(exclusion: str) -> None:
    """Log once per process per (engine, exclusion) when the doc engine cannot express a structure-row exclusion,
    so the operator learns the rows were NOT excluded there instead of assuming they were."""
    from common import settings

    engine = (getattr(settings, "DOC_ENGINE", "") or "").strip().lower()
    if engine in ENGINES_EXPRESSING_STRUCTURE_EXCLUSION:
        return
    with _unexpressed_exclusions_lock:
        if (engine, exclusion) in _unexpressed_exclusions_warned:
            return
        _unexpressed_exclusions_warned.add((engine, exclusion))
    logging.warning("doc engine %r cannot express the structure-row exclusion for %s; structure entity/relation rows are NOT excluded there (invariant 229)", engine, exclusion)
