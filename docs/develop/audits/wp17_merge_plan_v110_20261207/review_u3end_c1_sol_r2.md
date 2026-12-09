# Review U3-end C1, round 2 of 2 (final; delta `build-wp17/u3-work/end/c1/c1_r1_to_r2.diff`, 478 lines)

Reviewer: codex gpt-6.2-sol (profile: default; Codex 0.175.0 app binary, `-s read-only`, exit 0), each finding
re-checked by the Claude reviewer against T2 = `01ed56d39` with `/usr/bin/git show` (CodeGraph/Serena not used:
they index the pre-merge tree). Worktree check after the run: `git diff --quiet 01ed56d39 -- ':!docs' ':!*.md'`
rc 0; no git write. Severities below are the Claude pass's, after verification (Codex marked 9 items CHANGE; the
Claude pass downgraded or killed those whose claim is a qualifier rather than a wrong fact).

## Question 1: round-1 findings at T2

| R1 # | Verdict | Evidence (T2) |
|---|---|---|
| 1 L34 | FIXED (residual NIT N1) | delta 230-233; validate at `document_dataset_update.go:277`, guard `:283`, registry `:650-657`; test assert `_test.go:161` |
| 2 L104 + lost pin | FIXED | lookups `document_metadata.go:69,691,741`; replace/patch via `writeDocumentMetadataStore :635`, snapshot clear-then-write `:655-678`; P-M3e absent at T2, present `72032afa8:.../existence_probe_test.go:450`; `43ee1ef65:.../document_metadata.go:623` is `writeDocumentMetadataSnapshot` |
| 3 Gate F-f | FIXED (residual NIT N2) | hook `dao/fork_steps.go:19-21`; readiness `:38-51`; refusal `cmd/ragflow_server.go:545-548` |
| 4 sequence + G1-b | FIXED | `runner.go:84-89,104-116`; `lock.go:44-58` (sqlite Transaction, mysql, postgres `pg_try_advisory_lock :161-166`) |
| 5 pin name | FIXED | `internal/migration/lock_test.go:16` |
| 5b dataset-delete order | FIXED | `dataset/crud.go:749` docs, `:769-781` tasks FOR UPDATE by id + logs, `:795` knowledgebase |
| 6 STOPPING | FIXED | sweep `fork_document.go:374,384,390-417`; `finalizeStoppingTask` skips a held lease `ingestion_service.go:1788-1801`; startup `recoverStoppingTasks :1764`; `FinalizeStoppingTask ingestion_task_service.go:1749` |
| 7 UpdateDatasetDocument purge | FIXED | `document_dataset_update.go:280-285` |
| 8 vision purge | FIXED | `forkrun/purge.go:162-179,195-199` |
| 9 startServer/test pkg | FIXED | `api/server.go:131`; `api/fork_admission_test.go:38`; post-commit version write `sync_document.go:198-206` (residual pre-existing NIT N5 on the equal-hash path) |
| 10 channel route | FIXED | `chat_channel_rest.go:63-66` path switch, POST `:76` |
| 11 retrieval empty set | FIXED | `nlp/retrieval.go:195,201-204` |
| 12 folder owner change | FIXED | `document_upload.go:317-345` (kb FOR UPDATE `:321`), Create `:418`, owner changes after commit `:349-358` |
| 13 arch_test / MigrateLegacy | FIXED | `arch_test.go:81-85` five files; `database.go:724-741` non-SQLite branch |
| 14 R09 | FIXED (residual NIT N4) | `chunkImageObjectKey :2583-2586`; edit locks `:1475-1478`, `:2142-2145`; deferred restores `:1638-1643`, `:2219-2223`; only `chunk.go` uses either lock (`git grep acquireChunk*Lock`) |
| 15 R06 | FIXED | `checkRename` call `:1100-1102`, `errRenameIndexed :1015` |
| 16 StartHeartbeat | FIXED | `bootstrap/runtime_test.go:69` |
| 17a FileOwnerUserID | FIXED | `file/access.go:30-35` |
| 17b auto-parse permission | WRONG-FIX in one clause (C1) | see C1 |
| 18 forkStepsReady | FIXED | `migration/fork_steps.go:38-47`, `dao/fork_steps.go:38-51` |
| 19 L6 qualifiers | FIXED in L6; L36 summary line keeps an overstatement (N6) | `document_metadata.go:748-752,896-898`; `metadata_lock.go:84-98`, `replacementLeaseValid :103-110` returns false with no lease |
| 20 dataset/user delete | FIXED for dataset delete; user-delete wording residual (N7, pre-existing) | `dataset/crud.go:835-849,859,878,893`; `dataset/stub.go:44`; `user_delete.go:549-566` |
| 21 ranges | FIXED | `user_delete.go:1152`; `migration/fork_steps.go` ends at 48 |
| 22 R26 | FIXED | `document_test.go:536-556` |
| 23a D3b | FIXED | `ingestion_parser_config_migration.go:348-356`, retired keys are owned keys `:229-236`, deleted `:388-393` |
| 23b R43 | FIXED for Save; compile wording residual (N3) | `dataset_artifact.go:292,299-311`; `writer.go:618-627`, `file_commit.go:873-875` |
| 23c README | FIXED | `cmd/ragflow_server.go:529-531,540-549` |

## Question 2 and residuals: findings

1. UNIT L29 auto-parse (delta 184-188). VERDICT CHANGE. REASON: "or through a share" is a path the CE checker
   never takes for a dataset: `datasetResource` sets visibility Private or Tenant only, never Shared, so only the
   dataset owner, or a tenant member of a team-permission dataset, passes `run`. EVIDENCE:
   `internal/permission/database_source.go:1002-1025` (visibility switch `:1008-1014`); `service/stub.go:87-92`;
   `policy.go:563-576` is the Shared branch, unreachable for datasets here. SCOPE: drop "or through a share" and
   qualify the member case to team-visible datasets; the L108 08e line (delta 453-454) is unaffected. VERIFIED.
   Regression (introduced by the r2 delta).
2. UNIT L108 R43 compile (delta 436-437), N3. VERDICT NIT. REASON: "one per page product" overstates: the loop
   dedupes by target key, skips products without a valid page type/slug, and `RecordPageEdit` writes nothing on an
   empty diff. EVIDENCE: `writer.go:618-627,647-672`; `file_commit.go:873-875`. SCOPE: "at most one per distinct
   page target, none for an unchanged body". VERIFIED. Regression (wording).
3. UNIT L108 R09 (delta 405-411), N4. VERDICT NIT. REASON: "the difference opens no race" holds within one process;
   both lock maps are process-local mutexes, so two API processes do not share them. This limit is not created by
   the key difference. EVIDENCE: `chunk.go:2767-2784`. SCOPE: add "within one API process". VERIFIED.
   Pre-existing runtime limit; whether the lab runs more than one API process was not established.
4. UNIT L34 (delta 230-233), N1. VERDICT NIT. REASON: an empty `chunk_method` and a disallowed method on a visual or
   presentation document are answered earlier (`not valid`, `not supported yet`), not with `unknown builtin
   parser_id`. EVIDENCE: `document_dataset_update.go:643-649` before `:655-656`. SCOPE: "a non-empty name the
   registry does not know". VERIFIED.
5. UNIT L18 Gate F-f (delta 81-83, also delta 54 "including AutoMigrate"), N2. VERDICT NIT. REASON: on SQLite the
   unversioned baseline creates tables and adds missing columns with `migrateSQLiteStore`, not AutoMigrate.
   EVIDENCE: `database.go:724-733`, `AddColumn` in `migrateSQLiteStore` (~`:878-893`). SCOPE: "the baseline
   (AutoMigrate; on SQLite `migrateSQLiteStore`)". VERIFIED. Lab runs MySQL; no operational effect.
6. UNIT L32 sync (delta 207-209), N5. VERDICT NIT. REASON: on the equal-hash path `ensureSyncDocumentPostWrite`
   can commit a rename and then fail on the file or metadata write, so that attempt changes something while the
   hash stays set; the next sync re-runs the same path, so it still converges. EVIDENCE:
   `sync_document.go:97-101,435-455`. SCOPE: the "changes nothing" clause. VERIFIED. Pre-existing (old sentence
   had the same gap).
7. UNIT L36 summary (delta 242), N6. VERDICT NIT. REASON: a changed record whose last keys are deleted takes the key
   delete and no whole-record write. EVIDENCE: `document_metadata.go:748-752,763` (`writeDocumentMetadataStore`
   skips an empty map `:636-638`). SCOPE: "writes a changed record back whole, or deletes its last keys (L6)".
   VERIFIED. Residue of r1 #19.
8. UNIT L24 user delete (delta 128), N7. VERDICT NIT. REASON: the newly widened range `:549-566` is a `DeleteChunks`
   by `kb_id` for datasets of other tenants, not a store drop, yet the sentence calls both cited ranges "drop".
   EVIDENCE: `user_delete.go:537-541` (drop), `:549-566` (DeleteChunks `:563`). SCOPE: wording of that sentence.
   VERIFIED. Pre-existing wording.

Killed: Codex's "the hook runs on every call only if execution reaches it" (an error ending `Migrate` before the
hook is the ordinary reading of "every `--migrate`"; not a wrong fact).

## Verified clean (delta citations re-opened by the Claude pass at T2)

All rows of the table above, plus: `metadata_lock.go:84-110`; `crud.go:835-893`, `dataset/stub.go:44`;
`purge.go:158-200`; `fork_document.go:370-417`; `ingestion_service.go:1760-1802`; `runner.go:76-120`;
`lock.go:15-60,155-175`; `dao/fork_steps.go:15-51`; `migration/fork_steps.go:15-48`; `cmd/ragflow_server.go:525-552`;
`database.go:715-745`; `arch_test.go:74-86`; `retrieval.go:189-206`; `document_upload.go:314-360,410-420`;
`user_delete.go:533-568,1138-1156`; `chunk.go` lines listed in #14 and `:2700-2727,2767-2799`;
`document_parse.go:999`; `access.go:19-37`; `service/stub.go:85-99`; `policy.go:530-578`; `document_ingest.go:61`;
`dataset_artifact.go:286-314`; `writer.go:608-672`; `file_commit.go:867-876`; `runtime_test.go:69`;
`ingestion_parser_config_migration.go:205-237,340-395`; `document_test.go:534-558`; `sync_document.go:90-104,185-209,425-456`;
`chat_channel_rest.go:30-78`; `document_dataset_update.go:275-286,602-606,636-660,1012-1017,1064-1108`.

## Verdict

ACCEPT-WITH-FIXES. No BLOCKER. 26 of 27 round-1 rows are FIXED; 17b is fixed in its main point but adds one wrong
clause (finding 1, CHANGE). Findings 2-8 are NITs: qualifiers, not wrong facts in the load-bearing sense. All are
text-local in the cited sentences.

## Remaining risk

- Finding 1 (L29 share path): regression introduced by this delta; a one-clause fix.
- Findings 2, 4, 5 (R43 compile count, L34 error text, SQLite baseline wording): regressions in new wording, NIT.
- Findings 3, 6, 7, 8 (process-local chunk locks, equal-hash sync, L36 summary, user-delete wording): pre-existing.
- Runtime limits confirmed, not doc defects: no RUNNING-orphan reaper (pre-existing, recorded in L24); chunk image
  and edit locks are process-local (pre-existing).

## Impact checked

Doc-only delta; impact was checked citation by citation at T2 (`git show 01ed56d39:<path>`, `git grep`), not with
CodeGraph/Serena (pre-merge index). Checked in full: all 27 round-1 rows and every path/line/symbol cited in added
delta lines (Codex and the Claude pass both). Sampled: unchanged surrounding context needed to read edited
sentences; the L108 web citations outside the delta were not re-read. No tests run.
