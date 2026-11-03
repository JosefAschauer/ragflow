# D15 §12.2: apply-parser-config on fork datasets: enumeration and design (r1, 2026-11-03)

Operator decision (plan §12.2): rc3's `POST /api/v1/datasets/:dataset_id/documents/apply-parser-config` is
supported on fork-profile datasets **through the fork row**, as its own slice inside D15, before the deploy. Until
the slice lands the endpoint refuses fork datasets by name (`document_apply_parser_config.go:67-72`, pin
`TestApplyDatasetParserConfigRefusesForkDatasets`). Status: for review (codex `TIER: complex`). No code is written.

## 1. Hard facts (verified in the worktree `/home/jo/rf/ragflow_go-rc3`, branch `lab/d15-rc3`, tip `46093a3ee`)

- The endpoint: router -> `handler/document_apply_parser_config.go:12` -> `DocumentService.ApplyDatasetParserConfig`
  (`service/document/document_apply_parser_config.go:32-177`). Its only callers (CodeGraph): the handler, the
  handler test, the router `Setup`. Contract (doc comment :30-31, handler message :28): "resets document parser
  settings without changing parsed content or scheduling ingestion"; the user re-parses manually.
- rc3's transaction order: `knowledgebase` row `FOR UPDATE` (:41), permission and pipeline-dependency checks
  (:50-66), the lab's fork refusal (:69), `LoadPipelineDSL` of the dataset selection (:75), then pages of 200
  `document` rows `FOR UPDATE` (:93), their `ingestion_task` rows `FOR UPDATE` (:108, refusing any non-terminal
  task with `CodeConflict`, :113-116), per file family one `resolveDocumentParser` snapshot (:129), and one
  `UPDATE document SET parser_id, pipeline_id, pipeline_version_id, parser_config` per family (:160-164). One
  transaction for all pages (`TestApplyDatasetParserConfigRollsBackAllBatches`).
- **Lock order.** L18 (`go_lab_rebase_prompt.md:767-777`) ranks `document` rows, `knowledgebase` row,
  `fork_dataset_profile` row, `fork_object_inventory`, `fork_document_config`. rc3's path locks the
  knowledgebase row *before* the document rows. Adding fork-row writes to that transaction breaks L18. (On
  non-fork datasets rc3's order is upstream's own; plan §2 method 3: logged, not fixed.)
- **What a fork run reads** (`forkrun/runner.go:649-672`): `document.parser_id` (as `LegacyParserID`) and the
  document's `fork_document_config.parser_config`, else the profile's; the profile's as `kb_parser_config`; never
  the upstream `document.parser_config` (comment :659). Fork datasets refuse pipelines (F20), so
  `pipeline_id`/`pipeline_version_id` are empty on their documents.
- **The fork row holds no parser id.** The chunk method of a fork document is `document.parser_id`
  (`DocumentRow.ParserID` in `UpdateForkDocument`, `fork_document_update.go:114-117`).
- **Fork-row writers** (CodeGraph callers of `UpdateDocumentConfig`): `applyForkKB` (parse start, apply_kb),
  `applyForkVisionToggle` (parse start, `enable_vision_rag`), `propagateForkVisionSettings` (dataset update,
  under the tenant index lock), and the fork PATCH's `forkPatchEffects.WriteParserConfig` (reaches it through the
  method value, not a direct call). Creator: `SnapshotDocumentConfig` (from `InsertDocument` and the backfill)
  only; `TestForkDocumentConfigHasOneCreator` guards it. Every writer merges into an existing row;
  a missing row is `ErrNoDocumentConfig`.
- **The fork's dataset -> document config propagation has exactly three forms, and none changes a parsed
  document's config outside a re-parse:**
  1. upload: a full snapshot of the profile config with the upload's admitted form keys (`table_column_mode`,
     `table_column_roles`) shallow over it (`forksettings.UploadSnapshot`, `file_service.py:591-595`);
  2. apply_kb at parse start: `llm_id`, `enable_metadata`, `metadata` only (`forksettings.ApplyKB`);
  3. dataset update: the changed `VISION_PARSER_CONFIG_KEYS` only, to documents with `chunk_num` 0 and
     `progress <= 0` only, changed keys only (`PropagateVisionSettings`, `dataset_api_service.py` around :207-213).
  The fork has no bulk "apply the dataset's settings to its documents". The upstream contract has no fork analog.
- **A per-document chunk-method change in the fork resets the document.** `chunkMethodSteps`
  (`forksettings/document.go:536-553`) plans `StepReset` whenever `parser_id` changes; the PATCH then takes the run
  lease and admits (`CheckReset`), and `Reset` purges the fork output (`Guard.Purge`, L23), resets the task rows
  and releases the counters (`resetForkDocument`). The fork's dataset update accepts a chunk-method change on a
  dataset with chunks (`dataset_api_service.py:769`) and leaves the documents' `parser_id` as it was.
- **Vision keys.** The fork refuses a vision on/off change and schema changes on a dataset with chunks
  (`dataset_api_service.py:750-762`), and its dataset update is the propagator of vision keys to unparsed documents
  (F-f, under the tenant index lock, L18 amendment). The document-level `enable_vision_rag=false` is a deliberate
  per-document opt-out (`applyForkVisionToggle`; the propagation warns before overriding it).
- **Enrichment.** A fork-row write that changes an enrichment-override key marks the document's enrichment due in
  the same transaction (`WriteParserConfig` -> `forkrun.MarkEnrichmentDue`, an upsert on `task`); the ingestor's
  marker pass then plans enrichment (LLM calls) for that document.
- **Upstream resolution is unusable for fork content.** `LoadPipelineDSL` (:75) fails on fork-only methods
  (`knowledge_graph`, `tag`: merge-log decision 1), and `resolveDocumentParser`'s `rebuildParserConfig` builds a
  component-scoped config that carries no fork keys. Uploads into fork datasets still run `resolveDocumentParser`
  for the upstream columns (`document_upload.go:92,281`, `file2document.go:244`, `sync_document.go:121`) and
  snapshot the fork row beside it.
- **Web.** The action is unreachable for fork datasets today: `pages/dataset/setting/index.tsx:69` returns
  `ForkProfileDatasetSetting` before the upstream form, and the dialog (`apply-parser-config-dialog.tsx`, opened
  at `index.tsx:284` after a save that changed parser settings with `document_count > 0`) lives only in the upstream
  form. `fork-profile/` has no reference to it (grep). R2-6's "always fails" was wrong; it is "never offered".
  `fork-profile/saving-button.tsx` saves through `saveKnowledgeConfiguration` and offers nothing afterwards.

## 2. Impact checked (CodeGraph callers in the worktree index)

| Symbol | Callers | Slice effect |
|---|---|---|
| `ApplyDatasetParserConfig` | handler :23, handler test, router | gains a fork branch |
| `ForkProfileDAO.UpdateDocumentConfig` | applyForkKB, applyForkVisionToggle, propagateForkVisionSettings, WriteParserConfig (method value), dao test | one new caller; no change to it |
| `ForkProfileDAO.SnapshotDocumentConfig` | InsertDocument, backfillForkDataset, tests | none (the slice creates no rows) |
| `forksettings.UploadSnapshot` | SnapshotDocumentConfig | reused for the target config |
| `resetForkDocument` / `forkPatchEffects.Reset` | the PATCH only | none under option A (§4); reused under option B |
| `PropagateVisionSettings` | propagateForkVisionSettings, tests | none |
| `resolveDocumentParser` | upload (2), convertFiles, sync, apply | parser-id choice reused (§3.3), its config not |
| `forkrun.MarkEnrichmentDue` | WriteParserConfig path, marker tests | one new caller |

## 3. Design (option A, recommended)

### 3.1 Routing
In `ApplyDatasetParserConfig`, before rc3's locking transaction: read the dataset (no lock), run rc3's permission
check (`CheckResource ... OperationUpdate`) and the profile lookup (`ForkProfileDAO.ProfileConfig`, no lock). A
dataset without a profile takes rc3's path unchanged (including its kb-first order, upstream). A fork dataset
takes `applyForkDatasetParserConfig`; rc3's pipeline-dependency check and `LoadPipelineDSL` are skipped there
(fork datasets have no pipeline; the DSL load fails on fork-only methods). The by-name refusal and its pin go.
The fork-ness is re-checked under the profile lock inside the fork transaction (a profile is immutable once
written, L18, so a dataset cannot change sides; the re-check guards a concurrent dataset delete).

### 3.2 One transaction, L18 order
1. All `document` rows of the dataset `FOR UPDATE`, in id order, paged by 200 (all pages before step 3);
2. their `ingestion_task` rows `FOR UPDATE` per page, in rc3's document -> task order; any non-terminal task
   refuses the request with rc3's `CodeConflict` message (before any write);
3. the `knowledgebase` row `FOR UPDATE` (status valid; gone -> rc3's hidden not-found);
4. the profile row `FOR UPDATE` and its config (the snapshot every document gets; a concurrent dataset update
   waits);
5. the documents' `fork_document_config` rows read (`DocumentConfigs`); a fork document without one refuses the
   whole request with `ErrNoDocumentConfig` by name, before any write (L31: no partial rows, refusals first);
6. per document the plan (§3.3), then the writes: `document.parser_id` (only where §3.3 allows) and the fork row
   through `UpdateDocumentConfig` (which locks the row `FOR UPDATE`, rank 5), with `MarkEnrichmentDue` in the same
   transaction when `EnrichmentKeysChanged`. No purge, no task change, no counter change, no Qdrant call.

A `locktest.Record` pin asserts the sequence document, knowledgebase, fork_dataset_profile,
fork_document_config.

### 3.3 Per-document plan
- **Target config** = `UploadSnapshot(profile config, kept)`, where `kept` is the document row's current values of
  (a) the upload's admitted form keys `table_column_mode`, `table_column_roles` (per-file form input; the fork's
  upload puts them over the dataset config), and (b) every `VISION_PARSER_CONFIG_KEYS` key the row holds (the
  dataset update is the one propagator of vision keys, F-f; this keeps a per-document `enable_vision_rag=false`
  opt-out). A key in (a) or (b) the row does not hold stays as the profile has it. The write replaces the row's
  config with the target (the apply's meaning: "the dataset's settings"), not a merge.
- **Target parser id** = the parser an upload of the same file would get now: the selection of
  `resolveDocumentParser(kb, name, filetype, kb.ParserConfig)` (Go id), its config discarded. This keeps the
  dedicated-parser families (pictures, audio, …) as the upload assigns them. **To be checked in implementation:**
  that the selection never needs a DSL for the fork's ids; where `rebuildParserConfig` fails it keeps the dataset
  selection, which is the fork's dataset method, also acceptable.
- **Parser change and parse state.** A document whose target parser id differs from its own:
  - with no parse output (`chunk_num` 0 and `progress <= 0`, the fork's own unparsed predicate, and every task
    terminal, already enforced): `parser_id` and the fork row are written; nothing to purge (a failed run's partial
    output is purged by the next re-parse with delete, as today);
  - with parse output: **left unchanged** (neither `parser_id` nor the row), and counted. Writing the new method's
    config under the old `parser_id`, or the new `parser_id` over the old method's chunks, both break the pairing
    every fork run and retrieval assumes; the fork's only way to change a parsed document's method is the reset.
  A document whose parser id stays gets its row written whatever its parse state (a config-only change, as the
  fork PATCH's config path does without a reset).
- `pipeline_id` / `pipeline_version_id` / upstream `document.parser_config` on fork documents: untouched (no fork
  reader; fork datasets refuse pipelines).

### 3.4 Response and wire
rc3's counts keep their meaning: `total_documents`; `updated_documents` (row or parser id written);
`unchanged_documents` (target equals the row and the parser id). New additive field
`reparse_required_documents` (int64, always present, 0 on non-fork datasets) for the
parsed documents left unchanged because their method would change, and the handler's message names them: "...
N parsed files keep their chunk method; change it per file (this re-parses them)". The web dialog shows the
message it is given (to verify; otherwise a small web change).

### 3.5 Web half
`fork-profile/saving-button.tsx`: after a successful save that changed `chunk_method` or `parser_config` on a
dataset with documents, open the existing `ApplyParserConfigDialog` (as `index.tsx:276-286` does). Jest pin for
the open/no-open cases. This makes §12.2's "the web action stays visible for fork datasets" true.

### 3.6 Pins (one per input-shape cell; each mutation-checked)
| Cell | Pin asserts | Mutant that must fail it |
|---|---|---|
| same method, config differs, parsed doc | row = snapshot; parser_id, chunks, counters, tasks unchanged | write skipped |
| kept keys | `table_column_*` and vision keys (incl. `enable_vision_rag=false`) survive | kept set emptied |
| method change, unparsed doc | parser_id = target Go id, row = snapshot | parser write dropped |
| method change, parsed doc | doc and row unchanged; `reparse_required_documents` 1 | parse-state check dropped |
| doc without a fork row | whole request refused, no row/doc written | row-check moved after writes |
| non-terminal task | `CodeConflict`, nothing written | task check dropped |
| enrichment key changed | `task` marker row exists | marker call dropped |
| lock order | locktest sequence | kb lock before documents |
| non-fork dataset | rc3's existing five tests unchanged | — |
| permission | other tenant -> hidden not-found before any lock | permission after writes |

## 4. Option B (not recommended): reset parsed documents whose method changes
Per changed document, the PATCH's reset: run lease (`GuardForkDocuments`), prior-parse refusal, admission
(`admitForkReparseAs`), `Guard.Purge`, `resetForkDocument`. Equals N fork chunk-method PATCHes. Costs: a bulk
destructive purge (Qdrant text and vision points, objects, metadata) behind a dialog whose text says "re-parse
files manually"; leases and purges cannot run inside one SQL transaction, so the all-or-nothing rollback rc3
pins is lost (partial application on failure); admission per document. It would need its own operator OK.

## 5. Open points for the review
1. Option A's skip-and-count vs refusing the whole request when a parsed document's method would change.
2. Whether replacing the row (vs merging the snapshot over it) is the right reading of "apply the dataset's
   settings" for keys a document PATCH added that the profile lacks.
3. Whether enrichment marking on many parsed documents at once needs a cap or an operator note (LLM cost; the
   PATCH marks one document at a time).
4. Locking every document row of a large dataset in one transaction (rc3 does the same, page by page).
