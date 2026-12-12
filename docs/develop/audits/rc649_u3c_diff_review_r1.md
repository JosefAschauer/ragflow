# RC-649 U3c diff review, round 1

Scope: /home/jo/rf/ragflow_go-rc649, `git diff 227dfcfb12..40c866d6ef` (one commit, 6 files, +216/-36). TIER: regular.
Reviewer route: Codex gpt-6.2-sol (default profile), every finding re-verified in-model against the code (Step 4).

## Impact checked (in-model pass; Codex pass appended below)

| Symbol | Tool | Callers / readers |
|---|---|---|
| `terminalClaimMessage` | grep (literal) + Read | one caller, `claimRow` at the cap, `scheduler.go:458`; output logged at `:466` and saved as `error_msg` |
| `mysqlScheduler.SetError` | Read | consumer `recordClaimFailure` (`consumer.go:404-409`) |
| `utility.TruncateRunes` | Read `internal/utility/truncate.go:26-35` | rune slice, returns `s` unchanged when within `max` |
| `error_msg` column | Read `internal/entity/knowledge_compile_doc.go:56` | TEXT, so 4000 runes (max 16000 bytes) fits |
| Other `error_msg`/`progress_msg` writers in `knowledge_compile` | grep | `appendProgressMessage` (`scheduler.go:640-656`) is rune-based; `wiki_dirty.go:278` writes a different table (`WikiDocumentDirty`), not U3-reachable for this row |
| `GetDatasetCompilationStatus` | Read `compilation_status.go:44-102` | change is comment-only; `failed` passes through `row.State`; kind filter with zero counts resets to idle (`:88-94`) |
| `useGenerateStatus` | grep (codegraph run by Codex) | 6 callers: `nav-tree-left-panel.tsx:63`, `dataset-structure-view.tsx:46`, `llm-wiki-view.tsx:43`, `empty-state.tsx:30`, `use-compilation-nav.ts:175`, `skills-view.tsx:38`; all read only `status`. Indirect readers of the status: `CompileProgressBoard` (via `empty-state.tsx:44`, `nav-compiling-state.tsx:21`), `nav-tree-view.tsx:32-33`, `useRunEndEffect` (`hooks/use-run-end-effect.ts:10-27`) in 4 views |
| `compilationRefetchInterval` / `useTraceQuery` | grep | `getDatasetCompilationStatus` has one web caller (`use-dataset-generate.ts:112`); `useTraceQuery` is the only status query; 4 `useTraceRunData` call sites |

Codex impact pass (CodeGraph + Serena, run in the worktree): same six `useGenerateStatus` callers, all reading only `status`; `terminalClaimMessage` reached from `claimRow` via `Claim`/`TryClaim` plus `FakeScheduler.Claim`; `SetError` via `Consumer.recordClaimFailure` -> `Claimer.SetError`; `GetDatasetCompilationStatus` via the GET status handler (method value, Serena); `useTraceQuery` is the only production caller of the status API client. Serena does not index the TypeScript path; the web callback was verified in source.

## Findings

### F1 (Medium) — a re-arm that drains between two slow polls never refreshes the product views

- UNIT: U3c web (polling + run-end refresh).
- VERDICT: FAIL (Medium), VERIFIED (Codex and in-model, independently).
- REASON: `useRunEndEffect` fires the product refresh only on a `Running -> not Running` transition. A failed dataset is now polled every 30 s; when a re-arm (retry endpoint or a user-action publish) is claimed and acked inside one 30 s window, the next poll goes straight from `failed` to the drained state. Every view passes a kind, and a kind with zero inflight and zero backlog reads `idle`, so the hook sees `Failed -> Start` (or `Failed -> Completed` without a kind). The refresh is skipped and polling stops (`idle` returns `false`), so the view keeps stale products until the user navigates. Example: a failed head was a `doc_deleted`; the retry succeeds within 30 s; the nav tree still shows the deleted entry and no further poll will correct it. Design §2.3 item 9 asks that "an open view sees a re-arm"; it sees the state change but not the result.
- EVIDENCE: `web/src/pages/dataset/compilation/hooks/use-run-end-effect.ts:20-25` (gate `prevStatus === Running`); `web/src/hooks/use-dataset-generate.ts:47-51` (failed 30 s, idle/completed stop); `internal/service/dataset/compilation_status.go:88-94` (kind with no entries -> idle); refresh handlers that are skipped: `hooks/use-compilation-nav.ts:177-188`, `dataset-structure-view.tsx:48-54`, `skills-view.tsx:40-45`. Not covered by T22 (no test drives a `failed -> idle/completed` sequence through `useRunEndEffect`).
- Regression status: new in the U3 stack (`failed` did not exist before U3a; base mapped it to Start with no polling, so the view never saw the re-arm at all). U3c makes the re-arm visible but not the refresh.
- SCOPE: `use-run-end-effect.ts` only: also fire when the previous status was `Failed` and the new status is neither `Running` nor `Failed` (Failed -> Running keeps the existing Running -> end path). Plus one jest pin: status sequence Failed -> Start (and Failed -> Completed) calls `onRunEnd`; Failed -> Failed and Failed -> Running do not. Mutant: restore the Running-only gate.

### F2 (Low) — F1 rune-cut pins accept any shorter valid cut

- UNIT: U3c Go pins (`TestRC649F1TerminalMessageCutsOnRuneBoundary`, `TestRC649F1SetErrorCutsOnRuneBoundary`).
- VERDICT: PASS with a pin gap (Low), VERIFIED.
- REASON: both pins assert only `utf8.ValidString` and `RuneCount <= 4000`. Both fixtures do place the lead byte of `é` at offset 3999 (prefix `"failed after 3 attempts: "` is 25 bytes, 3974 even; SetError fixture `"x"` + 3998 even), so the old `[:4000]` cut is killed (mutants go-f1a/f1b). But a cut that drops content on long messages (e.g. `TruncateRunes(msg, 2000)` or `strings.ToValidUTF8(msg[:4000], "")` dropping more) also passes. An empty-result mutant is still caught elsewhere for short messages (`rc649_exit_test.go:539` exact terminal message; T18 `"ack failed"` prefix).
- EVIDENCE: `internal/ingestion/knowledge_compile/rc649_terminal_test.go:540-542, 566-568`.
- SCOPE: the two pins only: additionally assert `utf8.RuneCountInString(msg) == 4000` and that the result is a prefix of the input. Optional; no production defect.

## Named questions

1. OQ4 (a): exact. `use-dataset-generate.ts:221-225`: `failed` -> Failed (error irrelevant), `completed` -> Completed, `running`/`pending` -> Running regardless of error, else Start. Failed is reachable through every gate: `empty-state.tsx:32` (`showProgress` includes failed), `nav-tree-view.tsx:32-33`, `nav-tree-left-panel.tsx:68-71`. Running+error now shows the counts board instead of the error banner (`compile-progress-board.tsx:29-50`); the kept error still reaches `ProgressLogPanel` only when `progress_msg` is empty (`use-dataset-generate.ts:127`). That is the OQ4 (a) decision, not a defect. Pre-existing, not U3c: the populated wiki, structure and skills views show no failure indicator at all (status only feeds `useRunEndEffect`); only the nav tree header shows one.
2. Polling: yes. `useTraceQuery` (`use-dataset-generate.ts:98-99`) is the only status query, its `refetchInterval` is `compilationRefetchInterval`, and `failed` returns 30000. A re-arm still active at the next poll is seen; one that drains inside the window is F1.
3. F1 (r1): both cuts are `utility.TruncateRunes` (`scheduler.go:93`, `:617`), which slices runes (`internal/utility/truncate.go:26-35`); both pins place a multi-byte lead byte at the cut. No other byte cut on a U3-reachable `error_msg`/`progress_msg` write: `appendProgressMessage` trims by runes (`scheduler.go:640-656`); `wiki_dirty.go:278` writes `error_msg` of `WikiDocumentDirty`, a different table, uncut but TEXT and outside U3. `error_msg` is TEXT (`entity/knowledge_compile_doc.go:56`), so 4000 runes fits.
4. T21: yes. `compilation_status_test.go:189-227` seeds a failed row with two wiki backlog entries and asserts `failed` + exact terminal message + backlog 2 + inflight 0, then `graph` reads idle with empty error and zero counts, which is the design row (`rc649_fix_design_20261211.md:541`). The "terminal empties both queues" mutant cannot be killed by a seeded row; it is killed by T5 (`rc649_terminal_test.go:159`, mutant go-m21a KILLED in `mutants.tsv`), which is where it belongs.

## Killed / downgraded

- None killed. Codex's only finding is F1 above (reported with the `Failed -> Start` path); the in-model pass reached the same finding independently and added the `Failed -> Completed` variant and the stopped-polling consequence.
- Not raised: running+error hiding the error banner (explicit OQ4 (a) decision, design `:727`).

## Verdict

SHIP WITH FIXES: F1 (Medium) in `use-run-end-effect.ts` with one jest pin; F2 optional. Go side and the OQ4 mapping are clean. Codex left the worktree unmodified (`git status --short`: only the untracked `.codegraph/`, `.serena/`).
