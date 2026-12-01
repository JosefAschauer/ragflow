# Upstream delta report vs the go-live packages, 2026-12-01

Item 2 of the go-live-first order. Read-only: no merge, no code change. Design `DESIGN.md` (r2, sol review r1 applied).
Lab HEAD at report time: `2ce26aad7` (merge-base with upstream is `v1.0.0`); upstream `origin/main` = `f4ffbe063`.

## Outcome

- **Upstream moved far.** `origin/main` is 555 non-merge commits past `v1.0.0`; there is no GA tag after it (only
  daily `dev-*` tags). A trial merge of `origin/main` into the lab (`git merge-tree`, nothing written) conflicts in
  **106 files** (`merge_tree_conflicts.txt`): web 19, `service/document` 12, `service/file` 7, `service/dataset` 5,
  `ingestion/service` 3, `service/nlp` 3, plus `cmd/`, `build.sh`, `go.mod`, `dao/database.go`, `entity/types.go`,
  `handler/{chat_session,dataset,document,file}.go` and the file-commit files.
- **Verdicts (fixed rule in `merge.py`, `verdicts.md`):**

  | Package | Verdict | Rows | Replaces lab approach | Semantic | Textual |
  |---|---|---|---|---|---|
  | P-SYNC | **ABSORB** | 31 | 0 | 0 | 16 |
  | P-DEPLOY | WAIT/ADOPT | 177 | 8 | 16 | 98 |
  | P-PARSERS | WAIT/ADOPT | 180 | 4 | 12 | 84 |
  | P-RFCHAT | WAIT/ADOPT | 161 | 14 | 12 | 103 |
  | P-XLANG | WAIT/ADOPT | 66 | 3 | 2 | 42 |

  Rows are (unit, commit) pairs whose unit files fall in the package's read set. 0 unread or unknown rows remain
  (3 settled by the lead in `lead_overrides.jsonl`).
- **Meaning.** Only P-SYNC can be built on the lab tree now without the next merge undoing part of it. For the other
  four, 18 distinct upstream commits rewrite, delete or move to the enterprise edition code the lab built or relies on.
  Building those packages on `v1.0.0` code means redoing that part at the next merge.
- **Lead recommendation (operator decision):** run an upstream merge (WP17) **before** the P-DEPLOY, P-RFCHAT, P-XLANG
  and P-PARSERS work, and start P-SYNC now. WP17's rule merges only at GA tags, and there is none after `v1.0.0`, so
  the merge needs an operator choice: either a cut point on `origin/main` (rule: no upstream feature younger than a
  week, so not past about 2026-11-24 for `753c8f94e`-class changes) or waiting for the next GA. The alternative is to
  build go-live on `v1.0.0` and merge after go-live, which keeps the 18 rewrites as post-go-live debt on live code.

## What the 18 "replaces the lab approach" commits are (merge themes)

1. **Server start and modes** (P-DEPLOY, P-PARSERS): `92e93c40d` (2026-11-18) rewrites `cmd/ragflow_server.go` flag
   parsing and `docker/entrypoint.sh` around flat `--api/--admin/--ingestor/--syncer/--chatter/--deepdoc/--migrate`
   modes with a standalone default, and deletes the old args tests. Lab flags `--fork-abstain`, `--repair-linked-files`,
   `fork_mode.go` and the lab compose commands sit on that code. `687a9dc87`: a no-flag start migrates upstream; lab
   startup never migrates. `e5a51b680` (native-lib provisioning, 285 lines of `build.sh`) and `2c15dfcda` (desktop
   build, eight lab-edited files) change the build the lab relies on (`GO_LAB_BUILD`, native-lib layout).
2. **File commits move to the enterprise edition** (P-RFCHAT, P-DEPLOY): `753c8f94e` (2026-12-01) deletes the
   file-commit service, DAO, entity, handler, routes and tables from the community tree; `b305b6561`, `bd1ea9daf`,
   `0976cf30e` touch the same code. The lab carries 17 non-merge commits on the file-commit files since `v1.0.0` (RC-153/158/171/172/193
   work; lead count with `git log --no-merges`), and lab code outside it
   depends on it (`service/file/file_delete.go`, `admin/user_delete.go:953-1085`, `ingestion/knowledge_compile/writer.go`,
   the sidecar's `file_commit` Peewee model at `db_models.py:1391`). The merge must remove the lab's file-commit work
   and its dependants consistently.
3. **User deletion** (P-DEPLOY): `ef2e601d7` moves `admin/user_delete.go` to `service/user_delete.go` (the lab's
   RC-153 and user-delete fixes must follow the rename); `deb00e3c6` defers external cleanup after commit, as the lab
   already does in its own form; `8e3e549a3` deletes the `Evaluation*` entity types and tables that lab
   `admin/user_delete.go:870-994` still uses (build break at merge).
4. **Chat pipeline** (P-RFCHAT, P-XLANG): `5e69d088d` graded multi-step reasoning (+830 in `AsyncChat`, stream/think
   handling in `chat_session.go`), `530fbd88c` `AsyncChat`/`AsyncChatSolo` restructure, `50c63934d` removes reasoning
   modes 6/7 (lab `reasoningLevelAgentic=5` handling, `chat_pipeline.go:4971`). These hit the functions the lab edited
   for the fork think form (RC-350/352/356, rebase prompt L98-L101). Fork-profile dialogs still route through
   `forkTurn` and keep their refusals (`chat_fork.go:387,392`).
5. **Dataset and document semantics** (P-RFCHAT, P-PARSERS): `efa2e4c31` + `3d9a070f8` make document metadata
   replace-on-save and clear stale pipeline keys, against the lab's pinned Python-parity rule (stored scalars win,
   lists unioned; `ingestion/service/doc_state.go:83-91`, Gate A). `f4d99ab4f` splits dataset delete into a
   transaction plus post-commit cleanup; lab `service/dataset/crud.go:523-811` keeps the fork purge guard, the vision
   drop and the visual-graph wipe inside `deleteDataset`. `64bc9f3f4` retires `html4excel`, which the lab's fork
   naive defaults (`forksettings/parser_config.go:69`) and the vendored parser still use. `a4b05638c` changes file
   ownership and permissions (`newAFileFromKB` owner matching).
6. **Model-type bits** (P-PARSERS, P-DEPLOY): `5e5589ddb` adds `ModelTypeScoring = 1<<8` next to upstream
   `ModelTypeDecision = 1<<7`; the lab uses `1<<7` VisionRetrieval, `1<<8` VisionRerank, `1<<9` Decision
   (`entity/types.go`). The bits live in the shared `model_type` column: the merge needs a bit re-allocation and a data
   migration.

## Other merge-critical facts (semantic, not "replaces")

- **Shared schema with the sidecar:** `5d234f50b` widens `tenant_model_instance.api_key` to 4096 (sidecar Peewee
  `CharField(max_length=512)`, `db_models.py:1886`); `e91c8e043` adds `user.last_login_tenant` at startup;
  `c7cd6a090`/`c556a5909`/`05c239a8c` widen model-reference columns to varchar(35) and add `dialog.top_k`;
  `4572889e8` adds dataset/chunk versioning columns and tables; `5e5589ddb` tenant scoring columns; `0c5ff25a2`
  tenant/user role columns; `5d008556d` encrypts `connector.config` at rest (`RAGFLOW_CONNECTOR_KEY`, data migration).
  Each needs the shared-schema rule (both sides, index by column set) and a `--migrate` step.
- **Unit tier would fail after the merge:** `936d0d226` adds `TestNoInlineVectorColumnVocabulary`, which rejects the
  lab's inline `q_%d_vec` in `engine/qdrant/chunkstore.go:144,159,174`.
- **Constructor and event changes:** `NewIngestor` loses `supportedTypes` (`0cef432bd`) and gains `tier`
  (`5527c26dd`); `BuildIngestLog` takes a scope (`4ac51b18d`); terminal events gain `error_code` (`de7d6bcc4`);
  `d58a5b529` tier-aware task queue (lab fork enrichment publishes on `common.TaskSubject`).
- **rf-chat behaviour changes** (P-RFCHAT): `2205244c4` owner-filtered session list/get/delete and "use" check on
  create; `ddcbf4d95` thinking off by default on `/chats/{id}/completions`; `aa97649ef` token budget for retrieved
  passages; `085dc5e88` REST errors carry wrapped error text; `dc27e15cf`/`3b0e4d04e` API keys capped at 16 per
  tenant, list/delete per user; `915373e68` batched dataset authorization, colliding with lab RC-174/175 edits.
- **Model failover** (`5a6266f81` cluster): rewrites model resolution in five lab-edited files; in
  `retrieval_nlp.go` the lab's fork guard (`forkprofile.Scope`, `searchFork`) must stay ahead of the new failover.

## P-SYNC (ABSORB)

- No upstream commit changes the RC-68 defect (`CompleteSyncTask` window advance), on either tree.
- Merge cost: `5d008556d` (credential encryption, migration) and the dataset-versioning and synced-document commits
  (`4572889e8`, `a4b05638c`, `5ee1ed2eb`, `8d301ed26`) do not apply textually onto the lab's rewritten
  `sync_document.go` (publish/commit closures, `content_hash` last, rebase invariant L32); they are re-seated by hand
  at the merge. None reaches the fork path, which the syncer refuses today (`forkrun/admit.go:23-27`).

## Register rows (`u6_register.jsonl`)

- **D candidates (recorded, not applied):**
  - RC-157: `753c8f94e` deletes its only caller; the lab fix `9e7a1818b` stays harmless in the DAO.
  - RC-199: the commit half of the deadlock pair disappears with `753c8f94e`; Go has no dedup half.
  - RC-288: Go `newAFileFromKB`/`ensureKBFolder` never dedupe, on either tree.
- **Merge-time guard:** RC-325. The lab's `addFileFromKB` runs File + mapping in one transaction under
  `dao.LockParentFolder` (`service/document/document_upload.go:337`); `origin/main` has no transaction and no
  `LockParentFolder`. The merge conflicts there and must keep the lab guard (needs a pin that survives the merge).
- **Defect unchanged upstream (lab still owns the fix):** RC-68, RC-100, RC-183, RC-349 (upstream adds a running-task
  guard, `818960c75`, but the `parser_config` read-merge-write stays unlocked), RC-104 (upstream structured progress
  does not write `progress_msg`), RC-181 (upstream fixes `min_score` for OpenSearch/openGauss only; lab Qdrant still
  ignores it, `engine/qdrant/chunkstore_search.go:115-116`).
- **No bearing:** RC-99, RC-122, RC-322, RC-331, RC-334, RC-339, RC-341. RC-140: upstream gives upstream-profile
  datasets a Go Mistral-OCR PDF route (`e021c2eb4`); the Python defect matters only if P-PARSERS lifts the fork refusal.
- Vendored-only rows (RC-57, 101, 106, 124, 130, 259, 294, 301, 311, 319, 336, 337, 344, 348, 351 partly): no upstream
  counterpart; unchanged by this report.

## Method and coverage

- `map_units.py` assigns every changed file to one explorer unit (residual 0; 2 pathless commits listed) and computes
  package read sets in code. `prep_batches.py` settles 135 test/doc-only or package-less rows in code; 8 sonnet
  explorers read 463 rows (`BRIEF.md`, `batches/`, `out_*.jsonl`); one read the register rows (`BRIEF_U6.md`).
  `merge.py` checks the exact (unit, sha) set (598 = 598, 0 errors) and assigns verdicts by rule.

## Caveats

- **The rule is coarse.** One "replaces" row anywhere in a package's read set makes it WAIT/ADOPT, and the read sets
  are broad (P-RFCHAT includes all dataset/document services). The themes above are the substance; the verdict says
  only that the package's code base will move under it.
- **Explorer depth varies.** Several explorers found lab callers with grep and `git diff --stat` rather than CodeGraph,
  and read large commits at stat plus exported-symbol level; their INFERRED statements are marked in `effect`. U1
  explorers counted `textual` on any lab-edited file of the commit, the others on unit overlap files only, so the
  textual column is not uniform (it does not affect verdicts). Eight `effect` texts exceed 300 characters.
- **The trial merge counts textual conflicts only**; semantic conflicts (signatures, schema, behaviour) are the rows
  above, not a compiled build. No merged tree was built or tested.
- `origin/main` moves daily; the figures are as of `f4ffbe063`.
