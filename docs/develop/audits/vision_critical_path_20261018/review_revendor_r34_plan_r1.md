# Review r1: revendor_r34_plan.md

Reviewer: codex-code-reviewer agent, TIER complex, 2026-10-25. Plan reviewed:
`docs/develop/audits/vision_critical_path_20261018/revendor_r34_plan.md` (66 lines). Read-only review.
Findings are appended as they are verified.

## Findings

Reviewer: codex gpt-6-astra (profile: default), output
`/tmp/claude-1000/-home-jo-rf-ragflow-go/bfdc8f57-7092-4f0b-9631-ca6d66d082f9/scratchpad/codex_revendor_r34_r1.out`;
every finding below re-verified against the code, the manifest and fork git by the agent; F6-F11 are the agent's own.
Codex left the tree unchanged (`git status --short`).

### F1 High — the vendor tool cannot execute steps 1, 3 or 5 as written (VERIFIED)
Plan :40-47, :53, :59. `vendor_tool.py:193-261` (`plan_update`) verifies the old tree, refuses while any file has
`lab_change` unless `--allow-lab-change`, and requires every allowlisted file of the target commit to be in `--path`
or already byte-equal (`Unlisted new file in commit` / `Unlisted file differs from commit`). Simulated against
`8d064d14a`: 80 vendored files differ and 48 allowlisted files are new, so `update --path vision_pipeline.py` (step 1)
or any per-group update (step 3) raises. Copying bytes without `update` fails step 1's own `verify` (byte drift,
`vendor_tool.py:148-170`) until step 5. `update` rebuilds every entry as `{sha256, bytes, dirty}`
(`vendor_tool.py:254`), erasing all 44 `lab_change` records; `record_lab_changes` (`:277-298`) has no CLI action
(`main`, `:301-323`), prior use was an in-Python call (`test_q1e3_prodbug.py:762`). Step 5 ("lab changes with
`vendor_tool.py update`") is not what the tool does.
Fix: state the mechanism. Either (a) one `update --commit <40-hex 8d064d14a> --allow-lab-change` over all 80 + 48
paths (its other precondition holds: 0 manifest entries are `dirty`), then re-apply the retained lab hunks from step 2 and record them with `record_lab_changes` (a reviewed script,
or a new `record` CLI action as its own reviewed change), `verify` after; or (b) a reviewed partial-revendor mechanism
(per-file target revision, provenance, retained L1 metadata, manifest valid at every checkpoint). Step 1 "alone" is
only possible under (b).

### F2 High — 48 of the "101 not vendored" must be vendored; 4 are runtime modules (VERIFIED)
Plan :64-65. The update requires every allowlisted new file (F1). At `8d064d14a`: `common/liveness.py` is imported by
`llm_service.py:30`, `rag/llm/chat_model.py:36`, `rag/nlp/search.py:32`, `chat_api.py:61`;
`rag/utils/dataset_language.py` by `text_lexical_migration.py:34`, `text_sparse_migration.py:49` and the new
`rag/utils/heading_prefix_sparse_reconcile.py:42`; `rag/prompts/agentic_rag_router.md` is read by
`load_prompt("agentic_rag_router")` (`agentic_rag.py:375`), which no import check sees: it fails only when the agentic
router runs (`/lab-assets/rag/prompts` is bind-mounted from `vendor/rag/prompts`). The other 44 are fork pins.
"A new import would show as a lab-image import error" is false for the prompt and for lazily imported modules.
Fix: list the 48 in step 2 as admitted files (4 runtime, 44 pins); drop the "not in scope" claim for them; check
prompt/resource reads (`load_prompt`, file opens) as well as imports.

### F3 High — the invariant groups are neither separable nor complete (VERIFIED)
Plan :53-56. Whole files span groups: `dialog_service.py` carries inv-180..183, 189/190, 191, 194..198, 201, 203;
`llm_service.py` 188, 189/190, 194..198, 199; `chunk_api.py`, `db_models.py`, `agentic_rag.py` 194..198 and 202.
Concrete cross-file contract: vendored `dialog_service.py:1958` unpacks two values from `assemble_section_groups`,
fork HEAD (`:1963`) unpacks three (inv-201, `section_evidence.py`); any order of whole-file groups breaks one
caller. inv-204 also changes `doc_metadata_service.py` (fast-forward), not only `qdrant_conn.py`. The groups omit
pending inv-172, 173..175, 176..179, 180..183, 184, 185, 186/187 and 192 (positions table: e.g. `admin/server/auth.py`
90ca91295, `agent_api.py` 6f5cfe3c6, `dataset_api_service.py` 750acf7cb), though the plan's title is inv-187..205.
Fix: step 2 enumerates pending commits for all 80 + 48 files (not only the 17) and derives dependency-complete
batches with explicit target revisions; with F1 (a) the honest shape is one batch, verified per invariant by its
pins after the copy.

### F4 Medium — 7 of the 63 "no lab change" files carry `lab_change` records, vision_pipeline.py included (VERIFIED)
Plan :22, :30-31. `manifest.json` records `lab_change` for `api/db/services/vision_pipeline.py` (RC-24, RC-25),
`llm_service.py` (PB-1), `section_evidence.py` and `rag/utils/sections.py` (PB-5),
`test_dialog_service_final_answer.py` (RC-24/25/26), `test_dialog_service_rag_agent_messages.py` (RC-26),
`test_section_evidence.py` (PB-5). All 20 "same" files and all 17 merge files carry records too (7 + 20 + 17 = 44; e.g. `common/string_utils.py`, `rag/nlp/synonym.py`,
`rag/flow/parser/parser.py`, `rag/utils/vision_rag.py`). Byte equality with a fork revision means the fork adopted the
change, but each record still has to be discharged (it triggers F1's refusal). Lab tests read these records:
`test_prodbug_evidence_text.py:146` (`common/string_utils.py` lab_change.fork_sha256) and
`test_prodbug_qdrant_fork.py:29` (`qdrant_conn.py`); both KeyError once `update` drops the records.
Fix: step 2 covers all 44 L1 records: superseded (fork commit named) or retained; list the lab tests that read
`lab_change` and update them in the same change.

### F5 Medium — lab copies of fork code outside the vendor and route-only fixes are not covered (VERIFIED)
`test_canonical_answer.py:1641-1681` (`RouteCopyDriftTests`) pins digests of copies kept in `canonical_answer.py`.
Recomputed on fork HEAD: `chat_api.session_completion` and `api_utils.server_error_response` change (the other five
are unchanged). The test fails after the re-vendor and `canonical_answer.run_turn` / `error_body` need re-review or a
port (inv-199 stream liveness, inv-176..179). Separately, the answer worker refuses `api.apps` imports
(`canonical_answer.py`, `api_apps_imported`) and Go owns the HTTP routes, so the route-file parts of inv-197 (rerank
fallback markers), inv-198 (chunk store refusals) and inv-202 have no lab runtime reader; the per-group smoke cannot
observe them.
Fix: add the copy re-review (with the digest update) to step 3; in step 2 classify every route-level fork change as
Go port needed / already in Go / recorded gap, and say so in the register's lab-status lines.

### F6 Medium — step 1's acceptance check observes nothing as written (VERIFIED)
Plan :48-49. `vision::<doc>::<page>` is the pre-hash input (`_derived_vision_page_image_id`); the requested keys are
`415b04a6…-a0844ae424262a33`, `-53b8fcc7897f0b6a`, `-27794ce599911080`, `-4edefb06b31f5860`, seen as
"skipped image load failure" lines in `s3b/out/tcm/worker_stderr.log:738-771` (turn `insomnia_acupoints`,
`mode=qa … prefer_source_chunk_crops=True`). Absence alone also passes if the lookup wrongly returns an empty set (then
PDF documents lose their page images). Lab data supports the fix: lab MySQL `document.type` is `doc`/`epub` for
`4dcff8ae`, `pdf` for `0870d1fe` and `16c0ee6c`.
Fix: assert (1) none of the 4 keys requested and no 404/skip line for them; (2) the 4dcff8ae region chunks now produce
`kind=stored` specs (the new branch); (3) the PDF chunks of the same turn still produce `kind=page` specs; (4) no
"page-image document lookup failed" warning; (5) the 2026-10-24 recording is the before-baseline. The S3b run is a
one-off container (`s3b/compose.record.yml`, `docker/compose.w2a-step0.yml`), not the restarted api: add a deployed
observation (worker provenance `manifest_sha256`/`fork_commit` from `load_answer_modules`, or the api worker log).

### F7 Medium — restart scope omits the ingestor (VERIFIED mount; SUSPECTED worker lifetime)
Plan :33-34, :47. `docker inspect`: `ragflow-go-app-ingestor-1` mounts `vision_sidecar -> /sidecar` and
`vendor/rag/prompts` like api and admin. Step 3 changes ingestion-side files (`task_executor.py`,
`artifact_enrichment.py`, `chunk_post_processor.py`, `qdrant_conn.py`, `sparse_vector.py`, migrations).
Fix: per batch, name the containers to restart (api then admin; ingestor for ingestion files) and make "no ingestion
task RUNNING" a concrete check (query and expected result) run before the copy and again before the restart.

### F8 Medium — source revision not pinned and committed-only reads not stated (VERIFIED)
Plan :20, :40, :53, :57. The fork working tree is dirty (`llm_service.py`, `search.py`, `task_executor.py`,
`vision_rag.py`, `validation_utils.py`, `patch_grounding.py`, …). `update` reads committed blobs (`git show`,
`vendor_tool.py:240-244`), but `audit` and `copy` read the working tree (`:132-146`, `:326-336`). "Fork HEAD" moves
(RC-28 is in progress in the fork).
Fix: name the full 40-hex target SHA everywhere; allow `update` only, forbid `audit`/`copy`; re-measure if the target
changes; RC-28 is a later, separate update.

### F9 Low — no rollback (VERIFIED)
`update` writes blobs then the manifest file by file (`vendor_tool.py:263-273`); a failure midway leaves `verify`
failing on a live bind mount. Fix: commit before and after each batch in ragflow_go; rollback = `git checkout` /
revert of `vision_sidecar/` plus the same restarts; back up nothing else (no data step).

### F10 Low — inv-195's vision hunk and its pin belong to different batches (VERIFIED)
Plan :41-42. The 4 lines are self-contained (they read only the argument's own `<key>_enabled`, default enabled;
callers `dialog_service.py:498,2045` and `vision_pipeline.py` itself). The inv-195 pin
`test_llm_setting_penalties_round3.py` (one of F2's 48 new files) has one test of this hunk,
`test_dialog_generation_config_honours_a_stored_disabled_flag` (through the `dialog_service` re-export); its other
tests need `llm_service.resolve_llm_setting` (inv-195, lab-changed PB-1 file, pending) and the `db_models.Search`
default (pending), so the file copied at step 1 fails. RC-26's lab change in `dialog_service.py` overlaps
inv-194/195.
Fix: state inv-195 as partial until the batch with `llm_service.py`/`db_models.py`/`dialog_service.py`; copy the pin
there (or run only the one test id at step 1).

## Impact checked
- `_page_context_image_id_for_page` / `_build_prompt_image_specs` / `_prompt_image_ids` /
  `_prompt_image_data_uris_with_specs` (inv-205; git diff `f65316eb6..8d064d14a`, grep over `vision_sidecar/`):
  production callers only in vendored `dialog_service.py:1998, 2572, 2797` (via `dialog_service` re-exports); the
  rest are vendored fork tests (`test_dialog_service_prompt_sanitization.py`, `test_mixed_evidence_grounding.py`,
  `test_group_grounder_specs.py`, `test_dialog_service_final_answer.py` fakes). No lab code outside the vendor calls
  them. New parameters are keyword with defaults: the lab's lab-changed `dialog_service.py` stays call-compatible.
- `_llm_generation_config` (inv-195): `dialog_service.py:498, 2045` and inside `vision_pipeline.py`.
- Go seam (CodeGraph `callers`): `ChatSessionService.forkRelay` (`internal/service/chat_fork_stream.go:46`) <-
  `forkTurn` (`chat_fork.go:145`); `PoolAnswerer.Stream` (`internal/forkanswer/contract.go:270`) has 0 CodeGraph
  callers (interface dispatch; Codex resolved it through `Answerer.Stream` with Serena). Python entry:
  `canonical_answer.load_answer_modules` imports `api.db.services.vision_pipeline` (ANSWER_MODULES) from the vendor.
- Imports at HEAD: `FileType` (`vendor/api/db/__init__.py:40`, PDF="pdf", VISUAL="visual"), `DB`
  (`db_models.py:1038`), `Document` (`:1325`), `thread_pool_exec` (`common/misc_utils.py:245`) present; peewee is a
  lab dependency (the loader already uses it). `document.type` is a lab column (Go `internal/entity/document.go:30`,
  not in `RELOCATED_COLUMNS`, so not masked by `narrow_models`); Go writes the same values
  (`internal/utility/file.go:32,47`).
- Dependency closure (vendor_tool `dependencies` over the 1,234 vendored + 48 new files at `8d064d14a`): no missing
  local import, no new third-party root.

## Verified clean
- Counts: 201 changed paths (81 A + 120 M, `git diff --name-status d0cfeec38 8d064d14a`), 49 commits, 101/20/80,
  63 matching / 17 NOMATCH in the positions table.
- `vision_pipeline.py` lab blob = fork `f65316eb6`; delta +51/-1 from `6a7dadf60` (4 lines) and `45395f75a` (rest);
  `45395f75a` touches no other runtime file. The inv-195 hunk needs no helper from the rest of `6a7dadf60`.
- The S3b answer stub classifies requests by system message (`harness/answer_stub.py`), so changed image sets do not
  turn the stub turn into a MISS; the statement classifier admits a `document` SELECT.
- "No RUNNING ingestion" and "restart api then admin" are stated (but see F7).

## Verdict
**Not ready.** F1-F3 make steps 1, 3 and 5 unexecutable with the current vendor tool and the grouping unsound; fix
the mechanism (F1), the file set (F2), the batching (F3) and the L1 enumeration (F4) in the plan, then re-review
(round 2). F5-F10 are plan additions.
