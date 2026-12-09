# U14 worklist: records and verification (2026-12-09, lead)

## Scope

> **Revised by `review_worklist_dispositions_r1.md` (sol r1). Those dispositions win where they differ from the
> text below.**

**Inputs:**
- `sweep_u14.md` (78 deferred rows);
- `status_u14.md` (each row's state at wp17 `b3435a7e5`);
- the verifier reports `verify_{a,b,c,d}_*.md` (L1-L108 against the tip, base `72032afa8`);
- PLAN §7 U14 row and §8 "U3 lead rulings".

**Trees:**
- The `go_lab_rebase_prompt.md` edits and the code comments go to worktree `ragflow_go-wp17` (branch `wp17/merge-v110`).
- The register, PLAN, ledger and handover go to the main checkout (`spike/go-qdrant-rc1`).

**Verifier (the lab's form):**
- `rebase-invariant-verifier` exists only in ragflow_p1's agents. As at D14, D15 and D16, the lab check was four read-only agents over L1-L108, writing the `verify_*` reports.
- **Result:**
  - **No behaviour regression.**
  - Two sections whose rule text the merge made false: L7 and L41.
  - One merge-introduced gap: L96 (U14-B below).
  - ANCHOR-STALE sections:
    - L17, L18, L19 (a);
    - L27, L29, L30 (b);
    - L38, L39, L40, L41, L47, L57 (c);
    - L58, L64, L71, L72, L73, L76, L79 (d).
- **Not run (read-only):** L68 `pipeline_replay.mjs`, the L77 locale jest pin, the L108 R32 red-set gate, and the `ee`-build claims.
- **L60 content** (only anchors were checked in range D): the lead checked it at `b3435a7e5`. It HOLDS.
  - `lexicalSpecVersion = "u7-lexical-2-fnv1a32"` (`internal/engine/qdrant/chunkstore_lexical.go:28`).
  - `lexicalFields` (`:43-51`) equals `InitQueryBuilder`'s queryFields: `title_tks^2`, `title_sm_tks^2`, 30, 20,
    20, 2, 1 (`internal/service/nlp/query_builder.go:79-85`).
  - The Elasticsearch default is `^10/^5` (`internal/engine/internal/esoscommon/chunkfuncs.go:73`), and
    `TestQueryBuilderFieldsPassLexicalGate` exists (`lexical_querybuilder_test.go`).
  - ANCHOR-STALE: `esoscommon/chunkfuncs.go` should read `internal/engine/internal/esoscommon/chunkfuncs.go`, and
    `bm25_service.go` should read `internal/agentic_rag/bm25_service.go` (U14-D item 17).
  - With this, U14 covers U12 at the doc level. The live qdrant integration run stays with U13.
- **Owners of the checks not run:**
  - **U13's DONE:** L68 `pipeline_replay.mjs` (the remark plugin file changed) and the R32 red-set gate (the web suite
    runs on the deploy tree).
  - **U14-D:** the L77 locale jest pin. The editor runs it in the layer-7 web set-up, or records it UNVERIFIED when
    `node_modules` is still missing (09l).
  - **Recorded UNVERIFIED in L108's U14 record:**
    - the `ee`-build claims, which can only be checked in the enterprise repository;
    - the verifiers' "not checked" items: L26 gateway text against U10, the L37 PUT caller, and L38 and L41, which
      were checked by caller listing only.

## Units

Each unit has one job, input, output and failure state.

| Unit | Job | Output | Failure state | Depends |
|---|---|---|---|---|
| U14-T | Test-only. The binding pin gaps P1-P5 and P7 (rows 66; `review_u3diff_s2_sol_r1.md:77-133`), and the RV-2 `APITokenUser` MySQL NULL cell (row 67). | One commit on `wp17/u14-tests`, worktree `ragflow_go-u14t` (brief `brief_tests_implementer.md`), report `report_tests.md`. ff-merged into `wp17/merge-v110` by the lead. | A pin cannot be made red without a production change: that item is recorded open. | — |
| U14-B | **Corrected by the lead after the class check: pre-existing, not merge-introduced.** At BASE the same join and the same separator sat in the chunker (`72032afa8:internal/ingestion/component/chunker/general_pdf_continuation.go:19`, `pdfContinuationSeparator` `:123-130`); `df95cdb6b` moved it into the parser. RC-614 is registered as C (pre-existing). U14-D adds an L96 "not covered" line. There is no fix unit and no gate. The original row follows. L96 / **RC-614** (new, B, merge-introduced). Upstream `df95cdb6b` (not in BASE) added `lyt.JoinPageContinuations` (`internal/deepdoc/parser/pdf/parser.go:635`), a fourth Go writer that joins prose. Its separator is `pageContinuationSeparator` (`layout/page_continuations.go:155-163`), not invariant 297's `wrapSeparator` (`text_layer_space.go:122`). The two differ for SA/ID-only scripts, for a CJK/Latin boundary, and after a hyphen. Reach: upstream-profile PDFs only; the lab holds no upstream-kind dataset (U13 smoke creates one). | A design (the separator, and whether the hyphen rule is kept as the fork's `_naive_vertical_merge` cross-page join does), its review, then code, pin and mutant, and the L96 text. | The design shows that the fork's cross-page join itself differs: record it as an accepted divergence in L96 instead. | — |
| U14-D | The doc edits below, in one commit on `wp17/merge-v110`. | The commit, then a sol review (regular). | A review finding beyond the cap: recorded gap. | U14-T merged first, so the L108 pin text names the new pins |
| U14-C | Code comments only (rows 61-64): `chunk.go:2602-2606` and `:2710-2711` (one per-chunk lock claim, contradicted by R09); `ingestor_config.go:230,263` and `environments.go:372-403` (removed flags); `ingestion_service.go:720-733` (duplicated paragraph); `user_delete.go:149-150` (outer-transaction sentence). | One commit on `wp17/merge-v110`. Unit tier on the touched packages; `build --go`. | A comment turns out to be correct for the code: drop the item. | — |
| U14-R | Records in the main checkout. Register: RC-603 settled as D (done in the working tree); RC-614 (U14-B); RC-615 (row 54: `native_integration_test.go:585-588` drops `Decode` errors, pre-existing, test-only, C); RC-68 and RC-129 re-triage (PLAN §8 :466-468); RC-494 narrowed; the seven U6 rows (PLAN.md:369-376: RC-129, RC-397, RC-418, RC-458, RC-499, RC-501, RC-503), each "defect at the merged tree: yes/no". PLAN: §7 U14 row DONE line, U13/U13a dependency on U14-B. Ledger checkpoint. Handover. | Commits on `spike/go-qdrant-rc1`. `git diff` of the register before staging. `AGENTS.md` stays unstaged. | A U6 row turns out to be a defect at the merged tree: class B, a unit before U13a. | U14-T, U14-D, U14-C |
| U14-V | The final check on the final tip: the verifier diff check on the sections U14-D and U14-B changed, plus the cite check script over L108 for files changed after `4d904b8ed`. | The final SHA recorded for U13a. | Red: back to the owning unit. | all |

## U14-D edit list (go_lab_rebase_prompt.md at wp17)

Line numbers are those of the `b3435a7e5` blob. Evidence is in the named report.

**Doc-only amendments owed to U14 (U0 "For U14", PLAN:692-697):**
1. **L5** (`:263-276`): rewrite the body. Fork outlines go through the run's own replay (M9), not upstream's merge. Remove the "rewritten in U14" note at `:275`. Check M9 at the code first.
2. **L13** (`:447`; `:489` "U14 rewrites this paragraph"): rewrite the adapter paragraph. The vendored tokenizer language is per context since `72032afa8` (F-Q-15). Decide whether the adapter stays (legacy-is-liability: delete the text if the adapter is dead).
3. **L21:** state the coverage gap. The fold order is not caught, because both ranges write the same outline.
4. **L28** (`:1986-1987`): re-check F-T-2 against the TOC stamp refusal, write the result, and add the gap "no pin covers the region stamps of a refused body".

**L29 (U4 carries):**

5. Add the F1 and F2 edges after the Callers bullet (`inputs/u4/review_callers_dispositions_r1.md` F1, F2).
   - **F1:** `permission.ListReadableDocumentIDs` (`internal/permission/query_scope.go:76`) builds one `IN` over every readable id of a partly readable dataset. That list goes into `Delegation.Documents` and the `Recheck` `IN`. Upstream does the same (`43ee1ef65:internal/service/nlp/retrieval.go:183`). The lab maximum is 55 documents per dataset (2026-12-09). Re-check when a lab dataset passes about 10,000 documents, or when an upstream `documentReadScope` implementation lands.
   - **F2** (Low, known gap): `implicitScope` (`internal/forkquery/route/route.go:761`) reads the readable list (`:762`) and the counts (`:769`) separately. A swap between the two reads can widen the scope to nil. `Recheck` does not re-check per-document readability (pre-existing). The optional hardening, one id-set read, is not scheduled.
6. Fix the stale present tense about `KnowledgebaseDAO.Accessible` at `:2031` and `:2036`. U4 deleted it; the rule lives in `forkquery.DatasetReadable` plus M3 (`policy.go:537-553`). Change `access.go:19-36` to `:20-38` (verify_b). This is the `:2028` history wording of 09o. L29 is rewritten here, so it is fixed too.
7. RV-3 status line: change L108 `:4920` "RV-1..RV-3 ...: owner U4" to done in U4 (`a6ad1c9b9`), with the M3 and Callers bullets of L29.

**Rule text the merge made false:**

8. **L7** `:336`: "It runs once, in `SetDocumentMetadata`". At the tip the tag's `writeDocumentMetadataStore` splits through the lab port `common.SplitCombinedMetadataValues` (`internal/service/document/document_metadata.go:640`, beside `:68`). The split is still the fork port on every path, and no path splits twice (verify_a).
9. **L41:** `SeedSystemSettings` runs only in the baseline step `MigrateLegacy` (`internal/dao/database.go:827`; an unversioned database, under the migrate lock, `internal/migration/runner.go:104-116`), not "in the unlocked tail of both modes". Rename `migrateNameColumnWidths` to `migrateColumnWidths` (`internal/dao/migration.go:166`) (verify_c).

**Records owed to U14 and still missing (status_u14 TODO/PARTIAL):**

10. **L38:** the D2 foreign-DB limit (PLAN:67). After a baseline the stamp refusal is unreachable (row 38). Fix the runner.go ranges (verify_c).
11. **L18:** the two migrate lock names do not exclude each other at cut-over; the deploy stops the app first (row 23). Change `applyDatasetParserConfig` to `ApplyDatasetParserConfig` (verify_a). Replace the stale names (row 35).
12. **L23:** the nil-engine sentence (row 29). Settle the conflict between PLAN §8 F1 and `user_delete.go:611-613`: the text follows the code.
13. **L6:** record the deleted stale-search test (row 42).
14. **L34:** the multi-field sentence (row 44).
15. **L108:**
    - Q-TT, two upstream tests run under `forkmodetest.Off` (row 41).
    - The router comment divergence (row 47; compare with the tag's comment first).
    - The deferred-refusal (d) cite: `cmd/ragflow_server.go:543-544` (row 4).
    - S2-F3: the external-package form is not restored. It would need an export shim for `newKeepFixture`, and an in-package test would make an import cycle (row 65).
    - The U14-T pins.
    - The U14 verifier record: the reports, the result above, and "covers U12" (row 77).
16. **PLAN §7** rows 342/345 against decision B (row 9). This edit goes in the main checkout, with U14-R.

**ANCHOR-STALE cites** (each report lists file:line and the correction; apply them):

17. L17 (`global.go` → `internal/engine/backends_default.go:74-87`, at `:838`, `:874` and `:898`); L19 (the `docState.apply` sentence).
18. L27 `:1860`; L30 `:2216` (`PrepareChatChannelCompletion`, `chat_channel_context.go:40`, guard `:93`) and `:2270` (`TestChannelCompletionRefusesForkChatBeforeTheSession`).
19. L39, L40, L47, L57 (the two renamed pins; `checkForkMode` also covers chatter and standalone; the moves to `internal/service`).
20. L58 (`enrichmentRulesVersion` is 5); L64 (package labels: the `TestDeleteUser*` pins are in `service`; `TestWikiGraphKeywordSearchGate` is in `service/datasetartifact`; `service.UserDeletionService`); L71-L79 (the `PER_FILE_COMMITS` entries are base entries since L105; L71 `llm_service.py:421`).
21. Row 60 (L27 `:1827`, L30 `:2197`, L39 `:3073`, L57 `:3691-3742`): judge each against the verifier's verdict, which holds the newer reading.

## Order

1. U14-T is running. Then U14-C, and only after both, U14-D:
   - U14-C's comment edits shift the lines that L108 and L51 cite.
   - L108 R09 describes the very lock comments U14-C rewrites, so the R09 sentence changes in U14-C's commit.
   - After U14-T and U14-C, run the cite-check script (every `path:line` in L108 and in the amended sections, for
     files changed after `4d904b8ed`) as an input to U14-D.
   - U14-C is proven comment-only mechanically: every changed line of its diff is a comment line.
   - The U14-D editor confirms every new cite at the code, including the L7 and L41 claims the verifiers made. Before
     writing L41, it checks whether L38 (around `:3064`) already records the baseline-only seeding.
   - U14-T's diff gets its own sol pass, and the lead re-runs its gates before the fast-forward merge. Before writing
     the RV-2 SQLite twin, the implementer checks `TestU4APIKeyWithoutUserIsUnauthenticated`
     (`internal/server/api/u4_retrieval_identity_lab_test.go`) for overlap.
   - Then U14-R.
2. U14-B has no fix unit: RC-614 is pre-existing, C (see its row). The U14-D L96 line is all it needs.
3. U14-V runs on the final tip, after every code commit.
4. Then U13a, which still waits on the operator's U10 answer.
