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

"""KB-wide structure-graph merge task (W5, invariant 230).

Triggered when the user POSTs to ``/datasets/<id>/index`` with a structure index type. W5 is the only writer of
the dataset-scope (``scope_kwd="dataset"``) entity/relation rows.

Key design (``docs/develop/audits/prodbug_round4_20261025/design_RC12d_core.md``):
  - A pair is ``(compile_kwd, template_id)``: the key the dataset row id is hashed from. Pairs are discovered from
    entity AND relation rows of both scopes, so a relation-only pair and a pair whose sources are gone are found.
  - Ownership: merge-all (``structure``) owns every pair; a per-kind task owns a pair whose template's current kind is
    its kind, or, for an invalidated template, whose rows carry its kind.
  - Every owned pair is rebuilt from its doc rows, or emptied (invalidated template, ``tree``, no output), through
    ``replace_rows``: the new rows are stored before the stale ones are deleted.
  - One Redis lease per KB (``structure_dataset:{kb}``) guards every dataset-row write and the published set; the
    structure wipe takes the same lease.
  - A successful build rewrites ``Knowledgebase.structure_published`` (what KB-wide compiled expansion reads).
  - Resulting dataset rows are searchable (``available_int=1``).
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Callable, Optional

import xxhash

from common import settings
from common.misc_utils import hashable_key, thread_pool_exec
from rag.advanced_rag.knowlege_compile._common import (
    encode as _encode,
)
from rag.advanced_rag.knowlege_compile._common import (
    stable_row_id as _stable_row_id,
)
from rag.advanced_rag.knowlege_compile._common import (
    tokenize_for_search as _tokenize_for_search,
)
from rag.nlp import search
from rag.svr.task_executor_refactor.embedding_utils import EmbeddingUtils
from rag.svr.task_executor_refactor.task_context import TaskContext
from rag.utils.doc_store_replace import replace_rows

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_BUCKET_COUNT = 256
_PAGE_SIZE = 1000
_SCOPE_KWD_DOC = "doc"
_SCOPE_KWD_DATASET = "dataset"
_EMBED_BATCH_SIZE = 32
_EMBED_MAX_IN_FLIGHT = 4
_BUCKET_MERGE_MAX_IN_FLIGHT = 4
# W5 never merges a hierarchy; its dataset rows are emptied (invariant 230).
_TREE_COMPILE_KWD = "tree"
# The string a dataset row id is hashed from; unique within a pair's scope, so it is the replace listing's sort.
_STRUCTURE_KEY_FIELD = "structure_key_kwd"
# Pair discovery and the source scan page with an explicit sort (ES pages past 10k with search_after on it).
_SOURCE_SORT = ("doc_id", "name_kwd", "from_entity_kwd", "to_entity_kwd")

# The KB structure lease (invariant 230): value ``<owner>:<uuid>``, bounded acquire, token-checked renew.
_LEASE_TIMEOUT_S = 600
_LEASE_ACQUIRE_TIMEOUT_S = 5

_TASK_TYPE_TO_KIND = {
    "structure_graph": "knowledge_graph",
    "structure_mindmap": "mind_map",
    "timeline": "timeline",
    "session_graph": "session_graph",
    "session_essence": "session_essence",
}

STRUCTURE_MERGE_TASK_TYPES = frozenset(
    {
        "structure_graph",
        "structure_mindmap",
        "timeline",
        "session_graph",
        "session_essence",
        "structure",
    }
)


def is_structure_merge_task(task_type: str) -> bool:
    return (task_type or "").lower() in STRUCTURE_MERGE_TASK_TYPES


# ---------------------------------------------------------------------------
# The KB structure lease
# ---------------------------------------------------------------------------


def structure_dataset_lock_key(kb_id: str) -> str:
    return f"structure_dataset:{kb_id}"


class StructureLeaseLost(RuntimeError):
    """This writer no longer holds the KB structure lease; it writes nothing further."""


class StructureLease:
    """The one lease over a KB's dataset structure rows and published set (invariant 230).

    Held by a W5 build and by the structure wipe. ``renew`` raises :class:`StructureLeaseLost` before the write it
    guards. There is no datastore fence: a write already in flight when the lease expires can still land.

    The lock keeps its token thread-locally: acquire, renew and release must all run on one thread (the event loop
    thread for a build; never inside ``thread_pool_exec``)."""

    def __init__(self, kb_id: str, owner: str, blocking_timeout: float = _LEASE_ACQUIRE_TIMEOUT_S):
        from rag.utils.redis_conn import RedisDistributedLock

        self.kb_id = kb_id
        self._lock = RedisDistributedLock(
            structure_dataset_lock_key(kb_id),
            lock_value=f"{owner}:{uuid.uuid4().hex}",
            timeout=_LEASE_TIMEOUT_S,
            blocking_timeout=blocking_timeout,
        )

    def acquire(self) -> bool:
        try:
            return bool(self._lock.acquire())
        except Exception:
            logging.exception("structure lease: acquire failed for kb=%s", self.kb_id)
            return False

    def renew(self) -> None:
        if not self._lock.renew():
            raise StructureLeaseLost(f"lost the dataset structure lease of kb={self.kb_id}")

    def release(self) -> None:
        try:
            self._lock.release()
        except Exception:
            logging.exception("structure lease: release failed for kb=%s", self.kb_id)


def publish_structure_entries(
    kb_id: str,
    lease: StructureLease,
    *,
    rebuilt: list[dict],
    owned: set[tuple[str, str]],
    replace_all: bool,
) -> None:
    """Rewrite the KB's published set under ``lease``.

    ``replace_all`` (merge-all): the set becomes exactly ``rebuilt``. Otherwise the entries of the ``owned``
    ``(template_id, compile_kwd)`` pairs are replaced by ``rebuilt`` and every other entry is kept."""
    from api.db.services.knowledgebase_service import KnowledgebaseService

    if replace_all:
        entries = list(rebuilt)
    else:
        current = KnowledgebaseService.get_structure_published(kb_id)
        entries = [e for e in current if (e.get("template_id"), e.get("compile_kwd")) not in owned] + list(rebuilt)
    lease.renew()
    KnowledgebaseService.set_structure_published(kb_id, entries)


def unpublish_structure_kind(kb_id: str, lease: StructureLease, kind: str | None) -> None:
    """The wipe's published-set write: drop the entries of ``kind`` (its stored kind), or all of them."""
    from api.db.services.knowledgebase_service import KnowledgebaseService

    if kind is None:
        entries: list[dict] = []
    else:
        entries = [e for e in KnowledgebaseService.get_structure_published(kb_id) if e.get("kind") != kind]
    lease.renew()
    KnowledgebaseService.set_structure_published(kb_id, entries)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _index_name(tenant_id: str) -> str:
    return search.index_name(tenant_id)


def _dataset_entity_row_id(kb_id: str, compile_kwd: str, template_id: str | None, name: str) -> str:
    return _stable_row_id(name, kb_id, compile_kwd, template_id or "", _SCOPE_KWD_DATASET)


def _relation_key(src: str, tgt: str, rel_type: str) -> str:
    return f"{src.lower()} -> {rel_type.lower()} -> {tgt.lower()}"


def _dataset_relation_row_id(kb_id: str, compile_kwd: str, template_id: str | None, src: str, tgt: str, rel_type: str) -> str:
    return _stable_row_id(_relation_key(src, tgt, rel_type), kb_id, compile_kwd, template_id or "", _SCOPE_KWD_DATASET)


def _pair_scope(kb_id: str, compile_kwd: str, template_id: str) -> dict:
    """The dataset rows of one pair. It carries no kind: the row id is hashed without one."""
    return {
        "kb_id": [kb_id],
        "scope_kwd": [_SCOPE_KWD_DATASET],
        "compile_kwd": [compile_kwd],
        "compilation_template_ids": [template_id],
        "knowledge_graph_kwd": ["entity", "relation"],
    }


def _template_ids(raw) -> list[str]:
    if isinstance(raw, list):
        return [t for t in raw if isinstance(t, str) and t]
    if isinstance(raw, str) and raw:
        return [raw]
    return []


# ---------------------------------------------------------------------------
# Document-store I/O
# ---------------------------------------------------------------------------


async def _index_search(
    tenant_id: str,
    kb_id: str,
    condition: dict,
    fields: list[str],
    limit: int = 10000,
    offset: int = 0,
    sort_fields: tuple[str, ...] = (),
) -> list[dict]:
    from common.doc_store.doc_store_base import OrderByExpr

    index = _index_name(tenant_id)
    # Invariant 318: a failed probe raises, like a failed search (invariant 172). An empty list would end a scan
    # early, so a pair would be rebuilt from partial sources or not emptied at all.
    if not settings.docStoreConn.index_exist_strict(index, kb_id):
        return []
    order_by = OrderByExpr()
    for field_name in sort_fields:
        order_by.asc(field_name)
    # Invariant 172: a failed search raises. An empty list is only a real "no rows".
    res = await thread_pool_exec(
        settings.docStoreConn.search,
        fields,
        [],
        condition,
        [],
        order_by,
        offset,
        limit,
        index,
        [kb_id],
    )
    field_map = settings.docStoreConn.get_fields(res, fields) or {}
    return list(field_map.values())


async def _scan_pages(tenant_id: str, kb_id: str, condition: dict, fields: list[str], renew: Callable[[], None]):
    """Every row ``condition`` matches, page by page in ``_SOURCE_SORT`` order; renews the lease per page."""
    offset = 0
    while True:
        renew()
        rows = await _index_search(tenant_id, kb_id, condition, fields, limit=_PAGE_SIZE, offset=offset, sort_fields=_SOURCE_SORT)
        if not rows:
            return
        yield rows
        if len(rows) < _PAGE_SIZE:
            return
        offset += _PAGE_SIZE


async def _refresh_index(tenant_id: str, kb_id: str) -> None:
    """Refresh search visibility once after a merge.

    Raises when the refresh fails (an exception, or ``False`` as ES/OpenSearch return)."""
    refresh_idx = getattr(settings.docStoreConn, "refresh_idx", None)
    if not callable(refresh_idx):
        return
    result = await thread_pool_exec(refresh_idx, _index_name(tenant_id))
    if result is False:
        raise RuntimeError(f"structure_merge: final index refresh reported failure for kb={kb_id}")


async def _embed_rows(embd_mdl, rows: list[dict], texts: list[str]) -> None:
    """Embed rows in bounded concurrent batches and attach vectors in order."""
    if not embd_mdl or not rows:
        return

    semaphore = asyncio.Semaphore(_EMBED_MAX_IN_FLIGHT)

    async def _embed_batch(start: int):
        async with semaphore:
            return start, await _encode(embd_mdl, texts[start : start + _EMBED_BATCH_SIZE])

    tasks = [_embed_batch(start) for start in range(0, len(rows), _EMBED_BATCH_SIZE)]
    results = await asyncio.gather(*tasks)
    for start, vectors in results:
        for offset, vector in enumerate(vectors):
            if vector is not None and len(vector) > 0:
                rows[start + offset][f"q_{len(vector)}_vec"] = list(vector)


async def _disabled_doc_ids(kb_id: str) -> set[str]:
    from api.db.services.document_service import DocumentService

    return await thread_pool_exec(DocumentService.get_disabled_doc_ids_by_kb_id, kb_id)


# ---------------------------------------------------------------------------
# Merge logic
# ---------------------------------------------------------------------------


def _bucket_id(name: str, bucket_count: int = _BUCKET_COUNT) -> int:
    """Determine the hash bucket for an entity name."""
    return xxhash.xxh64(name.encode("utf-8", "surrogatepass")).intdigest() % bucket_count


async def _merge_bucket(
    tenant_id: str,
    kb_id: str,
    compile_kwd: str,
    template_id: str | None,
    bucket_rows: list[dict],
    embd_mdl,
    structure_kind: str | None = None,
) -> list[dict]:
    """Flush one bucket: group by (name, type), merge, build dataset rows.

    Returns the list of entity/relation rows to insert.
    """
    from rag.advanced_rag.knowlege_compile.structure import _struct_entity_name

    # Group by (name, type)
    groups: dict[tuple[str, str], list[dict]] = {}
    for row in bucket_rows:
        payload = json.loads(row.get("content_with_weight") or "{}")
        name = _struct_entity_name(payload) or ""
        typ = payload.get("type", "other")
        key = (name.lower(), str(typ).strip())
        groups.setdefault(key, []).append(row)

    rows_out: list[dict] = []
    embedding_texts: list[str] = []
    for (name_lower, typ), rows in groups.items():
        # Collect all source_chunk_ids, doc_ids, and original-cased names
        all_chunks: list[str] = []
        all_docs: list[str] = []
        all_descriptions: list[str] = []
        all_original_names: list[str] = []
        seen_chunks: set[str] = set()
        seen_docs: set[str] = set()
        seen_descriptions: set[str] = set()
        seen_original_names: set[str] = set()
        mention_count = 0
        for r in rows:
            payload = json.loads(r.get("content_with_weight") or "{}")
            chunks = r.get("source_chunk_ids") or []
            for c in chunks:
                c_key = hashable_key(c)
                if c_key not in seen_chunks:
                    all_chunks.append(c)
                    seen_chunks.add(c_key)
            doc = r.get("doc_id") or ""
            doc_key = hashable_key(doc)
            if doc and doc_key not in seen_docs:
                all_docs.append(doc)
                seen_docs.add(doc_key)
            mention_count += int(r.get("mention_count_int") or payload.get("mention_count", 1))
            desc = payload.get("description", "")
            desc_key = hashable_key(desc)
            if desc and desc_key not in seen_descriptions:
                all_descriptions.append(desc)
                seen_descriptions.add(desc_key)
            orig = _struct_entity_name(payload) or ""
            if orig and orig not in seen_original_names:
                all_original_names.append(orig)
                seen_original_names.add(orig)

        # Use the longest description (most complete) and best original-cased name
        best_desc = max(all_descriptions, key=len) if all_descriptions else name_lower
        best_orig_name = max(all_original_names, key=len) if all_original_names else name_lower
        payload_out = {"name": best_orig_name, "type": typ, "description": best_desc, "mention_count": mention_count}
        ltks, sm_ltks = _tokenize_for_search(best_desc)

        row_id = _dataset_entity_row_id(kb_id, compile_kwd, template_id, name_lower)
        row = {
            "id": row_id,
            "content_with_weight": json.dumps(payload_out, ensure_ascii=False),
            "compile_kwd": compile_kwd,
            "knowledge_graph_kwd": "entity",
            "scope_kwd": _SCOPE_KWD_DATASET,
            "doc_id": kb_id,
            "kb_id": kb_id,
            "name_kwd": name_lower,
            # Invariant 230: the id's seed, unique in the pair's scope; the replace listing sorts on it.
            _STRUCTURE_KEY_FIELD: name_lower,
            "source_chunk_ids": all_chunks,
            "doc_ids_kwd": all_docs,
            "content_ltks": ltks,
            "content_sm_ltks": sm_ltks,
            "mention_count_int": mention_count,
            "available_int": 1,
        }
        if template_id:
            row["compilation_template_ids"] = [template_id]
        if structure_kind:
            row["compilation_template_kind_kwd"] = str(structure_kind)
        rows_out.append(row)
        embedding_texts.append(best_desc)

    await _embed_rows(embd_mdl, rows_out, embedding_texts)
    # Invariant 171: these entity/relation rows are searchable (available_int=1).
    await thread_pool_exec(EmbeddingUtils.attach_sparse_vectors, rows_out)

    return rows_out


async def _merge_relations(
    tenant_id: str,
    kb_id: str,
    compile_kwd: str,
    template_id: str | None,
    rel_bucket_rows: list[dict],
    embd_mdl,
    structure_kind: str | None = None,
) -> list[dict]:
    """Group doc-graph relation rows by (src, rel_type, tgt) and merge.

    Each group produces one dataset-scoped relation row.  Duplicate
    ``source_chunk_ids`` and ``doc_ids`` are deduplicated per group.
    When *embd_mdl* is provided the best description is re-embedded and
    stored as ``q_<dim>_vec``, matching the entity path.
    """
    groups: dict[tuple[str, str, str], list[dict]] = {}
    for row in rel_bucket_rows:
        payload = json.loads(row.get("content_with_weight") or "{}")
        src = (payload.get("from") or row.get("from_entity_kwd") or "").strip().lower()
        tgt = (payload.get("to") or row.get("to_entity_kwd") or "").strip().lower()
        rel_type = (payload.get("type") or "related").strip().lower()
        key = (src, rel_type, tgt)
        groups.setdefault(key, []).append(row)

    rows_out: list[dict] = []
    embedding_texts: list[str] = []
    for (src, rel_type, tgt), rows in groups.items():
        all_chunks: list[str] = []
        all_docs: list[str] = []
        # Use the longest description for tokenization
        all_desc: list[str] = []
        seen_chunks: set[str] = set()
        seen_docs: set[str] = set()
        seen_desc: set[str] = set()
        for r in rows:
            payload = json.loads(r.get("content_with_weight") or "{}")
            chunks = r.get("source_chunk_ids") or []
            for c in chunks:
                c_key = hashable_key(c)
                if c_key not in seen_chunks:
                    all_chunks.append(c)
                    seen_chunks.add(c_key)
            doc = r.get("doc_id") or ""
            doc_key = hashable_key(doc)
            if doc and doc_key not in seen_docs:
                all_docs.append(doc)
                seen_docs.add(doc_key)
            desc = payload.get("description") or f"{src} {rel_type} {tgt}"
            desc_key = hashable_key(desc)
            if desc_key not in seen_desc:
                all_desc.append(desc)
                seen_desc.add(desc_key)
        best_desc = max(all_desc, key=len)
        ltks, sm_ltks = _tokenize_for_search(best_desc)

        row_id = _dataset_relation_row_id(kb_id, compile_kwd, template_id, src, tgt, rel_type)
        row = {
            "id": row_id,
            # Invariant 230 (D7.2): the merged relation keeps its best description.
            "content_with_weight": json.dumps({"from": src, "to": tgt, "type": rel_type, "description": best_desc}, ensure_ascii=False),
            "compile_kwd": compile_kwd,
            "knowledge_graph_kwd": "relation",
            "scope_kwd": _SCOPE_KWD_DATASET,
            "doc_id": kb_id,
            "kb_id": kb_id,
            "from_entity_kwd": src,
            "to_entity_kwd": tgt,
            _STRUCTURE_KEY_FIELD: _relation_key(src, tgt, rel_type),
            "source_chunk_ids": all_chunks,
            "doc_ids_kwd": all_docs,
            "content_ltks": ltks,
            "content_sm_ltks": sm_ltks,
            "available_int": 1,
        }
        if template_id:
            row["compilation_template_ids"] = [template_id]
        if structure_kind:
            row["compilation_template_kind_kwd"] = str(structure_kind)
        rows_out.append(row)
        embedding_texts.append(best_desc)

    await _embed_rows(embd_mdl, rows_out, embedding_texts)
    # Invariant 171: these entity/relation rows are searchable (available_int=1).
    await thread_pool_exec(EmbeddingUtils.attach_sparse_vectors, rows_out)

    return rows_out


async def _replace_pair(tenant_id: str, kb_id: str, compile_kwd: str, template_id: str, rows: list[dict], renew: Callable[[], None]) -> None:
    """Store ``rows`` as the pair's whole dataset content (``[]`` empties it). The lease is renewed before the
    listing, before the insert and before the stale delete; a refused insert deletes nothing (invariant 228)."""
    renew()
    await replace_rows(
        _pair_scope(kb_id, compile_kwd, template_id),
        rows,
        (_STRUCTURE_KEY_FIELD,),
        _index_name(tenant_id),
        kb_id,
        f"structure_merge kb={kb_id} compile_kwd={compile_kwd} template={template_id}",
        check=renew,
    )


async def _build_pair(
    tenant_id: str,
    kb_id: str,
    compile_kwd: str,
    template_id: str,
    structure_kind: str | None,
    embd_mdl,
    disabled_doc_ids: set[str],
    renew: Callable[[], None],
) -> int:
    """Rebuild one pair from its doc rows and replace its dataset rows. Returns the number of output rows (zero
    empties the pair). Any store failure raises (invariant 172)."""
    condition = {
        "compile_kwd": [compile_kwd],
        "knowledge_graph_kwd": ["entity", "relation"],
        "compilation_template_ids": [template_id],
        # Dataset-level rows are this task's output and never its input.
        "scope_kwd": [_SCOPE_KWD_DOC],
    }
    fields = [
        "id",
        "content_with_weight",
        "source_chunk_ids",
        "doc_id",
        "name_kwd",
        "knowledge_graph_kwd",
        "mention_count_int",
        "compilation_template_ids",
        "from_entity_kwd",
        "to_entity_kwd",
    ]
    buckets: list[list] = [[] for _ in range(_BUCKET_COUNT)]
    rel_buckets: list[list] = [[] for _ in range(_BUCKET_COUNT)]
    source_count = 0
    async for rows in _scan_pages(tenant_id, kb_id, condition, fields, renew):
        for row in rows:
            if str(row.get("doc_id") or "") in disabled_doc_ids:
                continue
            # D7.1: classify by the stored kind; a relation without from/to is still a relation.
            if row.get("knowledge_graph_kwd") == "relation":
                payload = json.loads(row.get("content_with_weight") or "{}")
                rsrc = (payload.get("from") or row.get("from_entity_kwd") or "").strip().lower()
                rtgt = (payload.get("to") or row.get("to_entity_kwd") or "").strip().lower()
                rtype = (payload.get("type") or "related").strip().lower()
                rel_buckets[_bucket_id(f"{rsrc}:{rtype}:{rtgt}")].append(row)
                source_count += 1
            else:
                name = row.get("name_kwd", "")
                if not name:
                    continue
                buckets[_bucket_id(name)].append(row)
                source_count += 1

    output: list[dict] = []

    async def _merge_buckets(bucket_rows, merge_fn):
        non_empty = [rows for rows in bucket_rows if rows]
        for start in range(0, len(non_empty), _BUCKET_MERGE_MAX_IN_FLIGHT):
            renew()
            merged = await asyncio.gather(*(merge_fn(rows) for rows in non_empty[start : start + _BUCKET_MERGE_MAX_IN_FLIGHT]))
            for rows in merged:
                output.extend(rows)

    await _merge_buckets(
        buckets,
        lambda rows: _merge_bucket(tenant_id, kb_id, compile_kwd, template_id, rows, embd_mdl, structure_kind),
    )
    await _merge_buckets(
        rel_buckets,
        lambda rows: _merge_relations(tenant_id, kb_id, compile_kwd, template_id, rows, embd_mdl, structure_kind),
    )
    logging.info(
        "structure_merge: kb=%s compile_kwd=%s template=%s source_rows=%d output_rows=%d",
        kb_id,
        compile_kwd,
        template_id,
        source_count,
        len(output),
    )
    await _replace_pair(tenant_id, kb_id, compile_kwd, template_id, output, renew)
    return len(output)


async def _collect_structure_pairs(tenant_id: str, kb_id: str, renew: Callable[[], None]) -> dict[tuple[str, str], set[str]]:
    """Distinct ``(compile_kwd, template_id)`` pairs of entity OR relation rows of either scope, each with the set of
    stored kinds (``compilation_template_kind_kwd``) seen on its rows. An unstamped row adds no kind."""
    index = _index_name(tenant_id)
    # Invariant 318: a failed probe raises; an empty map would let a merge-all publish an empty set.
    if not settings.docStoreConn.index_exist_strict(index, kb_id):
        return {}

    # No scope_kwd filter: legacy doc rows predate the field, and dataset rows whose sources are gone must still be
    # found so their pair is emptied.
    fields = ["id", "compile_kwd", "compilation_template_ids", "compilation_template_kind_kwd"]
    pairs: dict[tuple[str, str], set[str]] = {}
    async for rows in _scan_pages(tenant_id, kb_id, {"knowledge_graph_kwd": ["entity", "relation"]}, fields, renew):
        for row in rows:
            compile_kwd = row.get("compile_kwd")
            if not isinstance(compile_kwd, str) or not compile_kwd:
                continue
            kind = row.get("compilation_template_kind_kwd")
            for tid in _template_ids(row.get("compilation_template_ids")):
                kinds = pairs.setdefault((compile_kwd, tid), set())
                if isinstance(kind, str) and kind:
                    kinds.add(kind)
    return pairs


def _resolve_embedding(ctx: TaskContext):
    """The KB's dataset vectors use ``tenant_embd_id`` first, then ``embd_id`` (D7.3)."""
    from api.db.joint_services.tenant_model_service import get_model_config_by_id, resolve_model_config
    from api.db.services.knowledgebase_service import KnowledgebaseService
    from api.db.services.llm_service import LLMBundle
    from common.constants import LLMType

    ok, kb = KnowledgebaseService.get_by_id(ctx.kb_id)
    if not ok or not kb:
        raise RuntimeError(f"Knowledge base {ctx.kb_id} not found")
    if getattr(kb, "tenant_embd_id", None):
        model_config = get_model_config_by_id(kb.tenant_id, LLMType.EMBEDDING, str(kb.tenant_embd_id))
    else:
        model_config = resolve_model_config(ctx.tenant_id, LLMType.EMBEDDING.value, kb.embd_id)
    return LLMBundle(ctx.tenant_id, model_config, lang=ctx.language)


async def run_structure_merge(ctx: TaskContext) -> None:
    """Entry point — called from task_handler.py when ``is_structure_merge_task`` matches."""
    progress = ctx.progress_cb
    task_type = (ctx.task_type or "").lower()
    target_kind = _TASK_TYPE_TO_KIND.get(task_type)
    merge_all = task_type == "structure"

    try:
        embd_mdl = _resolve_embedding(ctx)
    except Exception:
        logging.exception("structure_merge: failed to bind embedding model for kb=%s", ctx.kb_id)
        progress(-1, "Failed to bind embedding model — aborting.")
        return

    # Non-blocking, on the loop thread: the lock's token is thread-local, and every renew runs here too.
    lease = StructureLease(ctx.kb_id, str(ctx.id), blocking_timeout=0)
    if not lease.acquire():
        progress(-1, "A dataset structure build or wipe holds the lease; try again when it has finished.")
        return
    try:
        await _run_locked(ctx, progress, task_type, target_kind, merge_all, embd_mdl, lease)
    except StructureLeaseLost as e:
        # Task-local settlement needs no lease: the -1 and its message still land.
        logging.error("structure_merge: %s; stopped before the next write", e)
        progress(-1, f"Stopped: {e}. Nothing further was written; run the merge again.")
    finally:
        lease.release()


async def _run_locked(ctx, progress, task_type, target_kind, merge_all, embd_mdl, lease: StructureLease) -> None:
    from api.db.services.compilation_template_service import CompilationTemplateService

    renew = lease.renew
    progress(0.0, "Scanning structure rows...")
    try:
        pairs = await _collect_structure_pairs(ctx.tenant_id, ctx.kb_id, renew)
    except StructureLeaseLost:
        raise
    except Exception as e:
        logging.exception("structure_merge: structure row scan failed for kb=%s", ctx.kb_id)
        progress(-1, f"Failed to scan structure rows: {e}")
        return

    failed: list[str] = []
    # (compile_kwd, template_id, rebuild?, kind to stamp)
    owned: list[tuple[str, str, bool, Optional[str]]] = []
    for (compile_kwd, template_id), stored_kinds in sorted(pairs.items()):
        try:
            saved = CompilationTemplateService.get_saved(template_id, ctx.tenant_id)
        except Exception:
            # Invariant 172: a failed lookup is a failure, not "invalidated"; the pair is neither built nor emptied.
            logging.exception("structure_merge: failed to resolve template %s", template_id)
            failed.append(f"{template_id} (template lookup failed)")
            continue
        current_kind = ((saved.get("kind") or "").strip() or None) if saved else None
        if merge_all:
            is_owner = True
        elif saved:
            is_owner = current_kind == target_kind
        else:
            # An invalidated template has no kind; the kinds stamped on its rows decide.
            is_owner = target_kind in stored_kinds
        if is_owner:
            owned.append((compile_kwd, template_id, bool(saved) and compile_kwd != _TREE_COMPILE_KWD, current_kind))

    kind_label = "all kinds" if merge_all else (target_kind or task_type)
    if failed:
        # Invariant 172/230: ownership is undecidable while a lookup fails, so the build fails before any write.
        progress(-1, f"No dataset structure was built or emptied; failed: {', '.join(failed)}")
        return
    if not owned:
        if merge_all and not ctx.has_canceled_func(ctx.id):
            # No pair exists at all: a merge-all still clears a stale published set (not after a cancel).
            publish_structure_entries(ctx.kb_id, lease, rebuilt=[], owned=set(), replace_all=True)
        progress(1.0, f"No structure pairs for {kind_label}.")
        return

    disabled_doc_ids = await _disabled_doc_ids(ctx.kb_id)
    total = len(owned)
    done = 0
    rebuilt_entries: list[dict] = []
    for i, (compile_kwd, template_id, rebuild, structure_kind) in enumerate(owned):
        if ctx.has_canceled_func(ctx.id):
            if failed:
                # Invariant 172: a cancel must not turn an earlier failure into success.
                progress(-1, f"Cancelled after {done}/{total} dataset graph(s); failed: {', '.join(failed)}")
            else:
                progress(1.0, f"Cancelled after {done}/{total} dataset graph(s).")
            return
        progress(0.05 + 0.9 * (i / total), f"{'Building' if rebuild else 'Emptying'} dataset graph {i + 1}/{total} ...")
        try:
            if rebuild:
                written = await _build_pair(
                    ctx.tenant_id, ctx.kb_id, compile_kwd, template_id, structure_kind, embd_mdl, disabled_doc_ids, renew
                )
                if written:
                    rebuilt_entries.append({"template_id": template_id, "compile_kwd": compile_kwd, "kind": structure_kind})
            else:
                logging.info("structure_merge: emptying kb=%s compile_kwd=%s template=%s", ctx.kb_id, compile_kwd, template_id)
                await _replace_pair(ctx.tenant_id, ctx.kb_id, compile_kwd, template_id, [], renew)
            done += 1
        except StructureLeaseLost:
            raise
        except Exception:
            failed.append(f"{compile_kwd}/{template_id}")
            logging.exception("structure_merge: build failed for kb=%s compile_kwd=%s template=%s", ctx.kb_id, compile_kwd, template_id)

    try:
        await _refresh_index(ctx.tenant_id, ctx.kb_id)
    except Exception as e:
        logging.exception("structure_merge: final index refresh failed for kb=%s", ctx.kb_id)
        progress(-1, f"Built {done}/{total} dataset graph(s) but the index refresh failed: {e}")
        return

    if failed:
        # A failed build leaves the published set as it was.
        progress(-1, f"Built {done}/{total} dataset graph(s); failed: {', '.join(failed)}")
        return
    if ctx.has_canceled_func(ctx.id):
        # A cancel that arrived during the last pair or the refresh: the rows may be rewritten, the published set is
        # not (invariant 230).
        progress(1.0, f"Cancelled after {done}/{total} dataset graph(s).")
        return
    owned_keys = {(template_id, compile_kwd) for compile_kwd, template_id, _r, _k in owned}
    # On the loop thread (the lease token is thread-local); one short MySQL read and write.
    publish_structure_entries(ctx.kb_id, lease, rebuilt=rebuilt_entries, owned=owned_keys, replace_all=merge_all)
    progress(1.0, f"Built {done}/{total} dataset graph(s) for {kind_label}.")
