# Review r1 of DESIGN.md (U0 re-vendor at de13f98db)

Reviewer: codex gpt-6.2-sol (profile: default), retry run 2026-12-06; every finding re-verified in-model against the
code (read-only; `git status --short` in the u0 worktree shows only this file as new).
Raw Codex output: session scratchpad `codex_u0_design.out` (not kept).

## Impact checked

- `plan_update` (`vision_sidecar/vendor_tool.py:942`): codegraph callers -> `update` (:1058) only. Literal callers:
  `u0_revendor_20261206/dryrun_all.py`, `revendor_enum_20261205/dryrun.py` (both dry runs, no new arguments).
- `update`: `main` (:1125); `test_vendor.py` `run_update`/`refuses` (:751-754); prc267 `u4_trial_vendor/recipe.py:76`.
- `record_lab_changes` (:1073): `test_vendor.py:581-592`, `:749`; `test_q1e3_prodbug.py:765`; R1
  `r1_revendor_20261206/scripts/record_lab_changes.py:21`. Unchanged by §2.1, outside the new path.
- Guards and pins reached: `nothing to retire` (:988-991) pinned by `test_vendor.py:907` (pin 6b); module-key demand
  (:1030-1036, review r1 F6); `CLOSURE_RESIDUE` (`test_vendor.py:544-566`); main's retire/path check (:1123-1124).
- `NextThinkDelta` (`internal/service/think_tag.go:194`): callers = `StreamThinkTagDelta` (:390) + tests; Codex
  impact: 20 affected symbols (stream wrapper, chat pipeline, agent emitter, ask service).
- `load_ordered_chunks_for_enrichment` (fork de13 `artifact_enrichment.py:163` strict probe): canonical enrich and
  the abstain export (`canonical_abstain.py:324`).
- Merges spot-checked in-model (`git merge-file`, base = blob matching `fork_sha256`): dataset_api_service 5
  conflicts; task_handler 0; task_executor 0; vision_rag 1 conflict, fork side == fork blob; dialog_service (base
  `32e0cbfe3`) fork side == fork blob. Codex reconstructed all eight: all §2.2 outcomes hold.

## Findings

| # | UNIT | Sev | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|---|
| 1 | U0-T/U0-B | Medium | FIX (was F-A) | `--accept-closure KEY` names "the key the refusal prints", but the refusal prints `closure_message` prose; `key_text` appears only in the success report. A bare key without count could also waive more occurrences than the two reviewed. Print `key_text(key, excess)` in each refusal; accept key AND count exactly. Codex's reconstruction: exactly two keys introduced, each x1 (`attribute` document_service.TaskService; `call` vision_index_name 3 positional). | vendor_tool.py:910-927, :1041-1044 (`introduced` :1042 vs `refusals` :1043); dryrun_all_de13.json:2-5 | §2.1 item 3, §2.4 |
| 2 | U0-T | Medium | FIX (was F-C) | Acceptance as written can waive a `module` key, which the tool deliberately demands every update when the fork supplies the module (r1 F6). Restrict acceptance to non-module rules; pin that it cannot override a module refusal. | vendor_tool.py:1030-1036 | §2.1 item 3 |
| 3 | U0-T | Medium | FIX (was F-B) | `--retire-lab-change` is always named, so "allowed only when named" deletes the unmoved-retire refusal for every caller and inverts pin 6b. Use a separate opt-in (e.g. `--retire-unmoved PATH`) and keep pin 6b. | vendor_tool.py:987-991; test_vendor.py:907 | §2.1 item 2, §2.3 |
| 4 | U0-T/U0-B | Medium | FIX (was F-D) | Re-port inherits reason/register/plan unconditionally. After the fork-side merge, dataset_api_service keeps only the RC-119 delta, but the record lists RC-119, RC-239, RC-247; task_executor's RC-410 hunks become fork bytes yet RC-410 stays. Require reviewed metadata for the surviving delta of each re-port (spec mandatory, validated like `record_lab_changes`). | DESIGN.md:84-86; dryrun_all_de13.json:17-33; u4_design §1.2 row dataset_api_service | §2.1 item 1, §2.2 |
| 5 | U0-R/U0-X | High | FIX (was F-E, corrected) | The §5 fired-trigger list is ENUMERATION §5 (written at 55f) and misses entries registered after it: RC-489 (class A, fix route = this C3-F5 U4 re-vendor) and RC-488 G (trigger "prod's C3-F5 fix is taken at a re-vendor"). RC-498 (C) names no U0 trigger but needs a disposition (prod's `probe_group_gc_indexes` narrows only the probe half). Codex's RC-493 claim is overstated: its trigger is the Go fork reset; record "does not fire; prod inv 317 is the reference fix shape". RC-57 is already in ENUMERATION:289. | register :94, :178-180, :385, :8468-8472, :8504-8530, :8673-8705, RC-493 entry | §5, §5.2, register edit |
| 6 | U0-R/U0-P | Medium | FIX (was F-F) | The abstain export calls the changed loader directly. Go aborts the whole export before `WriteArtifactRecords` (safe; before U0 the swallowed probe returned [] and the doc's prior records could be dropped by the merge). But the test double `Conn` in test_canonical_abstain only has `index_exist`, so the strict call raises AttributeError: a predictable new failure with no U0-P row. Close reach_trace "Not traced" 4 with command.go:188-207 and add the U0-P row (abstain probe-failure cell: export aborts, records intact). Same double issue on prc267 test_canonical_enrich (:1285) is binding on the rebase. | canonical_abstain.py:324; test_canonical_abstain.py:330-336; command.go:188-207; reach_trace.md:46, :83 | reach row 16, §3, rebase handoff |
| 7 | U0-X | High | FIX | Gate runs "the 47" sidecar modules; the tree has 48 (R1 added one). Discover the module list on both sides, require collection/executed counts (an id-only diff misses vanished ids and setup errors), and list by id the allowed class-(a) and (c) failures as binding on the units that clear them (U7/U8 are not cleared by the U1-U4 rebase). Record the known missing-fixture `tests_required` failures (test_sideways_detector_inv316, test_paddleocr_ppocrv6). | `ls vision_sidecar/test_*.py` = 48 (also at 411318905); DESIGN.md:170; r1 README:122 | §5 |
| 8 | U0-P | Medium | FIX | "regenerate with its generator" for plan_enrichment_golden.json: no generator exists. Name the executable check (plan() output equals the golden's cases, `test_enrichment_verdict_equals_the_forks_functions`) before re-pinning the digest. | test_canonical_plan.py:230-232; s5_mutation_log.md:202 | §3 row |
| 9 | U0-B | Low | FIX RATIONALE (was F-G) | Retire of test_rc410_chunk_order.py is right, the reason is wrong: fork vision_rag.py has no get_vision_state/get_vision_generation; the reader is fork document_service.py (resync :281, reads :309, :363), which --all moves (it is "ahead"). Parser-test keeps hold. | `git show de13f98db:api/db/services/document_service.py`; manifest lab_change reason; test_rc410_chunk_order.py:471-473 | §2.3 |
| 10 | U0-R | Low | FIX TEXT | reach_trace row 1 says classification takes `call.Backend` first; ClassifyEnrichment returns done on a stamp match before Backend. The NO GO CHANGE verdict still holds because the strict raise precedes the stamp, so Stamp is empty and Backend decides (WaitUnavailable); this is also how RC-489 gets fixed. State it that way. | enrich_failure.go:313-329 vs :364-370 | reach_trace row 1/16 |
| 11 | U0-T | Low | ADD PINS | Missing pin cells for re-port: FILE equal to the fork blob (degenerate lab change: refuse or point to retire), re-port of a path not vendored, re-port of a path the update does not take (plan_update :971-972 and main :1123-1124 analogues), report bucket in `changed` so `tests_required` covers it; accepted key with a different count. | vendor_tool.py:971-972, :1012, :1053; DESIGN.md:101-107 | §2.1 pins |
| 12 | U0-G | Low | FIX | "Needs U0-B" is not a data dependency (the Go mirror reads no vendored output); U0-G can be designed in parallel and lands with U0 at U12. Its design must enumerate StreamThinkTagDelta's producers: the register calls the prefix check load-bearing for cumulative error tails (C5). | think_tag.go:194, :390; register RC-369 (:6311-6353) | §1, §4 |

## Answers

1. A tool change is needed: --all is the only `source_head` mover; refusals 2-3 come from two new fork tests with no
   exclusion route; retire-then-record fails closure on refusal 1 before `record_lab_changes` runs. Closure over
   landed bytes is better than a transient accept of the real refusal 1. Narrow enough after #1-#4 and #11; no
   writer missed (#Impact).
2. Decisions hold (all eight merges reproduce; the two changed files: dataset_api_service still 5 conflicts, keeps
   RC-119 only; task_handler clean). Retire of test_rc410_chunk_order.py is right; fix the rationale (#9) and the
   metadata (#4).
3. The reach trace is sufficient for reach and Go handling; no full ENUMERATION §0-§5 re-run. It needs the register
   sweep (#5), the abstain closure (#6) and the row-1 wording (#10). Twin checks exist (twin_c3f5_class.md,
   wiki_twin.md, u6_store_twin.md, twin_c3_family.md) and should be cited.
4. Yes: register RC-369 requires the mirror in the same unit; see #12.
5. Not as written: #7, plus #6 and #8 as planned re-pins.

## Verdict

REVISE (doc-only fixes; no route change). Codex verdict: REVISE.
