# Re-vendor r34 step 3a: design (vendor update to fork `e2261192e` plus its couplings)

Status: v3, 2026-10-26. Review r1 (`review_revendor_r34_step3a_design_r1.md`, "ready after fixes", F1-F12) and r2
(`review_revendor_r34_step3a_design_r2.md`, "ship with fixes", R2-1..R2-6) applied, each checked against the code by
the main agent; review cap reached. No code written yet.
Inputs: `revendor_r34_plan.md` (v3), `revendor_r34_enumeration.md` (§3-§8, §10 decisions), `review_revendor_r34_enum_r1.md`,
`revendor_r34_core_copies.md` (second pass, rows A/B/C/M; checked by the main agent: A1, M1, M7, X1, F-SET-15, M4).

**Scope assumption (reversible, stated for the operator):** the settings golden is regenerated in 3a, so every Go
settings item that makes `internal/forksettings/golden_test.go` fail against it is ported in 3a, not covered by a
temporary `DEVIATIONS` rule. Reason: the golden is the pin for those ports, and a deviation rule would hide a live Go
write defect (F-SET-14 stores `metadata: []` / `enable_metadata: true` today). **The 3a settings list is the audited
list as a minimum, plus whatever the regenerated golden makes fail** (review r1 F2, F3: the golden cannot be the only
judge, because the generator's live `DEVIATIONS` mask F-SET-1/11/13 and its runner never calls `runForkVisionSteps`).
Audited minimum: F-SET-6, F-SET-14, F-SET-5, F-SET-1 nested defaults + F-SET-13 raptor clear (C15), F-SET-11, the
inv-176 ext set, F-SET-16 store-step order (service-level pin, G6b). Before measuring, S7 decides every current
`DEVIATIONS` entry (F-SET-1/10/11/12/13, `gen_fork_settings_golden.py:78-111`) against the target: an entry the target
supersedes is retired, a kept one is re-justified in its text. A Go cell the run fails beyond the audited list is
added to 3a and listed in the evidence.

## 1. Hard facts

- **Live mounts.** `vision_sidecar/` is bind-mounted live into the api, admin and ingestor containers; a merge to the
  main checkout changes it at once for every newly started worker. The pool keeps started workers, so they run the old
  code until a recreate. Every worker activation runs `vendor_tool verify` (`lab_imports.activate`); byte drift kills it.
- **Go binary.** `docker/compose.go-app.yml:28, :84` bind-mounts `/home/jo/rf/ragflow-go-lab/build/bin/ragflow_server`
  read-only. Built with `build.sh --go` on the `build-rc2` root (LLD 20.1.8), put in place by rename; it takes effect
  only at container recreate (ledger W2d/S3d checkpoints).
- **Tool mechanics.** `vendor_tool.py update` moves the whole tree to one commit: every allowlisted file not passed with
  `--path` must already equal the target; new allowlisted files must be passed; all `lab_change` records are dropped
  and need `--allow-lab-change` (approved 2026-10-25). Simulated on scratch: 134 paths, 1,285 files, 2 missing local
  imports (today 3).
- **No KEPT hunk.** All 44 lab records are SUPERSEDED by the target (enumeration §3), so `LAB_CHANGES` becomes empty.
- **Gate blindness (X1, observed):** in one unittest process the settings generator's `SystemExit` in
  `test_fork_settings_golden` ends the run with no summary (`revendor_r34/core/runs/suite_target.log`).
- **Lab data.** 27 fork datasets, all English, 9 vision-enabled, all with a string `vision_retrieval_id`, none with
  `tenant_vision_retrieval_id`, none storing `vision_patch_percentile` (read-only SELECTs, 2026-10-26).
- **Not reachable / not run here:** paid live LLM turns (not approved); Go tests against regenerated goldens (blocked by
  R3 until S7); host `fork_sha256` readers (skip in the image).

## 2. Impact checked (to repeat in implementation)

CodeGraph impact/callers for every Go symbol changed below, Serena `find_referencing_symbols` for method values:
`checkPayloadIndex`, the `/index` route entry (`routes`, `gateway.go:487-500`), `checkVisionPoint`
(`visiongateway.go:282`), `readEnvelope`/`with_vector` admission (`internal/forkquery/shapes.go:207-213`),
`serverErrorResponse` (callers `route.go:89`, `answers.go:128`, `handler.go:56,87`, `decode.go:25`; settings
`validate/route.go:114`), `decideVision` (`route/vision.go:45-100`), and each `internal/forksettings` function ported
(`mapAutoMetadataConfig`, parent-child flatten `dataset.go:126-149`, `ApplyConfigWrite`/`ConfigWrite`
`parser_config.go:293-386`, `ErrAudioDefaults`, the vision store-step order `fork_vision_settings.go:404-430`).
Sidecar: callers of `check_vision_models`, `LLMCacheAdapters`, `load_chunk_service.build`, `error_body`.

## 3. Changes (one commit on branch `revendor/r34`, worktree `/home/jo/rf/ragflow_go-revendor-r34`)

Order matters for the gates: V1, S7 (generator ports) before V2's regeneration; the generator port lands before any
in-process suite run.

### V. Vendor

| id | change | gate |
|---|---|---|
| V1 | `vendor_tool.EXACT` + `scripts/backfill_vision_page_sizes.py`, `scripts/migrate_pb3_text_vectors.py`, `scripts/ensure_qdrant_filter_indexes.py`, `scripts/reconcile_heading_prefix_sparse.py` (decision 3) | `test_vendor.py` allowlist cells; a cell that an unlisted `scripts/x.py` is still refused |
| V2 | `python3 -B vendor_tool.py update --to e2261192e… --allow-lab-change --path …` (the 134 paths + the 4 scripts); manifest via `render_manifest` | `vendor_tool verify`: 1,289 files expected (1,285 + 4, unless a script is already counted; the run decides), missing local imports = the number the run reports (simulation: 2, possibly fewer with the scripts) |

### S. Sidecar couplings (outside `vendor/`)

| id | file | change | source |
|---|---|---|---|
| S1 | `canonical_validate.py` `ROUTE_FUNCTIONS` (`:53-78`) | `dataset_api.create`: mirror the second `exclude_unset=True` parse and return only the sent `parser_config` keys (F-SET-15); new digest `3fb133d1…`. `document_api.update_document`: re-review the cut point (must stay before every reordered write), new digest `d9321ced…` | enum §5.1; core C9/C10. Go: none (`fork_routes.go:192` -> `DatasetParserConfig` -> `GetParserConfig`, `create.go:17-26`, puts defaults under the requested keys; checked) |
| S2 | `canonical_answer.py` `error_body` (`:661-678`) | structured 401 only (`getattr(e, "code", None) == 401`), no message test; `RouteCopyDriftTests.REVIEWED` digests `e7d5d15f…` (error_body) and `ba63150b…` (session_completion, no code change: the two hunks are relay machinery Go owns, enum §5) + line comments | inv-177, inv-199 |
| S3 | `canonical_query.py` `check_vision_models` (`:338-366`) | ids = `{str(cfg.get("vision_retrieval_id") or cfg.get("tenant_vision_retrieval_id") or "") …}`; `""` in the set or more than one id/mode/sparse id = the fork's conflict (expect no models; the vendored run raises `VisionSettingsConflict` -> code 100); else vision with the first row; comments at `:353` | M1, fork `search.py:472-474` (checked) |
| S4 | `canonical_bootstrap.py` chunk mode `build` (`:448-458`) | `rag_tokenizer.tokenizer.set_language(<task language>)` before `build_chunks` (the fork's `handle` order, `task_handler.py:218-220`) | M4 (checked: `build` sets nothing) |
| S5 | `canonical_index.py` `LLMCacheAdapters.get/set` (`:652-703`) | `get` answers a miss and `set` writes nothing for a value that is an `**ERROR**` answer (call the vendored `graphrag_utils._is_llm_error_answer`, saved before the names are replaced) | M2 (F-T-3) |
| S6 | `canonical_index.py` `set_task_language` docstring (`:720-731`) | state the target rule (contextvar; unknown language resets to English) | M3 |
| S7 | `harness/gen_fork_settings_golden.py` | port the 7 broken anchors to the target extraction (R3; e.g. `_dataset_ext_fields(req.pop("ext", {}))`, `dataset_api_service.py:449, :705`); decide each existing `DEVIATIONS` entry against the target (retire or re-justify; header); no new entry. First enumerate the target's helper set: a helper with no Go runner fails `TestGoldenCases` structurally (`golden_test.go:187-197`), so each new helper gets a runner in G6 | R3, core C, review r1 F2 |
| S7b | `harness/gen_retrieval_goldens.py` | `VisionStub.patch_layout` = the lab's jina-v4 layout (`vision_retrieval_model.jina_v4_patch_layout`); the two F-Q-10 cases `exact=True`, notes and the `determinism` text updated | M7, core §3.1 |
| S8 | `testdata/fork_settings_golden.json`, `testdata/q1_retrieval_goldens.json` | regenerate in the lab image (`--network none`); retrieval must equal `revendor_r34/core/q1_retrieval_goldens.target.json` case for case | R2, R3 |

### G. Go

| id | file | change | pin (new or flipped) | mutant |
|---|---|---|---|---|
| G1 | `internal/forkquery/shapes.go` `checkNeighbourFetch` (`:929-950`; the by-id `POST /points` check on a vision collection, reached via `serveQdrant` -> `serveNeighbours`). `readEnvelope` (`:207-213`, query/scroll) stays unchanged | admit A4: `{"ids":[…],"with_payload":true,"with_vector":["vision_late"]}` (target `qdrant_conn.py:1347-1352`) on a vision collection; `with_vector` false keeps today's neighbour fetch; any other `with_vector` stays refused. A4 gets its own admitted-shape counter (not `vision_neighbours`), so gate 8 can count A4 reads; the response check (delegated datasets and documents) applies as for the neighbour fetch | `TestVisionVectorReadStaysRefused` -> admitted cell (visual graph on and off) + refused cells (`with_vector: true`, `["vision_dense"]`, `["vision_late","vision_dense"]`, a text collection); a cell that an answer naming a point outside the delegation's documents is still dropped/refused; counter cell | admit any list |
| G2 | `internal/ingestion/forkindex/gateway.go` `/index` route (`:487-500`, refusal `:626-633`) | the wire literals of target `qdrant_conn.py:67-85, :1080-1105` (`field_schema` `keyword`/`integer`/`bool`, `wait=true`). Text: widen `checkPayloadIndex` (`:567-588`) to `kb_id`, `doc_id`, `artifact_group_kind`, `navigation_kind_kwd`, `compile_kwd`, `knowledge_graph_kwd` (keyword), `available_int` (integer), keeping the two existing fields. Vision: a `visionCheck` admitting exactly `kb_id`, `doc_id`, `artifact_group_kind`, `navigation_kind_kwd` (keyword), `available_int` (integer), `vision_context_only_b` (bool). The text widening is pinned offline only (lab text collections already exist; the indexes are made only on create paths, target `:1093/:1119/:1181`) | one cell per field and schema, a wrong-schema and an unknown-field refusal on each collection kind | drop one field |
| G3 | `internal/ingestion/forkindex/visiongateway.go:282` | vision `available_int` must equal `"0"` when `!g.docEnabled.Load()`, else `"1"` (the text rule `expectedAvailability`, `gateway.go:898-906`, without the compiled-chunk branch) | `TestVisionUpsertCarriesDisabledDocumentAvailability` (disabled: 0 admitted, 1 refused; enabled: the reverse) | constant `"1"` |
| G4 | `internal/forkquery/route/answers.go:108-112`, `internal/forksettings/validate/route.go:114` | structured 401 only (the worker frame's code, not text) | flip `route_test.go:121-129`, `golden_test.go:555` `unauthorized_text`; the two retrieval golden 401 cases | text rule back |
| G5 | `internal/forkquery/route/vision.go:45-100` `decideVision` | the id set built exactly as S3 (target `search.py:472-485`): one member per vision-enabled row, `str(vision_retrieval_id or tenant_vision_retrieval_id or "")` with Python truthiness (`null`, `""`, `[]`, `{}`, `0`,
`false` fall through, so a row with none of them adds `""`) and Python `str` of a non-string value; a `""` member, more than one id, mode or sparse id = conflict: plan text-only with no models (the worker passes, the vendored run raises `VisionSettingsConflict`, code 100). One id: a list/dict id is one id whose lookup fails with the fork's text (`VisionLookupError` "'list' object has no attribute 'rsplit'" / `'dict' …`) -> code 0 text-only; an id only from `tenant_vision_retrieval_id` keeps `RefuseVisionModel`; a non-string scalar follows the fork's lookup outcome | Go `visionLookup` frame for the unhashable case (`golden_test.go` `throughWorker` `:220`); cells: legacy-only, modern + legacy-different, modern + missing id, modern + legacy-equal, a numeric id, `[]`/`0` ids; each paired with the S3 worker cell of the same rows (Go plan and worker check agree), except legacy-only, where the cell asserts Go's refusal before any worker runs | drop the `tenant_vision_retrieval_id` fallback; build the set from `vision_retrieval_id` only |
| G6 | `internal/forksettings/**` | the audited settings list (header) plus every item the regenerated golden fails; each port cites its fork lines | the golden cells; one `ports_test.go` cell per item where the golden has no case (C15 raptor clear, nested defaults) | revert each port |
| G6b | `internal/service/dataset/fork_vision_settings.go:405-432` `runForkVisionSteps` | F-SET-16 order of target `dataset_api_service.py:370-410`: a drop returns early (its own case); otherwise quantize, then the sparse wipes (the irreversible step last). Refusal text: decided against the target's (which reports the count already cleared) instead of "nothing was saved" after a partial wipe or applied quantization (`:409-410`) | service-level cells: a failing quantize causes zero wipes; quantize is called before the first wipe; drop alone; a failing second wipe's refusal names what was already cleared | old order |
| G8 | `internal/forkquery/gateway.go:165-168` | RC-27 comment (core B20): the doc-meta read deviation is gone at the target | - | - |
| G7 | `internal/forkquery/route/golden_test.go`, `route/testdata/q1_deviations.json`, `testdata/q1_lab_answers.json` | B5: retire the VG2 lab-fix row, `q1_lab_answers.json` and `runLabFix` if no other row uses it, VG2 -> `throughWorker`; B6: the `fork` text of the 4 `meta_data_filter` rows (code 100 `ValueError`) | the golden runner | - |

### T. Tests (sidecar; each change states the fork line it follows)

- `test_vendor.py`: `:32` missing local imports to the measured count; `LAB_CHANGES` = `{}`; closure count.
- `test_prodbug_evidence_text.py:146`, `test_prodbug_qdrant_fork.py:29`: compare with the manifest `sha256` (no record).
- `test_prodbug_index_writers.py`: B8 (target `_attach_chunk_*` signature/imports), B15, B9 (target
  `TextSparseSpaceMigrator.verify`), B16 (fake `chunk_list` takes the target keywords): re-baseline against the fork
  bytes, or retire a cell the fork's own pin now covers (name the pin).
- `test_canonical_query.py`: `:935` rename to `…_answer_code_100` and assert the conflict; the unhashable cells and
  `test_request_content_never_ends_the_worker` (code 0); B3 `:786-797` (query stemmed in the dataset language; add a
  mixed-language cell); B4 `:835-848` (parents in every tenant); VG2 `:895-915`.
- `test_retrieval_goldens.py`: `:26` `NOT_EXACT` empty, `:79` V4 `(200, 0)`, `:81` the 401 rows, `:107-122` VG2 and
  unhashable.
- `test_canonical_index_language.py` `:216` (census incl. `task_handler.py`), `:296` (reset to English), `:192` (two
  setters: the adapter and chunk mode); new chunk-mode German `title_tks` cell (S4).
- `test_canonical_index_toc.py` `LabTocTests`: the 4 cells that change with F-T-3 `gen_json` retry.
- `test_canonical_index_chat.py`: new `test_an_error_answer_is_neither_served_nor_written` (S5).
- `test_canonical_validate.py`: replay cells for S1 (only sent keys; an unsent nested key keeps its default in Go).
- `test_canonical_answer.py`: structured vs textual 401 cells for S2.
- q1e3 lab mutants M0-M41: retire (R9: the oracle now equals the vendor; `restored: []`).

Mutants: one per new or flipped pin, run on a scratch copy; each must turn its pin red. The pins for the vendor-side
invariants are the fork's own vendored pins (enum §7), run in the lab image.

## 4. Gates (worktree, before merge)

1. `python3 -B vision_sidecar/vendor_tool.py verify` (counts above).
2. Host pytest on named files only (`test_canonical.py test_vendor.py` and every edited host-runnable module), never
   the directory; `vendor_tool verify` again afterwards.
3. `pyright --project vision_sidecar/pyrightconfig.lab.json`: 0 errors (with the `.runtime` link as in step 1).
4. Lab-image unittest: **one module per process**, over a glob of `vision_sidecar/test_*.py` (the README list misses 8
   modules, among them 5 this plan changes: review r1 F6), with executed/skipped counts recorded per module and a count
   check (modules run = modules globbed; each prints its own `Ran N`). The README module list is updated in the same
   commit. Baseline = the same per-module run on the main tree; the only allowed
   failures are the 19 environmental `test_q1e_window` ones (step 1) and the control's `test_n8a` mount artefact if it
   recurs.
5. The vendored fork pins of enum §7 in the lab image (`--network none`, inert config), and the 4 script pins now
   allowlisted.
6. Go: `bash build.sh --test ./internal/forkquery/... ./internal/ingestion/forkindex/... ./internal/forksettings/...
   ./internal/service/dataset/... ./internal/service/document/...`, then `bash build.sh --test` (all unit), then
   `build.sh --go` on `build-rc2` and `ragflow_server --help` per mode (api, admin, ingestor).
7. Mutants (section 3).
8. S3b step-0 harness (free stub topology, all 13 TCM turns, `/sidecar` from the worktree via an override as in step
   1, because `compose.w2a-step0.yml:65` mounts the main checkout), control = main tree same day: PASS 13/13, no new
   `skipped image load failure`. The harness reaches Qdrant through its Python stand-in (`w2a_step0.py:281-322`,
   `q1e_qdrant_proxy.classify`), not the Go gateway, so it proves the sidecar side of RC-28 only (review r2 R2-1). Patch
   grounding (and so A4) engages only on sized page points, so before merge also: a **throwaway vision dataset**
   ingested through Go (Jina encodes allowed), backfilled with `--collection ragflow_<t>_<kb>_vision --apply` (section 6),
   and a throwaway stub dialog on it (`S3B_DIALOG`, `record_answer_shapes.py:59`); the harness turns on it report
   patch-grounding turns and the largest A4 response size (the stand-in's `resp_bytes`) against the gateway's 64 MiB cap
   (`gateway.go:64`). **G1 through the Go gateway** is proven by replaying the recorded A4 bodies through the gateway
   checks (`s3b/classify.sh`, `zz_s3b_classify_test.go`): admitted, counted by the G1 counter, 0 refusals. The
   throwaway dataset is deleted through Go afterwards.
9. Review of the diff (TIER complex), capped at two rounds.

## 5. Deploy (operator-authorised lab deploy; same procedure as W2d/S3d)

New Go must be live before the new sidecar: new sidecar on old Go fails every grounded turn on `with_vector` (A4) and
every new collection's `/index`. New Go on the old sidecar is safe for queries (the widened admissions are unused; G5
answers as before for every lab dataset, which has no list or legacy ids; G4 changes only how a textual 401 maps, on
any dataset, which is the intended fork behaviour), but **not for ingestion**:
the old sidecar stamps vision `available_int` 1, so G3 refuses a vision parse of a disabled document (review r1 F8).
Between steps 2 and 3 no ingestion is started and no fork dataset/document settings are written; step 3 follows
step 2 directly.

1. Preflight: no `RUNNING` ingestion task (SELECT); `free -g`; backups `ragflow_server`, `service_conf`, DB dump
   `*.20261026_pre_r34`; a Qdrant snapshot of the lab collections (for section 6 and rollback).
2. Put the new binary in place by rename; recreate `api`, then `admin` (shared netns), then `ingestor`
   (`--no-deps --pull never --force-recreate`). Smoke 4/4 retrieval (TCM, Psychology, music, TCM reranked), log scan
   `byte drift|traceback|panic` = 0, `w1/l14_probes.sh` PASS.
3. Fast-forward main to `revendor/r34`; recreate `api`, `admin`, `ingestor` again (the pool drops the old workers).
   Workers ready (count as before), smoke 4/4, log scan 0, one lab ingest of a throwaway vision document (Jina encodes
   allowed) that creates a new collection: `/index` admitted, points written, then disable-during-parse is not forced
   (G3 is pinned offline).
4. Rollback (review r1 F5, r2 R2-2), in this order, because sized page points need the new sidecar and the new Go
   together (old sidecar on new Go grounds sized pages with a guessed grid; old Go refuses A4 and fails every grounded
   TCM turn). Ingestion and fork settings writes are held from before (a) until after (c) (between (b) and (c) the
   state is new Go on the old sidecar, as F8). (a) Undo the sizes: `--rollback <log>` of every applied backfill log;
   delete throwaway datasets through Go; for documents ingested after the deploy, remove `image_width`/`image_height`
   from their page points (listed by `doc_id`, logged) or re-ingest them after the rollback; check 0 sized page points.
   A Qdrant snapshot is restored only together with the matching DB dump (range completion and object inventories live
   in SQL, `forkrun/runner.go:281, :579`). (b) `git revert` the merge commit and recreate the three services. (c)
   Rename the previous binary back and recreate again.

## 6. Lab data steps after the deploy (dry runs in 3a; every `--apply` needs a recorded operator OK)

The scripts write to lab Qdrant directly, not through the Go gateway (the single-applier rule covers Go-owned
documents; these are maintenance writes of fork-owned payload fields, as the fork's own operator steps), and the
register's RC-28 lab step says "dry run". So 3a runs dry runs only and reports counts; each apply is asked for.

**Invocation (all scripts; review r1 F4).** The vendored scripts call `settings.init_settings()`, which needs a
service_conf the vendored `conf/` does not hold, and default their logs into the vendor tree; any file written under
`vendor/` (a log or `__pycache__`) is byte drift that `vendor_tool verify` turns into a dead worker. So each run is:
the lab image; network attached only to the lab services it needs (`qdrant-go`, `minio-go`); `/sidecar` read-only; an
explicit lab service_conf mounted outside `vendor/` and named by `RAGFLOW_CONFIG` (`common/config_utils.py:29`);
`python3 -B` with `PYTHONDONTWRITEBYTECODE=1`; every file a script writes goes to the scratchpad (never under
`vision_sidecar/`); a preflight that prints the resolved Qdrant and MinIO endpoints and aborts unless they are the lab
hosts; `vendor_tool verify` after each run. Per script (review r2 R2-3; flags from the target argparse):
- backfill: `backfill_vision_page_sizes.py [--collection C]…` (dry run); apply `--apply --log <scratch>/….jsonl`;
  undo `--rollback <log>`.
- `ensure_qdrant_filter_indexes.py [collections…]` (dry run); apply `--apply`.
- `reconcile_heading_prefix_sparse.py <collections…>` (dry run; `--verify` counts); apply would need `--apply
  --writes-paused` (not in 3a).
- `migrate_pb3_text_vectors.py [collections…] --selection <scratch>/pb3_selection.json` (dry run); apply would need
  `--apply --selection … --backup <scratch>/… --writes-paused` (not in 3a).

- **RC-28 backfill** `scripts/backfill_vision_page_sizes.py`: reads stored page images from lab MinIO and writes
  `image_width`/`image_height` into the lab vision page payloads (no encoder, no LLM; checked: it imports
  `PIL`/`qdrant_client`/`xxhash` only). Dry run -> counts per collection. On an operator OK: `--apply --log …` (it
  rolls back from the log), then the S3b harness again on the live collections.
- **inv-200** `scripts/ensure_qdrant_filter_indexes.py` on existing lab collections: dry run -> counts; apply on OK.
  After an apply, the manual-test labdata re-import answers "payload schema differs" until production has the same
  indexes (`internal/.../labdata/importer.go:996-1003`, review r1 F10): recorded.
- **inv-172** `scripts/reconcile_heading_prefix_sparse.py`: dry run only; the count goes to the operator (it
  re-encodes sparse vectors).
- **PB-3** `scripts/migrate_pb3_text_vectors.py`: the 5,424-point run of 2026-10-19 was production's (register
  :22-23); whether lab data needs it is unknown (review r1 F11): dry run on the lab, count to the operator.

## 7. Records

Manifest (by V2), `go_migration_execution.md` checkpoint, `production_bug_register.md` lab status lines (RC-28, RC-10,
RC-27, RC-1/RC-2 taken, inv-198 orphan image as a new lab defect candidate), `go_lab_rebase_prompt.md` invariants
(the A4 admitted shape, the `/index` field list, the vision availability rule, L17 unchanged), `revendor_r34_plan.md`
status, evidence file `revendor_r34_step3a.md` with raw logs; `revendor_r34_enumeration.md` §6.1 corrected (the A4
read is checked by `checkNeighbourFetch`, not `readEnvelope`; review r1 F1).

## 8. Out of 3a (3b slices, each reviewed): inv-179a/c, F-T-1, F-SET-4, F-Q-10 Go request order (the Go golden runner
does not check tenant order), inv-198 orphan cleanup, inv-199 per-dialog bound, F-T-2 snapshot (M5), A2 (`GetChunk`
404 as no chunk), the lab web dataset form's `vision_patch_percentile` field (fork `parser-config-utils.ts:134`;
the lab web has none; review r1 F12).

## 9. Remaining risk

- G6's size is known only after S7/S8 (and grows with any new target helper); if it grows well beyond the audited
  list, the operator may choose to split.
- No free harness runs A4 through the live Go gateway (pre-existing): G1 rests on offline pins plus the replay of the
  recorded A4 bodies; the sidecar side runs on a throwaway backfilled dataset (gate 8); on live collections A4 shows
  only in the Go turn log after an operator-approved backfill.
- The v3 text for R2-1..R2-6 is unreviewed (cap); the implementation diff review covers it.
- M4 and the legacy-id path are reasoned, not run (no lab data reaches them); their pins are the evidence.
- The RC-28 behaviour on live grounded turns needs a paid model turn, which is not approved; the stub harness proves
  only that grounding runs without errors.
