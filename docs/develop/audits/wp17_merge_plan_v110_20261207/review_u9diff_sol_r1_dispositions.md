# U9 diff review sol r1: lead dispositions (2026-12-11)

The review (`review_u9diff_sol_r1.md`) returned APPROVE WITH CHANGES. All five findings are accepted.
- The lead re-read F1 (`preview_pages_integration_lab_test.go:112-115`, which calls `t.Skipf` when the fixture is
  missing) and F4 (`use-run-dataflow.ts:52-69`, where `setUploadedFileData` runs only on the success branch).
- F2, F3 and F5 were accepted on the reviewer's verified evidence. The fix round re-checks each one before changing
  it.

| # | Disposition | Fix (round 2, same implementer) |
|---|---|---|
| F1 | Accept, both halves | (a) The page-cap integration test reads the tracked `internal/ingestion/forkrun/testdata/thirty-pages.pdf` and fails, not skips, when it cannot be read. (b) A unit-tier pin for S6: the real `runPipelineWithDSL` on a preview context with no `WithRunPipelineFunc`, asserting the preview inputs (`binary`, `name`, `file_type`, the chunk cap and the page cap) reach the run. Revert S6 → red at the unit tier. If (b) needs an edit to an upstream test file or a shared helper, stop and report |
| F2 | Accept | P-S1 passes only on the kvrocks-panic branch or `CodeSuccess`, and fails on any other code. M8 is re-run |
| F3 | Accept | P-H1 mixed: count the `DownloadAgentFile` calls and assert 0 (the R3 order). P-H3: require `CodeDataError` with "component not found". Add a mutant that moves the R3 check after extraction; it must go red |
| F4 | Accept (U9-introduced: R5 makes the failure branch reachable) | Store the upload before `send`, so a failed run's "View result" carries its own document. Extend W-pin (c) to cover a failed run with the upload set; the mutant that keeps the success-only set must go red |
| F5 | Accept | Move the W8 URL and params helpers into a module that does not import the view stack (`pages/dataflow-result/pipeline-preview-url-lab.ts`). The W4 file and the log sheet import from it; the agent page no longer imports `./view` |

F4 prod reach: **none, no register entry.** The prod session's trace from 2026-12-10 (the RC-646 relay) shows that
prod runs no Go server: nginx sends `^/(v1|api)` to Python. Prod's Python route answers code 0 with `message_id` once
the run is queued, so prod's web never takes the failure branch with a new id. The defect is U9's own, and U9 fixes
it.

Process note: the review run created an untracked `.serena/` in the worktree (Serena MCP ran outside the Codex
sandbox). It is not staged. The main checkout's `.serena/project.yml` md5 is unchanged (`26876eb1…`).
