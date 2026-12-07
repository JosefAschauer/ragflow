# Review sol r1: register diff (RC-472 LIVE status, RC-522 to RC-533, extensions), 2026-12-06

Reviewer: codex gpt-6.2-sol (profile: default; Codex 0.174.0, read-only, exit 0, tree unchanged after the run).
Every finding below was re-checked by the lead against the cited file:line. Codex findings that did not survive
are listed under "Killed". Raw Codex output: /tmp/claude-1000/s/004976791175/scratchpad/codex_r1.out (transient).

## Impact checked
- Codex: CodeGraph in ragflow_go over dataset locking, re-parse/clear, connector starts, purge/enrichment, task
  settlement, Gemini streaming. U0 CodeGraph returned SQLITE_CANTOPEN, so RC-533 was read directly at U0 HEAD
  6e707ad8d and against the fork at de13f98db.
- Lead (direct reads): vision_lifecycle.go:135-150; document_parse.go:121-190, :416-513, :565-619, :924-984;
  forkrun/purge.go:130-161, :252-272; forkrun/enrichment.go:424-437; forkrun/runner.go:400-430;
  ingestion_task_service.go:612-626, :780-806, :995-1035, :1136-1194, :1284-1313; fork_document.go:380-404;
  google.go:565-600; factory.go:45-55; RC-119 chain (dataset.go:257, fork_routes.go:523-575, :766-770,
  update.go:634-645, dao/fork_profile.go:160-175, :240-272; grep: one production caller); dao/document.go:164-178;
  document_ingest.go:200-240; web adapter :25-32; canonical_index.py:528-535; vendored ragflow_server.py:60-70,
  document_service.py:100-112, :1070-1080, :2215-2225, task_service.py:970-1008, chunk_api.py:263-273;
  U0 think_tag.go:58-63, :165-210, :278-284, :306-312, chat_pipeline.go:5089-5095; fork dialog_service.py at
  de13f98db :4949-4957, :5030-5076; prod 00365f069 audit hunk; prod d82631d91 R3 and 3ce4ef4dd C3-F5b
  enumerations (read in full); prod 4ac209e1b task_service.py has `_stamp_fail_unless_in_flight` at :738.

## Findings

| # | UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| 1 | RC-484 ext | DEFECT | The Go sentence "`StartParseDocuments` -> `clearParseResults` always clears the stores" is false. The clear runs only when `RerunWithDelete` is set, so a non-fork run without delete (API only) enqueues with no clear. Fork datasets are covered by the runner's prior-run purge. The error comes from `r3_twin.md:191`. | document_parse.go:160-164; forkrun/runner.go:414-418 | RC-484 ext Go bullet: "clears the stores on delete=true; fork runs purge the prior run (runner.go:414-418); the non-fork no-delete path is RC-480's API-only residual" |
| 2 | RC-484 ext | DEFECT | "A dataflow re-run therefore writes beside the old chunks" states as fact what prod leaves open. R3 r2 C4 says "Whether the dataflow executor wipes first is **not read (open, Q4)**", and r3_twin item 5 keeps Q4 open. | prod d82631d91 enumeration_r3 "New consumer: C4"; r3_twin.md:201 | Qualify the sentence as Q4 open (prod) |
| 3 | RC-484 ext | DEFECT | "Its non-fork row-before-store order is RC-485 and RC-493": RC-493 is the Go fork order (stores purged before rows), the reverse. The non-fork rows-first race is RC-481's Go residual. | register RC-493 header :8768; RC-481 :8431-8434; r3_twin.md:194-198 | Fix the cross-reference |
| 4 | RC-529 | DEFECT | Wrong label and a duplicate. Prod's E6 is the **enrichment-only** document skipped by the settle (`:1838-1840`; reach SUSPECTED). The entry instead records the CANCEL + complete ingestion rows + enrichment row (`parse_stands`) shape with the `remove_document` producer, which RC-491 already holds ("CANCEL from `remove_document` with additive rows behaves the same"), with the same Go "none" (purge.go:151-160). The twin left "extend RC-491 or new" to the lead. | prod 3ce4ef4dd E6 + r2 F3 + addendum; register RC-491 :8739-8754; c3f5b_e6_f5b_twin.md:66-73 | Move the new facts (no failed cleanup needed for the `remove_document` producer; `_maybe_queue_artifact_enrichment` has no `run` re-check) into RC-491. Record the true E6 (enrichment-only) as the new item, or as an RC-491 bullet with its Go "never selected, never blocks" (twin :94-95) |
| 5 | RC-525 | DEFECT (dedupe) | Same writer as RC-99 (chunk parse stamp-then-clean, W1), plus W2. RC-99 still concludes "stuck RUNNING", which prod now confines to the no-rows cell (rows → settle DONE; stale generation → FAIL path). RC-99 stays uncorrected and contradicts RC-525. RC-491's title ("strands the document") has the same problem and is not cross-referenced. | register RC-99 :2721-2729; RC-491 :8739-8740; prod table X rows W1/W2 × I / × N / stale generation; c3f5b_e1_e5_twin.md:197 (OPEN 1 left to the lead) | Either extend RC-99 with the per-cell outcome, or keep RC-525 and add a one-line pointer in RC-99 plus the RC-491 cross-reference. State the cell conditions (complete rows, current generation) in RC-525 |
| 6 | RC-530 | DEFECT (dedupe) | The Go residual (non-fork `clearParseResults` deletes stores after `resetDocumentTasks` with no second task check; a task started elsewhere loses chunks) is the same race as RC-481's "Go residual, upstream-kind datasets: C, provisional" (rows at :465 before chunks; a task can start between the two), with a different producer (connector from another process versus `POST /ingestion/tasks`). There are two C entries for one Go race. | register RC-481 :8431-8436; document_parse.go:465, :476-495 | Keep the Python E8 as RC-530 (D). Add the connector producer as a bullet under RC-481's Go residual and point to it from RC-530 |
| 7 | RC-527 | DEFECT (low, over-claim) | "A raise leaves RUNNING with no rows": prod's binding Closure finding 1 narrows this. A raise at the strict `get_vision_generation` (:152), after the RUNNING stamp (:149) and before the row delete (:153), leaves RUNNING with old complete rows and untouched stores, which the settle turns to DONE with counters 0. | prod 3ce4ef4dd "Closure (r3)" finding 1 | Add "at or after the row delete (:153); a raise at :152 keeps the rows (settles DONE, counters 0)" |
| 8 | RC-522 | DEFECT (low, title) | The title says the legacy delete runs "only when the per-dataset delete removed nothing". The gate is the `kb_id`-scoped delete **inside the legacy collection** (`collection_name == vision_index_name(tenant_id)`), not the per-dataset collection. The body states it correctly. | vendored document_service.py:103-109 | Title wording only |
| 9 | RC-531 | NIT | (a) The Go mechanism is imprecise. For an already-STOPPED task, `markFailed` returns nil before any CAS (:617-619), and `settlePublishFailure` then sets `task.Status = FAILED` in memory and runs `advanceOpenLog` and `recordRunTerminal`. The persisted status is still not overwritten, so the conclusion holds. (b) The "Not settled" item can be closed: `ensureTerminalEvent` "inserts the terminal event only when one is not already present", under a run-row lock. (c) The RC-522 to RC-531 common facts say "fork Python, pre-existing", but RC-531 is "new with RC-472". | ingestion_task_service.go:612-626, :1024-1035, :1310-1313; diff common-facts line | Mechanism wording; close or keep the open item with the dedupe cite; common-facts carve-out |
| 10 | RC-485 ext | NIT | `document_parse.go:932` is `context.WithTimeout`; `SelectFields` is :938. The open question also depends on `chunkImageStorageKey` (:969-983), which falls back to the chunk id when `img_id` is empty. | document_parse.go:932, :938, :969-983 | Line cite; optionally name the fallback |
| 11 | RC-533 | NIT | `think_tag.go:309-310` does not credit the fork ("handles deferred markers"). The fork credits are :60-62, :187 (`NextThinkDelta` = "the fork's _think_delta_events") and :282. No cited comment names the partial-tag carry as the fork's explicitly. The title's "partial-tag carry" credit rests on :187 covering the whole function, which contains the carry (:195-204). | U0 think_tag.go:60-62, :187, :195-204, :309-310; lab_go_checks.md §3 | Replace :309-310 with :187; soften "partial-tag carry" to "the function that holds the carry" |
| 12 | RC-532 + triage line | NIT | The triage summary "(the Gemini stream repeats the answer as reasoning)" drops the entry's conditions (Thinking true; `Parts[0]` is answer text, INFERRED from the API contract). The entry body is properly qualified. | diff triage block; lab_go_checks.md §2 | Triage line wording |
| 13 | RC-472 LIVE | NIT | "They are exercised at the next parse" faithfully restates prod ("the behaviour is exercised at the next parse"). An ordinary parse does not exercise the deadlock cell (two concurrent first parses), so a reader may read it as a pending verification. | prod 00365f069 audit hunk | Optional: "exercised only when they occur" |
| 14 | RC-524 / RC-526 / RC-482 ext / RC-514 ext | NIT | Each restates prod's headline and drops a precondition prod states elsewhere: E1 needs a DONE prior and a failure after the first store delete starts; E3's double decrement needs a DONE prior and a raise between :1816 and :1823; E9 also needs the receipt to pass the row-existence check; F5b-1 "purges once re-enabled" does not hold for a `parse_stands` (IA) document (RC-491). Each matches prod's own summary sentence. | prod 3ce4ef4dd table W/X and Closure; document_service.py settle per Codex at 4ac209e1b :1907-1918 (not re-read by the lead) | Optional precondition clauses |

## Killed (Codex claim refuted or out of scope)
- RC-523 "Every re-parse goes through `PurgeDocument`" is too broad: refuted for the fork-dataset scope the sentence
  states. A fork run without delete still purges the prior run in the runner (`forkrun/runner.go:414-418`), and
  `PurgeDocument` deletes metadata (`purge.go:138-146`). Optional: add the runner cite.
- RC-529's Go "a STOPPED parse abandons them" applies only to unpublished rows. That is true (`parseOutcome` doc comment,
  enrichment.go:424-427), but the Go conclusion "none" stands, because the purge deletes all enrichment rows
  (purge.go:158-159). Not a defect.

## Verified clean
- RC-472 LIVE text against prod 00365f069 (times 18:46:19Z/18:46:30Z, `--ff-only` to 4ac209e1b, md5 = HEAD for
  task_service.py and db_utils.py, 0 ERROR in 29 logs, gate EXIT=0 with block 319 at 86, interleavings UNVERIFIED).
  RC-519 is the two-first-parses deadlock entry. RC-486 and RC-487 "live" notes: consistent.
- RC-119 Go check: the whole lock chain matches (kb row FOR UPDATE at update.go:636 inside the tx at
  fork_routes.go:523; `UpdateConfig` reads the profile FOR UPDATE at fork_profile.go:164-171/:248 and calls `apply`
  at :259; `planForkDatasetConfig` is called at fork_routes.go:544; the single production caller of
  `DatasetParserConfigBlock` is :767).
- RC-522 Go: vision_lifecycle.go:148 calls `DeleteLegacyDocumentPoints` by `doc_id` with no count gate.
- RC-526 Go: releaseDocumentCounters :570-609 locks FOR UPDATE, has an early return on zeros, and runs in one tx
  (:509-513); `clearKBChunkNumWhenRerun` :611-619 has no caller (grep); test at document_test.go:3859.
- RC-529 Go: purge.go:151-160 deletes enrichment Task rows in the ledger tx; enrichment.go:428-437 is as cited.
- RC-530 Go cite: document_parse.go:476-495 is the store-delete block after :465.
- RC-531 Go cite :1022-1034 = `settlePublishFailure`; RC-531/F5b-2 is present in live prod 4ac209e1b (task_service.py:738).
- RC-532: google.go:572-595 as described; factory.go:50-51 maps gemini to `NewGoogleModel`.
- RC-514 Go: fork_document.go:387-403 has no `d.status` predicate.
- RC-480 ext: web adapter :31 forces `delete: true` on run=1.
- RC-482 ext Go: validateTransition :782-806 allows no STOPPING/STOPPED → FAILED.
- Common facts: canonical_index.py:533 guard; vendored ragflow_server.py:66 settle root; dao/document.go:166-167
  takes the task-only branch when the `run` column is absent (lead addendum: lab query error 1054).
- RC-531 vs RC-520: distinct (a different write and trigger; the twin's dedupe holds). A new entry is correct.
- RC-523 vendored chunk_api.py:263-272: no metadata delete. RC-528 document_ingest.go:204-209, :232-237: `progress: 0`
  writes.

## Tests touched
None (docs-only diff).

## Verdict
**APPROVE WITH CHANGES.** Fix #1-#8 before commit. #1-#3 and #7 are claims beyond or against the code and records;
#4-#6 are dedupe/labelling; #8 is title wording. #9-#14 are optional.

## Lead disposition (2026-12-07)

- F1-F8 were verified against the sources and applied.
  - F1: `document_parse.go:160-164`.
  - F4: prod enumeration `:195`. E6 is the enrichment-only document. The CANCEL-with-complete-rows facts moved to
    RC-491.
  - F5: RC-99 is narrowed, and RC-525 states its conditions.
  - F6: RC-530's Go overlap is folded into RC-481's residual.
  - F7: prod Closure finding 1.
- F9-F13 were applied. F9: `:617-619` and `:1310-1313`, so the open dedupe question is closed. F11: RC-533 now cites
  only `think_tag.go:60-62` and `chat_pipeline.go:5092-5093`, because `:187` and `:282` credit the fork with other,
  correct behaviour.
- F14 (missing preconditions in RC-524, RC-526, RC-482 ext and RC-514 ext) is not applied. It goes to the next
  session as a re-read of prod's per-item preconditions.
