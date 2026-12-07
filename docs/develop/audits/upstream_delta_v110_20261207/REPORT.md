# Upstream delta report against `v1.1.0` (`43ee1ef65`), 2026-12-07

WP17 step 1, unit D5. Read-only: no merge, no worktree, no code change. Design: `DESIGN.md` (r3, Neon r1 and r2
applied). The evidence for every ruling below is in DESIGN "D3 lead adjudication"; this report points to it and does
not argue it again. Report review: one Neon round (`review_report_neon_r1.md`, APPROVE WITH CHANGES, 5 of 5 findings
valid and applied; both precedent rulings confirmed). The merge plan is WP17 step 2, with an astra review.

- Upstream: GA tag `v1.1.0` = `43ee1ef65`. Merge base with the lab: `db1cd5929` = `v1.0.0`. The range holds 716
  non-merge commits and no merge commits.
- Lab: the code tree has not changed since D1 (`abb82a04c`). `git diff abb82a04c..HEAD -- ':!docs'` is empty, so the
  trial-merge conflict list and the per-commit merges still hold.
- The counts taken from the audit TSV and JSONL files (rows, `yes` rows, conflicts, flips, causes, write sets, U6
  groups, lab blocks) were regenerated in this session. Figures quoted from DESIGN rulings (for example the 10
  file-commit commits, the 27 fork datasets and 116 documents, the about 70 inline vector sites, `datasetOwner`
  18 → 17) are carried from DESIGN, where each has its evidence. Gate steps 1-7 and
  `d3_treediff_check.py` all exit 0 (gate order in `handover_20261207zzzz_lab_next.md`).

## Outcome

- **All five go-live packages are WAIT/ADOPT** by the fixed `merge.py` rule (`verdicts.md`). No row is unread, and
  no `replaces` value is unsettled: 738 (unit, sha) rows, 172 lead overrides, 0 errors. (37 package-free rows carry
  `lab_conflict: unknown`; see the limits.)

  | Package | Verdict | Rows | `replaces` yes | Semantic | Textual |
  |---|---|---|---|---|---|
  | P-DEPLOY | WAIT/ADOPT | 223 | 6 | 25 | 125 |
  | P-PARSERS | WAIT/ADOPT | 221 | 8 | 33 | 58 |
  | P-RFCHAT | WAIT/ADOPT | 195 | 16 | 11 | 137 |
  | P-SYNC | WAIT/ADOPT | 41 | 2 | 4 | 21 |
  | P-XLANG | WAIT/ADOPT | 90 | 2 | 7 | 54 |

  The `yes` column counts package memberships and sums to 34. There are **26 `yes` rows on 21 commits**: a row that
  is read by two packages counts in both.
- **Trial merge** (`git merge-tree`, nothing written): **117 conflict files** (12-01: 106). 104 were in conflict at
  12-01 too; 13 are new. The two files DESIGN first called "gone" were renamed upstream and still conflict at their
  new paths (DESIGN "Hard facts", correction).
- **What the 26 rows mean.** Upstream rewrites, deletes or moves to the enterprise edition (ee) code that the lab has
  built behaviour on. The merge must re-implement that lab behaviour inside the new upstream structure, or make an
  explicit keep/drop decision. The themes below carry the substance; the rule is coarse (one row flips a package).
- **Changed against 12-01:**
  - **The P-PARSERS fork lane is no longer upstream-quiet.** Its write set now holds the T1/T2 file
    `ingestion/service/doc_state.go`, which conflicts, and the `yes` rows `efa2e4c31` and `4572889e8` touch it.
  - **Seven capabilities leave the community build (CE)**, and the lab reaches each of them on a go-live path.
  - **One must-keep is new**: the permission check on document-graph delete (`0976cf30e`).
  - **A set of access-model changes** (`60d466f44` and its family) arrives with the tag. The lab web still uses the
    v1.0.0 request shapes in two places.

## Operator decisions for the merge plan

Each is named here so that step 2 does not decide it implicitly. None is decided by this report.

1. **File commits (wiki page history), `753c8f94e`: keep the lab feature or drop it.** The tag deletes the file-commit
   service, DAO, entity, handler and routes from CE. Carried from 12-01 (theme 2 there), and confirmed by R-del at the
   tag. RC-157 (a D candidate) depends on this decision.
2. **Model-type bit for Scoring, `5e5589ddb`.** Upstream's `ModelTypeScoring = 1<<8` collides with the lab's
   `ModelTypeVisionRerank = 1<<8` in the shared `model_type` column. The merge needs a bit allocation. A data migration
   is needed only if the numbering is unified. Carried from 12-01; the row is `yes` by R1 at the tag.
3. **WPS formats, `64bc9f3f4`: keep them or accept the loss.** The tag removes the v1.0.0 WPS routing outright
   (`.wps/.wpt/.et/.ett/.dps/.dpt`), with nothing in ee. The merge drops it without a conflict in `utility/file.go`,
   `parser_dispatch.go` and `document_parser_selection.go`, because none of them is lab-modified. The only overlap
   file is `document_dataset_update.go`. The lab template still lists dps and dpt. Unverified: whether the office
   parsers ever read WPS content (`5b20c9cb6` added only the mapping and its tests).
4. **`6a449a876`, class `guard-weakened`: keep the permission row locks or accept their loss.** The
   checker's three call sites inside `UpdateDataset` (HEAD `service/dataset/update.go:201,221,654`) move from `NewLockingDatabaseChecker` (`FOR UPDATE` on the resource and membership rows) to
   `NewDatabaseChecker`. The checks still run inside the transaction, and the dataset row stays locked. Only
   serialisation against concurrent membership and canvas changes goes. The lab's `fork_routes.go:582` (HEAD,
   `lockAccessibleDatasetForUpdate`) depends only on the dataset-row lock, which stays. The ruling that this is
   `guard-weakened` and not `yes` was made by precedent and confirmed in the Neon report round
   (`review_report_neon_r1.md`). It is also a question for the step 2 astra pass.
5. **Document-graph delete, `0976cf30e`: report the CE gap upstream or not.** The lab keeps the check either way
   (must-keep 1); whether to report it upstream is the operator's call.
6. **Error-text redaction, `085dc5e88`: keep the lab's redaction or adopt upstream's wrapped errors.** At the tag,
   REST error bodies carry wrapped internal causes (examples: "get connector: %w", "Database operation failed: %w"),
   which reverses v1.0.0's no-leak sentinels. v1.0.0 tests that the lab carries pin the redaction (`handler/error_response_test.go`,
   `handler/chunk_test.go` `TestChunkHandlerAddChunkHidesServerErrorDetails`, `handler/document_test.go`,
   `handler/searchbot_detail_test.go`). The rows are `no`: by the lab-written-site test the pins are v1.0.0
   upstream tests (`22a058f56`), not lab sites, and under R-del the commit is class `in-place-edit` (no check or path
   leaves CE). The behaviour change is the decision.
7. **The other capabilities that leave CE** (section below): for each, keep a lab copy or accept the ee stub.
8. **The tag's access model** (section below): adopt it as a whole, with the lab web moved to upstream's request
   shapes, or keep v1.0.0 semantics in named places. The precedent ruling that these are D5 items and not R-del `yes`
   was confirmed in the Neon report round.

## Must-keeps for step 2

1. **Document-graph delete keeps a CE permission check** (`0976cf30e` U5, `yes` by R-del). The tag replaces the v1.0.0
   dataset check (`datasetOwner` → `CheckResource`) with the hook `checkDocumentGraphWrite`, whose CE stub returns
   nil. At the tag, `DELETE /datasets/:dataset_id/documents/:document_id/structure/graph` checks authentication only.
   HEAD routes it at `router.go:449` and checks the dataset at `handler/dataset_artifact.go:503`. The must-keep is
   complete: of the commit's deleted lines, only this handler loses its check (`h.datasetOwner(c` 18 → 17), and the
   other new hooks are filters that allow everything in CE (DESIGN "The 37 in-place keys", `0976cf30e` paragraph).
2. **RC-325: the folder lock in `addFileFromKB`.** The lab runs File plus mapping in one transaction under
   `dao.LockParentFolder` (HEAD `service/document/document_upload.go:337` ff.). The tag has no transaction and no lock
   there (`a4b05638c`, `4572889e8`). Taking the tag's version drops the lab fix (`05796ce38`, `06b91d39e`).
3. **The lab guards on the `yes` rows' paths** (theme list below): the metadata lock and lease (rebase invariant L6),
   the run lease (L24), the parent-folder lock in `CreateFolder` (L48), the fork purge and vision drop in dataset
   delete, the fork guards and refusals in `AsyncChat`/`AsyncChatSolo`, and the lab's server flags and
   `withMigrateLock`.
4. **Router trap.** A later `forkQdrantRouter` that implements `ChunkGrouper` or `RowWalker` must route them the way
   `Search` does. Today the router has none of the five optional methods the tag finds by type assertion, so every
   caller falls back to a router-decided call that refuses fork datasets (DESIGN "Route-around result 3", premise).
5. **The dataset-row lock in `UpdateDataset`** stays at the tag and must stay after the merge; `fork_routes.go:582`
   depends on it (decision 4).

## Merge themes (the 26 `yes` rows)

Each row is assigned to exactly one theme (26/26). The basis is the rule that made it `yes` (DESIGN "D3 lead
adjudication": R1 removed or re-allocated, R2 twin, R3 restructure, route-around, R-del).

| Theme | Rows (unit, sha, basis) | Packages |
|---|---|---|
| 1. Server start, build and CLI | U4 `92e93c40d` R3; U4 `18b1637b0` R3; U4 `d6fd68a88` R3; U4 `7c032b97e` R-del | P-DEPLOY |
| 2. File commits to ee | U3, U4, U5 `753c8f94e` R-del | P-RFCHAT, P-DEPLOY |
| 3. User deletion | U3 `deb00e3c6` R2 | P-RFCHAT |
| 4. Chat pipeline | U3 `530fbd88c` R3; U3 `5e69d088d` R2 | P-RFCHAT, P-XLANG |
| 5. Document metadata, dataset and file transactions | U5 `efa2e4c31` R3; U5 `4572889e8` R3; U5 `f4d99ab4f` R3; U5 `a4b05638c` R3; U5 `0976cf30e` R-del | P-RFCHAT, P-PARSERS |
| 6. Task run lease | U5 `17046f665` route-around; U5 `6810f0447` route-around | P-PARSERS, P-RFCHAT |
| 7. Model-type bits | U4 `5e5589ddb` R1 | P-DEPLOY, P-RFCHAT |
| 8. Connectors | U2 `c451c648a` R-del; U2 `8d301ed26` R-del | P-SYNC, P-RFCHAT |
| 9. Ingestion and compile capabilities to ee or removed | U1, U5 `64bc9f3f4` R-del; U1, U5 `fc356f03d` R-del; U4, U5 `18a0b0b4f` R-del | P-PARSERS, P-RFCHAT |

1. **Server start, build and CLI.**
   - `92e93c40d` rewrites `cmd/ragflow_server.go` (`parseArgsFrom`, `main`), where the lab carries its own flags
     and checks (`--fork-abstain`, `--repair-linked-files` and others). `d6fd68a88` then replaces the
     `flag.FlagSet` in `parseArgsFrom` with kingpin.
   - `18b1637b0` restructures `InitDB`: it loses its migrate argument, a new `internal/migration` runner takes the
     schema work, and the server modes refuse to start without `--migrate`. The lab's `InitDB` carries
     `withMigrateLock`, the fork tables and the `migrateEnrichmentVerdicts` step.
   - `7c032b97e` moves the v1.0.0 heartbeat sender `StartHeartbeat` to ee; the CE stub returns nil (see
     "Capabilities that leave CE").
   - **Re-seat cost of the startup family** (`d3_labconflict.tsv`, per-commit merges against lab HEAD). The four
     `yes` rows: `92e93c40d` 30 conflicts / 18 lab blocks, `18b1637b0` 13 / 9, `7c032b97e` 9 / 6, `d6fd68a88`
     9 / 4. The three re-seat rows: `f28d155eb` 13 / 12 over five files, `4df4e9bbf` 2 / 2, `13c5024ed` 3 / 0. These
     are per-commit approximations: each commit's pre-image contains the earlier ones, so the counts overlap and do
     not add up to the merge's conflicts.
   - 12-01's `e5a51b680` (native-lib provisioning in `build.sh`) is `no` at the tag: the lab's only `build.sh` hunk
     is `run()`.
2. **File commits to ee** (`753c8f94e`). Each of the three rows owns part of the removed capability (route,
   deregistration, service/DAO/handler). The lab carries 10 commits on the deleted files. `b305b6561` and
   `bd1ea9daf` are `no` at the tag because `753c8f94e` deletes the files they edit (superseded at the tag). Decision 1.
3. **User deletion** (`deb00e3c6`, R2). The tag defers external cleanup until after the DB commit; the lab deletes
   external data under a fork guard before the row transaction. An ordering conflict to resolve, not a duplicate.
   `ef2e601d7` moves `admin/user_delete.go` to `service/user_delete.go`; the lab's fixes follow the rename (three
   re-seat conflicts). `8e3e549a3` is `no` (no v1.0.0 CE evaluation capability); its effect is a CE loss below.
4. **Chat pipeline.** `530fbd88c` restructures `AsyncChat` and `AsyncChatSolo`, where the lab carries the fork guard,
   refusals and the RC-350/352/353/356 finals. `5e69d088d` is a twin: both store a think-bearing final in
   `ChatCompletions`, in different formats. 12-01's `50c63934d` (modes 6 and 7) is `no`: those engines are not v1.0.0
   code.
5. **Document metadata, dataset and file transactions.**
   - `efa2e4c31` restructures `mergeDocMetadata` and its callers; the lab rewrote it with Python-parity semantics
     under `WithDocumentMetadataLock` (L6).
   - `4572889e8` (dataset versioning) restructures `SetDocumentMetadata`, `DeleteDocumentMetadata`,
     `DeleteDocumentAllMetadata`, `patchDocumentMetadata` and `BatchUpdateDocumentMetadatas`, which carry the lab's
     metadata lock and lease, and **routes `patchDocumentMetadata` around them** to the doc engine and
     `writeDocumentMetadataStore`. The L6 write path must be re-established on the new route.
   - `f4d99ab4f` splits dataset delete into `DeleteDatasetTx` plus post-commit cleanup; the lab's fork purge guard,
     purge-token bump, `DropDatasetVision` and visual-graph wipe must be re-placed on each side of the new commit
     boundary.
   - `a4b05638c` removes the transaction in `CreateFolder` and `createFolderRecursive`, inside which the lab holds the
     parent-folder row lock (HEAD `file_folder.go:506` ff.). It also rewrites `addFileFromKB`, which the syncer sink
     calls (must-keep 2).
   - `0976cf30e`: must-keep 1.
6. **Task run lease (L24), route-arounds.** Each commit adds a writer that bypasses the lab's lease. (`6810f0447`
   also conflicts with lab blocks in `DeleteDatasets`, `d3_labblocks.tsv`; its `yes` rests on the route-around.)
   - `17046f665` moves STOPPING → STOPPED finalization out of `TransitionTaskToRunning` (which the lab's
     `handleAndExecute` calls under the lease) into `FinalizeStoppingTask`, and calls that from the new, unleased
     startup `recoverStoppingTasks`.
   - `6810f0447`: dataset delete's `stopDatasetIngestionTasks` force-writes STOPPED over RUNNING/STOPPING tasks after a
     timeout, before `DeleteDatasetTx`, without the lease. **Lock order:** it also takes a document `FOR UPDATE`
     inside the delete transaction, next to the lab's RC-172 folder locks (rebase invariant L83); the merge plan must
     fix one order.
   - The route-around sweeps (DESIGN "Route-around result" 1-3) found no other bypass for L6, L24, L30, L44, L48,
     L87, L31 or the engine chunk mutations; their hits sit on rows that are already `yes`, are refused by the fork
     router or the bounded engine, or are lab divergence.
7. **Model-type bits** (`5e5589ddb`, R1): decision 2.
8. **Connectors** (`c451c648a` deletes Feishu Wiki, `8d301ed26` moves DingTalk AI Table to an ee stub). The lab
   registers both (`syncer/connector/builtin.go`). Census Q7 (12-01): no production connector of either type.
9. **Ingestion and compile capabilities**: `64bc9f3f4` (WPS, decision 3), `fc356f03d` (pipeline preview to ee),
   `18a0b0b4f` (Timeline compile kind to ee). Details under capabilities below.

## Capabilities that leave CE

Every v1.0.0 capability that the tag removes or moves to ee, whatever its row value. Each "yes" was read at face
value under R-del: nothing in the tag's CE does the job, and a HEAD site in a package read set registers, routes or
calls it, with no lab switch that turns it off (DESIGN "R1 for a v1.0.0 capability that leaves the community build").

| Capability | Commit | Lab reach at HEAD | Row |
|---|---|---|---|
| File commits (wiki page history) | `753c8f94e` | file-commit routes, user delete, knowledge compile writer | `yes` (U3, U4, U5) |
| Feishu Wiki connector | `c451c648a` | registered in `syncer/connector/builtin.go` | `yes` |
| DingTalk AI Table connector | `8d301ed26` | registered in `syncer/connector/builtin.go` | `yes` |
| Heartbeat sender `StartHeartbeat` | `7c032b97e` | called in every server mode (`api`, `ingestor`, `syncer` servers); `heartbeat_interval: 3s` | `yes` |
| Pipeline preview (dataflow dry-run) | `fc356f03d` | routed from the agent chat-completions route, `handler/agent.go` | `yes` (U1, U5) |
| Timeline compile kind | `18a0b0b4f` | `compilation_status.go`, `dataset_structure_graph.go`, `common/types.go`; the lab gate refuses per fork dataset only | `yes` (U4, U5) |
| WPS formats | `64bc9f3f4` | routed in `parser_dispatch.go`, `document_parser_selection.go`, `document_dataset_update.go`, the presentation pipeline JSON | `yes` (U1, U5); U4 `no` (`carrier-no-package`) |
| Evaluation-row cleanup in CE user delete | `8e3e549a3` | the tag keeps the tables (`TestAutoMigrateLeavesEnterpriseEvaluationHistoryUntouched`) and CE user delete stops removing their rows | `no` (no v1.0.0 CE evaluation capability) |
| The lab's launcher migrate step | `98cda4cdd` | the lab added it to `docker/launch_backend_service.sh` (`42e8e8195`); the tag deletes the script; nothing in the lab invokes it | `no` |

Also removed, with no lab producer: the markdown, text and html chunker payloads (`551ef9272`, class `cond2-fails`).
The v1.0.0 parser always emits json, and the other formats occur only in testdata.

## Access and behaviour changes at the tag

These are access changes in both directions, plus API and scoring changes. **Narrowings:** the `60d466f44` family,
`2caf41445`, `2205244c4`. **Widenings:** `3b0e4d04e` (API keys from owner to member), `d913e2dab` (any same-tenant
provider; masks to every reader) and `085dc5e88` (internal causes in error bodies). Decision 8 turns on both kinds. They are D5 items, not R-del `yes`, by
precedent (`2205244c4`, `d913e2dab`), confirmed in the Neon report round: each fails R-del condition 1, because the
tag keeps a working CE check or a CE replacement (`review_report_neon_r1.md`, Q1a). The precedent does not claim every path has a
replacement: the OR → AND change has none for a document's creator who lacks dataset access.

- **`60d466f44` (cross-user access).**
  - U5: `CheckDocumentAccess` goes from OR to AND. v1.0.0 let a document's creator in without dataset access; the tag
    needs both checks. The permission resources drop `status = valid`, and the search list drops the `owner_id` query
    alias.
  - U2: the connector list narrows from tenant-wide to the caller's own connectors, or another user's through
    `access_user_id`, within the current tenant.
  - U3: the resource owner moves from tenant to user (dataset, chat, memory, search, connector).
  - U4: the canvas-scoped memory list becomes `access_user_id` scoping. The lab web still sends `canvas_id`.
- **`2caf41445`: the canvas-scoped dataset list goes** (class `relocation`). v1.0.0 granted a dataset through a canvas
  only with canvas Run, the caller's dataset Use and the canvas owner's dataset Use. The tag lists the caller's dataset
  Read intersected with the access user's Read, where the access user is the canvas owner from the web context. The
  lab web sends `canvas_id` (`web/src/hooks/use-knowledge-request.ts:1008`, `web/src/services/knowledge-service.ts:356`),
  and lab HEAD has no `access_user_id` on `ListDatasets`. **Merge this with `60d466f44` and take upstream's web path
  together.**
- **`6a449a876`**: the permission row locks in `UpdateDataset` go (decision 4).
- **`2205244c4`.** Session creation checks chat `Use` instead of `Create`; GetSession checks session `Update`;
  delete-all drops the permission `Scope` query for an owner filter plus a per-session check (verified,
  `chat_session.go:331` at the tag). U4: `UpdateMemory` needs `CheckFeature` memory write plus Manage or Owner.
  **Unverified:** an explorer's claim that CE tenant members lose session reads.
- **`d913e2dab`.** `findProviderByIDOrNameInCurrentTenant` accepts any same-tenant provider when
  `includeTenantOwner` is set. `ShowProviderInstance` returns credential metadata (masks) to every reader, an in-place
  policy change with no CE counterpart. The handler-level dataset `Run`/`Update` checks move into the service
  functions (verified) and run only when the document list is non-empty. **Unverified:** an explorer's claim that
  `CheckDocumentWrite`'s AND semantics refuse cases v1.0.0 allowed.
- **`3b0e4d04e`.** API-key management widens from tenant owner (`currentAPIKeyOwner`) to member
  (`requireAPIKeyMember`). File listing and path resolution take an `accessUserID`, with `validateFileAccessOwner` and
  `checkFilePathAccessForOwner`.
- **`085dc5e88`**: error bodies carry wrapped internal causes (decision 6).
- **API shapes.** `b1366ee70`: the list body key `total_datasets` becomes the `RespondSuccessList` total key.
  `a44bf489e`: model-group routes go from `/groups/:group_name` to `/groups/:group_id` (tag `router.go:534-537`; HEAD
  `:614-617`).
- **Retrieval scoring.** `5e69d088d` drops the nlp query-builder title boosts from `title_tks^10`/`title_sm_tks^5` to
  `^2`. The ES/OS boosts move unchanged to `esoscommon/chunkfuncs.go:73`.
- **OCR configuration.** `9fb2f318d`: Go stops carrying `paddleocr_algorithm`. The vendored sidecar still reads it
  (`vision_sidecar/vendor/rag/llm/ocr_model.py:124`, default `PaddleOCR-VL`). **Not traced:** whether a canonical
  sidecar mode reaches that read.

## Other merge-critical facts

- **Package-free rows with merge cost** (no verdict sees them):
  - `0d202fac1` rewrites `internal/permission/policy.go` (-137 lines) on a U3 `no-package` row. The lab's
    `fork_eval.go` relies on dataset `CheckResource`. **Unread:** whether that check changes under the new policy.
  - `9e73e0ce7` (R3-shaped): `handler/chunk.go` chunk add and edit become async; the lab's `AddChunk` and
    `UpdateChunk` are the synchronous versions.
  - `ceefd3391` (R2-shaped): upstream fixes mixed-type lists in `SplitCombinedMetadataValues`, which the lab
    re-implemented with Python `str()` de-duplication (rebase invariant L7). Keep the lab version.
- **ee-only and version paths that reach fork documents.**
  - `807b1c7c0`: the ingestion finalizer's `removeDroppedChunks` → `DeleteChunks`. In CE it never deletes: the
    `chunkversion.OpenChunkIDs` stub returns nil, and the lab's fork result sets no `TenantID`. **In an ee build it
    would remove fork rows outside the L23 purge.**
  - `4572889e8`'s `recordParseVersion` runs for fork documents with an empty kept set. Read: the CE stubs
    `OpenChunkIDs` and `AppendTombstones` do nothing. **Unread:** its version reservation and version-row writes.
- **One-time migration after the merge.** `af492ba97`'s `migrateIngestionLegacyConfigs` (target `v1.0.0.2`) rewrites
  flat parser-config keys in `knowledgebase`, `document` and canvas rows. Fork settings live in
  `fork_dataset_profile` and `fork_document_config`, which it does not touch. A read-only lab query found all 27 fork
  datasets' `knowledgebase` rows and their 116 `document` rows in node shape, so it runs once over the node mirror only.
  The lab marker is `v1.0.0.1`. Not a present defect.
- **Capability limits for fork datasets.** The tag's new compile, wiki, artifact and embedding-switch reads are
  refused for fork datasets by the fork router and the bounded engine. These are limits, not bypasses (DESIGN
  "Route-around result 3").
- **Shared schema and migrations** (explorer `semantic` rows, carried as named; each needs the shared-schema rule on
  both sides and a `--migrate` step, and the lab compose does not migrate on start):
  - `5d234f50b` widens `tenant_model_instance.api_key` to varchar(4096); the lab entity keeps 512.
  - `e91c8e043` adds `user.last_login_tenant`.
  - `c7cd6a090`, `c556a5909` and `05c239a8c` widen model-reference columns and add `dialog.top_k`. `c7cd6a090` moves
    to the table-driven `migrateColumnWidths` (corrected in the tree-level difference).
  - `18b1637b0` makes `--migrate` mandatory before the modes start (theme 1).
- **Unit tier after the merge.** `936d0d226` adds `TestNoInlineVectorColumnVocabulary`, which forbids inline
  `q_%d_vec` under `internal/`; the explorer counts about 70 non-test lab sites, many in lab-owned Qdrant code.
- **Constructor and signature changes the lab callers must follow** (explorer rows, `semantic`): `0cef432bd`
  (`NewIngestor` loses its supported-types argument), `4ac51b18d` and `28f95b106` (`BuildIngestLog`), `dc9b63ea7`
  (`DeleteStale` gains a callback), `8d074e5a5` (`chunkcache.Store.DeleteMany`; the lab kvrocks client lacks it),
  `270c86f57` (the `modelcontext` import path), `6a449a876` (`GetOwnerFilterByResourceIDs` →
  `GetOwnerFilterByQuery`).

## Write sets (files the go-live items edit)

`write_sets.py`, regenerated this session (`write_sets_out.txt`). The last column lists the commits with any `yes`
row whose files touch the write set: it is sha-level, so a commit can appear under a package for which its own row is
not `yes` (for example `92e93c40d` and `4572889e8` under P-SYNC).

| Package | Write-set files | Changed upstream | Trial-merge conflicts | Commits with a `yes` row touching it |
|---|---|---|---|---|
| P-XLANG | 15 | 0 | 0 | none |
| P-PARSERS | 161 | 2 (`pipeline/builtin_registry.go`, `ingestion/service/doc_state.go`) | 1 (`doc_state.go`) | `4572889e8`, `efa2e4c31` |
| P-RFCHAT | 13 | 6 | 2 (`handler/chat_session.go`, `service/chat_session.go`) | `5e69d088d`, `753c8f94e` |
| P-SYNC | 114 | 39 (30 of them under `syncer/connector/`) | 3 (`server/syncer/server.go`, `service/document/sync_document.go`, `syncer/connector/rest_api.go`) | `4572889e8`, `8d301ed26`, `92e93c40d`, `a4b05638c`, `c451c648a` |
| P-DEPLOY | 105 | 13 | 5 (`build.sh`, `cmd/ragflow_server.go`, `docker/entrypoint.sh`, `docker/launch_backend_service.sh`, `bootstrap/args.go`) | `18b1637b0`, `7c032b97e`, `92e93c40d`, `d6fd68a88` |

- **P-XLANG stays quiet in what it edits.** The 12-01 one-hop callee check was rerun at the tag: `codegraph callees
  forkTurn` gives 25 callees in nine files. Only `service/chat_session.go` (12 upstream commits, a conflict file) and
  `common/logger.go` (3, no conflict) change upstream; `chat_fork*.go`, `forkanswer/`, `forkquery/route/` and
  `dao/conversation_history.go` do not. So P-XLANG's code is quiet, but it calls session helpers that theme 4
  reshapes.
- **P-PARSERS is not quiet any more.** `doc_state.go` is a T1/T2 file, and themes 5's `efa2e4c31` and `4572889e8`
  restructure the functions there that carry the lab's metadata semantics and lock.

## Merge-cost map (D4, `conflict_map.tsv`)

117 conflict files, each with its unit, packages and the upstream shas that touch it (no file lacks a sha).

- By package (a file can count in more than one): P-RFCHAT 31, P-DEPLOY 24, P-SYNC 5, P-PARSERS 4, P-XLANG 2.
  **56 files have no package**, so no verdict sees them; `web/` alone holds 23.
- By unit: U5_INGEST 37, OUT 34, U4_DEPLOY 28, U3_CHAT 12, U2_SYNC 5, U1_PARSERS 1.
- By containing directory (files directly in it), the largest: `internal/service/document` 12,
  `internal/service` 10, `internal/handler` 9, `internal/service/file` 7, `web/src/pages/dataset/dataset` 7,
  `internal/dao` 5, `internal/service/dataset` 5, `internal/storage` 4. `web/` as a whole holds 23.
- Coverage of the commits: 442 of the 716 have a unit row (738 rows). 270 touch only OUT files, and 4 are pathless.

## Register rows (U6, `u6_register_a.jsonl` and `u6_register_b.jsonl`)

86 rows: the 39 rows of 12-01, 46 open rows with a Go path added after 12-01, and RC-555.

- **D candidates (recorded, not applied):**
  - RC-157: `753c8f94e` removes its only caller; the lab fix stays harmless in the DAO. Depends on decision 1.
  - RC-497: the test-only fix is at the tag (`d58a5b529`).
  - RC-551: the tag already records the persisted status for the terminal log. The commit that added it was not
    traced.
  - RC-555: `05c239a8c` removes the flip-flop spec, so the defect closes with this merge (DESIGN "Hard facts"). Not
    fully traced: the `--migrate` call site after `18b1637b0` moves legacy migrations into `MigrateLegacy`.
- **Changed against 12-01:** RC-199 is no longer a D candidate. The commit half goes with `753c8f94e`, but the Python
  dedup half the 12-01 row cited is not in upstream, so the literal rule gives `no`. RC-288 is no longer a D
  candidate either: upstream neither removes nor fixes anything (Go `newAFileFromKB` never dedupes, on both trees).
- **Merge-time guard:** RC-325 (must-keep 2).
- **Defect unchanged at the tag; the lab still owns the fix** (12 rows with a Go counterpart): RC-68, RC-99, RC-100,
  RC-104, RC-181, RC-183, RC-294, RC-345, RC-349, RC-351, RC-502, RC-507.
  - RC-68: `CompleteSyncTask` is untouched, so the defect survives. **Open:** DESIGN expected U6 to settle the rest of
    RC-68's path; the row says the connector cleanup was not read, and the path's conflict files
    (`sync_document.go`, `dao/connector.go`, `server/syncer/server.go`) were not re-read for RC-68.
  - RC-100: the file moved to `datasetartifact/structure_graph.go`; the defect persists.
  - RC-349: upstream adds a running-task guard and parser-config history around the same unlocked read-merge-write.
  - RC-181: upstream fixes `min_score` for OpenSearch and openGauss only; the lab's Qdrant still ignores it.
- **Go defects present at the tag; the lab owns the fix** (15 rows). Here the registered defect is itself in lab Go
  code, so `go_counterpart_defect_lab` is `n/a`: RC-381, RC-382, RC-395, RC-398, RC-411, RC-412, RC-413, RC-424,
  RC-428, RC-495, RC-532, RC-546, RC-548, RC-556, RC-557. With the 12 rows above, 27 defects at the tag stay with the
  lab.
- **No defect at the tag and no D candidacy** (44 rows, among them RC-199 and RC-288; listed in the jsonl).
- **Unsettled (10 rows, `defect_at_tag: unknown`), each with what is missing:**
  - RC-122: the lease order in `ingestion_service.go` (20 upstream commits) was not re-derived.
  - RC-129: the word-space loss shape was not compared with the tag's join rule.
  - RC-397: whether the two large integers collapse depends on the numeric type reaching the dedupe; not traced.
  - RC-418: the lab mechanism was never located; it needs a runtime probe.
  - RC-458: the upstream Python store was not read.
  - RC-494: `17046f665` may close the STOPPING part. That commit has since been read for the L24 route-around
    (theme 6), but not against RC-494's defect, so the row stays unsettled.
  - RC-499: whether the Go writer logs a failed history delete and continues was not traced (the delete path moved to
    ee).
  - RC-501: the Go Infinity search error path was not read.
  - RC-503: the Python store at the tag was not read.
  - RC-511: the tag's document delete and reparse cleanup order was not read against the lab sequence.

## Against the 12-01 report (`rescore_diff.tsv`)

208 changes between the 12-01 `merged.tsv` (598 rows, at `f4ffbe063`) and this one (738 rows), each with a cause
(`rescore_diff.py` exits 0): 112 `lab_conflict`, 73 `kind` and 23 `replaces` flips.

- **The 23 flips:** 19 cause `rule` (the 12-01 row was judged without R1-R3, the lab-written-site test or R-del) and
  4 cause `unit` (the finding is scored on the sha's other unit row).
  - **`yes` at 12-01, `no` now (7 commits):** `3d9a070f8`, `50c63934d`, `8e3e549a3`, `b305b6561`, `bd1ea9daf`,
    `e5a51b680`, `ef2e601d7`.
  - **`yes` now and not at 12-01 (8 commits):** `17046f665`, `18a0b0b4f`, `4572889e8`, `6810f0447`, `7c032b97e`,
    `d6fd68a88`, `fc356f03d`, and `18b1637b0` (a commit after `f4ffbe063`, not a flip).
- **The other 185 changes:** `noise` 174 (kind spelling and the 12-01 U1 explorers' `textual` counting), `lab` 5,
  `unit` 4, `rule` 1, `tooling` 1 (the `--no-renames` rerun).

## Method, coverage and limits

- **Pipeline.** D1 maps every changed file to one explorer unit (residual 0), with package read sets computed in code.
  Eleven explorer batches read 568 rows; the rest were settled in code. The lead then settled 71 unknowns, adjudicated
  every `replaces` flip and every explorer `yes`, swept the `no` rows for lab conflicts, ran three route-around
  sweeps, R-del on 115 keys, and a tree-level difference for the commits outside the R-del key set. Each step has a
  re-runnable script and a gate that exits 1 on a gap; the gate list is in `handover_20261207zzzz_lab_next.md`.
- **Readings used** (DESIGN "D3 lead adjudication"): lab site = lab-written (blame over `db1cd5929..HEAD`); a
  relocation whose callers the commit updates is not R1; a restructure of post-v1.0.0 upstream code the lab never
  had is not R3; **superseded at the tag** (a commit whose lab blocks all sit in files a later commit in range deletes
  is scored on the deleting commit); R-del read at face value, without authorship or production usage.
- **Limits.**
  - **The rule is coarse.** One `yes` row in a package's read set makes it WAIT/ADOPT, and the read sets are broad.
  - **37 package-free rows carry `lab_conflict: unknown`** (kind `no-package`). No verdict reads them; their merge
    cost shows only in the conflict map.
  - **The per-commit merges are approximations.** Each commit is merged against lab HEAD on its own; its pre-image
    can contain earlier upstream commits, so block counts overlap. No merged tree was built or tested.
  - **The lab-conflict control sees only lines the lab added.** A lab deletion inside a restructured function shows
    no block. Wraps and reorders were rechecked by `d3_adjacency_check.py` (22 rows, 0 failing).
  - **Route-around** was enumerated by guard family (L6, L24, L30, L44, L48, L87, L31, engine chunk mutations, startup
    migrations). The L30 tool sees regex hits per function: a changed request shape inside a function with the same
    hit count is not seen, nor a call spelled outside the regex, and the 79 `same` functions were not read one by
    one (the router decides by shape). L87 was enumerated by guard host after an earlier token grep missed `KBIDs`.
    The migration writer class was found by pattern grep.
  - **R-del coverage.** The first candidate set held only commits that add or delete files. It was widened by the
    kind trigger, the in-place keys (115 keys in all), and then the tree-level difference. **The carrier rule** (a
    row is `yes` only through a carrier file in one of its packages) was checked on two precedents only
    (`7c032b97e` U4, `18a0b0b4f` U4).
  - **The tree-level difference** covers Go only: templates, YAML, JSON pipelines and web are outside it (the WPS
    JSON-pipeline route and the web `canvas_id` were found by hand). Literals outside case labels and `{…}` lists
    are outside it; `func` keys are global, so a deletion masked by a same-name survivor elsewhere is missed; the
    caller rule matches by word. 39 of its 61 removers were paired by explorers; the lead read 22.
  - **`semantic` labels are cause-checked, not claim-checked** (L3). The `semantic` items in "Other merge-critical
    facts" are explorer findings.
  - **Explorer-only pairings.** In `d3_rdel_inplace_pairs.tsv`, the non-permission rows were not each read by the
    lead.
  - **Unverified or unread items are marked** where they appear: `2205244c4` member session reads, `d913e2dab` AND
    semantics, WPS content in the office parsers, `9fb2f318d` sidecar reach, `4572889e8` version writes, and
    `0d202fac1` against `fork_eval.go`.
- **Coverage ledger.** `d5_ledger.tsv` lists every D5 item that the step 1 handovers and DESIGN bound to this report,
  with its section and status.
