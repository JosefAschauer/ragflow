# U7 design r1c: sol r2 findings (round 2 of 2, final)

Reviewer: codex gpt-6.2-sol (profile: default; binary 0.174.0). The reviewing agent re-verified every finding against
the code and added three of its own reading: F3, F6, F10. Scope: §1 R9 "The golden: U7-G", the §3 U7-G table, §4 G1-G10
and the mutants, and the evidence bullet "Recorder shape, measured". Tip 8340d10e1. No builds, tests, docker or
generator runs.

Tree after the run: `git diff --stat` is empty (tracked files only). The untracked `.serena/` files carry mtimes of
00:26, from before the Codex run (output file 04:13), so the run wrote nothing there. Raw Codex output:
`/tmp/claude-1000/s/506244566563/scratchpad/codex_u7r2.out`.

## Impact checked

| Symbol | Tool | Callers / readers |
|---|---|---|
| `docRecorder` | `codegraph callers` | `newDocRecorder`; `runTrigger` (golden_test.go:725); `TestPlanConfigIsTheConfigAfterEveryWrite` (reset_config_test.go:63); `TestConfigWriteReplansFromTheLockedRow` (ports_test.go:208); `TestPrecheckRefusesBeforeAnyWrite` (ports_test.go:106). None of the three non-golden tests asserts a `get_parser_config` record, so moving the record out of `WriteParserConfig` breaks none of them |
| `newDocRecorder` | `codegraph callers` | `runUpdateChunkMethod`, `runValidateFields`, `runApplyKB`, `runDocumentPatch` (all through `goldenRunners`) |
| `runDocumentPatch`, `runUpdateChunkMethod` | `codegraph callers` | `goldenRunners` only, dispatched by `TestGoldenCases` → `checkCase` → `compare`. Today `compare` is a `reflect.DeepEqual` of the whole output (golden_test.go:214-266) |
| `planChunkMethodUpdate` | `codegraph callers` | `runUpdateChunkMethod` only; no production caller |
| `chunkMethodSteps` | `codegraph callers` | `planDocumentPatch` (document.go:574), `planChunkMethodUpdate` (:602) |
| `ConfigWrite.DefaultsFor` | grep (literal) | set only at document.go:625; read at parser_config.go:417 and golden_test.go:405. `runApplyKB` writes, but never with `DefaultsFor` |
| `get_parser_config` records in the golden | scan of `fork_settings_golden.json` | only "document PATCH config path" (17 cases) and `update_chunk_method` (7 cases) record it |

## Findings

### F1: a blocked PATCH records a `get_parser_config` call that prod never makes
- UNIT: R9 Go recorder (plan-time `get_parser_config`), §3 U7-G table, G7.
- VERDICT: Medium, VERIFIED. Origin: r1 F3 was accepted, and r1c's new rule implements it incompletely for the PATCH
  runner.
- REASON:
  - The record is truthful about Go. `chunkMethodSteps` calls `GetParserConfig` (document.go:620) at plan time,
    before `Execute`'s `Precheck` (:377).
  - Prod differs. A method switch without `parser_config` that `reparse_blocked` refuses returns at
    document_api.py:353, before `update_chunk_method` (:379), so prod never calls `get_parser_config`.
  - Go's journal therefore holds one more `get_parser_config`. The multiset keeps that difference, as it should.
  - Nothing catches it: no case reaches it (the only refused PATCH cases have no `chunk_method`), and §3's row
    (u7_design.md:478) covers only effectful calls.
  - R9's "a plan whose reset is refused still records it, as prod does" holds for the helper only.
- EVIDENCE: document.go:360-378, 569-579, 618-625; golden_test.go:376-390, 753-762; document_api.py:346-380; golden
  scan of the refused PATCH cases: "ocr_override change, reset refuses" and "pipeline_id with a config change, reset
  refuses", neither with `chunk_method`.
- SCOPE: R9, §3 and §4. Two dispositions:
  - (a) Add the case: a method switch, no `parser_config`, `reparse_blocked` refuses. Declare a `lab_output`
    deviation for it (Go computes a pure default before the refusal; no effect), and add a §3 row for a
    `get_parser_config` count or argument difference.
  - (b) A runner rule that emits only after `Precheck`. This is a recorder rule that models prod, which R9 ("models
    nothing of prod's argument building") and §3 ("No recorder rule") exclude.
  - (a) fits the design.

### F2: G4's expected "vanish" cannot happen, and §3 would wrongly make the residues class (c)
- UNIT: R9 helper bullet, G4, §3 helper-residue row.
- VERDICT: Medium (Codex: High; lowered because the gate fails visibly), VERIFIED. Origin: r1 F3 item 3 already
  stated the fact ("in the `update_chunk_method` helper with a truthy `parser_config`, `planChunkMethodUpdate` emits
  only a reset … while prod carries `req["parser_config"]`"); r1c's G4 predicts it vanishes.
- REASON:
  - The route passes `carry_config = not reset_again` (document_api.py:378-380). That is True for both residue
    cases: "method change with parser_config: reset only", and "same method, document on a pipeline" (no config reset).
  - Prod's helper therefore still carries the truthy write, under the route's arguments too.
  - In Go that write is planned by `PlanDocumentPatch` (document.go:552-553), not by `chunkMethodSteps`. The residue
    is the port boundary, not a route difference: the route family is (b), 27 of 27.
  - §3:477 makes a "route-reachable" residue class (c), with a register entry, a PLAN amendment and an operator flag.
    That is a false escalation on U12's path.
- EVIDENCE: document_api_service.py:119-139; document.go:529-554, 597-627; shape_b_differing_cases.txt (both cases:
  an extra `DocumentService.update_parser_config`, `chunk_token_num` 1024 → 256).
- SCOPE: R9, G4 and §3:477. State the port boundary. A helper case with a truthy `parser_config` either moves to the
  PATCH family or is a declared `lab_output` deviation ("the write is planned by `PlanDocumentPatch`"), never class (c).

### F3: `deferred_defaults` must stay out of the helper's argument set
- UNIT: R9 helper bullet ("`remove_keys`, `carry_config`, as `document_api.py:379` passes them").
- VERDICT: Low, VERIFIED. New in r2.
- REASON:
  - The text names `remove_keys` and `carry_config`, but its "as :379 passes them" also covers
    `deferred_defaults=deferred_defaults`.
  - With a list passed, prod's helper only appends the defaults on a no-reset call (document_api_service.py:140-142).
    Go's runner writes them, so 2 more residues appear: "same method, no parser_config" and "stored legacy ext folded
    and removed".
- EVIDENCE: as above; the golden helper case list.
- SCOPE: R9 text: `deferred_defaults` stays None (or the wrapper flushes the list as the route does at :415-417).

### F4: the `has_global=False` stage-raise cell will fail G7
- UNIT: R9 `_vision_change_decision` cases, G7, G10.
- VERDICT: Medium (Codex: High; lowered because the gate fails visibly), VERIFIED. New in r2: the RC-333 deviation is
  ruled, but its golden declaration is incomplete.
- REASON:
  - R9 declares as `lab_output` deviations only "prod's `in_place` on a stage raise with points".
  - With `has_global=False`, prod refuses with its own text (dataset_api_service.py:447-451). Go refuses with the lab
    text (R2 table, u7_design.md:225).
  - The decision helper's output is `[decision, message]`, so G7 fails on that cell.
- EVIDENCE: u7_design.md:219-229, 350-355, 524; dataset_api_service.py:445-452; golden_test.go:238-265.
- SCOPE: R9 and G10. Declare both stage-raise-with-points cells (`has_global` true and false) as the stage-rule
  deviation with the lab text.

### F5: the reset stub records a write it does not apply
- UNIT: shape B (`shape_b_delta.patch`), the "Recorder shape, measured" bullet, R9's shape bullet, G6.
- VERDICT: Low (Codex: Medium; lowered because the effects are equal), VERIFIED in code; whether a golden case reaches
  the input was not checked. New in r2.
- REASON:
  - The stub records `DocumentService.update_parser_config` when the arguments are `is not None`, but applies the
    write (as prod's `_write_reset_fields` does at :208) only when they are truthy.
  - Example: `pipeline_id` plus `parser_config: {}` over a stored `{}` carries `{}` and `[]`. The golden says prod
    writes; prod does not. Go's no-op write (golden_test.go:404-409 records before `ApplyConfigWrite`) agrees with
    the false record.
  - The convention "records the write it applies" (u7_design.md:182-183, 364-366) is false for this input, and no G6
    mutant pins it.
- EVIDENCE: shape_b_delta.patch:14-20; document_api.py:322-338, 366-374; document_api_service.py:195-209.
- SCOPE: generator delta and G6. Either record under the apply condition and enumerate the result as in G8, or
  restate the convention as "records a carried write" and pin the empty-carry case.

### F6: G3's input does not produce two resets unless the document is on a pipeline
- UNIT: R9 two-reset case, G3, §3:476.
- VERDICT: Low, VERIFIED. New in r2; G3's direct assertion from r1 F6 is in place.
- REASON:
  - With the same method, the helper resets only when `doc.pipeline_id` is set (document_api_service.py:128-139).
  - "Same method plus a config reset" on a document with no pipeline gives one reset. G3's "first reset carries no
    write" then fails, and §3:476 escalates to class (c) for no reason.
- EVIDENCE: u7_design.md:356-357, 517.
- SCOPE: R9 and G3. Name the input: a document on a pipeline, the same method, and an `ocr_override` or template-group
  change.

### F7: `diff_cases.py` cannot back G5's per-case claim
- UNIT: G5.
- VERDICT: Low (Codex: Medium; lowered because the per-family counts are complete and G7 is the Go-side gate),
  VERIFIED. New in r2.
- REASON:
  - `diff_cases.py` prints detail for only 3 cases per family (:111).
  - At a call-name mismatch it returns without comparing the record arguments (:34-39).
  - Its output therefore cannot substantiate "only the `get_parser_config` position" for all 6 + 6 moved cases, or
    show that a moved record kept its argument.
- EVIDENCE: shape_b_diff_cases_output.txt (3 of 6 and 3 of 8 shown).
- SCOPE: G5. Use a full per-case listing with arguments (the `shape_b_differing_cases.txt` form, extended to the
  record arguments), or lift the limit.

### F8: G9's extra record must be a duplicate
- UNIT: G9.
- VERDICT: Low, VERIFIED. New in r2.
- REASON: "An extra `get_parser_config`" that differs from every present record also fails a set comparator, so G9 as
  written does not prove a multiset.
- SCOPE: G9. Use a duplicate of an identical record.

### F9: an empty `chunk_method` computes defaults but records nothing
- UNIT: R9 recorder rule (Q1).
- VERDICT: Low, VERIFIED. Pre-existing; reached only through the helper.
- REASON:
  - `GetParserConfig("")` computes the naive defaults (parser_config.go:122-125).
  - The plan's write carries `DefaultsFor: ""`, which is the "unset" sentinel. The record is never emitted, and
    `ApplyConfigWrite` takes the non-defaults branch.
  - The PATCH cannot reach it (the `truthy(chunkMethod)` gate at document.go:569). No committed helper case uses `""`.
- SCOPE: Record it as known, or carry the method in a separate flag. No change needed for U7-G.

### F10: no cell pins `_vision_change_decision`'s case matrix
- UNIT: R9 `_vision_change_decision` helper.
- VERDICT: Low, VERIFIED. New in r2.
- REASON:
  - R9 binds a matrix: each V7 input × {0/0, 0/legacy, current > 0}, the inert cells, S2 off→on, and both stage
    raises.
  - G5 only reports those cases as "new", and G7 runs whatever cases exist. B23 binds Go to a table transcribed from
    prod, not to the generator's case set.
  - A generator that drops a row passes every G cell.
- SCOPE: G5 or G10. Add a sidecar assertion (or a G5 check) that lists the matrix's case names.

## Answers to the questions

1. Truthful. For every executed plan, "the plan holds a `DefaultsFor` write" holds exactly when Go called
   `GetParserConfig`. That covers the PATCH and the helper, the refused helper reset (prod computes the defaults first,
   at document_api_service.py:124, so the measured extra call is matched), and the no-reset deferred case (measured:
   "stored config empty, chunk_method with empty parser_config", the same multiset). The exceptions are F9 (an empty
   method, helper only, pre-existing) and F1 (truthful about Go, but a prod-parity difference that no row or case
   catches).
2. The comparator is sufficient for every measured position-only difference. It is narrow: only the PATCH and helper
   families record `get_parser_config` (golden scan), and the call is pure (api_utils.py:442), so its position hides
   no effect. G7 still fails on F2, F3 (if the list is passed) and F4, which are fixture issues, not comparator
   issues.
3. The cells and mutants bite as stated, with these gaps:
   - F1 has no cell.
   - G4's expected result is wrong (F2).
   - G3's input is under-specified (F6).
   - G9 needs a duplicate (F8).
   - The decision matrix has no cell (F10).
   - The three stale generator texts and the docstring convention are prose and need no cell.
4. G8 is sound. Go's two write records against prod's one are effect-equal by source reading: `ApplyConfigWrite`
   writes nothing for the empty merge (parser_config.go:429), then the defaults write lands. A case-specific
   `lab_output` is the right instrument. The register entry it names does not exist yet, and §5's on-close list
   carries only §2 C2's entry, so add it there; G10 already expects "any G8 entry".

## Verified clean
- The measured shape B claims match the artifacts: 21 RC-120 cases equal; the refused helper reset gains only
  `get_parser_config` and records no write; the 6 PATCH and 6 helper moves; the 2 residues; the guard flip; 17 missing
  (shape_b_diff_cases_output.txt, shape_b_differing_cases.txt).
- The probe journal (shape_b_probe_f3_4.json) matches prod's route. Its `carry_config` is True and its carry is
  non-empty, so F5 does not touch it.
- The mutant "the runner records `get_parser_config` at the write again" is killed by the refused helper case under
  the multiset. "The comparator relaxes every call's order" is killed by G9's swapped reset and write.
- Moving the `get_parser_config` record out of `docRecorder.WriteParserConfig` affects no non-golden test.

## Tests touched
None run (design review).

## Remaining risk (round 2, final)
- F1: a regression from r1c's new recording rule. It is latent: no case exists, and the gate does not see it.
- F2, F3, F4, F6: design-level regressions in U7-G's fixtures. Each fails G7 or G3 visibly, but F2, F3 and F6 would
  route through a needless class-(c) escalation.
- F5: a fidelity gap introduced by shape B. It hides no effect.
- F7, F8, F10: gate-strength gaps in the new cells.
- Pre-existing: F9; G8's extra no-op write; Go's late config write on partial failure (§2 C2, register entry pending).

## Verdict
SHIP-WITH-FIXES. Fix F1, F2 and F4 in R9, §3 and §4 before U7-G starts. F3 and F5-F10 are small text or cell
additions.

## Lead disposition (2026-12-07, design r1d)

All ten applied (claims F1-F4, F6 re-read in the vendored code by the lead). F1: fix (a), a declared case, no
recorder rule. F2: helper residues of the port boundary are declared `lab_output`, the route family is the parity
gate. F3: `deferred_defaults=None`. F4: both stage-raise-with-points cells declared. F5: the stub records under the
apply condition; G5 re-measures. F6: input named. F7: full listing. F8: duplicate record. F9: recorded, pre-existing.
F10: fixed case-name list. Review closed at two rounds; remaining risk in design §7.
