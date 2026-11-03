# Handover R56: D15 (upstream v1.0.0-rc3) after the merge commit (written 2026-11-03)

Read first: repository `CLAUDE.md`/`AGENTS.md`, MEMORY index ("Rebase plan first, Astra review", "Rebase history",
"Mutation-test every pin", "rc2 build.sh wipes native cache"), the binding plan `d15_rc3_plan.md` (r2 + §12) and
the per-hunk log `d15_rc3_merge_log.md` in the worktree (the copy in the main checkout is older).

## State

- Worktree `/home/jo/rf/ragflow_go-rc3`, branch `lab/d15-rc3`: merge commit `0aef34f67` (parents lab tip
  `7030143dd`, rc3 `03c124615`). Nothing merged into `spike/go-qdrant-rc1`, nothing deployed, the lab runs rc2.
  Main-checkout docs (plan, reviews, facts, R55, this file) are not in the worktree branch: merging the branch
  into the main checkout later gives an add/add on `d15_rc3_merge_log.md` only (take the worktree's).
- Private build root `/home/jo/rf/ragflow-go-lab/build-rc3` (native/cpp/script-cache/deps copied from build-rc2;
  go-mod/go-cache/wordnet symlinked to the shared root; rc3's new Go modules were added to the shared go-mod by
  one `go mod download`). ORT `onnxruntime-v1.29.0-patch2` installed there (zip sha256 `1d41cc9c…4da1` equals the
  release's `.sha256`; lib stamp `v1.29.0-d5e6a117d7444fe3`); the rc2 lib moved to `build-rc3/ort-rc2-backup/`.
  Binary `build-rc3/bin/ragflow_server` (LLD 20.1.8): `--help` of api, admin, ingestor, syncer print usage (exit 1,
  as documented). The shared `build/bin` (bind-mounted into the lab apps) is untouched.
- Verified: Go unit tier 155 packages ok (`GO_LAB_BUILD=…/build-rc3 bash docker/go-lab-test.sh ./...`);
  new/changed pins mutation-killed (`TestForkPatchIsRefusedByName`, `TestApplyDatasetParserConfigRefusesForkDatasets`,
  the three `TestResetTasks*`, `TestIngestWithApplyKBWritesTheForkRow` apply_kb split,
  `TestAdminWritersLeaveTheOwnerRowTheDefaultsReaderFinds`, `TestForkTurnFrame` tenant_defaults, Python
  `TenantDefaultsTests`); sidecar `test_canonical_answer` in the lab image with `/sidecar` from the WORKTREE
  (107 tests OK, 2 skipped; script below), `vendor_tool.py verify` true, pyright: only import-resolution errors
  (the worktree has no `.runtime/`); web: `npm ci` in the worktree, oxlint exit 0, touched jest dirs 273/273
  except rc3's own `setting/index.test.tsx` (upstream defect: mocks a module rc3 deleted), 75 tsc errors none in a
  resolution-touched file.
- Running/landed at hand-off (read their files, then fold findings in): silent-blend hunt
  `scratchpad/silent_hunt.md`, invariant verification `scratchpad/d15_invariant_verification.md` (session
  scratchpad `/tmp/claude-1000/-home-jo-rf-ragflow-go/233145c6-220f-4708-8e82-bd25a6904dbf/scratchpad/`; copy
  both into `docs/develop/audits/vision_critical_path_20261018/` when you take them over; /tmp does not survive).

## Decisions taken during the resolution that the diff review must see (all in the merge log)

1. chunk_method value check: rc3's builtin-registry check NOT taken; L34's fork value set stays (rc3's 12
   templates lack the fork's `knowledge_graph`/`tag`). Lost lab visual/presentation refusals restored.
2. arch_test (rc3's singleton guard): four lab fork files whitelisted with reasons; moving them onto
   `ingestion.Deps` is a follow-up.
3. `common.SuccessNoMessage` restored as the fork's `get_result` success envelope (no `message` key; the old one
   sent `"message":null`). Verify the three call sites never pass nil data the fork would omit.
4. Upstream PATCH: rc3 envelope, no projection (dead after the §5 refusal); the fork PATCH keeps the projection.
5. Option A seam: `forkanswer.Service.TenantDefaults` injected (production `dao.TenantDefaultModels`); frame key
   `tenant_defaults`; sidecar `TenantDefaultColumn`. `forkHistory` re-reads the session with `IncludeReference`.
6. `fillOwnerDefaultModels` dropped: rc3 moved `user_default_llm` parsing to an EE stub, so configured defaults are
   empty in this build (the live lab config sets none either).
7. Re-parse confirm after a parser change only for upstream documents (the fork PATCH resets itself).
8. Pre-existing (lab tip): `TestDeleteUserPurgesForkDocumentOutput` fixture lacked `fork_enrichment_decision`.

## Next, in order (plan §2 step 3 onward)

1. Silent-blend hunt DONE (`d15_silent_blend_hunt.md` in the worktree, commit c247e8202): no regression; open
   items 2/4/6/8 in the merge log (admin-role join rule, connector purge tenant, per-member default rows vs the
   owner-row reader, `toc_enhance`). Verify 4 and 8 read-only in ragflow_p1 and add register entries where the fork
   has them (`git diff` the register before staging). Invariant verification DONE (`d15_invariant_verification.md`
   + `d15_l30_enum.md` in the worktree, commit feb4cbb9d): no L1-L37 regression. Its doc-update list (stale
   L18/L23/L24/L31/L32/L33/L36/L37 text, record the 128/256/512 bits, L6 `SetNX (bool, error)`) feeds L38 in step 6.
   Before the migrate dry run: count duplicate `ingestion_task` rows in the lab DB copy (rc3's
   `repairDuplicateIngestionTasks` deletes older terminal ones and refuses on active ones). New pre-existing gap:
   rc3's empty-`doc_ids` metadata summary reads a whole fork dataset's doc-meta (read-only).
2. §8.4 lock order (read + `lock_order_mysql_integration_test.go` on the throwaway MySQL); §7a one DeepDoc ONNX
   inference smoke through the built binary (a model with Clip opset 13).
3. §12.2 apply-parser-config support slice: enumeration -> design -> codex `TIER: complex` -> implement -> review.
   The temporary refusal (`document_apply_parser_config.go`, pin `TestApplyDatasetParserConfigRefusesForkDatasets`)
   is removed by the slice; never deploy without it.
4. §8.6 migrate dry run on a copy of the lab DB in a throwaway MySQL (pre/post per-tenant checks, marker
   `v1.0.0-rc3.dev7`, fork tables unchanged); §8.7 answer worker on the migrated copy (LabDatabaseTests, scripted
   reads of chat default, `_resolve_dialog_chat_model_types`, grounder IMAGE2TEXT fallback, `expand_vision_hits`).
5. §8.9 codex `TIER: complex` diff review of `0aef34f67` against both parents (cap 2), then ASK the operator for
   the deploy window (§9). Rebuild the lab app image (`docker/Dockerfile.go-lab-app` now copies the table to
   `deps/`); the sidecar changes reach the live mount only when the branch lands in the main checkout (no
   ingestion RUNNING at that moment).
6. Records (step 7): ledger checkpoint, L38 in `go_lab_rebase_prompt.md` (rc3 decisions; the L18/L24/L31/L32/L37
   texts that name `TestForkPatch*`, `storedParserID`, `resetDocumentForReparse`, `session.Reference`), memory
   `project_rebase_history`, register sweep.

## Commands

- Unit tier: `cd /home/jo/rf/ragflow_go-rc3 && GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc3 bash docker/go-lab-test.sh ./...`
- Binary: the `docker run … bash build.sh --go` recipe of `docker/README.go-lab-build.md` with every build-root
  path on `build-rc3`, `src=/home/jo/rf/ragflow_go-rc3`, and the table mounted at `/src/deps/cl100k_base.tiktoken`.
- Sidecar module in the lab image with the worktree's sidecar: replicate the ingestor's mounts
  (`docker inspect ragflow-go-app-ingestor-1`) with `/sidecar`, `/lab-assets/conf`, `/lab-assets/rag/prompts` from
  `/home/jo/rf/ragflow_go-rc3/vision_sidecar` (never `--volumes-from`, which mounts the main checkout's).
