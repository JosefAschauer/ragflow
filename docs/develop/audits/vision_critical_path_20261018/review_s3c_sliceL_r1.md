# Review: S3c slice L r1, slice 1 r2, slice 2 r2 (commits 774bd1e37, ae24e1ded, cbcfdda10)

Reviewer: codex gpt-6.1-sol (profile: default; TIER regular), plus an independent in-model pass by the
codex-code-reviewer agent. Every claim below was checked against the committed source in
`/home/jo/rf/ragflow_go-s3c` (branch lab/s3c). Codex ran `-s read-only`; `git status --short` afterwards shows only
the untracked `.codegraph/` and `.serena/`. Tests were not re-run by the reviewers; the evidence is the invoker's
`docker/go-lab-test.sh` run (all ok) and the mutation table in `s3c_impl.md`.

## Impact checked

| Symbol | Tool | Callers / writers / readers |
|---|---|---|
| `ChatSessionService.forkRelay` (chat_fork_stream.go:46) | `codegraph callers`, `codegraph impact` | `forkTurn` (chat_fork.go:145) ← `ChatCompletions` (chat_session.go:1160); no other caller, no method value |
| `retire` (local in forkRelay) | read | written only at chat_fork_stream.go:91 (from a non-nil terminal), read only by the deferred turn log (:54); no control decision uses it |
| "fork answer turn" log entry | read + literal sweep | the deferred `log(...)` in forkRelay only; no programmatic reader (the test's zap observer is the only consumer) |
| `common.Info` / `common.Warn` | read (internal/common/logger.go:274, :314) | both resolve `common.Logger` at call time, so the observer swap in the test captures the entry; the same swap pattern is used in route, admin and ingestion tests |
| `checkScroll` | `codegraph callers` | `serveScroll`, test helper `shapeOf` |
| `continuationLeaf` | CodeGraph unresolved; source | only the `values["doc_id"]` case of `checkScroll` (shapes.go:826) |
| S25 / `VisualGraph` wording | literal sweep over internal/forkquery and vision_sidecar/QUERY.md | registry.go:53-58, gateway.go:51, :216, :358, shapes.go:36-38, :926, route.go:587-590, route/datasets.go:69, visual_graph_test.go:9-11: none still ties S25 to the visual graph |

## Commit 1: 774bd1e37 (slice L, round 1)

### Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| - | - | - | No defect found. | - | - |

### Verified clean

- `retire = terminal.Retire` now runs right after `Stream` under a nil guard (chat_fork_stream.go:88-92), before
  the disconnect, refusal, error, nil-terminal and type-switch returns, so a refused turn logs the worker's flag and
  a refusal with a killed or timed-out worker (`terminal == nil`, `err != nil`) does not dereference nil
  (review_s3c_design_r1.md finding 9 satisfied). The old assignment after the `terminal == nil` check is removed;
  no other path writes `retire`.
- Level: `Info` only when `outcome == "final"`, which is set only after a successful persist, in the stream and
  non-stream final branches. Every `fail(...)` path and the `error_*` terminals log at Warn, as §2.6 states. No
  contradiction with the design: the design's "Warn when outcome is not final" includes `error_*` and the code
  implements exactly that.
- The local `log` does not shadow an imported package (the file imports no `log`).
- Pins: P34 (ledger refused + `refused` terminal with Retire → Warn, retire true, outcome `gateway_refusal`), P35
  (ledger refused + `worker.ErrCrashed`, no terminal → Warn, retire false, no panic), P36 (final → Info, retire
  false). The fake (chat_fork_test.go:152-196) returns `(nil, f.err)` when err is set and the terminal otherwise,
  so P35 reaches the refusal branch with a nil terminal as the design cell requires. Each named mutant
  (M34 pre-slice ordering, M35 no nil guard, M36 always Warn) fails one of the three cells by construction.
- Test isolation: non-stream turns (`runGuarded(..., false)`) start no keepalive goroutine, so nothing logs after
  `t.Cleanup` restores `common.Logger`; service fork tests do not run in parallel. The test file has no build tag
  and uses only in-process fakes (unit tier, AGENTS.md).

### Verdict

SHIP.

## Commit 2: ae24e1ded (slice 1, round 2)

### Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| - | - | - | No new defect. r1 findings 1 and 2 are resolved (below). | - | - |

### r1 findings

| r1 # | Resolution | Status |
|---|---|---|
| 1 (no pin on S30's value `page_num_int`) | New case "P14 without page_num_int" (section_test.go:216-218) drops only the `page_num_int` clause from the S30 body (`dropMust` keeps clauses for which the predicate is true; `clauseKey` of a value clause is its key). The body keeps value `doc_id`, has no `page_num_int` key, so `checkScroll` dispatches it to `continuationLeaf` (shapes.go:826-827), where `valueRequired: {doc_id, page_num_int}` (shapes.go:259) is the only failing check: the any `kb_id` and empty `navigation_kind_kwd` clauses are still present. M18a (drop `page_num_int` from `valueRequired`) would admit it, so the case bites. The `s3c_impl.md` P14 row and P18 note were corrected accordingly. | VERIFIED (mutant kill taken from s3c_impl.md, not re-run) |
| 2 ("P14 page as list" overstated) | Renamed "P14 page as list (an S29 body without its exclusions)" (section_test.go:215), which states that the refusal comes from the S29 leaf. | VERIFIED |

### Remaining risk

None identified within scope. Both r1 findings were test-coverage and naming gaps in slice 1's pins, not runtime
defects; they are pre-existing to this fix commit and are now closed. No regression.

### Verdict

SHIP.

## Commit 3: cbcfdda10 (slice 2, round 2)

### Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| - | - | - | No new defect. r1 findings 1-4 are resolved (below). | - | - |

### r1 findings

| r1 # | Resolution | Status |
|---|---|---|
| 1 (route.go `visualGraph` comment) | route.go:587-590 now says it admits only the relation scroll (S24) and that S25 needs only vision. | VERIFIED |
| 2 (visual_graph_test.go doc) | visual_graph_test.go:9-11 restricted to S24. | VERIFIED |
| 3 (`RefusalNeighbour` and shape-id docs) | gateway.go:51-53 names both S25 readers (visual-graph neighbour, answer-path group member); shapes.go:36-38 adds "the answer path's group hydration sends S25 too". | VERIFIED |
| 4 (`admitted` doc vs `object_missing`) | registry.go:110-112 adds "and object_missing the object reads answered 404 without one". | VERIFIED |

Sweep: no remaining comment in internal/forkquery or vision_sidecar/QUERY.md describes S25 as gated on the visual
graph (registry.go:56 already says "The by-id vision read (S25)" needs only Vision; gateway.go:216 and :358 name
both readers; datasets.go:69 describes only the flag).

### Remaining risk

None identified within scope. The four r1 items were documentation drift introduced by slice 2 (1b70d4c14) and are
now corrected; the commit changes comments only, so no behaviour regression is possible.

### Verdict

SHIP.

## Tests touched

- `internal/service/chat_fork_turnlog_test.go` (new, P34-P36).
- `internal/forkquery/section_test.go` (one case added, one renamed).
- `internal/forkquery/route/visual_graph_test.go` (comment only).
