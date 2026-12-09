# U14-D sol r1 dispositions (2026-12-09, lead)

**Review:** `review_u14d_sol_r1.md` (Codex gpt-6.2-sol, range `3bc93af1a..c4374933e`; reviewer verdict APPROVE WITH
CHANGES, Codex REVISE). Each finding was re-read at the code by the lead before acting.

| # | Unit | Disposition |
|---|---|---|
| 1 | cite-check | **Fixed.** `cite_check.py` now has a bounds check: an OUTOFRANGE row, for any file whether changed or not. A by-context basename pick that is too short for the cite, when another candidate holds the line, becomes AMBIG. This exposed L21 `runner.go:535`; it now carries full paths (wp17 `c7ad78c3c`). |
| 2 | U14-D | **Fixed.** `finalizeStoppingTask` is cited `:1797-1811`; the file has 1811 lines (`1e460aeab`). |
| 3 | U14-D | **Fixed in the text; register entry owed by U14-R.** Since v1.1.0, `--migrate` runs the baseline AutoMigrate only on an unversioned database (`runner.go:104-116`, `database.go:759-763`), and the lab's fork steps add no `knowledgebase` column (`fork_steps.go:19-31`). On a versioned database a new fork column therefore needs a step in the lab migrate hook (`MigrateForkSteps` with its `ForkStepsReady` check, `internal/migration/README.md`; corrected in `0e2a67c02`, a numbered ID would collide with upstream's). L30 now says so. The behaviour changed in the merge for the lab: the pre-merge `--migrate` ran AutoMigrate every time. U14-R registers it as **RC-617**, class left open. Discriminator: (a) is the lab database versioned for `readVersion` when U13 runs `--migrate`, and (b) does the merged tree declare any fork column the lab database lacks (start with `knowledgebase.structure_published`)? Both yes: B, gating U13a; otherwise C. |
| 4 | U14-D | **Fixed.** L13 now says the sidecar never runs `handle` and builds a `TaskHandler` only for single steps (`canonical_index.py:926`). The visual graph is added as an adapter caller (`canonical_vg.py:464`). |
| 5 | U14-D | **Fixed.** L38-h now reads "every server mode but standalone refuses". |
| 6 | U14-D | **Fixed.** L34 lists the earlier returns: null name `:615-617`, field errors `:618-620`, immutable and name checks `:624-637`, `not supported yet` `:647-648`, then the registry `:655-657`. |
| 7 | cite-check | **Fixed.** L24 is added to `DEFAULT_SECTIONS`. |
| 8 | cite-check | **Fixed.** The changed filter now runs from the blame revision to the tip, not from the merge to the tip. The widened run is the U14-V input; see below. |
| 9 | U14-C | **Owed by U14-R** as a register line (C, test-only, pre-existing). `TestDeleteUserTxDefersExternalCleanupUntilCommit` (`user_delete_postcommit_test.go:53-60`) still drives `DeleteTx` inside an outer transaction, which the corrected comment says is unsupported. The comment stays. |

**Commits (wp17):** `1e460aeab` (#2-#6), `c7ad78c3c` (cites in U14-D sections found by the bounds check: L6
`document_metadata.go:878-884`, L21 full paths, L29 `update.go:741-764`).

**Cite check at `c7ad78c3c`, re-run at the final U14-D tip `0e2a67c02` with the same rows** (`inputs/u14/cite_check_{scoped,all,leftovers}_c7ad78c3c.md`):
- **Scoped.** 37 rows are SAME, but the scoped run still has the rows below.
  - **OUTOFRANGE:**
    - L24 `:859`, `:878`, `:893` are a parser limit, not doc errors. They are bare `:N` cites after
      `dataset/stub.go:44` in a sentence about `crud.go`.
    - L108 `existence_probe_test.go:450` is history: it names the pre-merge HEAD file.
  - **TOUCHED:**
    - L57 `crud.go:66` is history ("is removed").
  - **NOFILE:**
    - three cites of audit copies of vendored files (`u0b/merged`, `u0b/marked`).
  - **SHIFT:**
    - L13 `service_conf.yaml:51-53` names the running fork's file, not this tree's.
    - The vendored L18, L19 and L34 cites moved with the U0 re-vendor. They are pre-existing and outside U14-D's items.
- **All sections:** 14 SHIFT, 4 TOUCHED, 20 OUTOFRANGE and 3 AMBIG, nearly all pre-existing.
  - Vendored-file cites moved by the U0 re-vendor: L9, L18, L19, L25, L26, L31-L34, L37, L99.
  - L14's host:port strings (`:9380`, `:6333`, `:8000`, `:443`) are read as bare cites: a parser limit.
  - L36 `server.go` is ambiguous.
  - L33 `auth.py:189` resolves to the wrong file.
- **For U14-V:**
  - The widened rows outside U14-D's sections are recorded here, not fixed: pre-existing, and no U14 item.
  - U14-V's step 4 compares against `cite_check_*_0e2a67c02.md`. Any new row on a line U14-D did not touch is a
    regression.
  - The re-vendor drift (vendored cites) belongs to the next re-vendor's cite pass, named in the U14-R ledger
    checkpoint.

**Round 2:** not requested. The fixes are mechanical and each is named above. The cap leaves the record as the gate.

**After the review (advisor check, 2026-12-09):**
- `0e2a67c02`: L30 now names the lab migrate hook (see #3).
- Read at the code, with no doc change needed:
  - the L30 apology clause: `handler/chat_session.go:250-255` answers a `PrepareChatChannelCompletion` refusal with
    a JSON error, and the REST client turns that into the apology;
  - `a6ad1c9b9` is U4's callers commit (`git cat-file -t`: commit).
- **Gap binding on U14-V:** the post-review edits had no reviewer pass. They are `1e460aeab`, `c7ad78c3c`,
  `0e2a67c02` and the `cite_check.py` patch. U14-V re-reads their hunks at the code. No second round is opened.
