# U14 cite check (worklist "Order" item 1): input to U14-D

The script is `cite_check.py` (read-only; it runs git in the given tree). It checks
`docs/develop/go_lab_rebase_prompt.md` at wp17 tip `3bc93af1a`, for files changed after the merge `4d904b8ed`.

```
python3 -B cite_check.py /home/jo/rf/ragflow_go-wp17 --tip 3bc93af1a                 > cite_check_scoped_3bc93af1a.md
python3 -B cite_check.py /home/jo/rf/ragflow_go-wp17 --tip 3bc93af1a --sections all  > cite_check_all_3bc93af1a.md
python3 -B cite_check.py /home/jo/rf/ragflow_go-wp17 --tip 3bc93af1a --leftovers     > cite_check_leftovers_3bc93af1a.md
```

## Method
- **What counts as a cite:** a backticked `path:line[-line][, line…]`. A code span may wrap a line; such a span is
  joined, and backticks pair per paragraph.
- **Bare `:N`:** inherits the last path cited, or named in backticks, earlier in its section.
- **Basenames:** a basename that matches several files resolves to the full path cited most recently before it,
  same section first. Those rows say "by context".
- **Skipped:** cites pinned to a revision (`<sha>:path:line`).
- **Mapping:** for a cite whose file changed after `4d904b8ed`, the base is the commit that last wrote the doc line
  (`git blame`). The cited lines are mapped from the base to the tip through `git diff -U0` hunks.
- **Verdicts:** SAME; SHIFT, with the new number; TOUCHED, when the line or a line inside the range is in a changed
  hunk.
- **`--leftovers`:** lists cite-shaped text that the table does not hold: any extension, backticked or not.
- **Scope:** the scoped run covers the sections U14-D amends (items 1-21) plus L108. The list is in the script.
- **Limit:** the script answers only "moved since the line was written". A cite that was already stale when its
  line was written belongs to the verifier's ANCHOR-STALE list (worklist items 17-21).

## Script checked against git (lead, 2026-12-09)
- **SHIFT rows:** each has the same line content at base and tip. In L108, `ingestion_service.go` 1227→1223,
  1284→1280 and 1149→1145; in L24, 1777→1773 and 1801-1816→1797-1812. All five come from U14-C's -4 in `b69712df5`.
  In L108, `fork_mode_wiring_test.go` 304→412 comes from U14-T: `71a56c403` and `c2aabebc2` are the only commits on
  that file after the merge.
- **SAME rows** in changed files are identical, for example `user_delete.go:1438-1456` (U14-C kept the line count)
  and `chunk.go:2605-2606`.
- **TOUCHED rows** sit on real hunks:
  - `chunk.go` `@@ -2709,4 +2709,4 @@` (U14-C);
  - `policy.go` `@@ -538 +538,12 @@`, from U4 M3 `a8a27c49d`, the only commit on that file after the merge.
- **Three parser defects were found and fixed** before these outputs:
  - basenames came back ambiguous, which lost the R09 block;
  - per-line backtick pairing failed on spans that wrap a line. This lost L108 `:4883`
    `internal/router/router.go:494-532` and `internal/service/nlp/query_builder.go:79-80,113-114` (U12);
  - a backticked path without a line did not seed the bare `:N` after it. This lost fourteen L24 cites of
    `internal/service/user_delete.go`, `:153-185` … `:549-566`. They were misattributed to `dataset/stub.go`. They
    are now rows, SAME; the lead read L24 `:1386-1398` and confirmed the file.

## Result (scoped; full table in `cite_check_scoped_3bc93af1a.md`)
SAME 37, SHIFT 3, TOUCHED 2, UNRESOLVED 1; pinned 2; file unchanged since merge 169.

| Doc line | Section | Cite | Verdict | For U14-D |
|---|---|---|---|---|
| 2072 | L29 | `internal/permission/policy.go:537-576` | TOUCHED | U4 M3 inserted 11 lines at `:538`. Item 6 rewrites L29 anyway. Re-read the range at the code. |
| 4980 | L108 R09 | `chunk.go:2710-2711` | TOUCHED | U14-C corrected this comment. R09 says so, and drops `:2605-2606` from the claim (09u item 2). `:2605-2606` itself is SAME. |
| 5025 | L108 | `cmd/fork_mode_wiring_test.go:304` | SHIFT → `:412` | Update the cite. |
| 5062 | L108 | `ingestion_service.go:1227,1284` | SHIFT → `:1223,1280` | Update the cite. |
| 5066 | L108 | `ingestion_service.go:1149` | SHIFT → `:1145` | Update the cite. |
| 5112 | L108 | `report_layer7_r1.md:70-77` | UNRESOLVED | Not in the wp17 tree (an audit file). No action. |

`environments.go`: the doc cites no line of it, so U14-C's cumulative shift there needs no doc change.

**Leftovers (scoped):** three rows, none in a changed file.
- L30 `:100` is a JSON status code (`"code":100`).
- L57 (`:3824` paragraph, line 2540 in the doc range) `crud.go:64, :869` is a mixed form the parser does not take.
  No `crud.go` changed after the merge.

## Outside the U14-D sections (all-sections run, `cite_check_all_3bc93af1a.md`)
- **L24 `:1354-1355`:** `ingestion_service.go:1777` → `:1773`, and `:1801-1816` → `:1797-1812`. U14-C's -4 causes
  this shift, so U14-D fixes it too. Add it to the edit list.
- **Counts:** SAME 57, SHIFT 5, TOUCHED 2, UNRESOLVED 1 (the audit file above); pinned 5; file unchanged since merge
  280.
- **Leftovers (all sections):** 60 rows. They are host:port strings (`model-egress`, `127.0.0.1`, `openrouter.ai`,
  …), L37 RFC line references (`RFC :17/:25/:29`) and the two above. None names a file changed after the merge.

## For U14-V (the rerun alone is not a gate)
A rerun cannot catch a stale cite on a line that U14-D edits. The base is the blame revision, so every line U14-D
writes maps SAME by construction. U14-V therefore checks against these saved outputs:
1. `git diff --stat 3bc93af1a..<final> -- . ':!docs'` is empty, or else every changed file is re-checked. This keeps
   the "At tip" numbers above valid.
2. For each of the five SHIFT rows (three in L108, two in L24), the old cite string is gone from the doc and the new
   one is present.
3. The two TOUCHED rows are read at the code.
4. Secondary: re-run the scoped command and the leftovers. Lines that U14-D did not touch must show no new SHIFT or
   TOUCHED.

## Amendment (U14-D sol r1, 2026-12-09)
- **The script changed** (`review_u14d_sol_r1_dispositions.md` #1, #7, #8):
  - a bounds check (OUTOFRANGE);
  - AMBIG for a too-short context pick;
  - L24 in the default sections;
  - the changed filter now runs from the blame revision, not from the merge.
- **U14-V's new baseline:** `cite_check_{scoped,all,leftovers}_0e2a67c02.md`, the final U14-D tip, with the same rows as at `c7ad78c3c`. The outputs at `3bc93af1a` and
  `2a8f41087` come from the earlier script.
- **Step 1** now reads `git diff --stat 0e2a67c02..<final> -- . ':!docs'`.
- **Step 2:** the five SHIFT strings are already gone (checked at `2a8f41087`). The new L24 string is now `:1797-1811`, not `:1797-1812` (sol r1 #2).
- **Step 3:** the two TOUCHED rows were read at the code in U14-D: `policy.go` (`:537-573`) and `chunk.go` R09.
