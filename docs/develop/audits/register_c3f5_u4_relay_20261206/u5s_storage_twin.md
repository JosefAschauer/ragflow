# U5-S storage twin check: prod S1-S4 (read-only, revision 2)

Prod: /home/jo/rf/ragflow_p1/.worktrees/c3f5 @72c7cd722. Lab vendored copies: vision_sidecar/vendor. minio_conn.py, azure_spn_conn.py and settings.py are byte-identical to prod. scripts/audit_vision_image_refs.py differs (cmp: line 44; its obj_exist call is at line 100, prod line 108).

Method: codegraph callers (ObjectExists, ObjExist, ObjectSize, PurgeDocument, storeChunkImage); awk over non-test Go for `.ObjectExists(`/`.ObjExist(`/`.ObjectSize(`; awk over non-test sidecar .py for obj_exist/obj_missing, `init_settings()` and STORAGE_IMPL assignments; grep of docker/*.yml and docker/.env*; minio-go v7.0.99 error mapping. The Grep tool is absent in this session, and one Bash call was rewritten by a hook; I did not re-issue it.
Not closed: the lab's env list for the sidecar child. Its builder is a whole-environment list (internal/visioncanonical/caller.go:20,87) but I did not locate where the list is built. The lab's general.storage_engine value was not read.

## Summary

| UNIT | Lab reach (canonical modes) | Go twin | VERDICT |
|---|---|---|---|
| S1 | none | none | D |
| S2 | none | none | D |
| S3 | none | none | D |
| S4 | Python: none (CLI only). Go: live | YES | A (Go twin; the trigger is a transient stat error, not a missing bucket) |

## Lab storage facts

- docker/compose.go-lab.yml and docker/compose.go-stack.yml set no STORAGE_IMPL and no RAGFLOW_CRYPTO_* (compose.go-stack.yml:44-66 is the MinIO service only). No docker/*.yml sets them. docker/.env:413 (`# STORAGE_IMPL=OSS`) and :491-494 (crypto) are commented. docker/.env.single-bucket-example:46 exports STORAGE_IMPL=MINIO.
- internal/server/config/storage_engine_config.go:42-48: Go refuses STORAGE_IMPL unless general.storage_engine matches it.
- internal/storage/storage_factory.go:72-83: Go backends are minio, s3, oss, gcs. No Azure, no crypto wrapper; RAGFLOW_CRYPTO appears nowhere in internal/.
- vision_sidecar/vendor/common/settings.py:226: `STORAGE_IMPL_TYPE = os.getenv("STORAGE_IMPL", "MINIO")`. The backend and crypto block (:498-528) are inside `def init_settings()` (settings.py:323), not at import.
- init_settings() callers: only harness and vendored scripts (vision_sidecar/harness/oracle_common.py:125, gen_retrieval_goldens.py:643, vendor/scripts/backfill_vision_frames.py:309/467, backfill_vision_structural.py:799/914, migrate_pb3_text_vectors.py:262, ensure_qdrant_filter_indexes.py:63). Canonical modes do not call it: canonical_bootstrap.py:766-767 ("without api.apps and without init_settings()"), canonical_query.py:606, canonical_answer.py:280 and :308 (guards against api.apps).
- Canonical modes assign settings.STORAGE_IMPL directly: canonical_index.py:601, canonical_enrich.py:903, canonical_plan.py:236, canonical_query.py:612, canonical_abstain.py:283, canonical_vg.py:376, canonical_bootstrap.py:601. Their reads and writes go through the Go gateway.

## S1 — Azure SPN obj_exist always False

VERDICT: D
REASON: The Azure branch runs only inside init_settings(), with STORAGE_IMPL=AZURE_SPN. No lab env sets that value, no canonical mode calls init_settings(), and canonical modes replace STORAGE_IMPL anyway. Go has no Azure backend.
EVIDENCE:
- prod rag/utils/azure_spn_conn.py:103-110 — `get_blob_client` on a FileSystemClient (vendor copy identical).
- vision_sidecar/vendor/common/settings.py:498-499 (inside init_settings at :323).
- vision_sidecar/vendor/common/settings.py:226 (default MINIO); docker/.env:413 (OSS, commented).
- internal/storage/storage_factory.go:72-83 — no azure case.
SCOPE: none for the lab.

## S2 — encrypted-storage init falls back to plain storage

VERDICT: D
REASON: The fallback is inside init_settings() and runs only when RAGFLOW_CRYPTO_ENABLED=true. No docker file sets that, no canonical mode calls init_settings(), and Go has no encrypted storage.
EVIDENCE:
- prod common/settings.py:516-526 (vendor copy identical); the fallback is at :524-526.
- docker/.env:491-494 (commented); no RAGFLOW_CRYPTO in docker/*.yml.
- internal/ has no RAGFLOW_CRYPTO (only crypto/* stdlib imports, e.g. internal/channels/wecom_webhook.go:21).
SCOPE: none for the lab. If crypto is ever enabled for lab sidecar modes, re-check.

## S3 — audit_vision_image_refs.py obj_exist(bucket=, filename=)

VERDICT: D
REASON: No canonical mode or Go code calls the script. The vendored copy appears only in the manifest and inventory: vision_sidecar/vendor_tool.py:26 and vision_sidecar/test_vendor.py:594.
EVIDENCE:
- prod scripts/audit_vision_image_refs.py:107-110 — keyword call inside try/except Exception.
- vision_sidecar/vendor/scripts/audit_vision_image_refs.py:100 — same keyword call; the copy differs from prod at line 44.
- vision_sidecar/vendor/rag/utils/minio_conn.py:203 — the parameter is `fnm`, so the keyword `filename=` is a TypeError on this backend (Python code path, the defect is real).
SCOPE: none for lab reach. Before anyone runs the vendored script by hand, check its purge path (INFERRED; not run).

## S4 — MinIO obj_missing and missing-bucket answers

Python side: VERDICT D.
REASON: obj_missing has one caller, vision_sidecar/vendor/scripts/backfill_vision_structural.py:769, a CLI script that calls init_settings() (:799, :914). No canonical mode reaches it.
EVIDENCE: prod rag/utils/minio_conn.py:220-229 (vendor identical; NoSuchBucket counts as absent).

Go side: VERDICT A (Go twin). The lab runs Go on these paths. The trigger is a stat error, not only a missing bucket. Lead to confirm before any fix.
Missing-bucket behaviour (what Go reports):
- internal/storage/minio.go:238-249 ObjectExists: NoSuchKey or NoSuchBucket → (false, nil). Other errors → error.
- minio.go:253-262 ObjectSize: same mapping → (0, false, nil).
- minio.go:217-236 ObjExist: BucketExists false → false; ANY StatObject error → false (logged). Error reads as absent.
- internal/forkquery/labdata/objects.go:97-107 Stat: NoSuchKey or any 404 → (0, false, nil).
- minio-go v7.0.99 api-error-response.go:145-161 maps an object-level 404 to NoSuchKey even when the bucket is missing; api-error-response.go:202-204 lets an x-minio-error-code header override the code. Both NoSuchKey and NoSuchBucket are treated the same way in Go, so the finding does not depend on which arrives.

Go callers, and what a missing or misnamed bucket does:
1. internal/dao/file_object.go:227-233 releaseFileObjectTx → FileObjectMissing, no Remove. Leak or false note; no purge.
2. internal/admin/user_delete.go:387-393 → skip. Leak.
3. internal/service/dataset/crud.go:569-576 → skip. Leak. The bucket removal is guarded separately (crud.go:582).
4. internal/service/file/file_folder.go:942-948 folderObjectKey → key treated as free, then Put. Overwrite needs the stat to lie (INFERRED, low).
5. internal/service/document/linked_file_repair.go:537-545, 150-170, 596 → RepairSourceLost hits the default `return` (no action). RepairCopied → copyThenMove (762-769), a copy, no delete. Owner-gone release (671-682) → releaseFileObjectTx → Missing, no delete.
6. internal/ingestion/forkrun/admit.go:357-363 → refuses "source object is missing". Fails closed.
7. internal/ingestion/forkindex/enrichment.go:447-454 → 502 on error; false → sidecar obj_exist False (canonical_enrich.py:776-779). The enrichment surface is get/obj_exist/put only (canonical_enrich.py:771-790), so no delete. Effect: candidate crop reported absent (INFERRED: a decision change).
8. internal/forkquery/labdata/export.go:1046-1053 → "missing in production" error. Fails closed.
9. internal/forkquery/labdata/importer.go:1022-1023 → error. Fails closed. importer.go:1034-1037 (resume): false → proceeds to Put. No delete.
10. internal/ingestion/forkrun/purge.go:118-122 → Objects.Remove from the object set (not from an existence check). MinioStorage.Remove (minio.go:201-214) returns nil for NoSuchKey or NoSuchBucket. A misnamed bucket therefore lets PurgeDocument continue to close the purge (text rows, vision points, metadata and ledger are then deleted) while the real object stays. Leak plus a false success certificate. Only the call site was read; the rest of PurgeDocument (purge.go:78-150) was not read (INFERRED).

Sites where ObjExist error-as-absence leads to data loss (the A part):
11. internal/service/document/document_upload.go:89-95 (file upload): ObjExist false on a stat error → location reused → Put overwrites an existing live object. No DB check on this branch.
12. internal/service/document/document_upload.go:417-423: same pattern. document_upload.go:152-160 (copy path): stat error → "not exists" → then the named check and copy overwrite.
13. internal/service/chunk/chunk.go:1962-1973 (storeChunkImage, append mode from AddChunk at chunk.go:1589, or UpdateChunk at chunk.go:1312): stat error → prior.existed=false → Put overwrites the existing image with no saved copy. Restore at chunk.go:2027-2033: prior.existed false → ObjExist now true → Remove. A refused index write therefore deletes the pre-write image. The contract at chunk.go:1942-1944 says ObjExist cannot fail; MinioStorage.ObjExist breaks it. INFERRED trigger chain (not executed).
14. internal/service/document/document_artifact.go:153 → ErrArtifactNotFound on a stat error; read-only. Not a loss.
15. internal/service/chunk/chunk.go:2062-2065 and document_parse.go:954-957 → skip removal. Leak.

Missing-bucket write behaviour, for item 11-13: minio.go:137-153 creates the bucket only when m.bucket is empty (multi-bucket). In single-bucket mode the Put fails with NoSuchBucket, so a missing bucket does not produce a silent write.

## Impact checked
- CodeGraph: callers of ObjectExists (17 definitions), ObjExist (9), ObjectSize (7), PurgeDocument, storeChunkImage (AddChunk, UpdateChunk).
- Non-test awk over internal/ for `.ObjectExists(`, `.ObjExist(`, `.ObjectSize(`, `.BucketExists`.
- Sidecar: obj_exist, obj_missing, init_settings(), STORAGE_IMPL assignments (non-test).
- Gaps: sidecar child env builder not located; PurgeDocument body not read; the other upload and artifact sites were read only as listed.
