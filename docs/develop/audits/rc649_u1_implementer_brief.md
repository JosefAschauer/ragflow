# RC-649 U1 implementer brief (lead, 2026-12-11)

## Hard facts (verified by the lead in the 11k session)

- Worktree `/home/jo/rf/ragflow_go-rc649`, branch `rc649/build`. Its tip at brief time is 35a4b9dc77, plus any
  U2-review fold commits made before U1 starts. The worktree has its own CodeGraph index (`cd` into it and run
  `codegraph callers|callees|impact|node`). Never stage `.serena/` or `.codegraph/`. Stage named files only, never
  `git add -A`. Never push or merge.
- Built so far: U0 (P0 red pins), U8 (notify after a committed append), U2 (fold of inflight to the head,
  `ErrAckIncomplete`). P0a and P0b pass. P0c fails only on (ii), the row-id set; that part is U1's to turn green.
- Design: `/home/jo/rf/ragflow_go/docs/develop/audits/rc649_fix_design_20261211.md` §2.1, folded through r3 (lines
  150-293), plus §2.0 (P0c, lines 102-148). Operator decision OQ15 (a), 2026-12-11: U1 proceeds as designed. Its diff
  review checks the owner check, the source verify and the 15 s bump deadlines.
- The design cites line numbers on base def92a9830. Re-read every cited site on the branch tip before you edit.
- Runner (Go tests only through it; never raw `go test`):
  `R=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh`
  - unit: `WT=/home/jo/rf/ragflow_go-rc649 bash $R test -v -run '^(TestA|TestB)$' ./internal/<pkg>/`
  - MySQL (one real service; the runner joins a network): `WT=... bash $R mysql -v -run '...' ./internal/<pkg>/`
  - P0 (MySQL + qdrant-go; recipe in the header of `kc/rc649_p0_integration_test.go`): add
    `BUILDER_EXTRA="-e U7IT_QDRANT_URL=http://172.20.0.2:6333 -e U7IT_RUN=<fresh [a-z0-9]{8,24}>"` to the mysql
    runner. 172.20.0.2 is qdrant-go on `ragflow-go-lab_qdrant-go-private`. **Never localhost:6333: that is
    production's Qdrant.** Afterwards delete only `chunks_ragflow_u7it<run id>_*` leftovers.
  - Qdrant-only integration pins (R1, R4 on the upstream `ChunkStore`; R2 on the bounded engine): either reuse the
    U7IT pair through the mysql runner as P0 does, or use the integration tier with
    `GO_LAB_TEST_NETWORK=ragflow-go-lab_qdrant-go-private` and
    `BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration -e QDRANT_CONFORMANCE_ENDPOINT=http://qdrant-go:6333 -e QDRANT_CONFORMANCE_PREFIX=ragflow_conformance_<12-24 a-z0-9>"`.
    Run one package per call with its own prefix.
  - Evidence is only the `-v` lines `--- PASS` and `--- FAIL` of anchored real test names. A `-run` filter that
    matches nothing still prints `ok`, and a skip is not evidence.
- Mutants: write the mutated copy to your scratch directory and overlay it read-only with
  `BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/<repo-relative path>,readonly"`. Never mutate the worktree.
  Keep a pin × mutant table and run every mutant against the final pin set.
- Repository rules: `/home/jo/rf/ragflow_go/.claude/CLAUDE.md` and `AGENTS.md` (legacy is liability: delete, don't
  shim; GORM binds string ids with `"id = ?"`; tests carry the tag of the service they touch).

## Job

### Step A: fold the U2 diff review r1 first, as its own commit

Review: `/home/jo/rf/ragflow_go/docs/develop/audits/rc649_u2_diff_review_r1.md` (sol, SHIP WITH FIXES, no MAJOR). The
lead verified F1 against the code.

- **F1 (MINOR, regression):** `foldInflightToHead` returns the number of rows it moved, and all three callers drop it
  (`scheduler.go:380` claimRow, `:631` CancelInflight, `restore_lease.go:123` BeginRestoreLease). Base logged
  `common.Warn("knowledge_compile: reclaimed expired inflight lease", …)` with dataset, tenant and entry count in
  `reclaimOne` (base `8cbcbbd398:…/scheduler.go:732`). Restore one log line when the count is above zero:
  - claimRow: Warn, the same message and fields as on base (the takeover of an expired lease);
  - CancelInflight and BeginRestoreLease: Info, naming the path and the count.
  Pin it with a log-capture assertion in the existing O1/O11/O12 tests (or next to them), and kill the mutant "count
  dropped, no log".
- **F3 (NIT, optional, do it):** N1c in `kc/rc649_notify_test.go:72-80` closes the pool before Publish, so the
  append is never tried. Make the append itself fail (for example, drop the queue table), so that a notify placed
  inside the closure after a failed append is killed too. Show that mutant red.
- F2 is the lead's (a ledger note that O13b waits for U3). Do not touch it.

Run the knowledge_compile unit tier and the MySQL tier after step A (at the brief's tip they were 204 RUNs `ok`, and
224 PASS plus the expected P0c (ii) FAIL).

### Step B: U1

Build U1 exactly as design §2.1 states:

- step 0: the two dirty-revision bumps with 15 s deadlines, and the owner check (`WikiDirtyRequest.Owner` comes from
  `processWikiDirty`'s `owner` argument, not from `row.ClaimOwner`);
- steps 1-3: `deleteDocumentCompiledChunks` with its verify, the new order inside `clearParseResults`, publish first,
  and the source rescan-and-verify (`SOURCES-REMAIN`);
- step 4: remove the consumer's `DeleteDocLevelForDocs` step, the interface method, the implementation, the
  `fakeWriter` method and the direct test call.

Pins: R1-R9 with R8b-R8i as tabled. Each pin must be red on its named mutant. Update the "Existing tests touched"
list. Then run P0a/P0b/P0c on the two-service runner: P0c must pass both (i) and (ii).

## Impact first

Before any edit, run CodeGraph callers/impact (Serena `find_referencing_symbols` for method values) for
`clearParseResults`, `replaceDirtyWikiProducts`, `processWikiDirty`, `WikiDirtyRequest`, `markWikiDocumentDirty`,
`claimWikiDirty`, `DeleteDocLevelForDocs` and `processBatch`. Put an "Impact checked" section in your report. If a
site differs from the design's writer tables, stop and report it; do not adapt the design yourself.

## Failure states

- A premise in §2.1 is false on the tip (for example, a cited serialization or scan shape): stop, report UNIT, VERDICT,
  REASON, EVIDENCE, SCOPE, and commit nothing for that step.
- A pin cannot be made red on its mutant: report it as such, with the run line. Do not weaken it.
- The runner fails for infrastructure reasons: report the command and its output. Do not switch to raw `go test`.

## Output

One or more commits on `rc649/build` (conventional `fix(rc649): …` / `test(rc649): …`, with the session's attribution
trailers). Report: commit ids, "Impact checked", the pin × mutant table with run evidence, the P0 lines, the deviations
from the design, and the "Existing tests touched" list.
