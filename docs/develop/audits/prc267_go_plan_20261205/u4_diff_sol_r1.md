# P-RC267 U4 diff review, sol r1 (2026-12-06)

Reviewer: codex gpt-6.2-sol (profile: default), Codex app 0.174.0, read-only sandbox. Every finding below was
re-checked against the code by the invoking reviewer agent.
Scope: `git diff 07c7402df..aa76c0d8a` in `/home/jo/rf/ragflow_go-prc267` (code `05d0c7f67`, record `d1d3c624f`,
`aa76c0d8a`). The uncommitted trial vendor (prod pin `55f918263`) is the reference for the vendored code and is not
reviewed. Codex left the tree unchanged: `git status` shows only the trial vendor plus `.codegraph/` and `.serena/`.

## Impact checked

CodeGraph is initialized in the worktree. `codegraph callers` and `impact` were run on each symbol below.

| Symbol | Callers / readers found | Checked |
|---|---|---|
| `forkTask` (runner.go:1134) | `run` :508, `checkAdmission` :552, `canonicalRange` :579, `PrepareEnrich` enrich.go:186; tests `TestAdmissionEstimatesTheTaskItSends`, `TestVisionGenerationWireGolden` | all four production callers pass an explicit `int32`: `run`, `checkAdmission` and `canonicalRange` pass the `ProfileSnapshot` value (runner.go:317), `PrepareEnrich` passes `v.VisionGeneration` |
| `planRequest` (runner.go:1122) | `run` :381, `EnrichmentBackfill.queueSource` enrichment.go:951; tests | both pass the snapshot value; the backfill writes the same value into the verdict (enrichment.go:962) |
| `checkAdmission` | `run` :398, the test | the snapshot is forwarded |
| `canonicalRange` | `run` :467; figure, extras and admission tests | the snapshot is forwarded |
| `PrepareEnrich` | 7 tests, `runEnrich` | the verdict's value is used for the task (:186) and for the collection (:211) |
| `visualGraphRequest` | `VisualGraph` visualgraph.go:180, :211; tests | the scope takes `in.VisionGeneration`, set from `ProfileSnapshot` (visualgraph.go:126) |
| `frameKB` / `FrameKBs` | `route.retrieve` route.go:715 | the field is copied. **`DBStore.knowledgebases` (store.go:107) does not select `k.vision_generation`**, so live frames carry 0. This is deferred to U5 (builder enum G33, record §7 O3) and is not a finding; see Gaps |
| `FrameKB` | `RetrieveFrame`, `forkanswer.AnswerFrame`, `assertFrame` | JSON tag `vision_generation`; the sidecar `KB_FIELDS` has it |
| `PlanRequest` | `planRequest`, `CallPlan`, `planTake`, `admit_integration_test.go:91` (zero value; the sidecar admits 0) | `CallPlan` refuses a negative value |
| `VisualGraphScope` | `visualGraphRequest`, `validVGRequest`, `TestVisualGraphWireFieldsMatchTheSidecar` | `validVisualGraphRequest` refuses a negative value |

Sidecar sites (grep): `generation_fields` is used by `read_plan_request`, `read_vg_request` (scope) and
`canonical_query.read_kbs`, which query, probe and answer share. `vision_generation(..., "task_vision_generation")` is
used by `read_index_request` and `read_enrich_request`. The adapters are `PlanRecorder.get_vision_state`,
`canonical_vg.generation_lookup`, `canonical_enrich.generation_lookup` and `install_kb_adapters.kb_vision_generations`.
The vendored callers of `task_vision_generation(task)` are `task_executor.py` :1769, :1869, :1899, :1909 and :3609,
`artifact_enrichment.py:1778` and `task_handler.py:766`.

## Findings

### F1. The value check's position after `fields()` has no pin

- **UNIT:** U4 sidecar pins (D-U4-6)
- **VERDICT:** Low, VERIFIED
- **REASON:** D-U4-6 fixes the order as name, then `fields()`, then value, and the code follows it
  (`canonical.py:80-86`). The pins check only the first step: a missing key is refused by name, and P1 and P26 kill
  mutants of that step. No cell has a bad value together with a wrong key set. If the value check moves ahead of
  `fields()`, every pin still passes. Codex applied that reorder in memory, and all three refusal tests passed.
  A request with `vision_generation: true` and an extra key would then answer `vision_generation` where the design
  requires `envelope_fields`. The mutant table in §4 has no mutant for this reorder.
- **EVIDENCE:** `vision_sidecar/canonical.py:80-86`; `test_canonical_plan.py:140-149`;
  `test_canonical_vg.py:76-89`; `test_canonical_query.py:374-385`; `u4_implementation.md` §4 (P1 and P26 are the only
  order mutants).
- **SCOPE:** tests only. Add one cell per site (plan, vg scope, frame row) with `vision_generation=True` and an extra
  or missing other key, expecting `envelope_fields`.

### F2. The Go-recorded plan request never reaches `read_plan_request`

- **UNIT:** U4 Q15 golden (sidecar half)
- **VERDICT:** Low, VERIFIED
- **REASON:** For the plan request, `test_plan_request` checks the golden's key set and copies only
  `golden["vision_generation"]` into a request that Python builds. The bytes Go recorded are never read by the real
  reader. The vg scope, task and frame-row cells do pass their Go shapes through the real readers. Codex passed the
  committed `plan_request` object to `read_plan_request` and got `source_digest`, because the golden's `sha256` is
  `"x"`. The golden test still passes. This weakens Q15's claim for this one shape: a Go-side type or encoding change
  to `VisionGeneration` inside the plan request would still be caught by the Go byte compare, but no sidecar reader
  would see it.
- **EVIDENCE:** `vision_sidecar/test_canonical_plan.py:285-290`;
  `internal/ingestion/forkrun/vision_generation_wire_test.go:190-191` (`SHA256: "x"`, `BytesB64: "QUJD"`);
  `vision_sidecar/testdata/go_vision_generation_wire.json` (the `plan_request.source`).
- **SCOPE:** test and golden only. Either have Go record a self-consistent source (a real sha256 of the bytes and a
  matching doc size and name) and feed the whole `plan_request` to `read_plan_request`, or overlay the golden's
  `vision_generation`, `scope` and `source` on the Python request. The first option makes Q15 hold as written.

### F3. No pin checks the generation `run` passes to `checkAdmission`

- **UNIT:** U4 Go pins (Q1 admission cell)
- **VERDICT:** Low, VERIFIED (static; Codex reported the same)
- **REASON:** `TestAdmissionEstimatesTheTaskItSends` calls `checkAdmission` directly with `wireGeneration`. That pins
  the estimate inside the function: mutant G4 passes 0 inside `checkAdmission`. It does not pin the argument `run`
  passes at `runner.go:398`. A mutant that passes `in.KB.VisionGeneration` (the decoy) or 0 there was not in the
  §4 table, and no U4 pin was found that would kill it. The code is correct today: `run` passes the snapshot.
  Two further limits:
  - The pin's guard (`:119`) compares 17 only with 0. It also covers the decoy 3 only because 3 and 0 have the same
    digit count.
  - The vg-scope and frame-row Go pins have no KB-struct decoy. Their inputs carry no KB struct, so a decoy would
    not apply there.
- **EVIDENCE:** `internal/ingestion/forkrun/runner.go:395-399`; `vision_generation_wire_test.go:96-130`;
  `u4_implementation.md` §4 (G4).
- **SCOPE:** tests only. Drive the admission cell through `Run` with a refusing admission and the KB struct at the
  decoy, or add a mutant at `runner.go:398` to the table.

No other finding. All in-memory mutations (F1, F2) were run by Codex. The invoking agent confirmed both statically:
- F1: there is no cell with a bad value and a wrong key set.
- F2: `read_source` refuses a digest that does not match the bytes with `source_digest` (`canonical.py:242-243`).

## Answers to the narrow questions

1. **D-U4-6 order.** Name check strictly before `fields()`: yes, `generation_fields` (`canonical.py:80-86`) runs
   `isinstance(value, dict) and "vision_generation" not in value`, then `fields`, then the value. It is used by all
   three closed sites. The missing-key cells bite: the plan pop cell, the vg cells `scope={tenant,kb}` and
   `{tenant,kb,doc_id}`, and the query cells (absent, and absent plus `extra`). A reorder that lets `fields()` run
   first gives `envelope_fields` and fails them (P1, and Codex's in-memory reorder). The present-key
   `envelope_fields` cells are real: plan `pop("composite_models")`, vg `scope + doc_id` with a valid generation, and
   the pre-existing query `with_kb(extra=1)`. P26 kills a mutant that would answer `vision_generation` there. The
   value-after-`fields()` step has no pin (F1).
2. **Value checks.** Yes. `canonical.vision_generation` uses `type(value) is not int` (refuses bool, float, str and
   None) and `0 <= value <= 2147483647`, with no default or coercion. It covers plan, vg, the frame row (query, probe
   and answer) and the index and enrich task readers. Index (`canonical_index.py:240`) and enrich
   (`canonical_enrich.py:293`) use `task.get(...)`, so absent and bad values raise the same
   `task_vision_generation`. The check runs inside the reader, before `check_inputs`, the gateway and any installer;
   it follows `task` being confirmed a dict. Each code has a pin with 7 cells, including None and float.
   Five reader functions check the value:
   - `read_plan_request`;
   - `read_vg_request`;
   - `read_kbs`, which query uses through `read_request` (`canonical_query.py:246`), probe through `cq.read_request`
     (`canonical_probe.py:59`), and answer directly (`canonical_answer.py:447`);
   - `read_index_request`;
   - `read_enrich_request`.

   The parse reader passes the key through unchecked by design (C4, D-U4-1).
3. **Adapters.** Plan `get_vision_state` answers `(deepcopy(kb_parser_config) or {}, N)` for the scope's kb only
   (`kb_scope` otherwise). This matches the vendored `(row.parser_config or {}, int(row.vision_generation))`
   (`knowledgebase_service.py:428-433`). The vg and enrich `get_vision_generation` answer the scope's dataset only
   (`dataset_scope` / `kb_scope`). Query, probe and answer `get_vision_generations` drop empty ids, omit ids outside
   the frame, and answer `{}` for no ids. This matches prod (`knowledgebase_service.py:495-500`); the dict order is
   request order rather than primary-key order, and every consumer reads by key. Leaks: plan, vg and enrich run one
   child per request. `CallPlan`, `CallVisualGraph` and `CallEnrich` each call `runProcess`, which runs
   `exec.CommandContext` (`visioncanonical/caller.go:86`). The plan patch replaces `ts.KnowledgebaseService` with a
   per-run `Closed` class. The enrich
   test harness adds `KnowledgebaseService.get_vision_generation` to `PATCHED`, so `ORIGINALS` restores it
   (`test_canonical_enrich.py:1218-1226`, `:1431`). The query, probe and answer adapter reads `current().rows`. It
   raises `query_unbound` when nothing is bound, and the pin at `test_canonical_query.py:651` covers it. The
   long-lived workers clear the binding after each request:
   - query: `canonical_query.py:785`, in a `finally`;
   - probe: `canonical_probe.py:244-245`;
   - answer: `bound.__exit__`, `canonical_answer.py:456-457`.
4. **Go plumbing.** Explicit `int32` parameter through `planRequest`, `forkTask`, `checkAdmission` and
   `canonicalRange`. There is no field on `Input`. No `forkTask` caller reads `entity.Knowledgebase.VisionGeneration`:
   a grep of `in.KB.VisionGeneration` in non-test forkrun code finds none. `PrepareEnrich` uses `v.VisionGeneration`
   (the verdict's). The backfill passes the `ProfileSnapshot` value to `planRequest` and to the verdict
   (enrichment.go:908, :951, :962). The pins put the KB struct at 3 and the snapshot or verdict at 17 for run, plan,
   parse, index, enrich and backfill. For admission, `canonicalParentBytes = n*15/4`, so one byte of task size
   (17 against 3 or 0) moves the refusal's `Parent`. The guard at `vision_generation_wire_test.go:119` checks
   17 against 0 only. The task, plan, enrich and backfill sites are distinguished from the decoy. The `run` →
   `checkAdmission` argument has no pin, and the vg and frame pins have no decoy (F3).
5. **Goldens.** A semantic diff of all 8 re-recorded JSON files (keys named `vision_generation` stripped at every
   depth, JSON-in-string decoded) is empty. The only other textual changes are the trailing `}` → `},` before each
   added key. None of the 8 files had a `vision_generation` key at `07c7402df` (grep count 0 in each), so stripping
   the key cannot hide a changed value. `go_vision_generation_wire.json` is written by Go (`FORKRUN_UPDATE_GOLDEN=1`, then a byte compare in
   Go). The sidecar parses it and feeds the vg scope, the task (index and enrich) and the frame row to the real
   readers; it does not byte-compare a literal. The plan shape is the exception (F2).
6. **Deviations 3 and 5.** (3) Verified: the figure cases differ from the base only by the added key, so the EPUB
   bytes and hashes are unchanged under the pinned zip clock. (5) `enrichmentRulesDigest` is read only by
   `TestEnrichmentRulesDigest`. The version enters stored identities only as `rules:5` for Go-family codes
   (`enrich_failure.go:181-203`). Child and runner failures carry the child identity, which changes with the
   sidecar bytes. U4's `enrich.go` change adds one task key and changes no Go classifier, setup or gateway-admission
   outcome. A stored `rules:5` verdict neither mismatches nor re-queues. Not raising the version is correct; it is
   not a bug.
7. **Mixed versions (D4).** No compatibility path. The new readers refuse the old shape: a missing key is refused by
   name (`vision_generation` or `task_vision_generation`), never defaulted. The old closed readers (plan, vg, frame)
   refuse the new key with `envelope_fields`. The old open task readers ignore it, and the old vendor does not use
   it. D4 / U12 require one-step deploy of the binary and the sidecar.

## Verified clean

- `generation_fields` order, the bounds, and the bool exclusion.
- Index and enrich refuse before any side effect.
- All four adapters are scoped to their dataset and cannot leak across requests.
- The plan record's stamp check (`ranges()` refuses a row stamp that is not the request's: wrong value, 0, a bool,
  or absent).
- Go explicit-parameter plumbing (no `KB.VisionGeneration` read in non-test forkrun code, by grep), and the negative refusals in `CallPlan` and `validVisualGraphRequest`.
- The golden diffs are the added key only.
- The rules version needs no change.

## Gaps (recorded, not findings)

- `route.DBStore.knowledgebases` (`internal/forkquery/route/store.go:107-133`) does not select
  `k.vision_generation`. Every live query, probe and answer frame therefore carries 0, and the core names the g0
  collection. This is planned for U5 (builder enum G33, record §7 O3). U4 must not deploy without U5; D4 / U12
  already make the deploy a single R2 step.
- O8 (harness drivers that build g0 names) is unchanged and out of scope.

## Tests touched

The invoking agent ran no suites; the lead's results stand. Codex ran 11 targeted sidecar test ids (all passed) and
applied in-memory mutations for F1 and F2 (Codex-run, not repeated by the invoking agent).

## Verdict

**SHIP WITH FIXES.** F1, F2 and F3 are Low and touch tests only. None is a runtime defect.
