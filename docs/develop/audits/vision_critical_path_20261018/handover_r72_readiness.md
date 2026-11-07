# Handover R72: readiness plan done; five fix branches merge-ready; TCM VG build in its write window (2026-11-07)

Supersedes R71 (`handover_r71_vg_flag_on_running.md`), which stays the detailed record of 2026-11-06/07. R67's "Hard
facts" and "Recorded gaps" still apply.

## Operator decisions in force (2026-11-06/07)
- **Autonomy:** "proceed without asking" and "go the BP way" where the operator would be asked. Record each decision
  with its reason in the ledger or handover.
- **Fable budget:** 1/7 of the weekly budget per day.
- **No production data migration.** Ledger Phase 7 is dropped (`3c4807cf0`). The cutover is a fresh deployment.
- **Scope:** every upstream Go capability working on fork-profile datasets "at least like upstream", plus every fork
  feature. Mindmap, wiki, use_kg, reasoning, TTS, canvases, search apps and API chat sessions are wanted. Unused in
  production never drops scope; the census only orders the work.
  Memory: `project_go_lab_scope_upstream_plus_new.md`.
- **No paid public-LLM graph build runs for now.** GraphRAG/RAPTOR code is verified with scripted or local-model
  responses.
- **Prod session:** "Ragflow Prod fixes". It has the RC-119..RC-123 designs and confirmations, and it implements RC-120
  in ragflow_p1. Prod data repairs need the operator.

## First thing to do: check the TCM VG build (the R71 background watcher does not carry over)
- **Build row:**
  `select retry_count, progress, chunk_ids from task where doc_id='415b04a62bad11f1b4cf95d41b044d0b' and task_type='visual_graph'`
  (lab MySQL: `docker exec ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -ugolab ragflow_go'`).
- **Status at 10:17 UTC 2026-11-07:** in the write window. The tenant lock `forkindex_ragflow_18ae…` was held and 65,600
  `vg1` rows were written. The old 314,126 rows had been deleted.
- **Monitor:** `artifact_enrichment/p5/vg_flag_on/monitor.tsv`, pid in
  `/tmp/claude-1000/-home-jo-rf-ragflow-go/a65a56b5-e316-4d81-b4ca-23edb48eaddb/scratchpad/vgflag/monitor.pid`. It has a
  20 h bound (about 13:00 UTC 11-07) and is the §4 hold-time evidence. If it died, record the gap.
- **When `ended` is set**, follow R71 "When the build ends" (§4 acceptance, unit 8 cleanup), then this order:
  1. **Merge** into `spike/go-qdrant-rc1`, ingestor stopped first (the sidecar is live-mounted), in this order:
     - `fix/u12-go-source-name` (`e17efc05d`)
     - `fix/rc119-parent-child` (`677cd6579`)
     - `test/fence-refusal-callers` (`114a83f68`)
     - `fix/rc120-reset-retry` (`add97a5b4`; it already contains the fence branch)
     - `fix/lock-order-r2-4` (`8b46b1dd4`)

     Each merges cleanly against the spike on its own (merge-tree rc 0). Check the combined merge too. The register
     and ledger may conflict (another session edits them): `git diff` them first.
  2. **Build** into a scratch bin with the build-rc3 caches, check LLD 20 and the help of every mode, install, then
     recreate api, ingestor and admin with `--timeout 180`. Smoke one retrieval per test dataset and run the log scan.
  3. **RC-119 lab data repair** on `fork_dataset_profile`, per `rc119_parent_child_design.md` §4 in the rc119 worktree.
     Run the inventory SELECT first and back up first.
  4. **Run the unrun MySQL integration pins** (P5 and the gap-deadlock pin, in `fix/lock-order-r2-4`) once the lab
     MySQL is free. Run `SELECT @@transaction_isolation` first.
  5. **P5 run 2:** `artifact_enrichment/p5/p5_run2_plan.md`. Turn the sweep off during P5 (BP default); the A0
     admission probe has run already; the Go source-name fix must be deployed first.
  6. **Late-write fix:** implement `p5/vg_late_write_design.md` (reviewed to the cap, binding gaps R2-1..R2-8; R2-1 is
     a recorded residual). Measure the WAL-size gate on TCM after the build.

## Reviewed branches (all reviewed to completion; worktrees under /home/jo/rf/)
| Branch | Worktree | What | Reviews |
|---|---|---|---|
| fix/u12-go-source-name | ragflow_go-u12go | Go `ValidateRequest` admits `/` source names (shared golden) | astra SHIP |
| fix/rc119-parent-child | ragflow_go-rc119 | echo guard + full off-object for parent_child | design v3 + diff sol |
| test/fence-refusal-callers | ragflow_go-fencetests | 5 caller-level fence-refusal pins | sol SHIP WITH FIXES (folded) |
| fix/rc120-reset-retry | ragflow_go-rc120 | PATCH resets before writes; parser and pipeline committed last (`commitReset`) | sol r1/r2 + astra; gaps in the design's end section |
| fix/lock-order-r2-4 | ragflow_go-lockorder | L18 order extended, W4 refusal (R2-4), sorted locks, 1213/1205 retry | sol r1/r2 + astra; P5 and gap pins unrun (MySQL) |

## Readiness plan (the goal: the lab replaces production)
- **Plan:** `docs/develop/audits/readiness_20261107/readiness_plan.md`, v2 plus §4b plus the review-cap section.
  Evidence beside it: status_A1..A5, prod_usage_census, velocity.
- **Scope:** about 177 plan-days of relative weight (204 with growth) across WP0-WP17.
- **Calendar: use §4b, not §4.** The operator rejected the §4 dates, and git showed the conversion was 2-5x too slow
  (D15 upstream merge about 10 h; slices 0.1-49 h of implementation; the VG slice about 1.5 days end to end).
  Calibrated: optimistic about 2026-12-12, expected about 2027-01-09, pessimistic about 2027-02-20.
  Throughput is budget-bound: Fable at 1/7 per day, plus the weekly limits.
- **Re-ingest, measured read-only:** only 116 of 9,451 production PDFs were ever parsed (32,463 pages; 142k chunks
  total). That is about 3-5 days of background wall clock, so it does not drive the date.
- **Critical path:** WP0 → WP1 (Qdrant engine layer: every DocEngine caller enumerated first, memory and skill indexes,
  both structure guards) → WP2 (compile pipelines incl. community reports) → WP14 (acceptance, re-run after the last
  merge) → WP15 (Phase 8). A co-critical chain: WP3 → WP9 → WP10.
- **Binding review gaps:** R2-1 (SQL needs a bridge into fork chat; WP16 at about 8-10 plan-days), R2-2 (WP14 after the
  last merge), R2-5 (both custom-pipeline refusal sites plus the L19 amendment).
- **Decisions (BP defaults in the plan §6):**
  - WP1: a sidecar derive for text_lexical.
  - TCM KG: rebuild with a local model after cutover; no public LLM.
  - rf-chat-go first, f3b next.
  - Eval tooling before the cutover.
  - An https allow-list.
  - SQL: build WP16 rather than take a scope exception.

## Review state at handover
- All five fix branches: reviewed to completion (table above).
- Late-write and lock-order designs: at the cap.
- RC-120 design: at the cap.
- Readiness plan: r1 REWORK folded into v2; r2 OK WITH RECORDED GAPS.

## Next session, in order
1. Check the TCM build row (above). When it has ended: run the post-build order above.
2. Start WP1 with its first deliverable: the CodeGraph `impact` enumeration of every DocEngine caller, reviewed
   before any design.
3. In parallel, start the WPs with no dependency on WP1. Small first wins: the rf-chat route alias and session
   `user_id` (A4), the cross-language chat lift (6 production dialogs use it), and the vendored-test bundle (WP8).

## Status 2026-11-07 ~12:30 UTC: post-build steps 1-4 done (ledger entries of that date have the evidence)
- TCM VG build `success` at 10:55:55. §4 accepted with two recorded gaps: no late-write proof (r1 F4), and neighbour
  expansion not observable from `/retrieval`. Evidence: `artifact_enrichment/p5/vg_flag_on/unit7_build_end.md`.
  - `vg1` 338,166 is explained by the lab's 10-11 vision input (caption units that production has since dropped).
  - Throwaway deleted, 0 `vg1`. Monitor stopped. The `vgflag01` tokens (TCM tenant + ingest-check) are still present.
    Their deletion is pending the operator's OK (only the dataset delete was approved).
  - **P5 step 0, before `baseline/pre_r2`:** close the neighbour gap while today's graph exists (P5's re-parse
    detaches it for about 16 h). One TCM chat turn (dialog `7e44d1a33d9411f1b9f73b0066ccd637`, figure-oriented
    question, `stream: false`), then `docker logs --since <t0> ragflow-go-app-api-1 | grep admitted`.
    `vision_neighbours > 0` closes the gap. If the key is absent while VisualGraph is on and vision candidates were
    present, the smoke clause FAILS. The dialog answers with OpenRouter qwen3-vl (`fork_sidecar.chat_model: stub`
    covers only TOC extraction, `fork_sidecar_config.go:22`), so this is one paid public call and needs the
    operator's OK.
  - **Post-P5 `vg1` comparison:** start from per-document `_vision` counts, lab against production (the cross-tab in
    `unit7_build_end.md`). Whether a fresh lab parse reproduces production's caption removal is unknown, because the
    mechanism (code or data repair) was not traced.
- Five branches merged (`ace809416`) and deployed. Binary `13059044`; the sweep is off (config md5 `0103b9d1…`).
  Smoke 3/3, log scan 0.
- RC-119 lab data repair done (TCM, 1 row).
- MySQL integration pins: 5/5 pass (25/25 with `-count=5`). P5 and the gap-deadlock pin are mutation-killed with real
  1213s.
- Worktree `/home/jo/rf/ragflow_go-deploy72` (branch `deploy/r72-merge`, equal to the merge tip) can be removed.
- **Next:** P5 run 2 (`p5/p5_run2_plan.md`). It needs the operator's go at step 5 (calls and tokens). It re-parses
  TCM, which detaches today's graph; one VG build runs at the end with the sweep turned on. Then the late-write fix,
  then WP1's DocEngine caller enumeration.

## Status 2026-11-07 ~15:45 UTC: P5 run 2 re-parse running (record `artifact_enrichment/p5/run2/run.md`)
- Operator: "All approved". That covers P5 through step 5 (calls and tokens) and the deletion of the `vgflag01`
  tokens, which is done.
- Step 0 is closed without a paid call: a stub copy of the dialog with grounding off showed `vision_neighbours` 2.
- A0 is done: `vg1` baseline 338,166, `baseline/pre_r2`, the WebDAV probe COMPLETED and deleted, backups
  `*_20261107_pre_p5r2`.
- 51 of 55 TCM documents were admitted and are parsing since 15:38 (stub, cap 0, sweep off). A background watcher in
  this session logs to the scratchpad. It does not survive the session, so check
  `select status,count(*) from ingestion_task where dataset_id='415b04a6…' and create_date>='2026-11-07 15:30' group by status`.
- **Open: 4 TCM PDFs over the 128 MiB `maxSource`** (`forkrun/sidecar.go:33`, `canonical.py:21`) were refused at
  admission and keep their 512-token index. Fix the limit on both sides of the seam (enumerate the bounds, review,
  then implement), then re-parse the four, before the post-P5 VG build if possible.
  - Cause (read-only, 18:55 UTC): production runs with `MAX_CONTENT_LENGTH=1000000000` in `ragflow_test`
    (`settings.py:556` reads it); the lab copied the code default (128 MiB). Fix: one setting at production's value
    on both sides, with the derived caps (`maxRequest`, `maxIndexRequest`, `MAX_INPUT`, `INDEX_MAX_INPUT`, the Docling
    FSIZE bound, the Go/Python equality pin) and one peak-memory measurement on the 270 MB PDF (ingestor 12 GiB,
    2 workers). Not unbounded.
  - Operator, 2026-11-07: do it **after** the 51-document parse (the sidecar is live-mounted and the Go side needs an
    ingestor recreate). Progress at 18:50: 2 COMPLETED, 0 FAILED, 49 active.
- **Open: lab PDF parse about 8x slower than production** (operator: production took about 30 min per PDF). Read-only
  evidence, 19:30 UTC: the Yang PDF `f177f224` (42 ranges of 6 pages) took 25 min in production on 10-09 (ranges finish
  about 36 s apart; `process_duration` counts from the document start) and 3.6 h in the lab (about 5 min per range).
  Both run OCR on the CPU (ONNX providers Azure+CPU on both sides), so the GPU is not the difference. Each lab sidecar
  call is a fresh Python process that spends its first 35-40 s single-threaded at 100 % while RSS grows to about 2 GB
  (imports and model loads), then runs multi-threaded for 30-60 s; production's executor is long-lived and loads once.
  Also different: lab `OMP_NUM_THREADS=2` (`canonical_bootstrap.py:300`) and `ingestor.concurrent_workers: 2`.
  Unmeasured: how many sidecar calls one range makes, and the per-stage split. Next, after the parse: a one-page
  measurement design (per-call startup vs work, calls per range), review, then the fix (likely long-lived canonical
  workers, as the API's fork pools already are). No config change during the parse (it needs an ingestor restart).
- **FAILED 19:52 UTC: `16c0ee6c` (Wang, Micro-Acupuncture, 24.8 MB), range 120-132,
  `runtime_failure:RuntimeError:threading`.** Probable cause (the exception message is not carried; see below): the
  ingestor container's cgroup `pids.max` 512 (`docker/compose.go-app.yml:23`) was hit: `pids.events` read `max 100`.
  CPython raises `RuntimeError` from module `threading` when a thread cannot start. The vendored `thread_pool_exec`
  (`vendor/common/misc_utils.py:256`) builds a one-thread executor per call (206 call sites), so two concurrent
  sidecars can burst past 512 threads. Production `ragflow_test` has no pids limit. Ranges 0-120 stay indexed.
  - Decision (BP): no ingestor recreate mid-parse. After the parse: raise the ingestor `pids_limit` (lab compose;
    enumerate the bounds with the `maxSource` fix), then re-parse `16c0ee6c` and any other doc that fails the same way.
  - Second gap: `failure_code` (`canonical.py:408`) keeps only class and module; the stdout failure document's text
    (`visioncanonical/caller.go:106-178`) does not reach the task log, so the exact message was not observable.
  - **Superseded 22:15 UTC:** a second doc (`0870d1fe`) failed the same way, so by the operator's rule the parse was
    stopped, the ingestor recreated with `pids_limit: 4096` (`4a3e80608`), and 45 documents re-admitted (both failed
    ones included). Details: `artifact_enrichment/p5/run2/run.md`. The run window for status queries now starts at
    `create_date >= '2026-11-07 22:14'`; the 6 earlier COMPLETED keep their 15:30 tasks.
  - New bound: enrichment refuses `f177f224` (2,997 objects) and `1d68adfb` (8,047) over `MaxObjects` 2048. Enumerate
    it together with `maxSource` before A3.
- Next, after the parse: A3 per the base plan step 4, then smoke and the comparison against `pre_r2`, then sweep on
  and one build, then the second comparison. Per-document FAILED parses get OCR-language fixes.

## Added after the switch point (2026-11-07)
- **Prod session:** RC-120/RC-121 are fixed in the fork (ragflow_p1 `1904b91e6`, invariant 232), not deployed; the
  deploy is operator-gated. Register commit `3b2764f18`.
- **Closed (2026-11-07):** prod invariants 216-232 are DEPLOYED (10:38 UTC, audit `08cafafaf`). The RC-120 §5.4 step 2
  found 0 victims, so no repair happened. The text below is history:
  the RC-120 §5.4 repair selector over-matches. 3,598 candidates, none with task rows, from bulk resets on
  2026-10-08/09/16. Tighten it before any repair, for example by requiring vision points or a prior parse log row. Any
  repair needs an operator-approved list.
