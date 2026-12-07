# U7 design r1b: sol r1 findings

Reviewer: codex gpt-6.2-sol (profile: default; binary 0.174.0), read-only sandbox; every finding re-checked by the
reviewing agent against the code. Scope: `u7_design.md` at `a726b6dab` (branch `prc267/go`). C1/C2 evidence out of scope.
No builds, tests, docker or generator runs. Tree unchanged by the run (`git status`: only this file new).

## Impact checked

Codex ran `codegraph callers` for all seven symbols (CodeGraph initialized). The reviewing agent confirmed by `grep` the literal sites of `PlanVisionStoreSteps`, `VisionStorePlan`, `stripProvider`, `runVisionStore`, `VisionStagesRaised`, `_apply_vision_store_changes` (only `forksettings` comments/tests and `fork_vision_settings.go:480` comment) and ran `codegraph callers compareVisionSettings`.

| Symbol | Callers / readers |
|---|---|
| `PlanVisionStoreSteps` | `planForkDatasetConfig` (`fork_routes.go:792`), `runVisionStore` (`golden_test.go:608`); comment `dataset.go:19,311`, `fork_vision_settings.go:150` |
| `PlanVisionGuard` | `planForkDatasetConfig` (`fork_routes.go:770`), `runVisionGuard` (`golden_test.go:597`) |
| `stripProvider` | `PlanVisionGuard` (`dataset.go:337`) only |
| `runVisionStore` | `goldenRunners` (`golden_test.go:515`) |
| `docRecorder` | `newDocRecorder`, the golden document runners, `TestPrecheckRefusesBeforeAnyWrite`, `TestConfigWriteReplansFromTheLockedRow`, `TestPlanConfigIsTheConfigAfterEveryWrite` |
| `planChunkMethodUpdate` | `runUpdateChunkMethod` (`golden_test.go:742`) |
| `VisionStagesRaised` | `decideForkVision` (`fork_vision_settings.go:190`), `TestVisionStagesRaised` (`vision_test.go:114`); string in `portedPieces` (`golden_test.go:46`) |

## Answers

- **Q1.** `VisionChangeDecision`'s order (equal/inert → model+points → S2 with old mode not off → `current == 0` bump →
  stage raise → in place) matches `dataset_api_service.py:432-452`, with the ruled RC-333 deviation (no `has_global`).
  Texts match `:439-444`, `:487-490`. Count scope matches (`:474-478`). The invariant holds: `applyInTx` runs inside the
  `UpdateConfig` tx on the `knowledgebase` row locked `FOR UPDATE` (`fork_routes.go:524-525`, `:543`, `:561`), the CAS is
  followed by `state.Generation++`/`WriteVisionState` in the same tx, a later failure rolls both back, and a second pass
  without a vision change does not reach `applyInTx`. Findings F1 (timeout) and F5 (B12) below.
- **Q2.** Commit 2 compiles and `TestGoldenCases` stays green by inspection: `runVisionStore` uses only the retained
  `PlanVisionStoreSteps`/`VisionCollectionNames`; `VisionStagesRaised`'s only other reference is a string; Go does not
  reject unused functions; `TestGoldenCases`/`TestGoldenPiecesMatchThePorts` check keys and hashes only
  (`golden_test.go:169-182`, `:214-235`). One gate conflict: F2.
- **Q3.** The fold is correct only for a successful reset carrying the PATCH's merged config. Not derivable as stated in
  four cases: F3.
- **Q4.** F4 (missing pins), F5 (B12 mutants), F6 (G3/G5 classifier), F7 (sidecar assertions).

## Findings

### F1
- UNIT: U7 R3 count block. VERDICT: parity gap, Low. VERIFIED.
- REASON: prod submits both counts before awaiting either (`dataset_api_service.py:474-478`); R3 runs them sequentially
  under one 10 s budget, so two reads that each take 6 s pass in prod and time out in Go.
- EVIDENCE: `u7_design.md:250`; `dataset_api_service.py:472-478`.
- SCOPE: R3 step 2 (run the two counts concurrently under the one deadline, or record the deviation); B16.

### F2
- UNIT: U7 §5 commit-2 grep gate. VERDICT: gate fails as written, Low. VERIFIED.
- REASON: `portedPieces["_apply_vision_store_changes"].ports` contains `runForkVisionSteps` and `VisionCollectionState`;
  §5 requires `grep` to find neither in `internal/` after commit 2, while R9 moves the `portedPieces` edit to U7-G.
- EVIDENCE: `golden_test.go:46`; `u7_design.md:362`, `:540-541`.
- SCOPE: edit the ports text (not the key or sha) in commit 2, or scope the grep to non-test code.

### F3
- UNIT: U7-G R9 recorder fold. VERDICT: derivability claim wrong for reachable cases, High. VERIFIED (code shape).
- REASON: "carried `parser_config` = `ConfigWrite.Config`, `remove_keys` = `ConfigWrite.RemoveKeys`" fails when:
  1. **DefaultsFor write.** Go's `ConfigWrite.Config` is the raw method defaults and `RemoveKeys` is nil
     (`document.go:618-625`); the merge over the flattened stored config and `["ext"]` are derived at write time
     (`parser_config.go:417-425`). Prod carries `deep_merge(defaults, flatten(doc.parser_config))` and `["ext"]`/None
     (`document_api_service.py:119-127`). The evidence record's line "on a chunk-method switch it is the defaults the
     write carries (`:624-625`)" (`u7_design.md:175-179`) is therefore wrong.
  2. **remove_keys order.** Prod sorts the removed enrichment keys, then appends `ext` (`restful_apis/document_api.py:335-337`);
     Go returns them in request order (`document.go:194-211`).
  3. **Refused reset.** Prod builds the carry before the reset and records it on the refused call; Go's `Precheck`
     returns before any `WriteParserConfig` (`document.go:360-371`), so there is no write to fold. In the
     `update_chunk_method` helper with a truthy `parser_config`, `planChunkMethodUpdate` emits only a reset
     (`document.go:597-627`): no `ConfigWrite` to fold either, while prod carries `req["parser_config"]`.
  4. **Two writes after a reset** (reviewing agent): a PATCH with `parser_config: {}` (or reset keys that empty the
     merge) on an empty stored config plus a method switch gives Go `[reset, write(merged {}), write(defaults)]`
     (`document.go:529-557`, `:618-625`); the fold takes the first write, prod carries the defaults
     (`document_api_service.py:119-131`; route skips its own write when `reparse_needed`). Whether a golden case reaches
     it: SUSPECTED.
- EVIDENCE: above; `generator_scratch.patch` reset stub records `parser_config`/`remove_keys` verbatim when not None.
- SCOPE: R9 recorder bullet and the evidence record's "Recorder evidence" line: derive the carried args from the
  effective write (`ApplyConfigWrite`'s DefaultsFor/replan result against the recorder's stored fixture, the last
  write of the plan), sort the enrichment keys before `ext`, and record the carry on a refused reset from the plan.
  `PlanDocumentPatch`/`Execute` need not change (test-only), but `TestPrecheckRefusesBeforeAnyWrite`
  (`ports_test.go:101-127`) pins the refused reset call without carry args and must move with it. This finding means
  §3's stop state ("not derivable from `ConfigWrite`") fires now; the derivation above is a third option beside the two
  §3 names (folded record, generator-side separate write) and needs the lead's ruling.
- Item 2 and 4: code shape VERIFIED; reachability by a committed golden case SUSPECTED.

### F4
- UNIT: U7 §4 pins vs PLAN §4 row U7. VERDICT: two PLAN cells without a pin, Medium. VERIFIED.
- REASON: (a) PLAN: "0 current points plus legacy points: ... any other V7 change bumps". B4 covers quantization, stages,
  enable only; the allowed sparse changes from old mode `off` (off→on, sparse model with mode off) on legacy-only points
  have no route pin (B7 is with current points). (b) PLAN: "a following parse passes the record comparison". B11 only
  compares the record with `VisionAdmission(next)`'s settings; nothing drives the run gate (`compareVisionSettings`).
- EVIDENCE: `PLAN.md:468`; `u7_design.md:464`, `:472`, `:287`.
- SCOPE: B4 (add sparse off→on on legacy-only points → bump). (b) is Low: `compareVisionSettings`
  (`forkrun/sidecar.go:572-584`) is plain key-by-key equality against the run's `VisionAdmission` snapshot, so B11's
  equality covers it as long as the run's snapshot derives from the same config; optional: call `compareVisionSettings`
  in B11.

### F5
- UNIT: U7 §4 mutant table, B12. VERDICT: one mutant unkilled, one kill under-specified, Medium (codex: High). VERIFIED.
- REASON: `applyInTx` reads the `knowledgebase` row `FOR UPDATE` in the same tx (`update.go:634-638`,
  `fork_routes.go:524-525`, `:561`). For a bump plan B12's moved generation is refused by the locked compare first, so
  "`RowsAffected` unchecked" survives B12; under the row lock "compare passes, CAS matches 0 rows" is unreachable through
  a real DB, so that mutant is equivalent at route level. "CAS without the predicate" is killed by B19 (exact
  statement), not by B12. "Locked compare removed" survives a bump-plan B12 (the CAS refuses) and is killed only by an
  in-place plan (`plan.read`, no CAS); the design's "B12 variant" does not say which. Both guards stay: for an in-place
  plan the locked compare is the only one.
- EVIDENCE: `u7_design.md:256-262`, `:512-513`; `update.go:634-638`; `fork_routes.go:524-525`, `:561`.
- SCOPE: §4 mutant table: predicate → B19; `RowsAffected` → a DAO test that `BumpVisionGeneration(from=stale)` returns
  false, route-level mutant declared equivalent under the lock; "B12 variant" = an in-place plan with a moved generation.

### F6
- UNIT: U7-G G3/G5. VERDICT: G3 cannot be checked as specified, Medium. VERIFIED.
- REASON: `check_b.py` iterates only cases present in the committed golden (`main`, by name); the new two-reset route
  case has no baseline, so `check_b.py` skips it. G4's changed helper inputs (route argument forms) also compare a new
  input against an old case of the same name.
- EVIDENCE: `u7_c2_discriminator/check_b.py:59-80`; `u7_design.md:492-494`.
- SCOPE: G3/G4: assert the new case directly (first reset carries nothing, last carries the write, `stored_after`), or
  supply a baseline journal.

### F7
- UNIT: U7-G sidecar gate. VERDICT: existing sidecar assertions conflict with U7-G and are not in its scope, Medium. VERIFIED.
- REASON: `test_fork_settings_golden.py` asserts the declared deviations are exactly `{"RC-120"}` (`:129-139`; U7-G
  removes RC-120 and adds a stage-rule `lab_output` deviation); asserts the refused `update_chunk_method` journal is
  reset-only (`:251-252`; prod's defaults path calls `get_parser_config` before the reset, `document_api_service.py:119-131`,
  `check_b_output.txt`: "method change, reset refuses: get_parser_config calls differ"); and expects the old anchor diagnostic "the reparse block right after the parser_config
  write" (`:399-405`), which the scratch patch replaces.
- EVIDENCE: above; `u7_design.md:333-349`, `:534`.
- SCOPE: U7-G: migrate those assertions, keeping their intent (deviations declared and used, refusal leaves the stored
  config, generator drift stops generation).

## Killed
- Codex's remark that R3 keeps the lab's missing-store refusal where prod skips: a documented lab choice (`fork_vision_store`, R3 step 2).

## Verified clean
- R2 order, texts and inert rule vs `dataset_api_service.py:413-452`; quantization/effective-stages inputs
  (`vision_rag.py:340-341`, `forksettings/vision.go:115-120`).
- R3 transaction placement and the invariant; step 0 skips reads; the re-plan `equal` covers old inputs.
- Commit 2 compile/golden state (Q2) apart from F2.

## Tests touched
None run (design review).

## Verdict
- Codex: REWORK.
- Reviewing agent: SHIP-WITH-FIXES, conditional on the lead's ruling on F3 (§3's stop state fires; the proposed
  derivation is a new third option). R1-R8 and the three-commit split stand; every fix is local to R9, §3, §4, §5.
- Severity changes against codex: F1 Medium → Low (budget only); F5 High → Medium (the predicate mutant is killed by
  B19); F7 High → Medium (the gate fails visibly, no silent defect); F4(b) → Low after reading `sidecar.go:572-584`.

## Findings table

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Low | u7_design.md:250 | counts sequential under one 10 s budget; prod concurrent | run both under one deadline concurrently, or record | VERIFIED |
| F2 | Low | golden_test.go:46 | commit-2 grep gate hits `portedPieces` ports text | edit ports text in commit 2 | VERIFIED |
| F3 | High | u7_design.md:175-179, :352-358 | fold `ConfigWrite.Config/.RemoveKeys` not derivable: DefaultsFor, key order, refused reset, two writes | lead ruling; derive from effective write; move ports_test.go:101-127 | VERIFIED (items 2, 4 reach SUSPECTED) |
| F4 | Medium | u7_design.md:464 | legacy-only sparse off→on bump unpinned; (b) B11 gate call Low | add B4 cell | VERIFIED |
| F5 | Medium | u7_design.md:512-513 | `RowsAffected` mutant unkilled; B12 variant unspecified | DAO test; equivalence note; in-place B12 variant | VERIFIED |
| F6 | Medium | check_b.py:59-80 | new two-reset case has no baseline; G3 unchecked | assert directly | VERIFIED |
| F7 | Medium | test_fork_settings_golden.py:129-139, :251-252, :399-405 | sidecar assertions conflict with U7-G | migrate in U7-G | VERIFIED |

## Lead disposition (2026-12-07, design r1c)

- F1 accepted: the counts run concurrently under one deadline (R3 step 2; B16; mutant "counts sequential").
- F2 accepted: commit 2 edits the `portedPieces` ports text (§5).
- F3 accepted (verified items 1-2 in code). Neither fold: the generator-side shape was measured against expectations
  written first (`u7_c2_discriminator/shape_b_expected.md`): 21 RC-120 cases equal, a refused reset records no
  write, the rest is the pure `get_parser_config` position. R9 binds that shape, a plan-time `get_parser_config`
  record in Go and a comparator that treats only `get_parser_config` as position-free (G9). Item 4 enumerated (G8).
- F4 accepted (B4). F4(b) left as is: B11 covers `compareVisionSettings`' key-by-key equality.
- F5 accepted: B19 kills the predicate mutant and gains the stale-`from` case; the route `RowsAffected` mutant
  declared equivalent under the row lock; B12b is the in-place variant.
- F6 accepted: G3 asserts the two-reset case directly.
- F7 accepted: G10 migrates the three sidecar assertions.
