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
"""Visual-graph grounding harvest (slice 4, opt-in per KB).

A grounded chat turn is the strongest alignment evidence the system ever
produces: a VLM looked at the pixels of specific crops while answering a
real question about specific concepts. This module folds that by-product
into the visual graph:

- CHAT SIDE (``maybe_push_harvest``): when the KB opted in
  (``parser_config.visual_graph_harvest``), the turn's symbol-lexicon
  concepts (question, KB-resolved domains — the same fail-closed resolution
  chat itself uses) × the CITED vision chunks' point ids are pushed into a
  Redis SET — pair-deduplicating, so repeated harvests are idempotent and
  cost one SADD each. This function may NEVER raise into the chat path.

- BUILD SIDE (``read_harvest``): the next visual-graph build reads the set
  and writes the pairs as ``depicted_in`` edges with ``source="grounding"``
  and the strongest weight tier. Entries never expire on read failure —
  they are only consumed by a successful build (``clear_harvest``).
"""

from __future__ import annotations

import json
import logging

HARVEST_KEY_TEMPLATE = "visual_graph:harvest:{kb_id}"


def _vision_point_ids(chunks: list[dict]) -> list[str]:
    """Cited chunks that came from the vision side, by their point id.

    A vision chunk is recognizable by its image linkage (img_id) or the
    vision scope/source markers the fusion path stamps — structural fields,
    not content heuristics.
    """
    out: list[str] = []
    for chunk in chunks or []:
        if not isinstance(chunk, dict):
            continue
        is_vision = bool(chunk.get("img_id")) or str(chunk.get("modality") or "") == "vision" or "vision" in str(chunk.get("source_branch") or "")
        cid = str(chunk.get("chunk_id") or chunk.get("id") or "")
        if is_vision and cid:
            out.append(cid)
    return out


def maybe_push_harvest(*, kb_ids: list[str], question: str, cited_chunks: list[dict]) -> int:
    """Push (concept, vision point id) pairs for opted-in KBs. Never raises."""
    try:
        if not kb_ids or not question:
            return 0
        from api.db.services.knowledgebase_service import KnowledgebaseService
        from api.db.services.vision_pipeline import detect_symbol_domains
        from rag.utils.redis_conn import REDIS_CONN
        from rag.utils.symbol_lexicon import get_symbol_lexicon

        opted_in = [
            kb_id
            for kb_id in kb_ids
            if (lambda got: got[0] and ((got[1].parser_config or {}).get("visual_graph_harvest") or False))(KnowledgebaseService.get_by_id(kb_id))
        ]
        if not opted_in:
            return 0
        point_ids = _vision_point_ids(cited_chunks)
        if not point_ids:
            return 0
        domains = detect_symbol_domains(opted_in)
        if not domains:
            return 0
        concepts = sorted(get_symbol_lexicon().concepts_in_text(question, domains))
        if not concepts:
            return 0
        pushed = 0
        for kb_id in opted_in:
            key = HARVEST_KEY_TEMPLATE.format(kb_id=kb_id)
            for concept in concepts:
                for pid in point_ids:
                    REDIS_CONN.sadd(key, json.dumps([concept, pid], ensure_ascii=False))
                    pushed += 1
        if pushed:
            logging.info("visual_graph harvest: pushed %d concept×crop pair(s) for %s", pushed, opted_in)
        return pushed
    except Exception:
        logging.warning("visual_graph harvest push failed (non-fatal)", exc_info=True)
        return 0


def read_harvest(kb_id: str) -> list[tuple[str, str]]:
    """Pending (concept, point_id) pairs for a KB; malformed entries skipped loudly."""
    from rag.utils.redis_conn import REDIS_CONN

    key = HARVEST_KEY_TEMPLATE.format(kb_id=kb_id)
    pairs: list[tuple[str, str]] = []
    for member in REDIS_CONN.smembers(key) or []:
        try:
            entity, pid = json.loads(member if isinstance(member, str) else member.decode("utf-8"))
            pairs.append((str(entity), str(pid)))
        except Exception:
            logging.warning("visual_graph harvest: skipping malformed entry %r", member)
    return sorted(set(pairs))


def clear_harvest(kb_id: str) -> None:
    """Consume the set after a SUCCESSFUL build (delete the key)."""
    from rag.utils.redis_conn import REDIS_CONN

    key = HARVEST_KEY_TEMPLATE.format(kb_id=kb_id)
    try:
        REDIS_CONN.delete(key)
    except Exception:
        logging.warning("visual_graph harvest: failed to clear %s (will re-fold next build — idempotent)", key)
