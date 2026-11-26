# RC-247 lab port: vendor fork `7639b5cf2` + `121177aa2`; Go keys, planner stage step, gateway S23s (2026-11-26)

Register RC-247 (prod: fork `7639b5cf2`, follow-up `121177aa2`, invariant 262, committed, not deployed in prod).
Plan: `plan.md` (FINAL r2; sol r1 REVISE, sol r2 SHIP WITH FIXES). Worktree `/home/jo/rf/ragflow_go-rc247`, branch
`lab/rc247-port`; units on `lab/rc247-ks` (U-K, U-S) and `lab/rc247-g` (U-G), merged `d3b985961`, `de5c3adfd`; code
review fixes `d3779405a`.

## Outcome

- **U-V vendor** (`654e119a4`, `259d0f5bd`): plain blobs at `121177aa2` (`qdrant_conn.py`, `artifact_enrichment.py`,
  `backfill_vision_frames.py`, `backfill_vision_structural.py`, four test files, three new pin files); `vision_rag.py`
  and `dataset_api_service.py` as lab changes carrying only `7639b5cf2`'s hunks (their changed lines equal the fork's;
  `vision_rag.py`'s fork blob also carries `c4ac83413`, held at base with its test, whose AST read of `chat_api.py`
  cannot pass while that file is at base). `plan_enrichment_golden.json` source digest moved.
- **U-K** (`1b50c7813`): the six keys moved from Go `methodIndependentForkKeys` to `visionParserConfigKeys`; the shared
  `fork_settings_golden.json` regenerated (`gen_fork_settings_golden.py`, two new helper pieces: `vision_search_stages`
  26 cases, `_effective_vision_stages` 40 cases). No `PlanConfigs` change: the sidecar overlays from the task's
  `kb_parser_config` (the profile) with the vendored key set; pinned on both sides (P-K3, threshold 0 stays 0).
- **U-S** (`1b50c7813`, `f9a40ccd9`): `qdrant.Client.VisionCollectionState` (exists, `vision_global`, exact
  whole-collection count; every read error and a malformed answer is an error); `planForkVisionSteps` reads it once,
  the existing empty-dataset drop now counts the whole collection (sol F1), and the stage step follows the U2 table on
  the owner's collection. `forkVisionChange` carries `stagesRaised` into the locked re-plan equality. A stored
  infinite `vision_search_stages` is refused (`fork_vision_settings_stages`), as Python's `int()` raises.
- **U-G** (`d13ccf59d`, `d5d4d2940`, `d3779405a`): the gateway admits the split stage 1 as S23s and refuses the old
  single-cascade S23; both branches carry the final MaxSim query and the same stage-1 limit, the nested global limit is
  at least it, the base filter is equal on both and passes the vision leaf. Vision queries are counted per shape
  (`vision_query_S19|S23s|S20`). Shared golden `internal/forkquery/testdata/rc247_stages3_requests.json` recorded from
  the worker (two identical recordings); `recorded_requests.json` V3 replaced by the recorded split sequence. The fake
  gateway evaluates `has_vector` and the union of stage-1 branches; the 80 earlier r36 sequences record identically.
- **RC-266..269 lab reach** (plan U-R): RC-266 reaches (vendored `search.py:524`); RC-267 does not reach the stage step
  (tenant lock held by every collection writer and by the settings route; a run admitted before the save fails the
  settings-generation fence, which every index call re-checks under the lock, `forkrun/sidecar.go:294-299`); RC-268
  no reach (script not vendored);
  RC-269 reaches the sidecar overlay as in prod, no lab dataset has a null six-key.

## Evidence

| Check | Result | File |
|---|---|---|
| `vendor_tool.py update --commit 121177aa2` (11 paths) | 8 updated, 3 new; closure introduced 0, resolved 0 | `update_121177aa2.json` |
| `vendor_tool.py verify` / `provenance` | verified 1378 files; 15 lab changes, 11 files at `121177aa2` | `verify.txt`, `provenance.txt` |
| Host pytest `test_canonical.py test_vendor.py` | 104 passed, 8 skipped (baseline) | `host_pytest.txt` |
| forktest before (main) / after (worktree), 73 files | 35 failed, 1496 passed / 35 failed, 1565 passed; identical failure set; +69 = the three RC-247 pin files | `forktest_*.txt`, `*.failed` |
| forktest `--lab-services`, the one `api.apps` file | collection error `NameError: manager` (RC-142), identical before and after | `forktest_labsvc_*.txt` |
| pyright (lab config), worktree | 6 errors, 10 warnings, as RC-251's run | `pyright.txt` |
| Lab image `test_canonical_plan` after the golden digest | 46 OK | `sidecar_uv/` |
| Go `go-lab-test.sh` forkquery, engine/qdrant, service/dataset, forksettings, ingestion/forkrun, service/document (merged + fixes) | all ok | `go_test_merged.txt` |
| Integration tier on `qdrant-go`, final tree (each package alone, its own prefix) | `TestIntegrationForkVisionStoreStepsOnQdrant`, `TestIntegrationForkVisionStageStepOnQdrant`, `TestVisionStoreQdrant119` PASS; no leftover collections. A first run of both packages in parallel with one shared prefix failed by collection-name collision between the two tests (`go_integration_final_shared_prefix.txt`); not a code defect | `go_integration_final_service_dataset.txt`, `go_integration_final_engine_qdrant.txt` (unit-time run: `go_integration_ks.txt`) |
| Unit tier of every other package with a test fake answering `/exists` (strict `CollectionExists`) | admin, forkeval/..., ingestion/forkindex ok | `go_test_exists_callers.txt` |
| pyright on the final tree | 6 errors, 10 warnings, the same set as U-V's | `pyright_final.txt` |
| Lab image `test_fork_settings_golden` 28 OK, `test_canonical_validate` 31 OK, `test_canonical_query` 72 OK, `test_canonical_probe` 34 OK | unit runs | `py_*_ks.txt`, `sidecar_g/` |
| Mutants U-K/U-S | 15 killed (M5, M8 only by the integration tier: the unit fake has no other-dataset points) | `mutants_ks/` |
| Mutants U-G | 14 gateway + 4 fake killed | `mutants_g/` |
| Mutants of the review fixes | final query unchecked, global limit unchecked, missing exists flag, info without vectors: each killed by its cell | `mutants_review/` |
| Build | `build.sh --go` from `d3779405a`, offline builder, root `build-u2adm`, output `bin-rc247`, sha256 `475d3e532f4dcfc2`, Ubuntu LLD 20.1.8; `--api`, `--ingestor`, `--admin --help` print usage | `deploy/build.txt`, `deploy/help-*.txt` |

| Sidecar lab-runtime suite (41 modules, `run_sidecar_g.sh`) | as RC-251's: only `test_q1e_window` (19, pre-existing); `test_fork_embedding_check` first failed on the golden's `source_sha256` of the RC-247 `dataset_api_service.py` (function unchanged), green after the regenerated golden (byte-equal to its generator); `test_canonical_query` re-run after the review fix, 72 OK | `sidecar_suite_run.txt`, `sidecar_suite/`, `sidecar_suite_rerun/` |

## Deploy

2026-11-26 13:57Z.

- Preflight 13:57:01Z (`deploy/preflight.txt`): 0 active `ingestion_task` rows (COMPLETED 142, FAILED 14, STOPPED 4);
  `task` rows below 1: the 31 `artifact_enrichment` and 3 `visual_graph_due` (by design).
- Order (plan, sol F6): api, ingestor and admin stopped 13:57:11Z; binary `b2e3405f` backed up as
  `ragflow-go-lab/backups/ragflow_server.pre-rc247-<ts>` (`deploy/backup_name.txt`); merge `8f4460622` into the main
  checkout; `bin-rc247` written and renamed into `build/bin`; the three recreated (`--no-deps --pull never
  --force-recreate`), started 13:57:22Z.
- Containers (`deploy/containers.txt`): binary `475d3e532f4dcfc2`, `/sidecar/manifest.json` `4723677c970d43a8` (= repo),
  0 restarts; `vendor_tool.py verify` in the api container: verified, 1378 files.
- Retrieval smoke 3/3 (Psychology, music, TCM; http 200, code 0, 30 chunks each; `deploy/retrieval_smoke.txt`).
- RC-247 live smoke (`deploy/smoke_rc247.py`, final run `deploy/smoke/`, 19 checks, FAILS 0):
  - A: a stage-2 throwaway with one page holding an image parsed (COMPLETED, 1 chunk); its collection has
    `vision_dense`, `vision_late`, 1 point; a PUT raising stages to 3 is refused (code 102, the stage-step text) and
    stages stays 2.
  - B: a stage-3 throwaway parsed; its collection has `vision_dense`, `vision_global`, `vision_late`; one non-stream
    stub turn (every model call on the chat stub) answered; its `fork answer turn` line admits `vision_info` 1 and
    `vision_query_S23s` 1, refusals `[]` (`deploy/smoke/fork_answer_turn.txt`). This is the split stage 1 through the
    live gateway to `qdrant-go` 1.19.0.
  - C: both datasets deleted, both collections gone; the three throwaway chats are soft-deleted (`deploy/leftovers.txt`).
  - Earlier runs kept as evidence: `smoke_run1/` used a born-digital text page (`Doc1.pdf`), which the fork's
    source-provenance rule does not index for vision, so no collection existed and the 2→3 raise was correctly allowed
    ("absent" row); `smoke_run2/` passed every RC-247 check but read the listing's `run` key, which the Go listing names
    `ingestion_status` (script fixed).
- Logs since the restart (`deploy/logs_*.txt`): api 208, ingestor 140, admin 60 lines; 0 `byte drift|traceback|panic`,
  0 error lines.
- Rollback: stop the three, restore the backup into `build/bin` (write and rename), revert the merge, start them.

## Reviews

- Plan: sol r1 REVISE (F1-F10, applied), sol r2 SHIP WITH FIXES (R2-1 kept divergence, R2-2..R2-4 applied). Cap
  reached.
- Code: sol r1 SHIP WITH FIXES (raw), wrapper SHIP. Applied #2 (strict exists/info decode), #3 (integration cleanup
  after the collision check), #4 (S23s final query and global limit), #5 (answered ids as a set). Recorded: #1 (the
  overflow refusal runs before V22-8, not after the empty-dataset drop as in the fork; reachable only by a stored
  infinite value, which the profile row read cannot decode either), #6 (the fake answers `sparse` on vision points
  without sparse vectors; pre-existing fake behaviour).
- astra, one narrow pass on `shapes.go` + planner: SHIP; Q1 wire contract clean, Q2 state machine clean given the
  writer-lock premise (enumerated in the plan's hard facts).

## Not verified live

- A web save of a non-vision dataset after the key move (argued from the form code: it already sends every vision
  default, so it was a vision change before too; not run).
- A dataset value overriding a differing document snapshot at ingest (pinned on both sides, P-K3; the live smoke's
  datasets had equal values).
- A collection mixing points with and without `vision_global` (worker test on the fake, and prod's server measurement
  B4 on `qdrant-go` 1.19; no live lab collection is mixed).

## Gaps and kept divergences

- Kept divergence (R2-1): a chunk-zero schema change over a collection with points stays "populated" (the fork refuses).
- Code review round 2 (sol, last round, SHIP; `d3779405a` fixes #2, #3, #5 closed): S23s still admits stage-1 and global
  limits the fork never sends (the fork sends stage 1 ≥ the final limit and global = max(clamp(k, 64, 4096), stage 1);
  the gateway checks only global ≥ stage 1). No scope widening (the base filter is checked and equal); S19 has the same
  stage-1 latitude. Not fixed; binding on the next change of `checkSplitStage1`.
- No pin sends S23s to a real Qdrant; the deploy smoke is the first real exercise (`qdrant-go` 1.19.0; prod measured the
  shape on it, cell B4).
- `harness/gen_retrieval_goldens.py` keeps its own copy of the fake (AND semantics, no `has_vector`); it would fail on a
  split body if driven at stages 3 with a global schema.
- The full sidecar suite runner of RC-144 does not mount `internal/forkquery/testdata`; use `run_sidecar_g.sh`.
- Process: `parser_config.go` was edited with a heredoc by the U-K implementer; two patch hunks were applied with
  `git apply` (changed lines verified equal to the fork's).
