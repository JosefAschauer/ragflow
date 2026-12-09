# Review U3-end C1, round 1 (doc diff `build-wp17/u3-work/end/c1/c1_r1.diff`)

Reviewer: codex gpt-6.2-sol (profile: default; Codex 0.175.0, `-s read-only`, exit 0), each finding re-checked by the
Claude reviewer against T2 = `01ed56d39`. Status column: VERIFIED = re-opened at T2 by the Claude pass;
CODEX-ONLY = Codex read it, the Claude pass did not re-open it.
Worktree check after the run: `git diff --stat` shows only the two doc files under review (pre-existing edits); no new paths.

## Ruling checks (question 2)

No contradiction found. R43: the seam block says the `!ee` stubs stay byte-identical and the lab code runs beside them
(all seven cited stub files are identical between tag `43ee1ef65` and T2). L42: the Identity bullet is left as it was
(U4). The other three owners still classify before any model (dispositions table rows 84-86, and Codex traced them
again). L101 names `setAssistantDisplay` (`chat_session.go:1438-1440`) and `compactSessionAssistant`
(`:1477`, `:1553`, `:2111-2116`). Decision B order matches PLAN:755-756. R37 is not written.

## Findings (questions 1 and 3)

Each finding: UNIT / VERDICT / REASON / EVIDENCE (T2) / SCOPE / Status.

1. UNIT L34, diff 292-294. VERDICT CHANGE. REASON: "Fork datasets never reach this check: the route refuses them by
   name" is false. The registry check is inside `validateDatasetDocumentUpdate` (`document_dataset_update.go:604`, check
   `:638-657`), called at `:277`, and the fork refusal runs after it at `:283`. A fork document with an invalid
   `chunk_method` gets `unknown builtin parser_id`, not `ErrForkDocumentPatch`. The test citation `:160` is a comment;
   the assertion is at `:161`. EVIDENCE: `document_dataset_update.go:277-285,604,638-657`; `document_dataset_update_test.go:159-161`.
   SCOPE: the L34 sentence and the test line. Status VERIFIED.
2. UNIT L104 (amended section, retained text doc:4613-4617 and pin doc:4633). VERDICT CHANGE. REASON: the exception
   "the second lookup runs inside `SetDocumentMetadata` after `DeleteDocumentAllMetadata`" no longer describes T2.
   Replace (`writeDocumentMetadataSnapshot` via `:691-701`) and patch (`:741-765`) write through
   `writeDocumentMetadataStore` and never call `SetDocumentMetadata`. The pin `TestReplaceDocumentMetadataStopsWhenTheSecondLookupFails`
   exists at HEAD (`72032afa8:internal/service/document/existence_probe_test.go:450`) and is gone at T2. L108's
   "Lost pins" list does not record it. EVIDENCE: `document_metadata.go:635,655-702,741-765`; `git grep` at T2 finds no such test.
   SCOPE: the L104 exception bullet and pin list, and one L108 lost-pin line.
3. UNIT L18 retained bullet "Amended by Gate F-f" (doc:1033-1037). VERDICT CHANGE. REASON: "AutoMigrate adds it in both
   modes" and "`requireForkSettingsBackfill` refuses a server start" are pre-merge. At T2 `dao.InitDB` does not migrate;
   AutoMigrate runs only in the `--migrate`/standalone baseline. The check is a readiness check behind `NeedsMigration`
   (`dao/fork_steps.go:38-51`), and the start refusal is "database migration required" (`cmd/ragflow_server.go:545-548`).
   `migrateForkSettingsGeneration` now runs in the hook (`dao/fork_steps.go:19-21`). SCOPE: that bullet. Status VERIFIED.
4. UNIT L18 new text, diff 73-77 (and L108 G1-b, diff 588-589). VERDICT CHANGE. REASON: the text says `Migrate` runs "the
   baseline, the numbered steps, then the hook". The baseline runs only on an unversioned database (`runner.go:104-116`).
   The blocking 30-minute acquire and the loss watcher apply to MySQL only. Postgres fails at once on contention
   (`lock.go:164-166`) and SQLite uses one transaction. G1-b states them without a dialect. SCOPE: the sequence
   sentence and the G1-b line. Status VERIFIED.
5. UNIT L18 retained pins (doc:1064). VERDICT CHANGE. REASON: `TestMigrateLockRunsWithoutALockOffMySQL` does not exist at
   T2. The new SQLite pin is `TestMigrationLockRunsInOneTransactionOnSQLite`. EVIDENCE: `git grep` at T2. SCOPE: the
   pin list. Status VERIFIED. (Codex also flags the dataset-delete writer entry, doc:~938, as missing the ingestion-task
   locks of `crud.go:769-781` between document and knowledgebase rows. That is CODEX-ONLY; check it against the L18 order text.)
6. UNIT L24 retained, doc:1400-1409. VERDICT CHANGE. REASON: "a stop moves it to STOPPING, with no worker to finish it"
   and "a STOPPING one needs the operator recovery above" contradict the new bullet in the same section (doc:1327-1331)
   and T2. The purge sweep finalizes fork-profile STOPPING tasks under the lease every 30 s (`fork_document.go:374,384,390-417`).
   The RUNNING-orphan limit still holds. SCOPE: the STOPPING parts of that bullet (and the matching L18 "Open,
   operational" STOPPING sentence, doc:966). Status VERIFIED.
7. UNIT L24 retained, doc:1383-1385. VERDICT CHANGE. REASON: "In `UpdateDatasetDocument` such a failure comes after
   `parser_config` was saved" is stale. That route refuses a fork-profile document before any write
   (`document_dataset_update.go:280-285`), and the same section says so at doc:1346. SCOPE: that sentence. Status VERIFIED.
8. UNIT L23 retained, doc:1276. VERDICT CHANGE. REASON: "Vision points are not purged yet, because vision is refused"
   contradicts T2. The purger deletes vision points per generation (`forkrun/purge.go:162-179,195-199`). This is old
   staleness (since L27), but it sits in an amended section. SCOPE: that sentence. Status VERIFIED.
9. UNIT L32 retained, doc:2416 and doc:2519. VERDICT CHANGE. REASON: `startForkAdmission` is "called by `startServer`",
   and "Not pinned: `startServer` calling…". T2 has no `startServer`; the call is in `Run` (`internal/server/api/server.go:131`).
   The anchors line was updated to `Run` but these two were not. The pin list puts `TestForkAdmissionWiring` under `cmd`,
   but it lives at `internal/server/api/fork_admission_test.go:38`. SCOPE: the three tokens. Status VERIFIED.
   (Codex adds: the L32 "a refused or failed sync changes nothing / leaves hash NULL" rule no longer covers the new
   post-commit history calls, `sync_document.go:198-206`, which can fail after the hash commit. The new DS bullet
   says so, but the older blanket sentence remains. VERIFIED by the same reading.)
10. UNIT L37, diff 331-335. VERDICT CHANGE. REASON: "a channel turn reaches the same handler" holds only for dialog
    channels. Agent channels post to `/api/v1/agents/chat/completions` (`chat_channel_rest.go:56,63-66`). The POST itself is at `:76`,
    outside the cited `:34-65`. SCOPE: qualify the sentence and fix the range. Status VERIFIED.
11. UNIT L42, diff 443-446. VERDICT CHANGE. REASON: "an empty readable set answers an empty result" is true only when
    there are no dataset-product ids. `req.DocIDs = append(readableDocIDs, datasetProductIDs...)`, so an empty readable
    set with product ids proceeds to `Search` (`nlp/retrieval.go:196-203`). The filter also requires `len(req.KbIDs) > 0`
    (`:195`). SCOPE: that parenthesis. Status VERIFIED.
12. UNIT L48, diff 456-460. VERDICT CHANGE. REASON: "no transaction holds the knowledgebase row while it writes a folder
    row" is too broad. Only owner changes of existing folders are deferred. A missing folder is created
    (`newAFileFromKB` → `Create`, `document_upload.go:418`) inside the knowledgebase `FOR UPDATE` transaction
    (`:317-345`). SCOPE: narrow the sentence to owner changes. Status VERIFIED.
13. UNIT L38, diff 416-417. VERDICT CHANGE. REASON: "`arch_test` whitelists four lab fork files". T2 lists five:
    `forkrun/lease.go`, `forkrun/purge.go`, `forkrun/vg_lease.go`, `service/fork_document.go`, `service/fork_enrichment.go`
    (`internal/ingestion/arch_test.go:76-85`). The Unit-8 sentence "first step of `dao.MigrateLegacy`" is true only on the
    non-SQLite branch (`database.go:724-741`). SCOPE: count and dialect qualifier. Status VERIFIED.
14. UNIT L108 R09, diff 628-632. VERDICT CHANGE. REASON: "only two concurrent adds of identical content can race the
    restore" is wrong. Identical content gives the same chunk id (`common.ChunkID(docID, content)`, `chunk.go:2140`). `AddChunk`
    holds that chunk's edit lock (`:2142-2145`), and its deferred restore (`:2219-2221`) runs before the unlock. So two such
    adds serialize. The lock-key difference itself is accurate. SCOPE: drop or restate the race clause. Status VERIFIED.
15. UNIT L108 R06, diff 623-624. VERDICT NIT. REASON: `:1103-1106` misses the source. `errRenameIndexed` and the probe error
    come from `checkRename`, called at `:1100-1102` (refusal at `:1015`). SCOPE: citation. Status VERIFIED.
16. UNIT L108 D7 and seams, diff 579 and 691. VERDICT NIT. REASON: "No call site calls upstream's `bootstrap.StartHeartbeat`"
    is not quite true: a test calls it (`internal/server/bootstrap/runtime_test.go:69`). It holds for production code.
    SCOPE: say "no production call site". Status VERIFIED.
17. UNIT L29, diff 188-190. VERDICT NIT. REASON: `FileOwnerUserID` has a third case. A legacy row with neither field is
    owned by the user when user id = tenant id (`file/access.go:30-35`). SCOPE: wording. Status VERIFIED. Codex also
    disputes the auto-parse example ("a connector owner outside the tenant is refused") because `CheckDocumentWrite(…, OperationRun)`
    checks dataset `run` and the dataset owner may pass (`permission/policy.go:537-553`). Status CODEX-ONLY; check it before editing.
18. UNIT L18 new text, diff 93-95. VERDICT NIT. REASON: `forkrun.RequireEnrichmentVerdictsMigrated` is listed as coming
    "from `dao.ForkStepsReady`". It is called by `migration.forkStepsReady` itself (`internal/migration/fork_steps.go:42`).
    `dao.ForkStepsReady` holds only the two dao checks (`dao/fork_steps.go:39`). SCOPE: wording. Status VERIFIED.
19. UNIT L6, diff 9-15 (and L36 summary, diff 320-321). VERDICT CHANGE (minor). REASON: three cases fall outside "writes the
    whole record back". An unchanged record is not written (`document_metadata.go:896-898`). An all-deleted record is a key
    delete with no full write (`:748-752`). If the Kvrocks lock is unavailable, the body still runs unserialised
    (`metadata_lock.go:84-98`), although the lease check for an existing record remains. SCOPE: L6 bullet qualifiers. Status VERIFIED.
20. UNIT L24 dataset/user delete, diff 151 and 166-169. VERDICT CHANGE (minor). REASON: "External removals run before
    the row transaction" omits the post-commit vision-collection cleanup (`dataset/crud.go:835`). For user delete,
    `:549-551` only opens the per-dataset loop; the removal sits below it. SCOPE: wording and range. Status VERIFIED (crud.go:835),
    rest CODEX-ONLY.
21. UNIT L51 / L58 ranges, diff 474 and 498. VERDICT NIT. REASON: L51's `:1143-1151` stops before the Files delete at `:1152`.
    L58's `fork_steps.go:38-49` runs past the file end (`:48`). SCOPE: ranges. Status VERIFIED.
22. UNIT L108 R26, diff 650-653. VERDICT NIT. REASON: "for every test of the package" is too broad. Tests built on
    `setupConcurrentServiceTestDB` (e.g. `document_test.go:2472`) do not go through the counter. SCOPE: wording. Status VERIFIED (caller exists),
    DSN detail CODEX-ONLY.
23. Codex-only, not re-opened (each is a qualifier, not a wrong fact). D3b: the flat-key deletion skips custom pipelines and
    unsupported parser ids (`ingestion_parser_config_migration.go:344-356,383-391`). R43: Save records a commit only for a
    changed non-empty body, and compile filters its products (`dataset_artifact.go:279-313`, `writer.go:510-515,611-643`).
    `internal/migration/README.md`: a standalone start also runs the hook, so `--migrate` is not the only way to satisfy
    readiness (`cmd/ragflow_server.go:540-549`). VERDICT NIT each.

## Verified clean (sampled by the Claude pass, all at T2)

L6 metadata lines; L18 lock/runner/fork_steps lines, `cmd/ragflow_server.go:73-101,172,529-551,558,709,733-744`,
`restart_ingestor.sh:34`, `entrypoint.sh` (no migrate), `launch_backend_service.sh` gone; L23 `doc_state.go:134-147`;
L24 `crud.go:575-590,715-833,770-781`, `user_delete.go:153-272,485-486,535-551,608-654`, `ingestion_service.go:666,1764,1788-1803`,
`fork_document.go:331-343,390-417`; L29 `update.go:212,741-764`, `fork_routes.go:582`, `document_ingest.go:61`; L32
`sync_document.go:97-101,194-206,435-445`, `datasetversion/stub.go:44,69`; L33 `admin/server.go:98-100`, `docker/.env:292`,
compose `:26,41-42`, `user_create_test.go:87`; L36 `api/server.go:114,147,227,263`, `syncer/server.go:59-61`; L37
`chat_channel_context.go:85-97`, `handler/chat_session.go:250,280-286`; L38 `types.go:46-59,162`, `model_migration.go:66-67`,
`database.go:623-624,635,719,741`; L42 `dify_retrieval_handler.go:261,275-281,283,292,305`, `retrieval.go:189,299,855-858`;
L48 `document_upload.go:427-449`, `dao/file.go:588-590,663-688`; L101 `chat_session.go:1427-1456,1477,1553,2111-2116,2157`;
L108 D3b, D7, DB, seams, R03 chunk lines, R15, R16, R21 test lines, gate row 11 lines; and all 19 named pins.

## Impact checked

The diff touches only docs. The impact check was done citation by citation at T2 with `git show 01ed56d39:<path>`
and `git grep`. CodeGraph and Serena were not used because they index the pre-merge checkout, as the brief says.
Codex reports it checked every added citation in full and read all 18 amended sections for retained rules. The Claude
pass re-opened about 150 cited lines (list above) and each finding marked VERIFIED. It did not re-read the L108 web
citations (R34-R36, R32) or `enrichment_recovery_test.go:96-104`. Retained text in the amended sections was
searched for pre-merge terms (InitDB, server start, startServer, STOPPING, both modes, old paths), not read line by line.

## Verdict

ACCEPT-WITH-FIXES. No BLOCKER. The fixes are all text-local inside the amended sections. The two that change
meaning are #1 (L34 states fork documents never reach the registry check, but they do) and #2 (L104 describes a
lookup and a pin the merge removed, and the removal is not recorded as a lost pin). The retained-text group #3, #6,
#7, #8 and #9 is old text that T2 now contradicts.
