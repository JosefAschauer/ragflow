# P-RC267: `prc267/go` rebased onto U0 (2026-12-07)

Handover `handover_20261207_lab_next.md` item 1 (06o item 2, 06n item 3, 06j item 5). Worktree
`/home/jo/rf/ragflow_go-prc267u0`. Nothing here reaches `spike/go-qdrant-rc1` or the main checkout (PLAN D4).

## 1. Rebase

- Old tip `bee07f00c`, kept as tag `prc267-go-pre-u0-rebase`. Onto `u0/revendor` `6e707ad8d`. Merge base `b20d77cfc`.
- 19 of 19 commits are patch-identical (`git range-diff`, all `=`). The rebased tip `3521b1f4d` has tree `36132afff`,
  which equals the trial `git merge-tree` of the two branches. There were no conflicts. Four files are changed on both
  sides: `CANONICAL.md`, `QUERY.md`, `test_canonical_answer.py` and `test_canonical_query.py`.
- Old → new ids: `idmap.txt`. Records that cite U1-U4 commit ids (`u3_*`, `u4_*`, PLAN §7, the u0 DESIGN) name the
  old ids; map them through that file.
- The old worktree `/home/jo/rf/ragflow_go-prc267` is detached at `bee07f00c` and still holds the uncommitted U4
  trial vendor. It is no longer needed for P-RC267 work; the trial is superseded by the U0 vendor.

## 2. Binding fixes (commits on top)

| Commit | Requirement | Change |
|---|---|---|
| `52d8687da` | u0 DESIGN §3 (abstain row, sol r1 #6); 06o item 2; `u0x_triggers.md` F4 | `test_canonical_enrich` double: `index_exist_strict`, journaled with the name it is asked. Q4 probe cell. RC-489 lab cell |
| `f08e73deb` | u0 DESIGN §3; `u0p_record.md` §4 | `plan_enrichment_golden.json`: the `vision_rag.py` digest moves to the U0 bytes (`cb5ca13f…`), after `test_enrichment_verdict_equals_the_forks_functions` passed at the rebased tip. The DESIGN cites it as `:986`; at `f08e73deb` it is `test_canonical_plan.py:1109` (sol r1). `constants.py` is unchanged |
| this commit | sol r1 F1, F2; gate §3 | F1: `LabProbeFailureTests` gets the lab-runtime skip that every other lab class has. F2: the RC-489 cell now models a **transient** failure. The first existence read of the text index fails, whichever probe makes it: strict raises, non-strict answers False, as the store's non-raising probe does. Later reads answer. `q1_retrieval_goldens.json`: `vendored_source_head` re-pinned to `de13f98db` (§3) |

The RC-489 cell is its own class, because one more spec in `LabEnrichTests` pushes the child's argv JSON past the
kernel's per-argument limit (`OSError: [Errno 7] Argument list too long`).

### Mutants (scratch copies, manifest `sha256`/`bytes` updated; `mutant.py`)

| Mutant | Cell | Result on the final pin set |
|---|---|---|
| Q4: `task_handler.py:920`, `:923` `vision_generation=vision_stamp + 1` | `test_vision_document_writes_the_vision_group_and_deletes_the_text_twin` | the only failure: `'ragflow_tenant_kb_g17_vision' not found in ['ragflow_tenant', 'ragflow_tenant', 'ragflow_tenant_kb_g18_vision']` |
| RC-489: `artifact_enrichment.py:163` `index_exist_strict` → `index_exist` | `test_a_failed_text_probe_fails_the_run_before_any_delete_or_stamp` | the only failure: the run ends `done` with "1 stale GROUP points GC'd". That is the defect itself |

## 3. Gate (per-id outcomes; U0-X method)

- **Sidecar:** all 48 discovered modules, one process each, in the lab image with the worktree mounted
  (`run_suite.sh` and `parse_suite.py` from `u0x/` on `u0/revendor`; the parser's count check passes). 46 modules
  were run at `f08e73deb`. `test_canonical_enrich` and `test_retrieval_goldens` were re-run at `cd3cc3bad`'s bytes,
  the only files that changed after `f08e73deb`. No other module reads the header key that changed:
  `test_canonical_query.py`, `harness/q1_fake_gateway.py` and `internal/forkquery/route` read the golden but not
  `vendored_source_head`. "Before" is U0-X's `u0x/suite_after.json` (`u0/revendor`). "After" is `suite_tip.json`
  (the per-id outcomes; the "before" for U5-U10). Diff: `suite_diff_u0_vs_tip.tsv` (`compare.py`, classes from
  `u0x/classes.tsv`).
  - There is no pass → fail and no unclassed change; the module sets are equal (48/48).
  - 84 of 84 class-(a) ids went to ok: S-ENR 26, S-PLAN 33, S-QRY 16, S-IDX 5, S-PRB 2, S-VG 1, fixture 1. The
    class-(b) "blocked by (a)" id went to ok. No class-(a)/(b) id is open.
  - 18 new ids (the U3/U4 pins and this unit's cells): ok.
  - The fixture id `test_retrieval_goldens…test_goldens_are_what_the_vendored_route_answers` still failed at
    `f08e73deb`. Every case was equal; only the header's `vendored_source_head` differed (`22bb6433…` vs
    `de13f98db…`). This was confirmed by regenerating the golden in the lab image: cases equal, one differing key.
    It is a re-vendor header re-pin, made in `cd3cc3bad`.
  - Still red, as classed by U0-X and unchanged by id:
    - `test_canonical_plan` `test_effective_config_mirrors_the_datasets_defaulted_keys` (c, RC-357/U8);
    - `test_canonical_validate` (c, U7/U8 route drift);
    - `test_fork_settings_golden` (c, U7/U8);
    - `test_q1e_window` (environment, failing before U0 too).
- **Final pin set:** `test_canonical_enrich` 104 ran, OK; `test_retrieval_goldens` 13 ran, OK (1 skip).
- **U4 §1.4 trial-only rows:**
  - every class-(a) row now passes;
  - the class-(b) rows are U0's re-pins, which pass on `u0/revendor`, or U7/U8's (above).
- **Go** (`docker/go-lab-test.sh`, `build-u2adm`, at `3521b1f4d`): the U0-X package set plus `entity`, `engine/qdrant`,
  `dao`, `cli`, `cmd` and `internal/admin`. Exit 0, 0 `FAIL` lines. At `f08e73deb`, `internal/visioncanonical`
  (which reads `plan_enrichment_golden.json`) passes; it reads only the golden's cases. At `cd3cc3bad`,
  `internal/forkquery/route` (reads `q1_retrieval_goldens.json`) and `internal/forkquery` pass.
- **Go, all tags compile-only** (`-tags cgo,static,integration,manual,e2e,linux -run XXX_none ./internal/... ./cmd/...`
  at `cd3cc3bad`): every package compiles except `internal/ingestion/task` (`pipeline_e2e_test.go:75,99`,
  `NewEngine` without `ctx`). That is RC-497, pre-existing at `b20d77cfc`, unchanged here. U0's own Go changes since
  `b20d77cfc` (think-tag, `service/chunk`, `service/document`, `storage`, …) are covered by this compile and by the
  unit run of `./internal/service/...`. No real-service tier was re-run: prc267's integration pins (U1 migrate, U3)
  read no file that U0 changed.
- **Forktest (U0-X's vendored fork tests):** not re-run. `vision_sidecar/vendor`, `manifest.json` and
  `harness/forktest.sh` are byte-identical to `u0/revendor` (`git diff --quiet`), and forktest copies only
  `/sidecar/vendor`. So U0-X's result stands.
- **`vendor_tool.py verify`:** `verified: true`, 1452 files. The two `missing_local_imports` (`deepdoc.vision.dla_cli`,
  `rag.svr.jina_server`) are identical on `u0/revendor`.
- **pyright** `--project vision_sidecar/pyrightconfig.lab.json` at `cd3cc3bad`: 0 errors.

## 4. Review

- `review_sol_r1.md` (gpt-6.2-sol, `TIER: regular`, the diff `3521b1f4d..f08e73deb`): APPROVE WITH CHANGES.
  - F1 and F2 were verified and applied as the reviewer's option (a). The mutant was re-run, and it now fails the cell
    on the defect's own effect (GC delete).
  - The line citation was corrected (§2).
- `review_sol_r2.md` (round 2 of 2, the diff `f08e73deb..cd3cc3bad`): SHIP, no findings.
  - `first_read_fails` changes no other spec.
  - The golden change is byte-identical to a one-key replacement.
  - Remaining risk, not a regression: the cell infers "the loader probed strictly" from the run failing; it has no
    direct assertion. An earlier text read added later would turn it red, not pass silently.

## 5. Next

U5-U10 on this branch (PLAN §3 order), then U12 → U11b → U11. RC-489 stays B until U12 (this cell is its lab pin).
