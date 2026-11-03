# D15 §12.2: apply-parser-config on fork datasets: enumeration and design (r2, 2026-11-03)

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
- **Vision keys.** The fork refuses a vision on/off change and the vision schema changes it names on a dataset with chunks; a quantization change is applied in place (`:382-392`)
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
| `forkrun.MarkEnrichmentDue` | WriteParserConfig path, markDatasetEnrichmentDue, marker tests | not called (r2 R2-1: the enrichment keys are vision keys, which the apply never changes) |

## 3. Design (option A; r2 after `review_d15_apply_parser_config_r1.md`)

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
4. the profile row `FOR UPDATE` and its config (the snapshot every document gets; the profile row serialises the
   apply against a concurrent dataset update);
5. preflight only: `DocumentConfigs` for the dataset's documents; a fork document without a row refuses the whole
   request with `ErrNoDocumentConfig` by name, before any write (L31). Nothing else is decided on this plain read
   (r1 #3);
6. per document, `UpdateDocumentConfig` (locks the config row, rank 5); inside its callback, from the locked
   `stored`, the plan of §3.3 (kept keys, target, reset-equivalence, no-op). No enrichment marker: the three
   enrichment-override keys (`forksettings/document.go:180`) are all `VISION_PARSER_CONFIG_KEYS`
   (`parser_config.go:200-202`), which the apply keeps as the row has them (R2-1). Then the
   `document.parser_id` update where §3.3 allows it (the row is already locked by step 1: no new lock). No purge,
   no task change, no counter change, no Qdrant call.

A `locktest.Record` pin asserts the sequence document, knowledgebase, fork_dataset_profile,
fork_document_config. r1 found no cycle against `InsertDocument`, `deleteDocRecordWithCounters`, the dataset
update with propagation, `applyForkKB`, `applyForkVisionToggle`, the PATCH config write, `resetForkDocument` and
run creation.

### 3.3 Per-document plan (computed from the locked row)
- **Target parser id** (r1 #1, #5): a port of the fork's `FileService.get_parser(doc_type, filename, default)`
  (`file_service.py:736-745`): `VISUAL` -> `picture`, `AURAL` -> `audio`, `\.(ppt|pptx|pages)$` -> `presentation`,
  `\.(msg|eml)$` -> `email`, else the dataset's method (`LegacyParserID(kb.parser_id)`); then `GoParserID`. It
  reads only `kb.parser_id` and the document's type and name; never `knowledgebase.parser_config` (stale after a
  fork method change, r1 #5) and never a DSL. `resolveDocumentParser` and `dedicatedDocumentParserID` are not used on this path (the latter lowercases names and adds `.dps`/`.dpt`, R2-2). Exact Python semantics: file type first; the regexes are case-sensitive and `$` also matches before one trailing newline (Go: `(?:\n)?\z`). Lives in
  `forksettings` (pure, unit-pinned against the fork's four cases and the default).
- **Target config** = `UploadSnapshot(profile config, kept)`; the row is replaced by it, not merged (the action
  means "the dataset's settings"; keys only a document PATCH or an import added are dropped, pinned). `kept`, read
  from the locked `stored`:
  - `table_column_mode`, `table_column_roles` when the row holds them (the upload's per-file form keys);
  - **every `VISION_PARSER_CONFIG_KEYS` key exactly as the row has it**: a key the row holds keeps its value
    (explicit `false`/`null` included), a key the row lacks stays absent (removed from the snapshot). The apply
    therefore never writes a vision key, so the F-f rule (vision writes to document rows under the tenant index
    lock) does not arise, and the dataset update stays the one propagator of vision keys.
- **Reset-equivalent change** (r1 #2): the change would make the fork PATCH reset the document when (a) the target
  parser id differs from the row's `parser_id` (`chunkMethodSteps`), or (b) `ocr_override` differs between `stored`
  and the target, *including its removal* (a new comparison; `documentOCROverrideChanged` is false when the new
  config lacks the key, so it is not reused as is), or (c) the compilation-template group ids differ
  (`normalizeTemplateGroupIDs` + `templateGroupIDsChanged` on copies).
- **Parse state**: a document "has parse output" unless `chunk_num == 0` and `progress <= 0` (the fork's own
  propagation predicate; every task is terminal by step 2). A reset-equivalent change on a document with parse
  output leaves it **unchanged** (neither `parser_id` nor the row) and counts it in `reparse_required_documents`.
  Otherwise the row (and, for (a), `parser_id`) is written. A failed run's partial output (`progress < 0`) is
  purged by the next re-parse with delete, as today.
- `pipeline_id` / `pipeline_version_id` / upstream `document.parser_config` on fork documents: untouched (no fork
  reader; fork datasets refuse pipelines).
- Recorded, not fixed here (lab-only, rc3-merge-era): uploads into fork datasets choose `parser_id` through
  `resolveDocumentParser`, which diverges from `get_parser` (images and emails in fork datasets whose upstream
  config declares those families; by reading). Goes to the D15 follow-ups list; not the production register (the
  fork is correct).

### 3.4 Response and wire
rc3's counts keep their meaning; `total_documents = updated_documents + unchanged_documents +
reparse_required_documents`. New additive field `reparse_required_documents` (int64, always present, 0 on non-fork
datasets). The handler's success message stays rc3's when it is 0; otherwise it says N parsed files keep their
settings because applying them would reset the file, and that changing them per file resets the file (it does
not queue a parse).

### 3.5 Web half (required, r1 #4)
- `fork-profile/saving-button.tsx`: after a save answered `code === 0` that changed `chunk_method` or
  `parser_config` on a dataset with documents, open `ApplyParserConfigDialog` (as `index.tsx:276-286`).
- The dialog takes a `variant` (fork / upstream). Fork text: the files' settings are replaced by the dataset's
  except table-column and vision settings; parsed files whose chunk method, OCR override or template groups would
  change are skipped; re-parse to update content; no enrichment is triggered by the apply. The success toast uses the
  response: `reparse_required_documents` > 0 shows the count. Upstream text and behaviour unchanged.
- `IApplyDatasetParserConfigResult` gains the field. Jest: dialog opens / does not open (failed save, no change,
  no documents), zero / non-zero skipped rendering.

### 3.6 Pins (one per input-shape cell; each mutation-checked)
| Cell | Pin asserts | Mutant that must fail it |
|---|---|---|
| `get_parser` port: visual, aural, ppt/pptx/pages, msg/eml, other x dataset methods incl. `knowledge_graph`, `tag` | the fork's id, Go-mapped | one branch dropped / order swapped |
| method changed after create (naive -> book) x image, eml, spreadsheet | target from `kb.parser_id`, not the stale upstream config | selector reads `knowledgebase.parser_config` |
| same parser, config differs, parsed doc | row = snapshot; parser_id, chunks, counters, tasks unchanged | write skipped |
| target equals row | unchanged count; no write, no marker | equality dropped |
| document-only key / imported row with keys the profile lacks | key dropped (replace) | merge instead of replace |
| table-column keys held / not held | kept / absent as profile has it | kept set emptied |
| vision keys: held true, held false, held null, absent | exactly as the row had them | vision keys taken from the profile |
| method change, unparsed (progress 0, chunk 0) | parser_id = target, row = snapshot | parser write dropped |
| method change, parsed (chunk > 0); progress > 0 with chunk 0 | unchanged, counted | parse-state check dropped / predicate narrowed to chunk_num |
| method change, failed (progress < 0, chunk 0) | written | predicate `progress == 0` |
| OCR override changed / removed, same parser, parsed and unparsed | parsed skipped+counted, unparsed written | reset check (b) dropped; removal not detected |
| template groups changed, same parser, parsed and unparsed | as above | reset check (c) dropped |
| concurrent PATCH writing `enable_vision_rag=false` between preflight and lock | false survives | kept keys from the preflight read |
| doc without a fork row | whole request refused, nothing written | row-check after writes |
| non-terminal task | `CodeConflict`, nothing written | task check dropped |
| profile and row differ in enrichment keys | row keeps its enrichment keys; no marker row | enrichment keys taken from the profile |
| selector edge: `X.PPT`, `.dps`, `.dpt`, `a.eml\n`, a VISUAL file named `.pptx` | dataset method, dataset method, dataset method, `email`, `picture` | lowercasing; Go's extension list; `$` as `\z`; extension before type |
| OCR override equivalence: absent / `null` / `inherit`; case, whitespace, duplicate-language variants | no reset (written on parsed docs) | raw `!=` comparison |
| template groups equivalence: top-level vs `ext`, string vs list, duplicates, reordered; removed entirely | equal: no reset; removed: reset-equivalent | raw comparison; removal not detected |
| mixed dataset | `total = updated + unchanged + reparse_required` | a counter dropped |
| > 200 documents, failure on page 2 | all rolled back | per-page commit |
| lock order | locktest sequence | kb lock before documents |
| permission | other tenant: hidden not-found before any lock | permission after writes |
| non-fork dataset | rc3's five existing tests unchanged; `reparse_required_documents` 0 | — |
| MySQL (integration tier) | apply racing a document PATCH and an upload: no deadlock | — |
| web | per §3.5 | — |

## 4. Option B (not recommended): reset parsed documents whose method changes
Per changed document, the PATCH's reset: run lease (`GuardForkDocuments`), prior-parse refusal, admission
(`admitForkReparseAs`), `Guard.Purge`, `resetForkDocument`. Equals N fork chunk-method PATCHes. Costs: a bulk
destructive purge (Qdrant text and vision points, objects, metadata) behind a confirm dialog; leases and purges
cannot run inside one SQL transaction, so rc3's all-or-nothing rollback is lost; admission per document. It would
need its own operator OK.

## 5. Review r1 disposition (`review_d15_apply_parser_config_r1.md`, codex gpt-6-astra, SHIP WITH FIXES)
Each finding re-checked against the code before acceptance.
1. #1 (High) accepted: `get_parser` port (`file_service.py:736-745` read; `document_parser_selection.go:159-161`
   keeps the dataset method for declared families). §3.3.
2. #2 (High) accepted: OCR override / template group resets (`forksettings/document.go:473-510` read). §3.3.
3. #3 (High) accepted: plan computed in the `UpdateDocumentConfig` callback. §3.2 step 5-6.
4. #4 (Medium) accepted: `en.ts:882` promises replacement of all file-specific settings; the hook discards the
   result. §3.5.
5. #5 (Medium) accepted: the fork dataset update writes `parser_id` only (`fork_routes.go:584-588`;
   `UpstreamParserConfig` only at create, :274). Covered by #1's selector; pins added.
6. #6 (Low) accepted: second row creator is the lab-data importer (`labdata/importer.go:668`); bulk marker
   `markDatasetEnrichmentDue` (`fork_vision_settings.go:482`) already exists, so no cap (open point 3);
   `applyForkVisionToggle` is reached from `Ingest` too; readers of `fork_document_config`: forkrun
   (`planConfigs`, admission), the PATCH, the list/GET projections, the vision propagation.
7. #7 (Low) accepted: the fork applies a quantization change in place on a dataset with chunks
   (`dataset_api_service.py:382-392`); §1's "schema changes refused" is narrowed to the vision on/off change and
   the schema settings it names. Irrelevant to the design (the apply writes no vision key).
- Implementer question (vision keys without the Kvrocks lock): answered by never writing a vision key (§3.3).
- Open points: skip-and-count extended to (b)/(c); replace from the locked row; no enrichment marking at all
  (R2-1); one transaction, with the >200 rollback pin and the MySQL race check.

## 6. Review r2 disposition (Round 2 section of `review_d15_apply_parser_config_r1.md`, SHIP WITH FIXES; cap reached)
- R2-1 (Low) accepted, verified (`document.go:180`, `parser_config.go:200-202`): marker call, its pin and the
  dialog's enrichment sentence removed; a no-marker pin added.
- R2-2 (Medium) accepted, verified for the selector (`document_parser_selection.go:29-49` lowercases and adds
  `.dps`/`.dpt`): equivalence and boundary cells added to §3.6. The OCR/template normalizers are reused from
  `forksettings` (the PATCH's own), so equivalence is the PATCH's by construction; the pins prove it.
- Remaining risk. Regression (this slice): none known in the design; the >200 rollback and the MySQL race are
  unobserved until implemented. Pre-existing: lab uploads into fork datasets choose `parser_id` through
  `resolveDocumentParser` (diverges from `get_parser`; mislabelled parsed files will show up in
  `reparse_required_documents`), admission runs only naive/general PDF and EPUB, rc3 locks the knowledgebase row
  first on non-fork datasets.
