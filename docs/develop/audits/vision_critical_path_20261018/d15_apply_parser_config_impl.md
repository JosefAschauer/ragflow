# D15 §12.2: apply-parser-config on fork datasets: implementation record (2026-11-03)

Implements `d15_apply_parser_config_enum.md` r2 (option A; codex gpt-6-astra r1 + r2, cap reached) in the worktree
`/home/jo/rf/ragflow_go-rc3`, branch `lab/d15-rc3`, on `6e2c50117`. Not deployed. Not reviewed yet (Claude-authored
diff: codex `TIER: complex` per the review route).

## Impact checked (CodeGraph CLI in the worktree)

| Symbol | Callers / reach | Effect |
|---|---|---|
| `DocumentService.ApplyDatasetParserConfig` | `documentServiceIface` -> handler :23, handler tests, router `Setup` (method value, route POST) | routing added before rc3's transaction; the by-name fork refusal removed |
| `ApplyDatasetParserConfigResponse` | service, handler, handler tests | additive field `reparse_required_documents` (no `omitempty`) |
| `ForkProfileDAO.UpdateDocumentConfig` | `applyForkKB`, `applyForkVisionToggle`, `propagateForkVisionSettings`, `WriteParserConfig` (method value), DAO test | one new caller, unchanged |
| `ForkProfileDAO.DocumentConfigs` | propagation, `checkForkDocumentRow`, `forkDocumentConfig`, `ForkDocumentConfigs`, DAO test | one new caller (preflight), unchanged |
| `readProfileConfig` | `ProfileConfig`, `SnapshotDocumentConfig`, `UpdateConfig` | new thin wrapper `LockProfileConfig` (locked read in the caller's tx) |
| `UploadSnapshot` | `SnapshotDocumentConfig`, tests | reused, unchanged |
| `normalizeOCRConfig`, `ocrOverride`, `templateGroupIDsChanged` | `planDocumentPatch`, golden tests | reused, unchanged; `documentOCROverrideChanged` not reused (false when the new config lacks the key) |
| `dao.ErrForkDocumentPatch` | still used by `document_dataset_update.go:251` (upstream per-document write) and its pin | kept |

Serena was not exposed in this session; the one method-value reach (router `Setup`) and the interface dispatch were
found by CodeGraph. Writers reached by the new code: `fork_document_config` (via `UpdateDocumentConfig` only, never a
create) and `document.parser_id` (rows locked at step 1). No new guard that can fail another writer.

## Input shapes x pins (design §3.6, one pin per cell)

Mutation runners (session scratch, not kept):
`/tmp/claude-1000/-home-jo-rf-ragflow-go/19746243-478d-475c-992d-1d40fc3ecce8/scratchpad/mutate.py` and `mutate_web.py`
beside it (each mutant applied to the source,
the named pin run through `docker/go-lab-test.sh`, the file restored and diffed against a backup). Every mutant was
KILLED; the observed failure is quoted.

| Cell | Pin | Mutant | Observed failure |
|---|---|---|---|
| get_parser: visual, aural, ppt/pptx/pages, msg/eml, other x general/book/knowledge_graph/tag | `TestDocumentParserIDPortsGetParser` | FS-1..4 one branch dropped | `DocumentParserID("visual", "photo.png", "general") = "general", want "picture"` (and aural/ppt/msg analogues) |
| same, Go id mapping | same | FS-9 `GoParserID` dropped | `= "naive", want "general"` |
| selector edges: `X.PPT`, `a.EML`, `.dps`, `.dpt`, `a.eml\n`, `a.eml\n\n`, VISUAL `.pptx`, AURAL `.eml` | `TestDocumentParserIDSelectorEdges` | FS-5 extension before type; FS-6 `(?i)`; FS-7 `dps|dpt` added; FS-8 `$` as `\z` | `("visual", "slide.pptx") = "presentation"`; `("doc", "X.PPT") = "presentation"`; `("doc", "a.dps") = "presentation"`; `("doc", "a.eml\n") = "book"` |
| method changed after create (general -> book, stale template declares image/email) x image, eml, spreadsheet | `TestForkApplyTargetsTheDatasetMethodNotTheStaleTemplate` | SVC-1 selector via `resolveDocumentParser` on `kb.parser_config` | `xls: parser_id "general" ...; want "book"`, `img: parser_id "book" ...; want "picture"` |
| same parser, config differs, parsed doc | `TestForkApplyConfigOnlyChangeOnParsedDocument` | SVC-2 write skipped | `doc = general {"doc_only":1,"layout_recognize":"Docling"} 10 1; want the snapshot` |
| target equals row (no write, no marker) | `TestForkApplyLeavesAnEqualRowAlone` (SQLite trigger aborts any row update) | SVC-3 equality dropped | `counts = {... Updated:1 Unchanged:0 ...}; want updated 0 unchanged 1` |
| document-only key / imported row keys (replace) | `TestDatasetConfigForDocumentReplacesTheRow` | FS-10 merge | target keeps `doc_only`, `imported_key` |
| table-column keys held / not held | same | FS-11 kept set emptied | `table_column_mode "off"` instead of the row's `auto` |
| vision keys held true / false / null / absent | same | FS-12 vision from profile; FS-13 absent not removed | target carries the dataset's `enable_vision_rag:true`, `vision_page_dpi:144` |
| method change unparsed (0, 0) | `TestForkApplyMethodChangeByParseState` | SVC-4 parser write dropped | `unparsed: parser_id "general" ...; want "book"` |
| method change parsed (chunks > 0); progress > 0, chunks 0 | same | SVC-5 parse-state dropped; SVC-6 narrowed to `chunk_num` | `Updated:4 ... Reparse:0`; `Updated:3 ... Reparse:1`, want 2/2 |
| method change failed (progress < 0, chunks 0) | same | SVC-7 predicate `progress != 0` | `Updated:1 ... Reparse:3` |
| OCR override changed / removed, template groups changed, same parser, parsed and unparsed | `TestForkApplyConfigResetByParseState` | SVC-8 reset checks (b)/(c) dropped | `parsed=true: Updated:2 Reparse:0; want reparse 2` |
| OCR equivalence: absent / null / inherit; case, whitespace, duplicate languages; changed; removed | `TestDatasetConfigForDocumentOCRReset` | FS-14 raw comparison; FS-15 `documentOCROverrideChanged` | `absent_vs_inherit: reset = true`; `removed: reset = false` |
| template groups: top level vs ext, string vs list, duplicates/blanks, empty vs absent; reordered, changed, removed, removed from ext | `TestDatasetConfigForDocumentTemplateGroupReset` | FS-16 raw comparison; FS-17 removal gated on presence | `top_level_vs_ext: reset = true`; `removed: reset = false` |
| concurrent PATCH `enable_vision_rag=false` between preflight and lock | `TestForkApplyPlansFromTheLockedRow` (test seam `afterForkApplyPreflight`) | SVC-9 kept keys from the preflight read | `row = {"enable_vision_rag":true,...}; want the PATCH's false kept` |
| doc without a fork row | `TestForkApplyRefusesBeforeAnyWrite/no_fork_row` | SVC-10 preflight dropped (refusal comes from the write) | `apply = <nil>, 500, ... ErrNoDocumentConfig; want code 102` |
| non-terminal task | `.../running_task` | SVC-11 task check dropped | `apply = {Updated:2}, 0, <nil>; want code 409` |
| profile and row differ in enrichment keys; no marker | `TestForkApplyKeepsTheRowsEnrichmentKeys` | FS-18 enrichment keys from the profile | row carries the profile's `artifact_enrichment_*` |
| mixed dataset `total = updated + unchanged + reparse_required` | `TestForkApplyCountsAMixedDataset` | SVC-12 / SVC-13 a counter dropped | `Unchanged:0` / `Reparse:0` |
| > 200 documents, failure on the 201st row | `TestForkApplyRollsBackAcrossPages` | SVC-14 no single transaction | `parser_id writes survived: 200` |
| lock order (config-only fixture) | `TestForkApplyFollowsTheL18LockOrder` | SVC-15 kb lock before documents | `locked tables in order [knowledgebase document knowledgebase fork_dataset_profile fork_document_config]` |
| permission | `TestForkApplyChecksPermissionFirst` (no lock recorded, nothing written) | APC-1 grant check dropped | `outsider apply = {Updated:1}, 0, <nil>` |
| routing: fork dataset / non-fork dataset | `TestApplyDatasetParserConfigForkLeavesUpstreamColumns`; rc3's `...ReplacesSettingsAndPreservesContent` (+ `reparse_required_documents == 0`) | APC-2 fork -> rc3 path; APC-3 all -> fork path | upstream columns changed; `code=102 err=dataset kb-1 has no fork profile` |
| wire: field always present, message names the count | `TestApplyDatasetParserConfigHandlerReportsReparseRequired` | HND-1 message ignores the count; HND-2 `omitempty` | `reparse=2: message "Parser settings applied. ..."`; `reparse=0: reparse_required_documents = ""` |
| MySQL: apply racing an upload and a PATCH row write (integration tier) | `TestForkApplyRacingUploadAndPatchDoesNotDeadlockOnMySQL` | SVC-15 kb lock before documents | `apply = 500, Error 1213 (40001): Deadlock found` |
| web: dialog opens after a saved method / parser_config change; not after a failed save, no change, no documents | `saving-button.test.tsx` "apply-parser-config offer" | WEB-1 code gate dropped; WEB-2 change gate dropped; WEB-3 document gate dropped; WEB-4 parser_config ignored; WEB-5 upstream variant | the matching `it` fails each time |
| web: fork / upstream wording; zero / non-zero skipped toast | `__tests__/apply-parser-config-dialog.test.tsx` | WEB-6 count ignored; WEB-7 fork wording dropped | `names the skipped parsed files ...`; `shows the fork wording ...` |

The MySQL pin ran on a throwaway MySQL (handover R57 recipe: lab image digest
`mysql@sha256:2764fe57...`, internal network `d15apc-it-net`, alias `mysql-it`, no ports; container and network
removed afterwards). rc3's existing `TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL` passed in the same run.

## Deviations from the design, with reasons

1. **Reordered template groups are reset-equivalent.** §3.6 lists "reordered" among the equivalent variants. The
   fork compares the normalised lists with `!=` (`_parser_config_compilation_template_group_ids`,
   `chunk_post_processor.py:451-476`, keeps order; `document_api.py:135-140`), and §6 R2-2 requires the PATCH's own
   normalisers "by construction". The pin follows the fork: reordered -> reset.
2. **OCR languages keep their case.** "case variants equal" holds for `mode` and `scan_policy` (lowered by
   `normalize_ocr_config`); languages are only stripped and de-duplicated in the fork, so `EN` vs `en` is a change.
   The pin uses case variants of the words only.
3. **Lock-order pin on a config-only fixture.** `locktest.Record` records every UPDATE by table; the parser_id write
   re-touches a document row held since step 1 (no new InnoDB lock), which the recorder reports as `document` after
   `fork_document_config`, and `AssertSequence` rejects a non-monotone sequence. The locktest pin therefore runs on a
   fixture without method changes; the parser-write path is covered by the behavioural pins and the MySQL race pin
   (whose fixture does not change the method either). Tooling gap, not patched here: `locktest` cannot express a
   re-touch of a held row.
4. **Method-change comparison is case-insensitive** (`pyvalue.Lower` on the legacy ids, as `chunkMethodSteps`):
   a case-only difference is neither a reset nor a parser_id write.
5. **Test seam.** `DocumentService.afterForkApplyPreflight` (nil in production) lets the concurrent-PATCH cell write
   inside the apply's transaction between preflight and row lock (SQLite cannot run a second writer there).
6. **Routing reads `ProfileConfig`** (decodes the profile config) as §3.1 says; an undecodable profile config fails the
   request with a server error before any lock (the fork branch would fail on it anyway).
7. **Locales:** the two new fork keys are in `en.ts` only, as the earlier fork web slice (`b4ae5983e`) did.

## Verification

- `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc3 bash docker/go-lab-test.sh ./internal/service/document/...
  ./internal/forksettings/... ./internal/dao/... ./internal/handler/...`: all ok.
- Full unit tier `./...`: 155 packages ok, none failed.
- Integration tier (throwaway MySQL): both race pins PASS; `internal/deepdoc/native` fails offline (testdata fetch,
  known, unrelated).
- Web: `oxfmt --check` clean on the 7 touched files; `oxlint`: one warning, pre-existing (`saving-button.test.tsx:8`,
  unused `loading` in the existing button mock); `tsc --noEmit`: no error in a touched file; jest
  `src/pages/dataset/setting src/hooks`: 180 tests pass, `setting/index.test.tsx` fails to load (pre-existing: it mocks
  `@/components/parser-select`, which does not exist at `6e2c50117`).

## Open risks

- Lock duration on large fork datasets (all document and task rows held for the whole apply) is unmeasured.
- Pre-existing, recorded in the design: lab uploads into fork datasets choose `parser_id` through
  `resolveDocumentParser`, so mislabelled parsed files appear in `reparse_required_documents`; admission runs only
  naive/general PDF and EPUB, so the apply can set an id the lab cannot run yet.
- The handler message and the web toast are English only (other locales fall back).

## Diff review r1 fix (`review_d15_apply_parser_config_diff_r1.md`, codex gpt-6-astra, SHIP WITH FIXES)
- #1 (Medium, verified: the fork transaction locked the knowledgebase row without re-checking the grant the
  routing checked unlocked; rc3's path re-checks under its lock): `applyForkDatasetParserConfig` takes `userID`
  and runs `CheckResource(... OperationUpdate)` on the transaction after the fork-row preflight, before the first
  write, normalised as rc3 (`NormalizeHidden`). Pin `TestForkApplyRechecksTheGrantBeforeWriting` (the member's
  `user_tenant` row deleted inside the transaction through `afterForkApplyPreflight`).
  Mutant: the re-check's error ignored -> `revoked apply = &{... UpdatedDocuments:1 ...}, 0, <nil>` (killed).
  `bash docker/go-lab-test.sh ./internal/service/document/...`: ok.
- Round 2 (gpt-6.1-sol, SHIP WITH FIXES; cap reached) R2-1 (Low, test only, verified: the pin revoked the tenant
  owner, which fails as `ErrInvalidPermission`/server error, and asserted only "not success"): the pin now uses a
  non-owner team member (`member-1`, role normal) with a control case (no revocation: apply succeeds, parser
  `book`) and asserts `CodeNotFound` / "Resource not found" after the revocation. Mutant (re-check error ignored)
  -> `revoke=true: revoked apply = &{... UpdatedDocuments:1 ...}, 0, <nil>` (killed). Full unit tier `./...`: 155
  packages ok, 0 FAIL.
