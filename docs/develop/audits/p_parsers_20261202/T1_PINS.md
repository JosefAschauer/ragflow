# P-PARSERS T1 pins: checklist and results (2026-12-02)

The pin table of `T1_DESIGN.md` section 9, one row per pin. Each pin is written, run green, then its mutation is
applied (as a read-only overlay or a scoped edit that is reverted) and the pin must fail. Columns: tier and file,
green (yes/no), mutant failed (yes/no), and the evidence (test name, the mutant's failing assertion).

Tiers: "unit" = `bash build.sh --test` (via `docker/go-lab-test.sh` from the worktree); "lab" = the sidecar module in
the lab runtime with the worktree's `vision_sidecar` mounted as `/sidecar`; "host" = the named file under host
Python.

Status legend: TODO, GREEN (green, mutant not yet run), DONE (green and mutant failed), REWORKED, NOT RUN (reason).

## 9.1 Verdict (U1)

| Pin | Tier, file | Green | Mutant failed | Evidence |
|---|---|---|---|---|
| V1 | lab, test_canonical_plan.py, test_canonical_admit.py | yes | yes | `ForkPlanTests.test_figure_description_verdict`, `AdmitModeTests.test_figure_verdict_cases` (golden cases "V1 ..."). Mutant V1a (refusal re-added in `admission`): 6 subtest failures (V1 x2, V5 in both tests). Mutant V1b (predicate returns `False`): failures in both tests |
| V2 | lab, same | yes | yes | case "V2 EPUB, default set"; also `test_epub_layout_and_figure_description`. Mutant (drop `is_epub` test): 2 failures |
| V3 | lab, same | yes | yes | case "V3 Docling PDF, default set". Mutant (drop the layout test): 2 failures |
| V4 | lab, same | yes | yes | cases "V4 ... empty", "V4 ... null". Mutant (drop the emptiness test): 4 failures |
| V4b | lab, same; unit for the Go half (R7) | yes | yes | case "V4b ... spaces only" (flag true). Mutant (strip the name): failures in both tests. Go half: see R7 |
| V5 | lab, same | yes | yes | case "V5 ... layout absent". Mutant (default `"Docling"`): failures in both tests |
| V6 | lab, test_canonical_admit.py (`FrameTests.test_verdict_self_check`); unit `TestCheckAdmitResult` | yes | yes | Mutant V6 (drop the key from `check_verdict`'s invalid rule): 1 failure. Mutant V6b (`not_judged` sets `True`): 1 error. Go mutant V6g (drop `*v.FigureDescription` from the invalid rule): `invalid beside figure_description: admitted` |
| V7 | unit, plan_test.go, admit_test.go; lab `PlanBoundaryTests.test_result_shape` | yes | yes | V7a (`len(m) != 11`): `good plan = <nil>, invalid result`. V7b (key dropped from `verdictKeys`): `verdict keys`. V7c (key dropped from the non-null list): `figure_description null: err = <nil>`. V7p (sidecar: drop the bool check in `serialize_plan_result`): 3 failures |
| V8 | lab + unit, figure_verdict_cases.json | yes | yes | Go `TestFigureVerdictCasesPlan`, `TestFigureVerdictCasesAdmit`, `TestPlanEnrichmentGolden` (every enrichment case now carries the flag). Mutant V8 (Go json tag `figure_descriptions`): `TestPlanEnrichmentGolden` and `TestFigureVerdictCasesPlan` fail. Python side: the V1-V5 mutants above |

## 9.2 Go resolver (U2), unit, chatmodel_test.go

| Pin | Green | Mutant failed | Evidence |
|---|---|---|---|
| R1 | TODO | TODO | |
| R2 | TODO | TODO | |
| R3 | TODO | TODO | |
| R4 | TODO | TODO | |
| R5 | TODO | TODO | |
| R6 | TODO | TODO | |
| R7 | TODO | TODO | |
| R8 | TODO | TODO | |
| R8c | TODO | TODO | |
| R8d | TODO | TODO | |
| R8e | TODO | TODO | |
| R8f | TODO | TODO | |
| R8b | TODO | TODO | |
| R9 | TODO | TODO | |
| R10 | TODO | TODO | |
| R11 | TODO | TODO | |
| R12 | TODO | TODO | |

## 9.3 Go wiring (U5), unit, internal/ingestion/forkrun

| Pin | Green | Mutant failed | Evidence |
|---|---|---|---|
| A1 | TODO | TODO | |
| A2 | TODO | TODO | |
| A3 | TODO | TODO | |
| A4 | TODO | TODO | |
| A5 | TODO | TODO | |
| A6 | TODO | TODO | |
| A7 | TODO | TODO | |
| A8 | TODO | TODO | |
| A9 | TODO | TODO | |
| A10 | TODO | TODO | |
| G1 | TODO | TODO | |
| A11 | TODO | TODO | |
| G2 | TODO | TODO | |
| G3 | TODO | TODO | |

## 9.4 Sidecar slot and guard (U3), test_canonical.py

| Pin | Green | Mutant failed | Evidence |
|---|---|---|---|
| S1 | TODO | TODO | |
| S2 | TODO | TODO | |
| S3 | TODO | TODO | |
| S4 | TODO | TODO | |
| S5 | TODO | TODO | |
| S6 | TODO | TODO | |
| S7 | TODO | TODO | |
| S8 | TODO | TODO | |
| S9 | TODO | TODO | |
| S10 | TODO | TODO | |
| S11 | TODO | TODO | |
| S12 | TODO | TODO | |
| S13 | TODO | TODO | |

## 9.5 Adapters and layers (U3, U4, U6), lab, test_canonical_figure.py unless noted

| Pin | Green | Mutant failed | Evidence |
|---|---|---|---|
| E1 | TODO | TODO | |
| E2 | TODO | TODO | |
| E3 | TODO | TODO | |
| F0 | TODO | TODO | |
| F1 | TODO | TODO | |
| L1a | TODO | TODO | |
| L1b | TODO | TODO | |
| L1c | TODO | TODO | |
| L2-hang (before the wrapper: must hang) | TODO | n/a | |
| L2-hang | TODO | TODO | |
| L3 | TODO | none by design | |
| L4-hang (before the wrapper: must hang) | TODO | n/a | |
| L4-hang | TODO | TODO | |
| L-cancel | TODO | TODO | |
| L5 (host, test_canonical.py) | TODO | TODO | |
| L6 (host, test_canonical.py) | TODO | TODO | |
| L7 (host, test_canonical.py) | TODO | TODO | |
| DF1 | TODO | TODO | |

## 9.6 Full pipeline

| Pin | Status |
|---|---|
| O1 to O4 | TODO |

## Q12 observations

- L-cancel timing and request count: TODO
- Clean child exit in every launcher pin: TODO
- L3 trigger: TODO
