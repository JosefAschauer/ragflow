# U14 status sweep (read-only)

Target doc: /home/jo/rf/ragflow_go-wp17/docs/develop/go_lab_rebase_prompt.md (tip b3435a7e5). Plan: /home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/PLAN.md. Input: /tmp/claude-1000/s/922271093055/scratchpad/u14_sweep.md.

Method: section map from `grep -n "^## L"` (saved in u14_heads.txt in the same scratchpad); all `WP17|v1.1.0|U14|U3|U4|U10|U12` hits (u14_hits.txt); targeted key-phrase searches (`/usr/bin/grep`, since the shell hook rewrote plain grep); spans read with sed; code checked at the worktree tip. Searches cover the rebase doc only, not the whole repo, unless a row says otherwise.

Answer: 81 table lines (rows 1-78; row 3 is split into 3a-3d, row 58 duplicates 3a-3d, row 78 is an aggregate). LANDED 39, TODO 24, PARTIAL 8, RULED 2 (rows 34, 59), register (lead) 6 (rows 69-74), duplicate 1, aggregate 1. Most of the U3 behaviour-change, seam and deferred-refusal text is in L108. The U14 amendments still open are L5, L13, L28, L23 (nil engine), L38 (stamp, foreign-DB), L29 (F1, F2, RV-3, :2028), L18 (cut-over), the code-comment rows 61-64, and the test rows 65-67.

## Table

| # | state | evidence | remaining work |
|---|---|---|---|
| 1 | LANDED | go_lab_rebase_prompt.md:4878-4881 "## L108 — Upstream v1.1.0 merge decisions (WP17 U3, 2026-12-09)" | none |
| 2 | PARTIAL | Each listed L-section has a WP17/v1.1.0 note: L6 :293, L18 :1026, L23 :1318, L24 :1352/:1378, L29 :2055-2095, L32 :2522, L33 :2646/:2692, L34 :2753, L36 :2852/:2868, L37 :2900, L38 :3057-3093, L42 :3420, L48 :3619, L51 :3702, L58 :4062, L100 :4687, L101 :4704, L104 :4753. L5/L13/L21/L28 carry no U3 note (they are U14 items). L101 unit = U3 (PLAN.md:774). | rows 3-44 close the per-item gaps; the L42 split (PLAN.md:767) is only checked as a note, not as content |
| 3a | TODO | L5 :275-276 still reads "this section's body is stale and is rewritten in U14"; body :263-272 still says "then `SetDocumentMetadata`... through upstream's metadata path". PLAN.md:693 (rewrite) and :789-791 (moves to U3 if it describes merged code). | rewrite L5 body (M9 replay), remove the stale note |
| 3b | TODO | L13 :489 "U14 rewrites this paragraph and decides whether the adapter is still needed." PLAN.md:694-695 (rewrite the adapter paragraph, `72032afa8`). | rewrite the adapter paragraph and decide the adapter |
| 3c | PARTIAL | L21 :1236-1237 records the coverage gap ("writes the same outline from both ranges, so a reversed fold is not caught: coverage gap"), written as a U0 aside. PLAN.md:696-697. | move or confirm the gap wording as the U14 amendment |
| 3d | TODO | L28 :1987 "stamp refusal above, is re-checked in U14." No text on region stamps of a refused body (L28 :1963-1966 covers the stamps, with no coverage gap line). PLAN.md:697. | re-check F-T-2 and add the region-stamp coverage gap |
| 4 | LANDED (U14 check open) | L108 (a)-(d) at go_lab_rebase_prompt.md:5019-5025. Ruling: PLAN.md:759 (U3 writes, U14 checks). Cite drift: L108 (d) cites `cmd/ragflow_server.go:544-546`; at the tip the standalone `if` is at :543 and `return` at :544. PLAN.md:759 cites :529-531 (pre-merge). | U14 check: confirm the cites and the C23 `dao.ErrForkChat` wording |
| 5 | LANDED | L108 (d) :5024-5025 "the standalone process is refused under fork mode"; R15 :4982-4984 is the separate checkForkMode row | fix the cite as in row 4 |
| 6 | LANDED | L108 (a) :5020-5021 "chat channels do not start without a chatter process" | none |
| 7 | LANDED | L108 (c) :5023 "a channel turn over fork-profile datasets is refused by name before the channel session is written (L37)" | none |
| 8 | LANDED | L108 (b) :5022; R03 :4962-4963 "A PATCH carrying only `available` is refused too" | none |
| 9 | PARTIAL | L108 R30 :5114-5116 records order and "U13, U13a and U14 do not depend on U7-U9". PLAN.md:752 "Decision B (08w) in §7" exists. The U14 row (PLAN.md:345) and the §7 U13 row (PLAN.md:342) were not confirmed as updated. | confirm PLAN §7 rows 342/345 |
| 10 | LANDED | seams list go_lab_rebase_prompt.md:5027-5045, one line per call site (router :5029, handler :5031, recorder :5034, dao stub :5039, service stub :5042, bootstrap :5043) | none |
| 11 | TODO | No "foreign" database-limit text in L38 (doc search; D2 text is at :3057-3060 with no limit). PLAN.md:67 says "written to L38 in U14". | write the foreign-DB limit of the model-type layout migration into L38 |
| 12 | TODO | L29 (:2029-2135) has no F1/F2 or RV-3 edge text. PLAN/U4 record: review_callers_dispositions_r1.md:55 (per sweep). | add the two L29 edges and the RV-3 status line |
| 13 | TODO | No "10,000" or readable-set `IN` size text in L29 (searched). | add F1 next to the Recheck document-branch note |
| 14 | TODO | No implicitScope or count-race text in L29 (searched). | add F2 as a Low known gap |
| 15 | TODO | "4856" does not occur in the doc; no RV-3 status line in L29 (only :2077 M3 cites RV-3). | add the status line, with the tree the number refers to |
| 16 | TODO | No ":2028" history wording in the doc (searched). | fix the wording in L29 if L29 is rewritten |
| 17 | LANDED | L108 D6 :4903-4907 "sinks adopted; C1 closed at source ... C2 is an operator item. X1-X4 are registered: RC-611 closes with U10; RC-612 and RC-613 stay." | confirm the L17 line from U10 (not read) |
| 18 | LANDED | Same text as row 17, L108 :4903-4907 (PLAN.md:339 names it) | none |
| 19 | LANDED | L6 :293-299: "A read failure, a lost lease or a failed write counts the document as `failed` (:878-884, :899-905)"; L6 :300-301 notes the stale-search loss (RC-564) | none |
| 20 | LANDED | L32 :2522-2525: "so a failed version write is not retried: the next sync finds the hash equal and skips" | none |
| 21 | LANDED | L108 R06 :4967-4968: "RenameDocumentForRestore ... can answer `errRenameIndexed` or a probe error ... has no caller in this tree" | none |
| 22 | LANDED | L108 R07 :4969-4971: "linking a dataset file ... records no upload version (finding, not fixed)" | none |
| 23 | TODO | No "cut-over" or "stops the app" text in L18 (searched). Source PLAN.md:714-716 (§8 U2 done). | add the two migrate lock names note to L18 |
| 24 | LANDED | L108 R09 :4972-4974: "storeChunkImage locks `bucket/chunkID` ... removeChunkImage locks `bucket/objectKey`" | none |
| 25 | LANDED | L48 :3626-3627 "fails the call with `ErrParentFolderGone`"; L108 :5076-5078 | none |
| 26 | LANDED | L48 :3627-3628 "`newAFileFromDataset` returns the folder it chose also when the duplicate merge was skipped (`ErrDedupSkipped`)" (INFERRED match to the keep residual) | none |
| 27 | LANDED | L51 :3701-3702 "is logged with its bucket and key (not the File or folder name)" | none |
| 28 | LANDED | L23 :1386-1392: the guard reads profiles "through the caller's database"; purge writes through `dao.DB` (`EnginePurger{DB: dao.DB}`, :654). Code agrees: user_delete.go:611-613 comment, :654. PLAN F1 wording ("guard uses dao.DB") differs from the code. | none (note the PLAN F1 wording mismatch to the lead) |
| 29 | PARTIAL | L23 :1392-1396: "On qdrant every dataset's store is dropped in the pre-stage ... other engines drop after the commit (:535-539)". Missing: a nil engine is not refused in the pre-stage (no hit). | add the nil-engine sentence |
| 30 | LANDED | L108 R01 :4957-4958 "a storage outage leaves the user deleted and is reported as a warning (L24, L104)". L104 text not read. | check L104 agrees |
| 31 | LANDED | R15 :4982-4984 "the standalone process runs `checkForkMode` ... refuses to start" | none |
| 32 | LANDED | R16 :4985-4993 (nine gone flags, single-dash rule, pins cmd/fork_abstain_test.go:115-116) | none |
| 33 | LANDED | D7 :4908-4916 (heartbeat in api, ingestor, syncer, chatter; standalone runs all four) | none |
| 34 | RULED | PLAN.md:763 "R18 (internal/migration/README.md:35): U3". README now documents the hook at internal/migration/README.md:37-41 ("migrateForkSteps", "NeedsMigration"). | none (U14 check only) |
| 35 | PARTIAL | `migrateSchema`, `withMigrateLock`, `migrateLockName`: 0 hits in the doc. `autoMigrateRuntimeModels` still at :2289 (in L30, not L18/L38; INFERRED: it is the knowledgebase column note, not a pin name). P17 wording updated at :3077. | confirm :2289 is current text, and check the other names in L18/L38 |
| 36 | LANDED | L58 :4062-4064 "every mode other than standalone ... `NeedsMigration`" and "readiness checks behind `migration.NeedsMigration`" | none |
| 37 | LANDED | No `enrichment_verdicts` text in the doc (searched); L58 :4062 cites no removed file. (INFERRED: the citation was removed.) | none |
| 38 | TODO | No stamp-unreachable-after-baseline text in L38 (:3008-3119 searched for "stamp"; none). | write the L38 record |
| 39 | LANDED | R21 :4995-4998 names doc_state_test.go:93, retrieval_batch_test.go:103, bootstrap/retrieval_test.go:85 and dify subtests :179,196,206 | none |
| 40 | LANDED | L33 :2691-2693 (U+2018 suffix; `TestCreateUserNickname`); dify subtests R21 :4998 | none |
| 41 | TODO | No second upstream test with `forkmodetest.Off` in the doc; R21 :4995-4997 lists three files only. | record Q-TT |
| 42 | PARTIAL | L6 :300-301 says "keys the search did not return are lost; no test pins the opposite" (RC-564). It does not record that the "author kept when SearchMetadata is stale" test file was deleted. | add the deleted-test record |
| 43 | LANDED | L34 :2753-2755 "`chunk_method` vocabulary ... follows upstream v1.1.0's registry (WP17 U3, PLAN §1 L34, RV-4)"; L108 :4954 | none (PLAN:621 cite not checked) |
| 44 | PARTIAL | L34 :2756-2764: padded name stored trimmed (:2758-2759) and `unknown builtin parser_id` (:2756-2757, :2764). Missing: the unknown `chunk_method` no longer joins the multi-field error (no "multi-field" hit). | add the multi-field sentence |
| 45 | LANDED | L29 :2063-2064 "owner of a file is its creator"; :2082-2088 creator-after-leaving-tenant; L108 :5075-5077 (08e D8; IngestDocuments refused at auto-parse) | none |
| 46 | LANDED | R26 :4999-5003 (`serviceTestDBSeq`, `setupServiceTestDB`) | none |
| 47 | TODO | No wiki/workspace route-comment text in the doc. Code now: internal/router/router.go:534-536 reads "Only the wiki page version routes are enterprise-only; the community build registers none here", which differs from the sweep's quoted lab text. | record the comment divergence (check the tag's comment first) |
| 48 | LANDED | R28 :5005-5006 (check enterprise commit handler on next ee merge); seam :5029-5031 | none |
| 49 | LANDED | L29 :2060-2062 "the lab takes the tag's access model"; D8 :4917-4919 | confirm the A1 `GetSession` clause at :2060-2062 (not read in full) |
| 50 | LANDED | seams :5027-5038 (wiki-version seams, `recordWikiPageEditVersionEE`, `newWikiPageVersionRecorder`, `registerWikiPageVersionRoutesEE` at :5029) | none |
| 51 | LANDED (record) | :5046-5047 "runtime proof (a Save through the deployed api) is a U13 post-deploy item". The proof itself is not run. | U13 runtime proof, result recorded by U14 |
| 52 | LANDED | D1 :4886-4887 cites `internal/dao/database.go:635` for the baseline list | none |
| 53 | LANDED | R32 :5110-5113 (HEAD 237/237 to 32 known-red; Q-3 hash re-anchored at :5112-5113) | none |
| 54 | TODO | Code still discards Decode errors: internal/deepdoc/native/native_integration_test.go:585-587 (`dlaImg, _ := Decode(...)`). No doc entry. | record or fix the test (U14 list) |
| 55 | LANDED | R34 :5007-5009 (raw `<button>`, hex colours, inline `onOk`) | none |
| 56 | LANDED | R35 :5010-5013 (`llm-wiki-view.tsx:23`) | none |
| 57 | LANDED | R36 :5014-5017 (`b305b6561`, `0976cf30e`, `wikiPageSourceReadable`) | none |
| 58 | duplicate | Same as 3a-3d | see 3a-3d |
| 59 | RULED | PLAN.md:786-791 "The 16-list": add L34 and L58 (U3); L5, L13, L21 and L28 stay U14 doc-only. L34 :2753 and :4954 and L58 :4062 landed. PLAN.md:345 text not amended. | amend PLAN:345 (lead) |
| 60 | TODO | Stale pre-merge text still present: L27 :1827 (vision purge text), L39 :3071-3074 (E0-E3 text), L41 :3376-3378 ("`SeedSystemSettings` in the unlocked tail of both modes"). L30 :2195-2197 is marked "Superseded by L42" (acceptable). L57 not read. | judge each span against the merge code |
| 61 | TODO | Code: internal/service/chunk/chunk.go:2602-2606 "Every mode holds the same per-chunk lock"; :2710-2711 "It takes the same per-chunk lock as storeChunkImage". R09 :4972-4981 says these are false. | rewrite the two comments |
| 62 | TODO | internal/server/config/ingestor_config.go:230-231 and :263-264 still name `--deepdoc-inference-concurrency` and `--deepdoc-inference-cpu-cores` (removed per R16 :4985-4991). internal/server/config/environments.go:370-405: no removed-flag text found by search (status unconfirmed). | rewrite the ingestor_config comments; confirm environments.go |
| 63 | TODO | internal/ingestion/service/ingestion_service.go:720-721 and :727-730: the "Claim the task before applying document/log side effects" paragraph appears twice. | delete the duplicate |
| 64 | TODO | internal/service/user_delete.go:149-150 still offers "a transaction handle to join a larger unit of work" in the `DeleteTx` comment. The :613-615 comment says an outer transaction is EE-only. | remove the stale sentence |
| 65 | TODO | No doc record. Not checked in code. Source: u3_diff_review_dispositions.md:44 (per sweep). | restore the external-package pin, or record the import-cycle reason |
| 66 | TODO | No doc record of the pin gaps P1, P3, P4, P5, P7 or P2's flip. Not checked in code. | write or add the pins, or record them |
| 67 | TODO | Only match: internal/forkquery/route/auth_test.go (`APITokenUser`). No MySQL-tier test with it found in *_test.go search. | add a MySQL-tier cell for the NULL scan |
| 68 | LANDED | R32 :5110-5113 (237 green to 32 known-red, named list) | none |
| 69 | register — lead | production_bug_register.md, RC-603 (not checked). | lead |
| 70 | register — lead | RC-68 entry at production_bug_register.md:2611 has no WP17/U14 note. | lead |
| 71 | register — lead | RC-129 entry at production_bug_register.md:3295 has no WP17/U14 note. PLAN.md:466-468 names RC-68 only. | lead |
| 72 | register — lead | The seven U6 rows are named at PLAN.md:369-376: RC-129, RC-397, RC-418, RC-458, RC-499, RC-501, RC-503. inputs/wp17s2_register.md holds only RC-68, RC-494, RC-122 and RC-511 (lines 4-49), so the sweep's "RC numbers are in wp17s2_register.md" is wrong. | lead |
| 73 | register — lead | PLAN.md:345 narrows RC-494. The RC-494 entry was not located (grep hits at production_bug_register.md:515, :8634, :8991 only). | lead |
| 74 | register — lead | Layer 7 SUT-DEFECT list (report_layer7_r1.md:74-76) not checked. | lead |
| 75 | TODO | No verifier run recorded in the doc or in the ledger (searched the doc; not the audits). | run rebase-invariant-verifier and record it |
| 76 | TODO | docs/develop/go_migration_execution.md: "U14" at :250, :294 and :2604; no U14 checkpoint found. | write the checkpoint |
| 77 | PARTIAL | L108 DB :4945-4951 names U12 (title boosts, reindex as the U13 runbook step). L107 :4802/:4825 records the U12 deploy. The verifier scope naming U12 is not written. | U14 record and verifier scope naming U12 |
| 78 | aggregate | Covered by rows 8 and 19-24 and 28-33 above; the layer 4a/4b and layer 3/6 notes were not re-read | see those rows |

## TODO and PARTIAL rows only

TODO: 3a, 3b, 3d, 11, 12, 13, 14, 15, 16, 23, 38, 41, 47, 54, 60, 61, 62, 63, 64, 65, 66, 67, 75, 76.

PARTIAL: 2, 3c, 4 (U14 cite check), 9, 29, 35, 42, 44, 77.

RULED (lead ruling, not a write): 34 (PLAN.md:763), 59 (PLAN.md:786-791). Row 4 ruling at PLAN.md:759.

Register (lead): 69-74.

## Conflicts for the lead

- PLAN §8 F1 says the guard and profile gate use `dao.DB`; the code comment at user_delete.go:611-613 says the profiles are read through the caller's db and only the purge uses `dao.DB`. L23 follows the code.
- L108 (d) cites cmd/ragflow_server.go:544-546; the tip has the `return` at :544 and the `if` at :543. PLAN.md:759 cites :529-531 (pre-merge).
- The sweep says the seven U6 rows are in inputs/wp17s2_register.md. They are not; they are named at PLAN.md:369-376.
