# U14 L-section enumeration for the WP17 merge (tree a8806fc13) — revision 3

Revision 3 (2026-12-09) applies the codex sol r1 review (`../../review_u3end_enum_sol_r1.md`, findings 6-10, 13; each
verified by the lead): R02 fact, R17 and §7 heartbeat starter, R18/R32 units to C11, R31 (d), the L6 twin and D4 to U3,
five §6 decision rows.

> **Lead rulings 2026-12-09 (PLAN §8 "U3 lead rulings") supersede the open UNIT/TARGET marks here.**
> - Corrected: R23/R24 TARGET is rebase L34 (rb:2574-2581) and L38 (rb:2891). "rb:2547 unrelated" is wrong.
> - L42 is split U3/U4; L101 is U3; R18, R31 and R32 are U3; L34 and L58 join the list.

> **Lead ruling on R43 (2026-12-09, lead-verified at `a8806fc13`): not a defect.** The three `!ee` stubs are the
> tag's, byte-identical by design (PLAN §1 rule, D1: "HEAD's `recordWikiPageCommits` keeps its own call site; it is
> not mapped onto `pageVersionRecorder`"). The lab path is wired separately:
> - `internal/server/api/server.go:224` builds `DatasetArtifactHandler` with `file.NewFileCommitService()` (non-nil);
> - Save calls `fileCommitSvc.RecordPageEdit` at `handler/dataset_artifact.go:299-310`, before the no-op seam at
>   `:313`;
> - compile calls `recordWikiPageCommits` at `knowledge_compile/writer.go:514`;
> - `router/router.go:497-503` serves the folder commit routes, and `:520` serves `/datasets/{dataset_id}/commits`.
>
> **Record for the L-section (R27/R43):** the seam call sites still call the stubs, and the lab call runs *beside* them,
> not *instead of* them as PLAN:60 words it. The comment at `router.go:534` ("enterprise-only") needs the lab note.
> **Still open:** a runtime proof of the merged binary's Save path → U13 post-deploy smoke.
>
> Owner: this enumeration is a deliverable to review (regular tier) before any rebase-doc text is written.

Read-only sweep. No file in the repository or worktree was edited. The rebase doc was extracted with `git show a8806fc13:docs/develop/go_lab_rebase_prompt.md` into the scratchpad as `rb_a88.md`; every "rb:" line number below is a line of that file.

Method: grep over `wp17_merge_plan_v110_20261207/` for U14, "Recorded for U14", "record it in", "Carried to the U3 end", "U2 done", "U0 done", RV review; full reads of the cited spans; `git ls-tree`, `git grep` and `git show a8806fc13:<path>` for code citations; a full read of handover_20261208m item 2 (lines 26-52) and handover_20261208g (lines 60-72).

Line-number caution: the main checkout `/home/jo/rf/ragflow_go/docs/develop/go_lab_rebase_prompt.md` is a different version (`--init-superuser` at 2467/2496, `enrichment_verdicts` at 3806, `migrateSchema` at 988/992). Do NOT cite it. The a8806fc13 blob has `migrateSchema`/`withMigrateLock` at rb:996, 999, 1000, 1042 (L18) and rb:2862, 2897 (L38), which is exactly what `report_layer2.md` cites.

## Headline facts

- The branch's rebase doc already carries the U0 edits (`4cb5c984b`, 75 lines; `72032afa8`, L13 note). Stale-name and invariant fixes for L5, L8, L13, L18, L19, L21, L25, L28, L33, L41 are NOT merge-commit work.
- The merged tree has NO `cmd/enrichment_verdicts.go` and no `checkEnrichmentVerdicts` (VERIFIED). rb:3821 still cites the file in L58. Merge-commit edit.
- `--init-superuser` has no flag registration left in tree .go files (VERIFIED: `git grep` finds it only in `internal/admin/bootstrap.go:201` and `bootstrap_test.go:187,410,413`). rb:2480 and rb:2511 still describe it as live. Merge-commit edit.
- PLAN §1 "L34" is a decision ID (PLAN.md:92 "L34 | Document `chunk_method` vocabulary on the upstream-profile PATCH route"; RV-4 "(§1 L34)", PLAN.md:621). It is NOT a rebase-doc L-section. rb:2547 "L34" is the pyvalue section and is unrelated. No rebase L-number is mapped to the vocabulary decision.
- Decision B (08w) conflicts with PLAN dependency rows (R30).
- **New finding (R43):** the wiki-version seams are CE stubs in the merged tree (see R43). This needs a lead decision before the L-section describes the wiki feature as kept.
- PLAN:345's 16-list omits L5, L13, L21, L28, L34(decision) and L58. U0, U2, U3 and the handovers all tell U14 to amend L5/L13/L21/L28 and L58.

## 1. Items to write (deduped; each with all sources)

Notation: "U3" = merge commit (it carries the rebase-doc text for code in that commit, PLAN:332). "U14" = later records unit. "NEW" = new L-section "v1.1.0 merge decisions" (PLAN:345).

R01 | Storage outage during a user delete no longer keeps the user row (DX-u post-commit cleanup warns). `deleteExternalData` runs after the row commit.
SOURCE: inputs/u3/lead_log.md:10-26 (C10 ruling, "Recorded behaviour change for U14", line 23); PLAN.md:716-719 (§8 U2 done).
TARGET: NEW; also L104 (rb:4486; the C10 h5 probe drop is said to be L104-consistent, lead_log:18-20).
UNIT: U3. DX-u is code in the merge (PLAN:80; C24 row PLAN:239 U3).
FACT: post-commit cleanup reports the failure; fork documents are still refused before the commit by `guardForkDocuments` (needs engine and storage). The C10 h5 probe is dropped. `TestDeleteUserStopsOnStorageCheckError` is obsolete under DX-u and is deleted in the C24 move.
CITATIONS:
- internal/service/user_delete.go:440-441 — "user row is already committed … reported as a warning" — VERIFIED
- internal/service/user_delete.go:485-486 — `store.Remove` error returned — VERIFIED
- `TestDeleteUserStopsOnStorageCheckError` / `TestDeleteUserKeepsUserWhenDatasetBucketRemovalFails` — VERIFIED ABSENT from a8806fc13 (`git grep`). The lead_log:12 HEAD cite (`admin/user_delete_test.go:352`) is not in the tree either.

R02 | Enrichment readiness is checked for every server mode (was ingestor-only at HEAD). A pending step makes standalone and `--migrate` run `Migrate`, and every other mode refuses (`a8806fc13:cmd/ragflow_server.go:540-552`). Under fork mode (the lab) standalone is refused earlier (`:529`), so only `--migrate` runs `Migrate`. `checkEnrichmentVerdicts` is no longer called.
SOURCE: PLAN.md:711-712 (§8 U2 done); inputs/u2/report_layer2.md:50-52 ("record it in L58 (U14)"); inputs/u2/report_layer6.md:53-55 (G-b, "an L58 note in U14").
TARGET: L58 (rb:3781 "An enrichment failure is classified by facts…").
UNIT: U3 (readiness is the `NeedsMigration` path, G1-a/G-a; the code is in the merge).
FACT: the readiness check happens in one place, `NeedsMigration` through `forkStepsReady`; the refusal (all modes but standalone and `--migrate`) carries the tag's text.
CITATIONS: internal/migration/runner.go:53 `func NeedsMigration` — VERIFIED. `checkEnrichmentVerdicts` — VERIFIED ABSENT.

R03 | Fork chunk PATCH carrying only `available` on a fork dataset is refused by name (DC). `SwitchChunks` still reaches the availability toggle. Deferred-refusal row.
SOURCE: inputs/u2/report_layer4a.md:71-76 ("for L-section U14 and U3 pins"); inputs/u2/report_u2_done.md:156-159 ("a deferred-refusal row for DC's available-only PATCH").
TARGET: NEW (deferred-refusal row). No existing L-section owns chunk PATCH in the rebase doc; closest UNKNOWN.
UNIT: U3 (the refusal is code in the merge; DC row PLAN:84). PLAN:345 puts only G1-c under the deferred-refusal row in U14. Conflict, see R31.
FACT: no HEAD pin covers the available-only PATCH shape. The tag's single derive path sends every edit through `derive`, so this shape fails after an embedding call (implementer inference, NOT run).
CITATIONS: not located in this sweep — UNVERIFIED.

R04 | `BatchUpdateDocumentMetadatas` counts lease refusals and read failures as `failed` and answers `CodeServerError` (tag semantics). HEAD skipped them.
SOURCE: inputs/u2/report_layer4b.md:50-53 (D-c, "U3 pin"); PLAN.md:711-716 (§8 U2 done).
TARGET: L6 (rb:277 "Document metadata writes follow the fork's lock and lease policy").
UNIT: U3 (the tag's semantics are in the merge; D-c names a U3 pin).
FACT: the fork's lease reading of L6 changes for this batch path. Companion: R22.
CITATIONS: internal/service/document/document_metadata.go:774 `func (s *DocumentService) BatchUpdateDocumentMetadatas(` — VERIFIED.

R05 | Sync insert writes its version and flush after the hash commit (the tag's order), so a failed version write is never retried.
SOURCE: inputs/u2/report_layer4b.md:55-56 (D-d, "Record it in U14").
TARGET: L32 (rb:2340 "A re-parse is admitted before anything is purged; a connector sync publishes only after its parse start passed the clear"). INFERRED: the sync publish path is L32's subject.
UNIT: U3 (the order is in the merge).
FACT: the version write is not retried after a failed flush.
CITATIONS: not located — UNVERIFIED.

R06 | `RenameDocumentForRestore` can return `errRenameIndexed` or a probe error. No CE caller; only the EE restore uses it.
SOURCE: inputs/u2/report_layer4b.md:52-54 (D-a, "Record it in L-section U14").
TARGET: NEW (no L-section names it; UNKNOWN which is closest).
UNIT: U3.
FACT: new error returns; EE-only caller.
CITATIONS: not located — UNVERIFIED.

R07 | The lab's `linkDatasetFile` records no upload version (finding, not fixed). The tag's `UploadEmptyDocument` sets a state sink it never flushes (tag behaviour, no-op in CE).
SOURCE: inputs/u2/report_layer4b.md:76-77 ("Record it in U14").
TARGET: NEW (or L48, UNKNOWN).
UNIT: U3.
CITATIONS: not located — UNVERIFIED.

R08 | Two migrate lock names do not exclude each other at cut-over; the deploy stops the app first.
SOURCE: PLAN.md:714-716 (§8 U2 done).
TARGET: L18 (rb:880; the migrate-lock text at rb:996, 999-1000 sits inside L18, which runs rb:880-1172).
UNIT: U3 (the lock names are the merge's; U3 layer 2 names the old ones as stale).
FACT: at cut-over the two names do not exclude each other; the deploy must stop the app first (deploy constraint; the L-text must say so).
CITATIONS: rb:996 (`migrateSchema` ... `withMigrateLock`), rb:999 (`migrateLockName`), rb:1000 (`withMigrateLock`) — VERIFIED in rb_a88.md. `internal/migration/lock.go:41 func withMigrationLock` — VERIFIED.

R09 | Storage lock keys differ: the store locks `bucket/chunkID`; the restore and remove lock `bucket/objectKey`. Two concurrent adds of identical content can race the restore. Only concurrent identical adds are exposed (edits are serialised per chunk).
SOURCE: inputs/u2/report_layer4a.md:75-80 ("Record it in U14").
TARGET: NEW (or chunk-store L-section; UNKNOWN).
UNIT: U3.
CITATIONS: not located — UNVERIFIED.

R10 | `InitDatasetDocs` fails with `ErrParentFolderGone` for a mapped document whose dataset folder is gone (DK lock, mapped branch). Behaviour change.
SOURCE: inputs/u3/report_layer2.md:73-76 ("Behaviour changes for U14"); PLAN.md:720-722.
TARGET: L48 (rb:3393 "Every writer of a row under a folder holds the folder's row lock and requires it"). INFERRED: the DK lock is L48's writer rule.
UNIT: U3 (guard in the merge; DK row PLAN:227 U3).
FACT: the mapped branch now fails like the create branch already did.
CITATIONS: internal/dao/file.go:531 `func (dao *FileDAO) InitDatasetDocs` — VERIFIED. internal/service/file/file_folder.go:179 is the call `return s.fileDAO.InitDatasetDocs(...)` — VERIFIED at :179 (the report cites :181). internal/dao/file_object.go:242 `ErrParentFolderGone` — VERIFIED.

R11 | Owner re-check residual: after a skipped merge, `newAFileFromDataset` still returns the `keep` it listed.
SOURCE: inputs/u3/report_layer2.md:75-76 ("Behaviour changes for U14").
TARGET: L48 (INFERRED).
UNIT: U3.
CITATIONS: not located — UNVERIFIED.

R12 | U3 layer 3 F2: user-delete release logs name the bucket and key, not the File or folder name (RC-153 pair release). The per-file name is no longer in the release logs.
SOURCE: inputs/u3/report_layer3.md:55-60 ("Behaviour change for U14").
TARGET: L51 (rb:3459 "User delete and the owner-gone repair delete rows first and then release what they named").
UNIT: U3.
CITATIONS: not located — UNVERIFIED.

R13 | U3 layer 3 F1 and U2 layer 3 item 2: the pre-stage reads fork profiles and `refuseBlockedTasks` / the links pre-read through the caller's handle, while the guard, RC-147 keys and profile gate use `dao.DB`. `EnginePurger` still writes on `dao.DB` (EE outer-tx residual; EE-only callers).
SOURCE: PLAN.md:724-727 (§8 "U3 layer 3" F1); inputs/u2/report_layer3.md:66-68 ("record it in L23 (U14)").
TARGET: L23 (rb:1252 "The fork purge").
UNIT: U3.
CITATIONS: L23 heading rb:1252 — VERIFIED. Code: UNVERIFIED.

R14 | Per-dataset pre-stage drops run on Qdrant only (Infinity routes no store by profile row, so its drops stay post-commit). A nil engine is not refused in the pre-stage; `guardForkDocuments` still refuses it when fork targets exist.
SOURCE: inputs/u2/report_layer3.md:68-71 (item 3; no "record in U14" in the report).
TARGET: L23 (INFERRED).
UNIT: U3.
CITATIONS: not located — UNVERIFIED.

R15 | Standalone (no-mode) process runs `checkForkMode`: with fork mode off and fork profiles present, it refuses to start. `ServerTypeStandalone` joins `checkForkMode`.
SOURCE: inputs/u3/report_layer6.md:141-146 ("For U14"); PLAN.md:77 (G1-c); PLAN.md:721-722 (U2 done: "ServerTypeStandalone joins checkForkMode (U3)").
TARGET: NEW (startup; no existing L-section owns the standalone process).
UNIT: U3.
CITATIONS: cmd/fork_mode.go:26 `func checkForkMode(` — VERIFIED.

R16 | CLI flags: Kingpin reads a single-dash long flag (`-fork-abstain=ab`) as `-f` (`--config`). Nine HEAD flags are gone and now fail as unknown flags: `--admin-host`, `--name`, `-p`, `--deepdoc`, `--deepdoc-inference-concurrency`, `--deepdoc-inference-cpu-cores`, `--ingestor-concurrent-workers`, `--ingestor-page-concurrency`, `--init-superuser`. Parser error texts changed; the `--fork-abstain` stderr/stdout routing did not.
SOURCE: inputs/u3/report_layer6.md:141-146 ("For U14").
TARGET: NEW (startup CLI; the `--init-superuser` part also drives R19).
UNIT: U3 (cmd code in the merge).
CITATIONS: `--init-superuser` has no flag registration in tree .go files — VERIFIED by absence (`git grep`). The other eight flags — UNVERIFIED.

R17 | Heartbeat reports from api, ingestor, syncer and chatter, including inside standalone (four reporters). In `ee`, the four call sites no longer call `StartHeartbeat`; a failed local-address lookup disables the reporter (Warn) instead of exiting.
SOURCE: inputs/u3/report_layer6.md:147-149 ("For U14"); PLAN.md:261 (C46 row: heartbeat in U3); PLAN.md:154 (D7: heartbeat reports in the lab build).
TARGET: NEW.
UNIT: U3.
FACT: lab `heartbeat_interval` is not set in `service_conf.go-lab.yaml`; default 3 s applies (report_layer6.md, same section).
CITATIONS: internal/server/bootstrap/stub.go:29 `func StartHeartbeat(` (CE stub) — VERIFIED. The lab-named starter (PLAN §9 N4) is `internal/server/bootstrap/admin_heartbeat.go:41 StartAdminHeartbeat`, called at `internal/server/api/server.go:381`, `internal/ingestion/ingestor/server.go:209`, `internal/syncer/server.go:133`, `internal/server/chatter/server.go:54` — VERIFIED (CodeGraph callers + git grep, sol r1 finding 6). The `ee` call sites are not in this tree (C7).

R18 | `migration/README.md` does not document the lab hook (fork steps through `NeedsMigration`).
SOURCE: inputs/u2/report_layer2.md:57 ("document the lab hook (U14)"); inputs/u3/report_layer2.md:82-84 ("needs the lab hook (U14)").
TARGET: NOT the rebase doc. A code-adjacent README.
UNIT: OPEN LEAD RULING (C11). The sources say U14; the write-with-code rule would put it in U3. PLAN:324 is the rebase-prompt rule, not a README rule (sol r1 finding 13).
FACT: the README still says edition-specific schema hooks stay in `internal/dao` and says nothing about the lab hook.
CITATIONS: internal/migration/README.md:35 — VERIFIED.

R19 | L33 default superuser: the rebase text describes `--init-superuser` as the path that creates the account (stale: the flag is gone), and says the stock compose runs `--init-superuser` with `env_file: .env`.
SOURCE: handover_20261208m_lab_next.md:47-48 (item 2: "the stale `--init-superuser` lines (`:2480`, `:2511`) and the removed `enrichment_verdicts.go` (`:3821`)"); lead brief (e).
TARGET: L33 (rb:2470 "The default superuser follows the fork's admin bootstrap").
UNIT: U3 (flag removal and bootstrap code are in the merge).
FACT: rb:2480 and rb:2511 describe the flag as live. Replace with the merged path. Code-side stale text in `internal/admin/bootstrap.go:201` and `bootstrap_test.go:187,410,413` (U3 cleanup).
CITATIONS: rb:2480 "…created or checked only with `--init-superuser`" — VERIFIED; rb:2511 "`--init-superuser` with `env_file: .env`" — VERIFIED; internal/admin/bootstrap.go:201 — VERIFIED; internal/admin/bootstrap_test.go:410 — VERIFIED. Compose-file claim: UNVERIFIED (the tree grep of *.yml found no `init-superuser` compose line; the compose file is not checked further — treat the "compose" half as UNKNOWN).

R20 | Tag test `TestCreateUserNickname` carries the lab's U+2018 suffix. Lab admin path writes `‘s Kingdom`. `dify_retrieval_fork_test.go` is restructured into subtests (lab file).
SOURCE: inputs/u3/report_layer5_r2.md:152-158 (Q-TN, "Record for U14"); inputs/u3/report_layer5_r3c.md:82-84 ("Record for U14"); handover_20261208m_lab_next.md:51-52 (U14 records: "TestCreateUserNickname U+2018"); handover_20261208j_lab_next.md:39-40.
TARGET: L33 (rb:2523 "`<nickname>‘s Kingdom` with U+2018, as the fork's `add_tenant_for_admin` … wrote it").
UNIT: U3 (the tag test is in the merge; Q-TN is a U3 test edit).
FACT: the tag's test expects the upstream form; the lab keeps U+2018 (production `admin/server/auth.py:312`).
CITATIONS: internal/admin/user_create_test.go:21 `func TestCreateUserNickname` — VERIFIED; :87 `tt.want+"‘s Kingdom"` (U+2018) — VERIFIED; rb:2523 — VERIFIED; internal/handler/dify_retrieval_fork_test.go — VERIFIED (exists).

R21 | Tag-file records (3b): `doc_state_test.go` (tag file) carries lab cells and `forkmodetest.Off`; `retrieval_batch_test.go` and `bootstrap/retrieval_test.go` (tag files) carry `forkmodetest.Off`.
SOURCE: inputs/u3/report_layer5_r3b.md:89-91 ("Record for U14"); handover_20261208i_lab_next.md:40-41; handover_20261208m_lab_next.md:51 ("the 3b tag-file records").
TARGET: NEW (test-harness records).
UNIT: U3.
CITATIONS: internal/ingestion/service/doc_state_test.go:93,103 `forkmodetest.Off(t)` — VERIFIED; internal/agent/tool/retrieval_batch_test.go:103 — VERIFIED; internal/server/bootstrap/retrieval_test.go:85 — VERIFIED.

R22 | Stale search (Q7): the lab's "author kept when `SearchMetadata` is stale" property no longer holds in the merged batch path. The port was judged a fake-engine artefact, not a merge regression; the test file was deleted.
SOURCE: inputs/u3/report_layer4_r1.md:88 (Q7: "accept the tag's wholesale replace (U14 record)"); :138-141 (measure first); inputs/u3/report_layer4b_r4.md:44, :69 (red, then delete the port); inputs/u3/report_layer4b_r5.md:20 (removed).
TARGET: L6 (rb:277). INFERRED.
UNIT: U3.
CITATIONS: `stale_search_metadata_test.go` — VERIFIED ABSENT from a8806fc13 (`git ls-tree`). internal/service/document/document_metadata.go:774 — VERIFIED.

R23 | RV-4 record: the tag's test passes unmodified except `:156`. The parser `chunk_method` vocabulary check moves to the tag's site and text (`unknown builtin parser_id: X`); `validDocumentChunkMethods` is deleted. The visual/presentation "not supported yet" check stays HEAD's own.
SOURCE: inputs/u3/report_layer4_r1.md:127-132 (Q3, "Record for U14: RV-4's … holds except `:156`"); PLAN.md:621 (RV-4 "(§1 L34)").
TARGET: UNKNOWN. No rebase L-section is mapped to the §1 L34 vocabulary decision. rb:2547 is pyvalue (unrelated). Lead to choose: NEW, or a named L-section.
UNIT: U3 (code in the merge; RV-4 pins are U3).
CITATIONS: parser-vocabulary code (`validDocumentChunkMethods`, `:156`) — UNVERIFIED in this sweep.

R24 | Parser option behaviour (QL34 and F-R3-3): (a) a padded known name is accepted and stored trimmed (`" book"`/`"book "` → `parser_id="book"`; trim at `service.FromRequest`, `parser_mode.go:85`); `"   "` → `unknown builtin parser_id: `. (b) On the upstream-profile PATCH, an unknown `chunk_method` no longer joins the multi-field error; the tag's own check answers it.
SOURCE: inputs/u3/report_layer4b_r5.md:25-28 ("QL34 addendum … U14 record"); inputs/u3/report_layer4b_r4.md:57; inputs/u3/report_layer4b_r3.md:76-79 (F-R3-3, "Behaviour change for U14").
TARGET: same as R23 (UNKNOWN; not rb:2547).
UNIT: U3.
CITATIONS: `parser_mode.go:85` (cited by the report) — UNVERIFIED.

R25 | File ownership on the upstream-profile routes (QA2-file, QA2-sync): (a) the file creator becomes the acting user (D8 owner = creator); a tenant owner no longer deletes a member's file through these routes. (b) A connector owner outside the tenant is refused at auto-parse (the tag's `IngestDocuments` check); the lab seeds a normal `user_tenant` row for the connector owner.
SOURCE: inputs/u3/report_layer4b_r4.md:58-62 ("U14 record" x2).
TARGET: L29 (rb:1959 "Dataset access follows the fork's rule"). INFERRED target for the file-owner part.
UNIT: U3 (D8 adopted whole, PLAN:74). The M3 part of L29 is U4 (R29).
CITATIONS: not located — UNVERIFIED.

R26 | Test helper deviation: the lab's `setupServiceTestDB` adds a per-call counter in the DSN (B1) for all 32 files; the tag's helper is unchanged in this one line. The record states the deviation and why.
SOURCE: inputs/u3/report_layer4b_r4.md:63-65 ("U14 record").
TARGET: NEW.
UNIT: U3.
CITATIONS: not located — UNVERIFIED.

R27 | Router comment: the lab comment above the wiki route registration diverges from the tag. Tag text: "Wiki page history and workspace commit routes are enterprise-only". Lab text: "Wiki page history routes are enterprise-only." The lab's text still says enterprise-only while the lab's kept CE handler serves commit routes.
SOURCE: inputs/u3/report_layer5_r3a.md:134-137 ("Record for U14"); handover_20261208m_lab_next.md:51 ("the router comment"); handover_20261208i_lab_next.md:39.
TARGET: NEW (C46 routes).
UNIT: U3 (comment and routes are in the merge; reword accepted at U3 layer 3a).
CITATIONS: internal/router/router.go:534 `// Wiki page history routes are enterprise-only.` — VERIFIED; v1.1.0:internal/router/router.go:438 (tag text) — VERIFIED; internal/router/stub.go:58-60 — VERIFIED. See R43 for whether the routes are actually served.

R28 | `ee` route collision: the kept CE commit handler may collide with the enterprise repository's own commit handler in an `ee` build.
SOURCE: inputs/u3/c46_web_design_draft.md:122-124 ("as U2's concern"); handover_20261208h_lab_next.md:58 ("cannot be shown in CE"); handover_20261208m_lab_next.md:51 ("the `ee` route collision").
TARGET: NEW.
UNIT: U3 (the kept handler is in the merge). The collision itself is UNVERIFIED (the `ee` build is not this tree's).
CITATIONS: router call site internal/router/router.go:535 `registerWikiPageVersionRoutesEE(v1)` — VERIFIED.

R29 | D8 access model: adopt the tag's whole model, except M3 and A1's `GetSession` narrowing. `AccessibleE`/`IsJoinedTenant` have five lab callers that move to the tag's checker in U4. M3 (a creator who left the tenant keeps owner access by id) keeps a lab check. RV-1/RV-2/RV-3 identity and readable-set rules are U4.
SOURCE: PLAN.md:74 (§1 D8); PLAN.md:333 (U4 row); PLAN.md:497-499 (RV review r1: M3); PLAN.md:504-520 (RV-2: "No L29 identity deviation"); PLAN.md:616-619 (RV-3: "an L29 line").
TARGET: L29 (rb:1959). SPLIT: merge carries the adopted model; U4 carries M3, the five callers and the L29 pin rewrite.
UNIT: SPLIT: U3 (adoption) and U4 (M3, five callers, RV-1..RV-3).
CITATIONS: PLAN.md:74 — VERIFIED by reading. The five caller lines (forkquery/registry.go:396, etc.) — UNVERIFIED.

R30 | Operator decision B (08w): WP17 U7 (DingTalk), U8 (Timeline), U9 (preview) move after the first score measurement. New order after U3: U4, U10, U11, U12, U13 (deploy), U14, U15, then the first measurement against `docs/develop/vision_rag_goal.md`, then U7-U9. "Record this in PLAN.md §7 and in U14's L-section when the merge commit is written."
SOURCE: handover_20261208w_lab_next.md:14-24.
TARGET: NEW (the decision record), plus PLAN.md §7 (not the rebase doc).
UNIT: U3 (the handover names the merge commit as the write point). CONFLICT: see Caveat C2.
FACT: the handover states "U13 does not depend on them (PLAN §7)". PLAN.md:342 says U13 depends on U7 and U8 (and U9 unless excluded). PLAN.md:345 says U14 depends on U7, U8, U10, U11. U15 comes after U13 (PLAN.md:343-344), so moving U7-U9 after the measurement also moves them after the freeze (INFERRED: the sequence implies it). The L-section must not state "U13 does not depend on U7-U9" until PLAN §7 is corrected.
CITATIONS: PLAN.md:342, :343, :345 — VERIFIED by reading.

R31 | Deferred-refusal rows (U14): (a) G1-c: chat channels do not start without a chatter container (no chatter service in this merge; existing channel rows untouched). (b) DC's available-only PATCH (R03). (c) The C23 consequence: a channel turn over a fork dataset is refused by name (`dao.ErrForkChat`) before `GetOrCreateForChannel` writes the session. (d) G1-c's own row: standalone is refused while fork mode is on (PLAN:77; `a8806fc13:cmd/ragflow_server.go:529-531`). Distinct from R15 (fork mode off with fork profiles present).
SOURCE: PLAN.md:345 ("Deferred-refusal row (G1-c)"); PLAN.md:482 (chatter deferred-refusal note in U14); inputs/u1/u1_lead_db_and_verification.md:42; inputs/u2/report_u2_done.md:156-158; handover_20261208j_lab_next.md:39-41 (C23 consequence); PLAN.md:145 (G1-c pin: channel turn refused before the write).
TARGET: NEW.
UNIT: CONFLICT. PLAN puts these in U14. The refusal is code in the merge (G1-c PLAN:77; C23 PLAN:238 U3), so the write-with-code rule puts the text in U3. Operator/lead choice.
CITATIONS: internal/service/chat_fork.go:69, :114 (`dao.ErrForkChat`) — VERIFIED; internal/service/chat_channel_context.go:93 — VERIFIED; internal/service/bot.go:67 — VERIFIED.

R32 | Known-red web tests: the web suite goes from HEAD 237/237 green to 32 known-red shared tests. Gate: the tree's red set stays a subset of the list. Q-3 hash pin re-anchored to v1.1.0 (`d3ec4bc3…`) and renamed; it guards "the upstream dialog is untouched".
SOURCE: inputs/u3/report_layer7_r1.md:70-77 (Q-2: "The list goes to U14"; Q-3 bullet in the same section).
TARGET: NEW.
UNIT: OPEN LEAD RULING for the record text (C11); the source says U14 (`report_layer7_r1.md:75`). The jest gate that reads the list stays U3.
FACT: the 22 tag-red tests the tree passes are not on the list; SUT-DEFECT entries go to the register.
CITATIONS: inputs/u3/web_known_red_tag_v110.txt — 32 lines — VERIFIED (`wc -l`). Path is `wp17_merge_plan_v110_20261207/inputs/u3/`.

R33 | Test-harness defect outside scope: `deepdoc/native/native_integration_test.go:585-588` discards `Decode` errors, so a missing fixture panics (`TestInferenceConcurrencyMixedStress`) instead of failing with a message. Pre-existing; no register entry.
SOURCE: inputs/u3/report_layer7_r1.md, "Outside scope" bullet ("It goes on the U14 list").
TARGET: NOT the rebase doc (U14 list only).
UNIT: U14 list.
CITATIONS: internal/deepdoc/native/native_integration_test.go:585-588 — VERIFIED (`Decode(...)` results discarded with `_`).

R34 | C46 web deviation 8 (kept verbatim from the base though they break `web/AGENTS.md`): the raw `<button>` in `version-history-item`, the hex diff colours, and the inline `onOk` and `handleClick`.
SOURCE: inputs/u3/report_c46.md:53-61 (item 8, "Recorded for U14"); handover_20261208s_lab_next.md:23-27.
TARGET: NEW.
UNIT: U3 (C46 web is in the merge; PLAN:261).
CITATIONS: web/src/pages/dataset/compilation/wiki-history/version-history-item.tsx:16 (`handleClick`), :21 (`<button`) — VERIFIED; wiki-history/wiki-version-diff-panel.tsx:20-21 (`bg-[#3BA05C]/10`, `bg-[#D8494B]/10`) — VERIFIED; wiki-history/wiki-commit-modal.tsx:31 (`onOk={() => …}`) — VERIFIED.

R35 | C46 direct import (one-line divergence): `llm-wiki-view.tsx` imports the lab-named component in place of `@/ee/pages/dataset/compilation/wiki-detail-content`, recorded against `web/AGENTS.md` "Enterprise Overlays". The overlay option was rejected. The per-call-site rule is PLAN:60-61.
SOURCE: inputs/u3/c46_web_design_draft.md:9-13 ("Record it in §7 U14's L-section"); handover_20261208s_lab_next.md:23-27; PLAN.md:60-61.
TARGET: NEW.
UNIT: U3 (the import is in the merge).
CITATIONS: web/src/pages/dataset/compilation/llm-wiki-view.tsx:23 — VERIFIED at :23 (the draft says :22). web/src/ee-stub/pages/dataset/compilation/wiki-detail-content.tsx — VERIFIED (exists).

R36 | C46 non-carries: wiki edit numbering (`b305b6561`, ee at the tag) not carried; `0976cf30e` source-read hook not carried, so `wikiPageSourceReadable` stays tag-identical and unreferenced.
SOURCE: inputs/u3/c46_web_design_draft.md:92-94, :120-123; handover_20261208s_lab_next.md:23-27.
TARGET: NEW.
UNIT: U3 (merge-commit decision; the draft's "every other web addition between HEAD and `753c8f94e^`" check is a U3 check).
CITATIONS: `wikiPageSourceReadable` — UNVERIFIED.

R37 | C46 "re-select deviation": VOID. EXCLUDED from the record.
SOURCE: inputs/u3/report_c46.md:91-92 and :164. Do NOT write this entry.

R38 | U0 "For U14" items: (a) L5 body rewrite: fork outlines go through the run's own replay (M9), not upstream's merge; (b) L13 adapter paragraph rewrite (`72032afa8` note) and decide whether the adapter stays; (c) re-check whether F-T-2 still shows, given the TOC stamp refusal; (d) coverage gaps: L21 fold order not caught (both ranges write the same outline); L28 no pin covers the region stamps of a refused body.
SOURCE: PLAN.md:692-697 (§8 U0 done, "For U14"); PLAN.md:681-682.
TARGET: L5 (rb:263), L13 (rb:438), L21 (rb:1173), L28 (rb:1814). These are NOT in the PLAN:345 16-list.
UNIT: U14 (doc-only; no code change in the merge). INFERRED: the L13 note already landed at `72032afa8`, and U0's pins are lab-only test files. If a rewrite describes merged code, it goes to U3 instead (UNKNOWN which for the L5 M9 wording).
CITATIONS: headings rb:263, 438, 1173, 1814 — VERIFIED. `72032afa8` touches only `docs/develop/go_lab_rebase_prompt.md` (4 lines) — VERIFIED via `git show --stat`.

R39 | Stale pin names in the rebase doc, to be removed by the merge: `migrateSchema`, `autoMigrateRuntimeModels`, `withMigrateLock`, `migrateLockName`, the old pin names, and P17. The layer-2 report asks for U14.
SOURCE: inputs/u3/report_layer2.md:82-84 ("go_lab_rebase_prompt.md:996-1053,2862,2897 … (U14)"); inputs/u2/report_layer2.md:17 (`autoMigrateRuntimeModels` deleted); PLAN.md:701-703 (U0: `InitDB()` loses arguments; `migrateLockName`/`withMigrateLock` gone).
TARGET: L18 (rb:996, 999, 1000, 1034 — 1042 is the `migrateSchema` mention in the L18 text; the report cites 996-1053), L38 (rb:2862, 2897; heading rb:2810).
UNIT: U3 (the names go stale when the merged code lands).
CITATIONS: rb:996, 999, 1000, 1042, 2862, 2897 — VERIFIED in rb_a88.md. The report's `996-1053, 2862, 2897` range is CORRECT for a8806fc13.

R40 | Stale `enrichment_verdicts` file citation in L58: rb:3821 cites `cmd/enrichment_verdicts.go`, which is absent from the merged tree.
SOURCE: lead brief (e); handover_20261208m_lab_next.md:47-48 ("removed `enrichment_verdicts.go` (`:3821`)").
TARGET: L58 (rb:3781).
UNIT: U3 (the file is removed by the merge).
CITATIONS: rb:3821 — VERIFIED. `git ls-tree` / `git grep checkEnrichmentVerdicts` — VERIFIED ABSENT.

R41 | Stale flag and file citations (see R19, R40). The handover's item 2 names both (08m:47-48); the router comment, `ee` collision, 3b records, U+2018 and C23 consequence are at 08m:49-52.
SOURCE: handover_20261208m_lab_next.md:45-52 (verified by full read).
UNIT: U3 for the stale citations; U14 for the records.

R42 | PLAN 16-list gaps (see Section 4): L5, L13, L21, L28, L58 (and the §1 decision L34 has no rebase section).

R43 | **Finding (not a decision record yet): the wiki-version seams are CE stubs in the merged tree.** Each seam name has exactly one definition in a8806fc13, and that definition is the `!ee` stub:
- `recordWikiPageEditVersionEE` — the only definition is `internal/handler/stub.go:146` (`//go:build !ee`, stub.go:17). Its call site is `internal/handler/dataset_artifact.go:313`. So the lab's wiki edit version recording is a no-op in this build.
- `newWikiPageVersionRecorder` — only `internal/ingestion/knowledge_compile/stub.go:29` (`!ee`); the caller is `knowledge_compile/wiki_page_version.go:49`. The recorder is a no-op.
- `registerWikiPageVersionRoutesEE` — only `internal/router/stub.go:60` (empty body); the call is `internal/router/router.go:535`.
PLAN:66 and overrides.md:35 say the lab body sits behind these seams and the call sites call the lab function instead. No lab body is in the tree under those names.
TARGET: the new L-section (the seam one-liner, Section 8). Lead must decide before the text says the wiki feature is kept.
UNIT: U3 (the call sites are in the merge). INFERRED from single-definition greps; not run. Serious: it reaches the C46 claim "kept".
CITATIONS: all four quoted lines VERIFIED by `git grep`/`git show`. Build-tag of handler/stub.go: VERIFIED (`//go:build !ee` at :17).

## 2. Items for the new L-section that are not rebase-doc text

- Register: RC-68 re-triage at U14 (C-RC68 verified: the Go premise is wrong, `v1.1.0:internal/syncer/sync_runner.go:254-271, 376-389, 178-184`; residual: a file that keeps failing fails the whole task and the connector goes to FAIL). inputs/u1/u1_lead_db_and_verification.md:35.
- Register: RC-129 re-triage (PLAN.md:467-468).
- Register: the seven post-merge checks (PLAN.md:366-367).
- U3 DONE checks carried to the U3 end (report_layer6.md:151-156): API smoke (the real admin lists api and ingestor); binary `--help` per mode and `ld.lld`; Neon r2 gaps.
- Layer 7 SUT-DEFECT list goes to the lead for register entries (report_layer7_r1.md:74-76).
- 08g items in 08m item 2 (the "partial-failure batch status check" and the "bot-history store move citation"): handover_20261208g_lab_next.md:67-70. Not rebase-doc facts yet. Partial-failure: check whether the tag pins it elsewhere; `TestBatchUpdateDocumentStatusRetainsPartialFailure` went with D8's `60d466f44`; a behaviour with no pin goes to the lead. Bot-history: the upstream commit that moved the session store (`API4Conversation` → `entity.ChatSession`) is still open. Unit: the review question, not a U3 record.

## 3. The 16 amended L-sections (PLAN.md:345): code unit

Basis: "each lands in the commit that changes its code" (PLAN:345). Evidence is PLAN §1/§7 rows, grepped with the cited code. UNKNOWN where nothing maps.

| L | Heading (rb line) | Code in U3 (merge)? | Evidence |
|---|---|---|---|
| L6 | Document metadata writes follow the fork's lock and lease policy (rb:277) | U3: batch lease/failed semantics (R04), stale-search replace (R22). The post-merge `patchDocumentMetadata` twin: U3 (pins P-L6b + D-c PASS, `report_layer4b_r6.md:91-93`; `document_metadata.go:739-747`) | PLAN:228 C13 U3; PLAN:104 P-L6b; report_layer4b.md:50-53 |
| L18 | Fork profile and fork configuration live in fork-owned tables (rb:880) | U3: start checks and migrate-lock names (R08, R39). Stale-name and `audio` invariant fixes already landed in U0 (`4cb5c984b`) | PLAN:220 U3; PLAN:106; `git show --stat 4cb5c984b` |
| L23 | The fork purge (rb:1252) | U3 (R13, R14) | report_layer3.md:66-71; PLAN.md:720-727 |
| L24 | A per-document run lease guards runs and purges (rb:1285) | U3 | PLAN:82 DZ; PLAN:234 "DZ, DL; check placement" U3 |
| L29 | Dataset access follows the fork's rule (rb:1959) | SPLIT: U3 (D8 adoption, R25); U4 (M3, five callers, R29) | PLAN:74; PLAN:333 (U4 row) |
| L32 | A re-parse is admitted before anything is purged; a connector sync publishes only after its parse start passed the clear (rb:2340) | U3: the lab's Admitters comment is re-seated in `internal/syncer/server.go` (present at :59, VERIFIED), and the sync insert order (R05) | report_layer6.md:43; `git grep Admitters` VERIFIED; report_layer4b.md:55-56 |
| L33 | The default superuser follows the fork's admin bootstrap (rb:2470) | U3: flag removal (R16), bootstrap error return (PLAN:222), R19, R20 | PLAN:222 U3 |
| L36 | Upstream v1.0.0-rc2 merge decisions (rb:2665) | U3 (INFERRED): rb:2679-2683 says upstream's "incoming values replace" and zeroing change are "not taken", which the merge changes on the metadata path (R04, R22) | rb:2679-2683 VERIFIED (text); R04/R22 |
| L37 | Fork chats run in the lab's answer workers (rb:2700) | U3: rb:2708 names `forkBody` passed to `ChatCompletions`; G1-c sets `forkBody = nil` in the channel handler (PLAN:77). Handler line `internal/handler/chat_session.go:285` `forkBody = nil` VERIFIED | rb:2708 VERIFIED; PLAN:77; R31c |
| L38 | Upstream v1.0.0-rc3 merge decisions (rb:2810) | U3: migrate hook, D2 literal (`entity` constants), backfill-marker note (report_layer2.md:56), R39 | PLAN:250 C-row D2 U3; PLAN:67 says "written to L38 in U14" (conflict, Caveat C9) |
| L42 | Upstream retrieval entries serve all-fork dataset sets through `route.Shell.Retrieve` (rb:3175) | UNKNOWN. res_G3.md:213-219 says the merged `retrieval.go:70` nlp backstop and the readable-document filter were combined (U3 code). Whether L42's own text changes is UNKNOWN | res_G3.md:213-219 (read, not verified in code); PLAN:333 (U4) |
| L48 | Every writer of a row under a folder holds the folder's row lock (rb:3393) | U3 (R10, R11) | PLAN:227 DK U3 |
| L51 | User delete and the owner-gone repair delete rows first (rb:3459) | U3 (R12; D1 commit deletion order PLAN:66; DX-u PLAN:239) | PLAN:66; PLAN:239 U3 |
| L100 | Plain chat streams parse think tags (rb:4429) | U3 (`consumeChatChannelRESTStream` RC-352 re-seat, C23) | PLAN:238 U3; PLAN:146 |
| L101 | The retrieval stream final replaces the stored turn (rb:4448) | UNKNOWN. No row maps it. The section text is about `chat_pipeline.go` `decorateStreamFinal` (rb:4448-4451), not touched by any U3 record found | rb:4448-4451 VERIFIED (text); no PLAN row |
| L104 | Existence probes fail closed; one storage probe (rb:4486) | U3 (C10 h5 drop, R01; DX-u) | lead_log.md:10-26; PLAN:225 U3 |

Result: 14 of 16 have a U3 change (L6, L18, L23, L24, L29 split with U4, L32, L33, L36 INFERRED, L37, L38, L48, L51, L100, L104). 2 are UNKNOWN: L42, L101.

## 4. Sections the PLAN:345 16-list omits but U14 sources tell U14 to amend

- L5 (rb:263), L13 (rb:438), L21 (rb:1173), L28 (rb:1814): U0 "For U14" (PLAN:681-697). Doc-only, likely U14 (R38).
- L58 (rb:3781): U2 layer 2 ("record it in L58 (U14)"), U2 layer 6 G-b (R02), the removed file (R40). Code is in the merge, so U3.
- The §1 decision "L34" (R23, R24): no rebase section is mapped. Not a rebase-doc L34.

## 5. Caveats and conflicts

- C1 (corrected): the stale-line items ARE in handover_20261208m item 2 (lines 47-48, and the U14 records at 49-52). I read them in full. This supersedes the earlier "not confirmed" note.
- C2 (decision B vs PLAN): R30 conflicts with PLAN:342 and PLAN:345.
- C3 (line numbers): the a8806fc13 `migrateSchema` lines are 996/999/1000/1042 (L18) and 2862/2897 (L38). My earlier 988/992/1034/2847/2882 came from the main checkout and are WRONG. The report_layer2 cites are right.
- C4 (c46 draft cites `llm-wiki-view.tsx:22`; actual `:23`): R35.
- C5 (report_layer2 cites `file_folder.go:181`; actual call `:179`; the body is `internal/dao/file.go:531`): R10.
- C6 (`TestDeleteUserKeepsUserWhenDatasetBucketRemovalFails`, astra A3b, is not in a8806fc13): R01.
- C7 (`ee` build not in this tree): R17 and R28 are partly UNVERIFIED.
- C8 (C46 router reword): R27. Whether the routes are served: R43.
- C9 (PLAN:67 D2 record "written to L38 in U14" vs C-row U3 at PLAN:250): L38 row.
- C10 (R31 deferred-refusal rows): PLAN says U14, code is U3. Operator/lead choice.
- C11 (added revision 3, sol r1 finding 13): R18 (`migration/README`) and R32 (known-red record text) carry a U14 assignment in their sources; the U3 move is a lead ruling, not an enumeration inference.
- Not run: no build, no test, no git write, no docker.

## 6. §1 decision rows (PLAN.md:66-92) with unit

The §1 table has no unit column. Units are taken from the §4 C-rows and §7 U-rows that cite each ID. Empty means no mapping found.

| ID | Ruling (short) | Unit | Evidence |
|---|---|---|---|
| D1 | File commits kept as lab code; call site calls the lab commit deletion, not `deleteFileCommitsEE`; user delete keeps commit order (L51) | U3 (U7-U9 for their own files) | PLAN:66; PLAN:261 (C46, U3) |
| D2 | Model-type bits: `ModelTypeScoring = 1<<10`; literal fixes | U3 | PLAN:67; PLAN:250 (C35/D2, U3); L38 record conflict (C9) |
| D3 | WPS formats: take the removal | U3 | PLAN:68; PLAN:243 (C28, U3) |
| D3b | `html4excel`, `task_page_size`: keep both, Go and web | U3 | PLAN:69; PLAN:243 (C28, U3); PLAN:261 (C46, U3) |
| D4 | `6a449a876` permission row locks | U3 (merge code accepted in layer 4a F2; the lock-set change is the record) | PLAN:70; `report_layer4a.md:32-34,91-92`; `a8806fc13:internal/service/dataset/update.go:212` |
| D5 | Report the document-graph delete CE gap upstream | Operator item, no code | PLAN:71; PLAN:749 (operator items) |
| D6 | Error-text redaction (`085dc5e88`) | U10 (per-site redaction); the masking D6 keeps is pinned in U3 | PLAN:72; PLAN:339 (U10); PLAN:707 |
| D7 | Other capabilities leaving CE: DingTalk, Timeline, preview; heartbeat kept | U7, U8, U9 (kept); heartbeat in U3 | PLAN:73; PLAN:336-338; PLAN:261 |
| D8 | Tag's access model adopted whole; M3 and `GetSession` narrowing excepted | U3 (adopt), U4 (M3, five callers) | PLAN:74; PLAN:263 (C48, U4) |
| G1-a | One idempotent lab hook (`fork steps`); readiness checks; `migrateModelTypeLayout` first | U3 | PLAN:75; PLAN:220 (C5, U3) |
| G1-b | One migrate lock in `internal/migration/lock.go` under the tag's name | U3 (INFERRED: no C-row found; PLAN:76 and A8 "applied in G1-b") | PLAN:76, :280 |
| G1-c | Standalone refused while fork mode is on; channel refusal before the session write | U3 | PLAN:77; PLAN:238 (C23, U3) |
| G1-d | `--port` never assigned in the tag's `runServer` | U11 (one-line fix) | PLAN:78; PLAN:340 (U11 row) |
| DX | Dataset-delete commit boundary: keep the lab boundary (external removals before the row transaction) | U3 | PLAN:79; PLAN:181 (G2a "as ruled"); PLAN:253 (C38, U3) |
| DY | Force-STOP during dataset delete: a fork-profile dataset gets no stop phase | U3 (INFERRED: PLAN:181 G2a "as ruled") | PLAN:81, :181 |
| DB | Title boosts: the merge keeps ^10/^5 as a pinned divergence | U3 (divergence + pin); U12 (^2/^2 after the reindex OK) | PLAN:86; PLAN:260 (C45, U3); PLAN:341 (U12) |
| DR | `removeDroppedChunks` refuses fork documents, with a pin | U3 (INFERRED: PLAN:136 pin, :181 G2a) | PLAN:87, :136, :181 |
| DV | `image2text` → `vlm`: take it | U3 (INFERRED: PLAN:156 pin, :194 "D2/DV as ruled") | PLAN:88, :156, :194 |
| DX-u | User-delete boundary: the tag's `DeleteTx` + `CleanupUserExternal` | U3 | PLAN:80; PLAN:239 (C24, U3) |
| DZ | `recoverStoppingTasks` takes the run lease or skips | U3 | PLAN:82; PLAN:234 (C19, U3) |
| DL | `leaseForkRun` takes `taskRootCtx` | U3 | PLAN:83; PLAN:234 (C19, U3) |
| DC | Chunk images and fork datasets refused in add and edit | U3 (INFERRED: no C-row found; PLAN:84 and §8 rows 1-6 "as ruled" are U3) | PLAN:84, :193 |
| DM | Chat final store: `5e69d088d` vs RC-356 | U3 (INFERRED: §8 "Rows 1-6 as ruled" at PLAN:193) | PLAN:85, :193 |
| DS | Sync name re-align (no second lock) | U3 | PLAN:89; PLAN:245 (C30, U3) |
| DA | `deleteDocRecordWithCounters` order (tag body) | U3 | PLAN:90; PLAN:227 (C12, U3) |
| DK | `ensureKBFolder` owner update in its own transaction | U3 | PLAN:91; PLAN:227 (C12, U3) |
| L34 (§1) | Document `chunk_method` vocabulary on the upstream-profile PATCH route | U3 (pins and code); RV-4 (b) sidecar run at U3 end (handover 08m:44) | PLAN:92; PLAN:621; 08m:44 |
| RV-1 | Empty `document_ids` not turned into an explicit list (readable-set check) | U4 | PLAN:526-527; PLAN:333 (U4) |
| RV-2 | Fork token branch on `api_token.user_id`, rejecting NULL or empty | U4 | PLAN:504-520; PLAN:333 (U4) |
| RV-3 | Five callers on the checker; `resolveResourceForUser` limited to dataset and document kinds | U4 | PLAN:616-617; PLAN:333 (U4) |
| RV-4 | Chunk-method vocabulary: the alias accepts `naive`; flip narrows to `knowledge_graph`/`tag` | U3 (pins); sidecar run at U3 end | PLAN:621-622; 08m:44 |

Caveat: DM, DC, DY, DR, DV and G1-b have no explicit C-row; their unit is INFERRED as marked. D4 is U3 by the layer 4a record.

## 7. Seam call sites for the "one line per call site" L-section record (PLAN:60-61, overrides.md:35)

- `dao/database.go:635` — the D1 seam inlined as `models = append(models, &entity.FileCommit{}, &entity.FileCommitItem{})` — VERIFIED (`inputs/u2/report_layer2.md:17` says "a U14 L-line").
- `dao/stub.go:109` `fileCommitDataModelsEE` — VERIFIED definition; NO call site in a8806fc13 (the inline append replaces it). The seam is unused.
- `service/stub.go:463` `deleteFileCommitsEE` — VERIFIED definition; NO call site in a8806fc13 (PLAN:66 says the lab's commit deletion is called instead).
- `handler/dataset_artifact.go:313` calls `recordWikiPageEditVersionEE` — VERIFIED call; the only definition is the `!ee` stub at `handler/stub.go:146` (R43).
- `ingestion/knowledge_compile/wiki_page_version.go:49` calls `newWikiPageVersionRecorder` — VERIFIED call; the only definition is the `!ee` stub at `knowledge_compile/stub.go:29` (R43).
- `router/router.go:535` calls `registerWikiPageVersionRoutesEE` — VERIFIED call; the only definition is the empty stub at `router/stub.go:60` (R43).
- Heartbeat: `internal/server/bootstrap/stub.go:29 StartHeartbeat` — VERIFIED (CE stub). The PLAN §9 N4 lab-named starter `bootstrap/admin_heartbeat.go:41 StartAdminHeartbeat` — VERIFIED, with 4 call sites (one line each): `server/api/server.go:381`, `ingestion/ingestor/server.go:209`, `syncer/server.go:133`, `server/chatter/server.go:54`.
- The web import at `llm-wiki-view.tsx:23` (R35) — VERIFIED.

## 8. Impact checked

Not applicable (read-only enumeration; no symbol was changed). Citations checked with `git show a8806fc13:<path>`, `git ls-tree -r`, and `git grep` against a8806fc13, and with reads of rb_a88.md.
