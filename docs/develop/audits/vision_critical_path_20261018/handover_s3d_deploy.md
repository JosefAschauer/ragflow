# Handover S3d: deploy S3c, settle F5, re-run S33 and a stream turn, then slice 4 (written 2026-10-24)

## Hard facts (verified 2026-10-24)

- Main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1` at `295390834` (S3c fast-forwarded from
  worktree `/home/jo/rf/ragflow_go-s3c`, branch `lab/s3c`). Evidence: `s3c_impl.md`; design `s3c_design.md` r1.
- **Not deployed.** The lab api/admin run the W2d binary; every fork chat turn that reaches the section step still
  fails `gateway_refusal` until the new binary is out. `vision_sidecar/QUERY.md` (docs only) is already live in the
  bind mount (merged with no ingestion task RUNNING: COMPLETED 112 / FAILED 8 / STOPPED 2).
- Tests at `295390834`: `bash docker/go-lab-test.sh [-race] -count=1 ./internal/service/ ./internal/handler/
  ./internal/forkanswer/... ./internal/forkquery/...` all `ok`, no `DATA RACE` (with `LAB_RUNTIME_VISION=
  /home/jo/rf/ragflow_go/.runtime/vision GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc2`).
- S33 runs on the throwaway music chat `4fd968f6552d4a44b20d842b8af51aa1` with the chat stub
  (`lab-chat-stub@chat-stub`), so the S33 re-run is not a paid turn. A TCM turn on the live model needs the
  operator's OK.
- A4 stays refused (operator, 2026-10-24) until the RC-28 re-vendor; A5's 4 production-missing keys are RC-29
  (register), no lab step.

## Steps

1. **Deploy** with the W2d procedure (`w2d/s33_evidence.md` §Deploy): preflight (no RUNNING ingestion task), backups
   `*.20261024_pre_s3c` (binary, `service_conf`, DB dump), `build.sh --go` on the `build-rc2` root (check LLD 20,
   `--help`/`--api --help`), binary by rename, recreate api then admin (shared netns), ingestor untouched. Answer
   worker ready line, retrieval smoke on TCM/Psychology/music, logs `byte drift|traceback|panic` = 0,
   `w1/l14_probes.sh`.
2. **F5** (design §2.7): compare the throwaway dialog's `llm_setting`/`prompt_config` with production's music dialog
   (read-only, bounded `timeout`), then configure the lab dialog the same or record F5 as a lab defect, so S33 has
   meaningful pass criteria.
3. **S33 re-run** (non-stream) on `4fd968f6…`: expect no ledger entry, `text_scroll` counted for S29 in the turn
   log; then one `stream: true` turn. Record in `s3d_evidence.md`; a TCM turn only with the operator's OK.
4. **Slice 4, lab data** (design §2.4, separate change, backups first): `labdata.ImageRefs` (`selection.go:117-150`)
   adds the derived page-image refs (`<kb>-xxh64("vision::<doc>::<page>")`, `vision_pipeline.py:2763-2772`) for
   documents with page-scope vision units, inventoried with the export; pin the derivation against the fork's
   formula. Before review, find the reference of the four `kind=stored` keys (`0f819dab…`, `f9a896d0…`, `fcf27997…`,
   `ffb754b9…`, region crops saved by `image2id` under the unit id) or record them as open. Then re-run the TCM
   object step; the 8 present-in-production keys of `s3b/classify/a5_missing_keys_prod.txt` must land in lab MinIO
   and `fork_object_inventory`. This is a design-reviewed change (audit → review → implement), TIER complex.

## Rules

Briefs carry the hard-facts block; impact first (CodeGraph, Serena for method values); mutation-test every pin;
`codex-code-reviewer` by tier, cap two rounds; create worktrees as `/home/jo/rf/ragflow_go-<topic>` and
`codegraph init` them, plus the gitignored mountpoints `.cache/`, `internal/binding/cpp/cmake-build-release/`,
`ragflow_deps/cl100k_base.tiktoken` that `docker/go-lab-test.sh` binds.
