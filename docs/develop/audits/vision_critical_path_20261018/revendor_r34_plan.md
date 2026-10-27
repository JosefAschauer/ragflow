# Lab re-vendor of fork rounds 3 and 4 (inv-187..205): plan

Status (2026-10-27): steps 1, 2 and 3a done and deployed in the lab; vendor at fork `88c02dfb0` (RC-28 writer fix
included). Evidence `revendor_r34_step1.md`, `revendor_r34_enumeration.md`, `revendor_r34_step3a.md` (§10 gate 8,
§11 deploy); ledger checkpoint 2026-10-26 (r34 step 3a). Open: the design §6 lab-data dry runs and the 3b slices.

Plan history: plan v3, 2026-10-25. Review round 1 (`review_revendor_r34_plan_r1.md`, F1-F10) and round 2
(`review_revendor_r34_plan_r2.md`, R2-1..R2-9, verdict "ready after fixes") are folded in; round 2 was the last
review round, so whether to proceed is the operator's call. Nothing changed in `vision_sidecar/` yet. Next: operator
decisions (step 1 by-hand re-copy, `--allow-lab-change`), then step 1, then the step-2 enumeration as its own
deliverable.

## Why

RC-29 (inv-205) is live in production since 2026-10-25 12:56 UTC (fork `45395f75a`). The lab still runs the
pre-fix `vision_pipeline.py`, so it still requests the 4 derived page images of TCM document `4dcff8ae…` p359-362,
gets the gateway's 404 and skips them (`s3e_enumeration.md` §3). The same holds for every fork fix after the lab's
copies: RC-30 (inv-203) and RC-27 (inv-204) are deployed in production and not in the lab, and RC-28 (round 4,
next) will follow. This plan takes inv-205 early by hand (step 1) and the whole delta in one batch (steps 2-3).

## Hard facts (measured 2026-10-25, read-only)

- **Target.** Fork commit `8d064d14a…` (full SHA resolved and written into the step-2 deliverable; every command
  uses the 40-hex SHA). The fork working tree is dirty (another session is on RC-28) and HEAD moves: bytes come
  only from committed trees. `vendor_tool.py update` reads `git show <commit>:path` and checks blob ids
  (`vendor_tool.py:193-261`); `audit` and `copy` read the working tree (`:132-146`, `:326-336`) and are not used.
  If the target changes, steps 2-3 are re-measured.
- **Tool mechanics (`vendor_tool.py`).**
  - `update` accepts only a whole-tree move to one commit. Every allowlisted file at the commit that is not in
    `--path` must already match the vendor, and new allowlisted files must be listed. So neither a single-file
    nor a per-invariant `update` is possible from the current tree.
  - `update` rebuilds every manifest entry without `lab_change`, so all records are erased. It refuses while
    records exist unless `--allow-lab-change` (an operator decision) is given.
  - `record_lab_changes(root, manifest, changes)` has no CLI action. The 2026-10-19 round called it from Python,
    re-vendoring hunk by hand (`go_lab_rebase_prompt.md` "Fork deviations re-vendored as lab changes"). It records
    only already-vendored paths (it refuses new files), needs `reason`, `register` and `plan` per path, recomputes
    the dependency closure and **returns** the new manifest without writing it (`vendor_tool.py:277-298`). The
    caller writes `render_manifest(new)` to `manifest.json`.
  - `test_vendor.py` `LAB_CHANGES` pins the exact set of lab-changed files with their (fork digest, register
    list), not the vendored digest (`:38-118`). Its closure pin expects 3 missing local imports (`:32`). Two lab
    tests read `lab_change.fork_sha256`: `test_prodbug_evidence_text.py:146` and `test_prodbug_qdrant_fork.py:29`.
  - Every worker runs `verify` at activation (`lab_imports.activate`), and the pool replaces workers on its own.
    So while the main checkout's vendor and manifest disagree, replacement workers in api and ingestor fail; and a
    worker started between `update` and the hunk re-apply would run fork code without the kept lab hunks. Hence
    all by-hand work happens in a separate worktree (steps 1 and 3).
- **Manifest.** 1,234 files, 44 `lab_change` records. `source_head` `d0cfeec38` (inv-171) does not describe the
  tree: files were re-vendored by hand after it. Each file's position was located by hashing the lab file against
  every fork revision of that path.
- **Delta.** 49 commits since `d0cfeec38`. 201 changed paths (81 added, 120 modified, none deleted):
  - 20 identical to the target. All 20 carry `lab_change` records: the fork took the lab's change.
  - 80 behind. 63 equal some earlier fork revision, but 7 of those carry records (among them `vision_pipeline.py`
    RC-24/25, `llm_service.py`, `section_evidence.py`, `sections.py`). The other 17 match no fork revision: lab
    edits or partial merges. They are `chat_api.py`, `chunk_api.py`, `dialog_service.py`, `document_service.py`,
    `rag/nlp/search.py`, `rag/llm/chat_model.py`, `rag/llm/rerank_model.py`, `rag/utils/qdrant_conn.py`,
    `rag/utils/sparse_vector.py`, `text_lexical_migration.py`, `text_sparse_migration.py`,
    `rag/svr/task_executor.py`, the refactored executor's `task_handler.py`, `raptor_service.py`,
    `artifact_enrichment.py`, `chunk_post_processor.py` and `knowlege_compile/raptor.py`. 7 + 20 + 17 = 44 records.
  - 101 not vendored. 48 of them are allowlisted, so `update` requires them. 4 are needed at runtime:
    `common/liveness.py` (imported by `llm_service`, `chat_model`, `search`, `chat_api`), `rag/utils/dataset_language.py`
    (imported by the two migrations and `heading_prefix_sparse_reconcile`), `heading_prefix_sparse_reconcile.py`,
    and `rag/prompts/agentic_rag_router.md` (read by `load_prompt` at `agentic_rag.py:375`, not imported). The
    other 44 are pins.
  - Whole files span invariants. `dialog_service.py` carries inv-180..183, 189/190, 191, 194..198, 201 and 203.
    Vendored `dialog_service.py:1958` unpacks 2 values from `assemble_section_groups`, the target 3 (inv-201).
    inv-204 also changes `doc_metadata_service.py`. Pending inv-172..187 and 192 sit in some files too
    (`admin/server/auth.py` `90ca91295`, `agent_api.py` `6f5cfe3c6`). So invariant groups cannot be applied
    separately. They are verified separately, by their pins.
  - Static dependency closure over 1,234 + 48 files at the target: no new missing local import and no new
    third-party root. The pre-existing unresolved imports drop from 3 to 2 (the `mind_map_extractor` import is
    gone), so `test_vendor.py:32` changes at step 3; re-measured after the hunks are re-applied.
- **vision_pipeline.py.** Byte-identical to fork `f65316eb6`. Pending: inv-195 (4 lines in
  `_llm_generation_config`: skip a setting whose stored `<key>_enabled` is false; no helper from the rest of
  `6a7dadf60`) and inv-205 (+47/-1; `45395f75a` touches no other runtime file). New imports `peewee.PeeweeException`,
  `api.db.FileType`, `api.db.db_models.DB, Document` all resolve in the vendor, and `document.type` is not masked
  by `narrow_models`. Production callers of the changed functions are only vendored `dialog_service.py:1998, 2572,
  2797`. The new parameters have keyword defaults, so the lab's `dialog_service` stays compatible.
- **Copies outside the vendor.** `canonical_answer.py` holds reviewed copies of route functions, pinned by
  digest in `RouteCopyDriftTests` (`test_canonical_answer.py:1641-1681`). At the target,
  `chat_api.session_completion` and `api_utils.server_error_response` have changed, so that test fails after
  step 3. The answer worker refuses `api.apps` imports: route-only fork fixes (inv-197 markers, inv-198, inv-202)
  never take effect in the lab by re-vendoring.
- **Runtime.** `vision_sidecar` is bind-mounted live into the lab api, admin and ingestor containers (the
  ingestor also mounts `vendor/rag/prompts`). The api worker pool keeps workers, so api then admin (shared netns)
  are recreated after a change. The ingestor is recreated after step 3, which changes files it loads
  (`task_executor`, `qdrant_conn`, the migrations). Preflight before the copy and again before the restart: lab
  MySQL `SELECT status, COUNT(*) FROM ingestion_task GROUP BY status` shows no RUNNING (the S3d procedure,
  `s3d_evidence.md:9`).
- **Raw tables.** Scratchpad `revendor_delta.txt` and `revendor_positions.txt` (session `face2ead`). Step 2
  regenerates them in the audit directory.

## Steps

1. **inv-205 early, by hand (the 2026-10-19 route).** Operator decision needed: this is a re-copy of a later
   production commit (`go_lab_rebase_prompt.md`).
   - Work on a branch in a separate worktree `/home/jo/rf/ragflow_go-revendor-r34` (`codegraph init` it). The
     main checkout stays untouched until every gate passes.
   - Write `git show <45395f75a-sha>:api/db/services/vision_pipeline.py` (that is the target's blob: inv-195 hunk
     + inv-205) over the vendored file. Record it with `vendor_tool.record_lab_changes` from a one-off
     `python3 -B -c` (no new repo code) that writes `render_manifest(new)` to `manifest.json`. `reason`: "fork
     45395f75a taken early (inv-195, inv-205); superseded at the step-3 re-vendor"; `register`: RC-24, RC-25,
     RC-29; `plan`: this file. The original fork digest `80d86769…` stays (it is the pre-RC-24 digest, while the
     bytes now equal 45395f75a; step 3 erases the record). In `test_vendor.py` `LAB_CHANGES` only the register
     list of `vision_pipeline.py` changes, to `["RC-24", "RC-25", "RC-29"]`. Commit.
   - The inv-205 pin `test_vision_page_image_docs_inv205.py` is a new file, so `record_lab_changes` cannot add
     it. Run it from a scratch copy against the vendored tree, in the lab image with `--network none` and the inert
     environment of `test_vendored_inv171.py`. It is vendored in step 3. Mutant: the current tree (pre-inv-205)
     fails all 12 (measured in review round 2: 13 passed on the step-1 tree, 13 failed on the current tree).
   - The inv-195 pin `test_llm_setting_penalties_round3.py` needs the pending `llm_service.resolve_llm_setting`
     and `db_models.Search`. Here only
     `test_llm_setting_penalties_round3.py::test_dialog_generation_config_honours_a_stored_disabled_flag` runs; the
     full pin runs in step 3.
   - Gates in the worktree: `vendor_tool.py verify`; `test_vendor.py`; the lab-image unittest suite (baseline: 2
     pre-existing `test_vision_toggles` failures that read web files absent from the vendor).
   - Acceptance (behaviour): the deployed api has no TCM stub dialog and its worker discards fork stdout/stderr, so
     the inv-205 effect is observed in the S3b step-0 harness on the step-1 tree, the only free path that reaches
     the grounder. Expected: none of the 4 derived keys `a0844ae4…`, `53b8fcc7…`, `27794ce5…`, `4edefb06…` is
     requested or skipped; the `4dcff8ae` (doc/epub) regions come out as `kind=stored`; the PDF chunks
     (`0870d1fe`, `16c0ee6c`) still come out as `kind=page`; no "lookup failed" warning. The before-baseline is the
     2026-10-24 recording (`s3b/out/tcm/worker_stderr.log:738-771`). A TCM turn on the live model is the
     operator's paid option.
   - Deploy: fast-forward merge into the main checkout; preflight; recreate api then admin immediately. Observable
     that the deployed tree is loaded: "fork worker ready" lines timestamped after the recreate (each worker ran
     `verify` at activation) and no `byte drift`; the retrieval smoke and log scan. `manifest_sha256` is in the
     ready frame but not logged; logging it would be its own reviewed change.
2. **Enumeration** (own deliverable, reviewed before any copy). For every one of the 80 behind + 48 new paths:
   pending fork commits and invariants. For each of the 44 records: the lab hunks (diff against the nearest fork
   revision), marked superseded (with the fork commit that covers it) or kept (still needed, with its reason and
   register ids). For the 4 runtime files among the 48: who imports or reads them, prompts and resources included.
   For `canonical_answer.py`: each changed route function, the copy re-review or port. For each route-only fork
   change (inv-197 markers, inv-198, inv-202): Go port needed, already in Go, or recorded gap. The pins to run per
   invariant, with one mutant each.
3. **One batch, in the step-1 worktree.** Operator decision for `--allow-lab-change`. Then:
   - `vendor_tool.py update --source /home/jo/rf/ragflow_p1 --commit <target-sha> --allow-lab-change`, with
     `--path` for each of the 80 + 48 (the 20 identical files match and need none; simulated in review round 2);
   - re-apply the kept lab hunks from step 2 and record them with `record_lab_changes` (one-off `python3 -B -c`
     that writes `render_manifest(new)` to `manifest.json`; `reason`, `register` and `plan` for every path);
   - update `test_vendor.py` (`LAB_CHANGES` and the closure count at `:32`), the two `fork_sha256` tests and
     `RouteCopyDriftTests`/`canonical_answer.py` per step 2;
   - verify in the worktree: `vendor_tool.py verify`; host pytest on named files only; `pyright --project
     vision_sidecar/pyrightconfig.lab.json`; the full lab-image unittest suite; per-invariant pins with their
     mutants; the step-1 behavioural acceptance;
   - deploy: fast-forward merge into the main checkout; preflight again; recreate api, admin and ingestor
     immediately; "fork worker ready" lines after the recreate with no `byte drift`; one retrieval smoke per test
     dataset; log scan for `byte drift|traceback|panic`.
   - Rollback: before the merge, delete the worktree branch (the main checkout never changed). After the merge,
     `git revert` of the merge in `vision_sidecar/` plus the same recreates.
4. **RC-28** follows as its own by-hand round (step-1 route) or a later `update` once the fork lands it
   (`prodbug_round4_handover_rc28.md` in the fork). A4 is admitted in the gateway at the same time (operator,
   2026-10-24).
5. **Records.** The manifest is written by `update` and `record_lab_changes` (`source_head` = target). The
   ledger checkpoint and the register's lab-status lines name the target SHA, the kept records and the recorded
   gaps.

## Remaining risk (after review round 2)

- The inv-205 effect is not observable on the deployed api without a paid turn: a pre-existing harness limit
  (S3d F5). The step-0 harness on the same tree is the free observable.
- The 2 unresolved local imports are pre-existing.
- Route-only fork fixes (inv-197/198/202) and the `canonical_answer.py` route copies are pre-existing gaps; step 2
  turns each into a port or a recorded gap.

## Not in scope

- The 53 changed fork paths that are not allowlisted: the closure check (`verify`) and the lab-image suite catch
  a vendored import of one.
- Production orphans and stale conversation references (`s3e_enumeration.md` §4): unchanged by a re-vendor.
