# Gate T slice A1 notes: re-vendor P1 invariant 170 (2026-10-07)

Committed in dd947e1c7. Plan: `gate_t_plan_v3.md` A1; map: `revendor_inv170_map.md`; review findings 42-46.

## Decisions

1. Vendor tool `update` action (finding 44). `vision_sidecar/vendor_tool.py update --source <P1> --commit <rev> --path ...`.
   Checks, all before any write: the current vendor equals the old manifest (`verify`); old manifest has no dirty flag;
   the commit resolves to a full 40-hex id; every `--path` is allowlisted (`safe_name`) and in the commit tree; blobs come from
   `git --no-optional-locks show <commit>:<path>` and each is compared with the tree's blob id (computed sha1 of the bytes);
   `review_metadata` runs on them; every other allowlisted file of the commit tree must be in the manifest and byte-equal to
   the commit (so the new manifest is exactly the audit of that commit, and an unlisted drift refuses the update); no
   vendored file may be missing from the commit; links/special modes refuse. The dependency block is recomputed on a scratch
   copy. Writes go through temp file + rename keeping the target's mode (first run produced 0600 files that the ingestor's
   uid could not read; caught by the lab suite, fixed, pinned by `test_written_files_keep_the_vendor_modes`).
   Every git call of the tool now has `--no-optional-locks` (also `audit`).
2. Plan mode (finding 45). The recorder accepts exactly one `reset_chunk_counts(0, 0)`, then either the queued record
   (one insert, no other doc update, one `begin2parse`, seed, queue) or the zero-range record (no insert, no begin2parse, no
   seed, no message, exactly one update `{run: "4", progress: -1, progress_msg: "HH:MM:SS Nothing to parse: ..."}`), result
   `ranges: []`. The pre-170 `{"chunk_num": 0}` update is refused. The plan result schema is unchanged.
3. Go zero-range. `forkrun.ErrNothingToParse` has the fork's text verbatim (no timestamp); the runner returns it after the
   prior-run purge and before the ledger. Upstream's failed-task path then writes FAILED and the terminal event
   `Task failed: Nothing to parse: ...`. The fork's `reset_chunk_counts(doc, 0, 0)` is already done by the run start
   (L16 `resetDocumentForRun`: document counts to zero, knowledge base moved by the same delta), so no new count write was
   added (a first draft that added one was redundant: its mutation survived, so it was removed). Go does not write document
   `progress=-1`/`run` for a plain failure; the task state and terminal event are upstream's failure representation.
4. Index adapters. `TaskService.get_by_id` is scoped to the attempt's task and reads `GET /task/chunk_ids?task_id=` (Go:
   `forkindex/state.go serveCheckpointRead`: attempt's task only, exactly one `task_id` param, no mutation fence, does not save
   the compensation baseline). `PUT` stays a replace. `DocumentService.credit_task_chunks` = `CreditLedger`: per attempt
   and phase, returns new total minus stored total (fork semantics), phase `toc` only, scope-checked ids, int >= 0 values.
   The index result gains an optional `credit` field (`{"toc": {"chunk_num", "token_num"}}`, final totals); Go validates it
   (`visioncanonical.validCredit`) and does not store or add it. Go has no `chunk_credit` column (pinned).
5. Provenance pins: `runner_test.go` (2 places), `fork_redelivery_test.go` (now one place, in the fixture helper) take
   `2d3c63ea42b5af9d77ff2f73c1a30854a5b4ffae` / manifest sha256 `e7050632f5620965066563704023567804ed6ee5788dc5b3bf21d33b3bf8ca12`.
   `forkrun/testdata/fork_canonical_docling_outline.json`: only the two provenance strings substituted (verified: `sed` of the
   HEAD bytes equals the file). It was NOT re-recorded: the chunk path is untouched by inv 170 (map section 3), so the bytes
   other than provenance are unchanged by construction; the main session's canonical regression (record manual test) should
   confirm. `record_manual_test.go` and `vision_replay_manual_test.go` read the manifest at run time (no hard-coded values),
   `validate_test.go` uses wrong-value mutations only: no change. Historical `docs/develop/audits/**` recordings left as is.
   The manifest hash pins only hold while `manifest.json` is not touched again.
6. Docs updated: `go_lab_rebase_prompt.md` (L1 head commit, L13 pins, L20 pins and zero-range text, L21 test names),
   `vision_sidecar/CANONICAL.md` (index side effects, plan recording and zero-range).

## Outputs

`vendor_tool.py update` for the 14 files: `{"files": 1233, "bytes": 18371183, "verified": true,
"static_dependency_complete": false, "missing_local_imports": [3 pre-existing], "source_head": "2d3c63ea4..."}`.
Dependency block identical to the old manifest; no `dirty` flag; 14 entries changed (12 modified, 2 new). All 14 new
sha256 re-derived from `git --no-optional-locks show 2d3c63ea4:<path>` independently of the tool.
P1 `git status` read only; P1 untouched.

### Re-vendored files

| path | old sha256 | new sha256 |
|---|---|---|
| `api/db/db_models.py` | 062a61a88a4dbcab92ca165643d2118a317cd5f75e163a2e89ca8ad9ebc3f901 | aff64a98536444336edbe9320c178bc8f09f3f267f1b30d56fdb6a06b9035747 |
| `api/db/services/document_service.py` | 65334d127fabcd127def8eccfc4183e416ec560fdd06d08786b4b2dc8ef8f97a | 819345c388f2eb35813cb78a853e855aa8c9bc3cf4f1960d9e7d1b6714c52169 |
| `api/db/services/file_service.py` | a32544732de846660b8b0f43a3fe74392884eab8c54ef7c44f8a77f51154339e | 50131230a3e2e106206280ec13c17a01b4e24e515d2709c24eede63c6b3dbb53 |
| `api/db/services/task_service.py` | a9e0ca6d797d5c11c9f217104890a9248ae45c0728d1db085b05cc1ad4e419eb | 7ef57e9df8c0e3a5438e28c3ff72984a487698ee8354815c7b6f3e4d6359adf3 |
| `rag/svr/task_executor.py` | 396db92f96c54d7d0ed2da0651347c0adb83278ed841a048a575f92b5572eebe | c8a054c83eabb6529b9cd6a3da5105c7ea7a9a6990cb8ec1a995e08c8e4ba58a |
| `rag/svr/task_executor_refactor/chunk_service.py` | 1846a29ecc747a9b65f2c39ff334ebbe0df5d4dd9e27647dacbf306dfc486537 | 488b6222eb34c8fa9c56582dca9929e670e463ba1f284c33c22ad12b06078964 |
| `rag/svr/task_executor_refactor/dataflow_service.py` | ccb4891fcec727c64c6c8f8af1c2b3663261aada1082a39403230195189d238b | 88e510feb63c05760651d7d4066d154e409663033c6b06e79b728a5d7cb8a0e5 |
| `rag/svr/task_executor_refactor/post_processor.py` | 4712ed7a6cb5b79bed32731624ed4fb01a7e824c5ecdfdeee90a94b4c2c3b25d | 5c430e5b7396fbecec9b345341694db8fc2df61a9cd192683aec609cec592538 |
| `rag/svr/task_executor_refactor/task_handler.py` | eeff6283841e66e48d1c510235a420ed47809216f31475e40a4664221cc51410 | efe117b844c7b6b9eb86022d395994e26520da7c310d461371faa73f8e742bb4 |
| `test/unit_test/api/db/services/test_document_service_purge.py` | df0977496628b6f8861144e76bc5aa17607b7eb94370988516dd02622fc9cbcf | e61e03c65a6419896b850ceb46bed4f2f46ce27bf5c55acf62906325733eda74 |
| `test/unit_test/api/db/services/test_lifecycle_inv170.py` | new file | 73e9042a0308863ee349089b990a649179b1247e7f54d9dc8056056fc99d9534 |
| `test/unit_test/rag/svr/task_executor_refactor/test_chunk_checkpoint_inv170.py` | new file | 67dd8949e53b3966427632b6b2d3d30485011ae8ba333c01160f38d98ba554c3 |
| `test/unit_test/rag/svr/task_executor_refactor/test_post_processor.py` | 8eaf283336812aab0fa750d04ef9426a5c1ac49f00e6755bc5b1549d6b78ea9b | 93b2c1d48dcda30fe1e859974a2cb45575c743030226885b108520b8776842d1 |
| `test/unit_test/rag/svr/test_task_executor.py` | dbd75d4b68aa0e5b51ba8e805956583fd9caf57d69d8360a29a20b76bbdd5366 | 9d31fe83abe4fa675492d4ecfc009472d1ce11ca77acf8298873773a481560e0 |

### Test runs (final state)

- Sidecar suite in the lab image (`test_canonical test_canonical_index test_canonical_plan test_vendor test_canonical_index_vision`):
  `Ran 143 tests in 327s, OK (skipped=1)` (the skip predates this slice).
- Vendored inv-170 tests in the lab image, against a scratch copy of the vendor tree in tmpfs (the mount is read-only and the
  conftest writes `ragflow_deps/`; an inert `conf/service_conf.yaml` was written into the copy; script in the session
  scratchpad `inv170.sh`): `test_lifecycle_inv170.py`, `test_chunk_checkpoint_inv170.py`, `test_post_processor.py`,
  `test_task_executor.py` pass; `test_document_service_purge.py` has 7 failures that need a MySQL server
  ("Can't connect to MySQL server on 127.0.0.1"); the same 7 fail identically on the pre-170 vendor (HEAD bytes), so they are
  environment, not regression, and the map's claim that this file runs offline is wrong for 7 of its 12 tests. Total
  100 passed + 5 passed (purge) / 7 failed (purge, needs DB).
- `builder-test.sh ./internal/ingestion/... ./internal/visioncanonical/...`: all packages `ok` (forkindex, forkrun, service,
  visioncanonical included), exit 0.
- Host: `python3 -B -m unittest test_vendor` (18 tests incl. 10 UpdateTests) OK.

## Mutation table (each pin broken, tests run, then restored)

| # | Mutation | Caught by | Result |
|---|---|---|---|
| 1 | vendor tool: git without `--no-optional-locks` | `test_git_calls_never_take_optional_locks` | killed |
| 2 | blob id not verified against the tree | `test_refuses_blob_hash_mismatch` | killed |
| 3 | unlisted allowlisted file not compared to the commit | `test_refuses_unlisted_change_and_leaves_vendor_untouched` | killed |
| 4 | unlisted new file admitted | same | killed |
| 5 | temp-file mode not preserved | `test_written_files_keep_the_vendor_modes` | killed |
| 6 | current vendor not verified first | `test_refuses_non_allowlisted_path_missing_blob_and_drifted_vendor` | killed |
| 7 | allowlist not enforced on listed paths | same | killed |
| 8 | reads the working tree instead of the committed blob | `test_update_rewrites_listed_blobs_and_manifest`, `test_refuses_blob_hash_mismatch` | killed |
| 9 | vendored file absent from the commit not refused up front | `test_refuses_a_vendored_file_the_commit_no_longer_has` (first run SURVIVED; test added; re-run killed) | killed |
| 10 | link/special mode admitted | `test_refuses_link_in_commit` | killed |
| 11 | dependency block not recomputed | `test_dependency_block_is_recomputed` | killed |
| 12 | `dirty: true` written | `test_update_rewrites_listed_blobs_and_manifest` | killed |
| 13 | plan: reset not required / missing reset admitted | `PlanRecordTests.test_count_reset_must_be_exactly_zero_and_once` | killed (2 variants) |
| 14 | plan: zero-range fail record `run` / `progress` / message / field set / begin-seed-queue unchecked | `test_zero_range_record_fails_closed_on_any_other_shape` | killed (5 variants) |
| 15 | plan: queued branch allows a doc update | `test_queued_record_fails_closed_on_any_other_shape` | killed |
| 16 | plan: empty insert admitted | same (first run SURVIVED because the old test failed on another check; test rewritten; re-run killed) | killed |
| 17 | lab plan: `Documents` without `reset_chunk_counts` | `ForkPlanTests` (lab) | killed |
| 18 | lab plan: zero-range branch removed | `test_zero_range_document_is_failed_by_the_fork_with_its_message`, `test_zero_pages_is_a_valid_empty_plan` (lab) | killed |
| 19 | index: credit returns its arguments / adds instead of sets | `CreditLedgerTests.test_returns_the_difference_to_the_phase_total` | killed (2) |
| 20 | index: `chunking` phase admitted | `test_refuses_phases_the_path_does_not_use` | killed |
| 21 | index: credit task scope / document scope removed | `test_refuses_foreign_ids` | killed (2) |
| 22 | index: result `credit` unchecked | `test_result_carries_the_totals_and_rejects_anything_else` | killed |
| 23 | index: `chunk_ids` task id not quoted | `test_null_is_none_and_the_id_is_quoted` | killed |
| 24 | index: credit not reported in the outcome | `test_credit_recorded_by_the_fork_reaches_the_result` | killed |
| 25 | lab index: `TaskService.get_by_id` not patched / unscoped / reads `""` instead of the gateway | `test_checkpoint_append_and_credit_on_the_real_fork` | killed (3) |
| 26 | lab index: `credit_task_chunks` not patched | same | killed |
| 27 | lab vendor (temporary edit, restored, manifest check re-run OK): checkpoint not de-duplicated | same (duplicate-id fixture, finding 46) | killed |
| 28 | Go gateway: GET task scope removed / extra and duplicate params admitted | `TestGatewayCheckpointReadRefusals` | killed (2) |
| 29 | Go gateway: GET behind the mutation fence / saves the compensation baseline | `TestGatewayCheckpointReadIsNotAMutation` | killed (2) |
| 30 | Go gateway: PUT appends instead of replacing | `TestGatewayCheckpointReadReturnsTheAttemptsRecordedIDs` | killed |
| 31 | Go result: any credit phase admitted / negative credit admitted | `TestValidateIndexResultCredit` | killed (2) |
| 32 | Go result: `DisallowUnknownFields` on credit | n/a, redundant behind `exactObject` | SURVIVED; code removed |
| 33 | Go runner: fork message altered | `TestRunnerFailsWithTheForksMessageWhenItPlansNoTask` | killed |
| 34 | Go runner: zero-range plan no longer ends the run | `TestForkRunWithNoParseTaskFailsLikeTheFork` | killed |
| 35 | Go service: extra count reset on zero-range | n/a, redundant behind L16 | SURVIVED; code removed |
| 36 | Go: `ChunkCredit` added to `entity.Task` | `TestGoTaskTableHasNoChunkCredit` | killed |
| 37 | Go: TOC credit leaks into absolute counts | `TestForkRedeliveryAfterCountsDoesNotDoubleCount` (credit variant) | killed |
| 38 | Go: provenance pin differs from the fixture | `TestRunnerIndexesEachRangeAndFoldsMetadata` and 3 more | killed |

## Not done / for the main session

- Gate D index trial, plan acceptance with a real PDF through the app image, Gate V smoke: not run (told not to). The app
  image embeds nothing from the vendor tree (live mount), but `fork_document.go` reads `manifest.json` at runtime: restart
  the ingestor before the trial so it picks up `source_head` and the new manifest hash.
- The fixture `fork_canonical_docling_outline.json` was substituted, not re-recorded (see 5).
- `test_document_service_purge.py` needs MySQL (7 tests); not runnable offline here, identical failure before the re-vendor.
- A fully orphan TOC path is not exercised end to end: nothing in index mode calls `insert_toc_chunk` yet (T2). The adapters
  are exercised by the real fork's `PostProcessor.insert_toc_chunk` in the lab test.
- The CLAUDE.md "never re-copy" boundary line is operator-owned; unchanged. L1 in `go_lab_rebase_prompt.md` already carried the
  exception text; I updated only the head commit. The ledger entry for the exception is the Gate T paragraph of
  `go_migration_execution.md` (committed 4098b318c, before the copy).

## Review follow-ups (review_slice_a1.md, SHIP)
- A1-1: notes corrected (commit and ledger references).
- A1-2: `vendor_tool update` refuses a non-100644 blob ("Executable files are not vendored"):
  the manifest records no modes and the sidecar executes no vendored file. Pin
  `test_refuses_an_executable_blob`; disabling the check fails it. test_vendor: 19 OK.
- A1-3: finding 46 is PARTIAL: 7 of 12 tests of `test_document_service_purge.py` need MySQL and
  have not run green (same on the pre-170 bytes). They are to run against the oracle stack's
  throwaway MySQL in the Gate T acceptance slice.
- A1-4: accepted divergence (document row vs terminal event for "Nothing to parse"), recorded.
