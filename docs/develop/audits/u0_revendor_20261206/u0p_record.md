# U0-P: the class-(b) re-pins of DESIGN §3 (2026-12-06)

Worktree `/home/jo/rf/ragflow_go-u0`, branch `u0/revendor`, on the U0-B vendor run (`e7dde84b8`, vendor at fork
`de13f98db`). Runs are one module per process in the lab image (README "Lab-runtime test suite", worktree
`/sidecar` mount). "Before" means `u0/revendor` with the U0-B vendor and no U0-P change.

## 1. Cells

| DESIGN §3 row | Before (id → outcome) | Change | After | Mutants |
|---|---|---|---|---|
| `test_vendor` | `test_real_manifest_is_format_2_with_a_commit_per_entry`, `test_per_file_commits_are_exactly_the_recorded_ones`, `test_lab_changes_are_exactly_the_recorded_ones` FAIL | `BASE_COMMIT` = `de13f98db`; `LAB_CHANGES` and `PER_FILE_COMMITS` written by script from `manifest.json` (equal to `u0b/update_result.json`); the per-commit constants that only fed `PER_FILE_COMMITS` are removed (no entry sits ahead of the base) | OK, 70 run, 4 skipped | 5/5 killed (§2) |
| `test_fork_embedding_check` | `test_the_golden_is_generated_from_the_vendored_file`, `test_the_generator_prints_the_committed_golden` FAIL | golden regenerated in the lab image; it equals the old file byte for byte except `source_sha256` (`eedc2c40…` → `841808c0…`). `CopyDriftTests` passed before: `check_embedding`'s digest did not move, so only the line references move (`:1852-2074` → `:2122-2344`) | OK, 6 run | — (the existing generator pin) |
| `test_canonical_answer` `RouteCopyDriftTests` | `test_the_copied_route_functions_are_the_reviewed_ones` FAIL | §3 | OK, 121 run, 3 skipped (the module's 3 skips are unchanged) | §3 |
| `test_q1e_prod` | `test_every_assertion_holds_on_the_vendored_tree` FAIL (`llm_service.py:416`) | re-pointed to `:421`: the same text, moved by RC-255's five lines in `describe_with_prompt` (`:397-405`); the call site is `describe_with_prompt_and_logprobs`, unchanged | OK (exit 0) | — |
| `test_canonical_abstain` | `test_missing_collection_is_zero_candidates`, `test_records_are_the_forks_with_the_s11_fix` FAIL (`'Conn' object has no attribute 'index_exist_strict'`), nothing else | the double answers `index_exist_strict` under its own recorded name (its unused `index_exist` goes); `:513` re-pinned; new cell `test_a_failed_strict_probe_fails_the_export_with_no_records` | OK, 31 run | killed: the double's strict probe answers False instead of raising, so the export returns `result` with no records and the new cell fails |
| `test_canonical_query` RC-464 | `test_backend_failure_at_a_swallow_site_stays_fork_behaviour` FAIL at its text half: `ok: False`, `UnexpectedResponse` 500 (the fork's strict `search` existence check, `qdrant_conn.py:1624-1626`) | the test is split: the text half becomes `test_backend_failure_at_the_text_exists_raises_as_in_the_fork` (the fork's exception, `ok: False`, the 500 `UnexpectedResponse`); the old id keeps the relation-scroll half, which is still a swallow site. `QUERY.md`'s gateway paragraph follows | new id OK. The old id still FAILs, now only on its vision half (`boundary: side_effect_denied`, class (a) S-QRY, cleared by the rebase). Module failure ids before = after (15 FAIL, 8 ERROR, same set) | killed: `search` back on the swallowing `index_exist` (vendor byte and manifest digest changed in a scratch copy only) answers `ok: True`, no chunks |
| `test_canonical_plan` enrichment digest | `test_enrichment_golden_sources_are_the_vendored_files` FAIL | **deferred** (§4) | FAIL (deferred) | — |

## 2. `test_vendor` mutants

Each mutant edits the pinned value in the test file and runs the one pin on the host (`pytest -k`):

| Mutant | Pin | Result |
|---|---|---|
| `BASE_COMMIT` back to `22bb64331` | `test_real_manifest_is_format_2_with_a_commit_per_entry` | killed |
| `cv_model.py` dropped from `LAB_CHANGES` | `test_lab_changes_are_exactly_the_recorded_ones` | killed |
| `test_task_executor.py` register without `RC-267` | same | killed |
| `dataset_api_service.py` fork digest replaced | same | killed |
| one entry added to `PER_FILE_COMMITS` | `test_per_file_commits_are_exactly_the_recorded_ones` | killed |

## 3. The route copy (`RouteCopyDriftTests`)

The pinned digests were recomputed over the vendored files at `411318905` and at `u0/revendor`. Two of nine moved:

- `_default_sse_idle_timeout` (`chat_api.py:111-141`): the docstring only. It gains RC-243's sentence (a stream
  read inside a non-stream call reports per chunk, tool rounds per reply and per tool batch). The body is
  unchanged, so the copy in `canonical_answer.py` is unchanged.
- `session_completion` (`chat_api.py:1700-1926`): RC-258 (invariant 260) adds the fork's first statement after
  `get_request_json()`:

  ```python
  refused_keys = refused_client_chat_keys(req)
  if refused_keys:
      return get_data_error_result(message=refused_client_chat_keys_message(refused_keys))
  ```

  The predicate (`api/utils/chat_request_refusals.py:26-30`) refuses either `tools` or `toolcall_session` when
  the key is present, whatever its value. Go already refuses the same keys before any write
  (`internal/service/chat_fork.go:355-361`, `forkanswer.RefuseClientTools` = `client_tools`), so a lab request
  never reaches the worker with them. Producer check: the only non-test `AnswerFrame` is built in `forkTurn`
  (`chat_fork.go:235`, its one caller `chat_session.go:1290`), from `in.body` after `forkRefusals` ran on the same
  decoded body (`:163`). `openai_chat.go:620`'s `"toolcall_session": nil` is the Go pipeline's own kwargs and never
  becomes a fork frame. The copy `run_turn` now raises `BoundaryError("client_tools")` at the fork's
  position, through the fork's own predicate, as it already does for `pass_all_history`, `no_store_history` and
  `chat_model_override`. The fork's message differs from Go's refusal text. The Go comment (`chat_fork.go:355`) cites an
  operator decision of 2026-11-23 to refuse; the register entry was not re-read here. U0 does not change Go's
  text. `ANSWER.md` lists the new boundary code.
- Pins: `RunTurnTests.test_refused_shapes_never_run` gains `client_tools` (`tools: []`) and `client_session`
  (`toolcall_session: null`, the "any value" half). Mutant (the boundary disabled in a scratch copy): both new cells
  fail, and the three existing cells still pass.
- The line references in `canonical_answer.py`, `ANSWER.md`, `QUERY.md`, the tests and `CANONICAL.md`'s two
  re-ported anchors were already stale before U0 (for example `:1648-1872` against `:1694-1916`). After sol r1 F1
  they name the U0 lines. Other `CANONICAL.md` line anchors into moved vendored files were not swept (§7).
- `RunTurnTests` also gains `client_tools_first` (sol r1 F5): `tools` together with `pass_all_history` and
  `llm_id` answers `client_tools`, which pins the fork's position (`chat_api.py:1703-1706`, before every other
  request check). Mutant (the check moved after `chat_model_override`): only this cell fails, with
  `'pass_all_history' != 'client_tools'`.
- sol r1 F2: the setup-error wording was wrong before U0. `pop_generation_config` (`chat_api.py:1722`) runs before
  the route's `try` (`:1724`), so the app's `errorhandler(Exception)` answers it (`api/apps/__init__.py:70`). The
  body is the same; `canonical_answer.py` and `ANSWER.md` now say so.

## 4. Deviation: the enrichment golden digest stays red on `u0/revendor`

DESIGN §3 allows the `plan_enrichment_golden.json` source digest to be refreshed only after
`test_enrichment_verdict_equals_the_forks_functions` (`test_canonical_plan.py:986`) passes. On `u0/revendor` it
cannot: all 16 golden-case subtests error with `SideEffectDenied` at the vendored `task_service.py:814`
(`KnowledgebaseService.get_vision_state`), which `u4_design.md` §1.4 classes (a) S-PLAN, D-U4-2. The slot lands
on `prc267/go`.

- The digest is **not** refreshed here. Neither the test nor the plan adapter is changed to make `:986` runnable.
- **Binding on the `prc267/go` rebase onto U0:** run `:986` there first, then refresh the
  `rag/utils/vision_rag.py` digest in `plan_enrichment_golden.json` only if it passes. The 06k handover's rebase
  item does not state this condition. The next handover and the ledger checkpoint carry it, and DESIGN §3
  classes the id for the U0-X gate (sol u0p r1 F3, F4).
- Supporting evidence only (it does not replace the precondition): the half of `:986` that needs no plan slot
  (the fork's `is_artifact_enrichment_enabled_for_doc`, `expected_artifact_enrichment_version`,
  `artifact_enrichment_vlm_model_for_doc` and `is_vision_enabled_for_doc` on each case's raw configs) was run in
  the lab image against the U0 vendor: 16 of 16 cases equal the golden's `enrichment`, no mismatch.
- `test_canonical_plan`'s other two FAILs are not U0's: `test_cli_isolated_round_trip` (a, S-PLAN) and
  `test_effective_config_mirrors_the_datasets_defaulted_keys` (c, RC-357/U8). Its 144 errors are all the (a)
  `get_vision_state` signature.

## 5. Checks

- Lab image, one module per process, worktree mount: `test_vendor`, `test_fork_embedding_check`, `test_q1e_prod`,
  `test_canonical_abstain` and `test_canonical_answer` exit 0. `test_canonical_query`: the same 23 failing ids
  as before (§1), plus the new RC-464 id, which passes.
- Host: `vendor_tool.py verify` passes, with 1452 files. `pyright --project vision_sidecar/pyrightconfig.lab.json`
  reports 6 errors, all missing imports (`minio`, `docling`, `pypdf`) or a `golabinfra` attribute error, and none
  in a file U0-P touched.
- Mutants run in scratch copies of `vision_sidecar`; the worktree was never mutated. The query mutant also
  updates that copy's manifest digest, because the worker refuses a drifted vendor at start
  (`runtime_failure:ValueError:vendor_tool`).

## 6. Not U0-P's

- The `prc267/go` `test_canonical_enrich` double (`:1285`) needs the same `index_exist_strict` answer at the rebase
  (DESIGN §3, sol r1 #6).

## 7. Review

- **sol r1** (`review_sol_u0p_r1.md`): **APPROVE WITH CHANGES**, five Low findings and no hidden behaviour change.
  F1 (stale line references), F3 (the gate's class list, now DESIGN §3), F4 (record wording) and the optional F2
  and F5 are applied in the fix commit. After it, the answer, query and vendor modules were re-run (§5).
- Remaining gap, outside this diff and not a regression: `CANONICAL.md` holds further line anchors into files
  U0 moved. A line-anchor sweep belongs to the U0-X record or a docs unit.
