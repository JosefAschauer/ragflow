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

from collections import Counter
import logging
import time
from typing import Iterable

from common import settings
from common.doc_store.doc_store_base import OrderByExpr
from rag.nlp import search
from rag.utils.redis_conn import RedisDistributedLock
from rag.utils.vision_rag import vision_index_name


ARTIFACT_GC_LOCK_TIMEOUT = 300
ARTIFACT_GC_PAGE_SIZE = 1000
ARTIFACT_GC_MAX_PAGES = 1000
ARTIFACT_GC_SAMPLE_LIMIT = 50
ARTIFACT_GC_DEFAULT_MIN_AGE_SECONDS = 7 * 24 * 60 * 60
UNSCOPED_ARTIFACT_BUCKETS = ("imagetemps", "sandbox-artifacts")


def _artifact_gc_lock_key(tenant_id: str, kb_id: str) -> str:
    return f"storage_artifact_gc_report:{tenant_id}:{kb_id}"


def _vision_collection_names(tenant_id: str, kb_id: str) -> list[str]:
    # RC-267 (invariant 291): the dataset's current generation (strict read; an error stops the report) plus
    # legacy. Images referenced only by an older generation become collectable: nothing reads that generation.
    from api.db.services.knowledgebase_service import KnowledgebaseService

    generation = KnowledgebaseService.get_vision_generation(kb_id)
    if generation is None:
        return [vision_index_name(tenant_id)]
    return list(dict.fromkeys([vision_index_name(tenant_id, kb_id, generation=generation), vision_index_name(tenant_id)]))


def _normalize_image_id(image_id: str | None) -> tuple[str, str] | None:
    if not image_id:
        return None
    parts = image_id.split("-", 1)
    if len(parts) != 2:
        return None
    bucket, key = parts
    if not bucket or not key:
        return None
    return bucket, key


def _sample_entries(entries: Iterable[tuple[str, str]], limit: int = ARTIFACT_GC_SAMPLE_LIMIT) -> list[dict]:
    items = sorted(entries)
    return [{"bucket": bucket, "key": key} for bucket, key in items[:limit]]


def _page_img_ids(index_name: str, kb_id: str, query: dict, *, tenant_id: str) -> list[tuple[str, str]]:
    """Scan a doc-store index for canonical and display image references.

    Returns an empty list when the index is empty. Pages through results in
    `ARTIFACT_GC_PAGE_SIZE` chunks. doc_id is included so callers can
    map dangling references back to the documents that need re-ingestion.

    Invariant 318 (C3-F5 U6, F30): the list must be complete, because `--apply` deletes every stored object it does
    not name. The scan ends on a page with no hits, not on a page whose hits carry none of the fields (graph rows have
    no doc_id or image, and `get_fields` drops them). Reaching `ARTIFACT_GC_MAX_PAGES` full pages raises instead of
    returning a partial list.
    """
    pairs: list[tuple[str, str]] = []
    for page in range(ARTIFACT_GC_MAX_PAGES + 1):
        chunks = settings.docStoreConn.search(
            ["doc_id", "img_id", "display_img_id"],
            [],
            query,
            [],
            OrderByExpr(),
            page * ARTIFACT_GC_PAGE_SIZE,
            ARTIFACT_GC_PAGE_SIZE,
            index_name,
            [kb_id],
        )
        if not settings.docStoreConn.get_doc_ids(chunks):
            return pairs
        if page == ARTIFACT_GC_MAX_PAGES:
            raise RuntimeError(
                f"Artifact GC img_id scan of index={index_name} kb={kb_id} has more than "
                f"{ARTIFACT_GC_MAX_PAGES} pages of {ARTIFACT_GC_PAGE_SIZE} rows; the reference list would be partial, "
                "so nothing is reported or deleted"
            )
        fields = settings.docStoreConn.get_fields(chunks, ["doc_id", "img_id", "display_img_id"])
        for value in fields.values():
            doc_id = value.get("doc_id", "") or ""
            for field in ("img_id", "display_img_id"):
                if value.get(field):
                    pairs.append((doc_id, value[field]))
    raise AssertionError("unreachable: the loop returns or raises")


def collect_text_chunk_image_ids(tenant_id: str, kb_id: str) -> list[tuple[str, str]]:
    return _page_img_ids(
        search.index_name(tenant_id),
        kb_id,
        {"kb_id": kb_id},
        tenant_id=tenant_id,
    )


def collect_vision_image_ids(tenant_id: str, kb_id: str) -> list[tuple[str, str]]:
    if not getattr(settings, "DOC_ENGINE_QDRANT", False):
        return []

    pairs: list[tuple[str, str]] = []
    for collection_name in _vision_collection_names(tenant_id, kb_id):
        # Invariant 318 (C3-F5 U6, F30): a failed probe or scan raises. A skipped collection would leave its images
        # out of the reference list, and `--apply` would delete them as orphans.
        if not settings.docStoreConn.index_exist_strict(collection_name, kb_id):
            continue
        pairs.extend(
            _page_img_ids(
                collection_name,
                kb_id,
                {"kb_id": kb_id},
                tenant_id=tenant_id,
            )
        )
    return pairs


def collect_referenced_artifacts(tenant_id: str, kb_id: str) -> dict:
    text_pairs = collect_text_chunk_image_ids(tenant_id, kb_id)
    vision_pairs = collect_vision_image_ids(tenant_id, kb_id)

    referenced_objects: set[tuple[str, str]] = set()
    # object → set of doc_ids that reference it. Used to map dangling refs
    # back to the documents the operator should re-ingest.
    docs_by_object: dict[tuple[str, str], set[str]] = {}
    normalization_errors: list[str] = []
    reference_counter: Counter[str] = Counter()

    for doc_id, image_id in text_pairs + vision_pairs:
        normalized = _normalize_image_id(image_id)
        if normalized is None:
            normalization_errors.append(image_id)
            continue
        referenced_objects.add(normalized)
        reference_counter[normalized[0]] += 1
        if doc_id:
            docs_by_object.setdefault(normalized, set()).add(doc_id)

    return {
        "objects": referenced_objects,
        "docs_by_object": docs_by_object,
        "text_image_id_count": len(text_pairs),
        "vision_image_id_count": len(vision_pairs),
        "normalization_errors": sorted(set(normalization_errors)),
        "by_bucket": dict(sorted(reference_counter.items())),
    }


def collect_stored_kb_artifacts(
    kb_id: str,
    *,
    now_ts: float,
    min_age_seconds: int,
) -> dict:
    all_stored_objects: set[tuple[str, str]] = set()
    stored_objects: set[tuple[str, str]] = set()
    bucket_counter: Counter[str] = Counter()
    too_new_count = 0
    missing_timestamp_count = 0
    bucket_mismatch_count = 0
    bucket_mismatch_sample: list[tuple[str, str]] = []

    for entry in settings.STORAGE_IMPL.iter_objects(bucket=kb_id):
        bucket = (entry or {}).get("bucket")
        key = (entry or {}).get("key")
        if not bucket or not key:
            continue
        if bucket != kb_id:
            bucket_mismatch_count += 1
            if len(bucket_mismatch_sample) < ARTIFACT_GC_SAMPLE_LIMIT:
                bucket_mismatch_sample.append((bucket, key))
            continue
        all_stored_objects.add((bucket, key))
        last_modified_ts = entry.get("last_modified_ts")
        if last_modified_ts is None:
            missing_timestamp_count += 1
        elif (now_ts - float(last_modified_ts)) < min_age_seconds:
            too_new_count += 1
            continue
        stored_objects.add((bucket, key))
        bucket_counter[bucket] += 1

    return {
        "all_objects": all_stored_objects,
        "objects": stored_objects,
        "too_new_count": too_new_count,
        "missing_timestamp_count": missing_timestamp_count,
        "bucket_mismatch_count": bucket_mismatch_count,
        "bucket_mismatch_sample": _sample_entries(bucket_mismatch_sample),
        "by_bucket": dict(sorted(bucket_counter.items())),
    }


def _collect_kb_artifact_inventory(
    tenant_id: str,
    kb_id: str,
    *,
    min_age_seconds: int,
    now_ts: float,
) -> tuple[dict, dict, set, set, dict, set]:
    """Shared inventory pass used by both report and apply paths.

    Returns: (referenced, stored, orphan_objects, dangling_objects,
              dangling_by_doc, referenced_outside_kb).
    """
    referenced = collect_referenced_artifacts(tenant_id, kb_id)
    stored = collect_stored_kb_artifacts(kb_id, now_ts=now_ts, min_age_seconds=min_age_seconds)

    referenced_objects = referenced["objects"]
    stored_objects = stored["objects"]
    all_stored_objects = stored.get("all_objects") or stored_objects
    orphan_objects = stored_objects - referenced_objects
    dangling_objects = {
        entry for entry in referenced_objects
        if entry[0] == kb_id and entry not in all_stored_objects
    }
    docs_by_object = referenced.get("docs_by_object") or {}
    dangling_by_doc: dict[str, int] = {}
    for entry in dangling_objects:
        for doc_id in docs_by_object.get(entry, ()):  # type: ignore[arg-type]
            dangling_by_doc[doc_id] = dangling_by_doc.get(doc_id, 0) + 1
    referenced_outside_kb = {entry for entry in referenced_objects if entry[0] != kb_id}
    return referenced, stored, orphan_objects, dangling_objects, dangling_by_doc, referenced_outside_kb


def apply_kb_artifact_gc_cleanup(
    tenant_id: str,
    kb_id: str,
    *,
    min_age_seconds: int = ARTIFACT_GC_DEFAULT_MIN_AGE_SECONDS,
    dry_run: bool = True,
    now_ts: float | None = None,
) -> dict:
    """Delete orphan MinIO objects for a single dataset.

    An orphan is an object in the kb's own bucket that NO chunk in any
    index references AND that is at least `min_age_seconds` old (default
    7 days). The age threshold is a safety margin against deleting objects
    mid-creation by a concurrent ingestion.

    Dangling references (chunks pointing at missing storage objects) are
    NOT addressed by this function — they require re-ingesting the source
    document so the parser rewrites both the index entry and the storage
    object atomically. The returned summary includes a `dangling_by_doc`
    list so the operator can drive that step manually.

    When `dry_run=True` (default), enumerates the orphans without deleting
    anything. When `dry_run=False`, deletes each orphan via
    `settings.STORAGE_IMPL.rm(bucket, key)`. Each deletion is wrapped in
    try/except — individual failures are recorded but do not abort the
    overall sweep. The dataset-scoped Redis lock prevents concurrent GC
    runs against the same kb.
    """
    now_ts = float(now_ts if now_ts is not None else time.time())
    lock_key = _artifact_gc_lock_key(tenant_id, kb_id)
    lock = RedisDistributedLock(lock_key, timeout=ARTIFACT_GC_LOCK_TIMEOUT, blocking_timeout=1)
    if not lock.acquire():
        raise RuntimeError(f"Storage artifact GC apply lock busy for kb {kb_id}")

    try:
        (
            _referenced,
            stored,
            orphan_objects,
            dangling_objects,
            dangling_by_doc,
            _referenced_outside_kb,
        ) = _collect_kb_artifact_inventory(
            tenant_id, kb_id,
            min_age_seconds=min_age_seconds,
            now_ts=now_ts,
        )

        deleted: list[tuple[str, str]] = []
        failed: list[tuple[str, str, str]] = []

        if not dry_run:
            for bucket, key in sorted(orphan_objects):
                try:
                    settings.STORAGE_IMPL.rm(bucket, key)
                    deleted.append((bucket, key))
                    logging.info(
                        "Artifact GC apply: removed orphan %s/%s for kb %s",
                        bucket, key, kb_id,
                    )
                except Exception as exc:
                    failed.append((bucket, key, repr(exc)))
                    logging.exception(
                        "Artifact GC apply: failed to remove %s/%s for kb %s",
                        bucket, key, kb_id,
                    )

        return {
            "mode": "dry-run" if dry_run else "apply",
            "tenant_id": tenant_id,
            "kb_id": kb_id,
            "generated_at_ts": now_ts,
            "min_age_seconds": min_age_seconds,
            "lock_key": lock_key,
            "stored_candidates": {
                "count": len(stored["objects"]),
                "too_new_count": stored["too_new_count"],
                "missing_timestamp_count": stored["missing_timestamp_count"],
                "bucket_mismatch_count": stored["bucket_mismatch_count"],
            },
            "orphans": {
                "count": len(orphan_objects),
                "sample": _sample_entries(orphan_objects),
            },
            "dangling": {
                "count": len(dangling_objects),
                "by_doc": {
                    "doc_count": len(dangling_by_doc),
                    "all_doc_ids": sorted(dangling_by_doc.keys()),
                },
                "reason": (
                    "Chunks reference these img_ids but the backing MinIO "
                    "objects do not exist. Re-ingest the affected documents "
                    "so the parser rewrites both index and storage together. "
                    "This function does NOT delete dangling references — "
                    "deleting the chunks would lose evidence; re-ingestion "
                    "fixes the storage side without losing data."
                ),
            },
            "deleted": {
                "count": len(deleted),
                "sample": [{"bucket": b, "key": k} for b, k in deleted[:ARTIFACT_GC_SAMPLE_LIMIT]],
            },
            "failed": {
                "count": len(failed),
                "sample": [
                    {"bucket": b, "key": k, "error": err}
                    for b, k, err in failed[:ARTIFACT_GC_SAMPLE_LIMIT]
                ],
            },
        }
    finally:
        lock.release()


def collect_kb_artifact_gc_report(
    tenant_id: str,
    kb_id: str,
    *,
    min_age_seconds: int = ARTIFACT_GC_DEFAULT_MIN_AGE_SECONDS,
    now_ts: float | None = None,
) -> dict:
    now_ts = float(now_ts if now_ts is not None else time.time())
    lock_key = _artifact_gc_lock_key(tenant_id, kb_id)
    lock = RedisDistributedLock(lock_key, timeout=ARTIFACT_GC_LOCK_TIMEOUT, blocking_timeout=1)
    if not lock.acquire():
        raise RuntimeError(f"Storage artifact GC report lock busy for kb {kb_id}")

    try:
        (
            referenced,
            stored,
            orphan_objects,
            dangling_objects,
            dangling_by_doc,
            referenced_outside_kb,
        ) = _collect_kb_artifact_inventory(
            tenant_id, kb_id,
            min_age_seconds=min_age_seconds,
            now_ts=now_ts,
        )
        referenced_objects = referenced["objects"]
        stored_objects = stored["objects"]

        return {
            "mode": "report",
            "tenant_id": tenant_id,
            "kb_id": kb_id,
            "generated_at_ts": now_ts,
            "min_age_seconds": min_age_seconds,
            "lock_key": lock_key,
            "referenced": {
                "count": len(referenced_objects),
                "text_image_id_count": referenced["text_image_id_count"],
                "vision_image_id_count": referenced["vision_image_id_count"],
                "by_bucket": referenced["by_bucket"],
                "normalization_error_count": len(referenced["normalization_errors"]),
                "normalization_errors": referenced["normalization_errors"][:ARTIFACT_GC_SAMPLE_LIMIT],
                "outside_kb_count": len(referenced_outside_kb),
                "outside_kb_sample": _sample_entries(referenced_outside_kb),
            },
            "stored_candidates": {
                "count": len(stored_objects),
                "by_bucket": stored["by_bucket"],
                "too_new_count": stored["too_new_count"],
                "missing_timestamp_count": stored["missing_timestamp_count"],
                "bucket_mismatch_count": stored["bucket_mismatch_count"],
                "bucket_mismatch_sample": stored["bucket_mismatch_sample"],
                "sample": _sample_entries(stored_objects),
            },
            "orphans": {
                "count": len(orphan_objects),
                "sample": _sample_entries(orphan_objects),
            },
            "dangling": {
                "count": len(dangling_objects),
                "sample": _sample_entries(dangling_objects),
                "reason": (
                    "Chunks reference these img_ids but the backing MinIO "
                    "objects do not exist. Re-ingest the affected documents "
                    "so the parser rewrites both index and storage together."
                ),
                # `by_doc` is a histogram of doc_id → number of stale refs
                # owned by that doc. The operator re-ingests the listed
                # documents to clear all dangling refs.
                "by_doc": {
                    "doc_count": len(dangling_by_doc),
                    "top_offenders": [
                        {"doc_id": doc_id, "stale_ref_count": count}
                        for doc_id, count in sorted(
                            dangling_by_doc.items(),
                            key=lambda item: (-item[1], item[0]),
                        )[:ARTIFACT_GC_SAMPLE_LIMIT]
                    ],
                    "all_doc_ids": sorted(dangling_by_doc.keys()),
                },
            },
            "unsupported_namespaces": {
                "global_buckets": list(UNSCOPED_ARTIFACT_BUCKETS),
                "reason": (
                    "Per-KB report mode only scans the dataset-owned bucket/prefix. "
                    "Global namespaces such as imagetemps and sandbox-artifacts need "
                    "a global sweeper before orphan candidates can be claimed safely."
                ),
            },
        }
    finally:
        lock.release()
