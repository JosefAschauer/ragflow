# Review r1: D15 §12.2 apply-parser-config on fork datasets (enumeration + design r1)

Reviewer: codex gpt-6-astra (profile: default), findings verified by the codex-code-reviewer agent; finding 5 added by it.
Scope: `d15_apply_parser_config_enum.md` at `58541b9ff` (worktree `/home/jo/rf/ragflow_go-rc3`, branch `lab/d15-rc3`). Plan review, no code. Raw Codex output: `/tmp/ragflow-go-codex-review-d15apc.out`. Codex left the tree unchanged (`git status --short` checked).

## Impact checked

CodeGraph initialized in the worktree (`codegraph callers/impact/node`), Serena `find_referencing_symbols` for the `WriteParserConfig` method value (dispatched by `DocumentPlan.Execute`).

| Symbol | Tool | Callers / writers / readers |
|---|---|---|
| `ApplyDatasetParserConfig` | CodeGraph | router -> handler -> service; service, handler, router tests |
| `ForkProfileDAO.UpdateDocumentConfig` | CodeGraph + Serena | `applyForkKB`, `applyForkVisionToggle`, `propagateForkVisionSettings`, `forkPatchEffects.WriteParserConfig` (method value), DAO test |
| `applyForkVisionToggle` | CodeGraph | `StartParseDocuments` (document_parse.go:153) **and `Ingest` (document_ingest.go:171,209,238)**; plan names only parse start |
| `SnapshotDocumentConfig` | CodeGraph | `InsertDocument` (local/web/empty upload, convertFiles, sync), backfill; **the lab-data importer creates rows directly** (importer.go:666; DAO comment fork_profile.go:268-270) |
| `UploadSnapshot` | CodeGraph | `SnapshotDocumentConfig`; unit tests |
| `resolveDocumentParser` | CodeGraph | `UploadLocalDocuments`, `UploadWebDocument`, `convertFiles`, `insertSyncDocument`, `ApplyDatasetParserConfig`, tests |
| `forkrun.MarkEnrichmentDue` | CodeGraph | `WriteParserConfig`, **`markDatasetEnrichmentDue` (fork_vision_settings.go:482, from `applyInTx`)**, marker tests; plan §2 misses the dataset bulk caller |
| `fork_document_config` readers | CodeGraph | `DocumentConfigs` -> propagation, `checkForkDocumentRow`, `forkDocumentConfig` (PATCH), `ForkDocumentConfigs` (list/GET projection); `GetDocumentConfig` -> `SQLStore.DocumentConfig` -> admission, run (`planConfigs`), enrichment backfill (enrichment.go:785), enrich.go:99. Plan §2 lists no readers. |
| fork `document.parser_id` readers | CodeGraph | `forkParserID` -> `planRecords`, `forkTask` -> admission, plan, parse, enrichment. Retrieval/answer adapters return ids only; answer masks upstream `document.parser_config`. |

Lock order vs concurrent writers (Codex, spot-checked): InsertDocument (doc -> kb -> profile -> config), deleteDocRecordWithCounters (doc -> kb -> config), dataset update / UpdateConfig / propagation (kb -> profile -> configs, docs read only; the profile row serialises it against the apply), applyForkKB / applyForkVisionToggle (unlocked profile read -> one config lock), PATCH config write (config -> `task` marker), resetForkDocument (task cleanup, then a separate doc -> kb tx), run creation `ensureRunIdentity` (doc -> ingestion_task). No deadlock cycle found for §3.2's order; `task` (enrichment markers) sits after `fork_document_config` in every writer. `ingestion_task` and `task` are different tables.

## Findings

| # | Severity | Where | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | plan §3.3 L114-118; `document_parser_selection.go:156-176` | `resolveDocumentParser` is the Go upload's selector, not the fork's: it returns the dataset selection before any dedicated parser whenever the dataset config declares the family. The general template declares `image` and `email`, so an image in a fork naive dataset gets `general`, where `FileService.get_parser` (`ragflow_p1/api/db/services/file_service.py:736-745`) always gives `picture` (VISUAL), `audio` (AURAL), `presentation` (ppt/pptx/pages), `email` (msg/eml), else the dataset method. For `knowledge_graph`/`tag` `templateDeclaredFamily` does attempt a DSL load; the failure is swallowed and the dataset method is kept. | Port `get_parser` for the fork branch (dedicated by type/extension, else `kb.parser_id`, then `GoParserID`); do not consult upstream template declarations. Record the existing upload divergence (images/emails in fork naive datasets) as a separate lab defect; this slice must not spread it to existing documents. | VERIFIED (selection order and `get_parser` from code; the concrete image -> `general` instance by reading the template declarations, not executed) |
| 2 | High | plan §3.3 L108-127; `forksettings/document.go:473-510`; `normalise.go:157-165` | "Parser id unchanged => config-only write" is not the fork's rule: the fork PATCH also resets on an OCR-override change or a compilation-template-group change with the same method (`plan.OCROverrideChanged || plan.TemplateGroupChanged` -> `StepReset`). Replacing the row with the profile snapshot can change or drop either on a parsed document while its output stays. | Treat a reset-sensitive effective change (OCR override, template groups; removal = inherit) like a method change: skip and count parsed documents, write unparsed ones. `documentOCROverrideChanged` returns false when the new config lacks `ocr_override`, so it cannot be reused unchanged for a replacement; compare normalised effective values. | VERIFIED |
| 3 | High | plan §3.2 step 5-6; `fork_profile.go:303-345,353-370` | Kept keys, equality and the enrichment decision would be computed from `DocumentConfigs` (plain read) and written later under `UpdateDocumentConfig`'s row lock. PATCH config writes and `applyForkVisionToggle` lock only the config row (not the document or kb row the apply holds), so a PATCH committing `enable_vision_rag=false` in between is overwritten by the apply's stale `true`. | Keep `DocumentConfigs` only for the whole-request missing-row preflight; derive kept keys, target, no-op and `EnrichmentKeysChanged` inside the `UpdateDocumentConfig` callback from the locked `stored`. Pin with a concurrent-PATCH case. | VERIFIED |
| 4 | Medium | plan §3.4-3.5; `web/src/hooks/use-apply-dataset-parser-config.ts`, `apply-parser-config-dialog.tsx:33-37`, `locales/en.ts:881-884` | The dialog ignores the response (fixed `parserSettingsApplied` toast) and its confirmation promises "all existing files, replacing any file-specific parser settings". Option A skips parsed method changes and keeps table/vision keys, so the user is told something false and never sees `reparse_required_documents`. Proposed message "this re-parses them" is wrong too: `resetForkDocument` resets, it does not enqueue a parse. | Make the web change mandatory: extend `IApplyDatasetParserConfigResult`, render the skipped count, fork-specific confirmation/completion text (kept overrides, possible enrichment work, "changing the method resets the file; parse it again"). Open the dialog only on `code === 0`. | VERIFIED |
| 5 | Medium | plan §3.3 L114 + §1 L36-48; `service/dataset/fork_routes.go:584-588`, `fork_routes.go:274` | (Added by the agent; strengthens #1.) The fork dataset update writes `knowledgebase.parser_id` but never rebuilds `knowledgebase.parser_config`, which keeps the create-time method's upstream template config. After a chunk-method change, exactly the case the dialog follows, `resolveDocumentParser` judges families against the old method's declaration: created `naive` -> changed to `book`, an unparsed image or `.eml` gets target `book` (stale `general` config declares `image`/`email`); created `book` -> changed to `qa`, a spreadsheet gets `general`. | Same fix as #1 (fork-native selector that reads only `kb.parser_id`); add pins "method changed after create" x {image, eml, spreadsheet}. | VERIFIED (code path: the only `UpstreamParserConfig` call in fork_routes.go is create, :274; the update path writes no `knowledgebase.parser_config`); outcome by reading, not executed |
| 6 | Low | plan §1 L33-35, §2 | Enumeration gaps: the importer is a second row creator (imported rows may hold keys the profile lacks, an input shape for the replacement); `markDatasetEnrichmentDue` is an existing bulk `MarkEnrichmentDue` caller (relevant to open point 3); `applyForkVisionToggle` is also reached from `Ingest`; §2 lists no `fork_document_config` readers. | Add them to §1/§2 and the pin input shapes. No code change implied. | VERIFIED |
| 7 | Low | plan §1 L49-50 | "refuses ... schema changes on a dataset with chunks" overstates it: the fork refuses the vision toggle and a retrieval-model change (`dataset_api_service.py:746-762`) but applies quantization changes in place (`:382-392`). | Reword. | VERIFIED |

## Plan claims verified (§1-§2)

Confirmed: endpoint route and contract; rc3 tx order (kb first, 200-row pages, task check, per-family update, single tx); L18 order and that adding fork writes to rc3's tx breaks it; fork run reads `document.parser_id` + fork row/profile, never upstream `parser_config` (runner.go:649-672); fork row has no parser id; `UpdateDocumentConfig` callers incl. the method value; `UploadSnapshot` + admitted table keys (`file_service.py:591-595`); `ApplyKB` keys; propagation predicate `chunk_num 0 and progress <= 0` (`dataset_api_service.py:207-213`); fork dataset update leaves document parser ids; per-document method change resets; web page never offers the dialog. Refuted or incomplete: sole-creator claim (#6), reset rule (#2), vision "schema changes" (#7), MarkEnrichmentDue callers (#6), "parser-id choice reused" from `resolveDocumentParser` (#1, #5). Brief-level note: the brief's `api/apps/document_api.py` is now `api/apps/restful_apis/document_api.py` in ragflow_p1; the plan itself does not cite it.

## Open points §5

1. Skip-and-count (option A), extended to reset-sensitive config changes (#2). Refusing the whole request for one parsed document is unnecessary; option B's bulk purge without all-or-nothing rollback does not fit a "re-parse manually" action.
2. Replace, not merge, with the explicit kept set, computed from the locked row (#3). A merge would keep document-only keys the action is meant to drop.
3. No cap: the dataset update already bulk-marks every document (`markDatasetEnrichmentDue`) and marker writes batch at 100. Disclose possible enrichment work in the dialog text (#4).
4. Keep one transaction (rc3's atomic contract). Add a fork-branch >200-document rollback pin and an integration-tier MySQL concurrency check; lock duration on large datasets is unmeasured.

## Question for the implementer (not a finding)

L18's F-f amendment puts vision-setting writes to `fork_document_config` under the Kvrocks tenant index lock (L26). The apply writes the profile's vision values into rows that lack those keys, without that lock. State whether that path is exempt (as `applyForkVisionToggle` is) or whether the apply skips vision keys the row lacks.

## Pin table (§3.6) gaps (one pin per cell)

Add: dedicated families (image, audio, ppt/pptx/pages, msg/eml) x dataset methods incl. `knowledge_graph`/`tag`, and x "method changed after create" (#1, #5); OCR override / template group change and removal with unchanged parser, parsed and unparsed (#2); concurrent PATCH between preflight and lock (#3); target equals row (no-op, no marker); document-only key dropped; imported row with keys the profile lacks; kept key absent vs explicit false/null; mixed counts with `total = updated + unchanged + reparse_required`; parse-state boundaries (progress > 0 with chunk_num 0, failed progress < 0); fork-branch rollback across > 200 documents; web: zero/nonzero skipped count rendering, no dialog on a failed save.

## Tests touched

None (plan review; nothing executed).

## Verdict

SHIP WITH FIXES (design). Option A is right; fix the selector (#1, #5), reset-sensitive settings (#2), locked-state planning (#3) and the web result/text (#4) before implementation.

# Round 2 (final, cap 2): design r2 at `377312e40`

Reviewer: codex gpt-6-astra (profile: default); findings verified by the codex-code-reviewer agent, who reached R2-1 independently before Codex reported it. Raw output: `/tmp/ragflow-go-codex-review-d15apc-r2.out`. Tree unchanged.

## Impact checked (round 2)

CodeGraph initialized; Serena for the `WriteParserConfig` dispatch (`DocumentPlan.Execute`).
- `GoParserID` / `LegacyParserID` (entity/dataset.go:79,99): the only alias is `naive` <-> `general`; `picture`, `audio`, `presentation`, `email`, `knowledge_graph`, `tag` pass unchanged both ways. Callers: dataset create/update, PATCH `CheckReset`/`Reset`; `forkParserID` (runner.go:654), backfill, list projection, `UpdateForkDocument`.
- `get_parser` inputs: Python call sites `file_service.py:667` and `file2document_api.py:78` pass `kb.parser_id` as the default (the r2 port reads the same); stored `document.type` values `visual`/`aural` agree.
- `documentOCROverrideChanged`, `normalizeTemplateGroupIDs`, `templateGroupIDsChanged`: PATCH planner and golden tests.
- `planConfigs` (admission, `Run`, `Enrich`, backfill `Queue`); `forkParserID` -> `planRecords`, `forkTask`.
- Vision-key readers: sidecar `canonical_plan.py:324` (effective config fills non-null profile values), `vision_rag.py:141` (explicit `false` opt-out). Absent-stays-absent therefore matches today's run behaviour.
- `EnrichmentKeysChanged` key set `document.go:180` vs `visionParserConfigKeys` `parser_config.go:183-202`: all three enrichment keys are vision keys.

## Round-1 disposition check

| R1 item | r2 | Evidence |
|---|---|---|
| #1 selector | Resolved | §3.3 ports `get_parser` (`file_service.py:736-745`), reads only `kb.parser_id`, type, name |
| #2 reset-sensitive | Resolved in design, pins incomplete (R2-2) | §3.3 (b)/(c), removal = inherit; `forksettings/document.go:473-510` |
| #3 stale planning | Resolved | §3.2 step 6 plans in the callback; `fork_profile.go:308-325` locks and decodes before calling it |
| #4 web | Resolved in design | §3.5 variant text, skipped count, `code === 0` gating |
| #5 stale upstream config | Resolved | selector never reads `knowledgebase.parser_config` |
| #6 enumeration | Resolved via §5 | — |
| #7 quantization wording | Resolved | §5 |
| vision-key question | Resolved (never write a vision key) | consequence R2-1 |
| pin gaps | Partly (R2-2, R2-1) | — |

Parser-id write after the config lock: no new lock (document rows held since step 1), same transaction, decision from the locked `stored`. Consistent with L18. No new lock-order issue.

## New findings (round 2)

| # | Severity | Where | Issue | Fix | Status |
|---|---|---|---|---|---|
| R2-1 | Low | §3.2 step 6, §3.5 ("enrichment work may follow"), §3.6 row "enrichment key changed"; `document.go:180,259-271`; `parser_config.go:200-202` | `EnrichmentKeysChanged` compares only `artifact_enrichment_enabled`, `artifact_enrichment_vlm_model`, `artifact_heading_prefix_enabled`; all three are `VISION_PARSER_CONFIG_KEYS`, which r2 keeps exactly (absence included). The apply can never change them, so the `MarkEnrichmentDue` call is dead and the pin is unsatisfiable (its mutant cannot be killed). The dialog's "enrichment work may follow" is false for the apply itself. | Drop the marker call and that pin. Add the opposite pin instead: profile and row enrichment keys differ, the apply writes no marker and leaves the keys as they are. Remove the enrichment sentence from the fork dialog text, or attribute it to the preceding dataset save (`markDatasetEnrichmentDue`). | VERIFIED |
| R2-2 | Medium | §3.3 (b)/(c), §3.6; `normalise.go:67,108,157-165`; `file_service.py:736-745` | The pin table still misses the equivalence and boundary cells that prove an exact port. (b): absent / null / explicit `inherit` and case/whitespace/duplicate-language variants normalise equal (no reset). (c): groups removed entirely, top level vs `ext`, string vs list, duplicates, reordering. Selector: Python's regex is case-sensitive (`X.PPT` -> dataset method), so is `.dps`/`.dpt` (dataset method; Go's `dedicatedDocumentParserID` lowercases and adds `.dps`/`.dpt`); type wins over suffix (visual `.pptx`); Python `$` also matches before a trailing newline. | Enumerate these cells with the expected id / reset decision. Require normalised OCR comparison; do not reuse `dedicatedDocumentParserID` or lowercase the name. | VERIFIED (by reading Python and Go; not executed) |

## Remaining risk

REGRESSION (this slice, before implementation): R2-1 and R2-2. The >200-document rollback and the MySQL race are planned pins, not observed.

PRE-EXISTING (not this slice):
- Uploads into fork datasets choose `parser_id` through `resolveDocumentParser`, not `get_parser` (lab defect, D15 follow-up list per §3.3; the fork is correct, so not the production register). A consequence for this slice: after any apply, parsed documents that the upload mislabelled (for example an image stored as `general` in a naive dataset) show up as `reparse_required_documents` although the user changed nothing for them; unparsed ones are corrected. Expected, but the dialog count will surprise until the upload is fixed.
- Fork admission only runs naive/general PDF and EPUB (`vision_sidecar/canonical_plan.py:384-389`). `picture`/`email`/`tag`/... are mapped and recognised by the sidecar's chunker dispatch but refused at admission, so the apply can set an id the lab cannot run yet. Known gate; do not report it as new support.
- rc3's knowledgebase-first lock order on non-fork datasets (logged in the merge plan).

## Tests touched (round 2)

None (plan review; nothing executed).

## Verdict (round 2)

SHIP WITH FIXES. No High finding remains. R2-1 and R2-2 are edits to the plan text and the pin table; both can be applied without another review round (cap reached).
