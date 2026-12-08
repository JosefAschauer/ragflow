# U3 layer 5, unit R3-7: lost callers of kept capabilities + pattern-only line-read (read-only implementer, saved by the lead)

Brief: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l5/r3_7/brief.md`. Scratch (`decls.py`, `sre.txt`, `rev_d1.tsv`):
`u3-work/l5/r3_7/scratch/`. Read-only: no edits, builds, tests or container calls. Measured on HEAD `72032afa8` against
the snapshot `96aef0d42` (tree `fdab4acb0`).

## Outcome
- The control passed: all three known rows were found.
- Part 1 found one new LOST row, and it is a comment with no behaviour.
- Part 2 read all 128 pattern-only lines and found none unexplained.

## 1. Symbol set S (133 members)
- **D1 files**:
  - 207 declaration rows, 104 of them non-field: `dao/file_commit.go` 17, `entity/file_commit.go` 11 plus fields,
    `service/file/file_commit.go` 57 plus fields, `handler/file_commit.go` 19.
  - All four files are byte-identical between HEAD and the tree.
  - `service/file/file_commit_page.go` is absent on both sides: the lab keeps the page functions in `file_commit.go`.
    `file_commit_page_test.go` exists on both sides.
- **D1 in other files (16 members)**:
  - the `DatasetArtifactHandler.fileCommitSvc` field and the `NewDatasetArtifactHandler` signature;
  - in `knowledge_compile`: `engineWriter.commitService`, `pageCommitter`, `wikiPageCommitTarget` (plus its 4
    fields), `loadWikiPageContent`, `recordWikiPageCommits`, `wikiPageCommitTargetFor{Product,Row}`,
    `pageEngineString`;
  - the `Router.fileCommitHandler` field and the `NewRouter` signature.
- **D3b**: `deprecatedHTML4Excel`.
- **D7**: `bootstrap.StartHeartbeat` (HEAD `runtime.go:80`).
- **Literals** (5): `html4excel`, `task_page_size`, `deprecatedHTML4Excel`, `RecordPageEdit`, `fileCommitSvc`.
- **Excluded**:
  - other layers' rows (cmd flags and pprof belong to layer 6; L34 `validDocumentChunkMethods`);
  - D3's WPS hunks;
  - `materializeDetachedMerges`, which is not D3b (see "Outside S").
- **Spine size**:
  - The brief said 22,968 removed lines; `--shortstat` counts 23,786.
  - The gap is a counting artifact. The lead's count was `grep -c '^-[^-]'`, which leaves out removed lines that start
    with `-` and removed empty lines.

## Control (3 of 3 found)
- **D1-H**:
  - `handler/dataset_artifact.go`: field `:40`, constructor `:44-45`, `UpdateArtifact` `:144-158` (the read) and
    `:170-188` (`RecordPageEdit`);
  - HEAD `server/api/server.go:349`.
- **D1-KC**:
  - `knowledge_compile/writer.go:130,154-155,216,219,308,313-462`;
  - the constructor sites `consumer.go:115` and `service.go:89`.
- **D3b comment**: `dao/ingestion_parser_config_migration.go:213-214`.

## 2. Part 1: lost production callers
**LOST (1)**
| HEAD file:line | What | PLAN row | Covered? |
|---|---|---|---|
| `parser/parser/office_table_render.go:97-100` | Doc comment "Segmentation is semantic only … the legacy html4excel path pre-cut a fixed 12 rows". The tag rewords it at tree `:96-97`. | D3b | No. It is a comment only, with no behaviour. |

**RULED (93 lines)**
- **Q-D1H** (13 lines): `dataset_artifact.go:29,32,40,44,45,144-188` and `server.go:349`.
- **D1-KC** (28 lines): all 26 `writer.go` lines, plus `consumer.go:115` and `service.go:89`.
- **Q-C46 router** (34 lines):
  - `router.go:55,109,145,479-519`: the four groups, `CommitFolderResolver` `:510` included;
  - `server.go:329,399`.
- **Q-D3b-2 / Q-D3b** (12 lines):
  - restored by those rulings: `office_table_render.go:585-594`, the csv/xls/xlsx call sites and the migration comment
    `:213-214`;
  - left dropped by those rulings: the defaults `common/parser_config.go:69`, `component/parser.go:313` and
    `test/api/config.go:108`.
- **G1 heartbeat and the C46 starter** (10 lines): the body of `bootstrap/runtime.go:77-105`.

**MOVED (5 lines)**
- `dao/database.go:295-296`, the FileCommit models, are now at tree `database.go:635`.
- The syncer `StartHeartbeat` call is now at `internal/syncer/server.go:133` (the stub).
- The other heartbeat call sites remain:
  - api `:542` → `:379`;
  - ingestor `:178` → `ingestion/ingestor/server.go:209`;
  - chatter `:54`.
  - PLAN §3's `:387/:210/:130` are line drift.
- User delete keeps `commitIDs`, `lockReleasedObjects` `:1140` and the FileCommit rows. `file_delete.go:318-340` is
  unchanged.

**Neutral or false positives (14 lines)**
- `bootstrap/args.go:31-32` are `AdminHost`/`AdminPort` comments. These fields were written at HEAD but never read.
- Task-heartbeat lines in `nats.go` and `ingestion_service.go`.
- `canvasDAO.ListByIDs`.
- "commit" used as a verb or a hash in `agent.go`, `agent_routes.go` and `chunk.go`.

**Reverse check**
These members exist in the tree but have zero production callers there, while they had callers at HEAD. Full list:
`scratch/rev_d1.tsv`.
- `file.NewFileCommitService` (4 → 0), the `FileCommitService` type (2 → 0), `PageEditCommitInput` (3 → 0) and
  `RecordPageEdit` (2 → 0) are covered by C46, D1-H and D1-KC.
  - CodeGraph misses the interface call at `writer.go:416`; the spine found it.
- `FileCommitHandler`, `NewFileCommitHandler`, `CommitFolderResolver` and the 9 route method values are covered by
  Q-C46.
- Every other exported `FileCommitService` method is dead only through `handler/file_commit.go`, until C46.
- The heartbeat body's callees are covered by G1/C46: `local.SetAdminStatus` and `service.NewAdminClient` (1 → 0),
  and `SendHeartbeat` and `InitHTTPClient`.
  - **Risk for C46:** HEAD's body writes `service.AdminServiceClient`, and that variable no longer exists in the tree.
  - `local.IsAdminAvailable` is a CE stub that returns `true` on both sides.
- `deprecatedHTML4Excel`, `recordWikiPageCommits` and `loadWikiPageContent` are absent from the tree; they are already
  ruled.

**Not listed**
- U7, U8 and U9 rows: about 611 spine lines match `dingtalk|timeline|preview`, 517 of them in the deleted
  `dingtalk_ai_table.go`.
- No web hits, because the spine covers Go only.

## 3. Part 2: line-read of the pattern-only rows (128 lines; UNEXPLAINED: none)
**Production**
- `engine/serenedb/metadata.go`: `res_G3.md:124-125`.
- `utility/metadata.go`: `res_G3.md:123`.
- `service/chat_fork.go`: `report_layer3.md:111`.
- `service/document/`:
  - `document_apply_parser_config.go`: the comment was re-wrapped.
  - `document_crud.go`: C39 and `res_G2b.md:207-214,484`. The `LocationNamedInKB` guard is kept at `:800-809`.
  - `document_dataset_update.go`: L34, and `res_G2b.md:239,485`.
  - `document_metadata.go`: `res_G2b.md:175`, and QD (`_r4`, `_r5:18,23`).
  - `document_upload.go`: C12-a and C14.
  - `file2document.go`: D8 `newLinkedDocument`.
  - `sync_document.go`: DS, C12, C39 and C14.

**Tests**
- `service/document/*` arity edits: C12, C39, and the tag's `parserConfigDefaults`.
- `cleanup_file_key_test`: C39 and `report_layer4b_r3.md:51`.
- `dataset_delete_late_insert_mysql_integration_test`: `_r6:43-45`.
- `document_dataset_update_r7_test` and `document_dataset_update_test`: L34 and QL34.
- `document_reparse_test`: `_r5:12`.
- `document_test`: `_r5:14` and Q7.
- `existence_probe_test`: `_r5:18,23`.
- `file2document_copy_test`: L-LOG.
- `fork_batch_metadata_lease_test` and `metadata_lock_test`: `_r5:10-11`.
- `fork_document_update_test`: `_r5:19`.
- `forkmode_off_test` (document): `_r5:15`.
- `service/dataset/{list_test, fork_vision_converge_test, crud_delete_lockorder_test}`: L-LIST, L-LOG and
  `report_layer4a.md:30`.
- `dao/{connector_lockorder_test, connector_rebuild_files_test, forkmode_off_test}` and
  `service/connector_syncer_test`: upstream `5d008556d` changed `Connector.Config` to `ConnectorConfig`. The fixture
  type changed and the values did not.
- `huggingface_runtime_test`: `report_layer1.md:7-11`.
- `model_service_test`: `report_layer3.md:33-35`.
- `bot_completion_history_test`: the cells moved onto the tag's `entity.ChatSession` and
  `GetBySessionIDAndChatID` (`:1121,1179,1221`), and the assertions are kept.
- `agent/tool/retrieval_nlp_test`: `res_G3.md:95,233`.
- `handler/document_apply_parser_config_test`: the tag's signature.
- `chunk/chunk_test`: C26.

## Outside S (implementer, not analysed)
- `office_table_render.go` lost `materializeDetachedMerges` (HEAD `:115`, `:304-377`).
- `ingestion_parser_config_migration.go` lost the retired keys `analyze_hyperlink` and `hyperlink_urls` (HEAD
  `:219-221`).
- `TestBatchUpdateDocumentStatusRetainsPartialFailure` was deleted.
- `FileCommitDAO.Create`, `UpdateTreeState` and `FileCommitItemDAO.Create` were already dead at HEAD.

## Lead check (2026-12-08)
Each claim below was checked with `/usr/bin/git` on `72032afa8`, `96aef0d42`, `v1.1.0` and `db1cd5929`.
- **`service.AdminServiceClient`**: confirmed. HEAD declares it at `service/admin_client.go:33` and uses it at
  `bootstrap/runtime.go:86,92,98`. The tree has 0 hits in `internal/`.
- **`materializeDetachedMerges`**:
  - It is present at the base and at HEAD, and absent at the tag and in the tree.
  - `git log -S` finds no lab commit in `db1cd5929..72032afa8`. Upstream removed it in `46a8dfe41` ("fix(parser):
    preserve Excel worksheet row order", #22730).
  - It is base code that the lab never changed, and an upstream fix replaced it.
- **`analyze_hyperlink` / `hyperlink_urls`**:
  - The base and HEAD each have 2 hits; the tree has 0.
  - Base lines that the lab never changed; upstream `64bc9f3f4` (retired parser options) removed them.
- **`TestBatchUpdateDocumentStatusRetainsPartialFailure`**:
  - The base and HEAD have it; the tag and the tree do not.
  - Upstream removed it in `60d466f44` (cross-user resource access, #22471).
- **"The lab never changed `office_table_render.go`"**: `git diff --stat db1cd5929 72032afa8 --
  internal/parser/parser/office_table_render.go` is empty, which agrees with `report_layer5_r2.md` B.2.
- **Part 2's count**: the lead summed the `missing` column of `r2/sweep_mergehead.tsv` over the pattern-only set in
  code. Total 128, and each per-file count equals the report's.
- **The two rows the implementer marked "no ruling found"** (lead read of `sweep_mergehead.tsv.full.tsv` rows
  273, 274, 327, 957 and 646-648):
  - **The connector fixtures** (`dao/connector_lockorder_test`, `connector_rebuild_files_test`, `forkmode_off_test`,
    `service/connector_syncer_test`): only `Config: entity.JSONMap{}` was dropped, now the tag's `ConnectorConfig`
    type. No PLAN row names `5d008556d`. A fixture type change is not a lab loss.
  - **`bot_completion_history_test`**: the dropped lines are the `entity.API4Conversation` fixtures and
    `API4ConversationDAO.GetBySessionID`. The cells now run on the tag's `entity.ChatSession` /
    `GetBySessionIDAndChatID`, with their assertions kept.
    - No PLAN or layer row names this session-store move; the lead's `git log -S` in `dao` did not find the upstream
      commit either.
    - It counts as explained (the test follows the tag's store), but **the citation is open**: the U3 diff review
      names the upstream commit.

## Impact checked (implementer)
- **CodeGraph `callers -j -f <file>`** on the main index (`/home/jo/rf/ragflow_go`, which equals HEAD for production
  Go) and on the worktree index (`/home/jo/rf/ragflow_go-wp17`, the tree):
  - all 104 non-field D1 declarations;
  - plus `StartHeartbeat`, `SetAdminStatus`, `NewAdminClient`, `SendHeartbeat`, `deprecatedHTML4Excel`,
    `recordWikiPageCommits`, `loadWikiPageContent`, `NewDatasetArtifactHandler` and `NewFileCommitService`.
- **Serena was not in the implementer's toolset.** In its place, a grep for method values on both trees:
  `\b<sym>\b[^(A-Za-z]` over the S functions, plus `fileCommitHandler.<Method>`.
  - HEAD: only the 25 route registrations at `router.go:479-519`, all of them in the spine.
  - Tree: 0.
- Literal and final evidence: `/usr/bin/git show/grep/diff` on `72032afa8`, `96aef0d42` and `v1.1.0`.

## Lead rulings (2026-12-08)
- **LOST row (`office_table_render.go:97-100` comment): keep the tag's wording.**
  - It is a comment with no behaviour.
  - Restoring it would bring back history wording ("the legacy html4excel path …"). AGENTS.md says no compatibility
    wording in comments.
  - The restored `deprecatedHTML4Excel` and its pins (Q-D3b-2) carry the behaviour.
- **`materializeDetachedMerges`: take upstream.**
  - The lab never changed this base code, and upstream's own parser fix (`46a8dfe41`) replaced it.
  - D3b covers `html4excel` and `task_page_size`, not this helper.
  - U3's full parser unit run and the layer 6 checks cover the replacement's behaviour.
- **`analyze_hyperlink` / `hyperlink_urls` migration entries: OPEN (Q-HL), not ruled.**
  - These base lines are outside D3b's two options.
  - No production Go reads them at HEAD or in the tree. Lead `git grep -- '*.go'`: the only HEAD hits are the
    migration list `:220-221`, and the tree has 0.
  - **The vendored sidecar reads them:** `vision_sidecar/vendor/rag/app/naive.py:1270,1321,1385,1525,1670`.
    - HEAD's migration deleted both keys from stored configs (`ingestionRetiredFlatKeys`, HEAD `:208-223`). The tag's
      migration keeps them.
    - A stored `analyze_hyperlink: true` would therefore reach `naive.py` if a canonical lab mode calls it with the
      stored `parser_config`.
  - **Q-HL, resolved in 3d before its restores:** the call path from a canonical mode (memory
    `feedback_lab_reach_is_call_path`) into `vendor/rag/app/naive.py` `chunk` with a stored config.
    - Unreachable: take upstream.
    - Reachable: restore both keys to `ingestionRetiredFlatKeys` beside the D3b keys, with a pin.
- **`TestBatchUpdateDocumentStatusRetainsPartialFailure`: explained by D8** (adopt the tag's access model whole, which
  includes upstream `60d466f44`).
  - It is a base test, so it is not a sweep row.
  - **Open item for the rest of U3:** check whether the tag pins the partial-failure behaviour elsewhere, and record
    the result. Handover 08g lists it as its own item.
- **Heartbeat starter (C46, layer 6), binding note:**
  - The lab starter cannot copy HEAD's body as it is, because `service.AdminServiceClient` is gone.
  - It builds a local `AdminClient` (`NewAdminClient` + `InitHTTPClient` + `SendHeartbeat`), the way upstream's pre-stub
    body did, and leaves the shared variable out.
  - The pin covers the starter, as PLAN §3 G1 requires.
- **Interface-dispatch blind spot:** CodeGraph missed `writer.go:416`. Round 3's impact checks on interface methods
  (`pageCommitter`, the recorder seams) add a Serena `find_referencing_symbols` call or a literal grep.
- **Result for round 3:**
  - R3-7 adds no restore item to 3a. Q-HL is an open question that 3d answers first. 3a stays as ruled in `report_layer5_r2.md` (F-1, C46 with all four route groups,
    D1-H, D1-KC).
  - The heartbeat note above is binding on C46/layer 6.
  - PLAN §7 U3's dropped-line requirement now holds for the pattern-only rows. Every r2 Go row is explained; one
    citation, the `bot_completion_history_test` store move, is still open.
