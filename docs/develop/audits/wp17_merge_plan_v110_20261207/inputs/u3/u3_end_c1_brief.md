# U3 end, unit C1: implementer brief (lead, 2026-12-09)

Plan: `u3_end_plan.md` rev 3, row C1 (read it, and §0). Handover: `../../../handover_20261209e_lab_next.md`.
You write doc text only. The lead re-reads every FACT you cite and stages your edits after you finish.

## 0. Hard facts (lead-verified this session)

- **Edit site:** the worktree `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, HEAD `72032afa8`, MERGE_HEAD
  `43ee1ef65`. The merge is **uncommitted**, and edits outside the conflict hunks live only in the index.
  The worktree equals **T2 = `01ed56d39b7334e0af01766ef542df646d8234e2`** (`git write-tree` checked, `git diff --quiet`
  rc 0; frozen as `refs/wp17/u3-end-code-2`).
- **Git:** you run **no git write command** in that worktree or anywhere else: no `add`, `commit`, `stash`, `reset`,
  `checkout`, `restore`, `merge`, `read-tree`, `update-ref`, no new worktree. Read-only git (`show`, `grep`, `diff`,
  `ls-tree`, `log`) is fine. Use `/usr/bin/git` and `/usr/bin/grep`: the RTK hook truncates `git log`/`grep` output.
- **Files you may change (the carry set):**
  1. `/home/jo/rf/ragflow_go-wp17/docs/develop/go_lab_rebase_prompt.md` (Edit only)
  2. `/home/jo/rf/ragflow_go-wp17/internal/migration/README.md` (Edit only; R18, line 35)
  3. `/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/u3_end_c1_dispositions.md`
     (new, in the main checkout, Write/Edit)
  Nothing else. Lead assumption on R32's "named file": the known-red list stays where it is
  (`docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/web_known_red_tag_v110.txt`, main checkout, 32
  lines); R32's record text goes into the new L-section and cites that path. Note this assumption in the dispositions file.
- **`rb:` lines:** `git diff --quiet a8806fc13 01ed56d39 -- docs/develop/go_lab_rebase_prompt.md internal/migration/README.md`
  is rc 0, so every `rb:` line in `u14_lsection_items.md` holds for the doc at T2 **before your first edit**. Your
  edits shift lines: amend by heading anchor and quoted text, never by remembered line number. Take the
  dispositions' "doc:line" from the final file.
- **Code lines do NOT all carry from `a8806fc13`:** Phase A changed 7 files (`git diff --stat a8806fc13 01ed56d39`):
  `internal/admin/bootstrap.go`, `internal/admin/bootstrap_test.go`, `internal/engine/infinity/metadata_encode_test.go`,
  `internal/ingestion/forkrun/enrichment_recovery_test.go`, `internal/router/router.go` (the `:534` comment is now
  reworded, A2 row 5), and two new lab tests `internal/service/chunk/chunk_wiki_dirty_lab_test.go`,
  `internal/service/nlp/query_builder_init_lab_test.go`. Re-read every code citation at T2
  (`git -C /home/jo/rf/ragflow_go-wp17 show 01ed56d39:<path>` or the worktree file, which equals T2).
- **CodeGraph and Serena index the main checkout (pre-merge), not the worktree.** Do not take code line numbers from them.
  Use them only for "who calls X" on symbols the merge did not change, and confirm at T2 with `git grep`.
- **Do not cite the main checkout's `docs/develop/go_lab_rebase_prompt.md`:** it is a different version.
- **Lab runtime:** nothing here builds, tests or touches a container. You run no build, test or docker command.

## 1. Authority order (when sources disagree)

1. PLAN §8 "U3 lead rulings (2026-12-09)" (`../../PLAN.md:748-819`), and the rulings boxed at the top of
   `u14_lsection_items.md` (R43 ruling, R27/R43 record).
2. `u3_end_plan.md` row C1.
3. `u14_lsection_items.md` §1/§3/§6/§7 (rev 3), whose UNIT/TARGET marks the rulings supersede:
   - R18, R31 (a)-(d) and R32 are **U3** (written now).
   - R23/R24 go to **L34** (rb:2574-2581, UpdateDocumentReq's `chunk_method` validator, "`audio` valid") **and L38**
     (rb:2891, "rc3's builtin-registry check is not taken; L34's fork value set stays": false at T2,
     `validDocumentChunkMethods` is deleted and the tag's `unknown builtin parser_id` check is at
     `internal/service/document/document_dataset_update.go:656`, lead-checked at T2).
   - **L42 is split:** U3 writes the merged-code part (`nlp/retrieval.go` backstop + readable-document filter combined,
     `res_G3.md:213-219`; `dify_retrieval_handler.go` checks `top_k` at `:267-277` before the fork switch at `:289`).
     U4 owns the Identity bullet (`AccessibleE` as the second check): leave it, say U4 in the dispositions.
   - **L101 is U3** through DM: name the store rule (`internal/service/chat_session.go:1428`), the reset (`:1453`),
     upstream's presentation copy `setAssistantDisplay` (`:1438-1440`) and the different turn-compaction path. Read
     the compaction path at T2 and describe it from the code.
   - **R43:** write the ruling, not the finding: the lab's Save path and compile path run **beside** the no-op `!ee`
     seams (not instead of them); the commit routes are served (`router.go:497-503`, `:520`); the Save path's runtime
     proof is a U13 post-deploy item.
   - **R30 (decision B):** the order is PLAN:755 ("U4, U10, U11, U12 (when its reindex is approved), U14, U13a, U13,
     U15, then the measurement, then U7-U9"), not R30's own string. U13/U13a/U14 no longer depend on U7-U9.
   - **R37 is EXCLUDED** (void deviation). Do not write it.
   - L5, L13, L21, L28 (R38) stay **U14**. Exception (the L5 condition): if L5's text describes code that the merge
     changed (the M9 replay), that part joins U3. Check it at T2 and record which way it went.
4. `../../../handover_20261208e_lab_next.md:82-102` "For U14": only the five named records (D4, L34, D8, the tag's
   `IngestDocuments` check, DK/C12-b) and the `setupServiceTestDB` record (= R26). Its "Recorded gaps" list is
   **stale** (C45-init now has A1's pin, `internal/service/nlp/query_builder_init_lab_test.go`); re-check each gap at
   T2 before writing it, and drop a gap that no longer holds.

## 2. What to write

### 2a. New section in `go_lab_rebase_prompt.md`
Append **`## L108 — Upstream v1.1.0 merge decisions (WP17 U3, 2026-12-09)`** after L107 (the last section). First read
L36, L38 and L41 (earlier merge-decision sections) and L104 for the house style: short rule statements, each with
`path:line` evidence and its source decision ID. Contents:
- The PLAN §1 decisions with a U3 unit (`u14_lsection_items.md` §6; D1, D2, D3, D3b, D4, D7 heartbeat, D8 adoption,
  G1-a..G1-c, DX, DY, DR, DV, DX-u, DZ, DL, DC, DM, DS, DA, DK, DB (^10/^5 kept, pinned by A1; U12 flips it to ^2/^2),
  L34(§1)/RV-4), one rule line each with the code citation at T2. Decisions owned elsewhere (D5 operator, D6 U10,
  G1-d U11, RV-1..RV-3 U4): one line naming the owning unit, no rule text.
- The recorded behaviour changes whose TARGET is NEW (R03, R06, R07, R09, R15, R16, R17, R21, R26, R27/R43, R28,
  R34, R35, R36 from `u3_end_a6.md` with its residual "path-selected sweep" limit) and the deferred-refusal rows R31
  (a)-(d) (R03 is R31 (b)).
- The seam one-liners of `u14_lsection_items.md` §7, one line per call site, worded per the R43 ruling.
- The 08e records (D4, D8, `IngestDocuments`, DK/C12-b; L34 goes to the L34/L38 amendments).
- Gate row 11: the `BatchUpdateDocumentStatus` partial-failure pin removal (PLAN:796-801: upstream `e4ab718ca` wrote
  it, the tag dropped it with D8's `60d466f44`; the behaviour stays: `internal/service/document/document_dataset_update.go`
  returns `CodeServerError, "partial failure: %v"` at `:95` and `:196`; say which one is the status batch path).
- R32 known-red web record (`report_layer7_r1.md:70-77` and the list path above; B6 round 2 result: red set == the
  32 lines, `u3_end_b.md`).
- R30 decision B (order as in §1 above).
- The handover extras (ids E01-E0n in the dispositions' second table):
  - E-a A3 lead overrides: the five upstream v1.0.0 flags removed by v1.1.0's kingpin parser (`u3_end_a3.md`, "Lead
    override"); with R16's list of nine removed flags. B5 (`u3_end_b.md`, B5 rows; logs
    `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/end/b5.log`) is evidence that the merged binary's modes parse.
  - E-b lost pins (`u3_end_a3.md`, "G3's lost pins"): the four UPSTREAM-SUPERSEDED tests, the
    `TestResolveSavedProviderModelConfig…` pin-coverage gap, and `TestBatchUpdateDocumentStatusRetainsPartialFailure`
    (= gate row 11).
  - E-c `TestUpdateChunkMarksWikiDirtyWhenImageRemovalFails` re-added as a lab test, and its unpinned cells
    (Available-only change, append mode, no-trigger cell with a failing removal).
  - E-d the enrichment digest re-record at version 5 (`internal/ingestion/forkrun/enrichment_recovery_test.go:96-104`)
    and its merge-back rule: at U15 the digest is recomputed from the merged files, never taken from either side.
  - E-e the r3e gate gap: a layer gate ran `forkrun` filtered (`no tests to run`) and missed the digest pin.
  - E-f RC-583 (C): the MySQL tier's 40 environmental reds (absent service, fixture, font) and the lead ruling; the
    three moved lab lock pins (`TestAddColumnAcceptsAColumnAddedAfterItsCheckOnMySQL`,
    `TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL`, `TestConcurrentUserDeletesRetryAGapDeadlockOnMySQL`)
    skip on CREATE DATABASE and have no run on the merged tree; merged `deepdoc/native` code (`dla.go` session cache,
    `ModelInput`) is exercised by no gate here, U13's PDF parse smoke covers it. Source `u3_end_b.md` "B4".
  - E-g A2: `internal/dao/stub.go:107-108` kept byte-identical to the tag's (CE stub rule), though its comment reads
    as if the lab's commit tables were absent; they are registered at `internal/dao/database.go:635`.
  - E-h C45-init pin landed in A1 (`query_builder_init_lab_test.go`; read it for the form that landed).

### 2b. Amendments to existing sections (U3 parts only)
L6, L18, L23, L24, L29 (U3 part; M3, the five callers and RV-1..RV-3 are U4), L32, L33, L34, L36, L37, L38, L42 (U3
part), L48, L51, L58, L100, L101, L104. The R-items and `u14` §3 table say what changes in each; R39 (stale pin and lock
names in L18/L38), R40 (L58 cites the removed `cmd/enrichment_verdicts.go`), R19/R20 (L33). An amendment corrects or
extends the rule text so it matches T2; it does not leave the old text with a "was" note. Where a section's whole
claim is still true at T2, write nothing and record that in the dispositions with the evidence.

**Ruling checks to carry out and record (each a row in the dispositions):**
- L42: the classify-before-model invariant at the **other three owners** that L42 names. Read L42, find the three,
  read each at T2, and state per owner whether it still holds (path:line).
- L101: `setAssistantDisplay` and the compaction path named in the text.
- L5: whether the M9 rewrite describes merged code (see §1 item 3).

### 2c. `internal/migration/README.md:35` (R18)
Add the lab hook: fork steps run through `NeedsMigration` (`internal/migration/runner.go:53`, via `forkStepsReady`;
re-read at T2). Keep the README's style.

## 3. Rules for every FACT
- Re-read it at T2 before you write it, and cite `path:line` at T2. For `rb:` lines in the dispositions, cite the
  `a8806fc13` blob line (it equals the pre-edit T2 doc).
- `u14` marks these citations UNVERIFIED or "not located": R03, R05, R06, R07, R09, R11, R12, R13, R14, R16 (eight of
  the nine flags), R19's compose half, R23, R24, R25, R26, R36 (`wikiPageSourceReadable`). Each one gets a T2
  `path:line`, or the item goes **BACK** with the reason. Do not write an unlocated FACT into the doc.
- A FACT that the code contradicts: write nothing for it; mark it BACK with both sides cited. The lead rules.
- Plain declarative text, no hedging words, no compatibility wording, no session-specific examples.

## 4. The dispositions file (write it incrementally, after each item, so a fresh implementer can resume)
`inputs/u3/u3_end_c1_dispositions.md`:
- Table 1: R01-R43, one row each, none blank. Columns: R | disposition (WRITTEN / U14 / U4 / EXCLUDED / BACK) |
  where (doc:line in the final file, or the owning unit) | T2 evidence (path:line) | note.
- Table 2: the handover extras E-a..E-h, same columns.
- Table 3: the ruling checks (L42 three owners, L101, L5).
- Table 4: the 18 amended L-sections plus L108 and the README, each with "changed" or "no change needed" and why.
- Section "Assumptions" (the R32 path) and "BACK items" (each in the shape UNIT, VERDICT, REASON, EVIDENCE, SCOPE).

## 5. Done, and your report
- `git -C /home/jo/rf/ragflow_go-wp17 diff --name-only` lists only `docs/develop/go_lab_rebase_prompt.md` and
  `internal/migration/README.md`. Quote that output.
- `git -C /home/jo/rf/ragflow_go-wp17 status --porcelain --untracked-files=all | grep '^??'` shows only
  `.codegraph/` and `.serena/`. Quote it.
- Every R and E row has a disposition. Report counts per disposition, the BACK items in full, and an
  **"Impact checked"** section (doc-only: the two diff checks above; no code symbol changed).
- Report outcome first and concisely, with claims no stronger than the evidence.
