# Slice S2 (gateway): shape table, mutation log, design deviations

Worktree `/home/jo/rf/ragflow_go-enrich`, branch `feat/lab-enrichment`. Implements design r2 §2 Q3 (W1–W9, reads),
Q2 (DryRun allow-list), §4.1 cells P13–P31, P50, P57, P59 (gateway half), P63, P17/P49, in
`internal/ingestion/forkindex/`. Test command: `bash build.sh --test ./internal/ingestion/forkindex/...`.

## Impact checked (before any edit)

CodeGraph `callers` 2026-10-30 in the worktree: `checkUpsert`, `checkVisionUpsert`, `checkDelete` have no callers
(method values in `routes`, `gateway.go:503-508`, grepped); `serveQdrant` ← `ServeHTTP`; `serveObjectPut`/`serveObjectGet`
← `ServeHTTP`; `imageUnit` ← `serveObjectPut`; `journalIntent` ← `serveQdrant`; `visionStorageID` ← tests + `initVision`;
`forkindex.New` ← `forkrun/sidecar.go:360` (`newGateway`), `tools/golabforkindex/main.go:87`, five test harnesses;
`Attempt` ← `sidecar.go:346`, test constructors. The two non-test `New` callers pass an `Attempt` without the new optional
`Enrichment` field and are unaffected (additive field, nil = index attempt). `route.check` gains a `ctx` parameter: all
ten check functions are in-package and no test calls one directly (grepped `check\w+\(` in `*_test.go`: none).

## Shape table (input shape × code path; one pin per cell)

| Cell | Code path | Input shape | Expected | Pin |
|---|---|---|---|---|
| P13 | `checkUpsert` → `checkGroupPoint` (text) | fork W1 body: `vision_scope_kwd: group`, members ⊂ `TextChunkIDs`, `available_int` 1, `img_id ""`, extras, id = uuid5(gid) | 200, forwarded byte-for-byte, journaled | `TestEnrichmentGroupUpsert/admitted` |
| P13a | same | members as storage uuids | refused | `/members as storage ids` |
| P14 | same | a member outside `TextChunkIDs` | refused | `/foreign member` |
| P15 | same | `display_img_id` naming an object not put / the group's own panel put by this attempt / another group's stored panel / another dataset's | refused / admitted / refused / refused | `TestEnrichmentDisplayPanel` |
| new | `Compensate` | an enrichment attempt (after a failed panel put; after a dry run) | error, nothing removed; the failed put is in `putJournal`, not `putStored` | `TestEnrichmentDisplayPanel/journaled before store`, `TestEnrichmentDryRunChoke` |
| F1 (review r1) | `/enrichment/decisions/{f}` | PUT `{split, ids: null}` then GET | stored and served with `ids` null | `TestEnrichmentDecisions/split with null ids` |
| F2 (review r1) | `checkPayloadDelete` name loop | keys `[artifact_group_id, artifact_group_kind]`; `[artifact_group_kind, docnm_kwd]` | refused "exactly" each | `TestEnrichmentStampClear/one illegal key`, `/two illegal keys` |
| F3 (review r1) | `checkGroupPoint` | `img_id` key missing / `img_id` non-empty | refused "img_id missing" / "img_id is not empty" | `TestEnrichmentGroupUpsert/img_id missing`, `/img_id set` |
| F5 (review r1) | decisions GET+PUT, `/enrichment/document`, `/enrichment/version`, `/objects/exists` | the injected store/read fails | 502, `BackendFailure` names the read, `Refusal` nil, no column write | `TestEnrichmentDecisions/store failure is a backend failure`, `TestEnrichmentReadFailuresAreBackendFailures` |
| P16 | same | `vision_scope_kwd` missing; `vision_scope` key; `img_id` non-empty; `available_int` `"1"` | refused each | `/scope missing`, `/r0 scope key`, `/img_id set`, `/available string` |
| P17 | `checkUpsert` canonical attempt | W1 body without `Enrichment` | refused "point id outside this attempt" | `TestEnrichmentBodyOnIndexAttemptRefused` |
| P50 | same | key `source_chunk_ids` (no `_kwd`) | refused naming `source_chunk_ids_kwd` | `/members key without _kwd` |
| P59 (gw) | same | upsert of an id ∈ `TextChunkIDs` | refused "heading-prefix rollback" | `TestEnrichmentRefusesHeadingPrefixRollbackByName` |
| P18 | `checkVisionUpsert` → `checkGroupPoint` (vision) | vision group, regions ⊂ `VisionPointIDs`, `vision_dense+late+sparse` | admitted; settings before body | `TestEnrichmentVisionGroupUpsert/admitted` |
| P18a | same | region ids as storage uuids | refused | `/regions as storage ids` |
| P18b | same | without `sparse`; extra `foo` vector | refused each | `/no sparse`, `/extra vector` |
| P19 | settings fence | snapshot refused | refused, no body evidence (no qdrant request, no journal) | `TestEnrichmentVisionSettingsFence` |
| P20 | `checkDelete` → `checkGroupDelete` | ids whose retrieved payload is `doc1` + `group`; a missing point | admitted | `TestEnrichmentDelete/group of this document`, `/missing point` |
| P21 | same | a tier0 chunk of the document | refused | `/tier0 chunk` |
| P22 | same | another document's group | refused | `/foreign group` |
| — | same | retrieve backend 500 | 502, `BackendFailure` set, `Refusal` nil | `/backend failure` |
| P23 | `checkPayloadSet` | `{points:[uuid5(member)], payload:{gid journaled, ord 0}}` | admitted | `TestEnrichmentMemberStamp/admitted` |
| P23a | same | `points` holding the external id | refused | `/external point id` |
| — | same | gid not journaled; negative ord; vision collection | refused | `/unjournaled gid`, `/negative ordinal`, `/vision collection` |
| P24 | same | extra key `artifact_group_kind` | refused | `/extra key` |
| P25 | `checkPayloadDelete` | `{points:[uuid5(member)], keys:[gid, ord]}`; third key; other document's chunk | admitted / refused / refused | `TestEnrichmentStampClear` |
| P26 | `serveObjectPut` | key `<gid>.display.v3`, store fails | journaled (compensated), 500 | `TestEnrichmentDisplayPanelPut/journaled before store` |
| P27 | same | key `foo.jpg` | refused, `Refusal` set | `/foreign key` |
| P28 | retrieve route | `POST .../points` text, vision; canonical attempt; DryRun | forwarded / refused / forwarded | `TestEnrichmentRetrieve` |
| P29 | `/enrichment/version` | expected + current; changed generation; other version | written / 409 no write / 403 no write | `TestEnrichmentVersionStamp` |
| P30 | `/enrichment/decisions/{f}` | abstain null; merge [a,b]; no VLM; 15-hex field; miss | stored+served / stored+served / 403 / refused / `found false`, no refusal | `TestEnrichmentDecisions` |
| P31 | `checkPayloadIndex` on an enrichment attempt | `artifact_group_kind` keyword; `foo_kwd` | admitted / refused | `TestEnrichmentPayloadIndexUnchanged` |
| P57 | `/enrichment/document` + version | stored version served; writer returns 0 rows | `run "3"`, version in body; `updated 0`, stamp recorded | `TestEnrichmentDocumentServesVersion`, `/already stamped` |
| P63 | `ServeHTTP` DryRun choke | `/objects/put`, `POST /state`, `PUT points` W1, `POST points/payload`, `PUT /enrichment/version`; scroll, retrieve | each refused "dry run", nothing journaled/put/forwarded; reads forwarded | `TestEnrichmentDryRunChoke` |
| new | vision reads without a vision collection | `GET /collections/<vision>/exists` on a vision-off enrichment attempt | forwarded | `TestEnrichmentVisionExistsReadWithoutVisionCollection` |
| new | `/enrichment/lease` | alive / lost | 200 / 409, no refusal | `TestEnrichmentLease` |
| new | `/objects/exists` | inventoried / outside / index attempt | answer / 403 / 403 | `TestEnrichmentObjectExists` |
| new | `New` | chunks on an enrichment attempt; no generation; no expected version; invalid VLM; vision attempt without a range | refused ×4 / admitted | `TestNewValidatesTheEnrichmentAttempt` |
| new | `/llm_cache` with `VLM` only | GET | 403 (Chat-only route) | `TestEnrichmentVLMDoesNotOpenTheLLMCache` |
| P49 | whole package | existing suites | green | `bash build.sh --test ./internal/ingestion/forkindex/...` |

## Guard reach: the DryRun choke

The choke refuses every request not on the read allow-list when `Enrichment.DryRun` is set. Writers it reaches (all
in `ServeHTTP`): Qdrant mutations in `routes` (collection create/PATCH, `PUT .../index`, `PUT .../vectors/<n>`,
`PUT .../points`, `POST .../points/delete`, `POST .../points/payload`, `POST .../points/payload/delete`),
`POST|PUT|DELETE /state/<name>`, `PUT /task/chunk_ids`, `/objects/put`, `/objects/delete`, `PUT /llm_cache`,
`PUT /enrichment/version`, `PUT /enrichment/decisions/<field>`; and the reads the design excludes by name:
`GET /document/status`, `GET /enrichment/document`, `GET /enrichment/lease`, `GET /enrichment/decisions/<field>`,
`GET /task/chunk_ids`. Every one is an enrichment-attempt writer or a route the dry run never needs; none is out of
scope. Index attempts (`Enrichment == nil`) never reach the choke.

## Mutation log

Run 2026-10-30/31 through `docker/go-lab-test.sh ./internal/ingestion/forkindex/... -v` (the builder image; the host has
no native libs), one exact-string mutation at a time, file restored after each run (driver: session scratchpad
`mutate.py` + `mutations.json`). Baseline: 553 tests run, 553 pass. 45 mutants, 45 killed (one pin was strengthened
after a first survival, see the last row); the follow-up commit added two mutants, both killed (47/47); the review-r1 fix
commit (F1-F5) added six more, all killed (53/53), baseline then 560/560. Each row: the mutation, the pins that went red.

| Mutant (cell) | Edit | Killed by |
|---|---|---|
| P13 | compare the HTTP point id to the raw gid | `TestEnrichmentGroupUpsert/admitted` (+41: every W1/W2 pin that builds a valid point) |
| P13a | accept members through `visionStorageID` | `/members as storage ids` |
| P14 | drop the membership check | `/foreign member`, `/members as storage ids`, vision `/member outside` |
| P15 | admit any `<kb>-` prefixed display id | `TestEnrichmentDisplayPanel/group naming an unstored panel refused` |
| P15b (follow-up `a49d4f545`+1) | bind the panel to the key pattern only, not to the group's gid | `TestEnrichmentDisplayPanel/stored panel then group admitted` (another group naming a stored panel) |
| new (follow-up) | `Compensate` runs on an enrichment attempt | `TestEnrichmentDisplayPanel/journaled before store`, `TestEnrichmentDryRunChoke` |
| F1 (review r1 fix) | drop `split` from `settledDecisions` | `TestEnrichmentDecisions/split with null ids` |
| F2 (review r1 fix) | delete the stamp-clear name loop | `TestEnrichmentStampClear/one illegal key`, `/two illegal keys` |
| F3 (review r1 fix) | treat a missing `img_id` as "not empty" (one message) | `TestEnrichmentGroupUpsert/img_id missing` |
| F5a (review r1 fix) | decision read failure back to 500 without `recordBackend` | `TestEnrichmentDecisions/store failure is a backend failure` |
| F5b (review r1 fix) | document read failure back to 500 without `recordBackend` | `TestEnrichmentReadFailuresAreBackendFailures/document` |
| F5c (review r1 fix) | object-exists failure back to 500 without `recordBackend` | `TestEnrichmentReadFailuresAreBackendFailures/object exists` |
| P16a | accept `vision_scope` or a missing key | `/scope missing`, `/r0 scope key` |
| P16b | skip the `img_id` check | `/img_id set`, `/img_id missing` |
| P16c | compare `available_int` as a string | `/available string` |
| P17 | take the enrichment branch when `Enrichment == nil` | `TestEnrichmentBodyOnIndexAttemptRefused` + 11 TOC tests (P49) |
| P50 | accept `source_chunk_ids` as well | `/members key without _kwd` |
| P59 | drop the named rollback refusal | `TestEnrichmentRefusesHeadingPrefixRollbackByName` |
| P18 | regions unchecked | `TestEnrichmentVisionGroupUpsert/foreign region`, `/regions as storage ids` |
| P18a | accept regions through `visionStorageID` | `/regions as storage ids` |
| P18b | any vector key set with dense+late | `/extra vector`, `/no sparse` |
| P19 | skip the settings fence on enrichment attempts | `/settings fence before body`, `/admitted` (order) |
| P20 | skip the retrieve | `TestEnrichmentDelete`: `/group of this document`, `/tier0 chunk`, `/foreign group`, `/foreign dataset group`, `/one foreign id refuses the batch`, `/backend failure` |
| P21 | admit any id of the document | `/tier0 chunk`, `/one foreign id refuses the batch` |
| P22 | compare `vision_scope_kwd` only | `/foreign group`, `/foreign dataset group` |
| P23 | admit a non-journaled gid | `TestEnrichmentMemberStamp/unjournaled gid` |
| P23a | compare `points` against the external set | `/admitted`, `/external point id` (+11 stamp and clear pins) |
| P24 | allow a superset payload | `/extra key` |
| P25a | allow superset keys | `TestEnrichmentStampClear/repeated key` |
| P25b | drop the clear's membership check | `/external id`, `/other document chunk` |
| P26 | put before the journal record | `TestEnrichmentDisplayPanel/journaled before store`, `TestVisionObjectPut*` |
| P27 | admit any put key | `/foreign key` |
| P28a | retrieve on every attempt kind | `TestEnrichmentRetrieve` |
| P28b/P63 | drop retrieve from the dry-run allow-list | `TestEnrichmentRetrieve`, `TestEnrichmentDryRunChoke/read retrieve`, `/read vision retrieve` |
| P29a | drop the generation re-check | `TestEnrichmentVersionStamp/changed generation`, `TestEnrichmentDocumentServesVersion` |
| P29b | drop the value comparison | `/other version` |
| P29c | write the stamp on a stale document | `/changed generation`, `/document not done`, `/task not completed` |
| P30a | require a list for `ids` | `TestEnrichmentDecisions/abstain with null ids` |
| P30b | skip the `VLM == nil` check | `/without a VLM` |
| P30c | drop the field pattern | `/15-hex field`, `/uppercase field` |
| P31 | admit any index field on an enrichment attempt | `TestEnrichmentPayloadIndexUnchanged` |
| P57a | drop `artifact_enrichment_version` from the GET body | `TestEnrichmentDocumentServesVersion` |
| P57b | record the stamp only when rows changed > 0 | `TestEnrichmentVersionStamp/already stamped` |
| P63 | choke on the Qdrant route table only | `TestEnrichmentDryRunChoke`: `/objects put`, `/state insert`, `/state update`, `/version stamp`, `/decision put`, `/decision get`, `/document read`, `/lease renew`, `/document status`, `/checkpoint`, `/objects delete` |
| new | drop the vision read name | `TestEnrichmentVisionExistsReadWithoutVisionCollection` |
| new | vision read name admits mutations too | same |
| new | lost lease as 403 | `TestEnrichmentLease` |
| new | `/objects/exists` for any key | `TestEnrichmentObjectExists` |
| new | keep the vision range check on enrichment attempts | `TestNewValidatesTheEnrichmentAttempt` + every vision-enrichment pin (New refuses) |
| global | `checkGroupPoint` returns nil | every W1/W2 refusal pin (28 subtests), the rollback pin, the display-panel pins |
| global | `checkStampPoints` returns nil | the W5/W6 membership pins (6 subtests) |
| global | `checkGroupDelete` returns nil | the W3/W4 pins (6 subtests) |
| global | set `Enrichment` on every index attempt in `New` | P17 + 27 existing index/TOC/vision tests (P49) |
| new | `VLM` opens `/llm_cache` (sets `cacheNamespace` and `Chat`) | **survived once** (the pin sent an empty body, which the mutated route also refuses with a frame error); pin strengthened to a well-formed frame naming the VLM and asserting `CacheRefusals()[no_cache] == 1`; re-run: killed by `TestEnrichmentVLMDoesNotOpenTheLLMCache` |

Surrounding suites after the mutations (files restored): `forkindex` ok (553/553), `forkrun` ok, `tools/golabforkindex`
compiles (no tests).

## Design deviations

Each chosen to match the fork code where the design was silent or looser; none changes a W-row's verdict.

1. `EnrichmentAttempt` carries `Generation` and `ExpectedVersion` (Q3's field list omits them; Q4 and §3.1 step 5 need
   both inside the gateway: the stamp route compares the value with the row's expected version and re-reads the document
   against the row's generation, P29).
2. The group point's payload `id` must match `^[0-9a-f]{16}$` (the fork's xxh64 hexdigest, `artifact_enrichment.py:608`);
   Q3 says only that the gid is not recomputed. A chunk id ∈ `TextChunkIDs` is refused by name first ("heading-prefix
   rollback", W10/P59).
3. `display_img_id` must be exactly `<kb_id>-<gid>.display.v3` of the group itself (`_stitch_group_display(gid, …)` puts
   the panel under the gid's key, `artifact_enrichment.py:1486`; `image2id` sets `img_id = f"{bucket}-{objname}"`,
   `base64_image.py:140`) and the panel must be in `putStored` (a put the coordinator confirmed), not merely `putJournal`:
   `image2id` sets `img_id` only after a successful put, and `checkStoredImage` uses the same set. The design's "an object
   this attempt's `/objects/put` journaled" is narrowed to the group's own key (a re-upsert of the same group still names
   its own panel; another group never does in the fork).
3a. `Compensate` refuses an enrichment attempt (design §3: no compensation for this kind; its run converges by
   re-running). The journal still exists for the W3/W5 checks and the audit log. S4 must not call `Compensate` on this
   kind by the index-path pattern; the error makes that loud.
3b. Checked, no gap: the vision writer's `retrieve_vision_vectors` reads from `vision_index_name(tenant_id, kb_id)`
   (`artifact_enrichment.py:1715`, `:1733`), the kb-scoped collection the attempt admits, never the legacy tenant-wide
   `ragflow_<tenant>_vision` (which the gateway refuses as a foreign collection).
4. Stamp route status codes: a value that differs from the expected version or fails the pattern is 403 (a verdict, recorded
   as the attempt's refusal); a document that is no longer current (reparsed, STOPPED, FAILED, progress ≠ 1) is 409, like
   the lost lease: not a verdict on the request, so not recorded as a refusal. The fork raises either way
   (`task_handler.py:904-913`); S4 classifies the 409 case as the stale/abandon row, not as an admission gap.
5. `/objects/exists` for a key outside `ObjectKeys` is 403, as `/objects/get` is. P47 expects the sidecar's
   `EnrichStorage.obj_exist` to answer False for a key outside its allow-set; S3 must do that before calling the gateway
   (a 403 raises `SideEffectDenied` in the sidecar).
6. Reads on the derived `<collection>_<kb>_vision` name are admitted on every enrichment attempt, with or without
   `VisionCollection` (the GC calls `index_exist` on the vision collection on every run, `artifact_enrichment.py:1839`);
   mutations on it still need `VisionCollection`. Open risk for S4: a vision-off dataset whose vision collection exists
   and holds stale groups of the document has its GC delete refused unless Go sets `VisionCollection` and the snapshot
   whenever the collection exists.
7. An enrichment attempt with a vision collection carries no page range: `initVision` skips the range check and derives
   no unit ids (the fork's sentinel pages 100000000 would fail the index rule `ToPage > FromPage`).
8. W3/W4: the retrieved payload must also carry `kb_id == attempt.KBID` (design: `doc_id` and scope only).
9. Member stamp `points` are admitted as a non-empty subset of the document's text storage ids (the design's ⊂), not
   exactly one; the fork sends one per request.
10. The decisions GET miss answers 200 `{"found": false}`: a 404 is a recorded refusal in this gateway (`record`).
11. `Chat` is refused on an enrichment attempt and `VLM` never opens `/llm_cache` (the design is silent; the run builds no TOC).
12. `route.check` gained a `ctx` parameter so the delete check can retrieve the stored payload under the request context;
    a failed retrieve is a `backendError` (502, `BackendFailure`), never a refusal.
13. `TextChunkIDs` storage ids come from `qdrant.StorageID` (the fork's `_to_qdrant_point_id`: a UUID external id passes
    through), not `visionStorageID` (always uuid5); identical for xxh64 ids.
14. `display_img_id` must be present on a group point (the fork always sets it, `:1601`, `:1780`); a missing key is refused.

## Review r1 (Grok, accept with nits) and constraints for later slices

Findings F1, F2, F3, F5 fixed and pinned above (rows marked "review r1"). F4 is a hand-off, no code change:

- **S4 (F4):** set `VisionCollection` and the `VisionSettings` snapshot on the enrichment attempt whenever the dataset's
  vision collection exists (`index_exist` true), vision-on or vision-off document: the fork's GC deletes stale groups from
  that collection, and the gateway admits vision mutations only behind `VisionCollection` and the settings fence; reads
  on the derived name are admitted either way (deviation 6).
- **S4:** `Enrichment.Generation`, `ExpectedVersion` (non-empty unless `DryRun`), `VLM.InputLimit > 0`; wire `Document`,
  `WriteVersion`, `LeaseAlive`, `Decisions`, `ObjectExists`, `PutObject` (inventory row before the store); never call
  `Compensate` on this kind (it errors); classify a stamp 409 as stale/abandon and a recorded 403 as an admission gap;
  the outcome cross-check reads `gateway.Stamp()`; a 502 with `BackendFailure` set and `Refusal` nil is the retryable
  backend row.
- **S3:** `EnrichStorage.obj_exist` answers False for a key outside its allow-set before calling `/objects/exists` (the
  gateway 403s it, which is `SideEffectDenied` in the sidecar); the dry run calls none of `/enrichment/document`,
  `/enrichment/lease`, `/document/status` or the decisions routes.

Strict bodies of W5/W6 (the review's unverified point): qdrant-client 1.18 (`/home/jo/rf/ragflow_p1/.venv/lib/python3.13/
site-packages/qdrant_client/http/api/points_api.py`, read-only) builds `set_payload` and `delete_payload` bodies with
`jsonable_encoder(..., exclude_none=True, exclude_unset=True)` (`aliases_api.py:25-41`, the shared encoder), so the fork's
calls `set_payload(points=[storage_id], payload=dict(fields), wait=True)` and `delete_payload(points=[storage_id],
keys=list(keys), wait=True)` (`qdrant_conn.py:1421`, `:1437`) serialize to exactly `{"points": [...], "payload": {...}}`
and `{"points": [...], "keys": [...]}`; `wait` is a query parameter. The same encoder is why the existing `checkDelete`
admits `{points}` alone.

## Review r1 fix (S3 review, version 409 contract)

The S3 review found that both 409s of `serveEnrichmentVersion` were `http.Error` text, so the sidecar could not tell
the stale document (abandon) from the cancelled attempt (retry). The stale branch (`!documentCurrent(doc)`) now writes
status 409 with `Content-Type: application/json` and the body `{"stale":true}`, still without recording a refusal; the
cancel branch (`!beginMutation()`) keeps `refuse` and its text body. Pins in `TestEnrichmentVersionStamp`:
`/changed generation` (body decodes to exactly `{"stale": true}`, content type `application/json`), `/task not
completed` and `/document not done` (stale body, `Refusal() == nil`), `/cancelled attempt` (body is not the stale JSON).
Run `docker/go-lab-test.sh ./internal/ingestion/forkindex/... -v`: 560/560 pass. Mutants (driver as above), all killed
(4/4, 57/57 overall):

| Mutant | Edit | Killed by |
|---|---|---|
| R1a | stale branch back to the `http.Error` text | `/changed generation`, `/task not completed`, `/document not done` |
| R1b | cancel branch writes the stale JSON | `/cancelled attempt` |
| R1c | stale branch without the `Content-Type` header (Go then sniffs `text/plain`) | `/changed generation` |
| R1d | stale branch records a 403 refusal | `/changed generation`, `/task not completed`, `/document not done` |

A first R1d that recorded status 409 survived: it is equivalent, `record` keeps no refusal for 409.
