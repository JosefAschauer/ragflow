# Lab handover 2026-11-25 (b) → next lab session

Supersedes `handover_20261125a_lab_next.md`. Runtime unchanged: api, ingestor and admin run Go `b2e3405f` (RC-251)
with the sidecar tree of merge `088ac73e3`; web `dist-554587c6a`. This session is the only writer of the production
bug register.

## Since (2026-11-25 a)

- RC-259..265 lab reach read (`82083253a`, record `audits/rc259_265_lab_reach_20261125/README.md`, sol regular SHIP
  WITH CHANGES applied): no entry reaches the lab in its prod shape; RC-262 has a Go equivalent
  (`verifyProviderModel` reports a cancel as a failure) with no durable effect, Low, no fix.
- Prod committed RC-247 (fork `7639b5cf2`, invariant 262, not deployed; operator ruled D-1..D-4 all (a)). Its
  follow-ups R1-R4 are filed as RC-266..269 (`b15e129fe`); prod was told the numbers.
- Lab U2 precondition read (read-only): the two stage-3 datasets (`a23e8bff…`, `199eae84…`) both carry
  `vision_global`. It holds.
- Not done: `git worktree remove --force /home/jo/rf/ragflow_go-rc251` was denied by the permission check; its
  untracked evidence equals the main checkout's. The operator may run it.

## Next unit: RC-247 lab port

Sources: prod's design `ragflow_p1/docs/develop/audits/prodbug_round4_20261025/rc247_design_20261125.md` (U2 table, pin
cells, "Lab" section, "Binding notes from sol r2", "Implementation notes"), the fork commit `7639b5cf2`, and the
register RC-247 entry (2026-11-25 update). Prod's lab items:

1. **Vendor** (`vendor_tool.py update --commit 7639b5cf2`): `api/apps/services/dataset_api_service.py`,
   `rag/utils/qdrant_conn.py`, and those of `rag/utils/vision_rag.py`,
   `rag/svr/task_executor_refactor/artifact_enrichment.py`, `scripts/backfill_vision_structural.py`,
   `scripts/backfill_vision_frames.py` the lab carries, plus the commit's pins. Read handover (e) of 2026-11-22
   "Notes for the next vendor" before vendoring `dataset_api_service.py`. Check what else the fork blobs carry beyond
   `7639b5cf2` (the RC-258 `chat_api.py` lesson). **RC-247 follow-up `121177aa2`** (prod full gate EXIT=0): vendor
   `scripts/backfill_vision_frames.py` from it (`_frame_geometry` treats a full-render crop box as no crop, so
   margin-less pages are framed instead of `ambiguous_frame`) and its pin changes in `test_rc247_stage_guard.py` and
   `test_rc247_ingest_keys.py`. Vendor up to `121177aa2`, not `7639b5cf2` alone; prod says the lab port items are
   unchanged.
2. **Go ingest overlay:** `forkrun` `PlanConfigs` takes the six keys (`vision_use_toolkit`, `vision_pool_strategy`,
   `vision_pool_max_rows`, `vision_autocrop`, `vision_autocrop_threshold`, `vision_search_stages`) from the dataset;
   a document without a `fork_document_config` row falls back to the profile. A stored threshold 0 stays 0.
3. **Go gateway:** `checkMaxSim` (`internal/forkquery/shapes.go:710`, `:734`) admits U3's exact two-prefetch shape (a
   cascade whose inner `vision_global` prefetch is filtered by `must=[base, has_vector:vision_global]`, and a plain
   dense prefetch filtered by `must=[base], must_not=[has_vector:vision_global]`); `parseFilter`
   (`shapes.go:270-279`) accepts a nested Filter as a `must` entry and the `has_vector` leaf. Prod measured on
   qdrant-go 1.19 (cell B4). This is a wire contract: pin it with one golden tested on both sides.
4. **Go settings planner:** `planForkVisionSteps` (`internal/service/dataset/fork_vision_settings.go:316`, under the
   tenant lock) gets the U2 table on the OWNER's per-KB collection, read strictly (exists + exact count, no swallowed
   error): read error refuse; absent allow unless a parse is active; has `vision_global` allow; lacks it with 0 points
   refuse under a parse, else drop (must succeed) and allow; lacks it with points refuse. Gated on new vision on and
   effective stages (2 while vision is off) going from below 3 to 3. This is a new guard: list every writer it
   reaches first.
5. Read lab reach for RC-266..269 with the port.

Route: impact analysis first (CodeGraph impact/callers on `PlanConfigs`, `checkMaxSim`, `parseFilter`,
`planForkVisionSteps`); write a unit plan; review it (`TIER: complex`, gpt-6-astra: guard + wire contract); implement in
a fresh worktree `/home/jo/rf/ragflow_go-rc247` (run `codegraph init` on it); pins with mutants; sol code review; deploy
(vendor manifest change → recreate api/ingestor/admin; check no RUNNING ingestion first); smoke; record and register.

## Then

- RC-249 when prod lands its `run-stream.ts` fix (prod order: after RC-247).
- R-10 (RC-237 residual) if prod takes it up; RC-232b and RC-236 stay parked.

## Notes (carried)

- `api.apps` pin files of a vendor's `tests_required` cannot collect in the lab harness (RC-142); record them one by
  one.
- A Go build from a worktree: offline builder with the `go-lab-test.sh` mount set, root `build-u2adm`, output
  `bin-<topic>`, `bash build.sh --go`. A worktree needs `mkdir -p .cache internal/binding/cpp/cmake-build-release;
  touch deps/cl100k_base.tiktoken` before `docker/go-lab-test.sh`. forktest needs
  `LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision`.
- The sidecar lab-runtime suite takes about 50 minutes; do not wrap `run_sidecar_wt.sh` in a 2400 s timeout.
- Lab vision settings live in `fork_dataset_profile` (`vision_settings`, `parser_config`), not in
  `knowledgebase.parser_config`. Lab Qdrant: `172.20.0.2:6333` (never localhost:6333, which is prod).
- 31 `artifact_enrichment` rows at progress -1 in TCM KB `415b04a6…` are by design; raising the VLM cap needs the
  operator's OK (D6).
