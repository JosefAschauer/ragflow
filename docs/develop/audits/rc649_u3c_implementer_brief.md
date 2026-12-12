# RC-649 U3c implementer brief (lead, 2026-12-12, session 12b): scripted-steps trial

U3c is the status-service and web stage of RC-649 U3: design §2.3 item 9 and pins T21 and T22. It is also the first
stage built under the operator's scripted-steps trial (`project_scripted_steps_trial.md`). **Run the fixed command
list below in order.** Each command prints `ok` lines or one `STOP step=<name>: <reason>` with a log path. Go back to
reasoning only after a STOP, and then open only the log it names.

## Hard facts (verified by the lead this session)

- Worktree `/home/jo/rf/ragflow_go-rc649`, branch `rc649/build`, HEAD `227dfcfb12` (U3a `128000d5b3`, U3b
  `227dfcfb12`). The U3 diff review r1 runs in parallel and does not touch the worktree. `spike/go-qdrant-rc1` has
  moved ahead by docs only. Do not merge it.
- The `wt_setup.sh` run of this session passed: clean tree, CodeGraph synced, 15 of 15 anchors.
- Every hard fact in `rc649_u1_implementer_brief.md` "Hard facts" still applies: runner, evidence rules, staging
  rules and the repository rules. `u3c_gate.sh` wraps the runner: `wp17run.sh test`, with flock on
  `build-wp17/.unit.lock`, network none.
- The web lockfile md5 is `e0aeecf4…`. The matching full install is
  `/home/jo/rf/ragflow-go-lab/web/deps-e0aeecf4/node_modules`. The gate links it and removes the link on exit.
- **The status service needs no state logic change.** It already copies `row.State`, so a `failed` row reads
  `failed` (`compilation_status.go:69-75`). A kind filter with no entries of that kind already resets to `idle`
  (`:85-91`). What changes: the "Error is NOT a fifth state" comment (`:19-25`), the `State` field comment (`:28`), and
  T21.
- **T21 cannot reach the real scheduler from `internal/service/dataset`.** `newScheduler` is unexported
  (`scheduler.go:216`), and no export may be added. T21 seeds the row in the service harness
  (`setupCompilationStatusTestDB`):
  - state `failed`;
  - error `failed after 3 attempts: boom`;
  - `claim_attempts` 3;
  - two wiki backlog entries, no inflight entries.

  The design's T21 mutant ("a terminal that empties both queues") lives in `claimRow`, so T5
  (`TestRC649T5CapGoesTerminal`, `rc649_terminal_test.go:159`) must kill it. If T5 does not assert that the backlog
  keeps its entries after the terminal transition, add that assertion to T5.
- **U3 review r1 F1 (High, verified by the lead) is part of U3c.**
  - `terminalClaimMessage` (`scheduler.go:92-94`) and `SetError` (`:620-621`) cut `msg[:4000]` by bytes, which can
    split a UTF-8 character. Strict MySQL (lab: `STRICT_TRANS_TABLES`, utf8mb4) then rejects the terminal `Save`.
  - Fix both sites with the existing `utility.TruncateRunes(msg, 4000)` (`internal/utility/truncate.go:26`). The
    column is TEXT (`entity/knowledge_compile_doc.go:56`), so 4000 runes fit.
  - No new helper.
- **`useGenerateStatus` has no direct test today.** `nav-tree-left-panel.test.tsx:33` mocks the whole
  `@/hooks/use-dataset-generate` module, so no suite needs updating for the new mapping. The lead's gate dry run
  showed that a `completed` → Start mutant and a `running` → Start mutant both survive the current suites. T22
  therefore pins every mapping row, `completed` included.
- **The web RED holds** (lead read 2026-12-12; anchors re-checked this session):
  - `refetchInterval` (`use-dataset-generate.ts:87-95`) polls only `pending` and `running`.
  - `useGenerateStatus` (`:208-221`) returns Failed whenever `compilationError` is set, before it reads the state, and
    sends `failed` without an error to Start.
  - Consumers key off `GenerateStatus` only: `nav-tree-left-panel.tsx:68-71`, `nav-tree-view.tsx:33` and
    `compile-progress-board.tsx:29`. They need no change.
- **OQ4 (a) binds.** `failed` maps to Failed whether or not an error is set. `running` / `pending` map to Running even
  with an error. `completed` maps to Completed. Anything else maps to Start. `failed` keeps polling at a slow interval.
  - Assumption (stated, reversible): the slow interval is a new constant, `FailedPollIntervalMs = 30000`.
  - Put the interval rule in an exported pure function `compilationRefetchInterval(state?: string): number | false`
    and pin it directly. `refetchInterval` calls it.
- No retry button, no new route, no other UI. The retry endpoint exists since U3a and the UI does not call it in U3.
  Anything more is a design change: stop and report it.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`. Run from any directory.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh /home/jo/rf/ragflow_go-rc649 spike/go-qdrant-rc1 $S/u3c_anchors.txt` | no `DONE` line |
| 2 | Impact: `codegraph callers useGenerateStatus`, `codegraph callers GetDatasetCompilationStatus` and `codegraph callers useTraceQuery`, run in the worktree | a caller outside the consumers listed above that reads the state string: report it in the fixed shape and stop |
| 3 | Read only the anchored sites (`$S/u3c_anchors.txt`), in one `codegraph explore` or `Read` per file | none |
| 4 | Edit Go: the two comments in `compilation_status.go`; T21 as `TestRC649T21FailedStatusKeepsBacklogThenIdleForEmptyKind` in `compilation_status_test.go`. T21 reads `kind=wiki` and expects state `failed`, the error, backlog 2 and inflight 0. It then reads `kind=graph` and expects `idle` with an empty error. Extend T5 if needed (hard facts) | none |
| 4b | Edit Go, F1 (hard facts): both 4000-byte cuts become `utility.TruncateRunes(msg, 4000)`. Pins `TestRC649F1TerminalMessageCutsOnRuneBoundary` and `TestRC649F1SetErrorCutsOnRuneBoundary` in `knowledge_compile`. Each builds an error whose rune at the cut is multi-byte, and asserts `utf8.ValidString` and a length of at most 4000 runes. The `SetError` pin runs on the sqlite test scheduler | none |
| 5 | Edit web: `compilationRefetchInterval`, the `useGenerateStatus` mapping, and the comments at `:66-70` and `:88-90`. Add T22 to `src/hooks/__tests__/use-dataset-generate-status.test.tsx` with **exactly** these test titles: `T22 failed with an error maps to Failed`, `T22 failed without an error maps to Failed`, `T22 running with an error maps to Running`, `T22 pending with an error maps to Running`, `T22 failed polls at the slow interval`, `T22 pending and running poll at the normal interval`, `T22 the trace query polls a failed dataset at the slow interval` (hook level: render `useTraceRunData` or `useTraceQuery` with a `failed` status and read the query's `refetchInterval` from the `QueryClient` cache, so the wiring is pinned and not only the pure function), `T22 completed maps to Completed` | none |
| 6 | `bash $S/u3c_gate.sh go` | STOP: fix, rerun 6 |
| 7 | `bash $S/u3c_gate.sh web` (`oxfmt` fixes with `npx oxfmt <files>` in `web/`, never prettier) | STOP: fix, rerun 7, then rerun 6 if Go changed |
| 8 | Commit (one commit, the message is below). Stage only the files you changed, by name; never `.codegraph/` or `.serena/` (untracked tool state) | `git status --porcelain --untracked-files=no` not empty after the commit |
| 9 | `bash $S/u3c_gate.sh bundle` | STOP: fix, amend the commit, rerun 6-9 |
| 10 | Write the mutants listed below as patches. For each: edit, run `git -C /home/jo/rf/ragflow_go-rc649 diff > /home/jo/rf/ragflow-go-lab/build-wp17/u3c-evidence/mutants/<id>.patch`, then `git -C /home/jo/rf/ragflow_go-rc649 checkout -- .` | none |
| 11 | `bash $S/u3c_gate.sh mutants` | SURVIVED: strengthen the pin, amend, rerun 6-11. INVALID: fix the patch |
| 12 | Report | none |

**Stop rule.** Run at most three fix-and-rerun cycles on one step. After the third failure, stop and report that
step in the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (log lines), SCOPE. Never edit the gate scripts. If a gate
step itself is wrong, as opposed to your change, report it and stop.

**Mutants** (ids are the file names; the prefix picks the tier). The patch directory exists; the gate creates it:

| id | Mutation | Must fail |
|---|---|---|
| `go-m21a-terminal-empties-backlog` | the `claimRow` cap branch (`scheduler.go:455-463`) also deletes the dataset's backlog rows | T5 |
| `go-m21b-failed-reads-idle` | the status service maps a `failed` row state to `idle` | T21 |
| `go-m21c-kind-reset-skips-failed` | the `requestedKind` idle reset (`:85`) is skipped when the state is `failed` | T21 |
| `go-m21d-error-dropped-for-failed` | the status service clears `Error` when the state is `failed` | T21 |
| `web-m22a-failed-falls-to-start` | `failed` removed from the mapping | T22 |
| `web-m22b-error-first` | the error check moved back before the state mapping | T22 |
| `web-m22c-failed-not-polled` | `compilationRefetchInterval('failed')` returns `false` | T22 |
| `web-m22d-failed-polls-fast` | `failed` returns `PollIntervalMs` | T22 |
| `web-m22e-pending-not-polled` | `pending` returns `false` | T22 |
| `web-m22f-completed-to-start` | `completed` maps to Start | T22 |
| `web-m22g-refetch-not-wired` | `refetchInterval` inlines the old rule (`pending`/`running` only) and does not call `compilationRefetchInterval` | T22 (hook-level title) |
| `go-f1a-terminal-byte-cut` | `terminalClaimMessage` back to `msg[:4000]` | F1 terminal pin |
| `go-f1b-seterror-byte-cut` | `SetError` back to `msg[:4000]` | F1 SetError pin |

**Commit message:**

```
fix(knowledge_compile): RC-649 U3c status and UI show the terminal failed state

Design §2.3 item 9, OQ4 (a): failed maps to Failed with or without an
error, running/pending stay Running while an error is kept across
retries, and a failed dataset is polled slowly so an open view sees a
re-arm. The status service already returns the row state; its comments
now name failed. Pins T21, T22.

U3 review r1 F1: the terminal message and SetError cut error_msg at 4000
runes, not bytes, so a multi-byte character is never split and strict
MySQL no longer rejects the terminal save.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
```

## Report shape

Return the following:

- the commit id;
- the `ok` lines from steps 6, 7, 9 and 11, verbatim;
- the mutant table (`u3c-evidence/mutants.tsv`);
- "Impact checked" from step 2;
- the number of STOPs per step and what fixed each.

Never push or merge.
