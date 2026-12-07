# Lab handover 2026-12-06m → next lab session

Supersedes `handover_20261206l_lab_next.md`; every open item of 06l carries forward except item 1 (U0-G), which is
done.

## Done this session

- **U0-G** on `u0/revendor` (worktree `/home/jo/rf/ragflow_go-u0`). Nothing is pushed or merged.
  - Commits `ddfc12973` (code, pins, rebase prompt) and `12169f1a9` (code-review record). Record:
    `u0_revendor_20261206/u0g_design.md`. Reviews: `review_sol_u0g_design_r1.md` and `review_sol_u0g_code_r1.md`,
    both APPROVE WITH CHANGES, all applied.
  - `NextThinkDelta` treats every chunk as a delta. `lastModelFull` is gone, together with its appends in
    `EnterReasoning`/`ExitReasoning`. Rebase prompt: L100 amended, L106 added.
  - Pins C1/C2 cover 12 cells: the unit, the chat sequence (AsyncChat, AsyncChatSolo) and the
    Ask/AsyncChat/AsyncChatSolo finals. All 12 fail under the restored-prefix mutant. `go-lab-test.sh
    ./internal/service/` is green (build-u2adm, unit lock).
  - The obsolete Ask cell `cumulative chunks` is replaced.
  - The worktree now has the three builder mount points (`.cache`, `internal/binding/cpp/cmake-build-release`,
    `deps/cl100k_base.tiktoken`); they are untracked or ignored.

## Next (lab)

1. **U0-X gate** (DESIGN §5, the classes in §3's U0-P result):
   - outcome per test id over the 48 modules, with "before" = `411318905`;
   - the full `tests_required` (649 files) with `harness/forktest.sh`. Before that run, list the missing-fixture
     failures by id.
   - Also re-read the fired register triggers (RC-489, RC-488 G, RC-498, RC-433, RC-417).
   - Also run the `CANONICAL.md` line-anchor sweep left open by U0-P (`u0p_record.md` §7).
2. **PLAN re-review of the 3 CHANGED rows** (DESIGN §5.1), before item 4.
3. **Register edit** (lab is the only writer; cross-session protocol). Queue:
   - From 06k item 5: RC-472 / invariant 319 LIVE in prod (`4ac209e1b`, head `00365f069`), so update RC-512..520
     and the RC-486/487 extensions to LIVE (real-MySQL interleavings still UNVERIFIED). Also the R3 candidates
     (1)-(5) and the RC-119 unlocked-read check.
   - **From U0-G:** RC-369's lab status. The Go mirror landed on `u0/revendor`; it goes live only after U12
     (PLAN D4). Also design F3, which is pre-existing: Go comments credit the deferred `</think>` and the
     partial-tag carry to the fork, and the fork has neither (`think_tag.go:62-65,305-313`,
     `chat_pipeline.go:5092-5093`).
   - The U0-G side finding: the Google reasoning duplicate (`google.go:576-580`, review F4). With `Thinking=true`
     it fires on almost every text chunk. Drop the `agent.go:463` item (F1).
   - **New from prod**, C3-F5b enumeration `ragflow_p1` `docs/develop/audits/aftermath_cleanup_20261204/
     enumeration_c3f5b_compensation.md` (r2 `ae95dbdc7`, closed r3 `3ce4ef4dd`; reviews `enumeration_c3f5b_sol_r1/r2.md`).
     All are pre-existing and read-only, with settle outcomes INFERRED. The Go twin checks are ours.
     - **E1** (batch re-parse `document_api.py:1821`, canvas rerun `canvas_app.py:343-356`, `rerun_agent`
       `agent_api.py:1301-1315`): when the cleanup raises on a DONE document, it stays DONE over partly wiped
       stores.
     - **E2** (chunk parse `chunk_api.py:370`, ingest run=1 delete=true `document_api.py:1695`): when the cleanup
       raises, the settle writes DONE through `_settle_done_gate` over the RUNNING stamp, with chunk_num 0.
     - **E3**: a retried batch re-parse decrements the dataset counters twice (`:1816` vs `:1823`). Ingest
       delete=true zeroes the document counters but subtracts the dataset counters only from DONE.
     - **E4** (`scripts/audit_vision_image_refs.py --requeue`): no refusal; counters change without a dataset
       release (`:149`); rows are deleted before stores (`:153`); a raise leaves RUNNING with no rows.
     - **E5**: the ingest RUNNING write `document_api.py:1693` is unconditional, not a CAS.
     - **E6**: CANCEL plus complete ingestion rows plus an `artifact_enrichment` row is never purged, and every
       re-parse route refuses it.
       - Correction: the `remove_document` producer needs no failed cleanup. The way out is a delete retry once
         the enrichment row is finished.
       - `_maybe_queue_artifact_enrichment` (`document_service.py:2220-2271`) never re-reads `run`. Prod treats
         that as a plan constraint; add an entry only if our twin check finds a Go analogue.
     - **E7**: after chunk_num 0, the UI re-parse dialog (`reparse-dialog.tsx:54`, `:120-130`) sends run=1
       without delete.
     - **E8** (SUSPECTED): the connector auto-parse (`connector_service.py:598`) does not stamp RUNNING first, so
       re-parse routes can delete chunks beside a live connector parse.
     - **E9**: the retry-exhaustion FAIL write `task_service.py:432` has no CANCEL guard. A CANCEL that lands after
       `:383` is overwritten (retry_count >= 3).
   - **New from prod**, the C3-F5b plan (`plan_c3f5b_compensation.md`, closed r3 plus amendment A1):
     - **F5b-1** (probably class B): a disabled document (status != VALID) at CANCEL with task rows is never
       settled. The settle set requires VALID (`document_service.py:1149`), and every re-parse refuses it. Reach:
       a stop (S1, S2, or W3 run=2 with delete) on a disabled document. It purges once the document is
       re-enabled.
     - **F5b-2** (SUSPECTED): RC-472's pre-swap FAIL stamp `_stamp_fail_unless_in_flight`
       (`task_service.py:738-755`, `:750` and fallback `:754`) has no CANCEL condition.
       - A failed `queue_tasks` start after a concurrent stop writes FAIL over CANCEL. The settle then takes
         `elif finished` → DONE over wiped stores.
       - The prod fix (A1-2: `skipped_cancel`, plus a filter_update with run != CANCEL) waits on the operator.
     - For R3 once F5b lands: P10 (`--requeue`) leaves CANCEL instead of a stranded RUNNING. Prod sends the
       full list at F5b-4.
   - Prod has the acknowledgement for E1-E9. The two F5b items asked for no reply.
4. **Rebase `prc267/go` onto U0** (06j item 5), with the two binding U0-P steps under 06l's "Done" (`test_canonical_plan.py:986` first, then the digest refresh; the `test_canonical_enrich` double gets `index_exist_strict`).
5. **Carried over:** RC-511, the RC-507 remainder, the optional delete-route trace, and the 06d "Unchanged" list.

## Facts and caveats

- U0 never reaches `spike/go-qdrant-rc1` or the main checkout before U12 (PLAN D4). The main checkout's
  `vision_sidecar/` was not touched this session.
- Sidecar module runs from the worktree: README "Lab-runtime test suite", with `-v <worktree>/vision_sidecar:/sidecar:ro`.
  - `test_canonical_answer` takes about 10 min, `test_canonical_abstain` about 8 min and `test_canonical_query`
    about 7 min.
  - A mutant that edits vendored bytes must also update that copy's manifest `sha256` and `bytes`; otherwise
    the worker refuses at start (`runtime_failure:ValueError:vendor_tool`).
  - Run mutants in a scratch copy of `vision_sidecar` with `internal` symlinked, never in the worktree.
- 06k's "Facts and caveats" stay binding in full, in particular:
  - **U7/U8, from sol u0b r1:** the merge removes `_apply_vision_store_changes`,
    `_reset_empty_vision_collection` and `_vision_stage_change_refusal`. `harness/gen_fork_settings_golden.py`
    and Go `PlanVisionStoreSteps` (`internal/forksettings/dataset.go:345-366`) still mirror them.
    `vision_quantization` becomes a dataset-defaulted key, so U0 bytes do not deploy ahead of U8 unless the Go
    route is checked to write it.
  - U0 stays pinned at `de13f98db`. RC-472 comes with the next re-vendor after U12.
  - `vendor_tool.py update` writes to its own `BASE/vendor`.
  - The R3 candidates' source is `ragflow_p1` `enumeration_r3_no_rows_wipe.md` r2 (`d82631d91`).
- U0-X (item 2): modules outside `u0p_record.md` §1 that import `canonical_answer` or
  `harness/q1e_prod_retrieval` were not run in U0-P. A diff there is classed U0-P's, not (d).
- U0-P's record is at `4b5196361`; a later record-only commit on `u0/revendor` adds the `client_tools` producer
  check.
- The 06j/06k facts still hold:
  - `ragflow_go-prc267` holds an uncommitted trial vendor that must never be staged.
  - The foreign `AGENTS.md` change in the main checkout must never be staged.
  - forktest on a worktree needs `LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision`.
