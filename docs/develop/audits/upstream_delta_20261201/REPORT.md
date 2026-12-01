# Upstream delta report vs the go-live packages, 2026-12-01

Item 2 of the go-live-first order. Read-only: no merge, no code change. Design `DESIGN.md` (r2, sol review r1 applied);
report review `review_report_r2.md` (sol, REVISE, applied below; the review cap for this item is reached). Lab HEAD at
report time: `2ce26aad7` (merge-base with upstream `v1.0.0`); upstream `origin/main` = `f4ffbe063`.

## Outcome

- **Upstream moved far.** `origin/main` is 555 non-merge commits past `v1.0.0`; there is no GA tag after it (only
  daily `dev-*` tags). A trial merge of `origin/main` into the lab (`git merge-tree`, nothing written) conflicts
  textually in **106 files** (`merge_tree_conflicts.txt`): web 19, `service/document` 12, `service/file` 7,
  `service/dataset` 5, `ingestion/service` 3, `service/nlp` 3, plus `cmd/`, `build.sh`, `go.mod`, `dao/database.go`,
  `entity/types.go`, `handler/{chat_session,dataset,document,file}.go` and the file-commit files.
- **Verdicts by the fixed rule** (`merge.py`; each (unit, commit) row scored on its own; `verdicts.md`):

  | Package | Verdict | Rows | Replaces lab approach | Semantic | Textual |
  |---|---|---|---|---|---|
  | P-DEPLOY | WAIT/ADOPT | 177 | 8 | 16 | 98 |
  | P-PARSERS | WAIT/ADOPT | 180 | 4 | 12 | 84 |
  | P-RFCHAT | WAIT/ADOPT | 161 | 15 | 12 | 103 |
  | P-SYNC | WAIT/ADOPT | 31 | 2 | 0 | 16 |
  | P-XLANG | WAIT/ADOPT | 66 | 3 | 2 | 42 |

  0 unread or unknown rows remain; 5 rows were settled or corrected by the lead (`lead_overrides.jsonl`, each with its
  reason). 20 distinct commits carry "replaces the lab approach".
- **Meaning.** For every package, upstream rewrites, deletes or moves to the enterprise edition some code the package
  writes or relies on. Work built on `v1.0.0` code in those places is partly redone at the next merge. The rule is
  coarse (one row flips a package), so the themes below carry the substance.
- **What can start now without merge exposure:**
  - The RC-68 fix (P-SYNC): `internal/dao/sync_task.go` is identical on HEAD and `origin/main`.
  - P-SYNC's census-used connectors (webdav 5, google_drive 1; census Q7): the two "replaces" rows of P-SYNC remove
    connectors production does not use (`8d301ed26` DingTalk AI Table → ee stub, `c451c648a` Feishu Wiki). Not
    exposure-free: the syncer's sink, see "P-SYNC" below.
- **Lead recommendation (operator decision):** run an upstream merge (WP17) before the P-DEPLOY, P-RFCHAT, P-XLANG
  and P-PARSERS work and before P-SYNC's sink work; the RC-68 fix can go now. WP17 merges only at GA tags and none
  exists after `v1.0.0`, so the operator chooses:
  - **a cut point on `origin/main`.** The "no upstream feature younger than a week" rule limits it to about
    2026-11-24. Checked against `8c6803467` (2026-11-24): that cut absorbs only **12 of the 20** "replaces" commits;
    8 come later (`f4d99ab4f`, `deb00e3c6`, `a4b05638c`, `b305b6561`, `50c63934d`, `bd1ea9daf`, `0976cf30e`,
    `753c8f94e`: all of theme 2 and parts of themes 3-5), so a second merge would still be needed. A later cut needs
    the same ancestry re-check.
  - **the next GA tag**, date unknown.
  - **build go-live on `v1.0.0` and merge after go-live**, which keeps the 20 rewrites as post-go-live debt on live
    code.
  - **Operator decision (2026-12-01): "We merge only on releases."** No cut point on `origin/main`. The go-live
    packages proceed on the current `v1.0.0`-based tree; WP17 runs when the next GA tag appears, with a fresh delta
    run (the tooling here) against that tag. The file-commit keep/drop and the Scoring bit become WP17 plan decisions.

## Lead addendum after the review cap (unreviewed): write sets

The verdicts above score broad read sets. This addendum scores the files each package's go-live items actually edit,
cited from `readiness_plan.md` section 2 (WP4, WP5, WP6, WP11, WP13), against upstream (`write_sets.py`,
`write_sets_out.txt`). It was added after the second review round and is not reviewed.

| Package | Write-set files | Changed upstream | Trial-merge conflicts | "Replaces" commits touching it |
|---|---|---|---|---|
| P-XLANG | 14 | 0 | 0 | none |
| P-PARSERS (fork lane) | 106 | 1 (`pipeline/builtin_registry.go`) | 0 | none |
| P-RFCHAT | 12 | 6 | 2 (`handler/chat_session.go`, `service/chat_session.go`) | `5e69d088d`, `50c63934d`, `753c8f94e` |
| P-SYNC | 114 | 37 (most of `internal/syncer/`) | 2 (`sync_document.go`, `connector/rest_api.go`) | `8d301ed26`, `c451c648a`, `92e93c40d`, `a4b05638c` |
| P-DEPLOY | 104 | 13 | 5 (`build.sh`, `cmd/ragflow_server.go`, `docker/entrypoint.sh`, `docker/launch_backend_service.sh`, `bootstrap/args.go`) | `92e93c40d`, `e5a51b680` |

- **P-XLANG is upstream-quiet** in what it edits: the cross-language lift sits in lab-only `chat_fork.go`, the vendored
  dialog service and the egress compose. Its WAIT/ADOPT verdict comes only from merge cost on the shared chat pipeline.
- **P-PARSERS' fork-lane slices are upstream-quiet:** admission in `canonical_plan.py`, parse-time transport in the
  sidecar and `forkrun`, `fork_routes.go` `pipeline_id`. The exception is WP6's "parser ids the fork does not
  specialise run the upstream Go chunkers" (`builtin_registry.go`): those slices adopt upstream's Go parsers, which
  churned heavily (120 U1 rows). Grouped by file-path keyword (rough: one commit can count in several groups, and
  `doc` also matches `document`): picture/image 38, office doc/docx 42, md/txt/csv/xlsx/json 32, pdf/deepdoc layout 50,
  pipeline/templates 34, chunkers 35, parse-time model calls 19, book 3, html 4. Those slices should start from
  upstream's newer code, so after the merge.
- **P-RFCHAT, P-SYNC and P-DEPLOY** edit files upstream rewrote; their verdict holds on the write set too.
- **Revised recommendation:** start P-XLANG and the P-PARSERS fork-lane slices now, alongside the RC-68 fix. Merge
  (with the cut-point decision above) before P-DEPLOY, P-RFCHAT, P-SYNC and the P-PARSERS slices that adopt upstream
  Go chunkers.
- One-hop callee check for P-XLANG (lead, `codegraph callees forkTurn`, 25 callees): the callee files changed upstream
  are `service/chat_session.go` (9 upstream commits, a trial-merge conflict) and `common/logger.go` (3);
  `chat_fork*.go`, `forkanswer/` and `forkquery/route/` are unchanged. A fork turn does not call `chat_pipeline.go`.
  So P-XLANG's code is quiet, but it calls session helpers that the P-RFCHAT merge reshapes. The other packages' entry
  symbols were not walked.

## The "replaces the lab approach" commits (merge themes)

1. **Server start and modes** (P-DEPLOY, P-PARSERS): `92e93c40d` (2026-11-18) rewrites `cmd/ragflow_server.go`
   (697 lines) and `docker/entrypoint.sh` (186 lines) and deletes `cmd/args_flag_test.go`; a no-flag start already
   migrated after it. Lab flags `--fork-abstain`, `--repair-linked-files`, `fork_mode.go` and the lab compose commands
   sit on that code. `e5a51b680` (native-lib provisioning, 285 lines of `build.sh`) changes the build the lab relies on
   (`GO_LAB_BUILD`, native-lib layout). Related "no" rows with merge cost: `687a9dc87` re-exposes the server modes;
   `2c15dfcda` (desktop build) touches eight lab-edited files.
2. **File commits move to the enterprise edition** (P-RFCHAT, P-DEPLOY): `753c8f94e` (2026-12-01) deletes the
   file-commit service, DAO, entity, handler and routes from the community tree and stops registering its tables (it
   does not drop them); `b305b6561`, `bd1ea9daf`, `0976cf30e` touch the same code. File commits are a production fork
   feature (`ragflow_p1` `file_commit_service.py`, vendored). The lab carries 17 non-merge commits on the file-commit
   files since `v1.0.0` (RC-153/158/171/172/193 work), and lab code outside them depends on them
   (`service/file/file_delete.go`, `admin/user_delete.go:953-1085`, `ingestion/knowledge_compile/writer.go`, the
   sidecar's `file_commit` model at `db_models.py:1391`). The merge conflicts there; **keeping or dropping the lab's
   file-commit feature is an operator decision**, and the RC-157/RC-199 D candidates below depend on it.
3. **User deletion** (P-DEPLOY): `ef2e601d7` moves `admin/user_delete.go` to `service/user_delete.go` (the lab's
   RC-153 and user-delete fixes must follow the rename). `deb00e3c6` defers external cleanup until after the DB commit;
   the lab does the opposite today (`admin/user_delete.go:149-170` runs `deleteExternalData` before the row
   transaction), so this is an ordering conflict to resolve, not a duplicate. `8e3e549a3` deletes the `Evaluation*`
   entity types and stops registering their tables (it adds a test that keeps existing tables); lab
   `admin/user_delete.go:870-1011` still uses those types (build break at merge).
4. **Chat pipeline** (P-RFCHAT, P-XLANG): `5e69d088d` graded multi-step reasoning (+830 in `AsyncChat`, stream/think
   handling in `chat_session.go`), `530fbd88c` `AsyncChat`/`AsyncChatSolo` restructure, `50c63934d` removes reasoning
   modes 6/7 (lab `reasoningLevelAgentic=5` handling, `chat_pipeline.go:4971`). These hit the functions the lab edited
   for the fork think form (RC-350/352/356, rebase prompt L98-L101). Fork-profile dialogs still route through
   `forkTurn` and keep their refusals (`chat_fork.go:387,392`).
5. **Dataset, document and file semantics** (P-RFCHAT, P-PARSERS):
   - `efa2e4c31` clears stale pipeline-managed metadata keys on re-parse (`mergeDocMetadata` gains `managedKeys`),
     against the lab's pinned Python-parity merge (stored scalars win, lists unioned; `ingestion/service/doc_state.go:83-91`,
     Gate A). Upstream save was already replace-on-save at `v1.0.0`. `3d9a070f8` changes the manual metadata-edit API
     path, not the ingestion merge.
   - `f4d99ab4f` splits dataset delete into a transaction plus post-commit cleanup. Lab
     `service/dataset/crud.go:523-811` runs the vision drop before the transaction (`:602`) and the visual-graph wipe
     after commit (`:740`); both need a place in the upstream split.
   - `64bc9f3f4` retires `html4excel`, which the lab's fork naive defaults (`forksettings/parser_config.go:69`) and the
     vendored parser still use.
   - `a4b05638c` rewrites file ownership and permissions, including `addFileFromKB`, which the syncer sink also calls.
6. **Model-type bits** (P-PARSERS, P-DEPLOY): `5e5589ddb` adds `ModelTypeScoring = 1<<8`, which collides with the lab's
   `ModelTypeVisionRerank = 1<<8` in the shared `model_type` column. The Decision split predates this delta: upstream
   Decision was already `1<<7` at `v1.0.0`, where the lab uses `1<<7` VisionRetrieval and moved Decision to `1<<9`. The
   merge needs a bit allocation for Scoring; a data migration only if the numbering is unified.
7. **Connectors** (P-SYNC): `8d301ed26` moves the DingTalk AI Table connector to an ee stub and `c451c648a` deletes the
   Feishu Wiki connector; the lab registers both (`syncer/connector/builtin.go:31,53`). Census Q7: no production
   connector of either type.

## Other merge-critical facts (semantic, not "replaces")

- **Shared schema with the sidecar:**
  - `5d234f50b` widens `tenant_model_instance.api_key` to 4096 (sidecar Peewee `CharField(max_length=512)`,
    `db_models.py:1886`).
  - `e91c8e043` adds `user.last_login_tenant` at startup.
  - `c7cd6a090`/`c556a5909`/`05c239a8c` widen model-reference columns to varchar(35) and add `dialog.top_k`.
  - `4572889e8` adds dataset/chunk versioning; its tables exist only in the enterprise edition (community stubs).
  - `5e5589ddb` tenant scoring columns; `0c5ff25a2` tenant/user role columns.
  - `5d008556d` encrypts `connector.config` at rest (`RAGFLOW_CONNECTOR_KEY`, data migration); the sidecar's Peewee
    `Connector` model also maps `config` (`db_models.py:1729`); whether a deployed sidecar reads it is SUSPECTED.
  - Each needs the shared-schema rule (both sides, index by column set) and a `--migrate` step. The lab's compose stack
    starts the modes directly and does not migrate on start (`compose.go-app.yml`); the repo's
    `docker/entrypoint.sh:158-162` does run `--migrate`.
- **Unit tier would fail after the merge:** `936d0d226` adds `TestNoInlineVectorColumnVocabulary`; the lab-only inline
  vector names it matches are `engine/qdrant/chunkstore.go:159`, `chunkstore_search.go:110,621` and `docengine.go:559`.
- **Constructor and event changes:** `NewIngestor` loses `supportedTypes` (`0cef432bd`) and gains `tier` (`5527c26dd`);
  `BuildIngestLog` takes a scope (`4ac51b18d`); terminal events gain `error_code` (`de7d6bcc4`); `d58a5b529` tier-aware
  task queue (lab fork enrichment publishes on `common.TaskSubject`).
- **rf-chat behaviour changes** (P-RFCHAT): `2205244c4` owner-filtered session list/get/delete and a "use" check on
  create; `ddcbf4d95` thinking off by default on `/chats/{id}/completions`; `aa97649ef` token budget for retrieved
  passages; `085dc5e88` REST errors carry wrapped error text; `dc27e15cf`/`3b0e4d04e` API keys capped at 16 per tenant,
  list/delete per user; `915373e68` batched dataset authorization, colliding with lab RC-174/175 edits.
- **Model failover** (`5a6266f81` cluster): rewrites model resolution in five lab-edited files; in `retrieval_nlp.go`
  the lab's fork guard (`forkprofile.Scope`, `searchFork`) must stay ahead of the new failover.

## P-SYNC in detail

- No upstream commit changes the RC-68 defect (`CompleteSyncTask` window advance); `dao/sync_task.go` is identical.
- The sink: sync writes go through `insertSyncDocument` → `addFileFromKB` (`sync_document.go:170`, update path
  `:456`), which `a4b05638c` rewrites. `5d008556d` (credential encryption, migration) and the versioning and
  synced-document commits (`4572889e8`, `a4b05638c`, `5ee1ed2eb`, `8d301ed26`) add to `sync_document.go` without
  replacing the lab's publish/commit design (closures, `content_hash` last, rebase invariant L32); they are re-seated by
  hand at the merge.
- Fork datasets: `forkrun/admit.go:23-27` refuses a fork parse, but a sync insert publishes, links and commits the
  document before any parse (`sync_document.go:156-190`), so the sink changes do reach fork datasets' rows.

## Register rows (`u6_register.jsonl`)

- **D candidates (recorded, not applied; RC-157 and RC-199 depend on the file-commit keep/drop decision, theme 2):**
  - RC-157: `753c8f94e` deletes its only caller; the lab fix `9e7a1818b` stays harmless in the DAO.
  - RC-199: the commit half of the deadlock pair disappears with `753c8f94e`; Go has no dedup half.
  - RC-288: Go `newAFileFromKB`/`ensureKBFolder` never dedupe, on either tree.
- **Merge-time guard:** RC-325. The lab's `addFileFromKB` runs File + mapping in one transaction under
  `dao.LockParentFolder` (`service/document/document_upload.go:337`); `origin/main` has no transaction and no
  `LockParentFolder`. The merge conflicts there and must keep the lab guard (a pin that survives the merge).
- **Defect unchanged upstream (lab still owns the fix):** RC-68, RC-100, RC-183, RC-349 (upstream adds a running-task
  guard, `818960c75`, but the `parser_config` read-merge-write stays unlocked), RC-104 (upstream structured progress
  does not write `progress_msg`), RC-181 (upstream fixes `min_score` for OpenSearch/openGauss only; lab Qdrant still
  ignores it, `engine/qdrant/chunkstore_search.go:115-116`).
- **No bearing:** RC-99, RC-122, RC-322, RC-331, RC-334, RC-339, RC-341. RC-140: upstream gives upstream-profile datasets
  a Go Mistral-OCR PDF route (`e021c2eb4`); the Python defect matters only if P-PARSERS lifts the fork refusal.
- Vendored-only rows (RC-57, 101, 106, 124, 130, 259, 294, 301, 311, 319, 336, 337, 344, 348, 351 partly): no upstream
  counterpart; unchanged by this report.

## Method and coverage

- `map_units.py` assigns every changed file to one explorer unit (residual 0; 2 pathless commits listed) and computes
  package read sets in code. `prep_batches.py` settles 135 test/doc-only or package-less rows in code; 8 sonnet
  explorers read 463 rows (`BRIEF.md`, `batches/`, `out_*.jsonl`); one read the register rows (`BRIEF_U6.md`).
  `merge.py` checks the exact (unit, sha) set (598 = 598, 0 errors) and assigns verdicts by rule.

## Caveats

- **The rule is coarse.** One "replaces" row anywhere in a package's read set makes it WAIT/ADOPT, and the read sets
  are broad (P-RFCHAT includes all dataset/document services). The themes above are the substance.
- **Explorer rows were spot-checked, not all re-read.** The report review found one "no" row that missed a deleted
  capability (the connectors, corrected); other "no" rows may miss one the same way. Only a package whose verdict is
  not already WAIT/ADOPT would be sensitive to that, and none is.
- **Explorer depth varies.** Several explorers found lab callers with grep and `git diff --stat` rather than CodeGraph
  and read large commits at stat plus exported-symbol level; INFERRED statements are marked in `effect`. U1 explorers
  counted `textual` on any lab-edited file of the commit, the others on unit overlap files only, so the textual column
  is not uniform (it does not affect verdicts). Eight `effect` texts exceed 300 characters.
- **The trial merge counts textual conflicts only.** No merged tree was built or tested.
- `origin/main` moves daily; the figures are as of `f4ffbe063`.
