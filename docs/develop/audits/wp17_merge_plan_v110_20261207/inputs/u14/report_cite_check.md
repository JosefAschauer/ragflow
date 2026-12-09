# U14 cite check (worklist "Order" item 1): input to U14-D

Script `cite_check.py` (read-only; runs git in the given tree). Doc `docs/develop/go_lab_rebase_prompt.md` at wp17
tip `3bc93af1a`, files changed after the merge `4d904b8ed`.

```
python3 -B cite_check.py /home/jo/rf/ragflow_go-wp17 --tip 3bc93af1a                 > cite_check_scoped_3bc93af1a.md
python3 -B cite_check.py /home/jo/rf/ragflow_go-wp17 --tip 3bc93af1a --sections all  > cite_check_all_3bc93af1a.md
```

## Method
- Every backticked `path:line[-line][,line…]` cite. A bare `:N` inherits the last path cited, or named in backticks,
  in its section. A basename
  matching several files resolves to the full path cited most recently before it (same section first). Code spans
  pair per paragraph, because they wrap lines. Cites pinned to a revision (`<sha>:path:line`) are skipped.
- For a cite whose file changed after `4d904b8ed`: the base is the commit that last wrote the doc line (`git blame`).
  The cited lines are mapped from the base to the tip through `git diff -U0` hunks. The verdicts are SAME, SHIFT
  (new number given) and TOUCHED (the line, or a line inside the range, is in a changed hunk).
- **Limit:** this answers only "moved since the line was written". A cite that was already stale when its line was
  written is the verifier's ANCHOR-STALE list (worklist items 17-21), not this script's.
- The scoped run covers the sections U14-D amends (items 1-21) plus L108; the list is in the script.

## Script checked against git (lead, 2026-12-09)
- Each SHIFT row has the same line content at base and tip: `ingestion_service.go` 1227→1223, 1284→1280, 1149→1145
  (U14-C's -4 after `:731`); `fork_mode_wiring_test.go` 304→412 (U4 insertion).
- SAME rows in changed files are identical, e.g. `user_delete.go:1438-1456` (U14-C kept the line count) and
  `chunk.go:2605-2606`.
- TOUCHED rows sit on real hunks: `chunk.go` `@@ -2709,4 +2709,4 @@` (U14-C); `policy.go` `@@ -538 +538,12 @@`
  (U4 M3).
- The first runs had three defects, fixed before these outputs:
  - basenames came back ambiguous, which lost the R09 block;
  - per-line backtick pairing mis-paired a code span that wrapped a line (`:4885`);
  - a backticked path without a line, such as L101 `internal/service/chat_session.go`, did not seed the bare `:N`
    cites after it.

## Result (scoped; full table in `cite_check_scoped_3bc93af1a.md`)
SAME 36, SHIFT 3, TOUCHED 2, UNRESOLVED 1; pinned 2; file unchanged since merge 164.

| Doc line | Section | Cite | Verdict | For U14-D |
|---|---|---|---|---|
| 2072 | L29 | `internal/permission/policy.go:537-576` | TOUCHED | U4 M3 inserted 11 lines at `:538`. Item 6 rewrites L29 anyway. Re-read the range at the code. |
| 4980 | L108 R09 | `chunk.go:2710-2711` | TOUCHED | U14-C corrected this comment. R09 says so, and drops `:2605-2606` from the claim (09u item 2). `:2605-2606` itself is SAME. |
| 5025 | L108 | `cmd/fork_mode_wiring_test.go:304` | SHIFT → `:412` | Update the cite. |
| 5062 | L108 | `ingestion_service.go:1227,1284` | SHIFT → `:1223,1280` | Update the cite. |
| 5066 | L108 | `ingestion_service.go:1149` | SHIFT → `:1145` | Update the cite. |
| 5112 | L108 | `report_layer7_r1.md:70-77` | UNRESOLVED | Not in the wp17 tree (an audit file). No action. |

`environments.go`: the doc cites no line of it, so U14-C's cumulative shift there needs no doc change.

## Outside the U14-D sections (all-sections run, `cite_check_all_3bc93af1a.md`)
- **L24 `:1354-1355`:** `ingestion_service.go:1777` → `:1773`, and `:1801-1816` → `:1797-1812` (U14-C's -4). This
  shift comes from U14-C, so U14-D fixes it too: add it to the edit list.
- Counts (all sections): SAME 56, SHIFT 5, TOUCHED 2, UNRESOLVED 1 (the audit file above); pinned 5; file unchanged
  since merge 275. Nothing else is outside SAME.

## For U14-V
Re-run the scoped command on the final tip (after U14-D). The result to expect: no SHIFT or TOUCHED rows except the
ones U14-D rewrote, which by then blame to the U14-D commit and map SAME.
