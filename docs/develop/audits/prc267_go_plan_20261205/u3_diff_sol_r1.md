# P-RC267 U3 diff review, sol r1 (2026-12-06)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.174.0, `-s read-only`, cwd `/home/jo/rf/ragflow_go-prc267`.
Scope: `cfe7a8e6a..d73d0b889` (U3 `cf11b6476` + failure-state pins `d73d0b889`). Brief: `u3_diff_brief.md`, passed
byte-identical. Codex left the tree unchanged (`git status --short` before and after: the trial vendor, `.codegraph/`,
`.serena/` only). Every finding below was re-checked against the code by the invoking reviewer agent; the
"Lead check" line records the result and any change in verdict.

## Impact checked (Codex)

- `codegraph impact` for `ArmBuild` and `generationsOf`.
- `codegraph callers` for `ArmBuild`, `ProfileSnapshot`, `CreateLedger`, `SweepRow`, `generationsOf`,
  `GetWithVisionGeneration`, and `release` (scoped to `enrichment_hold.go`).
- CodeGraph MCP `codegraph_explore` for the snapshot, enrichment naming, ledger and build stamping, and dataset
  deletion paths; `rg` for literals and `ArmBuild` references.
- Agent re-check: grep of non-test call sites of `Store.Profile(`, `SettingsGeneration(ctx`, `settingsGenerationOf`,
  `ArmBuild(`: `settingsGenerationOf` is gone; `Store.Profile` remains only at `admit.go:235` and `enrich.go:114`
  (named no collection, per design §1); `SettingsGeneration` only in the `CurrentGeneration` fences (D1);
  one production `ArmBuild` caller (`fork_visual_graph.go:397`) on the new signature.

## Findings

### F1 (Codex: blocking; after check: note, pre-existing)

- **UNIT:** U3.
- **VERDICT:** note (Codex said blocking).
- **REASON:** In `release`, `ensureHolds(db, declared)` upserts the missing hold records before the R5
  `generationsOf` read, so an R5 read error is not strictly "before any write": default records (`open=false`)
  for undeclared-yet keys (`objects`, `memory` in the pin's fixture) persist. The R5 pin compares only the `store`
  hold, so it cannot see this.
- **Lead check:** VERIFIED that the order is ensureHolds → openHolds → trial checks → generationsOf
  (`enrichment_hold.go:31-51`), and that the waiting fixture declares the base keys `store`, `objects`, `memory`
  (`enrichment_run_test.go:51-52`, `enrich_failure.go:224-226`). But the order is unchanged by U3: at `cfe7a8e6a`
  the same `ensureHolds` preceded `settingsGenerationOf`. Design §3 says R4/R5 errors return "as
  `settingsGenerationOf`'s errors are today". The upsert is `ON CONFLICT DO NOTHING` of closed, zero-valued records
  that every release attempt of the row creates anyway, whatever the read returns, and its doc says it must run
  before any lock (review r2 R2-4). Not a U3 regression; no state change a later read would see differently.
  Downgraded to note. At most, the R5 pin's comment ("before any write") could say "before any task-row write or
  publish".
- **EVIDENCE:** `internal/ingestion/forkrun/enrichment_hold.go:31-51`; `enrichment_run.go:310-319` (`ensureHolds`);
  `vision_generation_test.go:418-449` (R5 pin).
- **SCOPE:** optional: the R5 pin's comment, or an all-keys hold comparison. No production change.

### F2 (should-fix)

- **UNIT:** U3.
- **VERDICT:** should-fix (small).
- **REASON:** The R4 failure pin (`TestEnrichmentFinishRequeueWithoutAKnowledgebaseRow`) asserts only the row's
  `progress` after the error, while the R5 pin asserts progress, verdict, message and the stamp. A mutant that
  writes `vision_generation` or the verdict and then returns the read error survives the R4 pin. Codex also notes
  the SQL-error branch (as opposed to the no-row branch) of R4/R5 is unexercised; both go through the same
  `if err != nil { return }`, so that part is low value.
- **Lead check:** VERIFIED: `vision_generation_test.go:362-376` checks `stored.Progress != 0.01` only. The current
  code reads R4 before the transaction (`enrichment_run.go:205-211`), so no defect today; this is pin strength
  under brief Q5.
- **EVIDENCE:** `internal/ingestion/forkrun/vision_generation_test.go:362-376`; contrast `:440-445`.
- **SCOPE:** the R4 pin: also compare `chunk_ids`, `progress_msg` and the stamp (seed a decoy stamp as R5 does).

### F3 (Codex: should-fix; after check: note)

- **UNIT:** U3.
- **VERDICT:** note.
- **REASON:** Two conditional mutants survive: (a) stamp G1 only when the plan enables vision (P3 runs a vision
  plan; the vision-off service test checks only the enrichment row); (b) in `ProcessSidecar.Enrich`, drop the copied
  `VisionGeneration` only when the vision collection does not exist (P13's handoff pin uses an existing
  collection), which would point `visionReadName` at g0.
- **Lead check:** VERIFIED the code paths: the ledger literal stamps unconditionally (`runner.go:449-452`); the
  `Enrich` copy is unconditional (`enrich.go:307-308`), and `initEnrichment` names `visionReadName` from it
  (`forkindex/enrichment.go:170`). The plain mutants (drop the field, hard-code 0) are killed: dropping the copy
  fails `initVision` in P13's handoff pin, and the vision run's ledger pin catches a dropped stamp. Both surviving
  mutants need an added condition; they are coverage gaps for input shapes (vision-off run at N≠0, enrich with no
  vision collection at N≠0), not defects. Cheap to add if the lead wants the cells closed.
- **EVIDENCE:** `vision_generation_test.go:62-85` (P3), `:148-166` (P13 handoff);
  `internal/ingestion/service/fork_vision_generation_test.go:24`.
- **SCOPE:** tests only: a vision-off run at N asserting the ledger stamps; an `Enrich` call with
  `visionExists: false` at N asserting the gateway's read name is gN.

### F4 (Codex: should-fix; after check: note)

- **UNIT:** U3.
- **VERDICT:** note.
- **REASON:** The "left alone" pins use a successful non-requeue finish (P7) and shutdown/success `EndBuild`
  (P9, P9b). A mutant that writes the column only on a waiting finish or only on a failed `EndBuild` survives.
- **Lead check:** VERIFIED that `Finish` adds `vision_generation` only under `t.Requeue`
  (`enrichment_run.go:228-230`) and that `EndBuild` was not changed by the diff. The surviving mutants are
  outcome-conditional additions; no defect.
- **EVIDENCE:** `vision_generation_test.go:350`; `internal/dao/visual_graph_ledger_test.go:559`;
  `internal/ingestion/service/fork_vision_generation_test.go:93`.
- **SCOPE:** tests only, optional.

## Answers to the brief's questions (Codex, agent-checked)

1. D2 read rule: run start, backfill and `VisualGraphInput` use `ProfileSnapshot`; `Finish` requeue and release use
   `generationsOf`; both DAO reads are one joined SELECT (`dao/fork_profile.go:97-140`). No U3 name or stamp site
   reads `entity.Knowledgebase.VisionGeneration` other than the abstain export (`forkeval/abstain/command.go:289`).
2. Enrich names from `v.VisionGeneration` only (`enrich.go:203-206`); `PrepareEnrich` makes no snapshot read (pinned
   by a counting fake); the copy reaches `initVision`, `visionReadName` and the gateway.
3. Stamps: every listed writer stamps from its verdict's read; non-requeue finishes, the exhausted write and
   `EndBuild` omit the column.
4. Failure states: R1-R4 return before any write; R5 returns before the task-row write and the publish, with the
   pre-existing `ensureHolds` upsert before it (F1).
5. Pins: F2, F3, F4.
6. Collateral: `SweepRow` → `release` dispatch unchanged; `Finish` and `release` are the only `generationsOf`
   callers. INFERRED (Codex): the INNER JOIN changes only orphaned profile rows; run, backfill and vg build load
   the KB first and the fork dataset delete removes KB, profile and tasks in one transaction
   (`service/dataset/crud.go:679`). Rules version 5 is pinned (`enrichment_recovery_test.go:116`). `ArmBuild`
   signature complete at every caller.

## Verdict

Codex: REVISE (on F1 as blocking). After verification: F1 is pre-existing and harmless, so **SHIP WITH FIXES**:
tighten the R4 failure pin (F2). F3 and F4 are optional coverage notes.
