# WP17 step 2 ledger A (L01, L16, L49) - read-only

## L01 - dataset CheckResource at the tag vs v1.0.0 (fork_eval)

QUESTION: after 0d202fac1 (and the other tag commits touching internal/permission), does CheckResource(dataset, Use/Read/Update) give the same decision for owner, tenant member, team permission?

ANSWER: NOT the same in general. 0d202fac1 itself does NOT touch checkResource or datasetResource (it rewrites QueryScope only). The decision change comes from two other tag commits on internal/permission/database_source.go: 60d466f44 "feat: support cross-user resource access (#22471)" and/or 854171bd0 "fix: align shared knowledge base access (#23122)" (git log db1cd5929..v1.1.0 -- database_source.go lists 854171bd0, 6a449a876, 0d202fac1, 60d466f44; I did not attribute the datasetResource hunk to one of them - INFERRED which). At the tag, for the three fork_eval cases:
- Owner: v1.0.0 owner = TENANT OWNER (`ownerUserID := ownerIDsByTenant[dataset.TenantID]`); tag owner = `dataset.UserID`, falling back to `dataset.CreatedBy`. So the dataset creator is now owner (allowed everything); a tenant owner who is not the dataset's user_id/created_by is no longer owner of it and, for permission "me" (VisibilityPrivate), is now DENIED (ErrPermissionDenied) where v1.0.0 allowed. With permission "team" they fall to the tenant branch (allowed, all ops).
- Tenant member with team permission: v1.0.0 required TenantNormalMember (role == normal only; admin/owner non-owner users excluded) with TenantOperations Read, Update, DeleteContent, Run, Use. Tag requires TenantMember (owner, admin or normal) with TenantOperations = ALL eight ops (adds Create, Delete, Share). fork_eval uses Use, Read, Update (handler/fork_eval.go:234,327,451,473,512,543,576,653): all three are in the v1.0.0 member set, so a normal member's decision is unchanged for those ops; admins/other-role members gain access on team datasets (broader); members additionally gain Delete/Share (not used by fork_eval).
- Dataset status: Active still `Status == valid` (same).
- Unchanged: communityPolicy.CheckResource / evaluation.checkResource / resolveResourceForUser body (the diff db1cd5929..v1.1.0 of policy.go in those functions is only the CheckDependency to CheckDependencies refactor, `slices.Contains`, and new CheckResourcePermission).
- fork_eval itself: internal/handler/fork_eval.go:148-154 `datasetAllowed` calls `h.Permissions.CheckResource(ctx, ResourceRef{Kind: ResourceKindDataset, ID}, op)`; Permissions is `permission.NewDatabaseChecker(dao.DB)` (internal/server/api/fork_eval.go:82). Its unit tests use a fake checker (internal/handler/fork_eval_test.go:54-55), so no test exercises the real policy; the divergence would not be caught by the existing fork_eval tests.
- 0d202fac1 own effect on fork_eval: none via CheckResource. It removes the document QueryScope SQL branch (Document+Dataset parent now: CheckResource(parent, Read) then `QueryScope{}, false`), and drops validateDatasetTenants / fileReadQueryScope. Only matters to callers of QueryScope.

EVIDENCE:
- git show db1cd5929:internal/permission/database_source.go:1052-1072 (datasetResource v1.0.0: owner = ownerIDsByTenant; TenantNormalMember; TenantOperations 5 ops)
- git show v1.1.0:internal/permission/database_source.go:1002-1026 (datasetResource at tag: owner = UserID||CreatedBy; TenantMember; TenantOperations = all 8)
- git show v1.1.0:internal/permission/policy.go:401-412 (checkResource) and policy.go:~535-565 (resolveResourceForUser: owner short circuit, Private denies, Tenant uses requirement)
- git show v1.1.0:internal/permission/policy.go:707-723 (membershipSatisfies: TenantMember = owner|admin|normal; TenantNormalMember = normal)
- git show 0d202fac1 -- internal/permission/policy.go (only QueryScope/fileReadQueryScope/validateDatasetTenants hunks)

STATUS: read (decision-table comparison is read from code; which of 60d466f44/854171bd0 changed datasetResource is INFERRED).

MERGE CONSEQUENCE: fork_eval's Use/Read/Update on a dataset keeps the same result for creator and normal-member cases, but a tenant owner who did not create a "me" dataset loses access and admin members gain access to team datasets; add a pin on the real DatabaseChecker (not the fake) for owner=creator, tenant-owner-not-creator, admin-on-team before merge.

## L16 - recordParseVersion (4572889e8) in a CE build at the tag

QUESTION / ANSWER: In a no-`ee` build it writes NOTHING (no tables, no transaction) and deletes nothing from the engine. Every history primitive it calls resolves to a `//go:build !ee` stub that returns zero/nil.

Call path at the tag:
- Callers: `docStateUpdater.apply` (internal/ingestion/service/doc_state.go:109) and the no-result branch of the ingestor (internal/ingestion/service/ingestion_service.go:1427, `recordParseVersion(historyCtx, e.ingestionDB(), docID, kbID, docName, nil, 0)`).
- recordParseVersion (doc_state.go:180-267):
  1. `chunkversion.OpenChunkIDs` -> CE stub returns `nil, nil` (internal/service/chunkversion/stub.go: OpenChunkIDs) -> `dropped = missingIDs(nil, kept)` = nil.
  2. anchor = pinnedVersion (0 for a fork run: forkPipelineResult sets no DatasetVersion - INFERRED from HEAD fork_document.go:303 area; not read in detail) -> `datasetversion.ReserveVersion` -> CE stub returns `0, nil` (internal/service/datasetversion/stub.go ReserveVersion). So no reservation row/counter increment on knowledgebase.
  3. `anchor > 0` guards for `chunkversion.AppendTombstones` and `AppendEmptyParseBaseline` are false (and both are CE no-op stubs anyway).
  4. `datasetversion.RecordContentVersionChangesOwnTx` (anchor 0 branch) -> CE stub `0, nil` (no own transaction opened, no dataset_version / dataset_version_change rows).
  5. `datasetversion.FlushStates` -> CE stub `nil`. `WithStateSink` / `WithActor` are identity functions in CE.
- removeDroppedChunks (doc_state.go:~113-135): returns immediately when `len(dropped) == 0`, so no `DeleteChunks` call against the engine (Qdrant) ever happens in CE. This is the only place the new code could touch chunk storage, and it cannot fire in CE because `dropped` is always empty.
- Tables/rows written in CE: none. Transactions: none. The only DB access is none (db is only passed to stubs).
- Fork invariants: no collision with lab purge (L23: fork run purges prior output before writing its ledger) or lease (L24/L26): the new code takes no lease, no lock, no GET_LOCK, writes no ledger rows, and cannot delete Qdrant chunks in CE. Residual risk is only in an `ee` build (not this tree): OpenChunkIDs would read the relational chunk history (empty for fork documents whose chunks live in Qdrant) and dropped would stay empty; AppendEmptyParseBaseline/version rows would be written. INFERRED, ee not read.
- Merge-compat facts at the tag (not behaviour, but they break HEAD's call sites):
  - `docStateUpdater.apply` now returns `error` (tag doc_state.go:~76 `func (u *docStateUpdater) apply(...) error`); HEAD fork_document.go:298 calls `e.docState.apply(ctx, result)` and discards the result (compiles in Go, but the error that CE can never produce is dropped; in ee it would silently swallow a history failure for fork documents).
  - `newDocStateUpdater` now takes `(db *gorm.DB, docEngine chunkRowDeleter)` (tag doc_state.go:70) vs HEAD `newDocStateUpdater()` (HEAD doc_state.go:54, call site ingestion_service.go:237): the HEAD call site must change in the merge.
  - HEAD fork_document.go uses `e.docState.docSvc` (HEAD fork_document.go:293); the tag struct still has `docSvc` (tag doc_state.go:72) - field kept.
  - `git diff HEAD v1.1.0 --stat -- internal/ingestion/service/fork_document.go` shows 459 deletions: the file does not exist at the tag (lab-only file), so it must survive the merge as lab-owned.

EVIDENCE:
- v1.1.0:internal/ingestion/service/doc_state.go:109,180-267
- v1.1.0:internal/ingestion/service/ingestion_service.go:1416-1439
- v1.1.0:internal/service/datasetversion/stub.go (`//go:build !ee`; ReserveVersion, RecordContentVersionChangesOwnTx, RecordContentVersionChangesAtVersionOwnTx, FlushStates, WithStateSink, WithActor all no-ops)
- v1.1.0:internal/service/chunkversion/stub.go (`//go:build !ee`; OpenChunkIDs nil,nil; AppendTombstones, AppendEmptyParseBaseline no-ops)
- HEAD internal/ingestion/service/fork_document.go:296-298; HEAD internal/ingestion/service/doc_state.go:48-60

STATUS: read for the CE stubs and recordParseVersion; INFERRED for forkPipelineResult leaving DatasetVersion/WrittenChunkIDs zero (not opened) and for ee behaviour.

MERGE CONSEQUENCE: no runtime effect on fork documents in CE; the merge must update the `newDocStateUpdater` call (needs `*gorm.DB` and a `chunkRowDeleter`) and should make fork_document.go handle apply's new error return explicitly.

## L49 - paddleocr_algorithm (9fb2f318d) vs the sidecar read at ocr_model.py:124

QUESTION / ANSWER: No canonical sidecar mode reaches the read, so Go no longer sending it changes nothing for the sidecar.

Trace by call path:
- The only reads of `paddleocr_algorithm` in the sidecar tree are vision_sidecar/vendor/rag/llm/ocr_model.py:124 and :140 (inside `PaddleOCROcrModel.__init__`) plus a vendored unit test (vision_sidecar/vendor/test/unit_test/deepdoc/parser/test_paddleocr_ppocrv6.py). No hit in vision_sidecar/*.py.
- `PaddleOCROcrModel` is instantiated only via `OcrModel[factory](...)` at vendor/api/db/services/tenant_llm_service.py:337-340 (LLMBundle for an OCR-type model; its caller by_paddleocr is the one in naive.py) and at vendor/api/apps/services/provider_api_service.py:1175-1179 (an API route handler for provider checks; not a canonical mode).
- The fork's by_paddleocr / by_mineru fallback is neutralised: vision_sidecar/canonical_bootstrap.py:561-572 replaces `naive.by_mineru` and `naive.by_paddleocr` with `docling_fallback`, which raises `SideEffectDenied("docling_fallback")`; bootstrap calls `refuse_docling_fallback(naive)` at canonical_bootstrap.py:644. CANONICAL.md:72 records this (register RC-383, follow-on unit T-OCR).
- Direct PaddleOCR layout selection is refused earlier: `LOCAL_LAYOUT_PARSERS = frozenset({"DeepDOC", "Docling"})` (vision_sidecar/canonical.py:31); non-EPUB tasks whose `layout_recognize` is outside it raise `BoundaryError("unsupported_parser_model")` (canonical.py:207-208; also plan side canonical_plan.py:398-402, bootstrap :622). So no canonical mode builds a PaddleOCR OCR model.
- Where the value would come from if it were reached: `_resolve_config` (ocr_model.py:119-121): the model's api_key JSON (UI lower-case key `paddleocr_algorithm`, or upper-case `PADDLEOCR_ALGORITHM`), else the process env var `PADDLEOCR_ALGORITHM`, else the default "PaddleOCR-VL". The sidecar gets the key from the tenant_llm DB row, not from a Go-sent frame; Go never sends it in a canonical frame (grep of internal/ for the key: only Go's own PaddleOCR dispatch internal/ingestion/component/pdf_vision_dispatch.go:952 at HEAD, internal/service/model_service.go:492,511 allow-lists, internal/entity/models/paddleocr.go:481 - all Go-native, none in internal/visioncanonical).
- What 9fb2f318d changes in Go: removes `OCRConfig.Algorithm`, the env const `EnvPaddleOCRAlgorithm`, the `paddleocr_algorithm` entries in model_service.go provider key allow-lists and the `PADDLEOCR_ALGORITHM` default ("PaddleOCR-VL") in paddleOCRDefaultConfig, and passes nil OCRConfig in pdf_vision_dispatch.go and image_ocr.go. Effect: Go no longer stores/forwards the key through the Go provider path. Sidecar default stays "PaddleOCR-VL" (the same value Go used as default), so even if the sidecar were reached it would behave as before unless a stored api_key JSON carried another algorithm (which Go's allow-list would now drop on save - INFERRED, not tested).
- Residual: parser_config could still carry `paddleocr_algorithm` from a dataset row; the sidecar never reads it (no match under vision_sidecar other than ocr_model.py).

EVIDENCE:
- vision_sidecar/vendor/rag/llm/ocr_model.py:119-141
- vision_sidecar/vendor/api/db/services/tenant_llm_service.py:337-340; vision_sidecar/vendor/api/apps/services/provider_api_service.py:1175-1179
- vision_sidecar/canonical_bootstrap.py:561-572,644; vision_sidecar/canonical.py:31,207-208; vision_sidecar/CANONICAL.md:72
- git show 9fb2f318d -- internal/ingestion/component/pdf_vision_dispatch.go internal/service/model_service.go internal/common/environments.go

STATUS: read for the call path and the Go diff; INFERRED that provider_api_service.py:1175 is not part of any canonical mode (not traced from a mode entry), and for the allow-list dropping a stored key.

MERGE CONSEQUENCE: take 9fb2f318d without sidecar change; the Go side must also drop HEAD's remaining uses (pdf_vision_dispatch.go:952, OCRConfig.Algorithm) in the same merge, since the tag removes the field.

## Summary (5 lines)
1. L01: policy.go CheckResource logic is unchanged, but datasetResource changed (owner = dataset user_id/created_by instead of tenant owner; member ops widened; TenantMember not NormalMember), so fork_eval keeps the result for creator and normal members but a non-creating tenant owner loses a "me" dataset and admins gain team datasets; fork_eval tests use a fake checker and do not pin this.
2. L16: in CE every version/chunk-history primitive is a `!ee` stub returning 0/nil, so recordParseVersion writes no rows, opens no transaction and never deletes engine chunks; no collision with L23/L24.
3. L16 merge facts: `newDocStateUpdater` gains (db, engine) args and `apply` now returns error; HEAD ingestion_service.go:237 and fork_document.go:298 must be adapted.
4. L49: no canonical mode reaches ocr_model.py:124 (by_paddleocr is replaced by docling_fallback; layouts limited to DeepDOC/Docling), and the value would come from the tenant_llm api_key JSON, else env, else "PaddleOCR-VL"; Go no longer sending it changes nothing.
5. Unverified: which tag commit changed datasetResource, forkPipelineResult's zero DatasetVersion, and ee-build behaviour.
