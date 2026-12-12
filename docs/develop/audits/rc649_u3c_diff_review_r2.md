# RC-649 U3c diff review, round 2 (U3c-f1)

Scope: /home/jo/rf/ragflow_go-rc649, `git diff 40c866d6ef..0ae737558e` (one commit `0ae737558e`, 3 files, +93/-10). TIER: regular.
Reviewer: codex gpt-6.2-sol (profile: default; binary `~/.codex/packages/app-server-daemon/releases/0.177.3-x86_64-unknown-linux-musl/bin/codex`, EXIT=0, no `ERROR:` lines) plus an independent in-model pass; every finding re-verified against the code. Neon (usual round-2 reviewer) is out of quota.
Worktree `git status --short` before and after the review: only untracked `.codegraph/`, `.serena/`. Codex ran `-s read-only` and reports no modifications.

## Impact checked

| Symbol | Tool | Callers / readers |
|---|---|---|
| `useRunEndEffect` | `codegraph callers` (worktree, in-model and Codex) | 4 callers, all unchanged by the diff: `use-compilation-nav.ts:188` (`handleCompileRunEnd`), `dataset-structure-view.tsx:54` (`handleRunEnd`), `llm-wiki-view.tsx:45` (default no-op), `skills-view.tsx:45`; plus the new jest suite. CodeGraph's line for the hook itself is one commit stale (:10 vs source :14); callers match source. |
| `useGenerateStatus` | CodeGraph (Codex), Read `web/src/hooks/use-dataset-generate.ts:212-226` | 6 callers (nav, structure, skills, wiki, empty state, nav-tree left panel), all read `status`. Mapping unchanged by the diff: `!data` -> Start, `failed` -> Failed, `completed` -> Completed, `running`/`pending` -> Running, else Start. |
| `useTraceQuery` / `useTraceRunData` | Read `use-dataset-generate.ts:89-153` | key `(type, id, open)`, `gcTime: 0`, `open` defaults to `true` in all four views; refetch interval unchanged (pending/running 5 s, failed 30 s, others stop). |
| `GenerateStatus` | Read `web/src/constants/knowledge.ts:199-204` | string enum running / completed / start / failed. |
| `DatasetStructureView` instance | Read `compilation/index.tsx:35-37` | rendered without a `key`, so a Graph <-> Mind Map (etc.) switch keeps the same instance and its `useRunEndEffect` ref. |
| `terminalClaimMessage` | Read `scheduler.go:85-94`; CodeGraph + Serena (Codex) | unchanged; reached from `claimRow` via `Claim`/`TryClaim` and `FakeScheduler.Claim`; ends in `utility.TruncateRunes(msg, 4000)`. |
| `mysqlScheduler.SetError` | Read `scheduler.go:613-625`; Serena (Codex) | unchanged; `Consumer.recordClaimFailure` -> `Claimer.SetError`; `utility.TruncateRunes(errMsg, 4000)`. |
| `utility.TruncateRunes` | Read `internal/utility/truncate.go:26-35` | rune slice; returns input unchanged when within max. |

Serena (gopls) does not index the TypeScript path; the web callbacks (`onRunEnd` passed by value) were verified in source at the four call sites.

## Findings

No Critical, High or Medium findings.

### R2-1 (Low): a status-query key change from a Failed view schedules one redundant refresh

- UNIT: U3c-f1 web (`useRunEndEffect`).
- VERDICT: PASS with a Low side effect, VERIFIED (raised by Codex, confirmed in-model).
- REASON: `DatasetStructureView` is not keyed by `kind` (`index.tsx:35-37`), so switching e.g. Graph -> Mind Map changes the trace query key (`use-dataset-generate.ts:96`); with `gcTime: 0` the new key starts with `data === undefined`, which `useGenerateStatus` maps to Start (`use-dataset-generate.ts:214-216`). If the old kind was Failed, the new `leftFailed` branch (`use-run-end-effect.ts:27-30`) schedules `onRunEnd` 2 s later and invalidates the destination kind's structure query once (`dataset-structure-view.tsx:48-52`), although nothing re-armed. The callback is an idempotent `invalidateQueries` (one extra refetch of data that just loaded). The nav, skills and wiki views use a fixed generate type, so there only a route `id` change could do the same. The Running branch already does exactly this on the same switch (Running -> Start), so this extends a pre-existing behaviour class to Failed; no stale data, no lost refresh.
- EVIDENCE: `web/src/pages/dataset/compilation/hooks/use-run-end-effect.ts:27-31`; `web/src/pages/dataset/compilation/index.tsx:35-37`; `web/src/hooks/use-dataset-generate.ts:96-97,214-216`; `web/src/pages/dataset/compilation/dataset-structure-view.tsx:44-54`.
- SCOPE: optional, not required for ship. If fixed: reset `prevStatusRef` when the status-query identity changes (a `key={kind}` on `DatasetStructureView`, or a reset key passed to the hook), which also removes the pre-existing Running -> Start case. New for Failed, pre-existing for Running. Not a register item (no data defect).

### R2-2 (Low): Running -> Start (pause) has no row in the new suite

- UNIT: U3c-f1 jest suite.
- VERDICT: PASS with a pin gap, VERIFIED.
- REASON: the `leftRunning` condition is textually unchanged (`prev === Running && status !== Running`), and mutant `web-f1d-running-rule-dropped` is killed by the Running -> Completed and Running -> Failed rows, so there is no regression; the pause path (Running -> Start) named in the hook header just has no row of its own. Outside F1's SCOPE line.
- EVIDENCE: `use-run-end-effect.ts:24-26`; `__tests__/use-run-end-effect.test.ts:95-105`; `u3cf1-evidence/mutants.tsv`.
- SCOPE: optional, the test file only: one row `Running to Start fires the run end`. Pre-existing gap.

## Named questions

1. F1 and F2 resolved exactly per their SCOPE lines: yes.
   - F1: `use-run-end-effect.ts` is the only production change; the predicate is `(prev Running && new != Running) || (prev Failed && new not in {Running, Failed})`, as SCOPE asks. Pins: Failed -> Start and Failed -> Completed fire (exactly 1 call); Failed -> Failed and Failed -> Running do not (0). The SCOPE's named mutant (`web-f1a-running-only`, Running-only gate restored) is KILLED (2 failing: the two Failed-exit rows). The Running -> X path is unchanged text; Running -> Completed and Running -> Failed are pinned. No regression.
   - F2: both pins now assert valid UTF-8, `RuneCountInString == 4000` and `strings.HasPrefix(fullInput, result)` (`rc649_terminal_test.go:540-543, 567-570`); mutants go-f2a/f2b (cut at 2000) and go-f2c (suffix) KILLED.
2. Jest rows: every assertion is preceded by `settle()` (2500 ms > 2000 ms debounce, inside `act`), counts are exact (`toHaveBeenCalledTimes`), and `mount()` asserts 0 after its own settle in every row. No row passes vacuously as a whole, but the implementer's challenge is CONFIRMED: `status` is a string and `scheduleRunEnd` is the stable debounced function, so `step(Failed)` after a Failed mount leaves the effect deps unchanged and the effect does not re-run; the Failed -> Failed row's post-step assertion cannot fail. What bites is the mount: the effect runs on mount with `prev === status === Failed`, and the shared `mount()` guard (`test.ts:21`) catches a missing `status !== Failed` clause. Evidence: `mutant_web-f1b-failed-to-failed-fires.log` fails all four Failed-initial rows at `use-run-end-effect.test.ts:21:20` (the mount guard), not at the row assertions. In production the clause matters for the same reason (mount, and StrictMode's double effect run); a rerender with the same status cannot reach it. The title states the semantics correctly; the coverage comes from mount, not from the step. Not a finding. (ahooks is not installed in the worktree, so `useDebounceFn` was not read locally; stability of `run` is taken from its `useMemo(..., [])` implementation. If `run` were unstable, the clause would bite on every rerender instead and is equally correct.)
3. Transitions, enumerated over the 4x4 status matrix: fires on Running -> {Start, Completed, Failed} and Failed -> {Start, Completed}; nothing else. Mount on Failed: no fire (pinned). Start -> Failed and Completed -> Failed: no fire, same as base; Start and Completed are not polled (`compilationRefetchInterval` returns `false`), so a run that starts and fails unobserved is seen only on a focus refetch and refreshes nothing. Pre-existing, outside F1. Failed -> Failed across a re-arm that fails again within 30 s: no fire, same as base (pre-existing). Query-key change from Failed: R2-1. No other new transition defect.
4. F2 assertions hold for both fixtures. `maxClaimAttempts = 3` (`scheduler.go:68`), so the prefix `"failed after 3 attempts: "` is 25 runes/bytes. Terminal input = 25 + 3000 `é` + 4000 `x` = 7025 runes; the cut keeps prefix + 3000 `é` + 975 `x`, a prefix of `prefix+lastErr` (`terminalClaimMessage` strips nothing because `lastErr` does not start with the prefix). SetError input = `x` + 3000 `é` + 4000 `x` = 7001 runes; the cut keeps `x` + 3000 `é` + 999 `x`, read back from the sqlite row. Both fixtures still place the lead byte of `é` at byte 3999, so a byte cut stays killed.

## Verified clean

- The production change is limited to `use-run-end-effect.ts` (predicate + header comment; the comment's "2 s" now matches `wait: 2000`). The Go change is test-only.
- Gate evidence in `/home/jo/rf/ragflow-go-lab/build-wp17/u3cf1-evidence/`: `jest.log` 6 suites / 31 tests passed, the new suite's six titles PASS; `go_pins.log` T5 + both F2 pins PASS; `mutants.tsv` 7/7 KILLED.
- Count mismatch in the lead's brief, not a defect: the new suite has six titles (as the implementer brief specifies), not seven. "3/3 named pins" is T5 plus the two edited F2 pins (the diff edits two).

## Tests touched

- `web/src/pages/dataset/compilation/hooks/__tests__/use-run-end-effect.test.ts` (new, 6 rows).
- `internal/ingestion/knowledge_compile/rc649_terminal_test.go` (two F2 pins tightened).

## Remaining risk (round 2 close)

- R2-1: one redundant idempotent refetch on a kind switch away from a Failed view; new for Failed, pre-existing for Running. Low.
- R2-2: pause path has no row of its own; pre-existing. Low.
- Unobserved Start/Completed -> Failed and Failed -> Failed re-arms refresh nothing; pre-existing polling design, outside RC-649 U3c.

## Verdict

SHIP. F1 and F2 are resolved as scoped, with no regression on the Running path; R2-1 and R2-2 are optional Low follow-ups. Codex's own verdict was SHIP WITH FIXES for R2-1. After verification it is an idempotent extra refetch of the same class the Running branch already has, so it does not gate.
