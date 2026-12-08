# U2 override table: where a `res_G*.md` row does not apply as written (2026-12-08)

**Precedence:** PLAN §1 and §8 win over §3, and §3 wins over the `res_G*.md` rows.
- The res tables were written under `resolve_common.md`'s *provisional* decisions. Since then, §1 reversed D2 and G1-a,
  and it settled D1, D3, D6 and D7.
- `override_candidates.tsv` is the mechanical source: `extract_overrides.py` keeps every res row that names a D/G1
  ruling or a must-keep, or that says `inferred`; it found 110 rows, 80 of them with a ruling.
- The lead read the 80 ruling rows against §1/§3/§8. The rows below change; the other ruling rows apply as written.
- The 30 rows marked only `inferred` apply as written, but the implementer confirms each one at the code before
  resolving it.

Hunk numbers are in marker order, the same as `hunks.tsv`; the re-merge reproduced it byte for byte.

## Not U2 work
U2 resolves the conflict markers and the 12 non-content paths (`merge_conflict_lines.txt`). The §4 C-rows are U3
unless a row below says otherwise. A clean-merged defect seen while resolving goes into the checklist note column; U2
does not fix it.

## G1
| File | Hunk | res says | Ruling instead | Source |
|---|---|---|---|---|
| `internal/entity/types.go` | 1 (comment) | "needs decision D2"; provisional: Scoring keeps `1<<8` | The comment states 128 = vision_retrieval, 256 = vision_rerank, 512 = decision, 1024 = scoring. `HumanReadable` of Image2Text is `vlm`. The constant `ModelTypeScoring = 1<<10` is C35 in U3, but if a marker sits on the constants, resolve it to `1<<10` and leave the vision bits unchanged. | §1 D2; §8 U1 `vlm` |
| `internal/dao/database.go` | 3-6 | G1-a option (a): every lab step goes into `MigrateLegacy` (baseline-only) | **G1-a (b).** Only `migrateModelTypeLayout` stays in `MigrateLegacy`, first, ahead of `RunMigrations`/AutoMigrate (L38 unit 8). Every other lab migrate step (fork settings generation, vision generation, fork settings backfill, enrichment verdicts) goes into **one idempotent lab hook** (`fork steps`) in `internal/migration`. `migration.Migrate` runs the hook on every `--migrate`, under the lock and after the numbered steps. `NeedsMigration` also answers "needed" when a lab step's readiness check fails. The readiness checks are each step's own test: `requireVisionGeneration` uses `migrator.HasColumn`, `checkEnrichmentVerdicts` reads `task` rows, and fork settings use their marker. The enrichment verdict conversion lives in `internal/migration`, not `dao`, because of the import cycle that res hunk 3 names. **G1-b** as res recommends: one lock in `internal/migration/lock.go` under the tag's name, with the lab's semantics (blocking wait with `migrateLockTimeout`, the `IS_USED_LOCK` watcher, release handling), and the tag's pool raise. In addition (astra A8), `run` becomes `func(ctx, *gorm.DB) error`, and the watched ctx reaches the baseline, the numbered steps, the lab hook and `recordVersion`. Delete `withMigrateLock`, `migrateLockName` and `migrateSchema`. Hunk 6: take-tag; **if** the five fork tables are then created by nothing on a fresh DB (check whether they are in the baseline's AutoMigrate model list), stop the file and report. It is not ruled whether the hook AutoMigrates them. | §1 G1-a, G1-b; astra A8 |
| `cmd/ragflow_server.go` | 7 | step (2): lab steps run "inside `Migrate`" via `MigrateLegacy`; step (3): standalone and chatter join the check lists | Step (2) means the G1-a lab hook above. Step (3), **G1-c (a)**: `ServerTypeStandalone` is **refused** while fork mode is on (C2/C5 in U3 own the pin). `ServerTypeChatter` is allowed and joins the `checkForkMode`/`checkEnrichmentVerdicts` type lists. Do **not** fix `--port` here: G1-d is U11, and the tag's form stays. | §1 G1-a, G1-c, G1-d |
| `internal/server/config_getallconfigs_test.go` (res names it `config_getallconfigs_test.go`) | 1 (imports) | lab deletion: no `viper`, no `reflect` | **Corrected after layer 1: apply res as written** (`fmt, os, path/filepath, strings, testing`). This override's first text, "keep upstream's `TestPrintAllMasksCredentials`", had a wrong premise. The lab's deletion of that test and of `TestMaskConfigCredentialsIgnoresCase` clean-merged. Both tests assert the tag's `maskConfigCredentials` behaviour (`******`, empty values masked), which the merged `PrintAll` does not have. The masking D6 keeps is the lab's `redactSettings` (`<redacted>`, keys matched case-insensitively via `strings.ToLower` at wt `config.go:352`), which is pinned by `config_redact_test.go:39` and by `TestMCPConfigurationDoesNotLogKey` (`PrintAll` at `:107,:125`). | §1 D6 intent; layer-1 report |
| Heartbeat (no hunk; clean-merge) | — | res "Heartbeat to ee" | Kept as lab code (C46, U3). `bootstrap/stub.go` and `TestStartHeartbeatDoesNotReportInCommunityEdition` stay byte-identical. | §1 D7; §3 G1 |

## G2a
No row changes. DX, DY and DR match the res default: the lab boundary is kept, and the stop phase moves inside
`deleteDataset`. DY gives a fork-profile dataset no stop phase. `crud_delete_test.go`'s P1-P3 are U3 pins.

## G2b
| File | Hunk | res says | Ruling instead | Source |
|---|---|---|---|---|
| the 6 file-commit modify/delete paths (`entity/file_commit.go`, `handler/file_commit{,_test}.go`, `service/file/file_commit{,_authorization_test,_delete_test}.go`) | UD | Option A "behind the tag's seams": the lab body behind `registerWikiPageVersionRoutesEE`, `recordWikiPageEditVersionEE`, `newWikiPageVersionRecorder`, `fileCommitDataModelsEE`, `deleteFileCommitsEE` | **Keep the HEAD versions** (`git add`), **as lab code**. Upstream's `stub.go` files stay byte-identical, and no body goes behind an `!ee` seam. Each call site of an ee seam calls the lab function instead: one line per site, recorded for U14's L-section. HEAD's `recordWikiPageCommits` keeps its own call site and is not mapped onto `pageVersionRecorder`. Restoring the other deleted files (`dao/file_commit.go`, `file_commit_page_test.go`, web) is C46 in U3. | §1 D1 and its capability rule; §3 G2b |
| `internal/service/document/sync_document.go` | 1 | name re-align left unlocked | **DS:** the re-align goes inside `ensureSyncDocumentPostWrite`, which already holds `lockDocumentParse(docID)`. Do not take a second lock: the mutex is not reentrant. | §1 DS |
| `internal/service/document/document_crud.go` | 3 (`deleteDocRecordWithCounters`) | the tag body | **DA:** move the mapping delete to just after the mapping read. The order becomes file2document → document → knowledgebase → fork config. | §1 DA |
| `handler/file.go` 1-4, `handler/document.go` 1 | D6 rows | `RespondError(c, fileWriteErrorCode(err), err.Error())` | **D6 adopt:** the **text** in the body is the tag's (its redaction), and the lab's **code** mapping (`fileWriteErrorCode`) stays. If the tag's text at a site is itself `err.Error()`, take it as the tag has it; U10 owns the per-site audit. | §1 D6 |
| `addFileFromKB` (both implementations) | in hunks or clean | — | DK/C12 are U3. If a marker sits on the mapped branch, resolve it as tx { `LockParentFolder` → update }. | §1 DK |

## G3
| File | Hunk | res says | Ruling instead | Source |
|---|---|---|---|---|
| `internal/service/user_delete.go` | 1, 3, 7, 8 | per-dataset Qdrant `DropChunkStore` moves post-commit inside `CleanupUserExternal` (hunk 8: "keep the qdrant per-dataset drop here (post-commit)") | **DX-u.** The fork pre-stage, before the transaction, also runs **every per-dataset `DropChunkStore` while the profile rows exist**: fork-profile datasets in the bounded engine, and upstream stores as their first drop. `deleteExternalData` **skips** the per-dataset Qdrant `DropChunkStore` calls (wt `:615` via `dropUserChunkStore` `:803-808`, and `:652-656`; re-locate them, because the numbers are from the trial). Qdrant's two drops are therefore the pre-stage drop and `dropDatasetStoresAfterDelete` (`drops == 2` pins). The row transaction is wrapped in `RetryLockConflicts`. After the commit, `CleanupUserExternal` runs the tag's remaining external cleanup, the upstream-store re-drop, the vision drops, the kept-file log and the file-object release. | §1 DX-u; Neon r2 N5 |
| `internal/service/user_delete.go` | 10 (@1176) | drop the CE evaluation removal; `deleteFileCommitsEE` stays | **Keep the HEAD side's order:** documents first, then `lockDeletedTasks` (U1 binding). **D1:** restore the `commitIDs` selection from HEAD `internal/admin/user_delete.go`, and keep `lockReleasedObjects(ctx, tx, commitIDs, …)` and its `commit_id` branch in the lab's order (L51). The call site calls the **lab's commit deletion**, not `deleteFileCommitsEE`. Dropping the CE evaluation-row removal stands (take-tag). | §8 U1 G2a Q3; §1 D1 |
| `internal/service/chat_channel.go` | 3 | re-seat in `PrepareChatChannelCompletion` before `GetOrCreateForChannel` | As res, plus G1-c: a body with `channel_context` sets `forkBody = nil` in the completion handler (C23 in U3 if it is not in a hunk). | §1 G1-c |
| `internal/service/chunk/chunk.go` | any DC hunk | — | **DC:** fork datasets are refused in `PrecheckAddChunk`/`PrecheckUpdateChunk`, and again in `AddChunk`/`UpdateChunk`, before the image store and the embedding call. Datasets without a fork profile keep the immediate delete of the old key (from `currentImageID`), only when `oldKey != newKey`. | §1 DC |
| `internal/service/chat*.go` | final-store hunks | — | **DM:** the lab rule decides `content`. The tag's `content_display` is written only where it differs. | §1 DM |

## G4 (§3, verbatim intent)
- The enrichment override becomes a **dropdown item**.
- D3b keeps the Excel-to-HTML field (`excel-to-html-form-field.tsx`) and the `html4excel`/`taskPageSize*` keys in
  **all** locales (ratchet `locale-keys.test.ts`).
- `graphrag`/`raptor` go into a **lab type for `fork_parser_config`**. The shared `Parserconfig` is upstream's. This
  supersedes `res_G4.md` note 2.
- The viewer keeps the case-insensitive check, as HEAD pins `['html','htm','HTM']`
  (`document-viewer/index.test.tsx:42`).
- `package-lock.json`:
  - first audit `package.json` for deps orphaned by the merge (memory `feedback_post_rebase_deps`);
  - then take the tag's lock and run `npm install --package-lock-only`.
- DV: the lab's `'vision'`/`'image2text'` web literals become `'vlm'` where a hunk carries them. The rest is C28 in U3.

## Handover items that touch hunks
- `markWikiDirty`'s argument count (wt `chunk.go:1720,1734`) and the stale comment in `infinity/metadata.go` are U3.
  Note them if a hunk is adjacent.
- The RV-4 / L34 `validDocumentChunkMethods` deletion is U3. If a marker in `document_dataset_update.go` carries it,
  resolve it toward the tag's `registry.IsValid`.
