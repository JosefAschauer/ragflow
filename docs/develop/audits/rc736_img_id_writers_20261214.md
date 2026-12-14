# img_id / image_id / display_img_id writers (read-only enumeration)

Repo: /home/jo/rf/ragflow_go (main checkout). Searched: `git grep` over internal/ (excluding *_test.go, *.json) and vision_sidecar/ (vendor included, tests/testdata/harness excluded), plus `codegraph callers` for uploadChunkMedia, uploadOneImage, DefaultImageUploader. Grep tool was unavailable in this session, so all text search used git grep.

## A. Go writers (internal/)

| # | file:line | how the id is built | bucket / prefix | fork / upstream |
|---|---|---|---|---|
| G1 | internal/service/chunk/chunk.go:1670 (UpdateChunk, image replace/append) | `fmt.Sprintf("%s-%s", req.DatasetID, objectKey)`; objectKey from storeChunkImage → chunkImageObjectKey (chunk.go:2619) = `chunkID + "-" + hex(sha256[:8])` | prefix = `req.DatasetID`; object put into bucket `req.DatasetID` (chunk.go:2683) | unknown (generic service path) |
| G2 | internal/service/chunk/chunk.go:2258 (AddChunk with image) | same `fmt.Sprintf("%s-%s", req.DatasetID, objectKey)` | prefix = `req.DatasetID` | unknown |
| G3 | internal/ingestion/component/image_uploader.go:43 (DefaultImageUploader) | `kbID + "-" + chunkID`, after `storageImpl.Put(ctx, kbID, chunkID, data)` (line 40) | prefix = `kbID`, bucket = `kbID` | both (generic chunker pass) |
| G3a | internal/ingestion/component/chunker/image_upload.go:96-100 and :136-140 | assigns `ck["img_id"]` from G3 result; kbID from `resolveImageUploadContext` (image_upload.go:176-177) = run global/input `kb_id` | = G3 (kb_id) | both |
| G3b | internal/ingestion/component/chunker/pdfcrop_cgo.go:252-263 | `uploadOneImage(jobCtx, ChunkImageUploader, kbID, chunkID, ...)` then `out[chunkIdx].ImgID = imgID`; kbID from `resolveImageUploadContext(jobCtx, nil)` (pdfcrop_cgo.go:252) | = G3 (kb_id) | both |
| G4 | internal/ingestion/component/chunker/image_upload.go:129 | `ck["img_id"] = ""` (empty, no ref) | n/a | n/a |

Go copies / propagation (no new id string built; value carried from an upstream writer):
- internal/ingestion/component/chunker/general.go:1334-1335 (mergeGeneralMetadata copies ImgID)
- internal/ingestion/component/chunker/group.go:357 (`chunk["img_id"] = *first.imgID`), group.go:649-650 (ImgID to record)
- internal/ingestion/component/chunker/one.go:159, token.go:852, token.go:973 (ImgID copy)
- internal/service/chunk/chunk.go:2322-2323 (renames chunkData img_id to image_id in the response map)
- internal/service/chunk/chunk.go:1640 (`d["img_id"] = ""` on remove), chunk.go:1629 reads existing

Go validators/readers (not writers, listed so they are not mistaken for writers):
- internal/ingestion/forkindex/visiongateway.go:397-414 (checks chunk/payload img_id equality and `<kb>-<unit>` form); visiongateway.go:508 forces object put bucket == `g.attempt.KBID` (PutObject at :536)
- internal/ingestion/forkindex/enrichment.go:223-274 (checks display_img_id == `<kb_id>-<gid>.display.v3`; no construction)
- internal/visioncanonical/validate.go:374 and :469-485 (checks img_id/display_img_id equal `bucket + "-" + key` of an authorized object; no construction)
- internal/ingestion/forkrun/runner.go:635 stores sidecar-returned objects under `object.Bucket` (bucket comes from the sidecar result, not forced to kb in Go; the Python canonical wrappers force bucket == kb_id, see B-canonical)
- Go has NO writer of display_img_id; display ids come only from the sidecar.
- Empty literals `"img_id": ""` in Go: internal/service/agentic_reference.go:107,139; internal/service/chat_pipeline.go:2512 (placeholder maps, not real refs).

## B. Python sidecar writers (vision_sidecar/vendor, non-test)

Central primitive: vision_sidecar/vendor/rag/utils/base64_image.py:33-168 `image2id(d, storage_put_func, objname, bucket="imagetemps", *, fail_closed=True)`; line 168 sets `d["img_id"] = f"{bucket}-{objname}"`; display ids are the same primitive with a `.display.vN` objname.

| # | file:line | how the id is built | bucket / prefix | fork / upstream |
|---|---|---|---|---|
| P1 | vision_sidecar/vendor/rag/utils/base64_image.py:168 (image2id) | `f"{bucket}-{objname}"` | prefix = the `bucket` arg; caller decides (see P2-P7) | n/a (primitive) |
| P2 | vision_sidecar/vendor/rag/svr/task_executor.py:1731-1735 (vision unit image, backfill B2 path) | image2id(payload, put, `unit.get("object_name") or payload["id"]`, `task["kb_id"]`) → img_id; line 1742 copies `unit.get("img_id")` in the other branch | prefix = `task["kb_id"]` (kb's own) | both (task_executor) |
| P3 | vision_sidecar/vendor/rag/svr/task_executor.py:2085 (chunk image) | image2id(d, put, `d["id"]`, `task["kb_id"]`) | prefix = `task["kb_id"]` | both |
| P4 | vision_sidecar/vendor/rag/svr/task_executor.py:2089-2095 (display) | image2id(display_holder, put, `f"{d['id']}.display.v1"`, `task["kb_id"]`) → `d["display_img_id"]` at :2095 | prefix = `task["kb_id"]` | both |
| P5 | vision_sidecar/vendor/rag/svr/task_executor_refactor/chunk_service.py:269 and :273-279 (chunk + `.display.v1` display → :279) | image2id(..., `ctx.kb_id`) | prefix = `ctx.kb_id` | refactor path, both unknown |
| P6 | vision_sidecar/vendor/rag/svr/task_executor_refactor/artifact_enrichment.py:1517-1526 (`_stitch_group_display`, object `f"{gid}.display.v3"` where GROUP_DISPLAY_VERSION="v3" at :1406) | image2id(holder, put, `f"{gid}.display.{GROUP_DISPLAY_VERSION}"`, `kb_id`) | prefix = `kb_id` (function arg, passed from the enrichment run's kb_id) | unknown |
| P6a | artifact_enrichment.py:1593 (restitch: `set_payload_fields` writes `display_img_id: new`) | uses P6 result | = P6 | unknown |
| P6b | artifact_enrichment.py:1625, 1638-1641 and :1824, 1838-1842 (GROUP point built with `"img_id": ""` and `"display_img_id": display_img_id`) | P6 result; img_id literal "" | = P6 | unknown |
| P7 | vision_sidecar/vendor/api/db/services/document_service.py:2812-2813 (parse-time chunk image) | `STORAGE_IMPL.put(kb.id, d["id"], ...)` then `"{}-{}".format(kb.id, d["id"])` | prefix = `kb.id` (document's own kb) | unknown (generic parse path) |
| P8 | vision_sidecar/vendor/api/apps/restful_apis/chunk_api.py:1290 (create chunk with image_base64) and :1478 (update chunk) | `f"{dataset_id}-{chunk_id}"` after `store_chunk_image(dataset_id, chunk_id, ...)` (:156 via `_store_chunk_image_or_error`); object name = plain `chunk_id` (no hash), vendor/api/utils/image_utils.py:24-46 | prefix = route `dataset_id` | unknown |
| P9 | vision_sidecar/vendor/rag/flow/parser/parser.py:1479 (Dataflow parser output `json` items) | image2id(d, put(tenant_id=...), `get_uuid()`) with NO bucket arg → default bucket | prefix = **"imagetemps"** (not the kb_id) | Dataflow/canvas pipeline only; reaches a KB index only if the flow output is indexed (INFERRED) |
| P10 | vision_sidecar/vendor/rag/flow/parser/pdf_chunk_metadata.py:328 (restore_pdf_text_previews, text-chunk preview) | image2id(chunk, storage_put, `get_uuid()`, fail_closed=False) with NO bucket arg → default | prefix = **"imagetemps"** (not the kb_id); preview_cache copy at :316 | called from token_chunker.py:550, title_chunker/common.py:448 (flow chunkers) |
| P11 | vision_sidecar/vendor/rag/flow/chunker/token_chunker.py:142-165, 358 and title_chunker/common.py:265-271, 421 | copies `img_id` from input items (`item.get("img_id")`) | copy of P9/P10 values | flow only |
| P12 | vision_sidecar/vendor/scripts/backfill_vision_frames.py:90 | `image2id({"image": image}, put, "replay", "replay")` → bucket "replay"; only the captured bytes are used, the img_id is discarded | prefix "replay" but NOT stored as a chunk img_id (INFERRED from the function body; not a writer into a stored payload) | script |
| P13 | vision_sidecar/vendor/scripts/backfill_vision_structural.py:526-527 | `point["display_img_id"] = plan["display"][pid]`, where plan display values are copied from existing points (:382) | copy of existing ids (same doc/kb) | script |
| P14 | vision_sidecar/vendor/api/db/services/follow_up.py:312-314 (EvidenceRecord.to_chunk) | `chunk["image_id"]=chunk["img_id"]=chunk["expansion_image_id"]=self.image_id` from retrieval payload | copy; in-memory evidence chunk, not a stored payload (INFERRED) | both |
| P15 | vision_sidecar/vendor/api/db/services/vision_pipeline.py:2870 (`_derived_vision_page_image_id`) | `f"{kb_id}-{xxh64('vision::{doc_id}::{page}')}"` computed from chunk fields | prefix = chunk's own kb_id | derived for read-side lookup (page_spec at :3561-3562); not observed being persisted (INFERRED) |
| P16 | vision_sidecar/vendor/rag/svr/task_executor.py:992 and :1742 and task_executor_refactor/chunk_service.py:... (copies `chunk.get("img_id")`/`unit.get("img_id")`) | copies | copy | both |

Python canonical wrappers (bucket guards, not img_id writers):
- vision_sidecar/canonical.py:314 (`put` refuses bucket != scope kb_id or tenant mismatch); canonical.py:522 builds `f"{bucket}-{key}"` only to validate expected refs
- vision_sidecar/canonical_index.py:422-433 and vision_sidecar/canonical_enrich.py:799-809 (same bucket == scope kb_id guard before put_object)
- vision_sidecar/canonical_abstain.py: get/obj_exist only (no put)

Readers / non-writers (do not set a stored id): vision_sidecar/vendor/api/apps/restful_apis/document_api.py:1980-1993 (`_parse_document_image_id` splits on first hyphen), vendor/api/db/services/document_service.py:112 `_split_image_id`, vendor/rag/utils/base64_image.py:172-215 (id2image, img_id_exists), vendor/api/db/services/storage_artifact_gc.py:54, 71, vendor/rag/nlp/search.py (copies into merged result dicts, e.g. :446, :457, :499, :1055).

Excluded by scope: vision_sidecar/harness/*.py (fixture payloads such as `"img_id": "img-7"`, `display_img_id="%s-group-g1.png" % KB1`), vision_sidecar/testdata/*, vendor/test/*, *_test/test_*.py. They build fixture payloads, not production writers.

## C. Object puts with a bucket that is not the kb_id, next to an img_id assignment

1. P9 parser.py:1479 and P10 pdf_chunk_metadata.py:328: `image2id` default bucket `"imagetemps"` (base64_image.py:35-38). Object is stored under bucket `imagetemps`, and img_id is `imagetemps-<uuid>`. This is the only non-kb bucket that is written AND assigned as an img_id in a stored-chunk path.
2. P12 backfill_vision_frames.py:90: bucket `"replay"`, img_id discarded (no stored assignment).
3. Go: none. Every Go Put to img_id buckets uses kb id or dataset id (G1, G2, G3). Go forkindex puts are forced to bucket == KBID (visiongateway.go:508).
4. Python runtime paths with kb-bucket puts next to img_id: P2-P8 (bucket = kb_id / dataset_id / kb.id), i.e. the prefix matches the bucket in each.

## D. Prefix (bucket part before the first '-') summary

- Prefix = the chunk's own kb / dataset id: G1, G2, G3, G3a, G3b, P2-P8, P15 (derived).
- Prefix = **not** the kb id: P9 and P10 ("imagetemps", default bucket in base64_image.py:36). P12 ("replay", discarded).
- Prefix = copied id (no new prefix): Go copies (general.go:1335, group.go:357, 650, one.go:159, token.go:852/973) and Python copies (P11, P13, P14, P16).
- Note on the hyphen split: `_split_image_id` / `_parse_document_image_id` split on the FIRST hyphen only (document_api.py:1993, document_service.py:112), so any kb id containing a hyphen would mis-split; the writers above all use `kb_id + "-" + key` directly, so the ambiguity is on the read side (INFERRED; out of scope to verify further).

## E. Search completeness

- Go: `git grep -n -E 'ImgID|ImageID|img_id|display_img_id|DisplayImg|image_id' -- internal ':!*_test.go'` (full match list), plus `git grep` for `\.Put\(|PutObject` (all Go object put sites reviewed), plus `codegraph callers` for uploadChunkMedia / uploadOneImage / DefaultImageUploader. Callers of imageUploadDecorator are found by grep (register.go:54, :110, :142).
- Python: `git grep` over vision_sidecar for `img_id`, `image_id`, `display_img_id`, `image2id(`, `STORAGE_IMPL.put`, `storage_put`, `.put(`, excluding test/testdata/harness. The `image2id(` grep is exhaustive for the primitive (all 9 call sites listed above). The `img_id"] =` / `"img_id":` assignments were reviewed through the full match list (bh23ua9fe output).
- Not searched: non-git-tracked files (the vendor tree is git-tracked: `git ls-files vision_sidecar` returned 1639 files; no ignored files were checked beyond that). Dynamic keys (e.g. `setattr`, `**dict` merges into chunk payloads) would not appear in these greps; a missed site would look like a dict built with `**` or a field name assembled at runtime.
- Go callbacks: `uploadChunkMedia` has one non-test caller (register.go:142) found by grep; codegraph missed the imageUploadDecorator method-value site, so grep was used.

## F. Open / unknown
- Whether the Dataflow (rag/flow) output with `imagetemps-` ids is ever written to a KB index for a given dataset: INFERRED reachable, not traced to the indexer.
- Fork vs upstream dataset: only the Python task_executor/artifact_enrichment and Go chunker paths are generic; no branch on dataset kind was checked. Marked unknown.
- Producer of `unit["img_id"]` in task_executor.py:1742 was not traced (copy assumed).
