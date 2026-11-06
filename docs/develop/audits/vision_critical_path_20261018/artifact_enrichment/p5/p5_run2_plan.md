# P5 run 2 plan: TCM switch and re-parse from A0 (2026-11-06)

Amends `../tcm_grouping_plan.md` P5 (its steps 1-6 still apply unless changed below) after run 1 (`run.md`: refused
at admission, lab restored) and the VG slice (merged `ccd4d316c`, flag-on test `vg_flag_on_plan.md`). R66 item 2.
Not started: it waits for the TCM VG build and its §4 acceptance. Review r1 (sol) OK WITH FIXES
(`review_p5_run2_plan_r1.md`); F1-F4 folded in below and marked.

## Hard facts (verified 2026-11-06)

- **Both run 1 blockers are gone in code:**
  - `visual_graph` is admitted (U13 `d6cd4c228`);
  - `source_name` admits `/` (U12 `7410ac2ec`, `9315e22de`).
  Neither has run on a TCM document yet.
- **A TCM VG build is running:** armed 17:25:44 UTC, expected about 16 h. A TCM re-parse purges the document, which
  bumps the purge token, and the running build then ends `superseded`. Restarting the ingestor for backups ends it
  `shutdown`. **P5 starts after the build has ended and its §4 numbers are recorded** (`vg_flag_on/units5_7_tcm.md`).
  P5 replaces TCM's chunks, so the build's graph no longer matches them afterwards.
- **The sweep after P5:**
  - A re-parse that reaches COMPLETED makes TCM due (`dao.Due`, `completedAfter`).
  - The gate holds the build back only while a TCM ingestion task is active, an enrichment row is queued or running
    (`0 <= progress < 1`), or an S6 marker is open (`fork_visual_graph.go` `visualGraphGateSQL`).
  - Capped enrichment rows end at `progress = -1` (`forkrun/enrichment.go:509`), so they do not hold the gate.
  - With the sweep on, a second 16 h TCM build would therefore start as soon as the last parse and marker settle,
    before A3's cap raise.
- **Run 1's dataset update** changed exactly `chunk_token_num` and `artifact_enrichment_vlm_model` (`run.md`). Its
  body did not carry `parent_child`.
- **RC-119:**
  - A body that carries `parent_child` or `enable_children` re-derives `enable_children` / `children_delimiter`
    from `parent_child`. TCM stores `use_parent_child: true`.
  - That would turn child chunking on, and grouping needs no child delimiter (`enrichment_ungrouped_by_config`).
  - The lab fix is being designed (`/home/jo/rf/ragflow_go-rc119`); it may or may not be deployed before P5.
- **No dry admission exists:** admission runs inside the re-parse request against the stored config
  (`forkrun/admit.go`, `AdmitBudget` 60 s). A refused request changes nothing (run 1, code 102), and the dataset
  update is reverted through the same API (run 1's rollback).

## Changes to the P5 steps

1. **A0 additions:**
   - The TCM VG build has ended. Its `ended`, its §4 numbers and the monitor file are committed.
   - Record the `vg1` count by family again: it is P5's VG baseline.
   - Take a new backup set `*_pre_p5r2`, at one quiescent point. The `*_pre_p5` set from 2026-11-05 predates the VG
     slice and the new graph.
   - Re-run `baseline/run_retrieval.sh` into `baseline/pre_r2/`, because TCM's VG neighbours now take part in the
     retrieval.
   - **Deploy the Go source-name fix first** (`fix/u12-go-source-name` `dbe750665`). The probe below already ran on
     2026-11-06 (`probe_r2/probe.md`): all three documents were admitted, and then the WebDAV-named copy failed every
     range on Go's `/` refusal. The deploy restarts the ingestor, so it waits for the TCM build to end. After the
     deploy, re-run the probe for the WebDAV copy through to COMPLETED.
   - **Admission probe on a throwaway first (r1 F3):** a dataset in `ingest-check` with the TCM profile as P5 will
     store it, and copies of `1d68adfb…`, one PDF and one EPUB, re-parsed through the same API. A refusal there costs
     nothing. In TCM itself, the first admitted batch commits P5 for good.
2. **Sweep off for the whole of P5 through A3:**
   - Before step 2, set `visual_graph_sweep: false` and recreate the ingestor with `--timeout 180`.
   - With the flag off, purges still bump the token and detach their rows, and markers accrue (design §1). Nothing
     builds.
   - After step 5, set the flag on: one TCM build runs on the final chunks. Its own smoke and `vg1` counts follow.
   - **Gold-set comparison twice (r1 F2):** step 5's comparison runs while TCM has no VG neighbours. Purges detach
     the old graph, and retrieval still selects VG for TCM (`forkquery/route/datasets.go:83`). After the post-P5
     build succeeds, run the comparison again against `pre_r2`. That second comparison is P5's result.
   - **Config restores keep the flag off (r1 F4):** the revert checklist's "old config" and any A0 backup restore
     during P5 are applied with `visual_graph_sweep: false` until the planned flag-on.
3. **The dataset update without RC-119 exposure:**
   - Build the body from the profile with `parent_child` and `enable_children` removed. Change only
     `chunk_token_num` 0 and `artifact_enrichment_vlm_model` `2c389cc2…`.
   - Diff the stored profile afterwards (`jq -S`, raw MySQL output) against the before profile. Exactly those two
     keys may differ, otherwise revert.
4. **Admission probe instead of a dry admission:**
   - Batch 1 is document `1d68adfb…` alone (the WebDAV path name refused in run 1).
   - Batch 2 is one PDF and one EPUB.
   - Then the remaining documents, in batches small enough for one 60 s admission each.
   - Batches run with the ingestor stopped (retained step 2). A refused request is all-or-nothing, with no purge
     (`document_reparse.go:43-47,72-102`). An admitted request purges inside the API call (`document_parse.go:448-471`)
     (r1 F3).
   - Refusal before any admitted batch: revert the dataset update (below).
   - Refusal after an admitted batch: P5 is committed. Start the ingestor so the admitted documents parse. The
     refused documents get document-level or code fixes only: a dataset-level change can be refused while TCM tasks
     are active (`refuseActiveForkRuns`, `fork_vision_settings.go:229-248`; not traced for these two keys).
   - **The revert (r1 F1):**
     - The revert through the API changes the enrichment model back and writes 55 fresh S6 markers in the same
       transaction (`fork_vision_settings.go:471,482-490`). Delete them before the ingestor starts, as run 1 did.
     - Check the `fork_document_config` rows of unparsed documents for propagated keys (`:504`). The profile diff
       does not cover them.
5. **Unchanged:** the steps after the update (stub and cap 0, A3 dry run, the operator's go on calls and tokens, the
   revert checklist, smoke, gold-set comparison) and step 6 (Psychology).
6. **Cleanup after P5:**
   - Delete the Qdrant snapshots `*-2026-11-05-02-29-*` and `*-2026-11-05-09-23-*` inside qdrant-go (operator agreed,
     R66).
   - Delete the throwaway dataset and the `vgflag01` tokens from the flag-on test (its unit 8), if not done before.

## Failure states (additions)

- **The TCM VG build fails or is exhausted:** P5 does not start. Its failure is investigated first under the flag-on
  plan.
- **The flag-off recreate kills the ingestor mid-write:** not possible if the build has ended. The A0 check
  "no `forkvg_*` / `forkindex_*` key held" comes before the recreate.
- **The post-P5 build fails:** P5's chunks stand, and TCM retrieval runs without VG neighbours until a rebuild. This
  is recorded, not reverted.

## Open for the operator

1. Sweep off during P5 with one build at the end (recommended), or leave it on and accept a second 16 h build that
   may start before A3?
2. Whether the RC-119 lab fix must be deployed before P5. Not needed if step 3's body is used.
