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
"""Audit image references against storage; optionally requeue damaged docs.

Documents vision-indexed while the sidecar was crashing (pre fail-closed
image2id) carry chunk/vision-point ``img_id`` references whose blobs were
never written to MinIO. At answer time those references surface as broken
image symbols in the UI and `NoSuchKey` errors in the server log.

This audit streams (doc_id, img_id) pairs from the text chunk collection and
the per-KB + legacy vision collections, stat-checks each unique blob, and
reports missing counts per document. With ``--requeue`` every damaged
document is purged (text chunks + vision points, same pre-purge the rerun
endpoint uses) and queued for re-ingestion, which rewrites references under
the fail-closed contract.

Memory-light by construction: counters only, batch scroll, existence cache.
"""
import argparse
import sys
import os
import collections

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from common import settings  # noqa: E402


def iter_refs(collection: str, kb_id: str | None):
    """Yield (doc_id, img_id) from a qdrant collection, streaming."""
    # Invariant 318 (C3-F5 U6, F84): a failed probe raises and aborts the audit before `--requeue` purges anything. A
    # swallowed probe read an unreachable collection as absent, so its damaged documents went unreported.
    if not settings.docStoreConn.index_exist_strict(collection, kb_id):
        return
    client = settings.docStoreConn.client
    offset = None
    while True:
        points, offset = client.scroll(
            collection_name=collection,
            with_payload=["img_id", "doc_id", "kb_id"],
            with_vectors=False,
            limit=1000,
            offset=offset,
        )
        for point in points:
            payload = point.payload or {}
            if kb_id and str(payload.get("kb_id") or "") not in ("", kb_id):
                continue
            img_id = str(payload.get("img_id") or "").strip()
            if img_id:
                yield str(payload.get("doc_id") or ""), img_id
        if offset is None:
            break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--kb", required=True)
    parser.add_argument("--requeue", action="store_true", help="Purge + requeue damaged documents.")
    args = parser.parse_args()

    settings.init_settings()
    # Invariant 318 (C3-F5 U6, sol F4): the scan reads Qdrant's client directly. On another engine every name can probe
    # absent, which would print a clean audit, so refuse instead.
    if not getattr(settings, "DOC_ENGINE_QDRANT", False):
        raise SystemExit("audit_vision_image_refs.py supports only the Qdrant doc engine")

    from api.db.services.document_service import DocumentService
    from api.db.services.knowledgebase_service import KnowledgebaseService
    from rag.nlp import search
    from rag.utils.base64_image import parse_storage_composite_id
    from rag.utils.vision_rag import vision_index_name

    # RC-267 (invariant 291): the dataset's current generation, read strictly.
    generation = KnowledgebaseService.get_vision_generation(args.kb)
    if generation is None:
        raise SystemExit(f"dataset {args.kb} not found")
    collections_to_scan = [
        search.index_name(args.tenant),
        vision_index_name(args.tenant, args.kb, generation=generation),
        vision_index_name(args.tenant),
    ]

    exists_cache: dict[str, bool] = {}

    def blob_exists(img_id: str) -> bool:
        if img_id in exists_cache:
            return exists_cache[img_id]
        parsed = parse_storage_composite_id(img_id)
        ok = False
        if parsed:
            bucket, key = parsed
            try:
                ok = bool(settings.STORAGE_IMPL.obj_exist(bucket=bucket, filename=key))
            except Exception:
                ok = False
        exists_cache[img_id] = ok
        return ok

    total_refs = collections.Counter()
    missing_refs = collections.Counter()
    for collection in collections_to_scan:
        for doc_id, img_id in iter_refs(collection, args.kb):
            total_refs[doc_id] += 1
            if not blob_exists(img_id):
                missing_refs[doc_id] += 1

    damaged = {d: n for d, n in missing_refs.items() if n > 0}
    print(f"unique blobs checked: {len(exists_cache)}; missing: {sum(1 for v in exists_cache.values() if not v)}")
    print(f"documents with references: {len(total_refs)}; damaged: {len(damaged)}")
    for doc_id, n in sorted(damaged.items(), key=lambda x: -x[1]):
        found, doc = DocumentService.get_by_id(doc_id)
        name = doc.name[:60] if found else "(document row missing)"
        run = doc.run if found else "?"
        print(f"  missing={n}/{total_refs[doc_id]} doc={doc_id} run={run} {name}")

    if not args.requeue or not damaged:
        if damaged and not args.requeue:
            print("\nDry run. Re-run with --requeue to purge + re-ingest the damaged documents.")
        return

    from common.constants import TaskStatus

    for doc_id in damaged:
        found, doc = DocumentService.get_by_id(doc_id)
        if not found:
            print(f"skip {doc_id}: document row missing")
            continue
        # RC-267 (sol r1 F-H): the generation is read before any write, so a read error leaves the document untouched.
        doc_generation = KnowledgebaseService.get_vision_generation(doc.kb_id)
        # RC-59 (invariant 219): stop the additive runs before any document or index change.
        if not DocumentService.stop_additive_runs_for_reparse(doc):
            print(f"skip {doc_id}: could not stop its enrichment run; retry")
            continue
        DocumentService.update_by_id(doc_id, {"run": str(TaskStatus.RUNNING.value), "progress": 0, "progress_msg": "", "chunk_num": 0, "token_num": 0})
        # sol r2 R2-3: read again once the document is RUNNING (a settings save now refuses a bump), so the purge
        # names the generation that stays current.
        doc_generation = KnowledgebaseService.get_vision_generation(doc.kb_id)
        DocumentService.delete_tasks_for_reparse(doc)
        if settings.docStoreConn.index_exist(search.index_name(args.tenant), doc.kb_id):
            settings.docStoreConn.delete({"doc_id": doc_id}, search.index_name(args.tenant), doc.kb_id)
        DocumentService.delete_vision_points_by_doc_id(doc_id, args.tenant, doc.kb_id, raise_on_error=True, generation=doc_generation)
        DocumentService.run(args.tenant, doc.to_dict(), {})
        print(f"requeued {doc_id} {doc.name[:50]}")


if __name__ == "__main__":
    main()
