# U2 DONE check (lead, 2026-12-08)

**Scope:** worktree `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110` at HEAD `72032afa8`, with
`git merge --no-commit --no-ff v1.1.0` in progress. Nothing is committed: the merge commit is U3's.

## Commands run by the lead, and their results
- `git diff --name-only --diff-filter=U | wc -l` gave **0**. `git ls-files -u | wc -l` gave **0**.
- The marker grep `^(<<<<<<<|\|\|\|\|\|\|\||>>>>>>>)( |$)` over every staged A/M/R file (3,336 files) found **no
  file**. A bare `^=======$` found **no line**.
- `git diff --cached --check` returned **rc 0**.
- `checklist.tsv`: 117 rows, 0 empty statuses. 114 are `resolved`, 2 are `git rm`, and 1 is `kept-HEAD`. The
  modify/delete rows show their action in the note column.
- `codegraph init /home/jo/rf/ragflow_go-wp17` was re-run with the markers gone (rc 0). The worktree index is current.

## Layer reports
`report_layer1.md`, `report_layer2.md`, `report_layer3.md`, `report_layer4a.md`, `report_layer4b.md`,
`report_layer5a.md`, `report_layer5b.md`, `report_layer6.md` and `report_layer7.md`. Each lists:
- its resolutions;
- the decisions the lead accepted without a ruling;
- the edits outside the hunks, which `rerere` does not record;
- its U3 items.

## Safety of the uncommitted state
- Every resolution is staged, and `git rerere` recorded the hunk resolutions.
- **The edits outside the hunks exist only in the index.** They include the G1-a hook, the G1-b lock, the DZ sweep,
  the DC helpers, the user-delete pre-stage, the D3b web files and others.
- A `git merge --abort`, `reset` or `checkout` loses them. **U3 must not run any of these.** Commit the merge as
  soon as U3's build is green, or earlier as a WIP merge commit if U3 needs a checkpoint.

## Not verified by U2
- **Nothing is compiled or tested.** That is by design: U2 resolves markers only. The only checks were the gofmt parse
  on the Go files and the reads.
- The new pins written during U2 have not been run or mutation-checked:
  - `TestChatChannelRESTStreamDropsThinking`;
  - `TestRemoveDroppedChunksKeepsForkProfileRows`;
  - the version-history RC-192 rewrite.
- The ruling changes made in U2:
  - the D6 config-test override was corrected to the res imports;
  - layer 6: `ServerTypeStandalone` joins `checkForkMode` (U3);
  - layer 4b: the `document_dataset_update_test.go` rows go to the tag's when L34 lands (U3).

## U3 inputs
U3 is PLAN §7 U3 + §4 C-rows + the U3 items of every layer report + the handover's U1/RV-4/U0 items. Consolidated
order for U3:
1. `bash build.sh --go` and fix the compile errors the reports predict, by layer.
2. Package-scoped `--test`.
3. The full unit tier, then every tagged tier with `-run '^$'`, then the MySQL tier for the integration pins.
4. Web: oxfmt, jest, tsc (baseline 66), lint.
5. The help text of each mode, and `ld.lld`.
6. Rerun `dropped_lines.py`, with the `splitlines` fix.
7. The `go_lab_rebase_prompt.md` updates.
8. The merge commit.
