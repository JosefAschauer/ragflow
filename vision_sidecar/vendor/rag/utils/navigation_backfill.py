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
"""Invariant 160 backfill: mark already-ingested navigation content (TOC / back-of-book index) without
re-parsing into the store or re-embedding.

Identity, not geometry heuristics: each parse task of a document is REPLAYED through ingestion's own
Docling call (``rag.app.naive.by_docling``, same page range, language and parser config), which yields
each table's ``docling_self_ref`` in the same task-local numbering as the stored chunk, its parser label
and its positions. Proof gate per document: EVERY stored Docling table chunk must be reproduced (same
task, same self_ref, identical ``position_int``); one mismatch leaves the whole document untouched.
Vision points are stamped by the same rule as at ingestion (``stamp_navigation_units``)."""
from __future__ import annotations

import logging

from rag.nlp import add_positions, unpack_table_artifact
from rag.utils.vision_rag import NAVIGATION_KIND_FIELD, VISION_SOURCE_CHUNK_IDS_FIELD, stamp_navigation_units

TABLE_REF_PREFIX = "#/tables/"


def replayed_tables(tables) -> dict[str, dict]:
    """self_ref -> {navigation_kind, position_int, stored} for one replayed task (parser table tuples).
    ``stored``: the table has content, so ingestion's ``tokenize_table`` wrote a chunk for it (it skips
    empty rows) — such a table MUST exist in the store."""
    out: dict[str, dict] = {}
    for table in tables or ():
        (_img, rows), positions, metadata = unpack_table_artifact(table)
        ref = str(metadata.get("docling_self_ref") or "")
        if not ref:
            continue
        holder: dict = {}
        add_positions(holder, positions or [])
        out[ref] = {"navigation_kind": metadata.get("navigation_kind") or "",
                    "position_int": [list(p) for p in holder.get("position_int", [])],
                    "stored": bool(rows)}
    return out


def prove_and_match(stored_chunks: list[dict], task_of_chunk: dict[str, int], replay_by_task: dict[int, dict]) -> dict:
    """The proof gate, in BOTH directions. ``stored_chunks``: the document's stored chunks (those with a
    Docling table ``docling_self_ref`` are identities); ``task_of_chunk``: chunk id -> index of the parse
    task that created it (Task.chunk_ids); ``replay_by_task``: task index -> ``replayed_tables()``.
    (1) every stored table chunk is reproduced by its task's replay (same self_ref, identical position_int);
    (2) every replayed table with content exists in the store for that task — a partial or empty replay
    cannot pass on the strength of whatever it did reproduce.
    Returns ``{"ok", "navigation": {chunk_id: kind}, "mismatches": [...], "checked"}``; ``ok`` False → no
    stamp at all (``navigation`` empty, fail closed)."""
    navigation: dict[str, str] = {}
    mismatches: list[dict] = []
    checked = 0
    stored_refs_by_task: dict[int, set] = {}
    for chunk in stored_chunks:
        ref = str(chunk.get("docling_self_ref") or "")
        task = task_of_chunk.get(chunk.get("id"))
        if ref.startswith(TABLE_REF_PREFIX) and task is not None:
            stored_refs_by_task.setdefault(task, set()).add(ref)
    for task, replay in replay_by_task.items():
        for ref, row in (replay or {}).items():
            if ref.startswith(TABLE_REF_PREFIX) and row.get("stored") and ref not in stored_refs_by_task.get(task, set()):
                mismatches.append({"ref": ref, "task": task, "why": "replayed table not in the store"})
    for chunk in stored_chunks:
        ref = str(chunk.get("docling_self_ref") or "")
        if not ref.startswith(TABLE_REF_PREFIX):
            continue
        checked += 1
        cid = chunk.get("id")
        task = task_of_chunk.get(cid)
        if task is None:
            mismatches.append({"id": cid, "ref": ref, "why": "chunk not listed by any parse task"})
            continue
        replay = (replay_by_task.get(task) or {}).get(ref)
        if replay is None:
            mismatches.append({"id": cid, "ref": ref, "task": task, "why": "self_ref not reproduced"})
            continue
        stored_pos = [list(p) for p in (chunk.get("position_int") or [])]
        if stored_pos != replay["position_int"]:
            mismatches.append({"id": cid, "ref": ref, "task": task, "why": "position differs",
                               "stored": stored_pos, "replayed": replay["position_int"]})
            continue
        if replay["navigation_kind"]:
            navigation[cid] = replay["navigation_kind"]
    ok = not mismatches
    return {"ok": ok, "navigation": navigation if ok else {}, "mismatches": mismatches, "checked": checked}


def plan_vision_stamps(points: dict, text_chunks: list[dict], navigation: dict[str, str]) -> dict:
    """Point key (e.g. ``(collection, point_id)``) -> navigation kind, by the ingestion rule: a point is navigation iff it has source
    chunks and all of them are navigation. ``text_chunks`` = all the document's stored text chunks (a
    page point's sources are every chunk of its page, so a mixed page stays unmarked)."""
    kinds = [{"id": c.get("id"), NAVIGATION_KIND_FIELD: navigation.get(c.get("id"))} for c in text_chunks]
    units = [{"_pid": pid, VISION_SOURCE_CHUNK_IDS_FIELD: list(p.get(VISION_SOURCE_CHUNK_IDS_FIELD) or [])} for pid, p in points.items()]
    stamp_navigation_units(units, kinds)
    return {u["_pid"]: u[NAVIGATION_KIND_FIELD] for u in units if u.get(NAVIGATION_KIND_FIELD)}


def log_report(doc_name: str, report: dict) -> None:
    logging.info("navigation backfill %s: checked=%d ok=%s navigation=%d mismatches=%d",
                 doc_name, report.get("checked", 0), report.get("ok"), len(report.get("navigation") or {}),
                 len(report.get("mismatches") or []))
