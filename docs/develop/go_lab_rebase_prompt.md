# Go lab rebase prompt

Use this prompt whenever `spike/go-qdrant-rc1` is rebased or merged onto a newer
upstream tag. A green build does not prove that a rebase kept these invariants:
an upstream rewrite can drop the seam or change a merge function and every
upstream test still passes. Before each rebase, read every invariant and check
its anchor. After the merge, run every pinning test listed here. When an anchor
moves, update this file in the same commit.

Each invariant gives the rule, the reason for it, its code anchors and its
pinning tests. Number invariants `L<n>`. Never renumber them. When an
invariant is retired, mark it superseded and keep the entry.

Seam policy (operator, 2026-10-03): follow upstream rc1 Go wherever it already
has a mechanism. Keep the join between upstream and `vision_sidecar/` as narrow
as possible. Diverge from upstream only by an operator decision recorded here.

## L1 — The vendored fork source stays byte-identical

`vision_sidecar/vendor/` must match `vision_sidecar/manifest.json`. The manifest records the base fork commit
(`source_head`, `22bb64331` since the r36 re-vendor; first vendored at `3ce39fb67`) and, in format 2, the fork commit of
every file (per-file updates such as RC-135 and RC-144 sit ahead of the base; L71). Never edit a vendored algorithm to make an integration
pass. Adapt it in `canonical_bootstrap.py` or `canonical.py` instead. Never
re-copy from `/home/jo/rf/ragflow_p1`. Never import or mount that tree at
runtime.

- Why: the user requires the fork's vision behaviour to be preserved. Copying
  again or patching in place breaks provenance.
- Operator exception (2026-10-07, Gate T): P1 commit `2d3c63ea4` (invariant 170), the only commit
  after `3ce39fb67`, is re-vendored: its 14 vendorable files (9 code, 5 tests) are copied from
  committed blobs (`git --no-optional-locks show 2d3c63ea4:<path>`, never the working tree) by the
  vendor tool's verified update action, and the manifest records `2d3c63ea4`. Scope: that commit
  only; any later fork commit needs a new operator decision. Record:
  `audits/go_toc_20261007/revendor_inv170_map.md`, `gate_t_plan_v3.md` A1.
- Operator exception (2026-10-08, Gate SV): P1 commit `d0cfeec38` (invariant 171, every
  refactored-executor writer attaches the text sparse vector), the direct child of `2d3c63ea4`,
  is re-vendored the same way (later P1 commits, e.g. inv-172 `26c8d8013`, are not): its 11 vendorable files (9 code, 2
  tests) from committed blobs by the verified update action; the manifest records `d0cfeec38`. Its 3
  fork docs and `scripts/verify_vision_rebase.sh` are not allowlisted. Runtime no-op until the text
  sparse config is set (SV-c): `attach_sparse_vectors` returns at `model is None`. The two
  vendored tests run in the lab runtime through `vision_sidecar/test_vendored_inv171.py`. Record:
  `audits/go_sparse_revendor_20261008/sv_b_report.md`, `gate_sv_plan_v2.md` SV-b.
- Pins: `vision_sidecar/test_vendor.py`
  (`test_real_manifest_bytes_and_origins`, `test_byte_drift_and_missing_and_unexpected`,
  `test_cached_foreign_module_fails`).
- **Operator ruling (2026-10-08), supersedes "never edit" above:** the target is production's
  features, not byte identity with the fork's code. No working production function may be retired;
  every one must work with upstream's changes, and the lab may change the fork's part to get there —
  edit vendored code, change or move its API, or port it to Go. Operator's words: "In lab there is no
  rule that we change code to fit the new requirements. I just meant that working functions should
  not get retired. All in prod is needed but needs to work with the upstream changes. So if you need
  to change the forks part, eg api and other things, you are welcome." What stays: provenance — a
  lab change to a vendored file is recorded (manifest entry with the new digest and the reason, and
  `test_vendor.py` taught to accept exactly that), so a rebase or a later re-vendor can tell fork code
  from lab changes; the unmodified fork remains the oracle wherever an exact comparison is possible;
  never import or mount `/home/jo/rf/ragflow_p1` at runtime. Re-copying a later production commit
  still needs an operator decision per commit (the inv-170 precedent).
- **Recorded lab changes (2026-10-14, Gate Q1-e3 production bugs; `audits/go_query_seam_20261008/
  q1e3_prodbug_fix_plan.md` §4.1, production bug register PB-1..PB-3).**
  - The first vendored files changed under the ruling above:
    - `rag/llm/rerank_model.py` and `api/db/services/llm_service.py` (PB-1);
    - `rag/nlp/search.py` (PB-1, PB-2);
    - `rag/nlp/synonym.py` (PB-2);
    - `rag/utils/qdrant_conn.py` (PB-3).
  - Each manifest entry carries the lab bytes and digest plus `lab_change` (`fork_sha256`, `reason`, `register`,
    `plan`), written by `vendor_tool.record_lab_changes`.
  - Manifest format 2 (since 2026-11-14, `audits/vision_critical_path_20261018/vendor_per_file_commit_design.md`):
    every entry carries the fork `commit` it is the blob of; `source_head` is the base (the last whole-tree update),
    and every entry's commit is the base or a descendant. `vendor_tool update --path p` moves only the named files;
    `--all` is the only way the base moves. A lab change whose fork blob at the commit still equals `fork_sha256`
    keeps its lab bytes; one the fork moved is refused unless `--retire-lab-change <path>` records the operator
    decision (the blanket `--allow-lab-change` is gone). Two more decisions, one per path (U0 design
    `audits/u0_revendor_20261206/DESIGN.md` §2.1):
    - `--re-port <path>=<file>` lands the reviewed merge bytes as a lab change over the fork blob at the commit, under
      the record `--re-port-records` supplies. Closure runs over the landed bytes.
    - `--retire-unmoved-lab-change <path>` replaces a lab change the fork did not move by the fork blob.
    The static-import closure refuses whatever an update adds to the residue pinned as `CLOSURE_RESIDUE`. Each refusal
    ends with `[key: KEY=COUNT]`. `--accept-closure KEY=COUNT` waives a reviewed false positive at exactly that
    count, and the key joins `CLOSURE_RESIDUE`; a `module` key is never accepted. `provenance --source` checks every entry against its own commit; an
    update is complete only with its recorded `harness/forktest.sh` run of the output's `tests_required`.
  - `test_vendor.py` pins the exact set and the fork digests.
  - The Q1-e production harness runs an oracle tree with exactly these files restored to their fork blobs
    (`harness/q1e_prodbug.materialise_oracle`). So the comparison oracle stays the unmodified fork.
  - None since the r34 re-vendor (2026-10-26, `vendor_tool update` to fork `e2261192e` with `--allow-lab-change`,
    operator decisions of `audits/vision_critical_path_20261018/revendor_r34_enumeration.md` §10): the fork's bytes
    supersede all 44 records, `LAB_CHANGES` is empty and the oracle equals the vendor. Still none after r35
    (2026-10-27, `vendor_tool update` to fork `9b5b74784`, inv-207 + inv-208, no `--allow-lab-change` needed).
- **Fork deviations re-vendored as lab changes (2026-10-19; fork round-2 port `109e9bfbf`/`054755be8`,
  `ragflow_p1/docs/develop/prodbug_round2_DESIGN.md`; fork authoritative).** The fork took the lab's round-2 hunks
  with five deliberate deviations. Hunk by hunk, by hand (not `vendor_tool update`: the manifest still records
  `d0cfeec38` and the files carry lab changes), recorded with `vendor_tool.record_lab_changes`:
  - Taken. `common/string_utils.py` `is_chunk_row` is false for a row with `compile_kwd` (register PB-4; the file
    equals fork `109e9bfbf`). Rule: a compiled row (wiki page, skill, navigation, compiled tree) is never a chunk
    row, so `update_wiki_page` edits keep its vectors. `harness/q1e_prodbug.PB3_PREDICATE_DIGEST` re-recorded with it.
    Pins: `test_prodbug_evidence_text.test_pb4_a_compiled_row_is_never_a_chunk_row`,
    `test_prodbug_qdrant_write` `test_pb4_compiled_rows_are_not_chunk_rows` and
    `test_pb4_wiki_page_edit_clear_refill_keeps_its_dense_vector`; mutant M111.
  - Taken. `rag/svr/task_executor_refactor/artifact_enrichment.py`: `ENRICHMENT_SELECT_FIELDS` carries
    `question_kwd`, and the heading-prefix rollback probe carries the stored row's `question_kwd` and
    `artifact_label` (`recompute_embed(base, evidence=point)`) (register PB-3). The vendored
    `test_artifact_enrichment.py` stand-in `_recompute(embed_text, evidence=None)` is taken with it (fork bytes). Not
    taken: the fork's inv-172 `EmbeddingUtils.attach_sparse_vectors([point])` after the re-embed and its import (the
    lab does not vendor inv-172). Pins: `test_prodbug_index_writers.B13HeadingPrefixTests` (rollback by questions and
    by label, by both giving exactly `label\nquestions`, select fields, apply and question-only target
    preservation); mutants M112-M115.
  - Taken. `rag/nlp/search.py` `_rerank_candidates_post_fusion`: an exception in the refusal check withholds the
    image (`refusal = "refusal check failed: …"`) (register PB-1, fork `462a10720`). The RC-3 logging hunks of the same
    block are taken too (operator, fork wins): an `id2image` failure and an `id2image` that answers `None` are logged
    at WARNING; the block now equals the fork's. Pins
    `test_prodbug_rerank_refusal.test_t9_a_failing_refusal_check_withholds_the_image` (mutant M116) and
    `test_t10_an_image_that_cannot_be_loaded_is_logged_at_warning` (M117, M118). Not taken from `462a10720`: RC-1
    (citation order, a behaviour change needing its own decision) and RC-2.
  - The PB-3 harness projection `harness/q1e_prodbug.SELECTION_FIELDS` carries `compile_kwd`, so the S2 scan, N3 and
    `--pb3-derive-selection` classify by the PB-4 rule (pin
    `test_q1e3_prodbug.Pb3DataGateTests.test_pb4_the_s2_scan_reads_compile_kwd_so_a_compiled_row_is_not_selected`).
    Rule: `SELECTION_FIELDS` names every payload field `is_chunk_row` and `row_has_evidence_text` read.
  - Not applicable. `rag/utils/sparse_vector.py` `sparse_source_text`: the fork decides emptiness by
    `row_has_evidence_text(payload)` because it prefixes `heading_prefix_kwd` (inv-172). The lab's function never
    reads the heading, so its emptiness test is already the row's own fields; nothing to take.
  - Not applicable, the lab keeps it. Legacy `rag/svr/task_executor.py` `embed_dataflow_chunks` attaches the model
    sparse vector inline in the lab. The fork dropped it because its `run_dataflow` attaches the canonical text
    sparse vector after processing (inv-172), which the lab lacks: removing the inline attach would leave legacy
    dataflow rows without a sparse vector.
  - RC-22 (2026-10-19, fork invariant 185 d): vendored `embedding_utils.dataflow_stored_view` carries `compile_kwd`,
    byte-identical to the fork. Processing keeps it, and a compiled row is never a chunk row (PB-4), so without it
    a compiled row with empty content got no vector and the store refused it. Pin
    `test_prodbug_index_writers.B15DataflowTests.test_rc22_the_stored_view_carries_compile_kwd`, which failed before
    the fix. Keep `compile_kwd` in the view.
  - RC-23 (2026-10-19, fork invariant 187): vendored `tenant_model_service.get_tenant_default_model_by_type` matches
    `LLMType.VISION.value | LLMType.IMAGE2TEXT.value` and `LLMType.SPEECH2TEXT.value | LLMType.ASR.value` (image2text
    and asr were "Unknown model type"). It is byte-identical to
    the fork, and so is the vendored `test_tenant_model_service.py` with the `test_rc23_*` pins; both are lab
    changes. Keep the arm.
  - On a re-vendor of a fork commit at or after `109e9bfbf`: the four changed files' fork side equals or supersedes
    the lab side; take the fork bytes (an operator decision with `--retire-lab-change`) and drop the "not taken" notes.
- **RC-49 (2026-11-02, P2: every EPUB image becomes its own image chunk; operator decision; design
  `audits/vision_critical_path_20261018/artifact_enrichment/p2_rc49_design.md` with its r2 amendments).** Lab changes
  recorded with `vendor_tool.record_lab_changes` (register `RC-49`), the first since the r34 re-vendor:
  - `deepdoc/parser/epub_parser.py`: `parse_with_images` returns `(entries, report)`, one reading-order stream of
    `("text", section)` and `("image", image, caption)`. Each `<img>`/SVG `<image>` becomes a marker paragraph (private-use
    delimiters, a nonce per parse; inside a table: just before the table), the item goes through `parser_txt` and the
    sections are split at the markers. Every loaded image is kept; drops are counted by reason (`empty src`,
    `not found`, `unreadable`, `empty image`, `outside body`). An item without image tags is parsed as `__call__` does.
    `_IMG_REF_RE`, `_stack_images` and the 128/8/32 MiB bounds are gone.
  - `rag/app/naive.py`: the EPUB branch builds its chunks in `_epub_chunks`: text runs between images through
    `naive_merge`, each image one `tokenize_table` image chunk (caption read before any marker goes in, else the
    nearest prose entry before it, else after it, table HTML skipped; only the first of a captionless run; with
    `image_context_size` the prose around it, not repeating the fallback section), one 0-based
    reading-order ordinal per emitted chunk; one callback message and WARNING about images not stored or without text.
    P2b (2026-11-04, `artifact_enrichment/p2b_crowding_design.md` r4): a captionless image keeps empty text, no
    fallback section, when the derived parser-config key `epub_vision_indexes` is true (its region vision unit is
    built); key absent or false: the fallback above.
  - `rag/svr/task_executor.py` (P2b): `vision_sidecar_required(task)` is the one vision gate, called by `do_handle_task`,
    `task_handler.py` and `canonical_index.vision_decision`; `merge_vision_indexes_parser_config` puts it on the chunk-time
    parser config as `epub_vision_indexes`, onto the copy `merge_ocr_parser_config_from_kb` returned, at both merge sites
    (`build_chunks` and `chunk_builder.run_chunking`, also lab changes); the task's own `parser_config` is never written.
    `_load_region_vision_units` counts the region images skipped because `id2image` returned None; `build_vision_points`
    reports a skip through `progress_callback` right after the region load. Since the r36 re-vendor (fork `22bb64331`,
    inv-208 B2 split `build_vision_points` into `_build_vision_units` + `_encode_vision_units`) the region load sits in
    `_build_vision_units(task, binary, chunks, report=None, progress_callback=None)`, and `build_vision_points` passes
    both: a plain `git merge-file` exits 0 but leaves `report`/`progress_callback` undefined there (`NameError` on every
    vision ingest, pinned by the vendored P2b cells). The loader logs one WARNING with at most
    20 img_ids; `run_vision_sidecar` returns `{candidates, skipped, skipped_without_text}` from every return and its
    failure texts lead with the count when images were skipped. Index mode puts the report in the result as
    `vision_region_skips` (CANONICAL.md); Go validates it and appends it to the index step text.
  - `rag/utils/base64_image.py` `image2id`: `LA`/`PA` composited onto white, `I;16*` scaled and `I`/`F` stretched to
    8-bit `L`, one `convert("RGB")` retry after a failed JPEG save; every mode that encoded before stores the same bytes.
  - The vendored `test/unit_test/deepdoc/test_epub_images.py`, `test/unit_test/rag/utils/test_base64_image.py` and
    `test/unit_test/rag/svr/test_task_executor.py` carry the pins (lab changes too).
  - Pins: those files (cells C1-C12, C16, C17, R2-3/4/5/7/9; P2b P1-P6b, P8a-f, P10a, P10b, P10f; mutation log
    `artifact_enrichment/p2_mutation_log.md`), `test_canonical.EpubParseTests.test_epub_every_image_is_its_own_image_chunk`
    (C14), `test_canonical_index_vision.LabRuntimeTests.test_epub_region_units_from_the_real_parse_one_per_image_chunk`
    (C15), `test_canonical_index_vision.P2bLabTests` (P7a-d, P10c, P10e with `testdata/go_vision_index_result.json`),
    `RegionSkipResultTests`, Go `TestValidateIndexResultVisionRegionSkips`,
    `TestValidateIndexResultAcceptsTheSidecarsVisionResult`, `TestPlanAndRangeTasksCarryTheSameConfigs`,
    `TestRunnerReportsSkippedRegionImages`, `test_vendor.LAB_CHANGES`.
  - On a rebase or re-vendor: keep one image chunk per EPUB image and one ordinal per chunk (retrieval collapses text
    candidates by `doc::page`); take the fork's bytes only once the fork carries the same fix (the prod-fix session
    ports it).
- **RC-128 (2026-11-09: each PDF page reads its own text layer unless that layer is hidden over or under a scan;
  operator decision; design `audits/vision_critical_path_20261018/rc128/design.md` v3 with sol rounds 1-2 and the code
  review).** Lab changes recorded with `vendor_tool.record_lab_changes` (register `RC-128`):
  - `deepdoc/parser/text_provenance.py`: `page_text_source` decides per page. Rotated raster, no chars, or a hidden
    layer (string bytes shown in render mode 3/7, under fill alpha 0, or before opaque images summing to ≥ 0.8 of the
    CropBox) → `ocr`; a hidden layer the OCR alphabet cannot spell stays `text`; an unreadable stream → `ocr`.
    `classify_pdf` is unchanged.
  - `deepdoc/parser/pdf_parser.py`: no `is_english` branch for chars. `_page_sources` (inside the pdfplumber block)
    shifts chars into the CropBox frame and drops those outside it. `__ocr` assigns each char to the smallest
    detection holding its centre, keeps chars outside every detection as their own line boxes, builds box text in
    reading order with geometric word spaces (`_chars_text`, `_char_lines`), recognises boxes without chars and
    garbled boxes; `self.boxes[i]` per page. `lefted_chars` and `_insert_word_spaces` are gone.
  - Pins: `vision_sidecar/test_pdf_text_layer.py` (30, lab runtime; mutation log in `rc128/mutation.md`),
    `test_vendor.LAB_CHANGES`.
  - On a rebase or re-vendor: keep the per-page source and the no-drop char assignment; never reintroduce the
    `is_english` char switch or the height-ratio/`lefted_chars` merge. Take the fork's bytes only once the fork
    carries the same fix.

## L2 — Fork canonical rows are never normalized by Go

Under the `fork-python-v1` profile, Python computes the canonical chunks. Go
validates them and passes them on with ids, content bytes, geometry, source
blocks, image references and number spellings unchanged. Go never converts the
numbers through float64, never regenerates ids and never rewrites timestamps.

- Why: the approved seam keeps canonical computation in Python and gives Go sole
  responsibility for durable writes (see `rfc_go_vision_seam.md` and
  `vision_sidecar/CANONICAL.md`).
- Anchors: `internal/visioncanonical/validate.go`, `json.go`.
- Pins: `TestResultPreservesCanonicalData`, `TestResultContentValidation`,
  `TestOpenPayloadPropertyNames`, `TestBoundaryOwnershipFields`
  (`internal/visioncanonical/validate_test.go`); Python
  `test_complete_chunks_are_preserved_with_fork_timestamps`.

## L3 — The sidecar fails closed on data side effects; processes are recorded

During canonical computation the sidecar's Python process is denied SQL, network, object-store
reads, writes outside `/tmp`, reads outside the admitted roots, and every unadmitted service
method. It raises
`SideEffectDenied`, a `BaseException`, so the fork's `except Exception` handlers cannot swallow
the denial and silently lose a write.

Process creation is allowed and recorded, not denied (operator decision, 2026-10-03). Child
processes are not covered by the audit hook. The container bounds them: network none, read-only
mounts, no capabilities, a PID limit, and a writable tmpfs `/tmp`. In the Go-caller runner the
trial directory is writable too; the helper reads its inputs before the processor starts and
creates its result exclusively afterwards. `executed` lists the programs the Python process starts
directly, as named in their arguments. multiprocessing's spawn (the fork's isolated PDF renderer)
creates its child through `_posixsubprocess.fork_exec`, which raises no audit event, so `isolate()`
wraps `multiprocessing.util.spawnv_passfds` to record it (Gate V, 2026-10-07). A rebase
must not reintroduce a blanket subprocess ban, which breaks Docling's Tesseract OCR, and must not
drop the inventory.

- Anchors: `vision_sidecar/canonical.py` and `canonical_bootstrap.py` (`audit`,
  `record_process`, `executed`); `internal/visioncanonical/validate.go` (`validExecuted`).
- Pins: `test_audit_denials_are_not_swallowed_by_exception_handlers`,
  `test_process_creation_is_recorded_not_denied`,
  `test_process_inventory_program_names_and_bounds`, `test_result_records_executed_programs`,
  `test_pdf_renderer_child_runs_under_isolate` (spawn recorded) and `TestExecutedInventoryKept`.
- Network events (index mode admits only the trusted gateway and model endpoints): the hook decides
  `socket.getaddrinfo`, `connect`, `connect_ex`, `bind` (always denied), `sendto`, `sendmsg`
  (address must be a connect-admitted IP:port, as for connect), `gethostbyname` (also emitted by
  `gethostbyname_ex`; admitted only for a host of an admitted endpoint), `gethostbyaddr` and
  `getnameinfo` (always denied; no path the sidecar runs uses them, probed over the full suite).
  A resolver may pass a bytes host (anyio): `_host` decodes strict ASCII, anything else matches
  nothing. Pins: `test_endpoint_allowlist_admits_only_resolved_trusted_endpoints`,
  `test_endpoint_allowlist_admits_a_name_httpx_resolves_as_bytes` (incl. the trailing-dot name on the
  admitted port stays denied) and `test_audit_hook_decides_datagram_and_name_lookup_events`.

## L4 — Fork rows reach Qdrant only through the sidecar's index mode (rewritten 2026-10-05)

Superseded design: on 2026-10-03, fork rows joined upstream at `chunkIndexWriter.Write`
(`ApplyForkCanonical`). Engine route C (operator, 2026-10-04) makes content writes the sidecar's
job, through the validating gateway (L13–L15). Go therefore stores the objects and never writes
fork rows itself. `ApplyForkCanonical`, its executor hook `objectPut` and its tests are deleted;
there is no second write path. Rows are still never passed through `ProcessChunksForPipeline`
(L2). Availability follows the fork: the index mode reads the document status Go supplies, and
the gateway stamps rows of a disabled document.

- Anchors: `internal/ingestion/forkrun` (runner, process sidecar).
- On an upstream merge: never route fork rows into `chunkIndexWriter`, `processOutput` or a
  DocEngine insert.

## L5 — The PDF outline goes through upstream's metadata path (2026-10-03)

The sidecar returns the fork's outline write as one of the run's metadata writes (L21). A fork run
replays them itself, not through upstream's merge (M9; P-PARSERS T2 D4): `runForkDocument` calls
`replayForkMetadata` (`internal/ingestion/service/fork_document.go:293`; `doc_state.go:344-359`), which
takes the document's metadata lock (L6), reads the stored record once, applies `forkrun.ReplayMetadata`
(`internal/ingestion/forkrun/metadata.go:147-169`, the fork's rule per writer, L21) and writes once through
`SetDocumentMetadata` (L7 split, L6 lease), then `DocEngine.UpdateMetadata`. Stored system fields survive
the replay. The run's pipeline result carries no metadata (`forkPipelineResult`, `fork_document.go:309-320`),
so upstream's `docStateUpdater.apply` skips `mergeDocMetadata` for it (`doc_state.go:93`). A replay failure
is a warning; the run still succeeds (`fork_document.go:293-295`).

- Pin: `internal/ingestion/service/fork_document_test.go` `TestForkRunOutlineReachesDocumentMetadata`:
  a fork run's three-entry outline reaches the document through the run's own replay, under the
  metadata lock, next to the stored `_version`/`author`, and the pipeline result carries no metadata.
  (U0, 2026-12-08: the former pin `fork_canonical_chain_test.go` and `ApplyForkCanonical` are gone, L4.
  Body rewritten in U14, 2026-12-09.)

## L6 — Document metadata writes follow the fork's lock and lease policy (operator D2, 2026-10-03)

Upstream takes no lock around metadata read-merge-write. The fork's `document_metadata_lock` and
`update_document_metadata` behaviour is ported (`internal/service/document/metadata_lock.go`):
- the key is `doc_metadata_<doc_id>`, with a 60s lease and up to 30s of waiting;
- the lock fails open: a contended or unavailable lock is logged and the write proceeds;
- the held lock travels in the context, as the fork's `ContextVar` does;
- `SetDocumentMetadata` locks itself when the caller holds no lock, and refuses to replace an
  existing record without a renewed lease it still owns (`ErrMetadataLeaseLost`);
- the first insert of absent metadata needs no lease (the fork's ES branch, followed for the lab's
  engine);
- deleting keys and the replace path need the lease as well;
- delete-all (document deletion, explicit clear) holds the lock, so an in-flight merge cannot
  resurrect the record, but needs no lease and is never refused;
- `mergeDocMetadata`, `applyBuiltInMetadata`, `BatchUpdateDocumentMetadatas` and the replace path
  hold one lock across their read and write.
- `BatchUpdateDocumentMetadatas` follows upstream v1.1.0 (WP17 U3, C13, Q7): inside the lock it reads
  the record by search (`GetDocumentMetadataByID`, `SearchMetadata`, `document_metadata.go:176-200`), applies the
  updates and deletes, and `patchDocumentMetadata` writes the whole record back (`:758-765`), after the lease check
  for an existing record (`:741-747`). An unchanged record is not written (`:896-898`); a record left with no keys
  is a key delete with no write (`:748-752`). If the lock is unavailable the body runs unserialised
  (`metadata_lock.go:84-98`), and the lease check then refuses an existing record (`replacementLeaseValid`, `:103-110`). A read failure, a lost lease or a failed write counts the document as
  `failed` (`document_metadata.go:878-884`, `:899-905`), and any failed document answers `CodeServerError` after the others are written
  (`:928-929`). A record that the search answers stale is written back from the stale read, so keys the search
  did not return are lost; no test pins the opposite. The lab test that pinned it
  (`TestBatchUpdateDocumentMetadatasDoesNotReplaceWhenCurrentSearchIsStale`, with its fake
  `staleSearchMetadataDocEngine`, in `internal/service/document/document_test.go`) was removed by upstream
  `3d9a070f8` and the merge takes the removal; the file stays (U14 record, 2026-12-09). Register RC-564 (C) records
  the loss.

The Kvrocks `DistributedLock` gains `AcquireWithin` (bounded, cancellable, Kvrocks errors kept
separate from contention), `Renew` (a token-checked Lua `pexpire`) and `Owned`. `Acquire` is
upstream's (rc2 returns `(bool, error)`, a SETNX failure no longer reads as contention). A rebase that removes a lock site, or turns the lease refusal
into a silent write, brings back lost updates.

- Anchors: `internal/service/document/metadata_lock.go`, `document_metadata.go`
  (`SetDocumentMetadata`, `DeleteDocumentMetadata`, `replaceDocumentMetadata`,
  `BatchUpdateDocumentMetadatas`), `internal/ingestion/service/doc_state.go` and
  `internal/engine/kvrocks/redis.go`.
- Pins: `internal/service/document/metadata_lock_test.go`; `internal/engine/kvrocks/lock_test.go`
  (miniredis); `lock_integration_test.go` (real lab Kvrocks, tag `integration`).
  Mutation-checked:
  - per-call lock identities (no serialisation) fail the concurrent-merge test;
  - an always-valid lease fails three refusal tests;
  - an always-required lease fails the fail-open insert test;
  - reading outside the lock in the ingestion merge or the batch update fails
    `TestDocStateUpdater_MetadataMergesHoldTheDocumentLock` or
    `TestBatchUpdateReadsAndWritesInsideTheLock`.

  `TestDocumentMetadataLockKeyMatchesFork` pins the key string.

## L7 — Upstream metadata merge and split follow the fork exactly (operator D1, 2026-10-03)

`utility.UpdateMetadataTo` ports the fork's `common.metadata_utils.update_metadata_to` branch by
branch:
- all-string lists are deduplicated and merged, and an empty one is skipped;
- structured lists and dicts are set only when their key is absent;
- str, bool, int, float and None scalars are kept, append into all-string list targets, leave
  structured targets alone, and otherwise replace;
- empty strings are values.

Upstream's string-only normalization dropped stored `_isCurrent`, `_version`, dicts and outlines on
every merge. `common.SplitCombinedMetadataValues` ports `_split_combined_values`, deduplicating by
Python `str()` identity (`common.PythonStr`). It runs once per store write: in `SetDocumentMetadata`
(`internal/service/document/document_metadata.go:68`), as the fork does in `update_document_metadata`,
and in the tag's `writeDocumentMetadataStore` (`:640`), the write of `patchDocumentMetadata` and
`writeDocumentMetadataSnapshot`. `doc_state.go` holds no split. A fork run's replay also splits after
each writer with its own port (`forkrun.splitCombinedValues`, `internal/ingestion/forkrun/metadata.go:441`),
as the fork's per-writer calls do, before the setter's split; `TestReplayThenTheSettersSplit` (M14) pins
the composition against the fork's records (U14, 2026-12-09).

When upstream changes either function, re-port it against the fork source. Never revert to
upstream's normalization.

Known limits come from Go's JSON decoding. JSON `1` and `1.0` both decode to float64, and dict key
order is lost. So `1.0` and `"1"` collapse, and dicts that differ only in key order dedupe, where
the fork keeps both. The fork's `json_repair` handling of string input is not ported, because no
Go caller passes a string.

- Anchors: `internal/utility/metadata.go`, `internal/common/metadata_utils.go`,
  `internal/common/python_str.go`, `internal/service/document/document_metadata.go`
  (`SetDocumentMetadata`) and `internal/ingestion/service/doc_state.go`.
- Pins: `internal/utility/metadata_test.go` (the fork's `test_update_metadata_to.py` transcribed,
  plus every branch) and `TestSplitCombinedMetadataValues`/`TestPythonStr`. They were
  mutation-checked: dropping structured lists, the bool/None scalars, or Python-str dedupe each
  fails a pin.

## L8 — Delimiter parent/child rows fail closed (operator D3, 2026-10-03)

Rows that carry `mom` or `mom_with_weight` come from a non-empty effective
`children_delimiter`. They are rejected at both boundaries with `delimiter_child`. The fork builds
their hidden parent rows after parsing, using `mother_chunk_id`, which is a different ID from
upstream `MaterializeParentChunks`. That construction is not ported. The operator does not use
delimiter parent/child, and fork grouping clears the delimiter for PDFs. This must not be
confused with the fork's enrichment GROUP parent/child, which has its own gate.

- Anchors: `vision_sidecar/canonical.py` (`serialize_result`) and
  `internal/visioncanonical/validate.go` (`delimiterChild`).
- Pins: `TestResultRejections` (`delimiter child`, `delimiter child unweighted`) and
  `test_result_carries_metadata_writes_and_rejects_delimiter_children`.

## L9 — The sidecar runs the fork worker's default chunking path (2026-10-03)

The fork worker's default `TE_RUN_MODE` "0" runs the refactored `ChunkService.build_chunks`, which
applies the dataset Element-grouping config (`chunk_builder.py:99`). The original
`task_executor.build_chunks` does not apply it. The sidecar must construct `TaskContext` and
`ChunkService` as `TaskManager.run_refactored_task` does, and stop at the chunk set. It binds its
metadata adapter on `chunk_builder.DocMetadataService`. If the fork changes its default run mode
or its entry point, follow it.

- Anchor: `vision_sidecar/canonical_bootstrap.py` (`load_chunk_service`).
- Pin (isolated container, manual):
  `python docs/develop/audits/go_applier_20261003/entrypoint_pin.py`. With grouping active it must
  succeed with no parent/child rows; without grouping it must fail with `delimiter_child`. The pin
  was mutation-checked against the original entry point.

## L10 — Docling is admitted with production-identical weights (2026-10-03)

`layout_recognize` "Docling" runs the fork's unchanged Docling parser, including OCR-language
detection and Tesseract OCR. The PDF outline reaches Go as the `document_metadata` delta.

Docling's layout and TableFormer weights are read offline from the lab Hugging Face cache
(`.runtime/vision/hf-cache`, mounted read-only at `/lab-hf`). They are pinned to the revisions in
production's cache:
- `docling-layout-heron` `main` → `8f39ad3c…`;
- `docling-models` `v2.3.0` → `fc0f2d45…`.

All 14 files are hash-identical to production's (see `go_applier_20261003/docling-weights.txt`).
If the fork's Docling version or its cached revisions change, re-provision and re-hash. Never
switch to a different revision silently.

`DOCLING_OUTPUT_DIR` replaces the fork default, which is the current directory and is read-only
here. A canonical call uses its own directory, `/tmp/docling/<range task id>`: Go passes it in
`FORK_CANONICAL_WORKDIR` (`forkrun.canonicalWorkdir`), `isolate("canonical")` accepts exactly that
shape (`canonical_bootstrap.canonical_workdir`), creates it and puts the inert config inside it,
and `Runner.canonicalRange` removes it once the child is reaped, on every outcome. Every other mode
uses `/tmp/docling`. Pins: `CanonicalWorkdirTests` (`test_canonical.py`; the `isolate()` case
needs the lab runtime), `TestCanonicalWorkdirIsRemovedAfterTheChildOnEveryOutcome`,
`TestProcessSidecarCanonicalPassesTheWorkdirOnACopyOfTheCommand`.

- Anchors: `vision_sidecar/canonical.py` (`LOCAL_LAYOUT_PARSERS`) and
  `canonical_bootstrap.py` (`isolate` environment, `/lab-hf`).
- Pins: the Docling case of `entrypoint_pin.py` (exact three-entry outline delta, Tesseract
  recorded) and `test_local_layout_parsers_admitted`.

## L11 — Every lab invariant serves full fork parity (operator goal, 2026-10-03)

Keep upstream Go code wherever it works, and implement every fork feature at 100%. Upstream text
RAG must keep working with the fork's enhancements ported into it. Examples:
- Docling multi-language;
- chat response streams pinned to their chat, so focus changes cannot lose them;
- gold-set evaluation;
- dataset-gap finding;
- symbol maps;
- all other fork features.

At this stage a feature lives on the fork (sidecar) side of the seam when necessary. It lives on
the upstream Go side when that is cheaper, but then it needs an invariant in this file. The
feature inventory comes from the fork's own invariant ledger (`vision_rag_rebase_prompt.md`) and
from its code, not from memory.

## L12 — Structural metadata is never a rendered document attribute (fork invariant 161, 2026-10-03)

`common.StructuralMetadataKeys` (`outline`) and `common.DocumentAttributes` port the fork's
`STRUCTURAL_METADATA_KEYS` and `document_attributes`. Upstream Go rendered every metadata key.
With outlines now stored, that would put thousands of outline entries into evidence and citation
cards; the fork saw 37k-token blocks from it.

`AttachDocMetaToChunks` strips structural keys before any field filter, as the fork's
`reference_metadata_utils` does, and attaches nothing when only structural keys remain.
`formatChunkEntry` renders attributes only, as the fork's `kb_prompt` does. Stored metadata is
untouched; readers that need the outline (section routing) read it directly.

- Anchors: `internal/common/metadata_utils.go`, `internal/service/metadata.go`
  (`AttachDocMetaToChunks`) and `internal/service/kb_prompt.go` (`formatChunkEntry`).
- Pins: `internal/service/structural_metadata_test.go`. Mutation-checked: removing the filter
  fails both tests.

## L13 — The index-mode seam runs the fork's own index path (2026-10-03)

The sidecar index mode (`vision_sidecar/canonical_index.py`) runs the fork's unchanged
`EmbeddingService.embed_chunks`, `QdrantConnection.create_idx` and `ChunkService.insert_chunks`.
Only side effects are adapted: the migration-state seams, document status, the task checkpoint,
image deletes, the model's `DB.connection_context` wrapper, and Langfuse. Never port
`_make_point`, `build_text_lexical_vector` or the `TextLexicalMigrator` to Go. If the fork changes
these files, re-vendor them; the trial below re-proves the seam.

- Anchors: `vision_sidecar/canonical_index.py` and `canonical_bootstrap.py`
  (`load_index_modules`, `allow_endpoint`, `BUDGETS`).
- Pins:
  - `vision_sidecar/test_canonical_index.py`: request validation, the endpoint allowlist through
    a real child process, embedding events and the result shape, the `CreditLedger` (the fork's
    `credit_task_chunks` difference, `toc` phase only) and the `GET /task/chunk_ids` client;
  - `vision_sidecar/test_canonical_index_vision.py` `test_checkpoint_append_and_credit_on_the_real_fork`
    (lab runtime): the fork's `insert_chunks` writes a de-duplicated checkpoint, `insert_toc_chunk`
    appends to the gateway's recorded ids and credits once, a redelivered TOC adds nothing;
  - `internal/ingestion/forkindex` `TestGatewayCheckpointRead*`: the scoped read, PUT stays a replace;
  - `internal/ingestion/service` `TestGoTaskTableHasNoChunkCredit` and the redelivery test: Go keeps
    no `chunk_credit` and applies absolute counts;
  - the isolated trial `docs/develop/audits/go_applier_20261003/index_trial.py` with
    `verify_index_readback.py`.

SV-a amendment (Gate SV, 2026-10-11; rewritten in U14, 2026-12-09): the tokenizer language. The fork's
stemming language is per context (F-Q-15): `rag_tokenizer.set_language` sets a `ContextVar`, a language without
a Snowball stemmer, or none (`TaskContext` default "Chinese"), resets to the English default
(`vendor/rag/nlp/rag_tokenizer.py:31, 65-75`), and the threads `thread_pool_exec` and `asyncio.to_thread` start
run with a copy of the context. The fork's `TaskHandler.handle` sets the task's language once, at its start
(vendored `task_executor_refactor/task_handler.py:256`). The sidecar never runs `handle` (it builds a `TaskHandler`
only to call single steps, `canonical_index.py:926`), so it sets the same value where `handle` would, at two places: index mode's adapter
`canonical_index.set_task_language(ctx, modules["rag_tokenizer"])` (`canonical_index.py:867-877`; the tokenizer
module comes from `load_index_modules`), called once in `index()` before `embed_chunks` (`:917`), and chunk
mode's build (`canonical_bootstrap.py:686`). Artifact enrichment and the visual graph call the same adapter
(`canonical_enrich.py:1007`, `canonical_vg.py:464`). The text sparse attach, the insert's `text_lexical`, the TOC thread and the
vision step's unit `content_ltks` then tokenise in the task's language. The adapter stays: without it a fresh
index process tokenises in the `ContextVar` default, English. Query mode needs no adapter: the vendored query
path sets the language itself (`Dealer._set_query_language`, `vendor/rag/nlp/search.py:935-950`): the query is
stemmed in the selected datasets' language, and datasets of different languages keep the English default
(`test_the_query_tokenises_in_the_datasets_language`). Keep these two the sidecar's only setters. If the fork
moves the task language out of `TaskHandler.handle`, re-vendor and re-check both.
- Pins: `vision_sidecar/test_canonical_index_language.py` (`SetterTests`: the sidecar's setters are exactly
  index mode's adapter and chunk mode's build, the vendored setters are exactly the list `VENDOR_SETTERS` (`:41-43`,
  `task_handler.py` and `search.py` among them), the task language is set
  once before embedding and not for an empty range, and the refactored executor calls `rag.nlp.tokenize` only
  in artifact enrichment; lab-runtime `LanguageAdapterTests`:
  German rows tokenised by the fork's own `rag.nlp.tokenize`, then a fresh process runs `index()`; the
  language is German when `embed_chunks` starts and at insert, and the `sparse` and `text_lexical` vectors
  of the fork's own `_make_point` equal the German encodings and differ from the English ones); and
  `vision_sidecar/test_canonical_query.py` `test_the_query_tokenises_in_the_datasets_language`
  with its negative control `QueryLanguageMutationTests`.

SV-c amendment (Gate SV, 2026-10-11): the text sparse config. Index mode writes the fork's text sparse vector
(invariant 171's attach in `embed_chunks` and on the TOC row) because it runs with production's engine settings
for the whole call: `canonical_index.set_engine_settings` sets `settings.DOC_ENGINE_QDRANT = True` and
`settings.QDRANT` to a copy of the request's triple once in `index()`, before embedding. One source: Go's
`fork_sidecar.qdrant_text_sparse` (`config.ForkQdrantTextSparse`; only production's values load, absent keys take them,
`sparse_model: token`, `sparse_vocab_size: 4294967296`, `text_index_tokenizer: multilingual`, the running
fork's `service_conf.yaml:51-53`) is sent as `settings.qdrant` in every index request
(`forkrun.Runner.QdrantTextSparse`, set in `fork_document.go`) and in the query workers' start frame
(`internal/server/api/fork_retrieval.go`); `worker.ProductionQdrant` is gone. One Python constant and validator
(`canonical_bootstrap.QDRANT_TEXT_SPARSE`, `read_settings`) check both frames and refuse any other value
(`qdrant_settings`). The other readers of these settings on the index path change nothing:
`_text_index_tokenizer` was already `multilingual` by default, `QdrantConnection.__init__` never runs (the
connection is built with `__new__`), and the vision step's `resolve_vision_runtime` saw the flag before. Never
port the encoder (`TokenSparseEmbeddingModel`) to Go: it needs the fork's whole tokenizer and this adapter's
language. If the fork changes the triple's defaults or adds a reader, change the constant, the Go default
and the goldens together.
- Pins: `test_canonical_index.py` `TextSparseSettingsTests` (the constant is production's; the Go goldens
  `go_toc_index_request.json`/`go_vision_index_request.json` carry it; both modes refuse every other value;
  both call the one validator); `test_canonical_index_vision.py` `test_engine_settings_hold_for_the_whole_call`
  (set before `embed_chunks`, unchanged through the vision step) and the lab-runtime
  `test_adapters_on_the_real_fork` (`get_sparse_embedding_model()` is `TokenSparseEmbeddingModel` in the
  2**32 space, the text index stays `multilingual`); `test_canonical_index_toc.py` `assert_sparse_reencoded`
  (every stored row's `q_sparse_vec` is the encoder's for its own source text); `test_canonical_index_language.py`
  (the attach observed on the real config path); Go `TestForkQdrantTextSparseConfig`,
  `TestTOCIndexRequestIsWhatTheSidecarReads`, `TestVisionIndexRequestIsWhatTheSidecarReads`.

## L14 — Model egress is a single-destination raw TCP forwarder (operator decision, 2026-10-03)

`docker/compose.go-egress.yml` runs one static forwarder (`tools/golabegress`). It joins the
lab-only internal network `ragflow-go-lab_model-egress` and production's `rf_ragflow-network`,
and forwards one port to `jina-hf-runtime:8080`. No production container is modified. The
forwarder is a raw TCP pipe: the restriction is at the network level (one destination host and
port), not at the protocol level, so every HTTP path of that runtime is reachable through it.

The index sidecar joins only `ragflow-go-lab_index` and `model-egress`. Container-level probes
must show only `model-egress:18080` as reachable. Production IPs, host gateways and published
ports must all be blocked; see `egress-negative-probes.log`, 64 blocked. Repeat the probes after
any topology change, and stop the forwarder between runs.

L28 amendment (Gate T): the TOC chat model adds one destination class, never started by default:
the lab's local chat stub (`fork_sidecar.chat_stub_url`, `chat_model: stub`, the default) and, only
by an explicit operator setting, the https chat endpoint through a raw TCP forwarder that is defined
under a compose profile and not started. The sidecar's endpoint allowlist gains the chat host:port
only for a request that carries a `chat_model_config`; repeat the probes with the stub destination
in place and with the forwarder stopped before an acceptance run.

L28 amendment (Gate T3a, operator 2026-12-04, Q-D (i)): figure description (`fork_sidecar.image_model`) adds one
destination class, never started by default: the tenant image model's https endpoint (`openrouter.ai:443`)
through `chat-cloud-egress` (compose profile `cloud-chat`, `CHAT_CLOUD_HOST=openrouter.ai`). It is started only
for one operator-approved paid run (the Q-B smoke, or Phase 8 under Q-E), reached only by the ingestor through
`docker/compose.go-app.image-cloud.yml`, never by the api or admin, and stopped and removed, with its networks,
after that run. Between runs `image_model` is `stub`. Repeat the L14 probes with the forwarder up (reachable only
`model-egress:18080`, the chat stub and `openrouter.ai:443`) and after it is removed (`openrouter.ai` unreachable).
(Text approved by the operator as written. "Never by the api or admin" refers to `chat-cloud-egress`; the api's
standing answer route to `openrouter.ai` through `answer-chat-egress` is L14/U3's and unchanged. First applied:
the T3a smoke, `audits/p_parsers_20261202/t3_smoke/README.md`.)

L30 amendment (Gate Q1, operator 2026-10-09): query-time encodes (one query vector per request, one
visual query encode for a vision request) reach production's shared `jina-hf-runtime` through the
same forwarder, outside the vision lease. The forwarder therefore runs while the fork's
`POST /api/v1/retrieval` is served (`fork_sidecar.query.workers > 0`), not only during ingestion
runs. The query workers are children of the API process, so the `api` service joins
`ragflow-go-lab_model-egress` (`docker/compose.go-app.yml`); the `admin` service shares the API's
network namespace (`network_mode: service:api`) and gains the same reach (separating them needs a
change to admin's networking, not made). The workers' own allow list is the start frame's: the
gateway's loopback port plus `fork_sidecar.query.endpoints`. Repeat the probes from the API
container: `model-egress:18080` reachable, production hosts and the internet blocked. With the
forwarder stopped, a retrieval answers a named failure (the worker's model error as the fork's code
100 answer), never a silent empty result.

Q1-e amendment (Gate Q1 slice Q1-e, plan `q1e_plan_v2.md` + `_v2_1` + `_v2_2`, operator Q3 2026-10-08): during an
oracle window only, the lab's embedding, vision-retrieval and reranker provider instances point at the
record/replay server `q1e-model` (`vision_sidecar/harness/q1e_model_server.py`), so the oracle's model calls go
through it. The api's other model reach, `model-egress:18080`, is unchanged. All of it is the compose profile `q1e`
in `docker/compose.go-egress.yml`, started only for Q1-e runs and stopped afterwards:
- network `ragflow-go-lab_q1e` (internal): `q1e-model` and, only under `docker/compose.go-app.q1e.yml`, the api
  (admin shares its namespace). The ingestor and its index sidecar never join it. The api (`:9380`) and admin
  (`:9381`) listen on `0.0.0.0`, so under the override they listen on this network too and `q1e-model` can reach
  them unless that is blocked. This reach is declared, not blocked: `q1e-model` runs only the harness program,
  which opens no connection except to its two upstreams;
- network `ragflow-go-lab_q1e-egress` (internal): `q1e-model` and two single-destination `golabegress` forwarders,
  nothing else. `q1e-embed-egress` forwards to `jina-hf-runtime:8080` and `q1e-rerank-egress` to
  `jina-reranker-m0:8000` (production's reranker, approved for query time under Q3). Each also joins
  `rf_ragflow-network`, with `jina-egress`'s hardening. `q1e-model` does not join `model-egress`;
- `q1e-model` listens on `:18101` (jina-hf-runtime routes) and `:18102` (reranker routes). Its control port is
  bound to loopback inside the container. It runs as 1000:1000 on the image's `/usr/bin/python3` with
  `jina-egress`'s other hardening (read-only, no capabilities, no-new-privileges). Nothing is published: the production harness uses the host process
  `q1e-model-host` (same program, same stores under `.runtime/q1e/stores`, bound to `127.0.0.1`), whose only
  upstream is the reranker's published port `127.0.0.1:8002` (measured 2026-10-11);
- the oracle-window lab conf adds `q1e-model:18101` and `q1e-model:18102` to `fork_sidecar.query.endpoints`. The
  provider instances' `base_url` points at `q1e-model` and their `api_key` stays empty. Everything is backed up
  first and restored afterwards, and the smoke is re-run.
Probes (`docs/develop/audits/go_query_seam_20261008/q1e1/l14_probes.sh`), repeated with the profile up and after
it is stopped and its networks removed:
- from the api: `q1e-model` reachable during the window; `model-egress:18080` as before; the forwarders,
  production hosts and the internet blocked;
- from the ingestor (the index sidecar is its child): `q1e-model` and both forwarders blocked, by name and by IP;
  `model-egress:18080` as before;
- from `q1e-model`: only the two forwarders reachable, plus the api's `:9380` and admin's `:9381` while the api is on
  `ragflow-go-lab_q1e` (declared above);
- in the Q1-e2 oracle window the probes run from `vision_sidecar/harness/q1e_l14_window_probes.sh` (Q1-e2 amendment
  below): from inside the real api on `q1e`, and from `q1e-model` against the api's q1e IP at `:9380`/`:9381`.
  Q1-e1's api-side probe used a stand-in on the same networks, which is interim evidence only.

Host processes reach every Docker bridge IP, internal networks included (measured for `q1e-model`, `qdrant-go`
and the chat stub). The production harness's socket allowlist is what keeps it on `127.0.0.1`.

Q1-e2 amendment (Gate Q1 slice Q1-e2a, plan `q1e2_plan_v2.md` + `_v2_1` + `_v2_2`): the oracle window is run by
`vision_sidecar/harness/q1e_lab_window.sh enter|leave|status` (journaled in
`/home/jo/rf/ragflow-go-lab/q1e-window/state.json`; the final leave list L1–L10 of `q1e2_plan_v2_2.md`):
- profile `q1e` gains `q1e-lab-proxy` (`vision_sidecar/harness/q1e_qdrant_proxy.py`, oracle window only). It joins
  only the external `ragflow-go-lab_qdrant-go-private` (alias `q1e-lab-proxy`), listens on `:6333` and forwards the
  admitted reads to `qdrant-go:6333`; its control is on `127.0.0.1:18299` inside the container. Hardening as
  `q1e-model`. The window conf sets `qdrant.host: q1e-lab-proxy` (port unchanged) next to the two query endpoints, so
  the api's Qdrant traffic passes the proxy; the ingestor is stopped for the whole window;
- the window's provider-instance changes (Q1-e3 amendment, `q1e3_plan_v2.md` blocker 2, `_v2_1` N11, `_v2_2` R9):
  the dataset tenant's `default` HuggingFace instance points at `q1e-model:18101`; a `VLLM` provider (reused if
  present), an instance `default` (`base_url http://q1e-model:18102`, empty `api_key`) and a `tenant_model`
  `jinaai/jina-reranker-m0` (rerank) are added, so both sides take the dialogs' verbatim ref
  `jinaai/jina-reranker-m0@default@VLLM`. The two rows' `extra` mirror every key the lab's `buildConfig` reads
  (`max_tokens`, `runtime_model_name`, `profile`) from production's `tenant_model` `2c38846c…` and instance
  `29103927…`. Every before-row and insert id is journaled first and restored at leave. `enter` resolves the ref in
  production by read-only SELECTs (provider, instance with the single-active `default` fallback, model with the rerank
  bit; each exactly one row) and refuses unless it lands on those two rows, refuses when the lab tenant's `VLLM`
  provider already has an instance `default`, and refuses unless the lab's served reranker equals the fork config of
  those rows (`llm_factory`, `llm_name`, `runtime_model_name`, `max_tokens`, `profile`). `needs_key` is not compared
  (operator ruling 2026-10-12, a recorded deviation): production's instance stores a key, the lab instance has none;
  store keys never include headers, and both values are recorded in `pre_p1_check.json`. Window evidence is written
  to `docs/develop/audits/go_query_seam_20261008/q1e3/window/<run>/`;
- probes (`vision_sidecar/harness/q1e_l14_window_probes.sh up|down <state.json>`, every lab address read with
  `docker inspect` at run time):
  - up, from the real api: `q1e-model:18101/18102`, `q1e-lab-proxy:6333` and `model-egress:18080` reachable; the
    servers' control ports, both forwarders, production hosts, published ports at every Docker gateway and the
    internet blocked;
  - up, from `q1e-model`: only the two forwarders plus the api's `:9380`/admin's `:9381` on `ragflow-go-lab_q1e`;
    `model-egress`, `qdrant-go`, `q1e-lab-proxy`, the lab stores, the chat stub, production and the internet blocked;
  - up, from `q1e-lab-proxy`: its `qdrant-go-private` peers reachable as declared (`qdrant-go`, `mysql-go`,
    `kvrocks-go`, `minio-go`, `nats-go`, `ragflow-api:9380/9381`); `q1e-model` and the forwarders (names and
    addresses), the jina-egress forwarder, production and the internet blocked;
  - up, from a **stand-in container** on exactly the ingestor's networks (`qdrant-go-private`, `model-egress`,
    `chat-stub`), because the ingestor is stopped: `model-egress:18080`, `chat-stub:18090` and `q1e-lab-proxy:6333`
    reachable (declared: the proxy sits on the ingestor's `lab` network); `q1e-model` and both forwarders blocked;
  - down (after leave L1–L7): no q1e network left; the real api and the real ingestor (the stand-in when the
    ingestor did not run) block the former `q1e-lab-proxy`, `q1e-model` and forwarder addresses recorded in
    `state.json`, and the q1e names; `model-egress:18080` reachable;
- leave removes both q1e networks (`docker network rm ragflow-go-lab_q1e ragflow-go-lab_q1e-egress`) only after the
  api is recreated without `docker/compose.go-app.q1e.yml` (L3) and the four q1e services are removed (L4);
  `ragflow-go-lab_qdrant-go-private` is external to the egress project and stays. `jina-egress` keeps running.

Q1-e2b amendment (production side of the oracle, plan `q1e2_plan_v2.md` "Production harness (Q1-e2b)"; driver
`vision_sidecar/harness/q1e_driver.py p2|p3|p4|probe-rerank`): nothing on the lab networks changes. Per phase the
driver starts and stops two host processes bound to `127.0.0.1` only:
- `ro` (`q1e_qdrant_proxy.py`, data `127.0.0.1:16333`, control `127.0.0.1:16399`), upstream production Qdrant
  `127.0.0.1:6333`; the admit rule forwards reads only and answers the index/create calls canned;
- `q1e-model-host` (`q1e_model_server.py`, data `127.0.0.1:18111`/`18112`, control `127.0.0.1:18198`): no embedding
  upstream (replay only); its only upstream is the reranker's published `127.0.0.1:8002` (P2 record-on-miss and the
  rerank determinism probe).
The production harness (`q1e_prod_retrieval.py`) runs in the lab image with `--network host`, read-only, no
capabilities, `no-new-privileges`, the sidecar and lab runtime mounted read-only. Its socket guard admits only
`127.0.0.1:{16333, 3306, 9000, 18111, 18112}`; the named denials (6379, 6333, 8081, 8002) and every other address are
refused in-process before the socket call (`canonical_bootstrap`'s query-mode audit hook is the backstop). These guards
bind the harness's Python process only, hence a process guard, which is enforced at the Python level only and is
best-effort against the unmodified vendored code, not against code written to evade it:
- an audit hook refuses every process-creation event (subprocess, os.system, posix_spawn, fork, forkpty, exec, spawn)
  except a `subprocess.Popen` of exactly `uname -p` (no env) or `/sbin/ldconfig -p` (ctypes' fixed env
  `LC_ALL=C LANG=C`), cwd unset, executable unset or argv[0]: the standard library's own probes on the vendored import
  path (`platform`, `ctypes.util.find_library`; measured offline);
- that admission sets a one-shot per-thread token, which `subprocess.Popen._execute_child` clears on every exit (a
  Popen failing after its audit event leaves none); `_posixsubprocess.fork_exec` and every module binding of it (3.13's
  `subprocess._fork_exec`) are replaced by a wrapper that refuses a call without the token, with keyword arguments or
  another argument count than the runtime's layout (3.13: 23), with a `preexec_fn` or any other callable argument, or
  with another argv, cwd or env; it refuses an executable list whose existing candidates do not resolve to the program
  resolved at install (`/usr/bin/uname`, `/sbin/ldconfig`, recorded as `process_guard` in the ready frame), and execs
  that program alone; each child it creates counts as `process.admitted`;
- re-creating `_posixsubprocess` or `_imp` (a fresh instance would carry the original `fork_exec`/`create_builtin`) is
  refused at the `import` audit event and in `_imp.create_builtin`/`create_dynamic`, through which
  `importlib.import_module`, `module_from_spec` and `__import__` create a builtin module;
- multiprocessing's `spawnv_passfds` is a refusal; `process.refused` is a refusal counter, and the negative probes try
  each route (including a direct and an aliased fork_exec, an env, another executable, a planted PATH symlink, a
  `preexec_fn`, a direct fork_exec after a Popen that failed past its audit event, and four module re-creations).
Not enforced: process creation by native code (ctypes, C extensions calling fork/exec/system directly), the children
of the two admitted probes (`/sbin/ldconfig` is a shell script in the image), and references to an original reached
before install or through the guard object itself (gc, the wrapper's attributes); Python audit hooks are not a
sandbox. Any further Python-level route a review finds is recorded as a limit of this guard (operator, 2026-10-12).
The ldconfig admission depends on the lab runtime lacking `os.POSIX_SPAWN_CLOSEFROM` (3.13.11: absent); with it,
subprocess would take `os.posix_spawn`, which is refused, and the start-up would fail closed (pinned by a test run in
the lab runtime). MySQL is a READ ONLY session behind a SELECT-only statement guard,
MinIO admits get/obj_exist (HTTP GET/HEAD) only, Redis is inert, usage writes are recorded no-ops; credentials (the
MySQL password and the MinIO user and password) travel on the harness's stdin only, never in its conf. P3's lab side uses a helper in the
api's network namespace (`--network container:ragflow-go-app-api-1`), so no container joins `qdrant-go-private`.

Q2/Q3 amendment (live models, operator D2 2026-10-18, `audits/vision_critical_path_20261018/decisions.md`): two
standing single-destination forwarders in `docker/compose.go-egress.yml` serve the api, and admin through the shared
network namespace. They have no profile, run while the lab is up and are not stopped between sessions:
- `answer-chat-egress`: `:443` → `openrouter.ai:443`, a raw TCP pipe that keeps TLS end to end; internal network
  `ragflow-go-lab_answer-chat` (172.31.250.8/29, forwarder at 172.31.250.10) plus its only route out, the bridge
  `ragflow-go-lab_answer-chat-uplink`;
- `answer-rerank-egress`: `:8000` → `jina-reranker-m0:8000` on `rf_ragflow-network`; internal network
  `ragflow-go-lab_answer-rerank` (172.31.250.16/29, forwarder at 172.31.250.18).
The api joins both internal networks and maps the production names with `extra_hosts`
(`openrouter.ai:172.31.250.10`, `jina-reranker-m0:172.31.250.18`), so the lab model instances keep production's
base_urls. A forwarder never carries its target's name as a network alias: Docker answers a container's own alias
with its own address and the forwarder would dial itself. The ingestor joins neither network. The keys are
production's stored strings, held in two places: private files mounted in the api only
(`/run/secrets/chat-model-api-key`, `/run/secrets/rerank-model-api-key`; the query workers read the rerank key; the
chat key is mounted for the W2 answer workers and has no reader in the api yet), and the lab
rows `tenant_model_instance.api_key` of the copied instances (Go's resolver reads the column to decide `needs_key`,
and upstream Go model paths use it). With the key in the lab DB and `extra_hosts` on the api, upstream Go paths can
call the paid chat model directly (a KB-less chat on the qwen model through `AsyncChatSolo`, the OpenAI route,
related questions), not only the sidecar. `fork_sidecar.query.endpoints` holds `jina-reranker-m0:8000` (reranked fork
retrieval). Probes from the api: reachable `model-egress:18080`, `jina-reranker-m0:8000`, `openrouter.ai:443`; the
forwarders' other ports, production hosts, host gateways, published ports and other internet hosts blocked; repeat
them after any topology change; the probe set covers every non-loopback host listener port at every gateway, and sshd
(port 22) stays reachable at the gateways the api is on-link with (operator 2026-10-08: "ssh you do not need to
block"). With `answer-rerank-egress` stopped, a reranked retrieval does not fail by name: the fork falls back to the
unreranked order with code 0 and its WARNING goes to `/dev/null` (register RC-21). A spend cap on the OpenRouter key is recommended, not enforced. Graph building
(GraphRAG, visual graph) with this paid model needs the operator's explicit permission (operator D6, 2026-10-19).

W2d amendment (answer workers, L37): the answer workers' allow list is the gateway's loopback port plus
`fork_sidecar.answer.endpoints`; the lab database endpoint (`mysql-go:3306`, lab-internal) is admitted separately by
the worker's `allow_database`. OpenRouter is reached under its real host name through the W1 forwarder
(`openrouter.ai:443`). The api (and admin, which shares its network namespace) joins the lab-internal `chat-stub`
network (`ragflow-go-lab_chat-stub`), so answer workers can serve dialogs bound to the lab chat stub
(`chat-stub:18090`); this is a lab-internal destination, not a new egress class. The api mounts
`/run/secrets/answer-db-password` for the workers' SELECT-only database user. Repeat the probes from the api after
recreating it with this topology.

P-XLANG U3 amendment (operator 2026-12-02, `audits/p_xlang_20261201/ENUMERATION.md` "U3 amendment"): four more
standing single-destination forwarders in `docker/compose.go-egress.yml`, each on its own internal /29 plus its own
uplink bridge, serve the api (and admin through the shared namespace):
- `answer-xai-egress` 172.31.250.26 `:443` → `api.x.ai:443`;
- `answer-hf-egress` 172.31.250.34 `:443` → `router.huggingface.co:443`;
- `answer-dashscope-egress` 172.31.250.42 `:443` → `dashscope-intl.aliyuncs.com:443`;
- `answer-litellm-egress` 172.31.250.50 `:4000` → the LAN LiteLLM gateway `192.168.178.70:4000` (plain http, as in
  production), reached through the host's NAT.
The api maps each name to its forwarder with `extra_hosts`, and `fork_sidecar.answer.endpoints` admits the same four
`host:port` pairs. Each mapping and its allow-list entry change in the same api recreate, and a rollback removes both:
an answer worker resolves every allow-list host at start, so an unmapped entry stops every answer worker. The https
instances keep production's base_urls. Exception: the three LiteLLM instances (`LLM`, `LLM-graph`, `LLM-graphrag`)
take `http://litellm-gateway:4000/v1`, because production's base_url is the IP literal `192.168.178.70`, which
`extra_hosts` cannot remap. Their lab rows and those of the x.ai, HF and DashScope instances are copies of production's
rows with production's keys (operator 2026-12-02, Q1 and the LiteLLM key). With these keys and mappings, upstream Go
paths can call these paid hosts directly, not only the answer workers, and LiteLLM forwards to further paid upstreams.
The ingestor joins none of these networks. Probes: `audits/vision_critical_path_20261018/w1/l14_probes.sh` (`--before`
before a topology change, the default mode after it) expects the four pairs from the api, blocks a named port set on
the forwarder IPs, their uplink-side addresses, the hosts' real addresses, the LiteLLM host directly and the LAN router
from the api and the ingestor, and gates on a verified TLS handshake per https host and LiteLLM's
`/health/liveliness`. Production's `vllm:8000` is not reachable from the lab (P-DEPLOY gap).

## L15 — Go executes every fork index mutation through a validating gateway (2026-10-03)

`internal/ingestion/forkindex` is the only path from the index sidecar to Qdrant and SQL, so Go
remains the sole mutation applier for these documents. It replaces L4's `chunkIndexWriter` writer
for Qdrant-indexed fork documents; L4 still governs the canonical rows and metadata.

Admission rules:
- The exact Qdrant REST surface of `create_idx` and `insert`, plus the fork's rollback.
- Only the Go-derived ordinary collection.
- Every mutation body is parsed strictly before admission: case-sensitive keys, exact duplicate
  keys rejected everywhere, numbers kept as written. Case variants are rejected in every admitted
  envelope, through the exact key allowlists; open payload dictionaries keep their keys
  unchanged. The same bytes are then forwarded, so what Go validated is exactly what Qdrant reads.
- Collection create, PATCH, payload-index and named-vector bodies only with the exact keys and
  values the fork's `create_idx`/`ensure_schema` send:
  - create: one dense cosine vector of positive integer size, both sparse vectors with IDF
    on-disk params, and `on_disk_payload: true`;
  - PATCH: those sparse params only;
  - payload index: the `content_with_weight` text index (a fork tokenizer, lowercase, on-disk),
    the keyword generation marker, or a filter index of inv-200 (`TEXT_FILTER_INDEX_FIELDS`: `kb_id`, `doc_id`,
    `artifact_group_kind`, `navigation_kind_kwd`, `compile_kwd`, `knowledge_graph_kwd` keyword, `available_int`
    integer); on the vision collection only the vision filter indexes (`VISION_FILTER_INDEX_FIELDS`: `kb_id`,
    `doc_id`, `artifact_group_kind`, `navigation_kind_kwd` keyword, `available_int` integer,
    `vision_context_only_b` bool);
  - named vector: `text_lexical` with an IDF sparse config.
- Upserts in `{"points":[...]}` form only; point ids within the attempt's canonical ids, mapped
  through `qdrant.StorageID`; payload `id`/`kb_id`/`doc_id` equal to the attempt's.
- `available_int` as the fork produces it. On a disabled document, ordinary rows must carry 0;
  compiled rows, and every row of an enabled document, keep the row's own value, default 1. Vision points carry 0
  on a document disabled when they are written, else 1 (F-V-1, `checkVisionPoint`).
- Deletes only of points this attempt wrote.
- Migration state only under the exact name `migration_state_name(collection)`, with the fork's
  source and data type and the collection named in the value.
- The checkpoint only for the attempt's task, and object deletes only for the attempt's objects.
- No mutation after cancellation.

Requests are forwarded byte for byte. The ids an admitted upsert may write are journalled before
it is forwarded, so a transport failure after Qdrant has committed is still compensated. The
journal only grows: a rollback delete never removes an id, because an upsert of the same id still
in flight may commit after the delete (deleting an absent point is a no-op). Every forwarded
mutation, compensation included, is reported to `OnForward`.

`Compensate` deletes the journalled points and restores the task checkpoint, including SQL NULL.
Migration state stays as the fork left it. Coordinator (`tools/golabforkindex`):
- It holds the per-collection Kvrocks lock (`forkindex_<collection>`, renewed) exclusive for the
  whole attempt (L26). Renewal failures are tolerated until the lease could have expired. A real
  loss stops the attempt and compensates.
- On stop, the gateway refuses new mutations and waits for admitted ones (`Gateway.Stop`) before
  compensating. If they do not finish, the coordinator exits 4 and does not claim compensation.
- It admits fresh documents only: no points, and an empty task checkpoint. The document's
  chunk/token/duration counters are checked by Gate D, which owns the document table.
- Reruns wait for Gate D fencing.

- Anchors: `internal/ingestion/forkindex/{gateway,state,sql}.go` and `tools/golabforkindex`.
- Pins: `internal/ingestion/forkindex/*_test.go`. Mutation-checked: dropping the payload scope
  check, the rollback-delete journal check or the state-name check is each caught, and so is
  removing ids from the journal on a delete (`TestRollbackDeleteKeepsInFlightUpsertInJournal`).
- RC-40 (r36, fork inv-209): `textFilterIndexes` equals the fork's `TEXT_FILTER_INDEX_FIELDS` (10 fields, adds
  `source_doc_ids`, `source_id`, `doc_ids_kwd` as keyword). The fork creates them only with a new collection; existing
  lab collections get them from `scripts/ensure_qdrant_filter_indexes.py` (vendored, run per O6 where
  `payload_schema` lacks them). On a re-vendor, re-compare the set with the fork's list. Pin: the count and schema
  cells in `forkindex/gateway_test.go`.


## L16 — A new run takes its document's counts out of the knowledge base (Gate D1, 2026-10-04)

Upstream `PrepareValidatedRun` zeroed a document's `chunk_num`/`token_num` at the start of every
run without touching the knowledge-base aggregate. A run that applied its counts
(`ApplyDocCounts`) and then died before its ack was redelivered: the reset zeroed the document,
the replay applied the full counts again as a delta from 0, and the knowledge base counted the
document twice. `resetDocumentForRun` now locks the document row, zeroes its counters and
subtracts the previous counts from the knowledge base (clamped at zero, as `ApplyDocCounts`
clamps) in one transaction. It takes locks in the same order as `ApplyDocCounts`. The rerun path
(`clearDocumentAndKBCountersForRerun`) already zeroes the counts first, so nothing is subtracted
twice. This applies to every document, not only fork-profile ones.

- Anchor: `internal/service/ingestion_task_service.go` (`resetDocumentForRun`,
  `PrepareValidatedRun`).
- Pin: `TestPrepareValidatedRunTakesDocumentCountsOutOfKnowledgebase`. Mutation-checked: dropping
  the knowledge-base decrement fails it.
- A fork-profile run applies absolute counts, so a TOC chunk the fork inserted (+1 chunk, 0 tokens,
  L28) is part of the document's counts and of the same reset and delta; Go has no `chunk_credit`
  column. Pin: `TestForkRedeliveryAfterCountsDoesNotDoubleCount` (with a TOC chunk per range).
- On an upstream merge: if upstream changes `PrepareValidatedRun` or the document counter
  ownership, keep the reset and the aggregate decrement in one transaction.

## L17 — Qdrant is a registered DocEngine with an explicit per-method contract (Gate D0, 2026-10-04)

Operator decision: engine route C, split by operation. `doc_engine: qdrant` registers
`internal/engine/qdrant.DocEngine` (`NewDocEngine(client, fence)`). Upstream hunks:
- the `qdrant` case in `internal/engine/backends_default.go` (`newDocEngine`, `//go:build !desktop`, `:73-86`);
- the `qdrant` config section with the fork's keys and defaults (`host` qdrant, `http_port` 6333,
  `https`, `timeout` 10, `url` override; gRPC keys are not read);
- `DOC_ENGINE=qdrant` accepted in `server/config/environments.go`;
- the `GetAllConfigs` case in `server/config.go`.

Every DocEngine method is classified in `internal/engine/qdrant/COVERAGE.md`:
- **Native, in the fork's shapes:** deletes by document, id or dataset, scoped by `kb_id` and
  verified after the delete; the availability toggle; pagerank set and remove; `GetChunk`; the
  bounded filter-only `Search` the lifecycle needs (`{doc_id}`, optionally with a `kb_id` that repeats the one
  dataset: L108 RC-619); and the metadata store
  `ragflow_doc_meta_<tenant>` (one-dimensional `[0.0]` vector, payload `{id, kb_id, meta_fields}`).
- **Refused with `ErrUnsupported`:** content-bearing inserts and updates (sidecar plus gateway
  only); retrieval search (query seam, later gate); rename (Go tokens differ from the fork's);
  memory, skills, tenant `CreateChunkStore` and `RunSQL`.
- Any condition shape not listed is refused.
- `FilterDocIdsByMetaPushdown` returns nil, meaning "not pushed down".
- Existence checks return errors (the fork's `index_exist` swallows them).

Ordinary text writes honour the fork's lexical-migration fence. `forkindex.TextWriteFence` reads
the `system_settings` row `qdrant.text_lexical_migration.<collection>`. A row that is not
`complete`, a corrupt row and duplicate rows all fence the write. A read error is returned as
itself. A nil fence refuses text writes.

Recorded divergences:
- `DropChunkStore(kb)` deletes the dataset's points, where the fork's `delete_idx` does nothing.
- The chunk API's `{id: [...], doc_id}` delete is native, scoped to that document, as the fork's
  `delete` accepts it. Updates still refuse that shape.
- Dropping a whole tenant text collection (`DropChunkStore(index, "")`) is refused, because the
  fork maintains that collection's migration state. Admin user delete on qdrant therefore drops per
  dataset, as it does on Infinity. A user who owns memories is refused before any external data is
  removed, because memory is not supported on qdrant. Pins: `TestDeleteUserOnQdrantDropsPerDataset`
  and `TestDeleteUserOnQdrantRefusesMemoriesBeforeTouchingStorage`, both mutation-checked.
- `UpdateMetadata` deletes then inserts, exactly as the fork does.
- The fork's lexical-readiness check is not replicated; only the write fence is.

Premise amended by unit 7 (design `audits/unit7_create_form_20261117/design.md` v2.1, §3.1-§3.4); it takes effect
with units C1-C3. Until they land, the text above describes HEAD. After them, `newDocEngine`'s `qdrant` case (`internal/engine/backends_default.go:73`, reached from `InitDocEngine`, `global.go:46`) builds a
fork-owned router in front of two surfaces. The bounded `DocEngine` described here keeps serving fork-profile
datasets, with every refusal above unchanged. A new `qdrant.ChunkStore` serves datasets without a profile row. It
uses one collection per dataset, `chunks_ragflow_<tenant>_<dataset>`, and has its own validated point path. The
three-vector rule and the write fence stay with the fork's collections. "Refused" in this section then means
"refused for a fork dataset".

Error text: the Qdrant client returns no server text, host or address; the detail is logged at the client (D6, U10).
- A non-2xx answer whose body was read within the size limit is `*StatusError`: method, operation path, status
  code, and the code's standard status text (`HTTP 408 Request Timeout`), never the reply body. The body is read
  and size-checked before the status is looked at, so a non-2xx whose read fails is a `*RequestError`
  (`response read`) and an oversized one is the plain oversize error.
- Every other failure after the request is sent is `*RequestError` with a fixed class, unwrapping to its cause:
  `transport`, `timeout`, `response read`, `invalid response`, `status not ok`, `operation not completed` (the last
  two have no cause). The classes `transport` and `response read` gain the token `: connection refused` or
  `: connection reset` when the cause's errno is ECONNREFUSED or ECONNRESET; the token is never taken from the
  cause's text. The syncer's transient classification (`internal/syncer/transient_error.go`, upstream) matches
  these tokens and the status text. Known difference from the tag: a non-2xx whose status text carries no
  classifier word, but whose body says "timeout", "temporary" or "too many requests", is no longer transient (3
  attempts instead of 4); a 307 without `Location` now reads "Temporary Redirect" and is transient (U10 diff r2).
- The oversize-reply and byte-limit returns stay plain lab-constant errors and log nothing. The two returns before
  the request is built (body encoding, request construction) stay unchanged.
- Pins: `internal/engine/qdrant/send_errors_test.go`, `internal/syncer/qdrant_transient_test.go`.

- Anchors: `internal/engine/qdrant/docengine.go`, `internal/engine/backends_default.go`,
  `internal/ingestion/forkindex/fence.go`, `internal/server/config/doc_engine_config.go`.
- Pins:
  - `internal/engine/qdrant/docengine_test.go` (wire, 20 mutations caught);
  - `TestTextWriteFenceFollowsTheFork` (phase and duplicate mutations caught);
  - `TestQdrantConfigUsesTheForksKeys`;
  - the live `TestDocEngineQdrantLive` (integration tag).

## L18 — Fork profile and fork configuration live in fork-owned tables (Gate D0, 2026-10-04)

`fork_dataset_profile(kb_id, profile, parser_config)` and `fork_document_config(doc_id, kb_id,
parser_config)` are Go-only tables, registered in the baseline's model list (`autoMigrateModels`,
`internal/dao/database.go:623-624`). They are kept apart
from the component-scoped `knowledgebase.parser_config`, which upstream rebuilds from the
pipeline DSL and would strip of fork keys. On the qdrant engine every new dataset gets the
`fork-python-v1` row in its create transaction. Other engines get none. Dataset delete,
document delete (`deleteDocRecordWithCounters`), connector rebuild (its old documents' configs)
and admin user delete remove the rows.

Premise amended by unit 7 (design `audits/unit7_create_form_20261117/design.md` v2.1, §4, §5.1); it takes effect
with unit D1. Until then the paragraph above describes HEAD. After D1, a qdrant engine no longer implies that every
dataset carries a profile:
- `POST /api/v1/datasets?dataset_kind=upstream` creates a dataset with no profile row, through upstream's route.
- An absent `dataset_kind`, or `fork`, still writes the `fork-python-v1` row in the create transaction.
- With fork mode on, a dataset without a profile row is a supported upstream dataset.
- Its kind is read per dataset through `forkprofile` (L57), never from the engine type.
The tables, the lock order and the removers below are unchanged.

Amended by Gate F (plan v2 F3, slice F-d, 2026-10-10):
- The `profile` marker is immutable (it routes the dataset's runs); `parser_config` is the
  fork's writable dataset config. Create stores the fork's full create-time config
  (`forksettings.DatasetParserConfig`: `get_parser_config(<fork id>, request)` with the
  `ProductionEnv` sparse defaults, plus the owner tenant's `llm_id` when neither `llm_id` nor
  `tenant_llm_id` is set); a method the fork's defaults table lacks refuses before any row
  (`ErrUnknownChunkMethod`; `audio` gets the base defaults, F-SET-11, `forksettings/create_test.go:85-93`).
- Every write of the dataset config goes through `ForkProfileDAO.UpdateConfig`: one transaction
  holding the profile row `FOR UPDATE`, the stored config decoded with `json.Number`, the full
  result stored.
- Lock order (review_f_d finding 1, fix round 2026-10-10; extended by the lock-order design
  `audits/vision_critical_path_20261018/artifact_enrichment/p5/lock_order_r2_4_design.md`, 2026-11-06):
  every transaction that locks rows of these tables locks them in the order `document` rows,
  `ingestion_task` rows, `knowledgebase` row, `fork_dataset_profile` row, `fork_object_inventory`,
  `fork_document_config`, `task` rows (document-scoped rows, enrichment markers and the
  visual-graph rows alike), then the `knowledge_compile_docs` row (RC-649 U7e1; the kc row is the
  last lock of every transaction that takes it with other rows); a writer may skip any of them. Within a table, bulk writers lock rows
  in primary-key order (sorted id lists, chunks of 1000, `ORDER BY id`). Writers:
  `InsertDocument` (new document row, knowledgebase `doc_num`, profile `FOR UPDATE`, new
  document config); the status toggle (`writeStatusTx`, one transaction per document) and its revert's
  restore transaction: the document row, then the `knowledge_compile_docs` row (RC-649 U7c);
  `deleteDocRecordWithCounters` (with `dropMappings`, the document's `file2document` rows are
  read and deleted first, the order `RebuildConnector`, dataset delete and user delete take, WP17 U3 DA; then the
  document row, knowledgebase counters, then the document's config, then, with an event, the
  `knowledge_compile_docs` row last, appended only when this call removed the document row
  (`removed`, `document_crud.go:843`; RC-649 U7d); `document_crud.go:792`); `ensureRunIdentity` (document `FOR UPDATE`, then its ingestion task);
  dataset delete (`deleteDataset`: document rows, the dataset's `ingestion_task` rows `FOR UPDATE` in id order with
  their logs (`internal/service/dataset/crud.go:762-781`), the knowledgebase row, `DeleteByDataset`:
  profile, inventory, document configs, then the index and document task rows and the
  visual-graph rows); admin user delete (`deleteDatabaseRows`: document rows in id order, the
  ingestion tasks locked `FOR UPDATE` in id order and deleted, owned knowledgebase rows deleted and
  joined ones' counters updated in id order, profiles, inventory, document configs, then the task
  rows: the range-ledger check `FOR SHARE`, memory and document task rows, visual-graph rows and the
  surviving datasets' due markers; after the user row, the `knowledge_compile_docs` rows of the deleted datasets and of the owner's earlier datasets, by primary key); connector rebuild (`ConnectorDAO.RebuildConnector`: the old
  documents' rows, knowledgebase counters, their configs, then their task rows; fix round 9);
  fork apply-parser-config (`applyForkDatasetParserConfig`: every document row in pages, then the
  documents' ingestion tasks by id in id order, the knowledgebase row, the profile row, the
  document configs); the fork dataset update (knowledgebase row, profile row, the vision change's
  document configs and enrichment markers, then the visual-graph marker; the profile row written
  back at the end is a re-touch of a held row); `IngestionTaskDAO.Delete` (ingestion task, then
  the marker); the fork document PATCH's `WriteParserConfig` (document config, then the enrichment
  marker); dataset create (new knowledgebase row, then the new profile row); the DONE gate
  (`MarkCompletedIfGeneration`: the ingestion task `FOR UPDATE`, then the knowledgebase row
  `FOR SHARE`; with a staged compile event, then the `knowledge_compile_docs` row `FOR UPDATE` and its backlog rows
  (RC-649 U7b); P-RC267 U9); the unstamped completion (`MarkCompleted` → `transitionTx`: the task's status CAS, then
  the `knowledge_compile_docs` row; RC-649 U7b); the vision settings record (`RecordVisionSettingsAt`: the profile row
  only, `FOR UPDATE`, then its update; P-RC267 U9); `UpdateConfig`
  callers lock the knowledgebase row first when they lock it at all (F-e's update); the backfill
  takes the profile row first and then inserts document configs, without the knowledgebase lock (a
  subsequence of the order). Every other writer of these tables either takes `document` then
  `knowledgebase` (the chunk, parse, rerun and task counter updates) or locks rows of one ranked
  table only (dataset update, vision settings, object inventory records and purges, single-row
  knowledgebase updates, the task-only visual-graph and enrichment writers); the sweep is in
  review_f_d_fix.md "Fix round 9" and Part A of the lock-order design. The deletes keep the
  document rows before the knowledgebase row, because a single document delete takes them in that
  order without a run lease on non-fork datasets. Known exception: the non-fork
  `DocumentService.ApplyDatasetParserConfig` (`internal/service/document/document_apply_parser_config.go:43`, non-fork branch) locks the knowledgebase row before the documents (upstream code,
  unreachable on the qdrant engine while every dataset has a profile; once unit 7's D1 lets upstream datasets exist
  on qdrant, it is reachable there too, see design v2.1 §11); the fix shape is the fork
  apply's. Admin user delete refuses, before any external delete and again under the row lock,
  while a task it would remove is RUNNING or STOPPING, or is not COMPLETED on a document outside
  the delete, in a dataset that survives the delete, that still has range-ledger rows (`task_type`
  empty); the refusal names `POST /datasets/:dataset_id/documents/stop` first. The row transaction
  alone is retried on MySQL 1213/1205, three attempts (two concurrent user deletes can deadlock on
  `task.doc_id` gap locks: the range-ledger read `FOR SHARE` against the due-marker insert; review
  astra #1); the pre-check and the external deletes run once. The RUNNING/STOPPING refusal covers the
  user's own documents too, which on non-fork engines no run lease keeps a parse out of (r2 R2-6).
  Open, operational (r2 R2-2): a RUNNING row whose broker message is lost has no reaper and blocks
  the delete until it settles, as it blocks `Remove`. A STOPPING row blocks it until it is finalized: by the
  ingestor's startup pass (`recoverStoppingTasks`), and in fork-profile datasets also by the purge sweep every
  30 s (L24). Pinned by `locktest.Record` (statements grouped
  by transaction; autocommit statements, GORM's implicit single-write transactions and plain reads
  are not recorded) in `TestInsertAndDeleteDocumentFollowTheL18LockOrder`,
  `TestDeleteDatasetFollowsTheLockOrder` (with a document, its config and a range-ledger row),
  `TestDeleteUserRowsFollowTheLockOrder`, `TestRC649U7e1*`, `TestRC649U7bL1g*`, `TestRC649U7cL1t*`, `TestRC649U7dL1d*`, `TestRebuildConnectorFollowsTheLockOrder`,
  `TestForkApplyParserConfigLocksAllDocumentsBeforeTasks`,
  `TestForkDatasetUpdateMarksTheVisualGraphAfterTheConfigRows` (first touches),
  `TestDeleteUserLocksRowsInIdOrder`, `TestForkSettingsBackfillLocksTheProfileFirst`, the refusal by
  `TestDeleteUserRefusesWhileAMemberParseIsRunning`, `TestDeleteUserDeletesQueuedAndTerminalMemberTasks`
  and `TestRefusedDeleteKeepsTheParseAsVisualGraphEvidence`, and on MySQL by the integration-tier
  `TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL` (its rendezvous counts only lock waits on
  its own database's `knowledgebase` table) and `TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL`
  (a run request racing admin user delete; any lock wait in its own database).
- `fork_document_config` rows are full snapshots, created only by
  `ForkProfileDAO.SnapshotDocumentConfig` inside `InsertDocument`'s transaction (every insert
  path: upload, empty, web, file-manager link, syncer), with the upload's admitted form keys
  (`table_column_mode`, `table_column_roles`) shallow over the dataset config, as the fork's
  `file_service.py:591-595` does. The lab-data importer copies production's full rows. No
  code path creates a partial row (`TestForkDocumentConfigHasOneCreator`, a syntactic scan: entity
  literals, values, `new`, slices, arrays and maps of the entity or its pointer (literal, `make`,
  variable), struct fields, parameters and results of the entity or such a container, type
  declarations and aliases of either, either as a written type argument, and creates or inserts on
  the table name). The scan is a guard, not a proof; it does not see a pointer-type alias used as a
  container's element (`type P = *entity.ForkDocumentConfig; []P{{…}}`), containers nested more
  than one level, the bare name `ForkDocumentConfig` inside package `entity`, element literals of a
  `[]any` filled later through a type assertion, an inferred type argument, or a table name built
  at run time (review_round10 findings 5-6, fix round 11). Later writers only merge into existing
  rows.
- `migrateForkSettingsBackfill` (the lab migrate hook, every `--migrate`) completes every profile the same
  way (defaults under the stored values) and writes the missing document snapshots, one
  transaction per dataset that starts with the profile row `FOR UPDATE`. It runs once: the
  `system_settings` row `fork_settings.backfill`
  (`gate-f-d`, the lab's own row, never the shared `mysql_migration.database.version`) is written
  after the last dataset, and every later migrate skips the backfill, so a config stored later
  (`raptor: {}` as sent, `llm_id: ""`) is never completed again. A profile re-imported after it
  stays as production stores it. Datasets it cannot complete (profile or knowledgebase row gone,
  method without fork defaults, stored text not a JSON object) are skipped with a warning.
- One migrator at a time (review_round10 finding 1, fix round 11; since v1.1.0 upstream's lock, WP17 U3 G1-b):
  `migration.Migrate` (`internal/migration/runner.go:78-90`) runs the whole migrate under `withMigrationLock`
  (`lock.go:41`): on an unversioned database the baseline (`dao.MigrateLegacy`, `internal/dao/database.go:719`,
  including AutoMigrate, on SQLite `migrateSQLiteStore`, the conversation-list indexes, `migrateIngestionTaskPipelineLogID` and the canvas template
  seeding; `runner.go:104-116`), then each numbered step above the recorded version, then the lab's hook
  `migrateForkSteps` (`fork_steps.go:25`) on every call, every step on the context the lock hands out.
  - MySQL: the named lock `CONCAT('ragflow:migrate:', MD5(DATABASE()))` (`lock.go:36`), taken with `GET_LOCK` on
    one pinned session while the migrate runs on the pool (the MySQL migrator opens pooled connections for DDL such as `DropTable`); 30 minutes, then `errMigrateLockTimeout` (`:19`, `:27`).
    The lock session checks every 2 s that it still holds the lock (`IS_USED_LOCK(...) = CONNECTION_ID()`) and
    cancels the migrate's context on loss (`errMigrateLockLost`); a connection whose release failed is closed, not
    returned to the pool. A one-connection pool is raised to two for the migrate and restored
    (`raiseSingleConnectionPool`, `:67`).
  - SQLite: one transaction (`:44-54`). Postgres: `pg_try_advisory_lock`, no wait (`:152-179`).
  - Pins: `TestConcurrentMigratesRunOneAfterTheOtherOnMySQL`, `TestMigrateStopsWhenItsLockSessionDies`,
    `TestMigrationAppliesNoStepAfterItsLockIsLostOnMySQL`, `TestMigrateWaitsForTheMigrateLockOnMySQL` (integration,
    `lock_mysql_integration_test.go`), `TestMigrationLockRunsInOneTransactionOnSQLite` (`lock_test.go`).
  A second `--migrate` started together with the first waits, then reads the first one's schema and backfill row
  and skips the backfill, so a config a server stored in between stays as stored. A migrator that dies drops the
  lock with its connection.
  - Cut-over (PLAN.md:718; recorded in U14, 2026-12-09): the pre-merge lab build locked
    `GET_LOCK('ragflow_migrate:<database>')` (`withMigrateLock`, pre-merge `internal/dao/migration.go`), this build
    `ragflow:migrate:` (`lock.go:36`; Postgres `:153`). The two names do not exclude each other, so a pre-merge
    `--migrate` beside a merged one is not serialised; the deploy stops the app first (PLAN's sequence, not a code
    guard).
- Migrate first: every mode other than standalone and `--migrate` refuses to start while `migration.NeedsMigration`
  is true (`cmd/ragflow_server.go:551-566`, "database migration required"). It is true for an unversioned or older
  database and while a lab step is pending (`forkStepsReady`, `internal/migration/fork_steps.go:45`: the two
  checks of `dao.ForkStepsReady`, `requireForkSettingsBackfill` and `requireVisionGeneration`, then its own call of
  `forkrun.RequireEnrichmentVerdictsMigrated`, `:49`; operator option A, review_f_d_fix finding 2), with or without fork
  profiles, so no snapshot copies a profile the backfill has not completed. `--migrate` runs `Migrate` on every
  call and writes the backfill row on a database without profiles too. Standalone migrates itself and is refused
  under fork mode (`cmd/ragflow_server.go:544-546`). `scripts/restart_ingestor.sh:34` runs `--migrate` before its in-flight check and
  the stop of the old ingestor. `docker/entrypoint.sh` and `build.sh --run` start the binary with the given
  arguments and no migrate step, and `docker/compose.go-app.yml` has none either: its containers, like any
  directly started mode, need a one-off `--migrate` of this build first.
- Amended by Gate F-f (vision write-time rules, 2026-10-11): `fork_dataset_profile` gains
  `settings_generation` (bigint, not null, default 0; Go-only like the table). The baseline (AutoMigrate; on
  SQLite `migrateSQLiteStore`) creates it on an unversioned database; on any other, `migrateForkSettingsGeneration` (the lab hook, every
  `--migrate`, `dao/fork_steps.go:19-21`) adds it when missing. A profile table without it fails the readiness
  check `requireForkSettingsBackfill` (`errForkSettingsGenerationMissing`, behind `NeedsMigration`,
  `dao/fork_steps.go:38-51`), so every mode other than standalone and `--migrate` refuses to start ("database
  migration required", `cmd/ragflow_server.go:560-563`). There is no backfill and the marker is not
  bumped: 0 is every existing profile's generation. A vision-setting change holds the tenant index
  lock (Kvrocks `forkindex_ragflow_<tenant_id>`, L26) around its whole transaction; inside it the
  order is the update's (knowledgebase row, profile row) and then the dataset's
  `fork_document_config` rows through `UpdateDocumentConfig` (propagation); `document` rows are only
  read. The Kvrocks lock is taken before any row lock, and no writer waits for it while holding a
  row lock.
- Fork parser ids: `entity.LegacyParserID` into the fork ports and fork-facing responses, Go's id
  (`BuiltinParserAliases`) in storage. The upstream document PATCH refuses fork-profile documents by
  name (`dao.ErrForkDocumentPatch`, `TestForkPatchIsRefusedByName`, D15, L38); fork documents are
  written by the fork PATCH (F-e) and by apply-parser-config through the fork row (L38).

- Amended by RC-579 (agent-template seed, 2026-12-10; plan `audits/rc579_agent_seed_20261210/plan.md`, sol r1
  plan and diff reviews): `migrateForkSteps` (`internal/migration/fork_steps.go:25`) calls
  `dao.SeedCanvasTemplates` last, after the verdict conversion, so every `--migrate` re-seeds `canvas_template`
  from `internal/agent/templates` on a versioned database too (upstream seeds only in the baseline
  `MigrateLegacy`, at v1.1.0 and at `origin/main` 2026-12-10). The seed is not part of `forkStepsReady`: a missing
  directory must not stop the servers, and a seed error cannot block a gated step. Consequence: a deploy whose
  change touches `internal/agent/templates` must run `--migrate`; nothing forces one. The lab binds the directory
  read-only into the api service only (`docker/compose.go-app.yml`), which `--migrate` runs through.
  - Upstream-code change (RC-636): `seedCanvasTemplates` (`internal/dao/canvas_template_seed.go`) skips a file whose
    `dsl` is not a JSON object, as Python's `is_canvas_template_payload` does; without it `compiler.json` (a bare
    pipeline DSL) seeds an `id ''` row. Upstream PR candidate.
  - Pins: `TestSecondMigrateReseedsAgentTemplates` (`internal/migration/fork_steps_test.go`; mutants: seed call
    removed, seed only when empty), `TestSeedCanvasTemplatesSkipsNonCatalogueFiles`
    (`internal/dao/canvas_template_seed_test.go`; mutants: filter removed, empty-id filter instead).
  - Removal: drop the seed call when upstream seeds or re-seeds templates on a versioned database; drop the filter
    when upstream's seeder skips non-catalogue payloads. On a merge, re-check that `findAgentTemplatesDir` still
    resolves the api bind and that the seeder's `DELETE … id NOT IN` still has no user-facing writer beside it
    (plan §2).
- Anchors: `internal/entity/fork_profile.go`, `internal/dao/fork_profile.go`,
  `internal/service/dataset/crud.go` (create, GET and delete), `internal/service/document/document_crud.go`,
  `internal/service/user_delete.go`, `internal/forksettings/create.go`, `internal/dao/migration.go`
  (backfill, marker, start check), `internal/dao/fork_steps.go` (the lab steps and their readiness),
  `internal/migration/` (`runner.go`, `lock.go`, `fork_steps.go`: the migrate lock and the hook),
  `internal/dao/database.go` (`MigrateLegacy`), `internal/dao/locktest/`
  (lock-order recorder), `internal/handler/document.go` (list and PATCH projections),
  `internal/service/document/document_dataset_update.go` (PATCH parser ids).
- Pins: `TestCreateDataset_QdrantEngineWritesForkProfile` (the mutation that always skips the
  profile is caught), `TestForkProfileDeleteScopes`, `TestCreateForkDatasetStoresTheValidatedDump`,
  `TestUpdateConfigLocksTheProfileAndWritesTheFullConfig`, `TestUploadsWriteTheForkSnapshot`,
  `TestInsertDocumentWritesNoDocumentWithoutItsSnapshot`, `TestForkDocumentConfigHasOneCreator`
  (with `TestForkDocumentConfigCreatorScan`), `TestLinkAndSyncInsertsWriteTheForkSnapshot`,
  `TestForkSettingsBackfill`, `TestForkSettingsBackfillRunsOnce`,
  `TestForkSettingsBackfillSkipsWhatItCannotComplete`, `TestServerStartRequiresTheForkSettingsBackfill`,
  `TestMigrateOnAnEmptyDatabaseRecordsTheBackfill`, `TestMigrationLockRunsInOneTransactionOnSQLite`,
  `TestConcurrentMigratesRunOneAfterTheOtherOnMySQL` (integration), the lock-order pins above. Mutation tables: `audits/go_fork_settings_20261008/f_d_report.md` and
  the fix round in `review_f_d.md`, fix round 9 in `review_f_d_fix.md`, fix round 11 (migrate lock) in `review_round10.md`.

## L19 — Fork-profile documents run the fork's own parse path inside upstream's task lifecycle (Gate D2/D3, 2026-10-05)

`defaultRunDocumentTask` routes a document whose dataset has a fork profile (L18) to
`runForkDocument` (`internal/ingestion/service/fork_document.go`). This is the only branch in the
upstream function. Claim, lease, cancel polling, terminal status, the pipeline log and the ack stay
upstream. The run's result reaches the document through `docState.apply` (`internal/ingestion/service/doc_state.go:83-120`;
it now also calls `recordParseVersion` and `removeDroppedChunks`, `:114-118`): absolute counts (with L16). A fork
run replays its metadata itself (`replayForkMetadata`, `fork_document.go:293`, L5); its result carries none
(`forkPipelineResult`, `fork_document.go:309`). A fork-profile document never falls back to the
canvas pipeline, and a custom pipeline (`pipeline_id`) in a fork-profile dataset is refused.

The sidecar's plan mode refuses every stage the Go lifecycle does not run yet, using the fork's own
predicates: RAPTOR, structure compile, LLM extras, parent chunks,
and any (parser, layout) pair other than the observed `naive`/`general` with DeepDOC/Docling on a
PDF (vision runs under L25, TOC under L28; artifact enrichment is no refusal since 2026-11-01: Go runs the fork's
settle-time follow-up as the enrichment row through enrich mode, `vision_sidecar/CANONICAL.md`, design
`audits/vision_critical_path_20261018/artifact_enrichment/design.md`; its residual-VLM model shape and the heading-prefix
re-embed stay refused by name; the visual graph is no refusal since 2026-11-06: Go's sweep runs the fork's dataset build
in visual-graph mode, L40). A refusal fails the task, and the message names the
stages. At a re-parse with delete the same verdict, plus the Go custom-pipeline, model and source
checks, is taken before anything is purged and answered to the request (L32). The custom-pipeline
refusal lives in `forkrun` (`refuseCustomPipeline`), called by `Runner.Run` (first, before the
profile read) and by the request's admission.

The enrichment backfill after a config change (S6, 2026-11-01, `artifact_enrichment/s6_backfill_marker_design.md`)
is a durable "enrichment due" marker, never a plan inside a request. Keep through a rebase:
- The marker is one ledger `task` row per document, `task_type` `artifact_enrichment_backfill`
  (`forkrun.EnrichmentBackfillTaskType`), id `xxh64("<doc_id>:enrichment-backfill")`, a revision token in
  `chunk_ids`, written by `forkrun.MarkEnrichmentDue` as an upsert that sets `chunk_ids`, `retry_count` 0,
  `progress_msg`, `update_time` and `update_date` itself. Its two writers run inside the config's transaction: the
  document PATCH's `WriteParserConfig` callback when `forksettings.EnrichmentKeysChanged` (no `run == DONE` gate) and
  the dataset update's `applyInTx` (every document of the dataset, statements of 100). The port
  `forksettings.EnrichmentBackfill` stays the golden oracle; the effect `TriggerEnrichmentBackfill` is a no-op. The API
  mode runs no plan for it.
- No ledger reader selects the marker: `SQLStore.Ledger` and the purge candidates read `task_type = ''`, supersede and
  the row sweep read `artifact_enrichment`, and `PurgeDocument`'s IN list is not widened (a rerun purge after the run's
  config read must not take a marker written in between). A document delete takes it with `doc_id`.
- The ingestor's marker pass runs in its own goroutine and ticker (never delaying the purge sweep): `DueMarkers`
  selects with `NOT EXISTS` an `ingestion_task` of the document in an active status, no join to `document`, in id
  order from a cursor kept across passes, 100 per pass; `EnrichmentBackfill.ResolveMarker` takes the run lease, maps
  `Queue`'s typed outcome to left/deleted/counted, and guards every marker write by the revision read. Shutdown and a
  lost lease are no attempt; three failed attempts delete it with a warning.
- `EnrichmentRows.Create`'s `RearmSupersededOrDone` is passed by the marker pass only: an existing row at 1 or at -1
  `superseded` is re-armed (generation superseded, progress 0, unpublished, retry 0); any other existing row stays the
  no-op. The parse path's create never re-arms (P6, P61a).
- The lab call cap (`bounded_adjudicator`) counts real model calls through a per-call bundle proxy; a blocked call is
  no error, so a capped lane classifies `lane: capped`.

RAPTOR is refused for now by operator decision (2026-10-08; `audits/go_raptor_20261008/gate_r_decision.md`):
production never ran it. The refusal is temporary — the goal stays 100% of the fork's features and the ledger's
deferred-refusal list tracks it. Until its gate lands, keep through a rebase: the `do_raptor` refusal, the absent
`/datasets/<id>/index` route, `use_raptor: true` admitted and inert at ingest (as in the fork), and an empty
compilation group (`[]`) admitted (a no-op in the fork). Structure compile is no longer a refusal to keep: the
operator's shape-X decision of 2026-12-11 supersedes the gate-S decision of 2026-10-08
(`audits/go_structure_compile_20261008/gate_s_decision.md`) for it. A document bound to a template group is admitted
(RC-650 X3), the sidecar runs no compile, and Go compiles it after its run (X5).

`figure_description` (Gate D6, 2026-10-06) is refused when a DeepDOC parse would describe figures
with the tenant's default VISION model, i.e. the tenant has an `img2txt_id`. The predicate is
`naive.py` `by_deepdoc` → `figure_parser.py:131`; Docling never takes that path. With no VISION
default, canonical mode answers the fork's tenant lookup
(`tenant_model_service.get_tenant_default_model_by_type`) from the task's own tenant model columns
(`canonical_bootstrap.TenantRow`, scoped to the request's tenant). The fork's "No default ... model
is set." exception then skips figure description, as it does in the fork. Before this, the ORM
guard denied the lookup, and every DeepDOC document with figures failed with
`side_effect_denied`.

The pipeline-log row is closed by upstream's terminal write without a DSL (`{}`). There is no
canvas. Progress counts two steps per range (canonical, index).

- Anchors: the selector in `ingestion_service.go` `defaultRunDocumentTask`; `fork_document.go`
  (`runForkDocument`, no pipeline check of its own); `forkrun/admit.go` `refuseCustomPipeline`.
- Pins: `TestDefaultRunDocumentTaskRoutesForkProfileDatasets` (removing the selector or the canvas
  refusal is caught), `TestRunnerRefusesACustomPipelineFirst`, `TestForkRunOutlineReachesDocumentMetadata`,
  `TestRunnerFailsClosedOnRefusedStage` (ignoring a refusal is caught), and the sidecar's
  `test_canonical_plan.py` predicate tests (including `figure_description`; dropping the rule is
  caught) and `test_canonical.py::TenantLookupTests` (dropping the tenant answer is caught). The S6 marker:
  `TestForkPatchMarksTheEnrichmentDue`, `TestUpdateForkDatasetMarksEveryDocumentsEnrichmentDue`,
  `TestEnrichmentMarkerSurvivesTheRerunPurge`, `TestEnrichmentMarkerIsNoRowKind`,
  `TestEnrichmentMarkerKeepsAChangeDuringTheAttempt`, `TestEnrichmentMarkerCursorReachesTheEligibleMarker`,
  `TestEnrichmentMarkerPassNeverDelaysThePurgeSweep`, `TestEnrichmentRearmCompletedRow`,
  `TestEnrichmentParseCreateNeverRearms`, `TestEnrichmentMarkerRearmsAFailedRow` (failed, capped, refused and
  abandoned rows are re-armed; only a waiting row is left), and the sidecar's
  `test_canonical_enrich.py::LabCallCapTests` (the call cap over the real vendored lane); the full map is
  `artifact_enrichment/s6_mutation_log.md`.
- RC-46/47 (r36, fork inv-212): the fork's `_adjudicate_candidate(cand, bundle, system_prompt, storage_get,
  crop_exists=None, take_call=None)` is called with six positional arguments and the fork stops its lane after the
  first error and at `ARTIFACT_ENRICHMENT_VLM_CALL_CAP` (0 = unbounded, unset in the lab). Keep the reduced
  `canonical_enrich.bounded_adjudicator(original, stats)`: it passes the fork a `lab_take_call` (lab cap, 0 = no
  call, `stopped_at_cap`; then the fork's own bound) and counts errors only when the call was not refused. Do not
  remove it (the lab's cap 0 differs from the fork's, and the result needs `calls`/`stopped_at_cap`). Pins:
  `BoundedAdjudicatorTests` (six-argument signature, the fork's own refusal) and `LabCallCapTests` C0-C3.
- Re-vendor checklist (S6 r1 F8): markers are written by config changes only, so a re-vendor that bumps a vendored
  enrichment-version constant (`ARTIFACT_ENRICHMENT_*_VERSION`) needs a re-parse or a dataset enrichment-key round-trip
  of the affected documents; the fork's settle re-sweep would re-enrich them by itself.

## L20 — The parse-task split is the fork's own `queue_tasks` (Gate D2/D3, 2026-10-05)

The sidecar's plan mode (`fork-plan.v1`, `vision_sidecar/canonical_plan.py`) runs the vendored
`queue_tasks` unchanged, with recording adapters, and returns its ranges and digests. Go never
computes ranges. A fork run purges any prior fork output after its plan admitted the document and
its models resolved, and before writing its ledger (L23, L32). `reuse_prev_task_chunks` is
unreachable because the recorder's `get_tasks` returns `None`. On a retry or redelivery the prior
run's points stay searchable while the counts read 0 (L16), until the plan and model checks end (at
most `PlanBudget`). Its adapter is denied, and digests are informational (their input key order and
number spelling are Go's; for a connector-synced document the `content_hash` input depends on the
sync's commit, L32).

- Anchors: `internal/visioncanonical/plan.go` (strict result), `vision_sidecar/canonical_plan.py`.
- Pins:
  - `TestValidatePlanResult`;
  - `test_canonical_plan.py`: in the lab container, a 30-page PDF splits into `[0,12] [12,24]
    [24,30]`, digests equal a direct `queue_tasks` call, and every predicate is covered;
  - `test_canonical_plan.py` `PlanRecordTests` and the zero-range lab test (invariant 170): the
    recorder accepts exactly one `reset_chunk_counts(0, 0)` and either the queued record or the
    fork's "Nothing to parse" failure of a document with no task (`ranges: []`), and refuses
    every other shape, including the pre-170 `{"chunk_num": 0}` update;
  - `TestManualPlanThroughTheRealSidecar` (manual tag): Go's own request through the production
    caller and the real sidecar.

## L21 — One ledger row per range; objects are inventoried before they are stored (Gate D2/D3, 2026-10-05)

Each fork range gets a fork `task` row. Its id is derived from the ingestion task, the run
(`pipeline_log_id`), the range's ordinal and its `from_page` and `to_page`; configured page ranges
may overlap or repeat. The row is written before the range runs and holds the
range's `chunk_ids` checkpoint through the gateway. Every object a range stores is first recorded
in `fork_object_inventory` (Go-only table), so a purge finds it even after a mid-range failure.
Ranges run in order. The fork ran them on separate workers, and chunk ids depend on `from_page`, not
on concurrency.

Metadata writes are replayed in range order with each writer's own rule (P-PARSERS T2 D4): each range's parse
returns its writes in call order (`outline`, `extracted`, `built_in`, each at most once), and the fork run applies
all of them once, after the last range, under the document's metadata lock: the outline as
`update_metadata_to(meta, stored)`, the extracted metadata as `enforce_declared_keys(stored, meta, schema)`, the
built-in fields as `update_metadata_to(stored, meta)`, each followed by the fork's split of combined values with
Python's `str()` as the dedupe key (`forkrun.ReplayMetadata`, pinned by `testdata/metadata_writes_cases.json`). The
fixed range order replaces the fork's race. The stored record then passes the setter's own split, whose dedupe key
collapses dicts that differ only in key order and integers past int64 (RC-395, RC-397; deviation X7). A document's status is read live when the fork's insert asks (`/document/status` on
the gateway, after embedding, as in the fork), and the inserts are validated against that value. A source the fork plans no task for (0 pages, unreadable, empty)
ends as the fork ends it (invariant 170): `forkrun.ErrNothingToParse` carries the fork's "Nothing to parse" message, the run writes no ledger, the document's counts go to zero with the
knowledge base moving by the same delta, and the task fails. The document's
stored size must equal its source's size, because the fork's task and digest carry it.

- Anchors: `internal/ingestion/forkrun/runner.go`, `store.go`.
- Pins: `TestRunnerIndexesEachRangeAndFoldsMetadata`, `TestRunnerStoresNoObjectItCouldNotInventory`
  (storing before inventorying is caught), `TestRunnerRefusesASourceOfAnotherSize`,
  `TestRunnerReadsAvailabilityPerRange` (reading the status once is caught),
  `TestLedgerIDsDistinguishOverlappingRanges`, `TestRunnerFailsWithTheForksMessageWhenItPlansNoTask`, `TestForkRunWithNoParseTaskFailsLikeTheFork`. The fake
  canonical call runs the real `ValidateRequest`, so an invalid trusted expectation fails the tests.
- Coverage gap (U0, 2026-12-08; stated in U14, 2026-12-09): no pin catches the fold order. The runner appends each
  range's writes in range order (`internal/ingestion/forkrun/runner.go:535`), and the only runner pin of the writes,
  `TestRunnerIndexesEachRangeAndFoldsMetadata` (`internal/ingestion/forkrun/runner_test.go:432`), writes the same outline from both ranges, so
  a reversed append passes. The former fold-order pin is gone.

## L22 — The ingestor runs the sidecar as a local child process (operator, 2026-10-04)

Python is bundled in the app image. `forkrun.ProcessSidecar` runs `canonical.py` per call with the
configured `fork_sidecar` interpreter, directory and environment, through
`visioncanonical`'s bounded runner: limits, a timeout, process-group kill and no partial output.

- Index mode serves a `forkindex.Gateway` on a loopback port for the call, under the per-collection
  Kvrocks lease, held shared or exclusive for the whole call (L26). Contention waits up to a whole
  index call.
- A lease lost mid-call is reported as `errLeaseLost`, which does not wrap `context.Canceled`, so
  upstream never records it as a user stop (`TestLostLeaseIsNotAUserStop`).
- On failure the gateway is stopped, draining in-flight mutations, then compensated. If the stop
  fails, compensation is skipped and the document purge owns the cleanup.
- Source limits are 512 MiB on both sides (`maxSource` = `MAX_SOURCE`, the sidecar's `DOC_MAXIMUM_SIZE`;
  P5 U2), and the sidecar's file-size limit `MAX_FILE` (512 MiB) allows one source's worth per file in the
  1 GiB `/tmp` tmpfs.
- Budgets are the fork's own: canonical 80 min (`build_chunks`), index 3 h (task), plan 150 s.
  CPU time is never tighter than the wall clock on every core.
- A failed sidecar reports its boundary code from stderr only (`canonical.py` `failure_code`), never
  other stderr output (`TestProcessFailureReportsOnlyABoundaryCode`). A canonical or index failure may
  add the fork's last negative-progress text through a strict `fork-failure.v1` stdout document
  (≤ 2000 runes); Go carries it into the range error and never reads a code from it
  (`TestFailureDocument…`, `TestRangeFailureCarriesTheForksMessage`). Cancellation is re-checked
  after result validation.
- Per-job container isolation (network none) is replaced by per-process guards: the audited
  endpoint allowlist, budgets and process recording.
- Memory is bounded by the container cgroup only. The sidecar sets no address-space limit
  (Gate D6, 2026-10-06): a 16 GiB `RLIMIT_AS` made Docling's native preprocess fail with
  `bad_alloc` and return a partial page set. The cgroup is shared with the Go ingestor and the
  other job's sidecar, so `isolate()` sets the sidecar's `oom_score_adj` to 1000: an OOM kill
  takes a sidecar, not the Go ingestor (between two sidecars, the larger one). Pin: `test_canonical.py::ResourceLimitTests` (both rules).
- Canonical mode wraps `DocumentConverter.convert`. A conversion whose status is not SUCCESS
  fails the range with `docling_partial`, because the vendored fork never checks the status. This
  is fork defect F-D6-1 in `audits/fork_defects_for_production.md`. Pin:
  `test_canonical.py::DoclingBoundaryTests` (dropping the wrap, or checking for PARTIAL_SUCCESS
  only, is caught: every non-SUCCESS status is exercised).
- `isolate()` seeds no RNG. DeepDOC output varies run to run because the fork randomizes its
  `is_english` sample and its `KMeans` column assignment (fork defect F-D6-2). Seeding
  `random` and NumPy made O1's DeepDOC output identical across three recording pairs (Gate D6
  record) but only selects one outcome of those heuristics, so it is a workaround and is not carried. Take the fix from the
  fork when it lands; do not add a seed to make a determinism verdict pass.
  Pin: `test_canonical.py::ResourceLimitTests` (`isolate()` must leave the `random` and NumPy
  global states unchanged: any seed or draw is caught).

- Anchors: `internal/ingestion/forkrun/sidecar.go`, `lease.go`, `internal/visioncanonical/caller.go`
  (`runProcess`), `vision_sidecar/canonical.py` (`MAX_SOURCE`).

## L23 — The fork purge (Gate D2/D3, 2026-10-05; anchored in D5)

`forkrun.EnginePurger.PurgeDocument` follows `_purge_document_chunks`:
1. object removal, covering the inventory plus the document's `img_id`/`display_img_id` references
   in its dataset bucket;
2. text rows by document (native DocEngine delete);
3. document metadata;
4. the ledger and inventory rows, last, and only when every earlier step succeeded.

This list is the Gate D order. L27 adds the vision steps; L39 adds the visual-graph token bump as the first change,
the derived-row owner detach and the purge-open row.

Each step is idempotent. Vision points are purged per stored generation when the engine has a vision lifecycle
(their image references read first, `internal/ingestion/forkrun/purge.go:162-179`, the points deleted at
`:195-199`, L27). Every fork run
whose plan admitted the document purges a prior run's ledger rows before writing its own (the
visibility window is in L20).

- Pins: `TestPurgeDocumentFollowsTheFork`, `TestPurgeDocumentKeepsLedgerWhenAStepFails` (deleting the
  ledger first is caught), `TestRunnerPurgesAPriorRunOnlyAfterAdmission`.

Every upstream delete and rerun path purges a fork-profile document through a `forkrun.Guard`
(L24) before it removes the document's own rows, and propagates a purge failure:
- `StartParseDocuments`' clear (`clearParseResults`, rerun with delete), after the re-parse is
  admitted (L32); `clearDocumentParseResults` (delete-only ingest), which never admits;
- `deleteDocumentFull` and `RemoveDocumentKeepFile`, before the ingestion task is removed;
- dataset delete, for all documents before any object is removed;
- connector rebuild.

v1.1.0's re-parse cleanup `docStateUpdater.removeDroppedChunks` (deletes the chunks a re-parse dropped) deletes
nothing in a fork-profile dataset, or when the profile cannot be read (WP17 U3 DR;
`internal/ingestion/service/doc_state.go:134-147`; `TestRemoveDroppedChunksKeepsForkProfileRows`).

The dataset and connector helpers now return engine delete errors instead of only logging them,
so a failed delete is retryable rather than orphaning indexed data. Dataset delete passes metadata
ids as `{"id": ...}`; the Qdrant adapter accepts only `id` and `kb_id` metadata conditions. Dataset
and admin user deletes also remove the `fork_object_inventory` rows, after admin user delete has
purged the objects they name (L24).

## L24 — A per-document run lease guards runs and purges (Gate D5, 2026-10-05)

The Kvrocks lease `forkrun_<doc>` (`forkrun.HoldRunLease`, TTL 5 min, renewed every minute) is
held by a fork-profile document's run and by every purge of its output. It is the rerun barrier:
no purge removes what a live run still writes, and no run starts while a purge is under way.

Run side. A fork-profile delivery reads its task and takes the lease before
`TransitionTaskToRunning`, for every status, so no task of a fork-profile document moves to RUNNING
(or is finalized from STOPPING) while a run, a purge or a re-parse request holds the document (L32).
The claim (`claimTask`) and `PrepareValidatedRun` follow under the lease, so a duplicate delivery
never resets the document under a running owner. Each delivery uses a unique owner token.
- `ErrLeaseUnavailable` (another run, a purge or a request guard holds it): the delivery renews its
  broker lease; it has written no status and taken no claim.
- Any other lease error (task read, profile read, no Kvrocks, acquire error): the message is nacked
  with nothing written. The profile read runs before the transition for every status, also for a
  dataset without a profile: a read error now nacks a non-fork terminal or STOPPING delivery that
  upstream acks or finalizes (plan v2.2 #4).
- The run uses the lease's context. A lost lease cancels it with a lease-lost cause; `runTask`
  then leaves the task for redelivery (no terminal status, never recorded as a user stop).
- After a lost lease, `ProcessSidecar.Index` stops the gateway but does not compensate: another
  owner may already write the same point ids. The ledger, written before the first range, makes
  the next owner's purge, after its plan admitted the document (or the sweep), remove the
  attempt's points.
- Other datasets run unleased, as before.
- v1.1.0 (WP17 U3, DL, DZ): `handleAndExecute` passes the tag's `taskRootCtx` to `leaseForkRun`
  (`ingestion_service.go:666`), and all three of its returns derive from it: no database, no profile, and the lease
  (`fork_document.go:331-343`). The startup `recoverStoppingTasks` (`ingestion_service.go:1773`) finalizes each
  STOPPING task through `finalizeStoppingTask` (`:1797-1811`): a fork-profile task only under its document's run
  lease; a held lease skips it with nothing written, an unreadable lease or profile is returned with nothing
  written. The purge sweep (`startForkPurgeSweep`, at start and every 30 s) also finalizes the STOPPING tasks of
  fork-profile datasets the same way (`sweepForkStoppingTasks`, `fork_document.go:390-417`).

Purge side. Every upstream path that removes or resets a fork-profile document takes a
`forkrun.Guard` (`GuardForkDocuments`, or `HoldGuard` for admin user delete) before it changes
anything. The guard takes the run lease of every affected document, or none: one document under a
live run fails it with `ErrLeaseUnavailable`, and the leases already taken are released. It
purges the documents under those leases, and the caller holds it (`defer Release`) until its own
rows are gone, so no delivery starts between the purge and the row deletion.
- `deleteDocumentFull`, `RemoveDocumentKeepFile` and the parse clear (`clearParseResults`, behind
  `clearDocumentParseResults` and `StartParseDocuments`) take the guard before they touch the
  ingestion task. The clear refuses RUNNING and STOPPING first, as upstream does. At a re-parse,
  the admission runs under a held lease before `Purge` (L32): the batch guard of
  `Ingest`/`ChunkService.Parse`, taken before the admission and passed down with `WithGuard`, or
  the clear's own guard for a caller without a token (the connector sync). A refusal releases the
  lease with nothing changed.
- The upstream dataset-document update (`UpdateDatasetDocument`) takes no guard: it refuses a fork-profile
  document by name before any write (`dao.ErrForkDocumentPatch`, D15, L38).
- Dataset delete takes the guard for all its documents before it removes any source object or
  the bucket. A dataset with a fork profile gets no stop phase: nothing is written before the guard, which refuses
  a live run; a dataset without one has its in-flight ingestion stopped first, outside the delete transaction
  (v1.1.0's stop phase, WP17 U3 DY; `internal/service/dataset/crud.go:575-590`). External removals run before the
  row transaction and return their errors (the lab boundary, DX; `:592-690`); the row transaction (`:715-833`)
  also locks and deletes the dataset's `ingestion_task` and `ingestion_task_log` rows (`:770-781`). After the commit
  the vision collections, a fork dataset's visual graph and an upstream store are dropped (`:835-841`; the metadata
  state cleanup after them is the no-op `!ee` stub `deleteDatasetMetadataStatesEE`, `dataset/stub.go:44`); their
  failures never fail the delete: the vision drop returns messages (`:859`), the others return
  nothing (`:878`, `:893`). Connector rebuild takes it before deleting chunks and holds it through
  `RebuildConnector`'s row deletion.
- Admin user delete (`internal/service/user_delete.go`, v1.1.0's `DeleteTx`) takes the guard in its pre-stage,
  before the row transaction (`:153-185`): first the blocked-task refusal on the caller's database (`:210`), then
  the qdrant memory refusal (`:213-215`), then `guardForkDocuments` (`:217`), which reads the fork profiles
  through the caller's database and refuses fork targets when the engine or the storage is missing (`:616-654`).
  The purge writes through `dao.DB` (`EnginePurger{DB: dao.DB}`, `:654`), so an outer transaction with fork targets
  (`ee` callers only) would block on a one-connection pool (recorded residual, comment `:608-615`).
  It purges under the leases (`preStageExternal`, `:229-249`) and holds the guard through the row transaction
  (`defer forkGuard.Release()`, `:167`); only that transaction is retried on a lock conflict
  (`RetryLockConflicts`, `:171`). Run images live in the shared bucket, named only by the inventory and the
  chunks' image references. On qdrant every dataset's store is dropped in the pre-stage, while the profile rows
  still route a fork dataset to the bounded engine (`:244-248`). A nil engine skips the qdrant memory refusal
  (`:214`) and these drops (`:233`); with fork targets, `guardForkDocuments` refuses it (`:651-652`). Other
  engines drop after the commit
  (`:535-539`), and the chunks of the user's datasets in other tenants are deleted by `kb_id` (`DeleteChunks`,
  `:549-566`). `CleanupUserExternal` (`:267-272`) runs the post-commit removals and logs a
  failure and returns it as a warning.
- File and folder delete (`file/file_delete.go`) take the guard for every document made from the
  files (`GuardDocumentsByID`) before any source object goes. They pass it down with
  `forkrun.WithGuard`, so the nested `RemoveDocumentKeepFile` reuses the enclosing leases instead
  of being refused by them. Only the enclosing guard releases. `Ingest` (with delete) and
  `ChunkService.Parse` use the same pair for their re-parse batch (L32). `GuardDocumentsByID` takes
  the leases in document id order within each batch of ids (`ORDER BY d.id`).
- Delete-only ingestion clears the parse results before it resets progress, so a refused clear
  leaves the document as it was.
- Guards purge with `forkrun.Purgers` (the configured engine and storage; tests replace it, like
  `RunLocks`). `GuardDocumentsByID` resolves documents in batches of 1000 ids.
- Two upstream contracts limit what a refusal can report:
  - `convertFiles` (file-to-dataset link, replace mode) runs fire-and-forget and skips a document
    whose removal fails, so a refused fork document stays linked and nobody is told.
  - Multi-file `DeleteFiles` is not atomic: files before a refused one are already deleted.
- A purge that fails partway (engine or storage error, not a lease) leaves earlier documents
  purged. The caller fails, and a retry converges. `UpdateDatasetDocument` runs no purge on a
  fork-profile document: it refuses one before any write (`document_dataset_update.go:280-285`).
- The sweep (at ingestor start, then every 30 s) selects fork-profile documents with ledger rows
  whose ingestion task is FAILED or STOPPED. Under the lease it re-reads that selection for the
  document, since a rerun may have completed in between, then zeroes the document's counts with
  the knowledge-base delta (`ApplyDocCounts`) and purges. Counts go first, so a failed purge leaves
  the ledger and the document stays a candidate with consistent counts. This follows the fork's
  order: mark failed first, purge at settle. Since L39 the sweep also selects every fork-profile
  document with a purge-open row (`visual_graph_purging`), whatever its task status.
- The dataset's visual-graph build holds its own lease `forkvg_<kb>`, not the documents' run leases (L40).

Open deviations, recorded rather than fixed:
- RUNNING-orphan reaping (plan N2/C3) is not implemented. A crashed run's message is redelivered
  (the lease expires after its TTL) and the redelivered run's purge, after its plan admitted the
  document, cleans up. If NATS
  exhausts MaxDeliver (16), the task stays RUNNING with a partial index, and the document is stuck
  while it stays RUNNING:
  - a rerun is refused for RUNNING;
  - a delete purges, then fails because a RUNNING task cannot be removed.
  A stop moves it to STOPPING, and the purge sweep then finalizes it to STOPPED once the crashed run's lease has
  lapsed (`sweepForkStoppingTasks`, `fork_document.go:390-417`; `FinalizeStoppingTask`,
  `internal/service/ingestion_task_service.go:1753`), after which the sweep purges the document. Without a stop,
  recovery needs an operator (task row to FAILED, after which the sweep purges) until reaping is ported. Since the lease precedes the transition for every status (plan v2.2 #2), the same
  exhaustion reaches CREATED, SCHEDULED and STOPPING deliveries that meet a held lease: each
  renew-and-return is free, but every later redelivery is counted (`MaxDeliver` 16, back-off
  5/15/30/60 s), and a crashed owner holds the lease up to its 5-minute TTL (about 8 deliveries). A
  task whose deliveries run out while its lease is held stays in that status: a re-parse
  supersedes a queued one; a STOPPING one is finalized by the purge sweep once the lease is free.
- A guard's lease loss cancels only its own purges: a caller deleting rows after renewal has
  failed for `TTL - renewEvery` does not see it. A delivery could then start once the keys expire
  (about a minute later), while the caller is still deleting. This is the same Owned()-fencing gap
  as below.
- A guard renews each document's lease separately: one Kvrocks Renew per document per minute
  (about 167 per second while a 10,000-document fork dataset is deleted). Batched renewal would
  reduce it.
- `Lock.Renew` reports only success, so a definitive loss is treated like a transient renewal
  failure. The run is cancelled at `TTL - renewEvery` after its last successful renewal, before
  the key can expire. A process stalled longer than the TTL can still complete one gateway request
  after resuming, before its renewal loop cancels it. Owned()-style fencing (plan K1/C5) would
  close that.

- Anchors:
  - `ingestion_service.go` (`handleAndExecute`: the task read and the lease before
    `TransitionTaskToRunning`; the lease-loss check in `runTask`; the sweep's start and join);
  - `fork_document.go` (`leaseForkRun`, `sweepForkPurges`, `purgeForkDocument`);
  - `forkrun/lease.go` (`RunLocks`, `HoldRunLease`), `forkrun/purge.go` (`Guard`,
    `GuardForkDocuments`, `HoldGuard`), `forkrun/sidecar.go` (no compensation after a lost lease);
  - the guard sites: `document_crud.go`, `document_parse.go`, `document_dataset_update.go`,
    `document_ingest.go` (order only), `dataset/crud.go`, `connector.go`, `file/file_delete.go`,
    `service/user_delete.go` (`guardForkDocuments`).
- Pins (each mutation-checked):
  - `TestForkRunLeaseGuardsOnlyForkDocuments`;
  - `TestForkRunLeaseHeldForTheRunAndReleased` (dropping the deferred release is caught; the
    order before `PrepareValidatedRun` is not pinned);
  - `TestForkRunLeaseDispositions` (treating a lease error as contention is caught);
  - `TestForkDeliveryLeasesBeforeTheTaskRuns` (the transition before the lease, or a lease for
    CREATED/SCHEDULED only, is caught; its "profile read fails" case pins the nack) and
    `TestForkBatchReparseKeepsAQueuedDeliveryWaiting` (a queued delivery during a batch admission
    stays SCHEDULED);
  - `TestGuardHoldsItsTargetsUnderAnEnclosingGuard` (`Holds` reading the enclosing leases is
    caught);
  - `TestLostForkLeaseLeavesTheTaskForRedelivery` (removing the lease-loss check is caught);
  - `TestIndexSkipsCompensationAfterALostLease` and its counterpart
    `TestIndexCompensatesACancelledAttempt`;
  - `TestGuardTakesEveryLeaseOrNone` (keeping leases after a refusal is caught);
  - `TestNestedGuardReusesTheEnclosingLeases` (dropping the reuse is caught);
  - `TestFileDeleteRefusesALiveForkRunBeforeTheSourceGoes` (file delete without the guard is
    caught);
  - `TestFileAndFolderDeleteRemoveForkDocumentsUnderOneGuard` (dropping either `WithGuard` is
    caught);
  - `TestForkRunLeaseRefusesDocumentRemovalFirst` and `TestDeleteDatasetRefusesALiveForkRunFirst`
    (the old purge-after-removal orders are caught);
  - `TestForkPurgeSweepPurgesFailedAndStoppedRuns` (purging completed runs is caught);
  - `TestForkPurgeSweepRechecksUnderTheLease` (dropping the re-check is caught);
  - `TestForkPurgeZeroesCountsBeforeTheLedgerGoes` (purging first is caught);
  - `TestDeleteUserPurgesForkDocumentOutput` (skipping the user-delete guard is caught).

## L25 — Vision runs as fork code inside index mode, through named adapters (Gate V slice 3/4a, 2026-10-07)

The fork's vision step (`task_executor.run_vision_sidecar`, as `task_handler.py:1023-1054` calls it)
runs unchanged in the sidecar's index mode, after the text insert, on the same `chunks` object the
insert mutated. Everything it needs is an explicit input of the index request, and every side
effect it has is replaced by a named adapter; no adapter reimplements an algorithm.

- The plan decides. Plan mode (`canonical_plan.py` `vision_admission`) computes, once per document,
  the `vision` flag and the effective settings (`vision_quantization`, `vision_sparse_mode`,
  `vision_sparse_model_id` (empty while sparse is off), `vision_retrieval_id`) from the fork's own
  `is_vision_enabled`, `vision_sparse_mode`, `vision_sparse_model_id`, `vision_quantization` over
  the effective config (`effective_vision_config`, a copy of
  `task_executor._effective_vision_parser_config`, pinned equal to it). Go uses `PlanResult.Vision`
  and never ports the predicate; index mode re-decides with the fork's functions and refuses a
  disagreement (`vision_inputs`).
- Admitted: PDF, naive/general, vision on, a `vision_retrieval_id` with at least two `@`, sparse
  mode off or `sentence_transformers` + `naver/splade-v3-distilbert`, quantization none/int8/binary,
  any `vision_token_pool`, `vision_search_stages`, `vision_adaptive_scope` (admitted 2026-10-30, see below); an
  EPUB under `vision_adaptive_scope` (region-only, 2026-10-30, see below). The step runs as the fork decides
  (`is_vision_enabled` and `_supports_vision_sidecar_indexing`); a document it does not run for has no vision refusal.
  Refused by name in the plan when it runs (`vision:model_ref`, `vision:legacy_model`, `vision:sparse_mode`,
  `vision:sparse_model`), beside the other stages that stay refused (`figure_description`,
  `llm_extras`, `parent_chunks`, `raptor`; `structure_compile` is admitted since RC-650 X3, superseding the gate-S decision of 2026-10-08; `toc` is admitted since L28, `visual_graph` since L40, artifact enrichment since
  2026-11-01). The plan's enrichment verdict is read from the raw configs, so the vision stage never absorbs it.
- Inputs. `IndexRequest.Source` (base64 PDF), `ObjectKeys` (the range's canonical objects,
  the only objects `/objects/get` serves) and `VisionModelConfig` are set together or all null
  (`validVisionFields`; Python `vision_fields`). The index request cap is its own
  (`maxIndexRequest` = base64(512 MiB) + 64 MiB + 8 MiB = 791,325,356), paired with Python
  `INDEX_MAX_INPUT`.
- The vision model config is credential-free: `{ref, llm_factory, llm_name, model_type
  "vision_retrieval", api_base, max_tokens, profile, runtime_model_name}`, resolved by
  `forkrun.VisionModelResolver` through the provider-instance tables exactly as the fork's
  `get_model_config_from_provider_instance` does (right-anchored split, bit 128, default-instance
  fallback, model extra over instance extra). A stored key is refused by name
  (`ErrVisionAPIKey`; the `api_key_payload` form `ErrVisionKeyPayload`), a legacy reference
  `ErrVisionLegacyModel`. The Python side never gets an `id`, so usage accounting stays denied.
- Adapters (Python, `canonical_index.py`): `get_vision_model_config_by_name` (answers the one ref
  from the request, adds `api_key` from the key file), `get_model_config_by_id` and
  `increase_usage_by_id` (denied), `get_vision_sparse_model` (narrowed to SPLADE),
  `cleanup_partial_document_index` (returns; Go owns cleanup), `STORAGE_IMPL.get/put` (the gateway's
  `/objects/get`/`/objects/put`), the progress recorder. The engine settings are not a vision adapter:
  since Gate SV-c `settings.DOC_ENGINE_QDRANT` is true and `settings.QDRANT` is the text sparse triple for
  the whole index call (L13), so the vision step sees the same flag as before and nothing flips per step.
- Go owns cleanup and cancellation: the gateway journal compensates the attempt (both
  collections and the objects it put); the runner's purge owns earlier ranges.
- Anchors:
  - `vision_sidecar/canonical_plan.py` (`vision_admission`, `effective_vision_config`,
    `serialize_plan_result`), `canonical_index.py` (`vision_decision`, `install_vision_adapters`,
    `Storage`, `set_engine_settings`, `INDEX_MAX_INPUT`);
  - `internal/visioncanonical/plan.go` (`VisionSettings`, `validVisionSettings`, `planEnvelope`),
    `index.go` (`VisionModelConfig`, `validVisionFields`);
  - `internal/ingestion/forkrun/runner.go` (`visionRun`, `visionAttempt`, `indexRange`),
    `visionmodel.go` (`VisionModelResolver`), `sidecar.go` (`maxIndexRequest`, `IndexLimits`);
  - `internal/ingestion/service/fork_document.go` (`forkModels.VisionConfig`).
- Pins (each mutation-checked, `slice4a_notes.md`): `test_canonical_plan.py`
  `test_vision_admitted_scope`, `test_vision_refusals_name_the_reason`, `test_other_types_follow_the_forks_vision_gate`,
  `test_vision_gate_equals_the_executors`, `test_other_stages_still_refuse_beside_vision`,
  `test_effective_config_equals_the_forks`,
  `test_plan_flag_equals_index_mode_decision`, `test_result_shape`, `test_plan_ranges_stay_inside_the_pages`;
  `test_canonical_index_vision.py` (the adapters); Go `TestValidatePlanResult`,
  `TestIndexVisionFieldsAreAllOrNone`, `TestCallIndexRequestCapBoundary`,
  `TestIndexRequestCapPairsWithThePythonCap`, `TestRunnerVisionRangesCarryTheVisionInputs`,
  `TestRunnerNonVisionRangeCarriesNoVisionFields`, `TestRunnerRefusesVisionBeforeTheLedger`,
  `TestVisionModelResolverMirrorsTheForksConfig`, `TestVisionModelResolverDefaults`,
  `TestVisionModelResolverProfilePrecedence`, `TestVisionModelResolverRefusals`,
  `TestVisionModelResolverDefaultInstanceFallback`, `TestVisionModelResolverRightAnchoredSplit`.
- Adaptive scope (2026-10-30, `audits/vision_critical_path_20261018/adaptive_scope/enumeration.md`): admitted for
  PDFs, where it changes no unit (`task_executor.py:1368` skips pages on `native_pages or flag`, and the skip set is
  intersected with `native_pages`). Pins `test_vision_admits_adaptive_scope_on_pdf`,
  `TestVisionAdmission/adaptive_scope_admitted`,
  `TestUpdateForkDatasetVisionDecision/adaptive_scope`.
- EPUB (2026-10-30, `audits/vision_critical_path_20261018/nonpdf_ingestion/design.md` with its review r1 amendments;
  record `impl.md` there). One predicate in plan, parse and index mode (`canonical.is_epub`): parser `naive`/`general`,
  `type == "doc"` (upload's `FilenameType`), an `.epub` name in any case. Admitted with any `layout_recognize` (the
  fork's EPUB branch, `naive.py:1432-1450`, never reads it) and without `figure_description` (it never calls
  `VisionFigureParser`); every other stage refusal applies. Its task is exactly the fork's non-PDF sentinel
  `(0, 100000000)` in both readers (`check_task_pages`); a PDF keeps `0 ≤ from < to ≤ 100000`. Vision as the fork
  decides: text-only without `vision_adaptive_scope` (no refusal; `vision:non_pdf` is gone), region-only with it
  (no page render, chunk pseudo-page `index + 1`, no image chunk → success with no points). Go: the type comes from
  `in.Doc.Type`; `pageUnits` (PDF, VISUAL) sets `VisionAttempt.PageUnits`, copied to `forkindex.Attempt` in
  `newGateway`. Without page units the 65,536-page span bound is waived (runner and `initVision`) and no page-unit
  id is allocated; a page-kind point is refused. Every other naive branch (docx, markdown, csv/xlsx, text, html,
  json, `.doc`) keeps `parser:<id>/<layout>`, as does VISUAL. Recorded lab gap: the fork's EPUB parser drops images
  past 128 per spine item, 8 stacked or 32 MiB raw and continues; the lab's per-range `MAX_OBJECTS` 2,048 /
  `MAX_OBJECT_BYTES` 32 MiB (and `MAX_OUTPUT` 64 MiB) fail the EPUB's only range with `object_limit` /
  `output_limit`. Pins: `test_canonical.py` `test_epub_is_admitted_on_the_forks_one_task`, `test_epub_refusals`,
  `test_pdf_pages_and_layout_stay_bounded`, `EpubParseTests`, `test_invalid_result_and_output_bounds`;
  `test_canonical_plan.py` `test_epub_*`, `test_other_types_follow_the_forks_vision_gate`,
  `test_vision_gate_equals_the_executors`; `test_canonical_index_vision.py`
  `test_epub_vision_request_is_admitted_on_the_forks_one_task`, `test_epub_vision_follows_the_adaptive_scope_flag`,
  `test_epub_region_points_carry_the_chunk_pseudo_page`, `test_epub_without_images_succeeds_with_no_points`; Go
  `TestRunnerAdmitsTheNonPDFSentinelForVision`, `TestPageUnitsFollowTheForksRenderer`,
  `TestNewGatewayCarriesPageUnits`, `TestNewValidatesTheVisionAttempt`,
  `TestVisionWithoutPageUnitsAdmitsRegionsOnTheSentinel`, `TestClassifyVisionUnitsWithoutPageUnits`.
- Recorded deviations: a changed sparse model id while sparse is off is not a settings change; fork defect
  F-V-1 (vision points are stamped available 1) is mirrored.

## L26 — The gateway admits vision by unit id; settings are recorded; one range uses the runtime (Gate V slice 2/4a, 2026-10-07)

- Admission. The gateway admits the dataset's vision collection only as the run's stamped generation name
  (`qdrant.VisionName`; g0 is `ragflow_<tenant>_<kb>_vision`; P-RC267, L107), never the legacy
  `ragflow_<tenant>_vision`. It admits the create body the
  fork's own qdrant_client sends for the dataset's quantization, the sparse patch, upserts of at
  most four points whose ids are unit ids Go computed for the range (`VisionUnits`: pages,
  regions, structural blocks, ports of the fork's id functions; a structural unit exists only for
  a page in `(FromPage, ToPage]`, as the fork builds units for rendered pages only), and objects keyed by those unit
  ids (`/objects/put`, JPEG) or by the range's canonical `ObjectKeys` (`/objects/get`, read-only).
  The attempt carries `FromPage`/`ToPage` as the fork's task does; the plan's ranges are already
  clamped to the PDF's pages by `queue_tasks`, and the runner refuses a vision range longer than
  `forkindex.MaxVisionRangePages` before any work. Page units (and that bound) exist only with
  `Attempt.PageUnits` (PDF, VISUAL); an EPUB's sentinel range has region units only (L25, EPUB).
- Unit binding. A page unit's `page_num_int` is its page. A structural unit is bound to the
  chunk, block and page its id was derived from: `page_num_int == [page]`,
  `source_chunk_ids_kwd == [chunk]` and `vision_region_chunk_id_kwd == chunk::block::page` (the
  fork's values, `task_executor.py` ~824). A region unit's `page_num_int` is its chunk's own
  first page (`Chunk.RegionPage`, from `_chunk_pages` / `_region_position_int`), with the chunk's
  own `img_id`/`display_img_id`.
- Journal. Every vision write is journalled by (collection, storage id) and every put object by
  key before it is forwarded; `Compensate` deletes journalled points from both collections and
  the objects the attempt put (not the canonical objects). A put inventories the object
  (`ForkObjectInventory`) before it stores it (`visionAttempt`), idempotent per key, so the purge
  finds it after any failure.
- Settings record. `fork_dataset_profile.vision_settings` holds the create-time snapshot of
  exactly `vision_quantization`, `vision_sparse_mode`, `vision_sparse_model_id`,
  `vision_retrieval_id` (`vision_token_pool` and `vision_global` are not compared). The gateway
  calls `VisionSettings` before every vision create and upsert, under the tenant lock
  (`ProcessSidecar.visionSettingsGate`): a collection that does not exist yet records the snapshot
  (replacing a record a failed create left); an existing collection is compared key by key
  (`VisionSettingsMismatch` names the key); an existing collection without a record is refused
  (`ErrVisionSettingsUnrecorded`), never inferred from the incoming range. The column follows the
  profile's lifecycle (`DeleteByDataset`). Gate F-f (2026-10-11): the dataset settings route
  reconciles the record with every vision-setting change under the same tenant lock, so the record
  always describes the collection (L31 "Vision write-time rules"); the lock key comes from
  `forkrun.IndexLockKey(forkrun.TenantCollection(tenant))` on both sides. Every index call, text-only
  or vision, compares the run's settings generation with the dataset's right after it took the tenant
  lock and before the gateway exists (`checkSettingsGeneration`, `ErrSettingsChanged`: "dataset vision
  settings changed during the run; re-run"); an attempt without a reader fails closed.
- Runtime lease. A range with vision holds the lab-wide Kvrocks lease `fork_vision_runtime`
  (`VisionRuntimeLease`) for its whole index call; the lab shares production's Jina runtime with
  at most one vision range in flight (operator, 2026-10-07). Order inside `ProcessSidecar.Index`,
  one cancel context: run lease (L24, taken by the caller), `fork_vision_runtime`, tenant lock
  `forkindex_<collection>`; released in reverse. The wait is bounded by `VisionWait` = `IndexBudget`
  (one holder keeps the lease for at most its index call); a timeout returns
  `ErrVisionRuntimeBusy` before any lock of the tenant, any gateway or any write. A lost vision
  lease cancels the call as a lost lease (no compensation, L24). A range with vision and no
  configured lease, or a request and attempt that disagree on vision, fails before any lock.
- Slotted locks (operator, 2026-11-08, P5 throughput; `p5_index_concurrency_design.md` v2). The
  order above is unchanged; each hold is shared or exclusive. Both locks are `forkrun.SlotLock`s:
  slot 0 is the key itself, slot i > 0 is `key#i` (i < `MaxSlots` = 8), the writer intent is
  `key#intent`. Shared holds one of the first n slots (`fork_sidecar.vision_slots` for the vision
  lease, `fork_sidecar.index_slots` for the tenant lock, both default 1); with more than one slot it
  takes no slot while the intent is held. Exclusive takes the intent, then all `MaxSlots` slots in
  ascending order, then releases the intent, whatever slot count its own process runs with. Every
  key is renewed from the moment it is taken, and one context is cancelled as a lost lease when
  any key lapses, during the acquisition too; a partial acquire releases what it took. With one
  slot, the keys and lock events are the ones above. With more, `ProcessSidecar.holdTenant` holds a
  ready collection shared (`collectionReady`: the text collection exists, its migration state is
  one row with phase `complete`, and for a vision range the vision collection exists with recorded
  settings; any read error is not ready), reads the predicate again under the hold and otherwise
  holds it exclusive. Under shared the gateway (`Gateway.Shared`) answers the fork's payload-index
  PUT locally when the live `payload_schema` already has the field with the identical schema and
  refuses every other schema step (create, sparse patch, vectors, `/state` writes) with
  `forkindex.ErrSharedSchemaMutation` (lab refusal `fork_index_shared_schema`) before the body
  check and the settings record; a call whose fork swallowed that refusal still fails
  (`Gateway.SharedRefusal`) and is compensated. Enrichment, the visual-graph build, the dataset
  settings route and `tools/golabforkindex` hold the tenant lock exclusive. Deploy: api, ingestor
  and admin restart together on one binary, and the lab tool is rebuilt with it. Pins
  (mutation-checked): `slot_lock_test.go`, `index_slots_test.go` (forkrun), `shared_test.go`
  (forkindex), `TestForkSidecarSlots`, the settings route case "a shared index call holds slot 2".
- Large-source gate (operator, 2026-11-09, P5 U2; `p5_u2_gate_design.md` v3). The source bound is
  512 MiB (`maxSource` = canonical.py `MAX_SOURCE`). A fork path that reads a source above
  `largeSource` (128 MiB) holds the lab-wide single lock `fork_large_source` (`LargeSourceLease`)
  from before the read until it drops the source: `Runner.Run` waits up to `LargeSourceWait`
  (48 h) and holds it until it returns; `EnrichmentBackfill.Queue` tries it once and holds it
  until it returns (plan, row and publish). The order is run lease, this gate, the child admission, `fork_vision_runtime`, tenant lock. A
  timeout or a held gate is `ErrLargeSourceBusy` before any read or fork-output write; a backfill
  leaves its marker uncounted for it (`ResolveMarker`, before the exhaustion case). Both paths
  return every error through `leaseError` on the gate's context, so a lost gate is a lost lease,
  never a user stop. Without a configured gate, `Run` fails a large document before the read and
  `Queue` returns `ErrLargeSourceBusy` (marker left).
  Pins (mutation-checked): `large_source_test.go` (forkrun).
- Look-ahead canonical slots (operator, 2026-11-09, P5; `p5_range_parallel_design.md` v3). A
  document's canonical calls may run ahead of its index, which stays strictly in range order under
  the run context (Steps, `CompleteRange`, counts and the metadata fold unchanged). The window is
  tied to the index position n: canonical(n) runs without a slot when the index needs it; ranges
  n+1 … n+K-1 start only with a slot of the lab-wide `forkrun.SlotLock`
  `fork_canonical_lookahead` (`CanonicalLookaheadLease`, `fork_sidecar.canonical_lookahead_slots`
  C slots, `fork_sidecar.canonical_parallel` K; defaults K 1, C 0 = the sequential run),
  tried once without waiting; any try error is no look-ahead now, logged, never a failure. Every
  canonical runs under a pool context; the first error that is not a pool-caused cancellation is
  the origin, cancels the pool, and is returned (`rangeError`); a call records its error before
  it releases its slot. A running index finishes; every index is admitted under the look-ahead's
  lock right before it starts (`lookahead.admit`), so none starts after the origin; every child is
  reaped and every slot released before `Run` returns. Slot tries run outside that lock, one at a
  time per run, and a range is started only if it is still unstarted and the run still live. The
  slot is a budget: the call never runs under the slot's held context; a lapse of the slot itself
  (pool still live) is logged. The order is run lease, large-source gate, then [for a look-ahead
  call: the budget grant, then a look-ahead slot], then the child admission, then
  `fork_vision_runtime` and the tenant lock: a slot is held only around one canonical call (the
  child and its object writes), never while a Kvrocks lock is acquired (the process-local child
  admission is taken under it, as a tryOnce take that never waits), and index locks are never taken under a slot. A plan whose ranges share a page or a
  start page, no lock, K 1 or C 0 run today's loop with no look-ahead at all; a source under the
  large-source gate gets the look-ahead, the admission deciding per child. Pins (mutation-checked): `lookahead_test.go` (forkrun),
  `TestForkSidecarCanonicalLookahead` (config).
  Child budget (2026-11-10, `p5_lookahead_gpu_bound_design.md` v3): every fork run enters the
  ingestor's `forkrun.ChildBudget` (`fork_sidecar.canonical_lookahead_children` B, default 5; nil =
  no look-ahead) and leaves it only after `ahead.stop()` reaped every child; a look-ahead call
  starts only while runs + calls in flight + 1 ≤ B (asked before its slot, every grant left exactly
  once), a run entering over B cancels the newest uncancelled look-ahead (`errPreempted`, rerun as
  the head; a cancelled call counts until it returned), and `take` adopts the call it waits on,
  which no entry can cancel. The budget's mutex is a lock-order leaf (`a.mu` → budget, never the
  reverse; only counters, the list and non-blocking cancels under it). Pins (mutation-checked):
  `budget_test.go` (forkrun).
- Child admission (operator, 2026-11-12, P5 U2, `p5_u2_fewer_workers_design.md` v3.2; it replaces
  the child exclusion of 2026-11-11). Every sidecar child of the ingestor is admitted against the
  cgroup it runs in: `memsignal.go` reads L = `memory.max`, U = the non-reclaimable `memory.stat`
  keys present (anon, shmem, kernel_stack, pagetables, percpu, sock, slab_unreclaimable, vmalloc),
  `/tmp` by statfs, `pids.current` and `memory.events` oom_kill; the fork runner refuses to start
  without a cgroup limit ("max") or without `fork_sidecar.child_sample_interval` (required, no
  code default). The ingestor's one `ProcessSidecar` carries one process-local
  `forkrun.ChildAdmission` (`admission.go`, required: nil fails every call and every run with
  `errNoChildExclusion`, never a no-op). Every spawn entry (`Plan`, `Canonical`, `Index`, `Enrich`,
  `VisualGraph`) takes it at its entry before any Kvrocks lease and holds its reservation until
  the child returned; the child runs under a per-call `visioncanonical.Command.Supervise` hook
  (`runProcess` splits `Start`/`Wait`; `Started(pid)`, `Reaped(state)`) whose supervisor
  (`supervisor.go`) samples the child's process group (`pgid == pid`: Σ VmRSS, Σ VmHWM, threads,
  the landed Docling bytes) on the cadence; the tree peak max(rusage, Σ VmHWM) of a child that
  exited 0 is the completed observation of its kind at the document-level n (plan and canonical:
  the base64 source; index: that plus `maxResult`; enrich and VG: the request). The record
  (`record.go`) per kind is two dominance-pruned staircases: est(n) = max(upper(n), lower(n)) for
  n ≤ n_max, cold above, never an extrapolation (R3). A cold take (no estimate, or an estimate
  that fails R4) is exclusive from `Admit` to release: pending, it blocks new takes, the
  reservations in flight drain, it runs before queued warm takes; a cancelled pending take clears
  that at once. A warm take reserves est + parentBytes (canonical 3.75 × its request, the others
  1 ×) + tmpBytes (the Docling copy, 0.75 × the base64 source) and waits FIFO while Σ
  remaining reservations (an in-flight tree's live RSS and landed bytes reduce its own) + res >
  min(L − U, the host's `MemAvailable` of `/proc/meminfo`, which the container reads as the host's;
  operator 2026-11-12 after a global OOM killed a child at a third of the cgroup limit) or /tmp is
  short (host pressure in the idle state is foreign: the head waits on the clock, never runs cold;
  R4 stays against L alone); a look-ahead call is a tryOnce take (never waits: cold, a wait take queued or
  no fit is `errNoHeadroom`, counted `no_headroom`, rerun as the head). Wakes: a release, a cancel,
  `Run` returning (the GC step first when a take is queued), the wake clock (`LockRenewEvery`).
  Idle (nothing in flight, the head does not fit): the GC step, the head, else the first later
  waiter that fits, else the release step (the youngest waiters drop their payloads: the run's
  source holder and the entry's own request copy, restored at admission before the spawn; never
  the head), then a foreign task resident (`pids.current` above the process's threads) → the head
  waits on the clock with a Warn per tick, none → the head runs cold. Nothing is Nacked and nothing
  is refused on a prediction: the one permanent refusal, `ErrChildTooLarge`, is evidence at this
  exact n (a refusal observation: a cold child killed by the OOM killer with nothing else known
  resident and no foreign task at its last sample; or a completed observation whose peak no longer
  fits with today's parentBytes + tmpBytes + floor, floor = the runtime's live bytes minus the
  other takes' known payloads), checked at every entry and, for a run's canonical and index kinds,
  before the purge; a kill rolls the record back at n ≥ n_killed. `Runner.Run` takes no exclusive
  (the large-source gate stays: one large Go payload at a time); a large document gets the
  look-ahead. Mappings: a run FAILED with the text and `ResolveMarker` counts it; `ClassifyEnrichment`
  → `EnrichmentRefused` ("admission: …", never re-queued); `VisualGraph` → `failed`; a stop or a lost
  lease in a wait is as before (`context.Canceled`, `errLeaseLost` alone, `errPreempted` in the
  chain; VG `shutdown` / `lease_lost`). The lock order is run lease → large-source gate → [budget
  grant, look-ahead slot] → child admission (cold: exclusive; warm: a reservation; a queued take
  holds none of the leases below) → `fork_vision_runtime` → tenant lock; the enrichment row lease
  and the `forkvg_<kb>` build lease are the callers' contexts, taken before the admission. Not
  reached: `--fork-abstain` (another process in the cgroup, seen through U) and the API's pools
  (another container). A zombie is never foreign (the foreign count is the live processes of
  `/proc` outside this process and the child's group); a kill is a refusal observation only when
  the cgroup's own `memory.events` oom count rose (a global OOM raises oom_kill alone) and the take's
  n identifies the document (a text index presents the chunk cap: never a refusal). Pins (each
  mutation-checked in the implementer's record; the design's section 7 cells plus the review
  round's interleaving pins): `memsignal_test.go`, `record_test.go`, `supervisor_test.go`,
  `admission_test.go`, `admission_entries_test.go` (forkrun), `supervise_test.go`
  (visioncanonical), `TestForkSidecarChildSampleInterval` (config).
- Named refusals (D-1). The sidecar's `failure_code` reduces every failure to class and module
  by design (no fork exception text crosses the boundary), so Go names the reason itself. The
  gateway keeps its first admission refusal (403, 405, 413, 404; never 409, 500 or 502) as
  `forkindex.Refusal` (`Gateway.Refusal()`). A backend failure inside the vision settings gate
  (Qdrant, the record read or write, a cancelled or timed out context) is not a refusal: it is
  served as 502 and never recorded. Only `forkindex.Verdict` errors (`VisionSettingsMismatch`,
  `ErrVisionSettingsUnrecorded`) keep their chain in the refusal, reachable with `errors.As`; any
  other error is recorded as text, so no `context.Canceled` chain reaches the ingestor (it would
  read it as a user stop). Reasons are capped at 256 bytes; a refusal names only Go-owned ids
  (the mapped unit, never the sidecar-supplied payload id), setting names and values, never
  document text. When the index call fails after a refusal, `ProcessSidecar.Index` returns
  `<sidecar failure> (after gateway refusal: gateway refused: <reason>)`: the refusal is context,
  not a proven cause (the fork swallows some refusals), and both stay reachable with
  `errors.As`. The text reaches the ingestor's `Task ... failed` log and the pipeline log's
  `Task failed: ...` text; the refusal is also logged at warn. A lost lease is not rewritten.
  After the vision lease and before the tenant collection lock, `earlySettingsCheck` compares an
  existing collection's recorded settings with the range's and fails the range with the named
  `VisionSettingsMismatch` before any write or render; it records nothing and leaves a missing
  collection, an unreachable Qdrant, an unreadable record and an unrecorded collection to the
  gateway check, which stays.
  A backend failure inside a gateway check (502) is not a refusal and keeps no error chain, but
  its text is kept (first one, capped) and appended to the Index error as
  `(after gateway backend failure: <text>)` and logged at warn, so it reaches the task log
  (review_d1_fix.md R2-1). Pin: `TestGatewayServesSettingsBackendFailuresAsFailures`,
  `TestIndexServesSettingsBackendFailuresAsFailures`.
- Anchors:
  - `internal/ingestion/forkindex/visiongateway.go`, `gateway.go` (`Attempt`, `ChunkFromRow`,
    `Compensate` in `state.go`);
  - `internal/ingestion/forkrun/sidecar.go` (`Index`, `newGateway`, `visionSettingsGate`,
    `VisionRuntimeLease`, `VisionWait`, `ErrVisionRuntimeBusy`), `runner.go` (`VisionAttempt`,
    `visionAttempt`), `store.go` (`GetObject`, `VisionSettings`, `RecordVisionSettings`);
  - `internal/entity/fork_profile.go` (`VisionSettings`), `internal/dao/fork_profile.go`
    (`GetVisionSettings`, `SetVisionSettings`); migration is the ordinary AutoMigrate of
    `ForkDatasetProfile`;
  - `internal/ingestion/service/fork_document.go` (`VisionLock`, `CollectionLock`, the slot counts);
  - `internal/ingestion/forkrun/slot_lock.go` (`SlotLock`, `MaxSlots`), `forkindex/gateway.go`
    (`Shared`, `answerEnsure`, `ErrSharedSchemaMutation`).
- Pins (each mutation-checked): the slice-2 gateway pins (`slice2_notes.md`: create bodies, upsert
  checks, put/get, journal and compensation, `TestVisionSettingsGateCreateAndUpsert`);
  `TestVisionLeaseOrderIsRunVisionTenant`, `TestVisionRuntimeExcludesTwoTenants`,
  `TestLostVisionLeaseStopsTheRange`, `TestIndexRefusesWhatItCannotRunSafely`,
  `TestVisionSettingsGate`, `TestNewGatewayWiresTheVisionRoutes`, `TestVisionAttemptRoutes`,
  `TestForkProfileVisionSettingsRecord`, `TestForkProfileMigrationAddsTheVisionSettingsColumn`;
  unit binding: `TestVisionUpsertChecks` (structural and region page/chunk/region-id refusals),
  `TestVisionObjectPut` (out-of-range structural key), `TestClassifyVisionUnitsFiltersStructuralPagesToTheRange`,
  `TestExpectedVisionUnitsMatchForkFixture` (fixture filters structural pages to the range),
  `TestChunkFromRow` (`RegionPage`); named refusals: `TestGatewayKeepsItsFirstRefusal`,
  `TestIndexNamesTheGatewayRefusal`, `TestIndexRefusesChangedVisionSettingsBeforeAnyCall`
  (`d1_fix_notes.md`).
- Recorded deviations: the lab refuses a settings change the fork accepts silently
  (`qdrant_conn.py:1032-1071`); a vision range waits for the lease while holding the run lease
  (up to `VisionWait`), and several waiters can starve one another (the lock is unfair), failing
  the starved range before any write; the recording harness is outside the lease and runs only
  while no lab vision range is in flight (operator rule).

## L27 — Purge, dataset delete, user delete and status toggle cover vision (Gate V slice 4b, 2026-10-07)

The single fork purge (L24) also removes a document's vision output: it reads the `img_id` and
`display_img_id` refs of the document's points in the per-dataset collection (named by
`qdrant.VisionName` at the dataset's current generation and at each generation of the document's ledger and
enrichment rows since P-RC267 U9; g0 is
`ragflow_<tenant>_<kb>_vision`, L107) and the legacy `ragflow_<tenant>_vision`, removes those objects
with the inventoried ones, deletes the text rows, then the vision points (per-dataset by scope,
legacy by `doc_id` alone, a superset of the fork's kb-filtered try plus kb-less retry), each delete
verified by read-back, metadata, and the ledger last. A survivor fails the purge, so the ledger
stays and the purge retries. Dataset delete and admin user delete drop every vision collection
each dataset owns, of any generation, by a listing after the row transaction (P-RC267 U6/D7, L107), and
delete its legacy points by `kb_id` (as the fork; legacy points without
`kb_id` survive); the shared legacy collection is never dropped. The document status toggle
writes `available_int` on the document's vision points (per-dataset and legacy, payload only,
waited) after the text update, inside the fork's `chunk_num > 0` guard on the batch path and
unconditionally on the single-document path. Vision never changes `chunk_num`/`token_num`. Admin
user delete also drops the vision of fork-profile datasets the user created in other tenants.
The same purge also detaches the document from derived rows, and dataset delete and admin user delete retire the
dataset's visual graph (L39).

- Recorded deviation (fork defect F-V-2): the fork's `update_vision_doc_availability` swallows
  every error and its equal-status early return then answers the retry; the lab reports the error
  (batch path: per-document "Vision availability update failed", partial-failure code; single path:
  returned) and reverts the SQL status and the text and vision availability written so far
  (`revertStatusToggle`), so the retry re-applies every store. The toggle's status event commits with the
  status (RC-649 U7c, `EnqueueTx`, `OnlyIfScheduled`). A reverted toggle's restore commits the previous
  status's event in the same tx; when that tx fails, an autocommit fallback restores the status and a
  best-effort event follows the store restores (`REVERT-EVENT-FAILED`). Every restore step has its own
  `statusRevertTimeout` bound. The enterprise status restore writes `document.status` and must enqueue its
  status events with `EnqueueTx` in that transaction; `PublishEnabled`/`PublishDisabled` are gone
  (RC-649 U7c). Every revert branch (batch text failure, nil
  engine, vision failure; single text and vision failure) uses that one function. It runs on
  `context.WithoutCancel`, each step bounded, so a cancelled request still restores, and a failed
  restore is part of the returned or per-document error. The SQL restore is
  `UPDATE ... WHERE id = ? AND status = <value this request wrote>`: when a concurrent toggle
  changed the status, that value stands and the text and vision availability are not restored. The
  store writes of two concurrent toggles are not serialized (no per-document lock, same as the
  fork), so opposite toggles that both fail can still leave the stores disagreeing with SQL.
- Recorded deviation (single-document path, outside the fork seam): a text-store failure now
  reverts the SQL status for every dataset, fork-profile or not; before, the status stayed changed
  and a retry of the same request was a no-op. The revert re-writes the previous text availability
  (`textWritten=true`) because `updateDocumentChunkAvailability` writes 1,000-id batches
  sequentially and earlier batches may already carry the new value; the batch path does the same.
  A rebase must keep this revert.
- Anchors: `internal/engine/qdrant/vision_lifecycle.go`; `internal/ingestion/forkrun/purge.go`
  (`EnginePurger`, `DropDatasetVisionCollections` (every owned generation, after the row transaction; P-RC267 U6,
  L107), `SetVisionDocAvailability`); `internal/service/dataset/crud.go`
  (`deleteDataset`); `internal/service/user_delete.go` (`preStageExternal` `:229`, legacy-vision loop `:234-240`, `dropDatasetVisionAfterDelete` `:684`); `internal/service/document/`
  (`document_dataset_update.go`, `document_parse.go`).
- Pins: `TestDeleteVisionDocumentPointsCoversBothCollections`,
  `TestDeleteVisionDocumentPointsFailsWhenPointsRemain`,
  `TestDeleteLegacyDocumentPointsIsDocScopedAndLegacyOnly`,
  `TestDeleteLegacyDocumentPointsFailsWhenPointsRemain`,
  `TestDeleteLegacyDatasetPointsKeepsTheSharedCollectionAndOtherDatasets`,
  `TestVisionDocumentImageIDsReadsBothCollections`, `TestDropDatasetVisionCollections`,
  `TestDropDatasetVisionCollectionsOnLabQdrant`,
  `TestSetVisionDocAvailabilityBothDirections`, `TestSetVisionDocAvailabilityWritesPayloadOnly`,
  `TestSetVisionDocAvailabilityPropagatesFailure`, `TestPurgeDocumentRemovesVisionPointsAndImages`,
  `TestPurgeDocumentVisionFailuresKeepTheLedger`, `TestPurgerTakesTheVisionStoreFromTheEngine`,
  `TestVisionAvailabilityAndDropGateOnForkProfileAndStore`, `TestVisionLifecycleNeverTouchesDocumentCounts`,
  `TestDocumentStatusToggleMirrorsToVisionPoints`, `TestDocumentStatusToggleSkipsVisionForPlainDatasets`,
  `TestDocumentStatusToggleReportsVisionFailure`, `TestDocumentStatusToggleRetryAfterVisionRecovery`,
  `TestDocumentStatusToggleSkipsVisionForEmptyDocuments`, `TestUpdateDocumentStatusOnly`,
  `TestDocumentStatusTogglePartialVisionFailureRestoresTheWrittenCollection`,
  `TestDocumentStatusToggleRevertSurvivesACancelledRequest`,
  `TestDocumentStatusToggleRevertReportsAFailedStatusRestore`,
  `TestDocumentStatusToggleRevertKeepsAConcurrentToggle`, `TestDocumentStatusToggleRestoresOnTextFailure`,
  `TestDeleteDatasetDropsVisionData`,
  `TestDeleteDatasetWithoutForkProfileListsAndDropsAfterTheCommit`, `TestDeleteDatasetsReportsVisionDropFailures`,
  `TestDeleteUserDropsOwnedDatasetVision`.

## L28 — The TOC step runs as fork code in index mode, through named adapters; one id-verified TOC point per range (Gate T slice T-b, 2026-10-07)

Operator decisions 2026-10-07: the fork's TOC build is part of the non-vision text path that L11 and
L4 already put in the sidecar; the cloud chat model may be wired but is never called to build a TOC
for tests; parity gaps are closed (the invariant-170 re-vendor, the Go-side LLM cache). Plan:
`docs/develop/audits/go_toc_20261007/gate_t_plan_v3.md` (amendments v3 to v3.3).

- **Scope.** PDFs whose `parser_id.lower() == "naive"` with a truthy `parser_config.toc_extraction`
  (the fork's predicate, `task_handler.py:1003`, decided by the plan and again by index mode, which
  refuses a disagreement with `chat_model_config`, `toc_inputs`). Go stores a naive
  dataset's documents as `general`, so the lab sends the fork the legacy id of a builtin alias
  (`forkParserID` in `internal/ingestion/forkrun/runner.go`, from `entity.LegacyParserID`) in the plan
  request's `doc.parser_id` and `chunking_config.parser_id` and in every canonical task; Go-stored
  `general` rows therefore get the TOC. The stored row is never rewritten. Admitted beside vision. RAPTOR, GraphRAG, figure
  description, LLM extras, parent chunks and structure compile stay
  refused (artifact enrichment runs as the enrichment follow-up since 2026-11-01, the visual graph as the dataset build
  since L40). `toc_enhance` (the read side) is not part of this invariant.
- **Ranges are `queue_tasks`'.** `toc_extraction` maximises the task page size, but the fork still
  queues one task per `parser_config.pages` entry and each task builds its own TOC chunk; the plan
  emits exactly those ranges (Go never computes ranges, L20) and no `toc` refusal.
- **Index mode.** `index()` loads `task_handler` and `post_processor` with the other fork modules
  and runs the fork's own `TaskHandler._build_toc` in a thread right after embedding on the same
  `chunks` list the text insert mutates, awaits it through `_process_toc_thread` after the text insert
  and the vision step, and inserts a returned chunk with the vendored
  `PostProcessor.insert_toc_chunk` (checkpoint appended, credit `toc` +1 chunk, 0 tokens). Nothing of
  the algorithm is ported. Failure semantics are the fork's: one failed batch gives a partial TOC; all
  batches failed, a levels call that returns `**ERROR**` text, or an empty answer give no TOC and a
  successful range; an escaping exception (an unresolvable or denied chat model, a denied side effect,
  the empty `page_num_int` sort `IndexError`) fails the range after the insert and the vision step. The
  TOC thread cannot be cancelled and `asyncio.run` joins the default executor, so a failed insert is
  reported only when the whole TOC build has finished (every batch, then the levels call); those chat
  calls and their cache writes go out after the insert has already failed, where the fork's handler
  returns at once and leaves the thread to finish in the background. Bound: a call tries
  `LLM_MAX_RETRIES + 1` = 6 times at `LLM_TIMEOUT_SECONDS` = 600 s with at most 77.5 s of back-off in all (about
  3 678 s), `gen_json` makes one such call per answer and a second only when the first parsed to
  nothing, the batches run concurrently and the levels call follows; one call per phase is about
  7 355 s (2.04 h), inside Go's `IndexBudget` of 3 h 1 min for the whole index call. Only the
  theoretical worst case (a second call in each phase, about 4.1 h) exceeds it; then Go's deadline kills
  the sidecar process and the range fails and is compensated, which also stops the chat calls the
  fork would leave running. The fork's `process_table_parser_metadata` (between the vision step and the
  TOC await) is omitted on purpose: it returns at once unless `parser_id` is `table`, and the TOC is
  built only for `naive`.
- **Named adapters** (Python, `canonical_index.py`): `resolve_model_config` patched in `task_handler`'s
  namespace to answer the request's credential-free `chat_model_config` (`install_chat_resolver`; every
  other lookup denies), `LLMBundle` through the existing constructor boundary of `install_adapters`,
  `get_llm_cache`/`set_llm_cache` replaced at the function boundary by the adapters of the Go cache
  route (`install_chat_adapters`, T-a), `TaskService.get_by_id` (the checkpoint read) and
  `DocumentService.credit_task_chunks` (`CreditLedger`, phase `toc` only). The chat key is the separate
  secret `/run/secrets/chat-model-api-key`, read only in cloud mode; stub mode sends a placeholder.
  `fork_sidecar.chat_model` is `stub` by default (`chat_stub_url`); `cloud` needs an explicit setting
  and a non-empty key file in the ingestor's container, and Go refuses the document before the ledger
  otherwise. The LLM cache is Go's (Kvrocks, key `xxh64(llm_name + system + user + gen_conf)`, 24 h TTL,
  namespaced `forkllm:stub:`/`forkllm:cloud:`, shared across tenants as in production); a model's error
  answer is cached too (fork defect F-T-3). The tokenizer's title filter runs under `isolate()`, and
  importing the two modules adds no process, both pinned.
- **Gateway admission** (`forkindex/toc.go`). For every canonical text point it admits, in an attempt
  with a chat model, the gateway records one 32-byte sha256 digest of a canonical serialisation of the
  payload without the five overridden fields (and without `source_region_provenance`, which lives on the
  fork's in-memory row only and never on a stored text point, so the digest excludes it on both sides)
  plus all its vectors but `sparse` (exact float bytes; sparse indices and values of `text_lexical`). Gate SV-d
  (2026-10-11): the fork re-encodes the TOC row's text sparse vector from its own content
  (`task_handler.py:1341`, invariant 171), so the TOC point's `sparse` is admitted by shape only:
  `{indices, values}`, non-empty, one length, indices integers in [0, 2**32) strictly ascending, values
  finite and at least the encoder's minimum weight `1 + log1p(1)` = 1.6931471805599454
  (`TokenSparseEmbeddingModel._encode_text`; pinned against the smallest weight in `fork_toc_upserts.json`).
  The gateway does not re-encode (L13); exact equality to the encoder is pinned by the sidecar
  (`test_canonical_index_toc.py` `assert_sparse_reencoded`) and the vector oracle. It is not compared with the
  source row's `sparse`: a correct re-encoding can equal it (the same token multiset; a row whose sparse
  source text is its inherited `question_kwd`), so equality would refuse correct TOCs and inequality would
  prove nothing (plan v2.1 item 4's "not equal" clause withdrawn after the SV-c/d review;
  `TestTOCSparseIsAdmittedByShapeEvenWhenEqualToItsSourceRows`). The gateway bounds the TOC point to
  the attempt's own canonical rows; it does not repeat the fork's sort, and the fork's choice of the
  sorted-last row is proven by Gate T acceptance 2 (the stub oracle replay compares the TOC point exactly) and the sidecar test `test_canonical_index_toc.py` on the vendored `_build_toc`, not by the gateway and not by `fork_toc_upserts.json` (a capture of the lab's own vendored client).
  It admits exactly one distinct TOC id: `id == xxh64((content + doc_id).encode("utf-8",
  "surrogatepass"))` (JSON strings keep lone surrogates as WTF-8, so the port is pinned against ids
  the fork computed, a lone-surrogate title included), `toc_kwd == "toc"`, `available_int == 0`,
  `page_num_int == [100000000]`, the same digest (the five overrides and `sparse` removed) as one of the
  attempt's admitted canonical points, a `sparse` vector of the encoder's shape, content a nonempty JSON list of `{level, title}` entries whose optional
  `ids` are canonical ids of the attempt. The TOC point carries no `source_region_provenance`: the fork
  builds the TOC from a snapshot taken before the vision step stamps the chunks, so a TOC point carrying it
  is refused (`forkindex/toc.go:384-387`, F-T-2; corrected in U0, 2026-12-08). A byte-identical re-upsert of the admitted point (the fork's insert
  retries) is admitted without limit; a different second id is refused. The evidence of a request (digests,
  region stamps, the admitted TOC id) is committed only when the whole request body is admitted. Refusals
  are named (D-1) and the point is journalled like every admitted write.
- **Result and counts.** The index result gains `toc` `{id, chunk_num, token_num}` (always `1` and `0`)
  beside a `credit` with the same totals, neither without the other and neither for a request without a
  chat model. `chunk_count` and `accounting` stay the canonical rows'. `ProcessSidecar.Index` requires
  `toc.id` to be the one TOC point its gateway admitted (both absent, or the same id; else
  `ErrTOCMismatch`, compensated) and the runner adds +1 chunk and 0 tokens per range that has one to the
  document's absolute counts (L16, L19); redelivery neither doubles nor loses them.
- **Lifecycle.** The TOC chunk is a text point of its document: purge, rerun and delete (L23, L24)
  remove it with the document's rows (the delete is keyed by `doc_id` alone, no availability or TOC
  clause). The status toggle writes `available_int` on every non-compiled row except a TOC row
  (non-blank `toc_kwd`), which keeps the 0 it was created at through a disable and a re-enable, as the fork's
  `DOCUMENT_TOGGLE_EXCLUDED_FIELDS` rule does (`TestDocumentStatusToggleLeavesTheTOCRowAlone`; corrected in U0,
  2026-12-08: the earlier "left at 1, F-T-1 mirrored" no longer holds).
- **Recorded deviations.** An unresolvable chat model (legacy reference, key payload, missing model) fails
  the document before the ledger (a joined tenant's provider resolves since P-PARSERS T2 U11, through
  `UserTenantDAO.IsJoinedTenant`, as the fork's `get_joined_tenants_by_user_id` does), where the fork fails after the insert
  and the vision step. Cache: Go-owned and namespaced by chat mode, the lab starts cold per mode. The fork's
  defects F-T-1, F-T-2 (the vision-stamp race of the copied row) and F-T-3 are listed in
  `docs/develop/audits/fork_defects_for_production.md` and were mirrored, not fixed. U0 (2026-12-08): F-T-1 no
  longer shows (the toggle leaves the TOC row alone, Lifecycle above). U14 (2026-12-09): F-T-2 no longer shows
  either. The vendored fork hands the TOC thread a snapshot of the rows taken before the insert and the vision
  step (vendored `task_executor_refactor/task_handler.py:1090-1093`, `[dict(c) for c in chunks]`), and index mode
  does the same (`canonical_index.py:930`), so the stamp the vision step adds to the original rows never reaches
  the TOC copy; the gateway refuses a stamped TOC point (`forkindex/toc.go:383-387`,
  `TestTOCWithTheVisionStampIsRefused`). Coverage gap: `TestRefusedBodiesLeaveNoTOCEvidence` pins that a refused
  body leaves no canonical digest and no admitted TOC id; no pin covers the region stamps of a refused body.
- **Anchors:** `vision_sidecar/canonical_index.py` (`index`, `install_chat_resolver`,
  `install_chat_adapters`, `CreditLedger`, `serialize_index_result`), `canonical_bootstrap.py`
  (`load_index_modules`), `canonical_plan.py` (`admission`); `internal/ingestion/forkindex/toc.go`,
  `strict.go` (`surrogateString`), `gateway.go` (`checkUpsert`); `internal/visioncanonical/index.go`
  (`IndexTOC`, `validateTOC`); `internal/ingestion/forkrun/sidecar.go` (`checkTOCResult`), `runner.go`.
- **Pins** (each mutation-checked, `go_toc_20261007/slice_tb_notes.md`): `test_canonical_plan.py`
  `test_toc_is_admitted_and_ranges_are_what_queue_tasks_queues`, `test_toc_flag_is_the_forks_predicate`;
  `test_canonical_index_toc.py` (`TocFlowTests`, `TocResultTests`, and on the real fork step
  `LabTocTests`, `TocOracleFixtureTests`); fixtures `testdata/toc_cases.json` (ids from the
  vendored `_build_toc`, `harness/gen_toc_cases.py`), `fork_toc_upserts.json` (the fork's own upsert
  bodies) and `go_toc_index_result.json`; Go `TestTOCChunkIDMatchesTheFork`,
  `TestStrictJSONKeepsLoneSurrogatesAndNothingElseChanges`, `TestTOCPointIsAdmittedOnceAndReUpsertsAreIdentical`,
  `TestTOCPointRefusals`, `TestTOCPointMustEqualAnAdmittedCanonicalRow`,
  `TestTOCPointIsRefusedWithoutAChatModel`, `TestTOCPointMatchesAnyOfManyAdmittedCopies`,
  `TestRefusedBodiesLeaveNoTOCEvidence` (TOC and digest evidence; no pin covers region stamps of a refused body:
  coverage gap, U0 2026-12-08), `TestTOCWithTheVisionStampIsRefused`, `TestTOCPointWithALoneSurrogateTitle`,
  `TestTOCSparseIsAdmittedByShapeEvenWhenEqualToItsSourceRows` (SV-d; `TestTOCPointRefusals` `sparse *` cases),
  `TestGatewayAdmitsTheForksOwnTOCUpserts`, `TestGatewayRefusesEditedForkTOCUpserts`,
  `TestValidateIndexResultTOC`, `TestValidateIndexResultCredit`,
  `TestValidateIndexResultAcceptsTheSidecarsTOCResult`, `TestIndexChecksTheResultsTOCAgainstTheAdmittedPoint`,
  `TestRunnerCountsTheTOCChunkOfEachRangeThatHasOne`, `TestRunnerAdmitsTOCWhenThePlanRefusesNothing`,
  `TestForkRedeliveryAfterCountsDoesNotDoubleCount`, `TestPurgeDocumentCoversTheTOCPoint`,
  `TestDeleteChunksByDocumentCoversTheUnavailableTOCPoint`,
  `TestDocumentStatusToggleLeavesTheTOCRowAlone`.
- **Parser-id translation (T-c-2, 2026-10-08).** The single alias table is
  `entity.BuiltinParserAliases()` (`internal/entity/dataset.go`, `{"naive": "general"}`);
  `pipeline.builtinAliases()` (`internal/ingestion/pipeline/builtin_registry.go`, an upstream file) must
  return it. A conflict resolution that restores upstream's inline map, or an upstream second alias there,
  leaves the table stale; `TestBuiltinAliasesAreTheEntityTable` fails on that. Anchors: `entity.BuiltinParserAliases`,
  `entity.LegacyParserID`, `forkrun.forkParserID` (all three fork-bound sites). Pins:
  `TestForkSeesTheLegacyParserIDOfABuiltinAlias`, `entity.TestLegacyParserIDInvertsTheAliasTable`,
  `entity.TestBuiltinParserAliasesAreOneToOne`, `TestBuiltinAliasesAreTheEntityTable`, and the Python
  predicate documentation `test_toc_follows_the_forks_naive_predicate_on_the_parser_id_it_is_sent`
  (it survives a revert of the Go fix; the Go pin is the regression pin). Oracle seeds use
  `harness/make_spec.py --parser-id naive`.
- **On a rebase / vendor refresh:** the vendored `task_handler.py` (`_build_toc`, the await at the end
  of the insert), `post_processor.py` (`insert_toc_chunk`), `rag/prompts/generator.py` and
  `chunk_service.insert_chunks` are the oracle; re-run `harness/gen_toc_cases.py` and the lab suite.
  If the fork changes the five overridden fields, the TOC id or the copy source, change
  `toc.go` and its fixtures in the same commit.

## L29 — Dataset access follows the fork's rule (lab fix of upstream Go, 2026-10-08)

Since WP17 U4 the lab takes the tag's access model (`internal/permission`) with the lab's M3 check, and the fork
routes reach it through `forkquery.DatasetReadable` (the v1.1.0, M3 and Callers bullets below). History (until
U4): `KnowledgebaseDAO.Accessible` (`internal/dao/kb.go`, deleted in U4) granted a non-owner a `team` dataset only
through a valid `normal` membership of a valid tenant — the predicate of `TenantDAO.GetJoinedTenantsByUserID` and
of the fork's `KnowledgebaseService.accessible` (`get_joined_tenants_by_user_id`: role `normal`, both statuses).
Upstream checked only the membership status, so an invitation not yet accepted (`role invite`), a non-`normal`
role or a disabled tenant granted access through every caller (search, chat, document list/preview/artifacts,
connectors, ingest, …). Until rc2, `GetKBByIDAndUserID` / `GetKBByNameAndUserID` answered through `Accessible`, as
the fork's `get_kb_by_id` / `get_kb_by_name` do; upstream joined `user_tenant` without status, role, dataset
status or permission, exposing a tenant's private (`me`) datasets to its members.

- Until rc2 (history; the call sites below now go through `internal/permission`, see the superseded bullet):
  one rule, one place: `UserTenantDAO.IsJoinedTenant` (`internal/dao/user_tenant.go`). It is used by `Accessible`,
  the dataset update lock (`DatasetService.lockAccessibleDatasetForUpdate`, `internal/service/dataset/update.go`),
  connector access (`ConnectorService.canAccessConnector`) and chat-channel access (`ChatChannelService.accessible`) —
  the fork's `connector_service.py:139-160` and `chat_channel_service.py:69-90` use `get_joined_tenants_by_user_id`
  too — plus `GetJoinedTenantIDsByUserID` for the listings that show joined tenants' resources (agent list, filters
  and tags; connector sync-log list) and the model reach checks (`tenantCanReachProviderTenant`,
  `resolveModelListTenant`), where the fork uses the joined rule as well. Helpers where the fork itself filters on
  neither status nor role (memory, canvas `accessible`, search/dialog/session listings) keep their status-only rule;
  they are not looser than the fork (`review_access_fix.md`, `review_access_followup.md`).
- The lookups return database errors as errors, not as a denial.
- Superseded in part by upstream v1.0.0-rc2 (D14, operator 2026-10-23: follow upstream's permissioning).
  rc2 moved every access check into `internal/permission` (#20657): a membership counts only when valid and
  not `invite`, and tenant-visible resources need role `normal` (`membershipSatisfies`, `TenantNormalMember`),
  which is the fork's role rule; lookup errors stay errors. `GetKBByIDAndUserID` / `GetKBByNameAndUserID` are
  gone; `KnowledgebaseDAO.AccessibleE` kept the fork rule for `internal/forkquery` only, until WP17 U4 (below)
  deleted it. Accepted deviation: rc2 never reads `tenant.status`, so a member of a disabled tenant keeps access
  where the fork denies it (a 25-line port into `GetMembership` and the dataset `QueryScope` was declined: 27
  upstream fixture files carry no tenant table). Upstream also narrows connectors for members to `use`/`run`
  (read/manage: owner).
- v1.1.0 (WP17 U3; PLAN §1 D8, D4): the lab takes the tag's access model; its recorded deviations, M3 and the
  fork-rule callers are U4's (the M3 and callers bullets below). Two effects on the upstream-profile routes land in
  this merge:
  - The owner of a file is its creator: `FileOwnerUserID` is the file's `user_id`, else its `created_by`, else, for a
    legacy row with neither, the requesting user when that user's id is the row's tenant id
    (`internal/service/file/access.go:20-37`), and only that user passes the owner check (`:68-70`). File delete
    checks every file of the tree that way (`checkFileTreeAccess`, `file_delete.go:44`), so a tenant owner cannot
    delete a member's file through these routes.
  - Auto-parse after a connector sync checks the dataset's `run` for every document, for the identity in the
    context (`StartParseDocuments` → `IngestDocuments`, `CheckDocumentWrite(..., OperationRun, "")`,
    `internal/service/document/document_ingest.go:61`; `internal/service/stub.go:87-98`), so a connector owner is
    refused unless the dataset grants it `run`: as the dataset's owner, or as a tenant member when the dataset has
    team permission (`internal/permission/policy.go:537-573`: the owner arm `:537-550` with M3's membership
    check, the tenant arm `:552-573`; the CE resource is only private or tenant,
    `internal/permission/database_source.go:1008-1014`).
  - D4: the dataset update takes the tag's `permission.NewDatabaseChecker` (no permission-row locks) and keeps the
    dataset row lock (`FOR UPDATE`) in `lockAccessibleDatasetForUpdate` (`internal/service/dataset/update.go:741-764`),
    at both sites (`update.go:212`, `fork_routes.go:582`).
- M3 (WP17 U4; PLAN §1 D8, §8 RV-3): the lab keeps one check on top of the tag's model. The owner of a dataset or
  document (its `user_id`, else `created_by`) has owner access only while it holds an active `TenantMember`
  membership (a valid `user_tenant` row with role owner, admin or normal) in the resource's tenant. Without one, the
  request is judged as a non-owner's: a private resource is denied, and a team resource needs that same
  membership. One predicate at two sites: the owner branch of `resolveResourceForUser` and the owner arm of the CE
  dataset listing scope (`QueryScope`, dataset read) (`internal/permission/policy.go`). So a creator who left the
  tenant loses the dataset by id, in the listing, and for every operation. A membership read error is returned,
  not taken as a denial. Other kinds (chat, search, agent, file, memory, …) follow upstream's owner rule: their
  creator keeps owner access after leaving the tenant. The canvas dependency check evaluates a canvas's dataset
  dependencies against the canvas owner (`checkDependencyLoaded`), so an agent whose creator left the tenant loses
  that creator's datasets. M3 does not remove the File grant of a dataset-linked share: `fileResource` lists the
  dataset owner in `SharedWithUserIDs`, so a creator who left keeps owner operations on other users' Files linked
  into the dataset (RC-160 items 1 and 4, operator decision open). Pins: `TestM3LeftCreatorPrivateDatasetDeniedByID`,
  `TestM3LeftCreatorTeamDatasetDeniedByID`, `TestM3LeftCreatorCannotUpdateOwnDatasets`,
  `TestM3LeftCreatorDatasetsExcludedFromQueryScope`, `TestM3LeftCreatorDocumentInOtherPrivateDatasetDenied`,
  `TestM3ByIDAndQueryScopeAgree`, `TestM3MemberCreatorKeepsOwnerAccess`, `TestM3OwnerMembershipReadErrorIsReturned`,
  `TestM3LeftCreatorDeniedUnderOwnTenantIdentity`, `TestM3CanvasDependencyOnLeftOwnerDatasetDenied`
  (`internal/permission/m3_lab_test.go`).
- Callers (WP17 U4; PLAN §1 D8, §8 RV-1, RV-2): three of the five fork-rule sites move to the tag's checker through
  one helper, `forkquery.DatasetReadable(ctx, db, kbID, userID)` (`internal/forkquery/dataset_readable.go`): the
  route's dataset check (`route.DBStore.Accessible`, used by `Shell.serve`, `Handler.Upstream` and the fork embedding
  check `service/dataset/fork_embedding_check.go`) and the delegation recheck (`Registry.Recheck`). The helper binds
  its own user argument, reads the row by the request id (the database collation applies) and checks the stored id, so
  a differently spelled id still answers the route's spelling refusal. A blank dataset id is a denial; an empty user,
  a tenant with no active owner (M6) or a read failure is an error, not a denial. `KnowledgebaseDAO.Accessible`/
  `AccessibleE` and `UserTenantDAO.GetJoinedTenantIDsByUserID` are deleted. The two tenant-to-tenant model-provider
  checks (`route.DBStore.JoinedTenant`, `ingestion/forkrun/chatmodel.go`) keep `IsJoinedTenant`: CE upstream refuses
  this case; the lab keeps the fork's join rule (`IsJoinedTenant`). Deviations from the fork rule on these routes: the
  dataset owner is its creator; a tenant admin counts as a member; a document needs both the dataset and the document
  check; M1 (an admin reads team datasets), M4 (a member of a disabled tenant keeps team datasets; the golden `team
  dataset, tenant disabled` is answered by the checker), M5 (a tenant owner does not read a member's private dataset)
  and M6 (no active owner: an error). In the `!ee` build a feature-role id is no membership, so such a member is
  denied, as in the fork. `/retrieval` takes the API token's `user_id` (RV-2; a blank one is no user) and narrows
  every request to the caller's readable documents (RV-1): explicit foreign ids are refused, readable disabled ids
  dropped, and an empty readable set answers an empty result without a worker call (the delegation is still registered
  and released, and `toc_enhance`/`use_kg` are refused first, as before). Pins: `TestU4AdminReadsTeamDataset`,
  `TestU4FeatureRoleMemberDenied`, `TestU4MemberOfDisabledTenantReadsTeamDataset`,
  `TestU4OwnerDeniedMembersPrivateDataset`, `TestU4NoActiveOwnerIsAnError`, `TestU4BlankDatasetIDIsADenial`,
  `TestU4EmptyReadableSetAnswersEmpty`, `TestU4EmptyScopeStillValidatesTheDelegation`,
  `TestU4EmptyScopeRefusesTocEnhance`, `TestU4EmptyScopeRefusesUseKG`, `TestU4FullReadabilityIsUnrestricted`,
  `TestU4ImplicitScopeExcludesForeignDocument`, `TestU4UnreadableDisabledDocumentForcesAList`,
  `TestU4ScopeReachesEveryConsumer`, `TestU4ExplicitForeignDocumentRefused`,
  `TestU4ExplicitForeignDisabledDocumentRefused`, `TestU4ExplicitReadableDisabledDocumentDropped`,
  `TestU4AllExplicitDocumentsDroppedAnswersEmpty`, `TestU4RetrieveLegsBackgroundContextNarrows`
  (`internal/forkquery/route/u4_access_lab_test.go`); `TestU4CollatedDatasetIDMySQL` (integration tier,
  `store_mysql_integration_test.go`); `TestGoldens/team_dataset,_tenant_disabled` (the golden class `checkerAnswers`,
  `golden_test.go`); `TestU4DatasetReadableEmptyUserIsAnError`, `TestU4RecheckBindsTheDelegationUser`
  (`internal/forkquery/u4_access_lab_test.go`); `TestU4APIKeyActsAsItsUser`,
  `TestU4APIKeyUserDeniedOwnersPrivateDatasets`, `TestU4APIKeyWithoutUserIsUnauthenticated`
  (`internal/server/api/u4_retrieval_identity_lab_test.go`), `TestRetrievalByKindOwnerAPIKeyIsUpstream`,
  `TestRetrievalByKindMemberAPIKeyIsUpstreamAsTheMember`; `TestU4ForkCheckRefusesANonMember`,
  `TestU4ForkCheckAdmitsATeamMember`, `TestU4ForkUpdateAdmitsATeamMember`
  (`internal/service/dataset/u4_fork_access_lab_test.go`).
- Edges of the Callers (U4 review F1, F2; `inputs/u4/review_callers_dispositions_r1.md`; recorded in U14):
  - F1: `permission.ListReadableDocumentIDs` (`internal/permission/query_scope.go:76`) builds one `IN` over every
    readable id of a partly readable dataset, and that list goes into `Delegation.Documents` and the `Recheck` `IN`.
    Upstream does the same (`43ee1ef65:internal/service/nlp/retrieval.go:183`). The lab maximum is 55 documents per
    dataset (2026-12-09). Re-check when a lab dataset passes about 10,000 documents, or when an upstream
    `documentReadScope` implementation lands.
  - F2 (Low, known gap): `Shell.implicitScope` (`internal/forkquery/route/route.go:761`) reads the readable list
    (`:762`) and the document counts (`:769`) separately, so a swap between the two reads can widen the scope to nil
    (unrestricted). It is the same kind of exposure as RV-1 (a)2's accepted window (a nil scope covers documents
    added after the check), so D8's flip condition is not hit. `Recheck` does not re-check per-document readability
    (pre-existing). The optional hardening, one id-set read, is not scheduled.
- A1, D8's second exception (PLAN.md:74; `inputs/wp17s2_access.md` A1): the tag narrows `GetSession`, and the lab
  takes it unchanged. A non-embed session needs session `Update` (`ChatSessionService.GetSession`,
  `internal/service/chat_session.go:212-218`, through the CE `authorizeChatSessionOwner`,
  `internal/service/stub.go:430-435`); the session resource's owner is the chat's tenant id, its creator holds
  every operation and other tenant members `Read` only (`internal/permission/database_source.go:1133-1150`). So a
  chat owner who neither created the session nor is the tenant loses `GET` of it; the session list still filters
  by `Read`. No lab code and no lab pin.
- Pins: `TestKnowledgebaseDAO_LookupsReportDatabaseErrors`, `TestUserTenantDAO_IsJoinedTenant` (the model-provider
  join rule);
  `TestDatasetServiceUpdateDatasetRejectsNonJoinedMembers`, `TestChatChannelServiceGetChatChannelRejectsNonJoinedMembers`,
  `TestConnectorServiceCanAccessConnectorFollowsJoinRule`, `TestModelTenantReachFollowsJoinRule` (the invited
  member through `internal/permission`).

## L30 — The fork's `POST /api/v1/retrieval` runs in the lab; every upstream retrieval path refuses fork datasets by name (Gate Q1, 2026-10-09)

When `fork_sidecar.query.workers > 0`, the API mode serves the fork's retrieval route: the Go route
shell (`internal/forkquery/route`) decodes and validates the request as the fork's route does,
reads the datasets, documents and models from MySQL, registers a scoped delegation
(`internal/forkquery` registry), and sends one frame to a query worker
(`internal/forkquery/worker`, `vision_sidecar/canonical_query.py`, contract `vision_sidecar/QUERY.md`).
The worker runs the fork's own retrieval code; every read it makes goes through the loopback read
gateway (`internal/forkquery/gateway.go`), which admits only the recorded request shapes inside the
delegation. Composition: `internal/server/api/fork_retrieval.go` (`startForkRetrieval`), registered by
`Router.SetForkRetrieval` for POST, GET, PUT, PATCH, DELETE and HEAD outside `AuthMiddleware`;
without it upstream's `SearchDatasets` keeps `POST /api/v1/retrieval`. `build.sh` compiles the
server from an explicit `cmd/` file list: the fork composition lives in `internal/server/api` since rc2
(L36), so no fork file belongs on it; a new `cmd/` file of the server must be added (a `./cmd/` test
run does not catch a missing entry; `bash build.sh --go` does).

- Authentication is the fork's `login_required` with its default auth types (JWT, API token):
  `route.Authenticate`. The JWT is decoded as itsdangerous 2.2.0 `URLSafeTimedSerializer.loads`
  without `max_age` (`loadsAccessToken`: no age check, the header latin-1 decoded, CPython 3.13's
  non-strict `a2b_base64`, timestamps of at most 8 bytes inside `datetime`'s range, the payload
  through Python `json.loads` rendered with `str()`), then the fork's ≥ 32-character and `status`
  rules; any exception falls through to the API-token lookup. The session-cookie fallback is not
  served (the lab issues no Quart session; a request carrying one is logged and answered 401).
  Upstream's 24 h JWT expiry, superuser 403 and license 503 do not apply on this route.
- Order (`route.Handler`): method, authentication, bounded body (`max_content_length`, the fork's
  200/code 100 `RequestEntityTooLarge` answer), shell. One deadline: computed after the body read,
  carried in `route.Request.Deadline`, used for the delegation, the worker call and the request
  context; the handler extends its connection's read deadline (600 s, the fork's `BODY_TIMEOUT`)
  and write deadline (provisional at entry, then deadline + 30 s).
- Kind dispatch (unit 7b-B, 2026-11-17): `SetForkRetrieval` receives
  `retrievalByKind(fork, upstreamRetrievalIdentity(userService), AuthMiddleware(), SearchDatasets)`
  (`internal/server/api/fork_retrieval.go`). `route.Handler.Upstream` sends a request to upstream's
  `AuthMiddleware` + `SearchDatasets` only when every step holds, and it never writes a response. The steps:
  - the request is a POST;
  - upstream's identity resolution (`ResolveAccessToken`, then `ResolveAPIToken`) finds a user;
  - the body is read under the fork's 600 s deadline and restored on every path;
  - the request decodes, and `dataset_ids` is a non-empty list of strings;
  - every distinct id is `Accessible`;
  - `KnowledgebasesByIDs` returns one row per distinct id, and no row has a profile.
  Every other request goes to the fork route unchanged, so mixed selections keep `fork_profile`. Pins:
  `internal/forkquery/route/upstream_test.go` and `internal/server/api/fork_retrieval_kind_test.go`
  (design `audits/unit7b_upstream_usable_20261117/design.md` §3, D1-D15). On a rebase, keep the dispatch as the
  only handler behind both `/retrieval` registrations and `noRoute`.
- Shutdown: API server, then the workers, then the gateway (its 5 s context created when it runs).
- Visual graph: the delegation's `VisualGraph` flag (set by the route when a delegated dataset has
  `visual_graph_enabled` truthy) gates the relation scroll (S24) and the neighbour fetch (S25). The
  `vg1` rows these read are written by the lab's own dataset build since L40; the read side is unchanged.
  Under a `document_ids` restriction the gateway drops neighbours of other documents from the S25
  answer; the fork drops them itself since F-Q-16 (`e2261192e`), so the drop is a second line and VG2 is answered
  through the worker as the golden.
- Patch grounding's late-vector read (A4, inv-206 `retrieve_vision_vectors`): on a vision collection exactly
  `{"ids": [...], "with_payload": true, "with_vector": ["vision_late"]}` is admitted by `checkNeighbourFetch`, counted
  as `vision_late_vectors`, its answer checked as S25's; any other vector selection is refused.
- Page frames (inv-208, r35): `_fetch_page_frames` reads the canonical page points by id with the S25 body
  (`with_vector: false`) on nearly every multimodal turn (`prefer_source_chunk_crops`); the answer reaches the worker
  with `vision_frame` unchanged (`TestPageFrameReachesTheWorker`, restricted and unrestricted). The snapping read
  (`vision_patch_snap`, default off) sends the S21 hydration body. On the ingest side `checkVisionPoint` keeps no
  payload-key allowlist: a page point's `vision_frame` and a structural crop's `vision_crop_v` are admitted
  (`TestVisionUpsertChecks`); a key allowlist added there must list both.
- **Superseded by L42 for the retrieval entries (WP3, 2026-11-10)**: they now serve all-fork dataset sets through
  `route.Shell.Retrieve`, refuse mixed sets and, without the query workers, refuse with the new
  `dao.ErrForkRetrieval` text; the navigation tool answers `dao.ErrForkNavigation`. The chat refusals in this bullet
  and the nlp backstop stand. Former text: every upstream retrieval entry refuses fork-profile datasets by name
  before any model call, after
  its own access check: `dao.ErrForkRetrieval` ("fork datasets are retrieved through POST
  /api/v1/retrieval (Gate Q1)") from one predicate `ForkProfileDAO.AnyForkProfile` held as a
  `dao.ForkGuard` field by `DatasetService` (search entries), `ChunkService.RetrievalTest`
  (`/searchbots/retrieval_test`, both mindmaps, Ask), the dify handler, `NLPRetrievalAdapter.Search`
  (every agent tool and the runtime adapter), `DatasetNavigationByTree.InvokableRun` (before its nav
  search, which embeds the topic, over the trimmed entries plus the ids they resolve to through
  `resolveDatasetEntries`, the adapter's own resolution: id first, name in the tenant only for an
  unresolved entry) and `nlp.RetrievalService.Search` (backstop). A nil guard is a configuration
  error, never a skip. Chats over fork-profile datasets on `POST /api/v1/chat/completions` run in
  the answer workers (L37) when `fork_sidecar.answer.workers > 0`. On every other chat entry, and on
  the served route without answer workers (after its `dataset_id_spelling` and `fork_profile`
  checks, L37), they are refused by name with `dao.ErrForkChat` (code 102 "fork-profile
  chats are served on POST /api/v1/chat/completions (lab refusal fork_profile_chat)"): by the
  session service's predicate before any session or question write (one SSE frame with code 102
  and the text as the answer, no `**ERROR**`, or JSON code 102); by `ChatbotCompletion` before it
  creates a session or writes the question (JSON code 102); by
  `PrepareChatChannelCompletion` (`internal/service/chat_channel_context.go:40`, guard `:93`) before it creates a
  channel session (a chat channel's user gets the apology reply, `chat_channel_rest.go:56-61`); and on the OpenAI route by `ChatPipelineService.AsyncChat`'s backstop
  guard (JSON code 102 in both modes). A mixed fork/upstream dataset set on the served route is
  refused `fork_profile`. Ask carries the refusal's text and `/searchbots/ask` sends no code-0 frame after an error.
  The canvas Retrieval component and an Agent's retrieval tools end the run with a terminal error
  event that carries the text; `dataset_navigation_by_tree` answers the refusal as its error. The
  Qdrant engine's `Search` refusals also name the route (backstop, L17). After unit 7's C3 (design v2.1 §3.2) that
  backstop holds for fork datasets only: a `Search` over profile-less datasets is routed to `ChunkStore`.
- Recorded deviations (`internal/forkquery/route/testdata/q1_deviations.json`): golden rows, and
  route rows for OPTIONS on `/api/v1/retrieval` and on
  `/api/v1/datasets/<id>/retrieval` (no automatic OPTIONS/CORS in Go), CORS headers on the fork
  route, `DELETE /api/v1/datasets/<id>/retrieval`, and POST on a merged-slash path (the fork's 308
  to the merged path; the lab's `RemoveExtraSlash` serves it directly, and dot segments too). On
  `/api/v1/datasets/<id>/retrieval` and its slash variants, every method but DELETE and OPTIONS
  answers the fork's MethodNotAllowed through `HandleNoRoute`'s parity list; DELETE and OPTIONS
  there are the route rows (lab NoRoute 404 on every variant). Methods without a route
  on `/api/v1/retrieval` other than OPTIONS (TRACE, CONNECT, extension methods) reach the fork
  handler through the router's NoRoute (`Router.noRoute`), as Werkzeug answers them. Both match the
  path as the fork's map does (`handler.IsForkRetrievalPath` / `forkRulePath`: repeated slashes
  merged, trailing slashes dropped, `strict_slashes = False`), and the fork handler is also
  registered on `/retrieval/` so gin does not redirect it. Every parity answer is the fork's exact
  bytes and Content-Type through one writer, `route.WriteMethodNotAllowed`
  (`{"code":100,"data":null,"message":"<MethodNotAllowed '405: Method Not Allowed'>"}` + newline,
  HTTP 200, `application/json`), the auth/sessions rows included.
- Stored text columns the route json.loads (a dataset's `parser_config`, a model's and an instance's `extra`) that
  are not UTF-8 are refused by their site's code (`fork_profile`; `model_config`, which the vision lookup does not
  swallow) through `loadsColumn`: the fork's PyMySQL decodes text columns strictly and raises on them. Raw
  surrogate bytes (`ED A0 80`) are such a column (review_pyjson.md finding 2, 2026-10-10; pinned by
  `TestStoredColumnNotUTF8`). A lone surrogate counts only where json.loads' result keeps it: one a later
  duplicate key replaces is no refusal (`pyvalue.JSONLoads`, `TestDecodingEdges`). An instance's `api_key` column
  (`storedKey`, `_decode_api_key_config`) is read when the instance row is: not UTF-8 is `model_config` too; it is
  decoded with `pyvalue.SurrogatePass`, since only its key names and the truthiness of `api_key` are read (a lone
  surrogate in `is_tools` is no stored key), nesting past `maxJSONDepth` is `model_config` (a lab deviation: the
  fork's `except Exception` would read such text as the key), and every other json.loads error makes the text the
  key itself, as the fork's `except Exception` does (review_round6 A6; `TestStoredColumnNotUTF8`,
  `TestVisionModelConfig`; the depth refusal by `TestStoredKeyRefusesNestingPastTheDepthBound`, review_round6_fixes R5).
- On a rebase: keep the route registration outside `AuthMiddleware`, the guards at their positions
  (after access checks, before model resolution; the navigation tool's before its nav search), the
  guard fields set by the constructors (`NewDatasetNavigationByTreeWithDefaults` included), the
  chat refusal mapping in `ChatSessionService.ChatCompletions` (`sendSSECodedError`) and
  `BotService.ChatbotCompletion` (coded errors keep their code), Ask's named text and the
  `/searchbots/ask` no-success-after-error rule. An upstream change that adds a retrieval entry
  must add the guard.
- Pins: `internal/forkquery/route` (`TestGoldens`, `TestGoldenClassification`, `TestAuthGoldens`,
  `TestAuthGoldensNeedTheSecret`, `TestA2bBase64`, `TestAuthenticate*`, `TestHandler*`,
  `TestServeDeadline`, `TestDelegationVisualGraphFollowsTheMasterGate`; MySQL tier
  `store_mysql_integration_test.go`), `internal/forkquery` (`TestVisualGraphNeedsTheDelegationFlag`,
  `TestNeighbourFetchIsCheckedAfterTheRead`), `internal/forkquery/worker`
  (`TestStartupWithinTheRequestDeadline`), `internal/router` (`TestRouter*`), `internal/handler`
  (`TestDifyRetrievalRefusesForkProfileDatasets`, `TestSearchBotAskNamesTheForkRefusal`,
  `TestSearchCompletionNamesTheForkRefusal`, `TestRetrievalRoutesAnswerTheForkRefusal`,
  `TestHandleNoRouteMatchesPythonMethodNotAllowed`),
  `internal/service` (`TestAsyncChatRefusesForkProfileChats`, `TestAgenticChatIsRefusedBeforeTheAgent` (the guard precedes the agentic branch, L36),
  `TestChatCompletionsUnservedForkChatRefusesBeforeAnyWrite`,
  `TestChannelCompletionRefusesForkChatBeforeTheSession`, `TestChatbotCompletionRefusesForkChatByName`,
  `TestOpenAIChatCompletionsRefusesForkChatByName`, `TestAskServiceNamesTheForkRefusal`), the
  service subpackages' `*RefusesForkProfileDatasets`, `internal/agent/tool`
  (`TestNLPRetrievalAdapterRefusesForkProfileDatasets`, `TestAgentToolsCarryTheForkRefusal`,
  `TestDatasetNavigationIsRefusedBeforeTheNavSearch`, `TestDatasetNavigationResolvesIDsBeforeNames`,
  `TestNLPRetrievalAdapter_ResolveDatasetsStopsAtTheFirstMissingDataset`),
  `internal/agent/retrievalbridge`
  (`TestRuntimeAdapterCarriesTheForkRefusal`), `internal/agent/canvas`
  (`TestCanvasRunCarriesTheForkRefusal`), `internal/agent/component`
  (`TestAgentHybridSearchCarriesTheForkRefusal`), `internal/engine/qdrant`
  (`TestSearchRefusalsNameTheForkRoute`), sidecar `test_auth_goldens` (lab runtime). Mutation table:
  `audits/go_query_seam_20261008/q1d3_implementation_report.md`.
- RC-12(c) (r36, fork inv-229): the fork's `retrieval()` adds `must_not knowledge_graph_kwd in [entity, relation]`
  (`_exclude_structure_graph_rows`, `search.py`). `checkMustNot` admits exactly that clause, once, only on leaves with
  `structureGraphRows` (`textSearchLeaf`, `documentScrollLeaf`); no vision, hydration, group or section leaf takes
  it. An old gateway with a new sidecar (or the reverse) refuses every text retrieval: deploy them together. Pin:
  `TestStructureRowExclusion` and the recorded bodies in `forkquery/testdata/recorded_requests.json`.
- `knowledgebase.structure_published` (r36, fork inv-230): Go declares the nullable column (`type:text`, the fork's
  `TextField(null=True)`, `json:"-"`), so the baseline AutoMigrate adds it. Since v1.1.0 `--migrate` runs that
  baseline only on an unversioned database (`internal/migration/runner.go:104-116`; `dataModels` AutoMigrate,
  `internal/dao/database.go:759-763`), and no lab fork step adds `structure_published`
  (`internal/dao/fork_steps.go:19-31`): on a versioned database a new fork column needs a step in the lab's migrate hook (`dao.MigrateForkSteps`)
  with its readiness check in `ForkStepsReady` (`internal/dao/fork_steps.go:38`), as `settings_generation` and
  `vision_generation` do (`internal/migration/README.md`; never a numbered ID, which would collide with upstream's) (U14,
  2026-12-09; register entry owed by U14-R); a server-mode start migrates nothing:
  it refuses while `NeedsMigration` is true; only standalone runs the locked `migration.Migrate`
  (`cmd/ragflow_server.go:555-569`; U14: `autoMigrateRuntimeModels` is now a DAO test helper,
  `internal/dao/database_test.go:684`). No Go code writes it and `labdata` drops it on import. A deploy
  that adds a fork column (through that hook) runs one `--migrate` with the app stopped, then starts the api: the answer worker reads the
  schema once at start and masks an absent column, which fails an agentic turn (`SideEffectDenied`). Pins:
  `TestKnowledgebaseStructurePublishedColumn`, sidecar `test_canonical_answer` A1/A2.

## L31 — Fork settings on fork-profile datasets: the fork's validators, the Go ports, refusals before side effects, no partial document rows (Gate F, 2026-10-10)

Plans `audits/go_fork_settings_20261008/gate_f_plan_v2.md` and amendments `_v2_1.md`, `_v2_2.md`, `_v2_3.md`; reports
`f_b_report.md` (validator worker), `f_c_report.md` (ports), `f_d_report.md` (storage), `f_e_report.md` (routes),
`f_f_report.md` (vision write-time rules, 2026-10-11).
Storage and lock order are L18's.

- Routing: on the qdrant engine every dataset is fork-profile (L18), so `POST /datasets`, `PUT /datasets/<id>` and
  `PATCH /datasets/<id>/documents/<doc>` take the fork's routes (`ForkSettingsMode`) without a store read; the fork's
  validation answers come before any read, as in the fork. The upstream create refuses on that engine.
  Premise amended by unit 7 (design `audits/unit7_create_form_20261117/design.md` v2.1, §4 sites 1-8, §5.1); it
  takes effect with unit D1, and until then this bullet describes HEAD. After D1:
  - Create picks the route by the `dataset_kind` query value. Absent means fork in fork mode. Validation happens
    before the body is read.
  - Update, `CheckEmbedding`, the document PATCH and the upload name rule pick by `forkprofile.Config(trimmed id)`.
    A fork dataset still gets the raw body and the fork's validator first. Every other id gets upstream's route and
    upstream's wording.
  - The upstream create's refusal is removed. No parser is refused for an upstream dataset on qdrant: the
    table-parser refusal (coordinator default 5) was dropped by default 7 (design v3.1 §5.1, §5.2, §10).
  - The rename probe below stays for fork datasets only (site 8).
- Validation is the fork's own request models in the `fork-validate.v1` worker (`vision_sidecar/VALIDATE.md`) on the
  raw body and raw Content-Type header (path id injected on update). The pool starts in API mode
  (`internal/server/api/fork_admission.go` `startForkValidate`, config `fork_sidecar.validate`: workers 1, queue 8, startup 30 s,
  call timeout 10 s, RSS 128 MiB); without it `validate.Validators` refuses and every one of the three routes fails by
  name (plan F24). Bodies over `validate.MaxBody` are refused by name before the worker (lab deviation).
- Codes (plan F7): the fork's create/update message 101; the fork's top-level `ext` refusal 102; the PATCH's null-name
  refusal 102 before the ownership checks and `UpdateDocumentReq`'s message 102 after them; an exception the route
  does not catch goes through the port of `server_error_response` (`validate.ServerErrorResponse`; inv-177: only a
  structured `code == 401` answers 401, in every copy: `forkquery/route` `serverErrorResponse`,
  `canonical_answer.error_body`). Ownership texts are
  the fork's (`User '…' lacks permission for dataset '…'`, `you don't own the dataset`, `the dataset doesn't own the
  document`).
- Top-level `ext` (inv-176): the validator answers the dump's `ext` as validated; Go applies the fork's
  `_dataset_ext_fields` (`forksettings.DatasetExtFields`: only `similarity_threshold` and `vector_similarity_weight`,
  numbers in [0, 1], stored as floats in the knowledgebase columns; anything else is the fork's refusal) in the fork's
  order (create: after the `parser_config.ext` flattening, `forksettings.CreateDatasetBlock`; update: after the
  `auto_metadata_config` mapping, `ApplyDatasetExt`). `parser_config.ext` is flattened (dataset) or folded and removed
  (document, F-SET-6) without re-validation, as the fork does.
- Every refusal precedes every write (F-SET-9): the dataset update runs the config blocks inside
  `ForkProfileDAO.UpdateConfig` (knowledgebase row locked first, L18) and writes the knowledgebase columns in the same
  transaction; the document PATCH plans (`PlanDocumentPatch`), answers its refusal, runs `Precheck` (lease, the fork's
  prior-parse refusal on an active ingestion task, the would-be document's admission, L32) and only then writes
  `meta_fields`, the name and the config (F-SET-10). A switch without `parser_config` writes the method defaults under
  the stored document keys, nested, with a stored `ext` folded and removed (F-SET-1); `audio` gets the base defaults
  (F-SET-11).
- Document configs: only `ForkProfileDAO.UpdateDocumentConfig` changes a document's row (PATCH, `apply_kb`): row
  `FOR UPDATE`, merge, never a create; a fork document without its row is refused (`ErrNoDocumentConfig`). Rows are
  created only whole (L18). `apply_kb` (F18) copies `llm_id`, `enable_metadata`, `metadata` from the profile into the
  row in one transaction (profile read, then the row lock), after the clear and before the enqueue.
- Parser ids (G-N2): every fork-facing input and answer uses `entity.LegacyParserID`, storage `BuiltinParserAliases`;
  the fork UI's `naive` against a stored `general` is no change on both paths (pinned).
- Lab refusals that are not the fork's: a pipeline (F20, the run's admission text); vision references the lab
  resolver cannot run (F13; a resolvable `model@instance@provider` reference stores its `tenant_model` id as the fork
  does); component-scoped `parser_config` keys on `PUT` (interim settings page, F15); the dataset and document
  `metadata/config` PUTs (V22-2); the vision write-time rules' refusals (below). The permission change stays owner-only
  (upstream Go). The fork's enrichment backfill trigger is the enrichment-due marker the config write commits with; the ingestor's
  marker pass queues it (L19, S6). A rename of a
  document with points in the tenant text collection is refused before any write (`fork_rename_indexed`; probe
  `qdrant.DocEngine.DocumentChunksIndexed`, a failed probe refuses): the fork rewrites the points' title tokens and
  rebuilds their `text_lexical` vectors, which Go cannot compute (L4, L17). Without points (or without the collection)
  the lab renames in SQL only. With no collection that is the fork's rename (`index_exist` skips `update`); with a
  collection but no point of the document the fork still runs `update`'s text-lexical fence, schema ensures, vector
  and readiness checks after its SQL rename (`qdrant_conn.py:1586-1600`), so on a fenced or unmigrated collection the
  fork fails after renaming while the lab succeeds (recorded deviation, f_e_report deviation 14). The probe sits in
  `updateDocumentNameOnly`, so every rename caller on qdrant refuses before its SQL write; the fork PATCH runs it once
  before `meta_fields` and applies that answer (`applyDocumentRename`), never probing after a write. The rename
  touches no vision or legacy tenant-wide vision collection (the fork's does not either). Amended by unit 7 (design
  v2.1 §4 site 8, takes effect with unit C3): `checkRename` probes only for a fork dataset. An upstream dataset's
  rename takes upstream's path; `ChunkStore.UpdateChunks` rewrites the titles, and is a nil no-op before the
  collection exists.
- Fix round (review_f_e): dataset update columns `avatar`, `description`, `language` are written by key presence, an
  explicit null writes NULL (body and ext); the fork PATCH takes the raw path ids (before Go's trimming); the PATCH's
  config write re-derives the fork's merge from the row `UpdateDocumentConfig` locks (`ConfigWrite` carries the
  submitted delta), so concurrent PATCHes on one document no longer restore each other's old values; `apply_kb`'s
  missing-row refusal runs before the RerunWithDelete clear; `entity.GoParserID` is the one fork-to-storage parser id
  mapping.
- Vision write-time rules (Gate F-f, `f_f_report.md`; `internal/service/dataset/fork_vision_settings.go`). A dataset
  update whose merged config (after the F13 rewrite) changes any `VISION_PARSER_CONFIG_KEYS` key runs: a first pass of
  the whole update that answers every refusal and rolls back (`forkVisionPending`); the lab's refusal while a document
  of the dataset has an active ingestion task (`CountActiveByDatasetID`: CREATED, SCHEDULED, RUNNING, STOPPING;
  V22-8); a try-acquire of the tenant index lock for `forkrun.SettingsLockWait` (5 s; contention:
  `fork_vision_settings_busy`); V22-8 again under the lock; the first pass again under the lock (every refusal
  answers on the state the plan reads); the plan, which counts the dataset's vision points when a
  V7 input changes and decides none, a generation bump, in place or a refusal (`forksettings.VisionChangeDecision`,
  L107); and one transaction that re-plans on the locked rows (`fork_vision_settings_concurrent` when the decision
  differs), moves `knowledgebase.vision_generation` by compare-and-set on a bump, and stores the config, the vision
  record, settings generation + 1 and the propagation. No vision store request writes before the commit. The
  P-RC267 U7 change (2026-12-07) removed the empty-collection drop, the stage drop and the sparse wipe. An in-place
  quantization change converges after the commit (U8, L107). `fork_vision_store` now names only a missing vision
  store or a name the codec refuses. The vision record (`planForkVision`, U7 C7) is:
  - kept, with no store read, when no V7 input changed;
  - cleared on a bump (the next gN ingest records it). A bump past `qdrant.MaxVisionGeneration` is refused
    (`fork_vision_generation_limit`);
  - kept on an in-place change with vision off;
  - on an in-place change with vision on, refused when there is no record (`fork_vision_settings_unrecorded`) or the
    record names another model (`fork_vision_settings_model`). Otherwise it is the new settings
    (`forksettings.VisionAdmission`, the sidecar's `vision_admission` values). A change that leaves
  vision on with a setting the vision run refuses by name (sparse mode other than off or
  sentence_transformers, sparse model other than SPLADE; legacy references are F13's) is refused before it is stored
  (`fork_vision_settings_unsupported`). Coarse null rule (operator decision 2026-10-11): any vision-key change is
  refused before any side effect while `enable_vision_rag`, `vision_sparse_mode` or `vision_adaptive_scope` is null
  or absent in the merged config (`fork_vision_settings_null`, code 102; the message asks to set them explicitly
  first), because the run's `effective_vision_config` then lets a document's own value decide. `vision_quantization`
  is not in the rule (P-RC267 U8, Binding 5): it is one of the vendored `VISION_DATASET_DEFAULTED_KEYS`, so the run
  mirrors the dataset's entry, and null or absent reads `none` everywhere; Go writes no default. Datasets created
  from the fork's defaults lack `vision_adaptive_scope`, so their first vision-key change must carry it. The one
  exception is a change that is only F13's
  `tenant_vision_retrieval_id` rewrite: it is not refused by the null rule, and it changes no collection and no
  record. Known limits (recorded, not
  fixed): a document toggled to `enable_vision_rag: true` under a null dataset flag after a save is never judged
  against the record (its run fails closed with `VisionSettingsMismatch`, review_f_f_fix2 F2). The earlier
  document-decided vision branch (N1, `AnyDocumentVisionEnabled`) is superseded by the coarse rule and deleted, and
  with it F3. Propagation: the fork's change-only rule to documents with a fork row, no
  chunks and progress <= 0 (Go: 0 never run or reset, -1 failed or stopped; the V22-8 refusal keeps running
  documents, whose progress is also 0, out); a failure refuses the update (the fork logs and goes on; recorded).
  The ingest request's `enable_vision_rag` (`_run_sync`): a present non-boolean answers the fork's ARGUMENT_ERROR
  first; a re-parse with delete admits each document with the toggle over its stored config
  (`PrepareForkReparseWith`, `forkrun.AdmitDocumentsWith`, L32); a boolean is merged into each fork document's row
  after the admission and before the clear (the fork's `update_by_id` then `_delete_document_indexes_for_reparse`),
  for a completed document that `run=1` without delete skips, and for the other run values; a fork document without
  its row refuses before any document changes; the writes follow the request's order. Every index call of a vision
  range also checks the generation under the vision lease, before `earlySettingsCheck`, and re-reads it when that
  check finds a mismatch, so a stale range fails with `ErrSettingsChanged`.
- Reset internals (Gate F-g, `f_g_report.md`; `forkPatchEffects` in
  `internal/service/document/fork_document_update.go`, plan v2 F6). `CheckReset` (in `Precheck`, before any write)
  takes the run lease, answers the fork's prior-parse refusal (V22-8 set) and admits the would-be document: new
  parser, pipeline and name, and `DocumentPlan.Config`, the row's `parser_config` after all of the PATCH's writes
  (`ApplyConfigWrite` folded over the stored row), judged in place of the stored row (`forkrun.AdmitDocumentAs`,
  JSON round trip into the run's value model; a key `parser_config_reset_keys` removes is judged absent). `Reset`,
  under that lease and only after `CheckReset` passed (else `errResetUnchecked`), first re-admits the configuration
  the run will read (the row now, with the PATCH's remaining writes folded over it) when it differs in the run's value
  model (`forkrun.RunConfig`) from the one admitted, because a concurrent config-only PATCH (no lease) may have
  written in between; a refusal is an error before the purge (`recheckWritten`). Residual (recorded, review_f_g_fix
  finding 2): the re-read takes no lock against a config-only PATCH (which takes no lease), so one landing between
  the re-read and `Guard.Purge` is still purged unadmitted; the next parse admits the document again before its own
  purge (L32). Then `Guard.Purge` (text, vision,
  objects, metadata, ledger) and `resetForkDocument`, both after the purge on the guard's lease context
  (`Guard.Context`: a lost lease stops them): `resetDocumentTasks` reads the latest task row until none is left,
  supersedes a CREATED/SCHEDULED row before it goes (`SupersedeUnstartedTask` stops it under its row lock and
  cancels the log bound to the row it stopped, on a context detached from the lease once the stop committed; a
  status conflict re-reads; at most 8 rounds, then a named error), purges a
  COMPLETED/FAILED/STOPPED row's cached state and deletes it only while it still has that status, and fails closed on
  RUNNING/STOPPING (a lost Kvrocks lease, or a writer that bypasses it); the run derives UNSTART (Go has no
  `document.run`). Then one transaction, document row `FOR UPDATE` then knowledgebase (L18): `progress` 0,
  `progress_msg` "", the new parser (Go's id) and pipeline, and the counters released from the locked row whatever
  `token_num` is (`releaseDocumentCounters`, the fork's `release_reparse_counters`; a second reset of one PATCH
  releases nothing). `clearParseResults` uses the same `resetDocumentTasks` and lease context. The
  CheckReset-passes-then-reset-refuses race is closed: `Reset` answers no refusal; a parse request that queues the
  document before the task step's last read (`IngestDocuments` takes no lease; the lease keeps its task from
  RUNNING, L24) is superseded, never deleted with its run log open; one queued after that read keeps its task and
  runs after the lease is released. A failure inside `Reset` (store, database) comes after the PATCH's
  writes and is answered as an error; after a successful purge it leaves the output gone with the row's run and
  counters as they were and the config written, which a re-parse with delete repairs (recorded, f_g_report
  deviation 2). The upstream PATCH refuses fork-profile documents by name (D15, L38). F-g pins: `internal/service/document` (`TestForkPatchReset*`,
  `TestForkPatchTwoResetsReleaseOnce`, `TestForkPatchAdmitsTheWouldBeConfiguration`,
  `TestForkPatchReadmitsAConcurrentlyWrittenConfiguration`, `TestForkReset*`, `TestClearParseResultsStopsWithALostLease`),
  `internal/forksettings` (`TestPlanConfigIsTheConfigAfterEveryWrite`), `internal/ingestion/forkrun`
  (`TestAdmitDocumentAsNeedsAConfiguration`). Mutation table: `f_g_report.md`.
- Not served by F-f/F-g: `ensure_tenant_model_id_for_params`; GET's `graphrag_effective_limits`.
- F-f pins: `internal/service/dataset` (`TestUpdateForkDatasetVision*`, `TestUpdateForkDatasetWithoutVisionChangeTakesNoLock`,
  `TestVisionFixtureRecordIsTheRunsSnapshot`; integration `TestIntegrationForkVisionBumpOnQdrant` and
  `TestIntegrationForkVisionInPlaceOnQdrant` since P-RC267 U7),
  `internal/forksettings` (`TestVisionAdmission`, `TestCopyConfigIsDeep`), `internal/ingestion/forkrun`
  (`TestIndexFencesASettingsChange`, `TestIndexFencesAStaleVisionRange`, `TestRunCarriesTheSettingsGeneration`,
  `TestIndexLockKeyIsTheTenantCollectionLock`),
  `internal/dao` (`TestForkSettingsGenerationSchemaGate`, `TestForkProfileVisionState`), `internal/service/document`
  (`TestIngestEnableVisionRAG`), `internal/handler` (`TestDocumentIngestRoutePassesEnableVisionRAGRaw`). Mutation
  table: `f_f_report.md`.
- Pins: `internal/service/dataset` (`TestCreateForkDataset*`, `TestUpdateForkDataset*`,
  `TestForkMetadataConfigRoutesAreRefused`, `TestCreateDataset_QdrantEngineWritesForkProfile`,
  `TestGetDatasetAddsTheForkConfig`), `internal/service/document` (`TestForkPatch*`, `TestApplyKBCopiesTheDatasetKeys`,
  `TestIngestWithApplyKBWritesTheForkRow`, `TestIngestWithApplyKBRefusesBeforeTheClear`), `internal/engine/qdrant`
  (`TestDocumentChunksIndexedFollowsTheForksRenameScope`), `internal/entity` (`TestGoParserIDStoresTheAlias`),
  `internal/dao` (`TestUpdateDocumentConfigMergesIntoTheExistingRow`),
  `internal/forksettings` (`TestCreateDatasetBlockOrder`, `TestVisionKeysChanged`,
  `TestConfigWriteReplansFromTheLockedRow`, the golden),
  `internal/forksettings/validate` (`TestServerErrorResponse`, `TestRouteErrors`), `internal/handler`
  (`TestForkDatasetRoutesTakeTheRawRequest`, `TestForkSettingsBodyBound`, `TestForkDocumentPatchTakesTheRawRequest`),
  `internal/server/config` (`TestParseForkValidateConfig`), `cmd` (`TestForkValidateWiring`),
  `internal/ingestion/forkrun` (`TestVisionModelIDIsTheResolvedTenantModel`); integration tier against the real worker
  `TestIntegrationForkDatasetRoutesWithTheRealValidator`, `TestIntegrationForkPatchWithTheRealValidator`. Mutation table:
  `f_e_report.md`.
- RC-67 (r36, fork inv-224): a document PATCH plan that carries a `StepReset` drops its `StepEnrichmentTrigger`
  (`DocumentPlan.dropEnrichmentTriggerOnReset`, the fork's `if not reparse_needed`); a `StepReset` is produced exactly
  where the fork sets `reparse_needed`. A new reset producer must keep that equality. Pin:
  `TestDocumentPatchResetDropsTheEnrichmentTrigger`; the settings golden carries `reparse_needed` per case.

## L32 — A re-parse is admitted before anything is purged; a connector sync publishes only after its parse start passed the clear (plan-before-purge, 2026-10-09)

Plans `audits/go_query_seam_20261008/plan_before_purge_plan_v2.md`, `_v2_1.md`,
`_v2_2.md`; report `pbp_implementation_report.md`; review `review_pbp_impl.md`.

- Every upstream path that re-parses a fork-profile document with delete decides the admission first: the
  `fork-admit.v1` worker (the fork's `admission()` and `toc_requested()`, the functions plan mode calls, on a
  long-lived `forkquery/worker` pool in the API, `vision_sidecar/ADMIT.md`) plus the Go checks
  `refuseCustomPipeline`, `admitModels` and the source stat (`storage.ObjectSizer`). It runs after upstream's
  RUNNING/STOPPING refusal and before the guard purges or any task, counter or chunk changes. A refusal answers
  `CodeDataError`, names each document and its reasons (`forkrun.RefusalError`), and changes nothing.
- Batch routes (E1 `Ingest` with delete, E2 `ChunkService.Parse`) take one guard for all their fork documents
  (`GuardDocumentsByID`) **before** admitting (`PrepareForkReparse`), admit every document under it within one
  absolute deadline (`forkrun.AdmitBudget`, 60 s), and pass the guard to the loop with `WithGuard`; each clear reuses
  its leases. Because the ingestor leases a fork document before it moves the task to RUNNING (L24), no queued task of
  the request starts or changes status while the request holds the guard, so a batch is either refused whole or
  started whole. Cost: documents queued early in the loop start one redelivery interval after the request returns.
  The connector sync (E3) and any caller without a token admit per document in the clear (`clearParseResults`,
  `Guard.Holds` on the guard's targets only), under the clear's own lease.
- The runner refuses a custom pipeline first, and purges a prior run only after its own plan admitted the document and
  its models resolved (and before the zero-range "Nothing to parse" end, as the fork does).
- E5: the upstream document PATCH refuses fork-profile documents by name before any write (D15, L38). The fork PATCH judges the configuration after its own writes (`DocumentPlan.Config` through
  `forkrun.AdmitDocumentAs`, Gate F-g, L31), not the stored row.
- Delete-only paths never admit. Non-fork datasets never reach the worker.
- Configuration: `fork_sidecar.admit` (workers 1, queue 8, startup budget 81 s, call timeout 10 s, RSS bound
  2,240 MiB; measurements.md M4). An absent block means no workers: `forkrun.Admitters` keeps its default and every
  fork re-parse is refused with `ErrAdmissionNotConfigured`. The pool starts in API mode only
  (`internal/server/api/fork_admission.go` `startForkAdmission`, called by `Run`, `server.go:131`; its stop restores the default hook, then
  stops the pool). `PoolAdmitter.Timeout` (`admit.timeout`) bounds one frame's pool call, queue wait included;
  `AdmitBudget` bounds the request.
- `Upsert` (connector sync, E3): the staged object is removed exactly when no row names it; the row's source fields
  are published inside the parse start, after the clear and before the enqueue (`StartParseOptions.Publish`), and
  without `auto_parse` directly. `content_hash` is NULL from the attempt's first row write until it is committed last:
  the clear's pre-purge hook (`StartParseOptions.BeforePurge`) writes the NULL right before the purge, after every
  refusal of the clear itself; the enqueue's own refusals (`requireDocumentParserFeature`, the dataset `run` check in
  `IngestDocuments`, `document_ingest.go:58-64`) come after the clear and the publish (RC-639); the publish write and the insert's location write store NULL explicitly. A replaced staged object is
  retired once the publish write succeeded (also when the attempt then fails), when its key has the staged shape and
  no `document` or `file` row of any dataset names it (without `auto_parse`, not while the task is
  RUNNING/STOPPING). A sync refused or failed before its hash commit leaves a row whose source exists and whose
  hash is NULL, or on the equal-hash path may have committed a rename before its file or metadata write failed
  (`sync_document.go:439-463`; the next sync re-runs that path), so the next sync retries, also after the source reverts; a failure after the commit
  is the version write below.
- v1.1.0 (WP17 U3, R05, DS): an inserted synced document records its upload version and flushes its states after the
  hash commit (`sync_document.go:194-206`; both calls are no-ops in CE, `internal/service/datasetversion/stub.go:44,69`),
  so a failed version write is not retried: the next sync finds the hash equal and skips (`sync_document.go:97-101`). The
  unchanged-content path re-aligns the document name inside `ensureSyncDocumentPostWrite`, under the
  `lockDocumentParse` it already holds (`sync_document.go:439-453`); the lock is not reentrant, so no second lock wraps the two.
  A connector that sets `Fingerprint` never reaches this path or the skip path below on an equal fingerprint: the runner
  answers Skipped before `Upsert` (`sync_runner.go:449-451`), so a rename alone is not carried (RC-640).
- Concurrent attempts of one document (fix round, `review_pbp_impl.md` finding 1; the syncer runs the batches of one
  task concurrently, so a document id emitted in two batches races):
  - the commit is fenced on the attempt's own staged key (`UPDATE document SET content_hash = ? WHERE id = ? AND
    location = ?`, `commitSyncDocument`), so the row never pairs one attempt's location with another's hash. Zero
    rows means the document was deleted or another attempt published over this one (between an insert's publish and
    its enqueue, or from a second syncer process): logged, not an error, and the result is `skipped`;
  - the commit runs under the parse lock of the attempt's enqueue (`StartParseOptions.AfterEnqueue`, called by
    `StartParseDocuments` after a successful enqueue; without `auto_parse`, in the publish's lock), before the
    retirement. No other attempt's clear runs between an attempt's enqueue and its commit, so a clear that supersedes
    the attempt's queued task writes its NULL hash after the commit; when that clear then fails before its own
    publish (also between the supersede and the task delete, leaving the superseded task row), the hash stays NULL
    and the next sync re-parses instead of skipping (`audits/go_query_seam_20261008/misc_fixes_20261009.md`);
  - every write of a synced document's location runs under the document's parse lock (`lockDocumentParse`): the
    update path's publish (inside `StartParseDocuments`, or wrapped without `auto_parse`) and the insert path's row,
    location write and file link. The publish re-reads, under that lock and right before its write, the locations the
    row and its file row name: those are what it replaces and retires, so an object another attempt published
    between this attempt's first read and its publish is retired too;
  - the skip path (unchanged hash) re-reads the row under the parse lock and goes on (rename, file row, metadata,
    auto-parse) only while that row still holds the attempt's content: the same hash, or a NULL hash while the row
    still names the location the skip's unlocked read saw (`existing.Location`: a failed update NULLed the hash
    before its publish, so the row holds this content; the skip starts its parse only with `auto_parse` on and no
    ingestion task row for the document, `sync_document.go:464-475`). A different hash, or a
    NULL hash at a moved location (another attempt published its object), is a newer revision's row: the skip writes
    nothing and answers Skipped (RC-593; `syncSkipOwnsRow`, `sync_document.go:442-445,485-490`). Within one syncer
    process the re-read sees end states only, except the insert path's gap between its publish and its enqueue,
    whose moved location the skip skips. The file row is written from the re-read row, never from the first read,
    so it cannot name an object a concurrent attempt replaced and retired. Pins:
    `TestSyncSkipProceedsOnlyOnItsOwnContent` (different hash, new-null, old-null, equal, and H0 -> H1 -> H0 at a
    moved location), `TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow`;
  - the parse lock is in-process: one syncer process is assumed (the auto_parse clear relies on the same lock). A
    second syncer process keeps the fenced commit's pair, but not the retirement's completeness, the file row's
    agreement or the skip's check: across processes a NULL hash at the read location can be another process's
    update in flight (between its pre-purge NULL and its publish), which the skip takes for its own content and
    writes over (pre-existing: before RC-593 the skip wrote unconditionally).
- Open deviations (recorded, not fixed):
  - the verdict-to-run window: profile, `fork_document_config`, parser and `pipeline_id` (PATCH), the document name
    (rename, no guard), tenant model settings and model rows can change between request and run; Gate F fences are
    not landed and cover vision keys only;
  - run-only refusals after an admitted request: chat key file, LLM cache, vision range cap, lost lease, sidecar
    failures, a source changed after the stat, `queue_tasks` failures on malformed `task_page_size`/`pages`;
  - model checks at the request are stricter than the run's (zero ranges) and than the fork's order (it deletes, then
    fails on the model); a transient model-lookup error is answered as a refusal (fail-closed);
  - whole-batch refusal, where both fork routes delete the documents before the failing one (`/documents/ingest`
    stops with `DATA_ERROR`, `/documents/parse` continues and reports); the fork has no stage refusals, so the lab's
    refusals sit in the fork's precondition slot (`document_api.py:1594-1599`, `:1739-1746`);
  - syncer mode refuses a changed-source re-parse in fork-profile datasets by design (no syncer service with the
    sidecar mounts). A document inserted into a fork-profile dataset whose first enqueue failed has no committed hash,
    so every later sync takes the update path with delete, is refused, and uploads and removes one staged object: in
    syncer mode it is never parsed until such a service exists or a user re-parses it from the API;
  - E4 visibility window: on a retry or redelivery, counts read 0 while the prior run's points stay searchable until
    the plan and model checks end (L20);
  - start-up window: `Pool.Start` does not block, and the admit worker needs about 27 s to start (M4 cold start;
    startup budget 81 s). Until it is ready, a fork re-parse whose 10 s call timeout ends first answers an error
    instead of a verdict (E1 `CodeExceptionError`, E2 `CodeServerError`, PATCH `CodeDataError`); nothing changes and a
    retry after start-up is admitted or refused;
  - sync orphans: a crash after `Put` before the publish write orphans the staged object; a crash after the publish
    write before the retirement orphans the replaced objects; a key kept for a RUNNING task without `auto_parse`, or
    kept after a removal error, is never revisited (each logged, one object per crash or skip, never data loss); a
    `convertFiles` that read a key before the file-row update and links it after the retirement's reference check
    names a removed object;
  - "retry" means the next time the connector emits the document: fingerprint-selecting connectors re-emit a
    NULL-hash document, window-only selection follows its own checkpoint;
  - the skip path after RC-593 (pre-existing, not fixed): a failed update that NULLed the hash but left the superseded
    task row makes the old-null skip start no parse (`task != nil`); between the skip's unlock and its task check
    and `StartParseDocuments` (`sync_document.go:460-475`) another attempt can act; a metadata-only change under an
    unchanged hash and the Skipped ack of an overtaken revision are L36's open item; the cross-process cases follow
    from the one-process assumption above;
  - with both an id-keyed and a legacy fingerprint row, `Resolve` falls back to the new id's value when the legacy
    row is `""`; Go's own resolver never creates both;
  - synced documents: the run's plan input `chunking_config.content_hash` is `""` or the new hash depending on whether
    the ingestor plans before the sync's commit; the fork stores the hash before queueing. Ledger digests differ
    between such runs; nothing reads them (L20; `vision_sidecar/CANONICAL.md`).
- Anchors: `forkrun/admit.go` (`Admitters`, `AdmitDocuments`, `refuseCustomPipeline`, `PoolAdmitter`),
  `forkrun/runner.go` `Run`, `forkrun/purge.go` (`Guard.Holds`, `GuardDocumentsByID`), `visioncanonical/admit.go`,
  `canonical_admit.py`, `canonical_plan.py` shared checks (`check_doc`, `check_chunking`), `canonical.py`
  `check_source_name` (admits `/` folder segments since L40), `canonical_bootstrap.py` `LONG_LIVED_MODES`
  (`QUERY_MODE`, `VALIDATE_MODE`, `ADMIT_MODE`, `ANSWER_MODE`, and `PROBE_MODE` since L43; the one-shot modes,
  `fork-abstain.v1` among them, are not in it), `document_reparse.go` `PrepareForkReparse`,
  `document_parse.go` `clearParseResults`/`StartParseDocuments`, `document_dataset_update.go`
  `UpdateDatasetDocument`, `document_ingest.go` `Ingest`, `chunk.go` `Parse`, `sync_document.go` (`Upsert`,
  `updateSyncDocument`, `insertSyncDocument`, `commitSyncDocument`, `ensureSyncDocumentPostWrite`,
  `retireSyncObjects`), `ingestion_service.go` `handleAndExecute`, `storage` `ObjectSizer`,
  `fork_sidecar_config.go` `admit`, `internal/server/api/fork_admission.go`, `internal/server/api/server.go` `Run` / `internal/syncer/server.go` `Run`
  (the syncer keeps the default hook).
- Pins (each mutation-checked; tables in `pbp_implementation_report.md` and, for the commit under the parse lock,
  `misc_fixes_20261009.md`): `internal/ingestion/forkrun`
  (`TestRunnerPurgesAPriorRunOnlyAfterAdmission`, `TestRunnerRefusesACustomPipelineFirst`,
  `TestRunnerRefusesAKeyedEmbeddingModelBeforeTheLedger`, `TestAdmissionRequestMatchesThePlanRequest`,
  `TestAdmitModelsIsSharedByRunAndRequest`, `TestAdmissionsDefaultIsNotConfigured`,
  `TestAdmitDocumentsRefusesAnInvalidDocumentByName`, `TestPoolAdmitterSplitsADatasetAtTheFrameBound`,
  `TestPoolAdmitterBoundsOneCallByItsTimeout`, `TestGuardHoldsItsTargetsUnderAnEnclosingGuard`),
  `internal/ingestion/service` (`TestForkDeliveryLeasesBeforeTheTaskRuns`,
  `TestForkBatchReparseKeepsAQueuedDeliveryWaiting`), `internal/service/document` (the `TestForkReparse*`,
  `TestStartParse*`, `TestForkPatch*`, `TestUpstreamReparseNeverAdmits`, `TestDeleteOnlyIngestNeverAdmits`,
  `TestAdmissionToken*` pins; the `TestSync*` pins, among them `TestSyncUpsertRefusedReparseChangesNothing`,
  `TestSyncUpsertEndStates`, `TestSyncInsertEndStates`, `TestSyncUpsertKeepsAnObjectAnotherDatasetNames`,
  `TestSyncUpsertInterleavedAttemptsCommitOnePair`, `TestSyncUpsertSupersedingClearFollowsTheCommit`,
  `TestSyncCommitIsFencedOnTheAttemptsKey` and `TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow`;
  `TestStartParseHooksRunInTheirSlots` for the three hooks' slots),
  `internal/service/chunk` (`TestForkReparseRefusesTheWholeBatchFirst`, `TestForkReparseAdmissionFailureFailsClosed`,
  `TestForkReparseThroughParsePassesTheToken`, `TestParseRefusalKeepsAQueuedTask`), `internal/visioncanonical`
  (`TestCheckAdmitResult`, `TestAdmitContract`, `TestCallAdmit`; integration `TestAdmitPoolThroughTheRealWorker`),
  `internal/storage` (`TestObjectSize*`), `internal/server/config` (`TestParseForkAdmitConfig`), `internal/server/api`
  (`TestForkAdmissionWiring`, `fork_admission_test.go:38`), sidecar `test_canonical_admit.py`. Not pinned: `Run` calling
  `startForkAdmission` and the stop's restore of the default hook; retirement's `published` guard is redundant with
  the reference check (its mutation survives as equivalent); `GuardDocumentsByID`'s `ORDER BY` (SQLite already
  returns the rows in id order, so its mutation survives there).

## L33 — The default superuser follows the fork's admin bootstrap (lab fix of upstream Go, 2026-10-10)

Upstream Go's `InitDefaultAdmin` created `admin` / `admin@ragflow.io` with the password `admin`. The fork's admin
server (`admin/server/auth.py:41-111,163-281`) never falls back to a literal password, because the admin panel
manages sandbox providers, host-level execution included. The lab runs the fork's rule in
`internal/admin/bootstrap.go`, the one implementation (`Service.Bootstrap`, called by `internal/admin/server.go:100`
after `runServer` has set the logger):

- Nickname and email: `DEFAULT_SUPERUSER_NICKNAME` / `DEFAULT_SUPERUSER_EMAIL`, defaults `admin` /
  `admin@ragflow.io`, stripped with Python's `str.strip()` (`pyvalue.Strip`). A set but empty or whitespace-only
  value refuses the start with the fork's message. Checked on every admin start, as the fork does at import. The
  account itself is created or checked when `InitSuperUser` is set, and v1.1.0 sets it for every admin process:
  `--admin` (`cmd/ragflow_server.go:172`) and the standalone process's admin service (`:724`); there is no
  `--init-superuser` flag (`:73-101`). `Bootstrap(false)` creates nothing (`TestBootstrapNeedsInitSuperuserToCreate`).
- Password: `ADMIN_DEFAULT_PASSWORD`, then `DEFAULT_SUPERUSER_PASSWORD`, raw (an empty value counts as unset,
  whitespace is kept), else `secrets.token_urlsafe(18)` (`crypto/rand`, 18 bytes, unpadded URL-safe base64) written
  once as `<password>\n` with mode 0600 to `<base>/logs/admin_bootstrap_password.txt`, `<base>` being
  `RAG_PROJECT_BASE`, then `RAG_DEPLOY_BASE`, then the working directory (where the Go logger writes `./logs`; the
  fork's source root, `/ragflow` in the image either way). A failed write refuses the start (`can't init admin: the
  bootstrap password file could not be written`), creates no superuser, tenant or membership row, and logs the
  target path with the remedy (`bootstrap.go:306-314`, `ce73d16d7`, inv-179a; corrected in U0, 2026-12-08). The password never reaches a log; the stored value is the
  werkzeug hash of base64(password). The password comes from `bootstrapRandom` (`crypto/rand.Reader`; tests replace
  it).
- Lab deviation (fork defect F-ADM-1 in `audits/fork_defects_for_production.md`): the fork opens the target with
  `O_WRONLY|O_CREAT|O_TRUNC, 0o600` (`auth.py:189`), which writes through a symlink planted at the target and keeps
  an existing file's mode. The lab writes a new file beside it (`.admin_bootstrap_password.txt.<random>.tmp`,
  `O_WRONLY|O_CREATE|O_EXCL`, 0600), fsyncs it and renames it over the target (`replaceWithPrivateFile`): a symlink
  there is replaced, never followed, and the result is always a fresh 0600 file; a failed step removes the
  temporary file. After the rename it fsyncs the directory, and its immediate parent when the write created the
  directory (only that one level: when `MkdirAll` created several, the higher ones are not synced). The file is
  durable once that directory sync has returned; the file is written, and its directory synced, before the
  superuser row commits (`bootstrap.go:306-314`, corrected in U0, 2026-12-08). Only a failed directory sync (below)
  leaves a window in which a power loss after the commit can still lose the file (the next start takes the
  existing-superuser path and writes no file; recovery: delete the account and start again with
  `ADMIN_DEFAULT_PASSWORD` set; review_round6_fixes R3). A failed directory sync is logged, the file
  stays. Same path and content as the fork (which does not fsync at all).
- Lab deviation (fork defect F-ADM-2): user, tenant and owner membership are created in one `dao.DB.Transaction`,
  and a backfilled tenant and its membership in another. The fork saves the user, then the tenant (no transaction),
  so a failed tenant step leaves a superuser whose generated password was never written, and the next start only
  backfills the tenant. In the lab that failure leaves no row, and the next start creates the admin and writes the
  file. "Added tenant for email" is logged only after the commit.
- Scope of the hardening: it covers only the unset case. The shipped `docker/.env` sets
  `ADMIN_DEFAULT_PASSWORD=admin` (`docker/.env:292`, as in ragflow_p1 and upstream), and the stock
  `docker/docker-compose.yml` runs the standalone process (`command: []`, `:26`) with `env_file: .env` (`:41-42`),
  whose admin service bootstraps, so a stock Docker deployment still creates `admin@ragflow.io` with the password
  `admin`. Blanking it there is an operator decision (a deviation from the fork); the lab's own compose
  supplies a secret env file instead.
- Existing superusers: every `is_superuser` row counts, whatever its `status`; none active refuses the start; the
  first row whose email equals the configured one exactly (active or not) is the default admin and gets its tenant
  only when no `tenant` row has its id (any status); no such row refuses the start, naming the existing emails.
  Upstream filtered `status = 1`, refused when any superuser was inactive, checked `user_tenant` instead of
  `tenant`, and passed silently on a mismatch. The refusal text drops the fork's Python migration command. A
  database error on the tenant lookup refuses the start (the fork's `get_by_id` swallows it and inserts).
- Every bootstrap error stops the admin server (upstream logged and served on).
- The bootstrap tenant uses `createOwnerTenant` (parser list) and `withConfiguredDefaultModels` (Go's configured
  default models, written on the owner `user_tenant` row since D15, L38), and its owner membership gets an id (upstream inserted an empty primary key). Its name is
  `<nickname>‘s Kingdom` with U+2018, as the fork's `add_tenant_for_admin` and upstream Python wrote it (upstream Go
  used an ASCII apostrophe, here and in `UserService.Register`; both sites changed, review_round6 B3). The v1.1.0
  admin create path writes the same suffix, and the tag's `TestCreateUserNickname`
  (`internal/admin/user_create_test.go:21`) asserts it (`:87`, the one line it differs from the tag).
- `internal/server/config` no longer reads `DEFAULT_SUPERUSER_*` (it held the password in the config of every mode,
  rejected emails `net/mail` refused, and `GetEnvDefaultSuperUserNick` returned the email). Both env listings show
  only `DEFAULT_SUPERUSER_EMAIL`, never a password; the admin listing shows it raw with the default, as the fork's
  `EnvironmentsMgr.get_all` does.
- On a rebase: keep this file's rule and the error return in `internal/admin/server.go` (`:100`); an upstream change to `InitDefaultAdmin`
  or to `DefaultSuperUser` in `environments.go` must not bring back a literal password or a second resolution path.
- Pins (`internal/admin/bootstrap_test.go`, each mutation-checked): `TestBootstrapIdentityFromEnv`,
  `TestBootstrapRefusesBlankIdentity`, `TestBootstrapPasswordPrecedence`, `TestBootstrapGeneratesARandomPasswordFile`,
  `TestBootstrapRandomPasswordIsTokenURLSafe18`, `TestBootstrapPasswordFileLocation`,
  `TestBootstrapPasswordFileWriteFailureRefusesTheAdmin`, `TestBootstrapNeedsInitSuperuserToCreate`,
  `TestBootstrapRefusesWhenNoSuperuserIsActive`, `TestBootstrapBackfillsTheConfiguredAdminsTenant`,
  `TestBootstrapKeepsAnExistingTenant`, `TestBootstrapRefusesAConfiguredEmailNoSuperuserHas`,
  `TestBootstrapCreatedMembershipHasAnID`, `TestBootstrapPasswordFileReplacesWhatThePathNames` (symlink, dangling
  symlink, existing 0644 file), `TestBootstrapPasswordFileFailedReplaceLeavesNoTemporaryFile`,
  `TestBootstrapTenantFailureLeavesNoSuperuser`, `TestBootstrapBackfillFailureLeavesNoTenant`,
  `TestBootstrapRefusesOnATenantLookupError`, `TestBootstrapPasswordComesFromCryptoRand` (a `math/rand` source or
  call fails it), `TestAdminEnvironmentsListTheSuperuserEmailButNoPassword` (restores `server.Init`'s global
  configuration with `server.SaveConfig`), `TestBootstrapPasswordFileSyncsItsDirectory` (which directories are
  synced, after the rename; a failed sync), `TestRegisterNamesTheTenantAsTheForkDoes` (`internal/service`). Not
  pinned: admin `Run` returning the bootstrap error; the temporary file's `O_EXCL` (its random name cannot be
  planted in a test) and its `Sync`; that a directory fsync makes the rename durable (needs a power cut).

## L34 — Python repr and json.dumps text in upstream Go goes through `internal/pyvalue` (lab fix of upstream Go, 2026-10-10)

Upstream Go hand-wrote Python's `repr()`/`str()`/`json.dumps` in several places, each diverging from production's
CPython 3.13.11 (review_pyjson.md finding 4, review_round6.md A1-A10). The lab builds the json.loads value
(`pyvalue`'s model: `*big.Int` for an int, `float64`, `*pyvalue.Dict` in key order) and prints it with
`pyvalue.Str`/`Repr`/`StrRepr`/`FloatRepr`/`JSONDumps` (byte-identical to CPython for every code point and the
probed doubles; `JSONDumps` is json.dumps(ensure_ascii=False) with the default separators):

- `internal/service/dataset/helpers.go` `pythonStringListRepr` (str() of the `ids` list) in `ListDatasets`, and
  `internal/handler/document.go` `parseDocumentListOptions`: both use the fork's text
  `Should not provide both 'id':{id} and 'ids'{ids}` (`dataset_api_service.py:845`, `document_api.py:1022`; no
  colon after `'ids'`). The handler does not reproduce the fork's order of checks or its raw `getlist("ids")`.
- `internal/service/agent.go`: `pythonHistoryRepr` (str() of the output canvas.py appends to `sys.history`; the key
  order `pythonOutputKeyPriority` reconstructs stays Go's) and `renderUserHistoryValue` (add_user_input:
  json.dumps of a dict query with `", "`/`": "`, str() of anything else). The query arrives through encoding/json
  (float64; threading the JSON text through `RunAgent`'s callers is not local, so int and float stay
  indistinguishable): dict keys print sorted; an integral number with abs <= 2^53 (where every integer literal decodes
  exactly) prints as an int (`3`), so a float literal with an integral value there (`3.0`) prints `3` where the fork
  prints `3.0`; -0.0 and anything larger print as Python's float repr (`-0.0`, `1e+16`, `6.02e+23`, `1e+300`), so an
  integer literal `-0` prints `-0.0` (fork `0`) and one above 2^53 prints as the float64 it decodes to: as a float
  (`10000000000000000` -> `1e+16`), or as an int when it rounds to 2^53 (`9007199254740993` ->
  `9007199254740992`). Review_round6_fixes R2: the unbounded int conversion printed `6.02e23` as 24 digits and `1e300` as 301.
- `internal/service/document/document_dataset_update.go`: `UpdateDatasetDocumentRequest.UnmarshalJSON` keeps each
  field's JSON text, and the pydantic messages render the field as json.loads makes it (`pyInput`): `progress`
  (`ge=0` and `le=1`, Value `2` for `2`, `2.0` for `2.0`, `10000000000000000`, `1e+16`), `meta_fields` (checked in
  key order; bools are valid, `isinstance(True, int)`; ints and floats as written, `-0` -> `0`). A request built in
  code (no JSON text) renders its Go values. `ValidationValue` is the 128-character Value cut, also used by the
  `chunk_method` message (with the unstripped input, as the fork prints it) and the handler's type-error Value
  (`internal/handler/document.go`: str() of the json.loads input, `['a', 1, 2.0, None, True]`). `MetaFields` is
  decoded again from the last exact `meta_fields` text, so the stored dict is the validated one (encoding/json
  merged a repeated key or a case alias such as `META_FIELDS` into one map; review_round6_fixes R1). The field
  errors are UpdateDocumentReq's ValidationError (`fieldErrors`): every failing field's line in the model's order
  (`max_length=65535` code points on `name`, `chunk_method` and `pipeline_id`, fix round 9; `enabled`,
  `chunk_count`, `token_count` and `progress` bounds; `meta_fields`), joined by `"\n"`, before the immutable-field
  guard, the name, then validate_chunk_method's empty string (`null` passes); the explicit null name stays first,
  as the fork's route checks it (fix round 7).
- The `chunk_method` vocabulary on this upstream-profile PATCH route follows upstream v1.1.0's registry (WP17 U3,
  PLAN §1 L34, RV-4; `document_dataset_update.go:638-658`): after the empty-string refusal (`:643-645`) and the
  lab's visual/presentation check (`not supported yet`, `:647-649`), a non-null value must pass
  `registry.IsValid`, which trims (`pipeline/builtin_registry.go:215-225`), else `unknown builtin parser_id: <trimmed
  value>` (`document_dataset_update.go:655-657`). `naive` passes through the alias to `general`; `audio` passes; `knowledge_graph` and `tag`
  are refused on this route. A padded known name is accepted and stored trimmed (`service/parser_mode.go:85`;
  `TestUpdateDatasetDocumentPaddedChunkMethod`, `document_dataset_update_r7_test.go:198`). The tag's
  `TestUpdateDatasetDocumentRejectsUnsupportedFileFamilyBeforeWrites` differs from the tag only in the expected text
  (`document_dataset_update_test.go:161`, `not supported yet`). The check also runs for fork-profile documents: it
  sits in `validateDatasetDocumentUpdate` (`document_dataset_update.go:604`, called at `:277`), and the by-name
  refusal (`dao.ErrForkDocumentPatch`, L38) follows it (`:283`), so a fork document with a non-empty `chunk_method`
  the registry does not know is answered `unknown builtin parser_id`. Behaviour change (WP17 U3, F-R3-3; recorded in
  U14): an unknown non-empty `chunk_method` is no line of the multi-field error. The registry check runs last: a
  null name (`:615-617`), a field error (the multi-field message, `fieldErrors`, `:874-934`, checked at `:618-620`),
  an immutable field or the name check (`:624-637`) and the visual/presentation refusal (`not supported yet`,
  `:647-648`) each answer first; only then does an unknown value answer `unknown builtin parser_id` (`:655-657`).
- `internal/syncer/connector/rest_api.go`: `restAPIPyValue` makes the json.loads value of a decoded field (a
  `json.Number` integer literal is an int, `-0` is `0`; a map's keys sorted, encoding/json keeps no key order);
  `restAPIValueText` is str() of it, `coerceRestAPIToText` is `_coerce_to_text` (json.dumps of a list or a dict).
  The fallback document id hashes `restAPIItemRepr`, repr(item) (fix round 7; `restAPIStableText` with its own
  float and quote text is gone). The `number` hint is float() (`pyvalue.ParseFloat` for a str: Unicode whitespace
  and digits, underscores, inf/nan; a bool is 1/0) then `int(num)` for every integral finite value (`*big.Int`,
  unbounded; it was int64 below 1e15), the `date` hint parses a str after `str.strip()` and a bool as a timestamp,
  a metadata number is the json.loads int or float (it was int64 for an integral value below 1e15), and the
  semantic identifier is `pyvalue.Strip` and the first 100 code points, with `_strip_html`'s `\s` as
  `str.isspace()` (RE2's `\s` is ASCII and lacks `\v`). Lab deviation (fix round 8, review_round7 N1): a non-finite
  metadata float (`inf`, `-inf`, `nan`: a `number`-hinted `"inf"`/`"1e400"`, an out-of-range literal) is `nil` in
  `Document.Metadata`, where the fork's `_item_to_document` keeps the float. The stored record is the fork's:
  production writes the doc-meta point through qdrant_client over REST (`prefer_grpc: false`), whose pydantic
  `to_json` sends `null` (probed in ragflow_test, qdrant-client 1.18.0, pydantic 2.12.5), and encoding/json
  refuses ±Inf/NaN. A list or dict holding one stays json.dumps text (`[Infinity, "x"]`), as the fork's. The
  Qdrant, SereneDB and Infinity metadata writers encode the record before deleting or overwriting the stored one,
  and return the encoding error (SereneDB wrote `{}`, Infinity `""` over it; Qdrant deleted it first). Infinity's
  `UpdateMetadata` encodes the incoming fields before it reads the stored record (fix round 9): the merged record
  holds every incoming value and the stored ones are decoded JSON, so this refuses exactly what the write would.
- Ledger note, re-keyed REST documents (11d00069e and review_round6 A1, accepted by the main session 2026-10-10):
  11d00069e's message said only `restAPIStableText` feeds document ids; the configured `id_field` id
  (`hash128("rest_api:" + str(raw_id))`) changed too. Since review_round6 it is the fork's id: str() of the typed
  value, repr() of a list or a dict. Ids that change against the pre-11d00069e lab: a non-integral float id with
  1e6 <= abs < 1e16 (`1000000.25`, was `1.00000025e+06`), an integer id `-0` (now `0`), every list or dict id (was
  json.dumps, now the Python repr), and a `string`-hinted wildcard id holding a JSON null (`""`, was `None`). The
  content fingerprint (`_coerce_to_text` of float, list or dict content fields) and the semantic identifier (str()
  of the first content field) change with them for such values. The first sync after the upgrade re-keys those
  documents: the old documents stay as orphans, and a resumed checkpoint answers `ErrSyncResumeInvalid` and
  restarts the window. Production runs the fork and the lab has no REST connectors, so nothing is re-keyed in
  practice. A dict id with more than one key matches the fork's id only when the response lists its keys sorted.
  Review_round6 also changed, unrecorded until review_round6_fixes R4: (a) a `date`-hinted JSON null reached through
  `[*]`/`[n]` (a plain null field never reaches the hint) was `None` and is now no value, so such an id falls back to
  the item hash; (b) a `string`/`date`-hinted list or dict id was the single-quoted stable text and is now repr();
  (c) a `string`-hinted null list item in a content or metadata field was `None` and is now `""` (`x, None` ->
  `x, `). Fix round 7 re-keys or re-fingerprints further, all toward the fork's values: every fallback id (no
  `id_field`, or a null one) whose item holds a non-integral float with 1e6 <= abs < 1e16, a str with `'` or a
  character repr() escapes (U+2028, …), an integer literal `-0` (stable text `-0`, repr `0`) or an out-of-range
  float literal such as `1e400` (stable text `1e400`, the json.Number fallback; repr `inf`), the text of the item
  hash is now repr(item); `number`-hinted values that
  are integral with abs >= 1e15, bools, or strs Go's ParseFloat read differently (`1e400` is now inf, Unicode digits
  and whitespace); `date`-hinted strs with Unicode whitespace and bools; integral float metadata (`2.0` stays a
  float) and integer metadata from 1e15; semantic identifiers longer than 100 bytes but not 100 code points, or
  around which `str.strip()` and `strings.TrimSpace` differ (U+001C..U+001F), or holding non-ASCII whitespace
  inside markup.
- On a rebase: an upstream change to these functions must keep the `pyvalue` calls, not bring back a local
  approximation. Pins: `TestPythonStringListRepr`, `TestDatasetServiceListDatasetsRejectsIDAndIDsTogether`,
  `TestDocumentListRefusesIDAndIDsWithTheForksText`, `TestAgentHistoryRenderingMatchesPythonShapes`,
  `TestUpdateDatasetDocumentPythonValueMessages`, `TestUpdateDatasetDocumentTypeErrorValueIsPythonStr`,
  `TestRestAPIPythonText`, `TestRestAPIItemToDocumentIDsAreTheForks` (fork ids probed in ragflow_test),
  `TestJSONDumpsIsPythonJSONDumps`, and from fix round 7 `TestAgentHistoryRenderingKeepsLargeAndNegativeZeroFloats`,
  `TestUpdateDatasetDocumentFieldErrorsAreTheForks`, `TestUpdateDatasetDocumentRequestMetaFieldsIsTheLastExactKey`,
  `TestRestAPIItemToDocumentIsTheForks` (31 items through the fork's `_item_to_document` in ragflow_test; its
  non-finite metadata rows, and a 32nd item, read the stored null since fix round 8),
  `TestRestAPIHash128AndItemRepr`, `TestParseFloatIsPythonFloat`, and from fix round 8
  `TestUpdateMetadataRefusesAnUnencodableRecordBeforeDeleting` (Qdrant), `TestUpdateMetadataRefusesAnUnencodableRecord`
  and `TestInsertMetadataRefusesAnUnencodableRecord` (SereneDB), `TestMetadataWritersRefuseAnUnencodableRecord`
  (Infinity: the helper, `InsertMetadata`, and since fix round 9 `UpdateMetadata`, which encodes the incoming
  fields before it checks out the database) (each mutation-checked), and from fix round 9
  `TestUpdateDatasetDocumentMaxLengthIsTheForks`.

## L35 — Answer mode runs reviewed copies of the fork's chat route; RC-21's `rerank_fallback` key moves with Go's strict decoder (W2b, 2026-10-22)

`vision_sidecar/canonical_answer.py` (contract `vision_sidecar/ANSWER.md`, `fork-answer.v1`) runs the fork's chat
turn from reviewed copies, because the route module cannot be imported (`api.apps` calls `init_settings()`):
`run_turn` copies `session_completion` (`chat_api.py`), with `_get_bool_request_flag` and `_sanitize_json_floats`;
`error_body`, `get_json_result`, `get_error_data_result` and `get_data_error_result` copy `api/utils/api_utils.py`
(`server_error_response` and its helpers build Quart responses). The copies live outside the vendor tree, so the
manifest's `lab_change` records cannot hold them.

- Why: the answer worker must answer what the fork's route answers (event payloads, error bodies and HTTP status,
  the shadow state its `finally` saves), and a re-vendor that changes the route must not leave a stale copy.
- Anchors: `canonical_answer.run_turn`, `error_body` and the helpers; `AnswerWorker.handle` (frames, drain and
  retirement); `main`.
- Pins: `test_canonical_answer.RouteCopyDriftTests` digests every copied vendored function (`ast` source segment,
  sha256). A re-vendor that moves a digest: re-review the copy against the new source, then update the digest in
  the same commit. The behaviour pins are `AnswerWorkerTests`, `AnswerRetireTests`, `LabDatabaseTests` and the host
  validator and error-body tests (lab-runtime suite, `vision_sidecar/README.md`).
- RC-21: answer mode's `final` and `error` frames carry `rerank_fallback` (no Go reader yet, W2d). The query half
  (R1) adds `rerank_fallback` to every query `result` frame; Go decodes those frames with `DisallowUnknownFields`
  (`internal/forkquery/route/frame.go`), so the worker key and Go's `WorkerResult` field change in one commit, and
  the api is rebuilt from that commit before the worker change reaches the bind-mounted checkout.

## L36 — Upstream v1.0.0-rc2 merge decisions (D14, 2026-10-23)

Merge `58fc184ee` and its follow-ups; per-hunk log `audits/vision_critical_path_20261018/d14_rc2_merge_log.md`.

- Server modes live in `internal/server/api`, `internal/admin`, `internal/ingestion/ingestor`, `internal/syncer`
  and `internal/server/chatter` (v1.1.0 layout). The fork's retrieval, admission, validate and answer startup is
  `internal/server/api/fork_{retrieval,admission,answer}.go`, called from `Run` (`server.go:114-147`) before
  `router.NewRouter` (`:227`); `r.SetForkRetrieval` follows it (`:263`). Admin `Bootstrap` runs after
  `runServer` has set the logger (`internal/admin/server.go:98-100`, L33). The L32 syncer note is in
  `internal/syncer/server.go:59-61`.
- L30: the fork chat guard in `ChatPipelineService.AsyncChat` runs before upstream's agentic branch
  (`agent_mode` or reasoning level 5 -> `agenticRag`, which searches through its own corpus tools). Pin:
  `TestAgenticChatIsRefusedBeforeTheAgent` (mutation-checked: the guard after the branch lets the chat run).
  On a merge, check every new early return in `AsyncChat` against the guard.
- Upstream permission checks run before the lab's fork guards (retrieval adapter, dataset navigation, dify,
  search). Lab fixtures seed the tenant's `owner` row (`user_tenant`, user id = tenant id) because rc2 derives
  a dataset's owner from it; a lab DB tenant without exactly one active owner row cannot reach its datasets.
- L7 and L16 hold against rc2: upstream switched `mergeDocMetadata`/`UpdateMetadataTo` to "incoming values
  replace" and stopped zeroing counts at run start (af753b4e4). Both are not taken; upstream tests that pin them
  were set to the fork's answers (`TestProcessChunksForPipeline_PreservesTypedMetadata`: the vendored
  `update_metadata_to`'s own result; `TestPrepareValidatedRunResetsDocumentProgress`: zeroed counts). Since
  v1.1.0, `BatchUpdateDocumentMetadatas` reads the record by search and writes a changed record back whole, or deletes its last keys (L6).
- `parser_config`: rc2 drops unscoped (flat) keys on the upstream routes and its first `--migrate`
  (`migrateIngestionParserConfigs`, marker `v1.0.0-rc2`) rewrites `knowledgebase.parser_config` and
  `document.parser_config`. Fork paths read `fork_dataset_profile` / `fork_document_config` only. The lab's
  pydantic-format value checks on the upstream PATCH route are gone with upstream's flat validator.
  `dataset.UpstreamParserConfig` is the one builder of the upstream column for upstream create, fork create
  and the lab-data importer (parent_child scoped onto the chunker node, no flat key).
- `Upsert` of a synced document has no outer per-document lock: upstream's `acquireSyncDocumentLock` blended
  into the lab's L32 rewrite and deadlocked `TestSyncUpsertInterleavedAttemptsCommitOnePair`; upstream's helper
  (`sync_document_lock.go`, `dao/mysql_session.go`) is deleted (review r1). Upstream's sync scenarios against the
  L32 design (WP17 U3 fix batch, R6): metadata across revisions, publish against publish
  (`43ee1ef65:internal/service/document/sync_document_test.go:351-426`), is covered within one syncer process (L32's
  assumption), because the lab writes metadata under the parse lock; the skip path's stale writes are settled by
  RC-593 (L32). Open: a metadata-only change under an unchanged hash; the ack of an overtaken revision (the lab
  answers Skipped, `commitSyncDocument`, `sync_document.go:324-334`; the tag's test expects an error,
  `43ee1ef65:internal/service/document/sync_document_test.go:302-322`); and cross-process publish ordering (the tag
  serialised with a MySQL session lock, `43ee1ef65:internal/service/document/sync_document.go:83`; across two syncer
  processes one attempt's source can end paired with another attempt's metadata).
- Index-mode embedding config: `ModelFactory.ResolveForkIndexModel` (`internal/service/fork_index_model.go`);
  `MaxTokens` is upstream's `ContextLength`.
- `DocumentDAO.GetByNameAndKBID` lives in `internal/dao/fork_profile.go` (the fork PATCH's duplicate-name rows).
- Build: rc2 pins office_oxide 0.1.12 (pdfium 7809, pdf_oxide 0.3.73, ORT 1.29.0). rc2's `build.sh` deletes a
  mismatching native dir: build a tree with other pins from its own `GO_LAB_BUILD` root.

## L37 — Fork chats run in the lab's answer workers; Go owns the route shell and the writes (W2d, 2026-10-24)

Rule. With `fork_sidecar.answer.workers > 0` (which needs `query.workers > 0`: the answer pool shares the query
route's delegation registry and read gateway), a chat over fork-profile datasets on `POST /api/v1/chat/completions`
runs the fork's route steps and `async_chat` in long-lived answer workers (`vision_sidecar/canonical_answer.py`, L35;
contract `vision_sidecar/ANSWER.md`). Go decides the route, refuses what it does not serve, registers the
delegation, owns every write and relays the worker's frames:
- Raw body. The handler reads the body once (`c.GetRawData`), decodes the map with one `json.Decoder.Decode` (gin's
  single-value semantics) and passes the bytes to `ChatSessionService.ChatCompletions` as `forkBody`. Since v1.1.0 a
  dialog channel's turn reaches the same handler (`ChatChannelRESTClient.HandleIncomingMessage` posts to
  `/api/v1/chat/completions` with `channel_context`, `chat_channel_rest.go:34-76`; an agent channel posts to
  `/api/v1/agents/chat/completions` instead, `:63-66`); the handler then sets
  `forkBody = nil` (`handler/chat_session.go:280-286`), so a channel turn is never served (G1-c;
  `TestChatCompletionsWithholdsTheForkBodyOnAChannelTurn`).
- Predicate, before any write, for existing and new sessions alike (the session chain is split: session checks,
  then the predicate, then the upstream create). Dataset rows come from an injectable reader (default
  `route.DBStore` on `dao.DB` at call time; a nil database is an error by name). In this order (`forkRoute`): no
  profiled row → upstream path; a profiled row on an entry that passes no body → `dao.ErrForkChat`; a row that
  matches a dialog id only under the database collation → `dataset_id_spelling`; a mixed set → `fork_profile`; no
  answer workers → `dao.ErrForkChat`.
- Refusals (`forkanswer.LabError`, text `lab refused <code>: <reason>`, `Unwrap` → a code-102 `CodedError`): the
  W0 §6 set (`invalid_messages`, `question_and_messages`, `no_store_history`, `pass_all_history`,
  `chat_model_override`, `client_tools` (RC-258: the body carries `tools` or `toolcall_session`, any value), `tts`,
  `use_kg`, `sql_retrieval`, `web_search` (a provider the fork's
  `has_web_search_provider` knows and the request's flag true), `reasoning` (RC-251: the fork's `reasoning_enabled`,
  the body key when present, else the dialog's `prompt_config.reasoning`; on when truthy and not `"0"` after
  trimming), `keyword`,
  `toc_enhance`, `tag_kb_ids`, `attachments`, `vision_rerank`, `meta_data_filter_auto` (method `auto` or `semi_auto`),
  `visual_graph_harvest`, `parser_config`) plus `stream_flag` (a `stream` value whose Python truth value differs
  from the handler's mode, e.g. null). `reference_metadata`, the manual meta filter and `cross_languages` (P-XLANG
  U1: the answer worker's vendored `dialog_service` translates) are served. Every refusal is
  decided before any write.
- Turn order (`service.forkTurn`): `Register` (deadline = now + `answer.timeout` (the 3600 s outer cap) +
  `route.WriteMargin`; moved by `Delegations.Extend`, below) → the
  session row if new → the question (built from a `UseNumber` decode of the body, so large integers survive) →
  `Pool.Stream`; `Release` is deferred. A `Register` failure writes nothing. `Delegation.Documents` is nil: reads
  stay inside the dialog's datasets (the fork's chat scope exceeds the request's `doc_ids`). The worker's doc-meta
  reads (`settings.docStoreConn`) go through the gateway under the turn's token.
- Relay (`service.forkRelay`): each `event` goes out as `{"code": 0, "message": "", "data": …}` built by byte
  concatenation (no re-marshal, no HTML escaping); a keepalive goroutine sends `: keepalive` after 15 s of silence,
  is reset without blocking and is stopped and joined before every terminal frame and on every exit (the handler
  closes the stream channel when the call returns). Fork sends are bounded: events by the stream context (ended
  by a named cause, below), frames after the stream by `route.WriteMargin` on the request context, each keepalive
  by one interval; the upstream `sendOrCancel` only stops on the request context.
- Silence bound (inv-199a, the fork's relay `chat_api.py:178-237`): the stream context has no deadline; it is a
  `context.WithCancelCause` context. The worker's `bound` frame (stream turns only, ANSWER.md "Liveness frames")
  stops the outer-cap timer (`answer.timeout`, `time.AfterFunc`; firing first is the deadline) and arms the
  silence clock with the dialog's bound; every `event` and `alive` resets it and moves the delegation to now +
  bound + keepalive interval + margin (bound 0: 100 years, never cut). The clock is checked only on the
  keepalive's ticks (alive frames do not reset the keepalive); silent ≥ bound → cause `errForkSilent`, the
  worker killed, `: stream closed after producer went silent` and the end of the stream (no end frame, nothing
  persisted: inv-199b). `draining` stops the clock and the outer cap, moves the delegation to the drain bound and
  starts `answer.drain_timeout` (cause `errForkDrainTimeout`); past it Go answers from the draining frame through
  the terminal paths. The pool returns a cancel cause as itself (`ErrDeadline` only for a deadline or a bare
  cancel); `answer.queue_timeout` bounds the wait for a worker only (`worker.ErrQueueTimeout`).
- Outcome order: client gone → `client_disconnected`; a gateway refusal recorded for the token → `gateway_refusal`;
  then, on a stream error, by `context.Cause`: silent → the fork's comment; drain timeout → the draining frame's
  answer; any other ended stream context → `worker_deadline`; other pool errors → the Q1 failure codes. A terminal
  that arrived without a stream error is served even when the context has just ended.
- Writes: one `UpdateByID` per turn holding the worker's `persist` (message + reference) on `final` and on stream
  `error` phase `generate`; a failed save fails the turn `worker_result`. Disconnect, deadline, worker failure,
  `refused` and `boundary` write no assistant row. A setup error is one `data:` frame without the end frame; a
  non-stream answer or error is written verbatim with `c.Data` (`forkanswer.RouteSuccess` / `RouteError`). A
  non-empty `rerank_fallback` is logged and marked `"rerank_fallback": true` on the end frame or the non-stream
  body, never stored.
- Pool. `worker.Pool.Stream` is additive: `Call`, `call` and `exchange` behave as before. It checks seq, request id
  and frame kind (`Config.StreamFrames`: the answer pool's `bound`, `alive`, `draining`; no other pool admits
  them), bounds events at 16 MiB and terminals at 64 MiB, kills on context end and on an `onEvent` error,
  returns the lease even when `onEvent` panics, requires a boolean `retire` and kills a retiring worker before its
  lease returns.
- Other chat entries keep the refusal (L30): `ChatbotCompletion` before its first write; a channel turn in
  `PrepareChatChannelCompletion`, which refuses a dialog over fork-profile datasets by name (`dao.ErrForkChat`)
  before `GetOrCreateForChannel` writes the channel session (`chat_channel_context.go:85-97`, C23, called from the
  completion handler at `handler/chat_session.go:250`); the OpenAI route through `AsyncChat`'s backstop guard.

Why. RFC :17/:25/:29 keep answer construction and citations in Python and the history writer in Go (no terminal
recheck under D6, RFC amendment). The refusal-before-write order keeps a refused or failed turn from leaving rows
that the fork would not have written; the bounded sends keep one stalled client from holding the only worker.

Anchors: `internal/forkanswer` (`Start`, `AnswerFrame`, `DecodeTerminal`, `LabError`, `Service`),
`internal/forkquery/worker` (`Pool.Stream`, `process.stream`), `internal/service/chat_fork.go` (`forkRoute`,
`forkRefusals`, `forkTurn`), `internal/service/chat_fork_stream.go` (`forkRelay`, `forkPersist`,
`startForkKeepalive`, `forkSilence`), `internal/forkquery/registry.go` (`Extend`), `internal/server/api/fork_answer.go`
(`startForkAnswer`), config `fork_sidecar.answer.{workers,queue,startup_budget,timeout,queue_timeout,drain_timeout,
max_rss_mib,endpoints,db_user,db_max_connections}`.
Design and reviews: `docs/develop/audits/vision_critical_path_20261018/w2d_design.md`, `review_w2d_*`; inv-199a:
`r35_3b/inv199a_design.md` ("Frozen" section), `review_inv199a_*`.

Pins: worker `TestStreamRelaysEventsThenTerminal`, `TestStreamProtocolViolationsReplaceTheWorker`,
`TestStreamDeadline`, `TestStreamMemoryAfterTheTerminal`, `TestStreamRetireReplacesTheWorker`,
`TestStreamConsumerError`, `TestStreamOnEventPanicReturnsTheLease`, `TestStderrGrammarReadsRetirement`;
forkanswer `TestStartFrame`, `TestDecodeTerminal`, `TestPoolAnswerer`, `TestLabErrorForms`; config
`TestParseForkAnswerConfig`; api `TestForkAnswerWiring`; service `TestChatCompletionsUnservedForkChatRefusesBeforeAnyWrite`,
`TestChatCompletionsMisspelledDatasetIDRefusesBeforeAnyWrite`, `TestChatCompletionsMixedDatasetsRefuseForkProfile`,
`TestChatCompletionsNonForkDatasetsKeepTheUpstreamPath`, `TestForkRefusals`, `TestForkRefusalsStreamFlag`,
`TestForkTurnOrder`, `TestForkTurnRegisterFailureWritesNothing`, `TestForkTurnFrame`, `TestForkTurnDelegation`,
`TestForkTurnUnreadableRowWritesNoQuestion`, `TestForkStreamRelaysEventsAndSavesPersist`, `TestForkKeepalive*`,
`TestForkTurnDeadlineEndsBlockedSends`, `TestForkRefusalOutranksTheDeadline`, `TestForkFinalAtTheDeadlineIsServed`,
`TestForkFailedSaveFailsTheTurn`, `TestForkCancelledSendsNeverBlock`, `TestForkPostStreamFailureIsNotResent`,
`TestChannelCompletionRefusesForkChatBeforeTheSession`, `TestChatbotCompletionRefusesForkChatByName`; handler
`TestChatCompletionsForkRefusalAnswersCode102`, `TestChatCompletionsForkRouteBodies`; forkquery
`TestAdmittedCounters`; inv-199a: worker `TestStreamLivenessFrames`, `TestStreamCancelCause`,
`TestStreamQueueTimeout`; forkanswer `TestPoolAnswererLivenessFrames`, `TestPoolAnswererLivenessProtocol`,
`TestDecodeDrainingKinds`; forkquery `TestRegistryExtend`, `TestRegistryExtendConcurrentReads` (`-race`); service
`TestForkSilence*`, `TestForkDrainingStopsTheClock`, `TestForkDrainTimeoutAnswersFromDraining`; sidecar
`test_canonical_answer` `test_inv199a_*`, `test_alive_is_throttled_*`, `test_a_draining_frame_that_does_not_encode_*`.
Every pin was mutation-checked (`w2d_slice{A,B,C}_impl.md`, `r35_3b/inv199a_impl.md`). On a merge, re-check that no
new write in `ChatCompletions`, `ChatbotCompletion` or `PrepareChatChannelCompletion` precedes its fork check.
- RC-37 (r36, fork inv-214): `UpdateChat` (PUT) merges the submitted `llm_setting` over the stored one
  (`mergePutLLMSetting`, a port of the fork's `_merge_put_llm_setting`): a submitted `null` removes the key, an
  omitted key is kept, a submitted value drops its stored enabled switch, and only submitted model pairs are
  normalized. PATCH keeps its own merge. Every web PUT caller sends removed keys as `null` through
  `withRemovedLlmSettingKeys` (`chat-settings.tsx` and the multi-model card's Apply); ship the web with the Go PUT,
  never before it. Pins: `TestChatPut*`, `TestChatPatchKeepsItsMerge`, jest `llm-setting-put-body`,
  `chat-settings-save`, `next-multiple-chat-box`.

## L38 — Upstream v1.0.0-rc3 merge decisions (D15, 2026-11-03)

Merge `0aef34f67` (lab tip `7030143dd` + rc3 `03c124615`) and its follow-ups through `83d304038`, merged into main as
`c71bb283b`. Plan `audits/vision_critical_path_20261018/d15_rc3_plan.md` (r2 + §12 operator decisions); per-hunk log
`d15_rc3_merge_log.md`; invariant check `d15_invariant_verification.md`; migrate dry run `d15_migrate_dry_run.md`;
branch reviews `review_d15_branch_r{1,2}.md`.

- Tenant default models (option A). rc3's `migrateTenantDefaultModels` (marker `v1.0.0-rc3.dev5`) copies the tenant's
  default-model columns onto its owner `user_tenant` row and drops them from `tenant`. Every lab reader goes through
  `dao.TenantDefaultModels` (owner row: role `owner`, else `user_id = tenant_id`; status `1`; none = empty
  defaults), with the same rule as rc3's `GetOwnerByTenantID`. Readers: forkrun `Input.Defaults` (set by `Runner.Run`
  from `Store.TenantDefaults`, and by admission, enrichment and backfill), the Gate F backfill, fork dataset
  create, and the answer frame. Writers of the owner row: admin `createOwnerTenant` + `withConfiguredDefaultModels`,
  `addTenantForAdmin`, the lab-data importer (`mapUserTenant`), and rc3's `CreateUser`/`SetTenantDefaultModels`.
  Answer mode: `forkanswer.AnswerFrame.TenantDefaults` (top-level frame key `tenant_defaults`, never inside
  `request`) carries the dialog tenant's owner-row values. The sidecar's `TenantDefaultColumn`
  (`canonical_answer.py`) answers the 14 fork `Tenant` columns for that tenant only, within the turn. Any other row,
  class access, writes and reads outside the turn raise `schema_divergent`. Shared golden
  `vision_sidecar/testdata/answer_tenant_defaults.json` (Go `TestTenantDefaultsGolden`, Python
  `TenantDefaultsTests`). On the database: `LabTenantDefaultsTests` (the fork's chat default,
  `_resolve_dialog_chat_model_types`, grounder IMAGE2TEXT fallback, `expand_vision_hits` on a migrated DB).
- Fork chat references live on the assistant message rows (rc3 `migrateConversationReferences` drops
  `conversation_reference`/`api_4_conversation_reference`). `forkHistory` reads the session with `IncludeReference`
  and rebuilds one reference per answered turn. `forkPersist` stores the turn's reference on its assistant message.
  The sidecar wire is unchanged (L37).
- The upstream document PATCH and the dataset-document update refuse fork-profile documents by name
  (`dao.ErrForkDocumentPatch`, after rc3's permission checks, before any write; `TestForkPatchIsRefusedByName`).
  The fork PATCH (L31) is unchanged. rc3's `apply_kb` runs only for datasets without a fork profile (`checkForkKB`);
  the fork's apply_kb writes the fork row (`TestIngestWithApplyKBWritesTheForkRow`).
- apply-parser-config on fork datasets (operator decision, plan §12.2; `document_apply_parser_config.go` routes,
  `fork_apply_parser_config.go`, `forksettings/apply_dataset.go`): the fork row gets the dataset's upload snapshot,
  replacing rather than merging (table-column and vision keys kept as the row has them). `parser_id` comes from the
  `get_parser` port (`DocumentParserID`). A change the fork PATCH would reset (method, OCR override, template
  groups) is applied only to documents without parse output; parsed ones are counted in
  `reparse_required_documents`. There is no purge, task, counter or enrichment write. It runs in one transaction in
  L18 lock order and re-checks the update grant on that transaction. Pins (mutation record
  `d15_apply_parser_config_impl.md`):
  `TestForkApply*` (`ChecksPermissionFirst`, `RefusesBeforeAnyWrite`, `RechecksTheGrantBeforeWriting`,
  `FollowsTheL18LockOrder`, `PlansFromTheLockedRow`, `MethodChangeByParseState`, `ConfigResetByParseState`,
  `ConfigOnlyChangeOnParsedDocument`, `CountsAMixedDataset`, `KeepsTheRowsEnrichmentKeys`, `LeavesAnEqualRowAlone`,
  `RollsBackAcrossPages`, `TargetsTheDatasetMethodNotTheStaleTemplate`), `TestDatasetConfigForDocument*`,
  `TestDocumentParserID*`, `TestApplyDatasetParserConfigForkLeavesUpstreamColumns`, handler
  `TestApplyDatasetParserConfigHandlerReportsReparseRequired`, and MySQL
  `TestForkApplyRacingUploadAndPatchDoesNotDeadlockOnMySQL`. Gaps: lock duration on a large dataset is unmeasured; the
  `parser_id` write has no MySQL concurrency pin; strings are English-only. Lab follow-up: uploads into fork datasets
  pick `parser_id` through `resolveDocumentParser`, which diverges from `get_parser` (images, emails, case,
  `.dps/.dpt`).
- `common.SuccessNoMessage` is the fork's `get_result` success envelope (no `message` key) on the fork wire.
- `entity.ModelTypeDecision` is `1<<9` (512), beside the lab's `vision_retrieval` 128 and `vision_rerank` 256 (shared
  model-type bits with the fork). A new upstream type must take a free bit: v1.1.0's `ModelTypeScoring` is `1<<10`
  (1024; WP17 U3 D2, `internal/entity/types.go:46-59`), and no lab row moves. The legacy string map
  `modelTypeStringToBit` takes `decision` and `scoring` from the entity constants (`dao/model_migration.go:66-67`;
  `TestModelTypeStringToBitFollowsTheEntityLayout`).
- Unit 8 (2026-11-17, design `audits/unit8_modeltype_20261117/design.md` v3, operator option (b)): `--migrate` moves
  upstream's stored decision models from bit 128 to 512 once per database. `migrateModelTypeLayout`
  (`internal/dao/model_type_layout_migration.go`) is the first step of `dao.MigrateLegacy` on its non-SQLite branch
  (`database.go:737-741`), ahead of `RunMigrations` and AutoMigrate; since v1.1.0 that baseline runs only on an
  unversioned database (`internal/migration/runner.go:104-116`), and the lab hook never runs it (WP17 U3 G1-a), so it reads the origin
  before the same run creates it: S1 the lab's `fork_settings.backfill` row (by name, any value), S2 column
  `dialog.decision_id`, S3 its own `system_settings` row `model_type.layout` = `vision128-decision512` (never the
  shared version marker). Cells: S3 known = no-op (A); S3 unknown = refuse (B); no bit-128 row = marker only (C);
  S1 = lab lineage, 128 is vision retrieval, marker only unless a `tenant_decision_id` (`user_tenant`, `dialog`,
  legacy `tenant`, each behind `HasColumn`) points at a bit-128 row without bit 512 (D); no S1 and S2 = upstream,
  renumber `(t &^ 128) | 512` with the marker in one transaction after checks E0 (no row with bit 256 or 512), E1
  (no table `fork_dataset_profile`), E2 (no `knowledgebase.parser_config` `tenant_vision_retrieval_id` naming a
  bit-128 row, compared as text) and E3 (no column `tenant.tenant_vision_retrieval_id`) (E); neither = refuse (F). A
  text `model_type` column holding bit 128 refuses. `system_settings` is created before the transaction (DDL commits
  on MySQL). Every refusal writes nothing and lists the rows. A move of the call, a second marker, or a reader that
  infers the layout from the rows breaks this. Pins `TestModelTypeLayout*` (unit) and `TestModelTypeLayout*OnMySQL`
  (P13a, P13b, P17, P21; since WP17 U3, P17 is the sequential re-run of an interrupted baseline,
  `TestModelTypeLayoutRerunBaselineDecidesOnceOnMySQL`, `model_type_layout_mysql_integration_test.go:208-218`). Limits,
  binding on later work (design §9.2):
  - L38-a: an upstream database with decision models that a lab build older than unit 8 had migrated reads as
    lab-written; its decision models stay at 128 unless a `tenant_decision_id` points at one (then refused).
  - L38-b: a fork Python database an upstream Go build had migrated is refused by E0, E2 or E3; without E3 an
    unreferenced fork vision model would be renumbered and frozen by the marker.
  - L38-c: cell F (128 rows, no S1, no S2; a fork database adopted directly) is refused; adopting one needs an
    operator ruling.
  - L38-d: a pre-unit-8 lab `--migrate` that died inside AutoMigrate after `dialog` and before the fork tables
    leaves a database E1 cannot see. Not known to exist.
  - L38-e: the marker is final: the step never reads the rows again; never set it by hand; rows imported from
    another vocabulary afterwards are not examined.
  - L38-f: every apply is preceded by the dry run on a copy and a reading of its row list.
  - L38-g (R2-1): E1 also refuses, on every retry, an upstream database on which a pre-WP17 lab server mode was
    started before its first lab `--migrate` (that server path created the fork tables before it refused). Since
    v1.1.0 a server mode refuses on `NeedsMigration`, which only reads (`cmd/ragflow_server.go:551-566`,
    `internal/migration/runner.go:53-73,131-145`), so a merged build does not create this state. Recovery, named in
    the refusal: after reading the listed rows, drop the Go-created fork tables (`fork_dataset_profile`,
    `fork_document_config`, `fork_object_inventory`, `fork_enrichment_decision`) only if all are empty, then re-run
    `--migrate`.
  - L38-h (WP17 U14, 2026-12-09; `inputs/u2/report_layer2.md:55-56`; PLAN.md:67, D2): on a versioned database
    without the fork tables, `migrateForkSettingsBackfill` returns before it writes the `fork_settings.backfill`
    marker (`internal/dao/migration.go:1554-1556`); `requireForkSettingsBackfill` (`:1494-1501`) then keeps
    `NeedsMigration` true (`internal/migration/runner.go:68`), so every server mode but standalone refuses (standalone runs the same `migration.Migrate`) and `--migrate` does not
    clear it. The fork tables come only from the baseline's AutoMigrate (`internal/dao/database.go:623-624`), so a
    database this build baselined cannot reach this state. A versioned database that a build without the lab tables
    migrated (the foreign-database case, D2) can: a recorded limit, not changed in this merge (read from the code,
    not run).
- chunk_method values on the upstream-profile document PATCH: the builtin registry decides since v1.1.0 (L34).
  `arch_test` whitelists five lab fork files that still use singletons (`internal/ingestion/arch_test.go:81-85`; moving them onto
  `ingestion.Deps` is a follow-up). `resetDocumentTasks` deletes through `DeleteIfTerminal`.
- `--migrate` (marker `v1.0.0-rc3.dev7`) adds, in order: user_tenant dedupe and unique `(user_id, tenant_id)`,
  permissions, the default-model move, the `tenant_model_provider` unique `(provider_name, tenant_id, user_id)`, the
  knowledge-compile queue tables, DSL version columns, and the reference move. All of it runs inside the L18
  migrate lock on the pool, as part of `dao.MigrateLegacy`, the baseline an unversioned database gets.
  The fork tables are untouched (dry run, byte for byte). No sidecar worker mode calls `ensure_model_indexes`. Only
  `harness/oracle_run.py` (and the vendor server/init_data) would re-create the old provider pair index if pointed at
  a lab database.
- Config: rc3 renamed `ingestor.max_concurrent_workers` to `ingestor.concurrent_workers`. An old key is ignored
  silently and the ingestor falls back to 1 worker.
- Build: rc3 pins ORT `onnxruntime-v1.29.0-patch2` (build root `build-rc3`). The lab's rc2 ORT archive was always the
  full build, so plan §1's claim that rc2 lacked the Clip opset-13 kernel was wrong. The cl100k table moved from
  `ragflow_deps/` to `deps/` (`Dockerfile.go-lab-app`, `go-lab-test.sh`). L6: rc3 folded `SetNXErr` into `SetNX
  (bool, error)`.
- Tagged tiers: the unit tier never compiles `integration`/`manual`/`e2e` files. After a merge, typecheck them
  (`build.sh --test-{integration-go,manual,e2e} -run '^$' ./...`); D15 found three stale fixtures this way.
  `pipeline_e2e_test.go` is broken in rc3 itself (`NewEngine` without ctx).
- Superseded: `TestApplyDatasetParserConfigRefusesForkDatasets` (the temporary refusal, removed by the apply slice;
  its mentions in `d15_invariant_verification.md` are historical).

## L39 — Every fork purge moves the dataset's visual-graph token under the fence first; derived rows are detached under a mutex (VG slice, 2026-11-06)

Branch `feat/vg-followup` (units U1-U7, U14). Design `audits/vision_critical_path_20261018/artifact_enrichment/p5/
vg_followup_design.md` v7.1 (§10, §10.1), unit plan `p5/vg_unit_plan.md`. The build side is L40. These rows and keys
exist whether or not the build sweep is on (L40): purges always bump and detach, and markers always accrue.

- **Ledger rows** (`dao/visual_graph_ledger.go`), all in the shared `task` table, no schema change (plan D-a): the due
  marker `visual_graph_due` (dataset row, id `xxh64("<kb>:visual-graph-due")`, `chunk_ids = {"revision"}` new on every
  write, `digest` = the **purge token**, new on every purge); the build row `visual_graph` (L40); the purge-open row
  `visual_graph_purging` (document row, id `xxh64("<doc>:visual-graph-purging")`). Range-ledger readers, the purge
  candidates' ledger branch and the enrichment readers filter other task types. Pins: `TestVisualGraphLedgerIDs`,
  `TestVisualGraphBumpPurgeTokenAndOpenPurges`, `TestVisualGraphMarkDueWritesOnlyForkProfilesAndKeepsTheToken`.
- **Token fence.** `EnginePurger.PurgeDocument` (`forkrun/purge.go`) reads first (inventory, image refs), then its
  first change is `BumpPurgeTokenUnderFence`: raise bump-pending, take the fence lock `forkvg_fence_<kb>` (TTL 2 min,
  wait 2 min whatever the caller's deadline), and in a **new** transaction opened under the lock `dao.BumpPurgeToken`
  (marker upsert with a new token, plus the document's purge-open row), committed before the lock is released and
  the count lowered. Every transaction held under the fence (this bump, the sweep's snapshot and publication, L40)
  runs through `forkrun.FencedTransaction`, bounded at `VGFencedTxTimeout` (30 s) whatever the caller's deadline:
  below the fence TTL (2 min, not renewed), and fence wait + transaction below the bump-pending TTL (3 min), so
  neither lapses under a live purge; a statement still running at the bound is cancelled, the transaction rolls back
  and the purge fails before any change. The bound does not cover the COMMIT itself (go-sql-driver/mysql sends it
  without the context and the DSN sets no read timeout): a stalled COMMIT can outlive the bound, and a bump that
  commits but reports failure leaves its purge-open row for the sweep (review r2 R2-1, recorded) (review r1
  A-F2/A-F3; pins `TestVGFencedTransactionFitsTheFenceAndThePendingCount`, the
  "bump transaction blocks past its bound" cell of `TestPurgeFenceFailureChangesNothing`,
  `TestVGFencedTransactionsAreBounded`). Only then objects, text rows, vision points, the detach, metadata; the success transaction deletes
  the ledger, enrichment rows and decisions and the purge-open row together. A fence wait or bump failure returns
  before any change; any later failure keeps the purge-open row. Pins: `TestPurgeBumpCommitsBeforeTheFirstChange`,
  `TestPurgeFenceFailureChangesNothing`, `TestPurgeFenceOfADeadHolderLapses`,
  `TestPurgeMovesTheTokenWithTheVisualGraphOff`, `TestPurgeLowerFailureAfterTheCommitKeepsThePurgeOpen`.
- **Bump-pending is a counter** `forkvg_bump_pending_<kb>` (`forkrun/vg_lease.go`, `RaiseBumpPending` /
  `LowerBumpPending` / `BumpPending`): +1 before the fence wait, -1 after the commit or the failure (once per raise,
  on `context.WithoutCancel`), TTL 3 min refreshed on each change so a dead purge's increment lapses. Two purges never
  clear each other's priority. A Kvrocks error is an error, never "none pending". While it is above zero the build
  gateway refuses every mutation (L40). Pins: `TestBumpPendingCountsConcurrentPurges`,
  `TestBumpPendingIncrementRefreshesTheTTL`, `TestBumpPendingLapsedCountNeverGoesNegative`,
  `TestBumpPendingSurfacesKvrocksErrors`, `TestBumpPendingCoversEveryWaitingPurge`.
- **Detach under a mutex, filtered writes.** When the tenant text collection exists and the engine implements it,
  the purge runs `DetachDocumentOwner` (`engine/qdrant/visual_graph.go`) under the detach mutex `forkvg_detach_<kb>`
  (`detachUnderMutex`, renewed lease, wait bounded at 2 min whatever the caller's deadline; a timeout fails the purge
  and keeps the purge-open row). The detach is the fork's `detach_document_qdrant_ownership`
  (`detach_document_qdrant_ownership`, vendored `api/db/services/document_service.py:1023`) field for field (`source_doc_ids`, `source_id`, `doc_ids_kwd`; 1,000 per page;
  every page read before any write; Python truthiness for the remaining owners), except that every rewrite and delete
  goes through the filter `kb_id = kb ∧ id ∈ ids`, never bare point ids, so a row wiped concurrently stays deleted;
  then each field is verified empty. The fork serialises nothing (register RC-116); the fork detaches first, the lab
  after the vision delete. Pins: `TestConcurrentPurgesDetachASharedRow` (fails without the mutex),
  `TestDetachMutexTimeoutFailsThePurge`, `TestPurgeDetachNeedsDerivedRows`,
  `TestDetachDeletesSoleOwnedRowsOfEveryOwnerField`, `TestDetachRewritesSharedRowsToTheRemainingOwners`,
  `TestDetachLeavesOtherDatasetsAndOwnersUntouched`, `TestDetachRewriteCannotResurrectAWipedRow`,
  `TestDetachReadsEveryPageBeforeWriting`, `TestDetachFailsWhenARowSurvivesVerification`,
  `TestDetachAndWipeGuardsBeforeWriting`, `TestRemainingOwnersIsPythonTruthy`,
  `TestVGDetachAndFenceWaitsAreBoundedWithoutACallerDeadline`, `TestVGLockKeysAndTTLs`.
- **Purge-open re-run.** `forkPurgeCandidates` (`ingestion/service/fork_document.go`) selects, besides ledger rows
  with a FAILED/STOPPED ingestion task, every fork-profile document with a purge-open row: an OR branch, not ANDed into
  the ledger join; the recheck under the run lease uses the same query. `Runner.Run` (`forkrun/runner.go`) purges
  when `Store.Ledger` has rows **or** `Store.PurgeOpen` reports the row. Pins: `TestPurgeOpenCandidates`,
  `TestSweepFinishesAFailedDeletePurgeOfACompletedDocument`, `TestSweepSkipsAPurgeOpenRowThatVanished`,
  `TestSweepFinishesAPurgeThatFailedAfterTheTextDelete`, `TestSweepFinishesAPurgeAfterADetachMutexTimeout`,
  `TestSweepPurgeOfAFailedTailMovesTheToken`, `TestParseAfterAFailedPurgeLeavesNothingToSweep`,
  `TestRunnerFinishesAnOpenPurge`; `TestEnrichmentRowNeverMakesAPurgeCandidate` still holds.
- **Dataset delete** (`service/dataset/crud.go` `deleteDataset`): after the per-document purges, for a fork-profile
  dataset, `BumpPurgeTokenUnderFence` with no document (also for a dataset without documents), then, after the
  engine and vision deletes, `WipeVisualGraph` (`kb_id ∧ visual_graph_kwd = vg1`, verified 0); then the transaction.
  In it the visual-graph `task` writes (`dao.DeleteDatasetRows`: marker and build row) come **after every L18-ranked
  row** (documents, knowledgebase, profile), the order the fork dataset update writes the marker in, so the two cannot
  wait on each other. A fence or wipe failure returns before the transaction (HTTP 500, as any cleanup failure); the
  dataset survives and a retry repeats the idempotent steps. After the commit the delete takes the fence lock once
  more and wipes again (`wipeVisualGraphAfterDelete`): a build armed on the new token between the bump and the commit
  may have written and published rows; under the fence no build mutation is in flight, and every later one finds the
  knowledgebase row gone. The dataset is already gone, so a failure there is logged, not returned (review r1 A-F4;
  pins `TestDeleteDatasetWipesABuildPublishedBeforeTheCommit`, `TestDeleteDatasetPostCommitWipeFailureIsLogged`).
  Pins: `TestDeleteDatasetRetiresTheVisualGraph`,
  `TestDeleteDatasetFenceRefusalChangesNothing`, `TestDeleteDatasetWipeErrorKeepsTheDataset`,
  `TestDeleteDatasetWithoutForkProfileSkipsTheVisualGraph`, `TestDeleteDatasetFollowsTheLockOrder`,
  `TestWipeVisualGraphDeletesOnlyTheDatasetsMarkedRows`, `TestWipeVisualGraphFailsWhenARowSurvives`.
- **Admin user delete** (`internal/service/user_delete.go` `deleteDatabaseRows`, `:921`): the deleted datasets' marker and build rows go
  (`DeleteDatasetRows`, 1,000 ids per statement) after every L18-ranked row; their `vg1` points went with
  their chunks: on qdrant in the pre-stage's per-dataset store drop (`preStageExternal`,
  `internal/service/user_delete.go:245-249`), on the other engines after the commit in `deleteExternalData` (`:439`, the
  non-qdrant branch `:537-538`). Surviving datasets that lose a COMPLETED ingestion task (a member's
  parse in another user's dataset) get `MarkVisualGraphDue` in the same transaction (R3-2). The statuses that decide
  this are read with every to-be-deleted `ingestion_task` row locked `FOR UPDATE` (`lockDeletedTasks`, after the
  document rows, L18), right before the rows' delete: a parse that completes meanwhile waits for the commit, so no
  COMPLETED task goes unmarked (review r1 A-F1). A RUNNING or STOPPING task refuses the delete there, and a task not
  COMPLETED on a document outside the delete, in a dataset that survives the delete, refuses it in the task phase
  while the document still has range-ledger rows (read `FOR SHARE`): the deleted row would be the purge sweep's only
  trigger (lock-order design B.3, r2 R2-1, R2-3; a deleted dataset's chunks and vision go with it). The row
  transaction is retried on a MySQL deadlock or lock wait timeout (`retryLockConflicts`, three attempts). Pins: `TestDeleteUserRemovesTheDeletedDatasetsVisualGraph`, `TestDeleteUserMarksSurvivingDatasetsDue`,
  `TestLockDeletedTasksLocksOnMySQL`, `TestDeleteUserRowsFollowTheLockOrder`,
  `TestRefusedDeleteKeepsTheParseAsVisualGraphEvidence`, `TestDeleteUserRetriesTheTransactionOnALockConflict`, and
  on MySQL (integration tier) `TestConcurrentUserDeletesRetryAGapDeadlockOnMySQL`.
- **Other marker writers.** `IngestionTaskDAO.Delete` writes the marker in its transaction when it removes a
  COMPLETED task of a fork-profile dataset, and refuses a task whose status changed between its read and its delete
  ("status changed"). The fork dataset update (`service/dataset/fork_routes.go`) marks the dataset due in its
  transaction when `forksettings.VisualGraphKeysChanged` reports any of the fork `ParserConfig`'s 11
  `visual_graph_*` keys changed (no tenant settings lock; `visual_graph_neighbor_k` included, operator question
  open). `MarkVisualGraphDue` writes only for fork-profile datasets and never moves the token. Pins:
  `TestIngestionTaskDeleteMarksTheVisualGraphDue`, `TestVisualGraphKeysChanged`,
  `TestVisualGraphKeysAreTheForkParserConfigFields`, `TestUpdateForkDatasetMarksTheVisualGraphDue`.
- **Importer rollback** (`forkquery/labdata/importer.go` `assertNoLabWork`) also refuses over `task` rows whose
  `doc_id` is an imported dataset or document (the ledger rows above). Pin: `TestImportRollbackRefusesOverLabWork`.
- MySQL lock order with the visual-graph keys faked: `lock_order_mysql_integration_test.go` (integration tier).

## L40 — The dataset visual-graph build runs the fork's code in `fork-vg.v1` mode, gated, armed and published under the fence (VG slice, 2026-11-06)

Branch `feat/vg-followup` (units U8-U13). Contract `vision_sidecar/CANONICAL.md` "Visual-graph mode `fork-vg.v1`".
Purge side: L39.

- **Admission.** `visual_graph_enabled` is no refusal (`canonical_plan.py` `admission()`); the fork's settle hook
  `_maybe_queue_visual_graph` (`_maybe_queue_visual_graph`, vendored `api/db/services/document_service.py:2155`, called at `:1999`) is the dataset build below. Pins (P20):
  `test_canonical_plan.py` (`test_refusal_predicates`, `test_other_stages_still_refuse_beside_vision`,
  `test_epub_other_stages_still_refuse`), the admit corpus case `visual_graph admitted` (`test_canonical_admit.py`,
  lab runtime), integration `TestAdmitPoolThroughTheRealWorker`. Go tests that used `visual_graph` as a sample
  refusal use `raptor`.
- **`source_name`** (`canonical.py` `check_source_name`): 1-255 UTF-8 bytes, no `\`, NUL or control character; `/`
  separates folder segments (the fork stores the full name, `docnm_kwd`/`title_tks` keep it); no segment is empty,
  `.` or `..`. Pin (P19): `test_canonical.py` `test_source_name_admits_folder_segments`.
- **Sweep flag.** `ingestor.visual_graph_sweep` (`IngestorConfig.VisualGraphSweep`, default **false**; a non-bool is a
  config error). Off, no goroutine starts and nothing builds; L39's bumps, detaches and markers still run. On,
  `startForkVisualGraphSweep` (`ingestion/service/fork_visual_graph.go`) runs its own goroutine and 30 s ticker beside
  the purge sweep, one build at a time, never blocking the purge, enrichment or marker sweeps. Pins:
  `TestVGSweepRunsOnlyBehindTheFlag`, `TestVGSweepFlagComesFromTheConfig`, `TestParseIngestorConfigVisualGraphSweep`,
  `TestVGBuildDoesNotBlockThePurgeSweep`.
- **Gate** (keyset cursor over fork profiles): KB row gone ⇒ delete the marker; VG off ⇒ delete the marker only
  while the lease is free; else `dao.Due` (marker, or no build row, or a COMPLETED ingestion task after
  `built_through_ms`), no active ingestion task, no queued or running enrichment row, no S6 marker, then the KB lease
  `forkvg_<kb>` (`VGLocks`, `RunLeaseTTL`), under which the gate is read again. Pins: `TestVGGateEachConditionBlocks`,
  `TestVGSweepMarkerOfAnOffOrGoneDataset`, `TestVGSweepRereadsTheGateUnderTheLease`, `TestVisualGraphDue`,
  `TestVGSweepBuildsACompletionAfterTheLastBuild`.
- **Snapshot and arm-time counting** (plan D-a: the verdict lives in the build row's `chunk_ids` JSON,
  `{due_revision, purge_token, snapshot_ms, owner, ended, built_through_ms}`, `retry_count` its count; every write is
  a compare-and-set on `chunk_ids`, a lost one `ErrBuildRowChanged`). Under the fence lock, in a transaction opened
  after it: no open purge (`OpenPurges`; else logged, still due), `ReadFence`, the dataset's documents, then
  `dao.ArmBuild`. It counts the previous attempt +1 when its `ended` is empty (crash, lost lease, end not written) or
  `failed`; `shutdown`, `contended`, `superseded` and `success` count nothing; new evidence (another marker revision,
  a completion after the last snapshot) resets to 0. It counts **before** the exhaustion check: reaching
  `VisualGraphMaxRetries` (3) writes the count and `ended: exhausted` and refuses; an `exhausted` row counts nothing
  and refuses until new evidence. A row left armed by a dead ingestor is counted by the next arm, once the KB lease
  lapses. Pins: `TestVisualGraphArmCounting`, `TestVisualGraphCompareAndSet`, `TestVGSweepWaitsForAnOpenPurge`,
  `TestVGSnapshotReadsAfterTheFence`, `TestVGSweepRetryAccountingEndToEnd`,
  `TestVGSweepShutdownOnTheRealStopPathIsNotCounted`, `TestVGSweepLeaseLostWritesNoEnd`.
- **Publication fence** (`dao.EndBuild`, owner-guarded, only on the owner's unended attempt). A `success` is written
  by the sweep under the fence lock in a new transaction, and published only if the token still equals the armed
  `purge_token` and the KB row exists; otherwise it is written `superseded` (progress -1, `built_through_ms`
  unchanged). A published success sets `built_through_ms = snapshot_ms`, resets the count and deletes the marker iff
  its revision is the armed `due_revision`. Other ends are written without the fence on `context.WithoutCancel`
  (10 s; shutdown is written before the lease is released); a lost lease writes nothing. Pins:
  `TestVisualGraphEndBuild`, `TestVGSweepTokenMovedDuringTheBuildSupersedes`,
  `TestVGSweepPurgeAfterTheLastWriteLeavesNoOrphanRow`, `TestVGSweepParseDuringABuildPublishesAndStaysDue`.
- **U6 rule.** When `EndBuild` writes `superseded` and `ReadFence` then finds the KB row gone, the sweep wipes the
  dataset's `vg1` rows (`WipeVisualGraph`, verified 0): a build that armed on the dataset delete's new token and wrote
  before the KB row went leaves rows nothing else removes. Pin: `TestVGSweepSupersededWithTheDatasetGoneWipes`.
- **Coordinator** (`forkrun/visualgraph.go` `ProcessSidecar.VisualGraph`, `VisualGraphBudget` 24 h + 1 min, wire
  `visioncanonical/visualgraph.go`). Outcomes: `success`; `superseded` (token moved, dataset gone, a purge pending, or
  acquire's settings refusal); `contended`; `failed`; `lease_lost`; `shutdown`. After a mutation, `superseded`,
  `contended` and `failed` wipe `vg1` and verify 0 on the build lease's context (never a partial graph, RC-117); a
  failed wipe is `failed`; `lease_lost` and `shutdown` wipe nothing (another holder may write). The gateway server
  sets no whole-request `ReadTimeout` (acquire waits within its request). No vision runtime lease. Pins:
  `TestVisualGraphSuccess`, `TestVisualGraphFailureAfterAMutationWipes`, `TestVisualGraphWipeFailureIsFailed`,
  `TestVisualGraphLostBuildLeaseDoesNotWipe`, `TestVisualGraphShutdownIsReturnedNotWritten`,
  `TestVisualGraphShutdownBeforeAnyWrite`, `TestVisualGraphPurgeDuringTheComputeSupersedes`,
  `TestVisualGraphPurgeBetweenBatchesWipes`, `TestVisualGraphDatasetGoneSupersedes`,
  `TestVisualGraphBumpPendingSupersedes`, `TestVisualGraphBumpPendingAfterAMutationWipes`,
  `TestVisualGraphSidecarStartFailureIsFailed`, `TestVisualGraphRefusesAnEngineWithoutTheWipe`,
  `TestVisualGraphServerLetsAcquireWaitPastTheReadTimeout`, `TestVisualGraphWireFieldsMatchTheSidecar`,
  `TestVisualGraphNeedsVisionIsTheForksCount`, `TestVisualGraphRequestValidation`, `TestVisualGraphResultValidation`,
  `TestCallVisualGraphRefusesBeforeTheProcess`, `TestRunnerVisualGraphInput`.
- **Build-mutation fence** (`vgFence.run`, the gateway's `Fence` hook, plan D-g): bump-pending > 0 ⇒ refused as
  superseded; else the fence lock with its own wait `vgBuildFenceWait` (15 s; purges, snapshot, publication and
  dataset delete keep 2 min), `ReadFence` in a transaction opened under it (token equal and KB row present, else
  superseded), the collection-lock hold still alive, then one forward; the read and the forward share one deadline,
  `vgBuildForwardTimeout` (40 s). Wait plus deadline stay below the fork child's Qdrant client timeout (60 s,
  `canonical_index.py`), so the child never disconnects from a mutation Go still runs (review r1 B-F2; pins
  `TestVGBuildMutationEndsBeforeTheForkClientGivesUp`, which reads the literal from the sidecar source, and
  `TestVGBuildFenceBoundsTheWaitTheReadAndTheForward`). Kvrocks or SQL errors are backend failures (502), never
  "free". The armed token may be empty (no marker, or a marker without a token: never
  purged, or recreated after a published build); it is compared by equality like any other, so the first purge's
  token supersedes it (review r1 B-F1; `TestVisualGraphEmptyTokenBuilds`,
  `TestVisualGraphEmptyTokenThenPurgeSupersedes`). Pins: `TestVisualGraphTokenReadOpensItsTransactionUnderTheFence`,
  `TestVisualGraphPendingPurgeGetsTheFenceWithinOneMutation`, `TestVisualGraphFenceBackendErrorIsAFailure`,
  `TestVisualGraphHoldEndingDuringTheFenceWaitRefuses`, `TestVisualGraphLostCollectionHoldRefusesTheNextWrite`.
- **Gateway `VisualGraph` attempt kind** (`forkindex/visualgraph.go`, routes in `gateway.go`): index-mode reads on
  the tenant text collection and on the per-KB and legacy vision collections (`points/query/batch` on these only),
  index mode's checked schema routes, `/state/*` reads (writes refused: the build never migrates), and `/vg-lease/*`.
  Delete: `points/delete {"points": ids}` only, every id read back first and a `vg1` row of this dataset (an absent
  id is refused). Upsert: `kb_id` this dataset, `visual_graph_kwd = vg1`, no `doc_id`, `source_id` a list of
  non-empty documents of the snapshot, the point id the storage id of the payload id, and a field set and vectors
  equal to one golden family. Every vision-collection write is refused; there is no compensation (the coordinator
  wipes). Every admitted mutation is forwarded only inside the `Fence` hook; `Mutated()`/`Superseded()` report to the
  coordinator. Pins: `TestVisualGraphUpsertEveryGoldenFamily`, `TestVisualGraphUpsertRefusals`,
  `TestVisualGraphRefusesVisionWritesAndForeignCollections`, `TestVisualGraphReads`,
  `TestQueryBatchRefusedOnIndexAttempt`, `TestVisualGraphForkDelete`, `TestVisualGraphDeleteRefusals`,
  `TestVisualGraphSchemaRoutes`, `TestVisualGraphStateAndClosedRoutes`, `TestVisualGraphFence`,
  `TestVisualGraphEveryMutationIsFenced`, `TestVisualGraphPurgeBetweenBatches`, `TestNewValidatesTheVisualGraphAttempt`.
- **Shared golden** `internal/ingestion/forkindex/testdata/vg_point_fields.json` (`vg-point-fields.v1`, 9 families;
  all entity families share one field set and all relation families another, told apart by `knowledge_graph_kwd`,
  `visual_graph_kwd`, `available_int`, `entity_type_kwd`/`important_kwd`). Captured in the lab image by
  `test_canonical_vg.py --regenerate`. Go `TestVisualGraphGolden`; Python `GoldenFileTests`, `LabGoldenTests`. A
  re-vendor that changes `_build_rows`/`_make_point` must regenerate it on both sides.
- **Lease routes** (plan D-e; `serveVisualGraphLease`): `POST vg-lease/acquire` 200 `{"acquired": true}`, 409
  `{"reason": "contended"|"settings"}`; `POST vg-lease/extend` 200 `{"extended": true}` / 409 `{"extended": false}`;
  `GET vg-lease/owned` 200 `{"owned": bool}`; `POST vg-lease/release` 200 `{"released": true}`, idempotent. The
  stand-in (`canonical_vg.py`, only the key `visual_graph_build:{kb}`, lease client timeout `IndexBudget` + 5 min).
  Pins: `TestVisualGraphLeaseRoutes`; Python `LeaseTests`, `LabForkLeaseTests`.
- **CollectionLock wait/hold split.** acquire waits for the tenant `CollectionLock` within the request (at most
  `IndexBudget`, never past the build lease) and holds it on the build lease's context (`holdSplit(requestCtx,
  buildCtx, …)`), then checks the settings fence under it. `holdSplit` binds the wait to `waitCtx` and renewal and
  cancellation (`errLeaseLost`) to `holdCtx`; `hold` (every run, guard and index lease) delegates to
  `holdSplit(ctx, ctx, …)`, one renewal loop. Pins: `TestHoldSplitWaitEndsWithWaitContext`,
  `TestHoldSplitKeepsTheHoldWhenTheWaitContextEnds`, `TestHoldSplitLostRenewalCancelsTheHold`,
  `TestHoldSplitHoldContextBoundsTheHold`, `TestHoldSplitContentionIsUnavailable`,
  `TestVisualGraphAcquireWaitsForARelease`, `TestVisualGraphAcquireTimeoutIsContended`,
  `TestVisualGraphAcquireHoldsTheLockAfterReturning`, `TestVisualGraphSettingsFenceRefusal`; `hold`'s callers keep
  L24's pins (`TestForkRunLeaseHeldForTheRunAndReleased`, `TestForkRunLeaseDispositions`).
- Not pinned here: the §4 acceptance claims (CollectionLock hold ≤ 1 h; a timed-out Qdrant write does not land after
  `verify 0`; 0 image encodes; counts by family against production) need a deploy and a flag-on run.

## L41 — Upstream v1.0.0 merge decisions (D16, 2026-11-08)

Merge `eb7b95f5f` (lab tip `4a3e80608` + v1.0.0 `db1cd5929`, base rc3 `03c124615`) and its follow-ups. Plan
`audits/vision_critical_path_20261018/d16_v100_plan.md` (r1 + §10 operator decisions); per-hunk log
`d16_v100_merge_log.md`; invariant check `d16_invariant_verification.md` (§5 lists the line anchors of L18, L25, L28-L32,
L37, L38 this section supersedes); silent-blend hunt `d16_silent_blend_hunt.md`; migrate dry run
`d16_migrate_dry_run.md`; diff review `review_d16_diff_astra_r1.md`.

- Identity comes from the request context (upstream #21892/#21904/#21923/#22005): service methods take no
  user/tenant arguments, `permission.Subject` and `service.ModelAccess` are gone, and a ctx without an identity is
  refused (`ErrUnauthenticated`/`CodeUnauthorized`) before any fork guard. Lab refusal pins carry the identity in ctx
  and assert their own error; each guard family is mutation-checked twice (identity removed / guard removed). Model
  lookups for a tenant use `permission.WithTenantID(ctx, tenantID)`, which keeps a tenant ctx already carries.
  `StartParseDocuments(ctx, doc, kb, opts)`; chunk `Parse` keeps `Admission` (L32). In `ChatCompletions` upstream's
  identity check sits after the lab `fail`, before normalize, every write and `forkRoute` (L37).
- Response envelopes: upstream's `common.Respond*` is the one path (`data` only for non-nil struct/map/slice). The fork
  wire answers through `common.SuccessNoMessage` (`get_result`) and `common.ForkJSONResult` (`get_json_result`: code,
  message, data always). `validate.RouteError.JSONResult` marks `server_error_response`'s `get_json_result` branches
  (401 with HTTP 401, index_not_found, generic repr); every other settings refusal has no data key. check_embedding
  answers in its three fork envelopes (`ForkCheckAnswer.NotEffective`); `symbol_maps` is `get_json_result`. Pins
  `TestForkCheckRouteAnswersInTheForksEnvelopes`, `TestForkRouteErrorEnvelopes`.
- Model providers are per user (#21740). The fork's "one provider per tenant" is the tenant owner's provider:
  `dao.TenantProviderByName` (the owner via `GetOwnerByTenantID`, which answers `user_id = tenant_id` when no owner row
  exists), used by the retrieval route store, forkrun `ChatModelResolver` and the vision resolver. Pin
  `TestTenantProviderByNameReadsTheOwnersProvider`; fixtures seed the migrated shape.
- Resource `user_id` (#21914): lab writers set it as upstream does (`CreateForkDataset`, `InsertDocument`'s default, the
  lab-data importer). Pins `TestCreateForkDatasetWritesTheUserID`, `TestImportedResourcesCarryTheirOwner`.
- Name limits (#22020, operator O-a): on a fork-profile dataset the upload routes (`uploadNameRefusal`) and the
  document rename (`validateDocumentName`) keep the fork's 255-byte rule and message (the sidecar refuses longer source
  names); other datasets take upstream's 255 characters. Pins `TestUploadNameRefusalFollowsTheDataset`,
  `TestRenameNameLimitFollowsTheDataset`. Gap: the file-manager upload takes 255 characters (no byte check in the fork
  there either).
- Connector sync (operator O-b): an auto-parse sync runs as the connector's owner (`syncDocumentParseContext`),
  derived once at the top of `Upsert`; a connector without an owner is refused before anything is staged (L32 "changes
  nothing"), also for an unchanged document.
- Chat PUT/PATCH (operator O-d): the vision model pairs resolve in upstream's `modelTenantID`, as llm/rerank do
  (deviation from the fork's `current_user.id` for a member editing another tenant's chat). Agent-bound channels
  (#22031, operator O-e) return before the dialog guard; their retrieval is refused by the L30 adapter guard.
- Migrate (`--migrate`, marker `v1.0.0.1`): one model list `autoMigrateModels` (the lab's fork tables + upstream's,
  pin `TestAutoMigrateModelsHoldsTheForkTablesAndUpstreams`); `migrateResourceUserIDs` after
  `migrateConversationReferences` in `MigrateLegacy` (`internal/dao/database.go:808`, `:811`), `migrateColumnWidths`
  (the tag's rename of `migrateNameColumnWidths`, `internal/dao/migration.go:166`, called at `:87`) in
  `RunMigrations`, all inside the L18 lock;
  `SeedSystemSettings` (`internal/dao/database.go:827`) runs only in the baseline `MigrateLegacy`, under the same lock
  (`internal/migration/runner.go:84-89`, `:104-116`; corrected in U14, 2026-12-09: no unlocked tail runs it: the
  server modes refuse on `NeedsMigration`, and standalone runs the same locked `migration.Migrate`,
  `cmd/ragflow_server.go:555-569`). Nothing dropped or renamed; fork tables byte-identical in the dry
  run. L33: `createOwnerTenant` truncates the tenant name to 128 characters.
- Build: office_oxide 0.1.16 (build root `build-v100`; archive sha256 in the merge log), gorm postgres driver (vastbase
  metadata DB, unused by the lab). `pipeline_e2e_test.go` still does not compile upstream.

## L42 — Upstream retrieval entries serve all-fork dataset sets through `route.Shell.Retrieve` (WP3, 2026-11-10)

Design `audits/readiness_20261107/wp3_design.md` v2.1 (enumeration `wp3_enumeration.md` v2, reviews
`review_wp3_design_r1.md`, `_r2.md`); mutation record `audits/readiness_20261107/wp3_mutation.md`. Supersedes L30's
retrieval-entry guard bullet.

- `route.Shell.Retrieve(ctx, userID, deadline, payload)` and `Shell.Serve` share one core (`serve` below
  `decodeBody`); `Serve`'s bytes are the goldens'. `Retrieve` answers `route.Answer` (chunks with the engine's key
  names and Go values, `pyvalue.Native`; `doc_aggs`; `total`) or `*route.Error` (the envelope's code and message, a
  lab refusal marked). An empty user is the lab failure `identity`; a zero deadline is `Deadline(now)`. The response
  key mapping is the one exported table `route.APIKeys`.
- The four owners (`NLPRetrievalAdapter.Search`, `ChunkService.RetrievalTest`, `DatasetService.SearchDatasets`, the dify
  handler) classify their datasets with `ForkProfileDAO.Classify` (distinct ids: `ForkNone`, `ForkAll`, `ForkMixed`)
  at the former guard position: after the access checks, before model construction and every Go pre-step.
  `ForkMixed` is refused `dao.ErrForkMixedRetrieval` (`fork_profile_mixed`); `ForkAll` branches to
  `forkretrieval.Adapter` (`internal/forkquery/retrieval`), and a nil adapter (query workers off) answers
  `dao.ErrForkRetrieval` (`fork_retrieval`). RetrievalTest and SearchDatasets branch after their search_id block (a
  DB read only) and SearchDatasets after its `knn_num_candidates` raise; the adapter never forwards `search_id`.
  Dify checks access (`dify_retrieval_handler.go:261`), then `top_k` (`:275-281`), then classifies (`:283`) and
  branches on `ForkAll` (`:292`) before the embedding model (`:305`).
- The adapter builds the route's body in `decodeBody`'s value domain (an int as `*big.Int`: a Go int is the route's
  silent page default). It forwards only values the route refuses by name (non-empty `metadata_condition`
  conditions, a `meta_data_filter` that is not `disabled`, `cross_languages`, `keyword`, `use_kg`) and refuses by
  name what has no route key: `lexical_only` (agent keyword weight > 0.99), `tenant_rerank_id`,
  `knowledge_compilation_scope`, `page_size` past 100 (dify's `top_k`). Its deadline is the earlier of the context's
  and the shell's.
- The fork branch runs no Go model, metadata filter, cross-language rewrite, keyword extraction, `LabelQuestion`,
  `RetrievalByChildren` or vector hydration. Chunks keep the engine's names; `SearchDatasets` renames them through
  `route.APIKeys`. `cited_content_with_weight` becomes `CitedContent` (agent `RetrievalChunk`, Ask `SourcedChunk`);
  references show it, prompts read `Content`. Labels are empty.
- Identity: the identity the entry authorized under (ctx user; the agent's reconciled `sys.user_id`); the route's
  dataset check (`forkquery.DatasetReadable`, the tag's checker bound to that user) and its readable-document
  narrowing (L29) run as a second check (a shared canvas run by a user without dataset access is refused).
- Error mapping: the agent's tool error; RetrievalTest/SearchDatasets return the adapter's error; Ask carries
  `ErrForkRetrieval`, `ErrForkMixedRetrieval` and every `*forkretrieval.Error` verbatim; dify answers a refusal or
  fork code 102 with 400 `CodeDataError`, a failure with 500.
- `dataset_navigation_by_tree` keeps an any-profile check over its entries and their resolved ids and answers
  `dao.ErrForkNavigation` until fork datasets have a navigation tree. The nlp backstop (`nlp.RetrievalService.Search`,
  `ErrForkRetrieval`) stays: no fork dataset reaches Go ranked retrieval. Since v1.1.0 (WP17 U3),
  `RetrievalService.Retrieval` (`internal/service/nlp/retrieval.go:189`), when the context carries a user and the
  caller has not set `DocumentPermissionsChecked` and the request names datasets (`:195`), first narrows the request to
  the user's readable documents plus its dataset-product ids (`permission.ListReadableDocumentIDs`, `:196-205`, a
  read; when both are empty it answers an empty result before the guard), then calls `Search` (`:299`), whose first step is the fork guard (`:855-858`). No
  model is constructed between the two; the caller passes the embedding model in.
- Wiring: `forkGateway.shell`; `wireForkRetrieval` gives the four owners one adapter after the dify handler is built.
- Rule for upstream changes: a new retrieval entry must classify and branch, never call nlp `Retrieval` on a fork
  set; keep the classification before every model construction and pre-step.
- Pins: `internal/forkquery/route` (`TestGoldens`, `TestKeyMappingAndVector` (independent of `APIKeys`),
  `TestRetrieve*`), `internal/dao` (`TestForkProfileClassify`, `TestForkRetrievalRefusalTexts`),
  `internal/forkquery/retrieval` (`TestRetrieveThroughTheShell`, `TestAdapterRefusals`, `TestForwardForRefusal`,
  `TestRouteAnswersAsErrors`, `TestNilAdapter`, `TestDeadlineIsTheEarlier`), `internal/agent/tool`
  (`TestAgent*Fork*`, `TestAgenticSearchToolsOverAForkSet`, `TestNLPRetrievalAdapterRefusesForkProfileDatasets`,
  `TestDatasetNavigationIsRefusedBeforeTheNavSearch`), `internal/agent/retrievalbridge`
  (`TestRuntimeAdapterCarriesTheForkRefusal`), `internal/agent/canvas` (`TestCanvasRunServesAForkDataset`,
  `TestCanvasRunCarriesTheForkRefusal`), `internal/service/chunk` (`TestRetrievalTestFork*`,
  `TestRetrievalTestRefusesForkProfileDatasets`), `internal/service` (`TestAskServiceNamesTheForkRefusal`,
  `TestAskOverForkChunks`), `internal/service/dataset` (`TestSearchDatasetsFork*`,
  `TestSearchDatasetsRefusesForkProfileDatasets`), `internal/handler` (`TestDifyRetrieval*Fork*`,
  `TestDifyRetrievalRefusesForkProfileDatasets`, `TestMCPRetrievalOverForkDatasets`), `internal/server/api`
  (`TestWireForkRetrieval`), `internal/service/nlp` (`TestRetrievalSearchBackstopRefusesForkProfileDatasets`).
- Agentic search modes (fixed 2026-11-10, upstream defect): `NewAgenticSearchTool` keeps each mode's vector weight
  (hybrid 0.3, vector 1.0, bm25 0.0) and sends its complement as `KeywordsSimilarityWeight`, so `vector_search` is
  vector-only and `bm25_search` keyword-only (refused `lexical_only` on fork sets). Upstream passed the vector weight
  as the keyword weight; keep the complement on rebase. Pins: `TestAgenticSearchModeWeights`,
  `TestAgenticSearchToolsOverAForkSet`.
- Gaps binding on the next step: design §8 G1-G10.
- Premise amended by unit 7 (design `audits/unit7_create_form_20261117/design.md` v2.1). The amendment takes effect
  with units C3 and D1; until they land, this section describes HEAD. Today a `ForkNone` set on the qdrant engine can
  only come from a dataset with no profile, which the lab does not create. After unit 7:
  - `ForkNone` is the supported population of upstream datasets. It continues on upstream's Go path to nlp
    `Retrieval`, and the engine router sends that path to `ChunkStore`.
  - `ForkMixed` stays refused `dao.ErrForkMixedRetrieval` (coordinator default 2).
  - The nlp backstop still refuses fork datasets.
  - Before a feature starts, its entry refuses an upstream dataset on qdrant by name through `datasetFeatureGate`,
    for each feature `ChunkStore` cannot serve: text-to-SQL, graph search in chat, deep research, Dify and the agentic
    `graph_explore` tool, and wiki search in `QueryPages` and the `wiki_query` tool (design §3.4b).

## L43 — Fork evaluation, coverage and feedback run on the probe pool and the eval store; the abstain export and A/B are `--fork-abstain` commands (WP9, 2026-11-11)

Design `audits/readiness_20261107/wp9_design.md` v2.1 (enumeration `wp9_enumeration.md` v2), abstain design
`wp9_u11_design.md` v2 (enumeration `wp9_u10_abstain_enumeration.md` v2); mutation record
`audits/readiness_20261107/wp9_mutation.md`. Contracts `vision_sidecar/PROBE.md` (`fork-probe.v1`) and
`vision_sidecar/ABSTAIN.md` (`fork-abstain.v1`).

- Jobs retrieve only through the probe pool (`canonical_probe.py`, `fork-probe.v1`, `fork_sidecar.probe`) via
  `route.Shell.RetrieveLegs`; the interactive query pool and `Shell.Serve` never carry `legs`, and query mode's code
  paths are unchanged. The legs are the fork evaluation's: query expansion and `symbol_domains` iff domains resolved,
  no `retrieval_by_children`. Probe mode is long-lived: `canonical_bootstrap.py` `PROBE_MODE` is in
  `LONG_LIVED_MODES` and `SYMBOL_MAP_MODES`.
- The fork's stores (citation feedback journal, gold sets, artifact gold S4/S5, persisted runs) live under
  `fork_sidecar.eval_store.dir` (a bind mount, never tmpfs; `forkeval.CheckStore` refuses a tmpfs, missing or
  unwritable root and an override outside it) in the fork's relative layout. Go is their only writer.
- RC-a: a failed probe never reads as `absent` or `weak`. A concept with a failed query and no covered hit is
  `unprobed` (its best successful rank kept); rows carry `failed_queries`, the result `summary.unprobed`,
  `buckets.unprobed` and `failed_queries`. A run ends `error` "every probe failed: …" only when no probe query of the
  whole run succeeded. RC-b: R10 coerces `citation_index` as R9 does and answers 102 "citation_index must be an
  integer" for a list, object, unparsable string, NaN or ±Infinity.
- Abstain: `ragflow_server --fork-abstain=export --dataset <id> [--doc-id <id>]` and
  `--fork-abstain=ab --dataset <id> --model <ref> [--language <l>]` are standalone commands (no mode flag; database and
  object storage only, no engine, Kvrocks or MQ). Go runs the fork scripts' orchestration: KB and document reads,
  the per-document checks, the non-blocking `<id>.lock` held from the prior read to the write, the merge
  (`abstain.MergeExport`), the S4/S5 writes and the outputs. Every refusal or failure is one stderr line
  `fork-abstain: <code>: <detail>` with exit 1; a command-line error is `fork-abstain: args: <detail>`. An empty
  `--doc-id` is absent. The DONE list is one read (the fork's page of 1,000,000).
- `fork-abstain.v1` is a one-shot mode of `canonical.py` (not in `LONG_LIVED_MODES`; budget `BUDGETS["abstain"]`,
  enrich mode's isolation). It calls the vendored library functions at the scripts' call shapes; the two scripts are
  not vendored. The export makes one call per DONE document over the dry-run enrichment attempt (reads only). The
  A/B makes one call per run over the `Abstain` gateway attempt: read-only (GET `/objects/get` and `/objects/exists`
  only), dataset-scoped (no document), and admitting only the request's `ObjectKeys`, each in the dataset's own
  bucket and inventory. Its model must reach an endpoint of `fork_sidecar.abstain.endpoints` before anything is
  spawned.
- Lab fixes of fork defects S5(a) and S11 (register): the merge drops the prior records of every scanned document,
  zero fresh records included; the export stores `crop_member_ids` (crop discovery order, beside `crop_img_ids`) with
  `generator_version` `p2-4a-2`, and the A/B builds its candidates from them and refuses a labelled record without
  them. `crop_member_ids` is the lab's name: when the fork fixes S11 under another field name, rename the lab's
  field to the fork's on rebase and re-derive the abstain goldens (`harness/wp9_abstain_goldens.py`).
- Rule for upstream changes: an upstream evaluation feature (EE `evaluation_*` tables) stays unused for fork
  datasets. A new upstream use of the query pool must not add `legs`.
- Pins: `internal/forkquery/route` (`TestFrameLegsOmitted`, `TestRetrieveLegs*`, `TestLegsScope`, `TestProbe*`,
  `TestCheckProbeResult`, `TestSymbolMapsCache*`), `internal/forkquery/worker` (`TestGenerationCountsReadyWorkers`,
  `TestCallGenerationNamesTheAnsweringWorker`), `internal/server/api` (`TestForkProbePoolConfig`, `TestStartForkEval`),
  `internal/server/config` (`TestParseForkEvalStoreConfig`, `TestParseForkProbeConfig`, `TestParseForkAbstainConfig`),
  `internal/forkeval` (`TestCheckStore*`), `internal/forkeval/store` (`TestDirectFeedbackIsTheForks`,
  `TestCitationFeedbackIsTheForks`, `TestGoldSetIsTheForks`, `TestAbstainReadsAreTheForks`, `TestConcurrentAppends`,
  `TestRunsPerUserAndSweep`), `internal/forkeval/symbols` (`TestDetectIsTheForks`, `TestSelectIsTheForks`),
  `internal/forkeval/jobs` (`TestCoverageFailedQueries`, `TestCoverageAllUnprobedIsDone`,
  `TestCoverageEveryProbeFailed`, `TestCoverageOutputBoundaryIsPerQuery`, `TestCoverageRetries`,
  `TestCoverageFatalAnswers`), `internal/handler` (`TestDirectCitationFeedback`, `TestEvalRoutePermissions`,
  `TestEvalRoutesRefuseWithoutConfig`), `internal/forkeval/abstain` (`TestExport*`, `TestAB*`, `TestMergeExportIsTheOracle`,
  `TestSQLReads*`), `internal/ingestion/forkindex` (`TestAbstainAttemptAdmitsObjectReadsOnly`,
  `TestNewValidatesTheAbstainAttempt`), `internal/ingestion/forkrun` (`TestAbstainAB*`,
  `TestAbstainExportReadsWithoutTheLock`), `internal/visioncanonical` (`TestAbstain*`), `cmd`
  (`TestParseArgsForkAbstain`, `TestReportArgsError`); sidecar `test_canonical_probe`, `test_canonical_abstain`,
  `test_wp9_abstain_goldens`, `test_wp9_store_goldens`.
- Gaps binding on the next step: design §9 G1-G9, abstain design §7 G-a..G-h; U13 acceptance is pending.

## L44 — Objects of a folder bucket are removed only by `dao.ReleaseFileObject`, when no row names them (RC-153 unit 3 U1, 2026-11-16)

Design `audits/rc153_items13_20261116/design.md` v2 §3.2 (O1-O6), reviews `design_review_r1_astra.md`,
`design_review_r2_astra.md` (R2-2 folded in: the admission locks by primary key).

- A folder bucket is the id of a File's parent folder. The rows that name `(bucket, key)` are a File with
  `parent_id = bucket AND location = key`, and, for `key = ".objects/<h>"`, a `file_commit_item` with
  `new_bucket = bucket AND new_hash = h` or `old_bucket = bucket AND old_hash = h` (`dao.FileObjectNamed`, no exclusion
  argument). `file_commit_item` gains the Go-only nullable columns `new_bucket`, `old_bucket` (`json:"-"`); the
  vendored Peewee model does not declare them (precedent `pipeline_operation_log.run_count`).
- `dao.ReleaseFileObject(ctx, dao.DB, store, bucket, key)` runs in its own transaction: the bucket's folder row
  `FOR UPDATE` (a missing row is no error), the predicate as the first plain read after it, then `ObjectExists` and
  `Remove` only when nothing names the object. Any database or storage error keeps the object and is returned. Never
  call it inside another transaction. Every remover deletes or re-points its naming rows in a committed transaction
  first and releases the pairs those rows named afterwards (units U2-U6, U8).
- `dao.LockFileObjectNamer(ctx, tx, bucket, hash)` is the only way to name an object a transaction did not put: plain
  candidate reads, then `SELECT … WHERE id IN (…) FOR SHARE` by primary key and a re-check of the clause columns on
  the locked rows. No range `FOR SHARE` on the hash, `parent_id` or `location` indexes.
- Rule for upstream changes: an upstream path that removes an object of a folder bucket (`Storage.Remove`,
  `RemoveBucket` on a folder id) or names an existing object goes through these two functions, or the merge is held.
- Pins: `internal/dao` `TestFileObjectNamedCells` (N1-N7), `TestReleaseFileObjectCells` (L1-L4, L8),
  `TestLockFileObjectNamerCells`, `TestLockFileObjectNamerSQLOnMySQL`, `TestReleaseFileObjectLocksTheBucketRowOnMySQL`;
  integration (lab MySQL, U7) `TestReleaseWaitsForACommitHoldingTheBucketOnMySQL` (L5),
  `TestAdmissionAfterTheDeleteDropsTheOldSideOnMySQL` (L6), `TestAdmissionBeforeTheDeleteKeepsTheObjectOnMySQL`
  (L6b), `TestAdmissionWithTheBucketRowGoneOnMySQL` (L7).

## L45 — A commit writes each object to its File's parent folder and records the bucket per version (RC-153 unit 3 U2, 2026-11-16)

Design `audits/rc153_items13_20261116/design.md` v2 §2 Q1, §4; rules A1-A3, O6.

- `CreateCommit` puts `add`/`modify` content to `(file.parent_id, ".objects/<sha256>")`, with `parent_id` from the row the
  guard locked (`authorizeCommitFiles` returns the locked targets). The item records `new_bucket`; the tree entry gains
  `"bucket"` next to `parent_id`. Never write to the commit folder's bucket: every reader uses `(parent_id, location)`.
- The old side (`modify`, `delete`) comes from the previous tree entry's `hash`, `location`, `bucket` and is recorded
  only when `dao.LockFileObjectNamer` finds a File or item still naming it (held `FOR SHARE` to the end). An entry
  without `bucket` gives no old side.
- Before the transaction: one operation per `file_id` (`ErrDuplicateCommitFile`, BadRequest), and storage is required
  for `add`/`modify` (`ErrCommitStorageUnavailable`). Inside the guard, after G5 and before G6: a `delete` of a File
  still in the folder's tree is refused (`ErrDeleteLiveFile`), from the same locked ancestry walk
  (`lockFolderAncestry`) that places the targets. `fileTreeContains` and the per-ID operation lists are gone.
- A failed transaction releases each `(bucket, key)` it put through `dao.ReleaseFileObject` after the rollback (an
  object an earlier row names stays). The handler answers MySQL 1213/1205 (`dao.IsLockConflict`) with
  `CodeConflict`.
- Rule for upstream changes: upstream's commit writer (and PR #20966's snapshot reads) must keep the bucket of the
  item or tree entry; a `Put(ctx, folderID, …)` to the commit folder is the defect this entry exists to prevent.
- Pins: `internal/service/file` `TestCommitBucket_*` (C1-C6, C8-C14c; C7 is
  `TestCreateCommit_DeleteRecordsTombstoneWhenLiveFileIsGone`), `TestCommitAuthz_P15_DeleteAndRenameOfOneIDRefused`,
  `TestCommitAuthz_P18b_FileRenamedTwiceRefused`; `internal/handler` `TestCommitAuthz_H2_SentinelResponses`.

## L46 — History reads the item's bucket; the changes view hashes a File at `(parent_id, location)` (RC-153 unit 3 U3, 2026-11-16)

Design `audits/rc153_items13_20261116/design.md` v2 §2 Q1, rule A3; decision O4.

- `GetCommitFileContent` reads `(item.new_bucket, ".objects/"+new_hash)`, or the old pair for an item without a new
  hash. An item whose hash has no bucket answers `ErrCommitContentAddressUnknown` and reads nothing: no fallback to
  `commit.folder_id` or to the File's current parent. The service also refuses a commit of another folder.
- `GetUncommittedChanges` hashes a live File at `(file.parent_id, file.location)` (`computeLiveFileHash` has no folder
  argument). A tree entry without `hash` (rename-only) is reported as `add` until content is committed.
- Rule for upstream changes: upstream PR #20966 reads snapshots with `commit.FolderID` as the bucket; on merge keep
  the item's (or tree entry's) `bucket` and take only upstream's snapshot semantics.
- Pins: `internal/service/file` `TestCommitReader_*` (H1-H4, V1-V5); `internal/handler`
  `TestCommitAuthz_H3_MemberStillReadsRootHistory` (seeds the bucketed layout).

## L47 — A move is one transaction: copy, row update, then release of the source; a folder move re-parents its row (RC-153 unit 3 U4, 2026-11-16)

Design `audits/rc153_items13_20261116/design.md` v2 §2 Q3/Q4, §3.3; review r2 R2-1 (fold-in 1); decisions O2, O3.

- `MoveFiles` with a destination keeps its unlocked pre-checks, takes the fork-run guard
  (`forkrun.GuardDocumentsByID`) for Files whose object moves, then runs one transaction for the request: with a folder
  source the tenant root row(s) `FOR UPDATE` in their own first statement (root ids read before the transaction:
  roots never move), then sources, their parents and the destination in one statement ordered by id. Under the locks
  it re-validates each source's parent and type, requires the destination folder, repeats the subtree check
  (bounded walk) and the name check, then updates rows.
- A folder keeps its id: its row is re-parented (and renamed); no object of its subtree moves, its commits, grants and
  `skill_space.folder_id` keep pointing at it. A File with a new parent is copied from the locked
  `(parent_id, location)` to a fresh key of the destination (`folderObjectKey`: the upload key function on the last
  `/`-segment of the name, free of objects and of File rows), its row re-pointed, and its source released with
  `dao.ReleaseFileObject` after the commit. A failed transaction releases its copies. 1213/1205 answer `CodeConflict`.
- The rename-only branch (no destination) wraps its database errors, so a lock conflict there answers `CodeConflict`
  too (code review r1 F7; pin `TestMoveFilesRenameOnlyKeepsTheLockConflict`).
- `Storage.Move` and `moveWithRollback` are removed from the interface and every backend. Rule for upstream changes:
  an upstream merge that adds `Move` back to a backend or calls it conflicts here; route the caller through this
  mover or copy + release.
- Pins: `internal/service/file` `TestMove_*` (M1-M10b, M12-M15b, M17), `TestLockMoveRowsTakesTheRootFirstOnMySQL`,
  `TestMoveFilesSingleFolderWithSubtreeStillMoves` (same id), `TestMoveIntoSameFolderRenameUpdatesAllLinkedDocuments`;
  integration (lab MySQL, U7) `TestMoveWaitsForACommitOfTheSameFileOnMySQL` (M11),
  `TestCrossingFolderMovesLeaveNoCycleOnMySQL` (M16), `TestCommitAndMoveDeadlockAnswersConflictOnMySQL`,
  `TestMoveLockWaitTimeoutAnswersConflictOnMySQL` (X1).

## L48 — Every writer of a row under a folder holds the folder's row lock and requires it (RC-153 unit 3 U8, 2026-11-16)

Design `audits/rc153_items13_20261116/design.md` v2 §6 U8, Q9 "admission into a folder"; review r2 F5 items 1 and 3
(fold-in 3).

- `dao.LockParentFolder(ctx, tx, folderID)` locks the parent row `FOR UPDATE` in the writing transaction and answers
  `dao.ErrParentFolderGone` when the row is missing or not a folder. Writers that use it: `UploadFile` (one
  transaction per file: unique name, key, `Put`, insert and grant under the lock), `CreateFolder`,
  `createFolderRecursive`, `SkillSpaceService.CreateSpace` (the space folder; a parent-gone answer drops the cached
  skills folder id), `DocumentService.addFileFromKB` and `FileDAO.addFileFromKB` (File and mapping in one
  transaction), `DocumentService.copyDocumentToDataset` (Document, File and mapping in one transaction, L53). The mover (L47) locks its destination the same way. Every `addFileFromKB` caller already rolls the
  document back on an error.
- v1.1.0 folder owners (WP17 U3, DK): the mapped branch of both `addFileFromKB` implementations moves the mapped File
  rows in one transaction that takes `LockParentFolder` first (`internal/service/document/document_upload.go:427-449`,
  `internal/dao/file.go:664-689`). `DocumentService.ensureKBFolder` (`document_upload.go:314-360`) applies an owner
  change of an existing folder row in its own transaction, after the knowledgebase transaction (knowledgebase row
  `FOR UPDATE`, then the folder rows) has committed, so no owner change of an existing folder is written while the
  knowledgebase row is held. A missing folder is still created inside that transaction (`newAFileFromKB`, `Create`,
  `:418`), after the knowledgebase row lock. `FileDAO.InitDatasetDocs` returns the mapped branch's error, so a mapped document whose dataset
  folder is gone fails the call with `ErrParentFolderGone` (`dao/file.go:588-590`). `newAFileFromDataset` returns
  the folder it chose also when the duplicate merge was skipped (`ErrDedupSkipped`; `dao/file.go:622-637`).
- Upload and move choose keys with one function, `folderObjectKey`: free of objects and of File rows of the folder.
  A failed upload transaction releases its key through `dao.ReleaseFileObject` (kept if a row names it).
- Rule for upstream changes: a new upstream path that inserts or re-parents a `file` row under a folder takes
  `dao.LockParentFolder` in its transaction; a folder delete relies on it (L50).
- Pins: `internal/service/file` `TestUpload_UP1_*`, `TestUpload_UP2_*` (UP2, UP2b), `TestUpload_UP4_*`;
  `internal/dao` `TestAddFileFromKBRequiresTheDatasetFolder`, `TestLockParentFolderRequiresAFolder`;
  `internal/service/document` `TestAddFileFromKBRequiresTheDatasetFolder`; `internal/service`
  `TestCreateSpaceRequiresTheSkillsFolder`; integration (U7) `TestUploadAndMoveOfOneNameKeepEachOthersBytesOnMySQL`
  (UP3).

## L49 — Duplicate-folder merges take the tenant root lock first and re-read placement (RC-153 unit 3 U9, 2026-11-16)

Design `audits/rc153_items13_20261116/design.md` v2 §2 Q4, §6 U9; review r2 F4 and R2-1 (fold-in 1, design §3.5
corrected).

- The three dedup sites (`initSkillsFolder`, `FileDAO.InitDatasetDocs`, `FileDAO.newAFileFromDataset`) call
  `dao.MergeDuplicateFolders` (`reparentAndDeleteFolder` and the per-child loop are gone): one transaction that locks
  the tenant root row alone first (its id read before the transaction), then the kept and duplicate rows by primary key
  in id order, re-reads name and parent on the locked rows, re-parents only duplicates still in place and deletes them.
  Nothing in place: `dao.ErrDedupSkipped`. `dao.LogDedupResult` logs skipped, conflict (1213/1205, "dedup-skipped on
  conflict") and failure; the listing goes on either way.
- Every writer of a folder's `parent_id` takes the tenant root row first, alone: the mover (L47) and this merge. Rule
  for upstream changes: an upstream path that re-parents folders joins the same order.
- Only folders are merged (WP17 U3 fix batch; RC-592, RC-594): `InitDatasetDocs`' `.knowledgebase` select and
  `newAFileFromDataset`'s select carry `type = 'folder'` (`internal/dao/file.go:543,604`), as `newAFileFromKB`'s
  does; `initSkillsFolder` keeps and merges only the folder-typed rows of the listing it already read, and merges
  only with two or more of them (`internal/service/file/file_folder.go:190-208`); on the locked rows the merge
  refuses a kept row that is not a folder (`ErrDedupSkipped`) and skips a duplicate that is not one
  (`internal/dao/file_object.go:327,333`).
- Open (design §5 D9): the merge moves direct non-folder children of a duplicate without moving their objects.
- Open (RC-601, C): a lone row named `skills` of any type under the root still suppresses the skills folder's
  creation (`initSkillsFolder` returns on a non-empty listing).
- Pins: `internal/dao` `TestMergeDuplicateFolders_DD1_*`, `TestMergeDuplicateFolders_DD2_*`,
  `TestDatasetFolderWritersMergeDuplicates`, `TestDatasetFolderWritersSelectFoldersOnly`,
  `TestMergeDuplicateFoldersRefusesANonFolder`, `TestMergeDuplicateFoldersLocksTheRootFirstOnMySQL`;
  `internal/service/file` `TestInitSkillsFolderMergesDuplicates`, `TestInitSkillsFolderMergesFoldersOnly`;
  integration (U7) `TestDedupAndFolderMoveSerialiseOnTheRootOnMySQL` (DD3), `TestDedupAgainstACommitLockOrderOnMySQL`
  (X1 cell).

## L50 — Deletes remove rows first and then release what those rows named; a folder delete takes its history and re-checks for children (RC-153 unit 3 U5, 2026-11-16)

Design `audits/rc153_items13_20261116/design.md` v2 §3.2 O5, §6 U5; reviews r1 F5/F7, r2 F5 item 2 (fold-in 3).

- File delete: fork guard (L24), documents and mapping, then one transaction that locks the File row, reads its
  `(parent_id, location)` and deletes it (`deleteFileRow`); that pair is released with `dao.ReleaseFileObject`. A
  refused or failed row step leaves the object (D8 flipped: the fence refusal keeps it).
- Folder delete: descendants first, then one transaction that locks the folder row, counts its children as the first
  read after the lock (a child means `ErrFolderNotEmpty`, `CodeConflict`), deletes the folder row, and deletes the
  commits with `folder_id` = the folder and their items, reading both sides of each item. Releases come last
  (`releaseDeletion`): the deleted Files' pairs and the deleted items' pairs, then `RemoveEmptyBucket` for the deleted
  folders and for released buckets whose folder row is gone; a refusal (history elsewhere still names objects) is
  logged at Info. `removeFileObject` and `removeFolderObjectsRecursive` are gone. A single-File delete keeps the File's
  items.
- `CreateSpace`'s same-name purge goes through `DeleteFiles` as the folder's creator (the `asyncDeleteSpace` identity
  rule); `SkillSpaceService.deleteFolderRecursive` is gone. A purge that fails refuses the create, and a lock conflict
  or `ErrFolderNotEmpty` there or on the space insert answers `CodeConflict` (`spaceWriteErrorCode`, code review r1
  F2). Pins: `TestCreateSpaceRefusesWhenItsPurgeFails`, `TestCreateSpaceAnswersConflictOnItsInsert`,
  `TestSpaceWriteErrorCode`.
- Rule for upstream changes: never `RemoveBucket` a folder bucket; never remove a folder-bucket object before its rows.
- Pins: `internal/service/file` `TestDelete_*` (D1-D7, D9-D11), `TestDeleteFolderLeavesNonemptyBucket`,
  `TestDeleteFolderKeepsTheObjectWhenItsReleaseFails`; `internal/service/document`
  `TestFileDeleteFenceRefusalKeepsTheObjectThenTheRetryConverges` (D8); `internal/service`
  `TestCreateSpacePurgeGoesThroughTheFolderDelete`; integration (U7) `TestMoveIntoAFolderDuringItsDeleteOnMySQL` (D12).

## L51 — User delete and the owner-gone repair delete rows first and then release what they named (RC-153 unit 3 U6, 2026-11-16)

Design `audits/rc153_items13_20261116/design.md` v2 §3.2 O5, §6 U6; reviews r1 F2, r2 F2 (the pairs are read under lock).

- User delete: the File-object block left `deleteExternalData`. The row transaction reads, `FOR UPDATE` and right
  before its deletes, the pairs of the Files it removes (LOCAL, non-folder, with a location) and both sides of the
  commit items it removes (by commit and by File) (`lockReleasedObjects`), plus the owned folders it removes that hold
  no kept File. After it commits, `releaseFileObjects` releases each pair with `dao.ReleaseFileObject` (an object
  another author's history or another File names stays) and removes the emptied folder buckets. A failed release
  keeps the object, is logged with its bucket and key (not the File or folder name) and counted in one result
  warning (nothing re-drives it; GC unit; `internal/service/user_delete.go:1438-1456`). Since v1.1.0 the row
  transaction is `deleteDatabaseRows` under `DeleteTx` (L24); it reads the commit ids (`:1036-1043`), then
  `lockReleasedObjects` (`:1140`), then deletes the commit items, the commits and the Files (`:1143-1154`), the lab's
  order kept under the tag's names (D1). A row transaction that fails on every attempt removes no File object. The kept-set read before the external deletes
  stays; a File linked during the delete now keeps its object as well as its row (K10 flipped).
- Owner-gone repair (`releaseOwnerGone`): the row delete first, then `dao.ReleaseFileObject`; notes "object shared with
  file X; kept", "object named by commit item X; kept", "object already missing", "object retained: release failed".
  The row transaction locks the File row `FOR UPDATE` as its first statement, re-checks the predicate on it and
  releases the pair read from the locked row (`deleteOwnerGoneRow`, code review r1 F3). No deviation from design §3.5
  remains for the repair. Pin: `TestDeleteOwnerGoneRowLocksTheRowFirstOnMySQL` (dry run).
- Rule for upstream changes: a new user-data delete path that removes File rows or commit rows releases their pairs
  after its row transaction, never before.
- Pins: `internal/service` (`user_delete_object_test.go`) `TestDeleteUserKeepsAnObjectAnotherAuthorsHistoryNames` (UD1, UD2),
  `TestDeleteUserReleasesAnObjectOnlyItsRowsNamed` (UD3), `TestDeleteUserReleasesTheHistoryObjectsOfItsFolders` (UD4),
  `TestDeleteUserLeavesTheSameKeyInAnotherBucket` (UD5), `TestDeleteUserRemovesNoFileObjectWhenTheRowsStay` (UD6),
  `TestDeleteUserReportsARetainedObject` (UD7), K1-K26 (K10 flipped); `internal/service/document`
  `TestRepairLinkedFilesKeepsAnObjectACommitItemNames` (RP1), `TestRepairLinkedFilesKeepsTheObjectWhenTheRowDeleteFails`
  (RP4), K23-K26.

## L52 — The linked-file repair writes its report to its own `--report` file (handover unit 5 fix 1, 2026-11-17)

Design `audits/u5_small_20261117/design.md` "Fix 1"; ledger 2026-11-14 open item (the JSON report interleaved with
log lines on stdout).

- `--repair-linked-files` requires `--report <path>` (`--help` excepted); `--report` without the mode is refused. The
  report (one JSON line per entry, then the totals line) goes to that file only; stdout keeps the zap and GORM logs.
  The file is created with `O_CREATE|O_EXCL` before the repair runs, so an existing file (an earlier run's report) is
  refused unchanged and nothing is written; a write, sync or close failure exits 1.
- Lab run: the api service's root is read-only and its tmpfs dies with `run --rm`, so a one-off run binds a host
  directory writable by uid 0 or gid 1000 (`-v <hostdir>:/report`, `--report /report/<name>.jsonl`).
- Rule for upstream changes: an upstream merge that adds a stdout writer to the server startup path needs no change
  here; a new standalone command whose output a caller parses writes it to a file as this one and `--fork-abstain` do.
- Pins: `cmd` `TestParseArgsRepairLinkedFiles` (accepted forms, `--report` missing, blank or without the mode, help
  text), `TestRepairLinkedFilesWritesTheReportToItsFile` (file filled, stdout empty),
  `TestRepairLinkedFilesRefusesAnExistingReport`.

## L53 — A dataset-file link copy writes its Document, File row and mapping in one transaction, the folder lock first (handover unit 5 fix 2, 2026-11-17)

Design `audits/u5_small_20261117/design.md` "Fix 2" (adopted reading of the handover line "Lab U1 linking is not
atomic"); RC-146/147 design §2 (U1) states `copy-failed`, `insert-failed`, `file-row-failed`; `rollback-failed` is gone.

- `copyDocumentToDataset` (RC-146 U1): `ensureKBFolder` and the object copy as before, then one transaction:
  `dao.LockParentFolder` on the target's dataset folder (L48), `insertDocumentTx` (the body of `InsertDocument`:
  document, `doc_num`, owner grant, fork snapshot, L18 order unchanged), then the File row and mapping (`kbFileRows`,
  the rows `addFileFromKB` writes). A failed step or a crash before the commit leaves no row; a failed step or a
  commit error removes the copied object. Residual: a commit that errors but landed leaves the rows without their
  object (design note "Fix").
- Lock order: the folder row before the knowledgebase row, the direction of `deleteDataset`, user delete and connector
  rebuild (`file` rows before `knowledgebase`); an aborted dataset delete is the expensive deadlock victim (objects
  and engine data are gone before its row transaction). The upstream rename (`UpdateDataset`) takes the
  knowledgebase row first; a link racing a rename of its target can deadlock and InnoDB aborts one of them. A rename
  victim answers `CodeConflict` (`UpdateDataset` maps 1213/1205 from `renameDatasetFolder`).
- Both link transactions (this one and L54's) run after `LinkToDatasets` answered, so a lock conflict is retried
  through `dao.RetryLockConflicts` (three attempts, the one owner; user delete uses it too). Exhausted: no rows, the
  copy removed, state `lock-conflict`, logged at error level and audited (`link_file_to_dataset`, `CodeConflict`).
- `InsertDocument` and `addFileFromKB` keep their own transactions for every other caller (upload, empty and web
  upload, connector sync); the LOCAL link branch has its own transaction (L54).
- Rule for upstream changes: an upstream change to `InsertDocument`'s body goes into `insertDocumentTx`; an upstream
  change to the File row `addFileFromKB` writes goes into `kbFileRows`.
- Pins: `internal/service/document` `TestLinkDatasetFileWritesNothingWhenAStepFails` (cells A1-A6, V1-V6; replaces
  `TestLinkDatasetFileKeepsTheObjectWhenTheRollbackFails`, which pinned the half-done state),
  `TestLinkDatasetFileLocksTheFolderBeforeTheDocument`, and the other `TestLinkDatasetFile*` pins as controls;
  `internal/service/dataset` `TestDatasetRenameAnswersConflictOnALockConflict`; integration (lab MySQL)
  `TestLinkRacingDatasetDeleteWaitsForTheFolderOnMySQL` (I1), `TestLinkRacingDatasetRenameHasOneVictimOnMySQL` (I2);
  retry: `TestLinkRetriesALockConflict`, `internal/dao` `TestRetryLockConflicts`.

## L54 — A LOCAL file link writes its Document and mapping in one transaction, the file's row lock first (handover unit 5, coordinator item 2, 2026-11-17)

Design `audits/u5_small_20261117/design.md` "Fix 3".

- `convertFiles`' branch for a non-dataset File (LOCAL or a skill-space row) calls `insertLinkedDocument`: one
  transaction that locks the File row `FOR UPDATE`, then `insertDocumentTx`, then the mapping. A failure leaves
  neither row; a File gone by the lock refuses the link. States `file-lock-failed`, `file-gone`, `insert-failed`,
  `mapping-failed`, logged as "convertFiles: file not linked".
- Lock cycles: file delete, move and commit lock the File row without a document or knowledgebase lock first. User
  delete deletes mappings and documents before File rows and can cycle with a link; InnoDB aborts one and both
  retry their transaction (`dao.RetryLockConflicts`, L53).
- Rule for upstream changes: an upstream change to the shared-link insert goes into `insertLinkedDocument`; never
  write the mapping outside the Document's transaction.
- Pins: `internal/service/document` `TestLinkLocalFileWritesNothingWhenAStepFails` (L1-L4 for both shapes),
  `TestLinkLocalFileLocksTheFileBeforeTheDocument`, `TestLinkNonDatasetFileKeepsTheSharedLink` (control).

## L55 — The fork dataset create runs upstream's create checks in upstream's order (register RC-169, 2026-11-17)

Design `audits/u5_small_20261117/design.md` "Fix 4".

- `DatasetsHandler.CreateDataset`: both routes ask `datasetAppQuotaRefused` (the application quota, Apps 1) before
  the service; the fork route checks the user's own tenant, where it writes, after reading the body.
- `CreateForkDataset`: after the tenant lookup and before any write, `CheckTenant(tenant, member)` then
  `CheckFeature("dataset", write)`, refused through `permissionresponse.Normalize`; `GrantResourceOwner` inside the
  knowledgebase's transaction right after its insert. `forkCreateChecker` is the test seam.
- Rule for upstream changes: a check upstream adds to `CreateDataset` (handler or service) is added to the fork route
  in the same position; a new quota or grant goes through the shared helper or the seam.
- Pins: `internal/service/dataset` `TestCreateForkDatasetRefusesANonMember`,
  `TestCreateForkDatasetRefusesWithoutTheDatasetWriteFeature`, `TestCreateForkDatasetChecksInUpstreamsOrder`,
  `TestCreateForkDatasetWritesNothingWhenTheGrantFails`. The quota has no OSS pin (`billing.Get()` is nil without
  `ee`), and `RAGFLOW_GO_TAGS=ee` does not compile in this tree.

## L56 — The fork update renames the dataset folder with the dataset, after the knowledgebase lock (register F-R, 2026-11-17)

Design `audits/u5_small_20261117/design.md` "Fix 5".

- `updateForkDatasetPass`: when the name changes (case included), `renameDatasetFolder` runs in the update's
  transaction after the knowledgebase row lock and the profile row, as upstream's `UpdateDataset` does. A lock
  conflict answers `CodeConflict` (`datasetChangedMessage`); the folder's refusal keeps its code and message;
  another failure answers "Database operation failed"; every refusal rolls the update back.
- Rule for upstream changes: a change to upstream's rename (`renameDatasetFolder` or its call in `UpdateDataset`) is
  applied to the fork route in the same position.
- Pins: `internal/service/dataset` `TestUpdateForkDatasetRenamesTheDatasetFolder` (R1-R4),
  `TestUpdateForkDatasetRenameRollsBackWhenTheFolderRefuses` (R5-R7),
  `TestUpdateForkDatasetRenamesTheFolderAfterTheDatasetLock` (R8).
- This is the lab fix of register RC-126 (2026-11-27 pins): `TestUpdateForkDatasetRenamesTheFolderOnTheRerunPasses`
  (R9 vision second pass, R10 embedding verdict re-run, R11 both: the pass that commits renames once); MySQL
  (integration tier, `docker/go-lab-mysql-it.sh`) `TestForkRenameUploadDeleteLeavesNoDatasetFolderOnMySQL` in
  `internal/service/dataset` (fork create, upload, rename, upload, delete: one folder throughout, none after the
  delete; a case-only rename is its own cell) and the `fork route` cell of
  `TestLinkRacingDatasetRenameHasOneVictimOnMySQL` in `internal/service/document`.

## L57 — Fork mode is one process-wide signal; off fork mode no upstream path touches a fork table (handover unit 6, fork predicate, 2026-11-17)

Design `audits/seam_audit_20261114/fork_predicate_design.md` v1.2 (D1-D6, reviews r1 and r2).

- Signal (D1): `internal/forkmode` decides fork mode once at process start from `Config.DocEngineType()` (the
  `DOC_ENGINE` environment variable over service_conf `doc_engine`; `cmd/fork_mode.go` `initForkMode`, before
  `dao.InitDB`). A process that never decided answers on, so the fork-table reads run (fail closed). The
  `ForkSettingsMode` method of `DatasetService` (`internal/service/dataset/fork_routes.go:41`; `DocumentService`'s is
  gone) reads it, not the engine type; its callers (`crud.go` `ListDatasets` `:1134`, `handler/dataset.go:286`,
  `server/api/fork_models.go:22`) are unchanged. The two `VisionStore` probes (`forkrun.engineVision`,
  `dataset.forkVisionStoreOf`) answer none off fork mode. Engine-capability checks stay engine checks
  (`document_dataset_update.go` rename, `internal/service/user_delete.go` memory refusal, `:213-215`, and per-dataset chunk-store drop, `:245-249`).
- Startup check (D2): `dao.CheckForkProfiles` refuses an api, ingestor, admin, syncer, chatter or standalone start (`cmd/fork_mode.go`
  `checkForkMode`, after `dao.InitDB`) with fork mode off and any `fork_dataset_profile` row. Preconditions, not
  enforced: P1 every process of a stack runs one effective engine (the lab: one shared service_conf, no `DOC_ENGINE`;
  an engine change stops the whole stack); P2 the lab-data import, its rollback and a backup restore run with the app
  stopped (`TestManualImportLab`'s comment).
- Predicate entry (D3): `internal/forkprofile` `Scope` (Classify), `Of` (Get), `Config` (ProfileConfig), `Any`
  (AnyForkProfile) and `Guard` (the former `dao.NewForkGuard`, mode read when the guard runs) answer none without a
  statement off fork mode and run the DAO query otherwise. The design's `Projection` is `Config` (dataset detail,
  metadata-config refusal, parser-config apply route) and `Any` (document responses): two queries, two names.
  Early returns: `ChatSessionService.forkRoute`, `forkrun.GuardDocumentsByID` (file delete, folder delete, move,
  re-parse preparation), `userDeletionData.guardForkDocuments`, `checkForkDocumentRow`, `applyForkVisionToggle`
  (`applyForkKB` runs only after `checkForkKB`). Call-site gates on the caller's transaction: `insertDocumentTx`'s
  snapshot (every insert: `InsertDocument`, the upload batch, both link copies), `deleteDocRecordWithCounters`, `dao.RebuildConnector`, `IngestionTaskDAO.Delete`'s and the user delete's
  `MarkVisualGraphDue`, `deleteDataset`'s `DeleteByDataset`, the user delete's fork-row removals (profiles, document
  configs, object inventory). `linkDatasetFile` reads the source's fork config only in fork mode. The purge and
  visual-graph sweeps start from `Ingestor.startForkSweeps`, which starts neither off fork mode.
- Rule for upstream changes and new fork code: an upstream path that asks whether a dataset is fork-profile goes
  through `forkprofile`, or reads a fork table only behind `forkmode.Enabled()`; a fork-table statement reachable off
  fork mode is a defect. The per-dataset predicate the operator's dataset-type decision needs (unit 7) uses
  `forkprofile.Of`/`Config`/`Scope`, not a new read.
- Pins: `forkmode` `TestInitAndUnsetMode`; `forkprofile` `TestShapesOffForkModeReadNothing`,
  `TestShapesInForkModeRunTheQuery`, `TestGuardReadsTheModeWhenItRuns`; `cmd`
  `TestRunServerWiresForkModeAroundInitDB` (reads `runServer`'s body), `TestInitForkModeFollowsDocEngineOverServiceConf`, `TestCheckForkModeRunsInTheServingProcesses`; `dao`
  `TestCheckForkProfiles`, `TestIngestionTaskDeleteOffForkModeReadsNoProfile`,
  `TestRebuildConnectorOffForkModeTouchesNoForkTable`; and `*OffForkMode*` pins in `service`, `service/nlp`,
  `service/chunk`, `service/dataset`, `service/document`, `service/file`, `agent/tool`, `handler`,
  `ingestion/service`, `ingestion/forkrun`, each over a database holding a fork profile with the
  `forkmodetest.ForbidForkTables` tripwire (all four fork tables) armed; `TestDatasetForkSettingsModeFollowsForkMode`,
  `TestDocumentForkDatasetFollowsTheProfile` (L65), `TestForkVisionStoreProbeFollowsForkMode`,
  `TestEngineVisionFollowsForkMode`. The off pins run the entry, except: the chat, retrieval and navigation guards
  (the guard the real constructor installs), the run dispatch (`forkProfileOf`, shared with the delivery's lease),
  `start` (`startForkSweeps`), the skill-space delete (the same `DeleteFiles`) and the other two
  `SetVisionDocAvailability` callers (the same gate).
- Premise amended by unit 7 (design `audits/unit7_create_form_20261117/design.md` v2.1, §4; predicate design
  amendments to F3, D3 and D5). It took effect with units C3 and D1 (L64, L65).
  - "Fork mode on" no longer means "every dataset profiled". With fork mode on, `forkprofile` answering "none" now
    marks a supported upstream dataset.
  - The `ForkSettingsMode` readers that decide a dataset's kind change:
    - Create (`handler/dataset.go`) picks by the `dataset_kind` query value.
    - The upstream create refusal (`crud.go:66`) is removed.
    - Update and `CheckEmbedding` (`handler/dataset.go`), the upload name rule and the PATCH
      (`handler/document.go`), and `validateDocumentName` take the per-dataset answer.
  - `ForkSettingsMode` stays for `ListDatasets` and `wireForkModels`.
  - The rename check in `document_dataset_update.go` (`checkRename`) becomes per-dataset: only a fork dataset is
    probed.
  - The memory refusal and the per-dataset chunk-store drop in `internal/service/user_delete.go` stay engine checks.
  - The `VisionStore` probes keep working through the engine router, which passes `VisionStore()` on (design §3.2,
    review r2 N1).
- Tests: fork mode is process-wide; a test that needs upstream routing declares it off (`forkmodetest.Off`, or the
  upstream create fixture `testDatasetCreateService`), a fork test that sets a qdrant-typed engine declares it on.
  Such tests never call `t.Parallel`.

## L60 — Upstream datasets on the qdrant engine live in one collection per dataset, written and searched by `qdrant.ChunkStore` (unit 7 C1/C2, 2026-11-17)

Design `audits/unit7_create_form_20261117/design.md` v3.1 §3.1, §3.3, §3.4, §8; C0 `c0/c0_report.md` r2.

- Layout (`internal/engine/qdrant/chunkstore.go`): `chunks_<baseName>_<datasetID>`, `baseName` = `ragflow_<tenant>`;
  dense `q_<dim>_vec` (cosine), sparse `lexical` (modifier idf), payload = the chunk map without its vector,
  `kb_id` stamped, `available_int` defaulted to 1, `lex_terms` and `lexical_spec_kwd`; point id
  `StorageID(chunk id)`, the chunk id in `payload.id`; payload indexes `doc_id`, `lex_terms` (keyword),
  `available_int` (integer). The `chunks_` prefix keeps these collections out of every `ragflow_` predicate
  (`TextCollection`, the fork's migration scripts). Fork collections, their writer and `qdrant.DocEngine` are
  untouched.
- Lexical spec (`chunkstore_lexical.go`, `lexicalSpecVersion` = `u7-lexical-2-fnv1a32`): QueryBuilder's seven fields
  and boosts (titles `^2`/`^2`, the tag's); token fields split on whitespace, a `*_kwd` value one term as stored;
  FNV-1a 32 term index; weight = Σ boost × tf-part (min(tf, 1), or tf/(tf+1.2) for `*_ltks`). The set no longer
  equals the Elasticsearch empty-Fields default (`internal/engine/internal/esoscommon/chunkfuncs.go`, titles `^10`/`^5`); an empty Fields list
  still means the indexed set, which keeps the raw BM25 fallback (`internal/agentic_rag/bm25_service.go`) served. A QueryBuilder field
  list with other boosts is refused by the gate, pinned across packages by
  `TestQueryBuilderFieldsPassLexicalGate` (`lexical_querybuilder_test.go`). Changing any rule changes the version
  constant; stored points then need a rewrite.
- Write side: create on the first write carrying a vector; a vectorless first write is refused
  (`ErrStoreMissing`); another dense size is refused when the collection holds points (`ErrStoreSize`), recreated
  when it is empty. `UpdateChunks` on a missing collection is a nil no-op; a lexical or dense change is two writes
  (the changed payload keys with `set_payload` plus `delete_payload` for a removed key, then vectors; a re-run
  repairs). Only the changed keys are written, so a concurrent write to another key (an availability switch) between
  the read and the write survives (review r1 finding 1). A selected `q_*_vec` (the knowledge compiler's
  dimension-agnostic selection) resolves to each collection's dense vector (finding 4). Conditions are translated after `types.CompilationFilter`; an
  unknown value shape is refused, never dropped. `AdmitCreate` is the creation hook the router fills (R13).
- Search side (`chunkstore_search.go`, `chunkstore_query.go`): the `query_string` subset QueryBuilder emits is
  parsed (anything else is an error naming the position); `minimum_should_match` is a `min_should` count over the
  top-level clauses with a floor of one, and a lone unboosted group is unwrapped (both follow Lucene's classic parser
  as recalled, not checked against Elasticsearch); boosts are digits[.digits] with an optional exponent (`9e-05`, which `%v` prints in Question's second branch;
  coordinator decision 2026-11-17); hybrid = dense hits under the lexical
  filter, then lexical-only matches (`_score` 0); `Total` exact for listings, text and hybrid; dense `_score` and
  `KNNScores` are raw cosine. Other fusion weights, other text field sets, a scored match with `OrderBy` and unknown
  options are refused by name.
- Upstream merge rule: an upstream change to the Elasticsearch filter builder, `QueryBuilder.Question`'s output
  syntax, the default field set or a new `ExtraOptions` key must be mirrored here, or the pins
  (`chunkstore_*_test.go`, the reference evaluator `esMatches`) go red first. Integration:
  `docker/go-lab-qdrant-it.sh` against qdrant-go.

## L64 — The qdrant engine is a fork-owned router per dataset kind; upstream features it cannot serve are refused at their entry (unit 7 C3, 2026-11-17)

Design `audits/unit7_create_form_20261117/design.md` v3.1, §3.2-§3.4b (astra r1/r2, sol C0/v3).

- `internal/engine/fork_qdrant_router.go`: `newDocEngine`'s qdrant case (`internal/engine/backends_default.go:73`) builds `forkQdrantRouter` in front of the
  bounded `*qdrant.DocEngine` and the upstream store (`qdrant.ChunkStore`, the `upstreamChunkStore` interface). It is
  an explicit type with named fields, never an embedding: every `engine.DocEngine` method is written out, so a new
  interface method does not compile without a routing rule, and an optional interface of the bounded engine is not
  promoted unseen (`TestRouterCoversTheBoundedMethodSet` walks its method set).
- Routing: the chunk methods by `forkprofile.Of(datasetID)` (profile: bounded engine, today's answers and refusals;
  none: the store); `GetChunk` and `Search` by `forkprofile.Scope(ids)` (a mix: `ErrForkMixedRetrieval`); an empty
  dataset id or an index that is not `ragflow_<tenant>` (memory, skill) stays on the bounded engine without a read; a
  `Search` on a dataset index without `KbIDs` is refused (`ErrSearchWithoutDatasets`); `KNNScores` goes to the store;
  metadata, pure helpers and engine facts to the bounded engine. A predicate read error fails the call. Creating an
  upstream collection needs the knowledgebase row (`ErrUpstreamDatasetMissing`, through `AdmitCreate`).
- Optional interfaces: `DocumentChunksIndexed`, `ScrollAvailableIDs` and `DetachDocumentOwner` serve fork datasets
  only (`ErrNotForkDataset`); `VisionStore()` and `WipeVisualGraph` are passed on without the predicate.
  `WipeVisualGraph` deviates from the design's table: the dataset delete's second wipe and the superseded build of a
  deleted dataset wipe after the profile row is gone, and the wipe addresses only the fork's tenant collection.
  `chunkPagerankAdjuster`, `regexpSearchable` and `InsertChunksNoRefresh` are not implemented.
- Wiring: `newQdrantEngine` builds the bounded engine, `qdrant.NewChunkStore(client)` and the router, and sets
  `ChunkStore.AdmitCreate` to the router's `admitCreate` (the knowledgebase-row check, R13), so every request that
  creates a collection (create, a first insert, a recreate at another size) needs the dataset's row.
- Feature gate: `engine.RefuseDatasetFeature(ctx, engine, feature, kbIDs)` (the router's `RefuseDatasetFeature`;
  other engines refuse nothing) returns `DatasetFeatureRefusal` ("<feature> is not available for dataset <id> on
  the qdrant document engine", unwrapping to a code-102 `CodedError`) for a dataset without a fork profile. Ten
  entries ask it before the feature starts: `ChatPipelineService.AsyncChat` (`refuseUnservedFeatures`:
  `graph_search` with `use_kg`, `text_to_sql` when a dataset carries a field map; before the pipeline goroutine),
  `DeepResearcher.Research` (`use_kg`), Dify retrieval (`use_kg`, after the fork dispatch), `engineWikiService.QueryPages`
  and the `wiki_query` tool before `AvailableFor` (`wiki_search`), the `graph_explore` tool before the walk
  (`graph_search`), `NavService.ListClusters` and `ListChildren` with keywords (`nav_keyword_search`), and
  `DatasetArtifactService.GetWikiGraph` with keywords (`wiki_graph_keyword_search`, before any search).
- Service-side rules: `deleteDataset` drops a profile-less dataset's store on qdrant before the row transaction, with
  or without documents, and stops on a failed drop; it drops it again after the commit (review r1 finding 2: until
  the commit the row exists, so a write in flight can recreate and fill the collection; after it `AdmitCreate`
  refuses any recreate; a failed second drop is logged and leaves an orphan no route selects); user delete (`service.UserDeletionService`, `internal/service/user_delete.go`)
  drops a dataset the user created in another tenant per dataset on qdrant (finding 3), and on qdrant drops every
  deleted dataset's store again after its commit (`dropDatasetStoresAfterDelete`, the finding 2 rule; with the
  profile rows gone each drop routes to the upstream store, which names only `chunks_` collections; a failure is
  logged); `scoreSearchResult` returns a `KNNScores` failure on an engine
  that does not select the vector column (`selectsVectorColumn`, the same predicate that selects it); the wiki MAP
  rows pre-create the store on qdrant as on Infinity; `structureNodeLoader` names its datasets (`KbIDs`); the deep
  read's filter path (`fetchScoped`) pages to the engine's `Total` and fails when the engine stops short;
  `checkRename` probes only a fork dataset on qdrant (an upstream dataset takes upstream's rename).
- Pins: `engine` `TestRouter*`, `TestQdrantEngineAdmitsCreatesByTheDatasetRow`, `TestRefuseDatasetFeature`; `service/nlp` `TestScoreSearchResultKNNScoresFailure`,
  `TestNavKeywordSearchGate`; `service/dataset` `TestDeleteDatasetDropsTheUpstreamStore`,
  `TestDeleteDatasetKeepsForkDatasetsOffTheStoreDrop`, `TestDeleteDatasetStopsOnAFailedStoreDrop`,
  `TestDeleteDatasetDropsTheUpstreamStoreAgainAfterTheCommit`, `TestDeleteDatasetPostCommitDropFailureIsLogged`; `service`
  `TestDeleteUserDropsBeforeTheProfileRowGoes`, `TestDeleteUserDropsOtherTenantDatasetsPerDataset`,
  `TestDeleteUserDropsUpstreamStoresAgainAfterTheCommit`, `TestDeleteUserPostCommitDropFailureIsLogged`; `engine/qdrant`
  `TestChunkStoreLexicalUpdateKeepsAConcurrentWrite`, `TestChunkStoreDenseVectorWildcardResolves`;
  `service/document` `TestRenameOfAnUpstreamDatasetOnQdrantRewritesTitles`; `ingestion/knowledge_compile`
  `TestWikiMapRowsPreCreateTheQdrantStore`; `agentic_rag` `TestDeepRead*`, `TestGrepWithoutRegexpStaysRefused`,
  `TestStructureNodeLoaderScopesItsDatasets`, `TestGraphExploreRefusesUnservedGraphSearch`; `service`
  `TestAsyncChatRefusesUnservedFeaturesBeforeAnyModel`, `TestChatFeatureGateAdmitsServedChats`,
  `TestDeepResearchRefusesGraphSearchFirst`; `service/datasetartifact` `TestWikiGraphKeywordSearchGate`; `service/wikisearch`
  `TestQueryPagesRefusesUnservedWikiSearch`; `agent/tool` `TestWikiQueryToolRefusesUnservedWikiSearch`; `handler`
  `TestDifyRetrievalRefusesGraphSearchByName`.
- Fork-path change, deliberate (review r1 finding 5): the bounded engine's `GetFields` renders a map value (such as
  `tag_feas`) as JSON instead of `%v`, for fork datasets too. The reranker parses JSON and the fork's Python returns
  an object, so the old `map[k:v]` text scored every tag 0; Q1's byte-for-byte rule does not hold for map-valued
  fields.
- Rule: a new `engine.DocEngine` method gets a routing rule in the router; a new optional interface of the bounded
  engine is passed on with its gate or listed as withheld; a new upstream feature whose request shape the upstream
  store refuses gets a gate at its entry, never a fallback.


## L65 — A dataset's kind is read per dataset; the create names it in `?dataset_kind` (unit 7 D1, 2026-11-17)

Design `audits/unit7_create_form_20261117/design.md` v3.1, §4 and §5.1; coordinator defaults 2-4 and 7.

- Create (`handler/dataset.go` `createDatasetKind`, before the body is read): `POST /api/v1/datasets?dataset_kind=`
  `upstream` takes upstream's route (allow-list, `CreateDatasetRequest`, `DatasetService.CreateDataset`, no profile
  row), `fork` the fork's route (refused with 101 off fork mode); absent is the fork route in fork mode and
  upstream's otherwise; a repeated, empty or unknown value is 101 before anything is read or written. The kind is
  never inferred from the body. `DatasetService.CreateDataset` no longer refuses in fork mode; any parser, the table
  parser included, is accepted (coordinator default 7).
- Update, `CheckEmbedding` (`DatasetService.ForkDataset`, `forkprofile.Config`) and the document PATCH, the upload
  name rule (`DocumentService.ForkDataset`, `forkprofile.Of`) decide on the trimmed path id; the fork routes still
  receive the raw id. An id without a profile row (unknown, malformed, whitespace-only, upstream) takes upstream's
  route and wording (default 4). A failed kind read answers `CodeServerError`, never a route.
  `validateDocumentName` reads `ForkDataset(doc.KbID)`. `DocumentService.ForkSettingsMode` is removed;
  `DatasetService.ForkSettingsMode` stays for the create default, `ListDatasets` and `wireForkModels`.
- Rule: a new path that picks fork or upstream behaviour for a dataset reads `forkprofile` for that dataset, never
  `forkmode.Enabled()` alone; `forkmode.Enabled()` decides only defaults and process wiring.
- Pins: `handler` `TestCreateDatasetDispatchesOnDatasetKind`, `TestUpdateDatasetDispatchesPerDataset`,
  `TestCheckEmbeddingDispatchesPerDataset`, `TestDocumentPatchDispatchesPerDataset`,
  `TestUploadNameRefusalFollowsTheDataset`; `service/dataset` `TestDatasetForkDatasetFollowsTheProfile`, the
  upstream and table-parser create in the fork-mode create test, `TestDatasetKindRoundTripOnMySQL` (integration);
  `service/document` `TestDocumentForkDatasetFollowsTheProfile`, `TestRenameNameLimitFollowsTheDataset`.
- Wire goldens (unit G1): the upstream create, settings-save and rename bodies are
  `internal/service/dataset/testdata/upstream_{create_builtin,create_pipeline,update_builtin,update_pipeline,rename}.json`,
  read by the web's Jest (`dataset-creating-dialog`, `upstream-save-body`, `use-rename-dataset`) and by
  `handler` `TestUpstreamGoldensPassTheRoutes` (allow-list and decode) and `service/dataset`
  `TestUpstreamCreateGoldensAreAccepted`, `TestUpstreamUpdateGoldensAreAccepted` (the services accept and store them).
  A change to either side's body changes the golden, and both halves run it.

## L58 — An enrichment failure is classified by facts and paced by equal-time yield; no retry cap (handover unit 4, RC-154 lab counterpart, 2026-11-17)

Design `audits/rc154_155_lab_20261117/design.md` v2 with review r2's fold-ins R2-1..R2-6 (binding), U0 note
`u0_group_readers.md`. Lab counterpart of register RC-154 (production steps P1-P7 in design §14).

- Wire (G0): golden `vision_sidecar/testdata/enrich_resource_wire.json`, read by `test_canonical_enrich` and three Go
  tests (`TestEnrichResourceWireGolden` in `visioncanonical`, `forkindex`, `forkrun`): resources, codes
  `resource_{unavailable,rejected}_<r>`, `stats.vlm` with `errors_unavailable/_rejected/_unusable`, and
  `POST /enrichment/resource {resource, event, bind}` with events begin/ok/end. The gateway keeps per attempt the
  call in flight and per resource the time of the last `ok` and of the last non-bind `ok`; `recordBackend` carries
  the resource (store/objects); a failed object get and a failed or 5xx Qdrant forward of an enrichment attempt are
  recorded.
- Sidecar (U1): `canonical_enrich.py` replaces `LLMBundle` in `task_handler` and the executor by a class whose
  network methods post begin/ok/end (end in a finally: R2-6); a failed call records its code and raises
  `ResourceCallFailed` (an `Exception`: review r1 F1), and `enrich` ends the run with `ResourceFailure` (a
  `SideEffectDenied`) carrying its code when the exception the handler raised holds it in its chain; `mark_bind` flags the bind's `encode(["ok"])` (R2-3);
  `call_facts` reads HTTP statuses only. Vendored `rag/llm/cv_model.py` (lab change, register RC-154):
  `CHAT_ERROR_NOTES` + `note_chat_error` in every `async_chat` handler that returns `**ERROR**`; inert without an
  armed list. `bounded_adjudicator` arms it per candidate and counts the error facts.
- Go (U2, U3): `ClassifyEnrichment(ClassifyInput)` in design §4.3's order; typed `ResourceError`/`SetupError` at
  every setup site; a model that cannot be resolved is `failed`, code `model`. `PrepareEnrich` gives the row's hold
  keys (model endpoints by host:port, plus store, objects, memory) before `Claim`. `Claim` counts executions
  (never reset for the row's life; `rearmRow` keeps them: R2-5), reconciles stamp = expected to done, makes a 0.01
  row waiting/interrupted, gates on an open hold of another trial. Every handler write is fenced on
  `progress = 0.01 AND retry_count = executions - 1`; a shutdown with the lease held hands the row back.
  `fork_resource_hold` (Go-only, fork table, read only behind fork mode: the enrichment handler acks off fork mode,
  the sweep starts from `startForkSweeps`; in `forkmodetest.ForbidForkTables`): suspect, open on a second document,
  close only on the trial's non-bind answer after the episode began (R2-2, R2-3). Lock order: task row, then
  records sorted by key after an upsert (`ON CONFLICT DO NOTHING`); the transaction is retried by
  `dao.RetryLockConflicts` (up to three attempts, not the design's one retry). Release: FIFO over every due waiting
  row declaring the key, `waiting_since` reset on each entry (R2-1), all slots in one transaction.
- U4: no marker cap; a marker attempt that fails on a store read or the planner keeps the marker and adds its
  duration to `process_duration`, `DueMarkers` skips it until due, a configuration write resets it; a refused plan,
  a `SetupError` or `ErrChildTooLarge` drops it. The marker revision is recorded on a re-armed row (one re-arm per
  revision, F9). D2 = yes (operator, 2026-11-17): `markerRearmsFailed = true`. Code re-arm: sweep kinds
  `failed`/`refused` re-run a row once under a new enrichment code identity (child codes; sha256 over the manifest
  digests of nine vendored files and the bytes of `canonical*.py`, computed in `newForkRunner`) or a raised
  `enrichmentRulesVersion` (Go codes; `TestEnrichmentRulesDigest` fails on any change of the rules files until the
  digest is re-recorded); `resource_rejected_*`, `lane_rejected`, `child_too_large` never. `--migrate` converts
  `retryable`, `exhausted` and lane `error` verdicts to `failed`/`legacy` and fails while any remains
  (`forkrun.MigrateLegacyEnrichmentVerdicts`, `internal/ingestion/forkrun/enrichment_migration.go:45`, run by the lab
  migrate hook, `internal/migration/fork_steps.go:25-41`). Since v1.1.0 (WP17 U3) every mode other than standalone
  and `--migrate` refuses to start while any remains: `RequireEnrichmentVerdictsMigrated` (`enrichment_migration.go:76`) is one of the lab
  readiness checks behind `migration.NeedsMigration` (`internal/migration/fork_steps.go:45-55`, `cmd/ragflow_server.go:551-566`); a
  pending conversion makes standalone and `--migrate` run it, and standalone is refused under fork mode (`:544-546`).
- Code review r1 (astra) fixes: (F1) a resource call raises `ResourceCallFailed`, an `Exception`, so the fork's
  `@timeout(60)` thread wrapper in `common/connection_utils.py` forwards it (a `BaseException` hung the caller until Go
  killed the child); `enrich` raises `ResourceFailure` with the code of the `ResourceCallFailed` in the chain of the
  exception the handler raised. No fork handler on the enrichment path catches a model call's failure and returns
  normally (the bind and `batch_encode_with_retry` re-raise; the vision and heading writers have no handler; VLM
  failures are lane facts, not resource calls), so a call a retry cleared never ends a run. (F6) `bounded_adjudicator` notes an exception raised by the bundle's `async_chat` (`NotingBundle`), so a
  handler without a `cv_model` note (Zhipu4V) is still counted. (F2) a store read during model resolution is a
  `ResourceError` on `store` (`modelError`: MySQL driver errors and its connection-state sentinels, net, bad
  connection, deadline, lock conflict); only a
  missing or unusable model is `failed`/`model`; the gateway listener is a `LocalError` (waiting/interrupted, no
  hold); `CodeRunner` is its own family (`runner:<childIdentity>`): a row failed on the runner re-runs once under the
  next built runner (a runner failure carries no child identity, so any built runner is new to it; the review
  asked for the rules family, which would re-arm only on a Go rules bump, not on a deployment fix);
  `enrichmentRulesVersion` = 5. (F3) a code re-arm records `rearm {for, cause, code}`; `Claim` under another identity
  is `foreign` (no write, the handler nacks); a run that ends with an outcome spends it, one that waits or is requeued
  on a settings change keeps it. A re-armed row its identity has not claimed within
  `EnrichmentStaleAfter` (that build is gone) is re-decided by the live sweep: re-armed for the live identity when
  untried, otherwise back to the failure it was re-armed from. (F4) a row a sweep could not re-decide (lease held,
  error) is no trial head until a sweep does; the set lives on the ingestor across passes because the cursor pages.
  (F5) the trial head is computed once per key per pass and forgotten when the pass releases a row of the key or the
  skip set changes.
- Rebase rule: a new enrichment failure path classifies by type or status, never by message; a new fork-table read
  of the enrichment path stays behind fork mode; a change of the rules files raises `enrichmentRulesVersion` when
  it can change a Go code's outcome; a change of a listed sidecar file changes the code identity and re-runs
  failed child-code rows once (expected).

## L66 — The HuggingFace driver embeds through the fork's jina runtime when the fork's predicate says so (unit 7b-A, 2026-11-17)

Design `audits/unit7b_upstream_usable_20261117/design.md` §1, §1.5, §2 (sol r1 and r2 folded, coordinator decisions).

- Hook in an upstream file: `internal/entity/models/huggingface.go` `HuggingFaceModel.Embed` begins with one guarded
  call, `jinaRuntimeRoot(...)`: its error is returned as is, `use` returns `h.embedRuntime(...)`. Nothing else in the
  driver changes. An upstream rewrite of `Embed` must keep this call first, before `APIConfigCheck`.
- Fork-owned file `internal/entity/models/huggingface_runtime.go`: the predicate (the vendored
  `should_use_remote_huggingface_runtime` over the instance's own `base_url`, gated on `forkmode.On()`, never on the
  driver's catalog URL), the `/embed` request (`model` = `runtime_model_name` or the row name cut at `___`, raw;
  `mode` from `Query`; `Authorization` only for a key other than `""`/`"x"`), the answer checks (count, the model's
  declared size: `EmbeddingConfig.Dimension`, then the catalog `max_dimension`, then uniform), the usage branch of
  `usage_tokens`, and `runtimeClient` (120 s, no redirect, `runtimeEndpointTransport`).
- `APIConfig.Profile` and `APIConfig.RuntimeModelName` (`types.go`) are filled only by `resolveTenantModel`
  (`internal/service/model_factory.go` `runtimeModelFields`): `runtime_model_name` = model extra, then instance extra
  (`or` chain); `profile` = the model extra's value when it has the key, else the instance's; a counting non-string
  value fails resolution naming the key.
- Config key `fork_sidecar.embedding_runtime_endpoints` (`internal/server/config/fork_sidecar_config.go`): a list of
  `host:port`, canonicalised (lowercase host, one trailing dot removed, port re-rendered in decimal); no port, an
  empty host, an IPv6 zone, a bad port or a non-list value fail start-up. `cmd/fork_mode.go` `initForkMode` installs
  it with `models.SetRuntimeEndpoints`. Only the runtime branch reads the list; a listed endpoint passes the scheme
  check only, every other URL the strict SSRF check. Unset or empty exempts nothing. Lab value
  `["model-egress:18080"]` (`/home/jo/rf/config_go/service_conf.go-lab.yaml`, single-file bind mount: recreate).
- Wire golden: `vision_sidecar/testdata/hf_runtime_embed_golden.json`, read by `models`
  `TestHFRuntimeGoldenPredicate`, `TestHFRuntimeGoldenCases` and by `test_hf_runtime_embed_golden` (lab-image
  unittest suite). A change on either side changes the golden, and both halves run it.
- Pins: `models` `TestHFRuntime*` (huggingface_runtime_test.go); `service`
  `TestResolveTenantModelCarriesRuntimeFields`; `config` `TestForkSidecarEmbeddingRuntimeEndpoints`; `cmd`
  `TestInitForkModeInstallsRuntimeEndpoints`; `forkmode` `TestOnIsTrueOnlyWhenDecidedOn`.

## L67 — `preprocessLaTeX` keeps the fork's delimiter handling (register RC-192 unit B, 2026-11-18)

Design `audits/rc192_web_jest_20261118/units.md` "Unit B" (sol SHIP).

- Fork behaviour in an upstream file: `web/src/utils/chat.ts` `preprocessLaTeX` is ragflow_p1's form (fork
  `4c682b97c`):
  - lazy `BLOCK_MATH_RE` and `INLINE_MATH_RE` without upstream's `(?<![a-zA-Z])` lookbehind. The lookbehind never
    protected `\right]` or `\big)`: their bracket follows a letter, not a backslash. It did break every formula that
    ends in a letter or a command;
  - `normalizeEquation`: trim only an equation without a backslash.
- Amended 2026-11-19 (register RC-201, merge `c91758fe2`, record `audits/rc201_latex_20261119/`, sol SHIP):
  - the fork's generic collapse `/\\{2,}([[\]()])/g` is gone: the delimiter regexes are `(\\+)\[…\\+\]` and
    `(\\+)\(…\\+\)`, capturing the opening run;
  - `unescapeEquation(equation, n, block)` de-escapes a formula escaped as a whole (n ≥ 2, all inner runs multiples of
    n, a run before two letters); in block math a run of exactly n before whitespace or `[` stays a row break;
  - pins P1–P17 in `chat.test.ts`; `audits/rc201_latex_20261119/render_replay.mjs` renders the shapes through KaTeX.
    `audits/rc192_web_jest_20261118/pipeline_replay.mjs` picks the new helpers by regex: keep both in step with
    `chat.ts`.
- An upstream change to these lines is merged onto this form, not taken over it.
  - Keep upstream's other helpers in the file (for example `decodeAngleBracketEntities`, #21055).
- Pins: `web/src/utils/__tests__/chat.test.ts` `preprocessLaTeX` block, one per input shape:
  - letter or command end;
  - trim and padding;
  - 3 and 4 backslashes;
  - #13134 (`\right]`, `\big)`);
  - multiple equations.

## L68 — `HighLightMarkdown` sanitizes the parsed tree only; no string-level DOMPurify pass (register RC-202/RC-205, 2026-11-18)

Design `audits/rc192_web_jest_20261118/units.md` "Unit C amendment". This deliberately deviates from ragflow_p1.

- `web/src/components/highlight-markdown/index.tsx` passes `preprocessLaTeX(children)` to `Markdown` unchanged.
  The rehype plugins are `rehypeRaw`, then `RehypeSanitizeAssistantMarkdown`, then `rehypeKatex`.
- Do not port ragflow_p1's `DOMPurify.sanitize` string pass (`bd14c4698`):
  - it predates upstream's tree sanitizer (`c7f22d49c`, GHSA-jv5f-3mqh-cxwf);
  - it strips HTML inside code fences. The embed dialog's snippet renders empty (RC-205, a production defect).
- An upstream change to the plugin list keeps the allow-list after `rehypeRaw` and before `rehypeKatex`.
- Executable check: `node audits/rc192_web_jest_20261118/pipeline_replay.mjs <repo root> <web/node_modules>` must
  print `XSS_SURVIVORS=0 CODE_TEXT_LOST=0` (exit 0).
  - It loads the real `MarkdownSanitizeSchema`, `MarkdownRemarkPlugins` and `preprocessLaTeX` from `web/src`.
  - Re-run it after any change to those files.
  - Also re-run it after an upgrade of react-markdown, rehype-raw, rehype-sanitize, hast-util-sanitize or
    rehype-katex.
- Pins: `web/src/components/highlight-markdown/__tests__/index.test.tsx` (plugin order; code text unchanged;
  entities decoded before parsing).

## L69 — The lab web is a separate nginx project on 127.0.0.1:13000 (W6 f1, operator decision D4, 2026-11-18)

Design `audits/w6_f1_lab_web_20261118/design.md`, reviewed by sol (`review_sol.md`, SHIP WITH FIXES; both findings
folded). Lab-only files: `docker/compose.go-web.yml` and `docker/nginx/ragflow.go-lab.conf`.

- `ragflow.go-lab.conf` adapts upstream's `docker/nginx/ragflow.conf` and mounts `docker/nginx/proxy.conf` unchanged.
  After an upstream change to either file, carry the location, caching or header change into the lab config.
- The proxied prefixes are the SPA's: `/api/v1/admin` → `ragflow-api:9381`, `/api/` and `/v1/` → `ragflow-api:9380`
  (`web/src/utils/api.ts`, `web/vite.config.ts`). A new prefix there needs a new `^~` location here.
- Never point the lab web, or a host `npm run dev`, at host `:9380`/`:9381`: those ports are production's
  (`ragflow_test`).
- Keep `proxy_request_buffering off`; the body limit is larger than the `/tmp` tmpfs.
- Build the bundle outside the repository, from a clean `npm ci --legacy-peer-deps=false` install. The host npm
  config skips peer dependencies, and the build copies the peer `monaco-editor`.

## L70 — The web Jest transformer runs babel only for files with hoisted jest calls (register RC-206, 2026-11-18)

Evidence `audits/rc206_jest_transformer_20261118/README.md`.

- `web/jest-esbuild-transformer.cjs` starts from ragflow_p1's transformer (fork `bab0de076`), with the lab's F2–F4
  fixes. Files that call a method jest-hoist hoists (regex
  `\bjest\s*\.\s*(mock|unmock|deepUnmock|enableAutomock|disableAutomock)\b`) first go through babel (`babel-plugin-jest-hoist`, `@babel/preset-typescript` with `isTSX: true`,
  `allowDeclareFields: true` and `onlyRemoveTypeImports` for `.js`/`.jsx`, plus
  `@babel/plugin-transform-modules-commonjs`). Then esbuild compiles every file with `import.meta.env` and
  `import.meta.glob` defined.
- An upstream change to this file is merged onto this form. Upstream's version (`6445390c2`) routes every file
  containing `ock(` through esbuild-jest's babel path, which has no TypeScript preset. Any suite that reaches a file
  with a call such as `setCurrentBlock(` and an imported type in an annotation then fails to compile.
- Lab dependency decision: `esbuild-jest` is removed from `web/package.json`. The transformer's own requires
  (`@babel/core`, `@babel/plugin-transform-modules-commonjs`, `@babel/preset-typescript`, `babel-plugin-jest-hoist`,
  `esbuild`) are declared devDependencies. An upstream merge that re-adds `esbuild-jest` drops it again.
- Pins:
  - `web/jest-esbuild-transformer.test.ts`: 9 cases, one per input shape. Each babel option is killed by exactly
    one pin.
  - `web/src/components/pipeline-operator-tabs/parser-config-validation.test.ts`: it mocks only `mermaid`, reaches
    `src/lib/editor/plugins/floating-selection-toolbar.tsx`, and fails under the `ock(` transformer.

## L71 — RC-144 is in the lab as a per-file vendor closure at fork `488e7379c` (operator, 2026-11-18)

Record `audits/rc144_lab_port_20261118/port.md`; review `review_sol_plan.md` (SHIP WITH FIXES, folded).

- Operator decision for this fork commit (L1: each re-copied production commit needs one): "the fix needs to be
  in". RC-144 is production's runaway-repetition stop, `5077773b8` plus its follow-up `488e7379c`.
- 34 vendored files sit at `488e7379c` over base `22bb64331`. RC-144 builds on fork drift (call-kind labels, slices
  A, S-B and S-C, the inv-231 evidence units), so a hand patch onto the base is not possible. The closure is the
  set of files that `vendor_tool update --path` needed, plus what the static-import check cannot see:
  - test-to-test imports;
  - tests that pin a moved module's old behaviour;
  - prompt content coupled to moved code (`vision_multimodal_grounding.md` rule 23);
  - `follow_up.py` with `prior_section_unit_header.md`, found by a delta-debugging reduction over the full fork
    overlay.
- Pins: `vision_sidecar/test_vendor.py` `PER_FILE_COMMITS` (empty since the L105 re-vendor; the 34 files are base entries at `de13f98db`, the moved-on ones included:
  `vision_pipeline.py` to `3aad236e8` by RC-224, `chat_model.py`, `llm_service.py` and `dialog_service.py` to
  `1d2360ebc` by L76, `answer_faithfulness.py`, `generator.py` and `test_dialog_service_final_answer.py` to
  `606afdaa5` by L79), plus the vendored RC-144 tests: `test_chat_model_rc144_stop.py`,
  `test_text_repetition_rc144.py` and `test_rc144_answer_sites.py`.
- The lab harness pins vendored line numbers. `harness/q1e_prod_retrieval.py` names the `llm_service.py` usage
  lines (now 260/266/349/368/421 in the vendored file at `de13f98db`), and `test_q1e_prod.py` and `q1e_driver.py` assert or cite them. A vendor update that moves those lines must
  move the pins in the same change.
- On a re-vendor or whole-tree update, keep these 34 files at `488e7379c` or later. Moving the base past
  `488e7379c` makes them plain base entries (done: the L105 re-vendor's base is `de13f98db`).
- Only `OpenAI_APIChat` opts in to the in-attempt stop (production's limitation). The lab answer models (TCM's
  `qwen…@OpenAI-API-Compatible`, `lab-chat-stub`) resolve to it.

## L72 — The vendor carries the fork's JSON test data and the scripts its tests read (register RC-214, 2026-11-19)

Record: `audits/rc214_vendor_test_data_20261119/` (design, sol plan review SHIP WITH FIXES with all four findings
folded, runs).

- `vendor_tool.safe_name` admits `.json` under each `TEST_ROOTS` entry and under `test/fixtures/` (`TEST_DATA_ROOTS`),
  after the FORBIDDEN check.
- Code outside `ROOTS` stays in `EXACT`, name by name. New entries: `scripts/audit_vision_image_refs.py`,
  `scripts/purge_undeclared_metadata.py`, `scripts/backfill_text_provenance.py` and `docker/jina_runtime/server.py`.
- Each file is vendored at its reader's commit:
  - at the then base `22bb64331` (all base entries at `de13f98db` since L105): the two `test/fixtures/` JSONs, the three scripts and `server.py`. `server.py` differs at
    `488e7379c`, and all three of its readers are base entries.
  - at `488e7379c`, now a base entry at `de13f98db`: `test/unit_test/api/db/services/inv231_stub_turn_golden.json`, the golden
    of `test_dialog_service_final_answer.py`.
- On a re-vendor, move each of these files together with its reader.
  - A new fork fixture in another format (`.pdf`, `.txt`) needs its own allowlist decision.
  - A new script a test reads needs its own `EXACT` entry.
- Pin: `test_vendor.py` `test_test_data_allowlist`. All 9 mutants are killed (`mutation.txt`).

## L73 — The tests of moved code move with it: five stale pin files at `488e7379c` (register RC-134/RC-136, 2026-11-19)

Record: `audits/rc134_136_pins_20261119/README.md`.

- RC-144's closure (L71) moved the code of RC-134/RC-136 (`vision_pipeline.py`, `citation_attribution.py`) to
  `488e7379c`, which contains the fork fix `20f1a44f6`. Its closure did not list the base tests whose blob differs
  at the target commit, so those tests stayed behind, passing (lacking newer pins) or failing.
- Enumeration (`stale_test_enumeration.txt`): 22 test files at the base differ at `488e7379c`. Five have every
  touching fork commit's code at `488e7379c` already (or byte-identical to it), judged per hunk, and are now plain base entries at
  `de13f98db` (`PER_FILE_COMMITS` is empty):
  - `test_normalize_markdown_structure.py` (RC-134's pins, `20f1a44f6`);
  - `test_follow_up_policy.py` (`ccd7aeb1a`);
  - `test_section_span_evidence.py` (slice A, `348ecb09f`);
  - `test_dialog_service_chat_tail_round3.py` and `test_dialog_service_nonstream_first_event.py` (slice S-C
    `4b969adc8`, plus the RC-166 fixture that calls `test_dialog_service_final_answer.isolate_turn_database_reads`,
    also at `488e7379c`).
- The other 17: 3 track fork code still at the base (RC-146/147 `c05eedf06`, inv-224 `1904b91e6`) and move with
  it. 14 carry only RC-166's test-isolation hunks (`d68f3aa18`); they are a separate unit (register RC-216), since
  `test/unit_test/conftest.py` needs the unvendored `test/unit_test/_db_isolation.py`.
- On a per-file update: list the base tests whose blob differs at the target commit, and the fork tests added up to
  it, and move each one whose code is already there (per hunk).

## L74 — RC-166's unit-tree isolation and the fork tests of code at `488e7379c` are in the vendor (register RC-216, 2026-11-19)

Record: `audits/rc216_fork_tests_20261119/` (design, sol plan review folded, full-tree runs).

- `EXACT` admits `test/unit_test/_db_isolation.py` and `test/unit_test/test_db_isolation_rc166.py` by name. The rest
  of `test/unit_test/` stays closed, and so do `test/unit_test/benchmark/`, `test/unit_test/jina_runtime/` and
  `test/benchmark/`.
- 24 files are base entries at `de13f98db` (`PER_FILE_COMMITS` is empty):
  - the 14 base tests whose only fork change is RC-166, both conftests among them;
  - the isolation module and its pins;
  - 8 inv-231 tests.
- The fork's `test/unit_test/conftest.py` now refuses every database connection in a pytest run over the vendored
  tree. That covers `forktest.sh` in both modes and `test_vendored_inv171`. A vendored test that reads a database
  fails, as it does in the fork. `--lab-services` still serves Qdrant and `init_settings`, and its throwaway MySQL
  is used only for the schema creation outside pytest.
- Pin `test_unit_conftest_and_its_isolation_module_move_together`: the conftest loads `_db_isolation.py` by path,
  which the closure check does not see. Move the two together.
- Still at the base, moving with their code: the tests of `c05eedf06`, `563608d33`, `1904b91e6` and `c4ac83413`;
  `test_grounding_unit_locator_inv231.py` (needs `test.benchmark.eu_harness`); the RC-185 jina runtime test (L72).
- Before an inclusion, check each test's imports, including `test.*` ones; the closure check skips them.

## L75 — `$$…$$` inside a paragraph renders as display math (register RC-226, 2026-11-19)

Record: `audits/rc226_display_math_20261119/` (design, sol design review folded, replays).

- `web/src/constants/remark-display-math.ts` `remarkDisplayMath` sits in `MarkdownRemarkPlugins` between
  `remarkMath` and `remarkBreaks`. It turns a double-dollar `inlineMath` that is a direct child of a paragraph into
  a flow `math` node (mdast-util-math's `pre > code.language-math` shape) by splitting the paragraph. Math in
  phrasing, headings, table cells and paragraphs holding raw HTML stays inline. A leading BOM shifts the offsets by 1.
- `preprocessLaTeX` (L67) still emits `$$…$$` on one line for `\[…\]`; the plugin is what makes it display math.
  The sanitizer (L68) is unchanged and must keep passing `pre > code.language-*`.
- An upstream change to `markdown-remark-plugins.ts` is merged around this entry, not taken over it. If upstream
  moves to a remark-math that renders `$$` inline math in display mode itself, re-run the replay and drop the plugin
  only if it stays 0 bad.
- Pins: `web/src/constants/__tests__/remark-display-math.test.ts` D1–D19 (13/13 mutants killed). Runtime:
  `audits/rc226_display_math_20261119/render_replay_rc226.mjs` (23 shapes). The record's copies of
  `pipeline_replay.mjs` and `render_replay_rc201.mjs` load the sibling module; the originals reject relative imports
  and no longer run against this tree.

## L76 — Provider streams are closed by their owner; a stream retries only before visible output (register RC-210, RC-211, RC-212, RC-218; 2026-11-19)

Record: `audits/rc211_vendor_20261119/` (design, sol diff review, astra seam pass, forktest before/after).

- 11 files sat at fork `1d2360ebc` (now base entries at `de13f98db`; `PER_FILE_COMMITS` is empty; `dialog_service.py`
  moved on to `606afdaa5` by L79 before that): `rag/llm/chat_model.py`,
  `api/db/services/{llm_service,dialog_service}.py`, `rag/advanced_rag/harness/stats.py`,
  `agent/component/{llm,agent_with_tools,message}.py`, `api/apps/services/provider_api_service.py`, and the pin files
  `test_chat_model_rc211_stream_close.py` (35), `test_stream_close_rc211.py` (6), `test_chat_model_rc210_stream_retry.py`
  (28). They carry production invariants 243 (`4fba706e6`) and 245 (`26fd52c1b`, `1d2360ebc`); the fork has no other
  change to the 8 code files since `488e7379c` (the RC-210 pin file also carries `16c045cda`, an ancestor).
- Authority: the operator's standing rule of 2026-10-12 (fix production bugs in the lab) and the queued handover
  unit, as for RC-224 (L1 asks for a decision per re-copied commit).
- The lab has no `verify_vision_rebase.sh`. Production's gate literals for invariants 243/245 (`aclosing(_committing(`,
  `committed=` at 24 spaces) are covered here by the digests in `PER_FILE_COMMITS` and the vendored pins run by
  `forktest.sh`.
- Lab seam: `canonical_answer.py`'s route copy still leaves the non-stream `rag_agent` generator to the finalizer's
  `aclose` task after its `break` (the fork route is unchanged); `drain()` and `TurnTasks.unclean` judge it as before.
  `harness/w2a_step0.py`'s `LLMBundle` wrappers forward with a plain `async for … yield`, and its `wait_for` turn
  deadline is the only lab cancel (harness only, not runtime).
- On a re-vendor or whole-tree update, keep these 11 files at `1d2360ebc` or later; a later change to the
  `llm_service.py` import block moves the q1e usage-line pins (L71).

## L77 — Fork dataset forms translate only existing keys (register RC-225, RC-227; 2026-11-19)

- Lab-added keys sit in upstream locale files: `knowledgeConfiguration.llmModel` (en 'LLM', zh '大语言模型'), and from
  RC-225 the restored `tocExtraction`/`tocExtractionTip`. An upstream merge of `web/src/locales/*.ts` can drop them.
- The guard is `web/src/pages/dataset/setting/fork-profile/__tests__/locale-keys.test.ts`.
  - It scans three roots recursively: `setting/fork-profile/`, `dataset/dataset/fork-profile/` and, since L78, the
    corpus gaps page `dataset/corpus-gaps/`.
  - en is required for every key it scans.
  - zh is held to the exact `ZH_UNTRANSLATED` list (RC-231).
  - A string default no longer excuses a missing key. W6 f2 U2 (2026-11-20) removed that skip and added the 13 OCR
    keys (RC-228).
  - Run it after every merge that touches the locales or the fork forms. Restore a dropped key; don't edit the pin.

## L78 — The corpus gaps page renders the Go coverage answer, all four buckets (W6 f2 U3, 2026-11-20)

- **Lab-added web touch points in upstream-owned files:**
  - `Routes.CorpusGaps` and its dataset child route (`web/src/routes.tsx`), mirrored in `web/__mocks__/routes.js`;
  - the sidebar item (`pages/dataset/sidebar/index.tsx`);
  - `api.datasetCoverage` and `startCorpusCoverage`/`getCorpusCoverage` (`services/knowledge-service.ts`);
  - the en keys `knowledgeDetails.corpusGaps`, `corpusGapsTip` and `corpusGapsPage.*`.

  The page and its hook live in `pages/dataset/corpus-gaps/`, which is fork-owned.
- **Contract:**
  - The page renders Absent, Weak, Covered and Unprobed in that fixed order (the wire sorts the keys).
  - It shows the per-row and top-level `failed_queries`.
  - A field missing from an older run reads as 0.
  - Auto sends no `symbol_map`.
- **Pins:**
  - Go goldens `internal/forkeval/jobs/testdata/coverage_result_cells.json` (`TestCoverageResultGolden`) and
    `internal/handler/testdata/coverage_get_done.json`, the raw R3 body (`TestGetCoverageDoneGolden`). Jest renders the
    latter.
  - `corpus-gaps/__tests__/` (page, route source pin), `services/__tests__/corpus-coverage-service.test.ts`,
    `sidebar/__tests__/sidebar.test.tsx`, and the L77 locale pin.
  - 16 mutants plus 2 more were killed (`audits/w6_f2_gap_20261120/u3_mutants.out`, `u3_record.md`).
- **Regenerating the goldens:** after a deliberate change to the Go answer shape, regenerate them with
  `UPDATE_GOLDEN=1` (writable testdata mount, see `u3_record.md`), then check the page against the new bytes. Never
  regenerate to silence a failure.

## L79 — A streaming final carries `answer_tail`; the grounded Stage-2 answer honours quote=False (register RC-209, RC-232a; 2026-11-21)

Record: `audits/rc209_232a_vendor_20261121/` (design, sol review, forktest before/after, sidecar suite, stub e2e).

- 11 files sat at fork `606afdaa5` (now base entries at `de13f98db`; `PER_FILE_COMMITS` is empty): `api/apps/restful_apis/openai_api.py`,
  `api/db/services/{dialog_service,answer_faithfulness}.py`, `rag/prompts/generator.py`, the prompts
  `vision_grounded_answer.md`, `answer_revision.md` and the new `grounded_evidence_with_prior.md`, and the tests
  `test_openai_stream_no_duplicate.py`, `test_dialog_service_final_answer.py`, `test_rc209_answer_tail.py` (6),
  `test_rc232a_quote_off_grounded.py` (29). They carry production invariants 250 (`b3b6e1438`) and 251 (`606afdaa5`);
  the fork has no other change to them since their earlier vendored commits.
- Authority: the operator's standing rule of 2026-10-12 and the queued handover unit, as for L76.
- The lab's OpenAI-compatible route is Go's (`internal/service/openai_chat.go`) and refuses fork-profile chats
  (`chat_pipeline.go` fork guard). The vendored `openai_api.py` hunk is therefore not on a lab runtime path. If the
  lab ever serves fork chats on that route, the Go stream emitter must send a final event's `answer_tail` as one
  `delta.content` chunk, counted in `completion_tokens`, and never re-send the final answer (#15286).
- On the fork chat route (`POST /api/v1/chat/completions`, answer workers) `quote` reaches `dialog_service` through
  `canonical_answer.py`'s `**req`. A streaming final may carry `answer_tail`; Go relays event `data` opaquely.
- Known edge (sol r1 F1, Low, not fixed): `answer_tail` repeats notice text already in `answer`, so a streaming final
  within a few hundred bytes of the worker's event cap (`MAX_EVENT`, 16 MiB) now exceeds it and ends as a boundary.
- On a re-vendor or whole-tree update, keep these 11 files at `606afdaa5` or later.

## L80 — The fork chat turn runs on the dialog columns Go checked (register RC-250, 2026-11-23)

Record: `audits/rc250_dialog_snapshot_20261123/` (enumeration, design, sol reviews, implementation evidence).

- Go's refusal read of the dialog in `ChatCompletions` is `ChatSessionDAO.GetDialogWithColumnTexts`: one SELECT of
  `dialog.*` plus the text of `prompt_config`, `llm_setting`, `meta_data_filter` and `kb_ids` (`dao.DialogColumnTexts`,
  nil for SQL NULL). The other `GetDialogByID` callers are unchanged.
- The answer frame carries them as the top-level key `dialog_columns` (`forkanswer.AnswerFrame.DialogColumns`, each a
  JSON string or null). The sidecar's `read_dialog_columns` checks the key set (`envelope_fields`) and the value types
  (`dialog_columns`); `run_turn` sets the four columns on the dialog it loads with the fork model's own
  `python_value`, before the `llm_id` default and `merge_generation_config`.
- Keep it on any upstream change of the chat completion read or the frame: a refusal Go checks must be decided on the
  values the worker serves. Shared golden `vision_sidecar/testdata/answer_dialog_columns.json` (Go
  `TestDialogColumnsGolden`, Python `DialogColumnsTests`, lab runtime `DialogColumnsDecodeTests`).
- Go and the sidecar change the frame key set together: deploy the Go binary and the sidecar in one step.

## L81 — The six vision ingestion keys follow the dataset; stages is a collection-schema setting (register RC-247; fork invariant 262; 2026-11-26)

Record: `audits/rc247_lab_port_20261126/` (plan, reviews, evidence).

- Vendored: fork `121177aa2` blobs of `qdrant_conn.py`, `artifact_enrichment.py`, both vision backfill scripts and the
  RC-247 pins; `vision_rag.py` and `dataset_api_service.py` carry only `7639b5cf2`'s hunks as lab changes
  (`vision_rag.py` until the lab takes `c4ac83413` with its test).
- Go `forksettings.visionParserConfigKeys` holds the six keys (`vision_use_toolkit`, `vision_pool_strategy`,
  `vision_pool_max_rows`, `vision_autocrop`, `vision_autocrop_threshold`, `vision_search_stages`) like the fork's
  `VISION_PARSER_CONFIG_KEYS`; the shared `fork_settings_golden.json` pins both sets. Ingest needs no Go overlay: the
  task's `kb_parser_config` is the profile, and the sidecar overlays with the vendored set.
- The stage raise (amended by P-RC267 U7, 2026-12-07; L107): a raise of the effective stages to 3 while the dataset's
  current generation holds any point is refused whatever the collection schema (lab rule RC-333). An empty current
  generation bumps, whatever the legacy points. There is no schema read and no drop; `planForkVisionSteps` and
  `VisionCollectionState` are gone. The stage raise is still part of the locked re-plan equality.
- Gateway S23s (`checkSplitStage1`): exactly the fork's split stage 1 (cascade `must:[base, has_vector]`, plain
  `must:[base] must_not:[has_vector]`, equal bases, the final query on both branches, equal stage-1 limits, global limit
  ≥ it); the single-cascade S23 is refused. Shared golden `internal/forkquery/testdata/rc247_stages3_requests.json`
  (Go `TestStagesThree*`, sidecar `StagesThreeTests`). Re-record it when the fork changes `_query_points_multivector`.
- Vision queries are counted per shape (`vision_query_<shape>`).
- The new sidecar and the old gateway refuse each other's 3-stage query: deploy the binary and the sidecar in one step
  with the app services stopped (the sidecar mount is live and workers respawn from it).

## L82 — The chat stream's flush buffer keeps every chunk's audio (register RC-249; fork invariant 263; 2026-11-26)

Record: `audits/rc249_lab_port_20261126/` (evidence, review).

- `web/src/pages/next-chats/chat-stream/run-stream.ts` coalesces a flush window's chunks with `mergePendingChunk`
  (`chat-stream/utils.ts`), never with a plain object spread: newest-wins for every field except `audio_binary`, whose
  non-empty segments are concatenated in arrival order; a null, empty or absent audio never erases a buffered one.
- Keep it on any upstream change of the stream driver or of `CompletionChunk`. Pins:
  `chat-stream/__tests__/run-stream-audio.test.ts` (the fork's file; the lab driver takes `question`, not `messages`).

## L83 — Commit head, file delete and dataset delete read under their row locks (register RC-158, RC-171, RC-172; 2026-11-27)

Record: `audits/rc158_171_172_tx_20261127/` (enumeration, design r2 FINAL, sol plan reviews, astra code review,
evidence, deploy).

- **Commit (`file_commit.go` `CreateCommit`/`authorizeCommitFiles`):** the pre-transaction head read only chooses the
  delete IDs to walk; after `lockFolderAncestry` the head is read again on `tx` (strict, the first plain read) and is
  the parent, the delete-rule tree and the tree written. Never a locking read on `file_commit` (gap S locks on its
  folder_id index deadlock commits on different folders). A batch with a delete ID absent from the discovery tree
  walks no delete ancestry. A live delete ID only in the in-transaction tree: `ErrCommitFolderChanged`, after the
  folder permission. Timestamps `max(now, head + 1)` on all four fields, kept by the `tree_state` update.
- **File delete (`file_delete.go`):** delete only the mappings read (`DeleteByIDs`); `deleteFileRow` counts the file's
  links after the File lock and refuses `ErrFileLinked`. Every writer that maps an existing File must lock its row first.
- **Dataset delete (`crud.go` `deleteDataset`):** row transaction order: dataset folder rows by id `FOR UPDATE`, the
  mapping and File steps, the documents `FOR UPDATE` + snapshot compare (`ErrDatasetChanged`), then the rest; errors
  wrapped with `%w`; `deleteDatasetErrorCode` answers conflicts `CodeConflict`.
- Keep all three on any upstream change of these paths; MySQL pins: `TestCommitsOnTwoEmptyFoldersBothSucceedOnMySQL`,
  `TestInsertAfterDatasetDeleteLockedItsDocumentsWaitsOnMySQL`, `TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL`
  (now expects the refusal).

## L84 — Commit targets' ancestors are folders of the commit folder's tenant (register RC-193; 2026-11-27)

Record: register RC-193; deploy `audits/window_20261128_deploy/`.

- `authorizeCommitTargets` (`file_commit.go`) runs G2a `commitAncestorsInTenant` after G2: every row between a
  row-writing target and the commit folder is `type == folder` of the commit folder's tenant, judged on the rows
  `lockFolderAncestry` already locked (no added read); refusal = the plain denial (404). Not judged: `source_type`
  (fork plan Q3), the commit folder's own ancestors, delete-only IDs. The fork's P-T12 cell is reversed here.
- Keep it on any upstream change of the commit path. Pins: P24-P26 (`file_commit_ancestor_test.go`, MySQL
  `TestCommitAncestorsUpToCommitFolderOnMySQL`).

## L85 — Skill-space cleanup keeps "deleting" until its folder is gone (register RC-277; 2026-11-27)

- `asyncDeleteSpace` (`skill_space.go`) marks a space deleted only when its folder is gone or was deleted; a folder
  delete that failed twice, or a panic, returns with the space at "2" (class-free). A repeat `DELETE /spaces/:id`, or a
  same-name `CreateSpace` by a caller with delete on that space (refusal names the id), re-drives it. One cleanup per
  space per process (`spaceCleanupRunning`). Keep on any upstream change; pins `skill_space_delete_retry_test.go`.

## L86 — Go chat TTS audio is per-delta hex on every stream (register RC-276; 2026-11-27)

- `synthesizeTTS` returns lowercase hex (the web's `hexStringToUint8Array`, Python's hexlify). Native and legacy
  stream deltas forward `result.AudioBinary`; the legacy final carries the audio only the final synthesized (not on an
  error final); chatbot SSE frames carry `audio_binary`; a chatbot result with a think marker and text sends the
  marker frame, then the reasoning+answer frame. Upstream PR candidate. Pins `chat_session_stream_audio_test.go`,
  `TestSynthesizeTTS_ReturnsHexString`, `TestStreamChatbotTurn_*`.

## L87 — Mixed fork+upstream dataset sets refused at save; Dify refusals are 400 (register RC-174, RC-175; 2026-11-28)

- `forkprofile.RefuseMixed` runs in `validateCreateDatasetIDs`, `validateRESTDatasetIDs` and `UpdateSearch`, after
  the per-dataset `OperationUse` checks and only on submitted ids. `UpdateSearch` checks every submitted id (checker
  errors normalised), stores the ids trimmed. Dify answers `ErrForkMixedRetrieval` and `ErrForkRetrieval` 400 /
  `CodeDataError`. The web list rename sends `search_config: {}`. Pins `fork_mixed_save_test.go`,
  `dify_retrieval_fork_test.go`.

## L88 — Chunk feedback weighs an unscored chunk min(mean, max) of the scored ones (register RC-131; 2026-11-28)

- `allocateFeedbackDeltas` (`chat_session.go`) keeps the fork's rule (`d2cc87e96`, invariant 265) over upstream's
  `signal = 1`; equal weights only when none is scored. Pins `TestAllocateFeedbackDeltas_RelevanceShapes`.

## L89 — Sidecar re-vendor at fork 317a1ee02 (register RC-127, RC-265, RC-131, RC-284, RC-263/264, RC-259 partial; 2026-11-28)

Record: `audits/vendor_1128_20261128/plan.md` (units A, B, C).

- Plain entries at `317a1ee02` (`VENDOR1128_COMMIT` in `test_vendor.py`): `vision_pipeline.py`, `dialog_service.py`,
  `think_log.py`, `chunk_feedback_service.py`, `redis_conn.py`, the GraphRAG lease chain (`general/index.py`,
  `graphrag/utils.py`, `common/misc_utils.py`) and their fork pins. A rebase moves them as fork blobs.
- RC-259 is partial in the lab: the fork's `test_rc259_store_ops_settle.py` is not vendored (it pins sites in
  `agent_api.py`, `canvas.py`, `chat_model.py`, `chunk_post_processor.py`, still at older commits); take it with them.
- The `source_head` base stays `22bb64331`; the other ~40 ahead files of prod batches 1-2 wait for a whole-tree update.

## L90 — Ingest overlay mirrors the dataset for stages and toolkit (register RC-269; 2026-11-28)

- Lab changes on base bytes: `vision_rag.py` (+`VISION_DATASET_DEFAULTED_KEYS`) and `task_executor.py`
  (`_effective_vision_parser_config` mirror), both `b92b6e154`'s hunks; the RC-247/RC-49 records carry RC-269.
- `canonical_plan.effective_vision_config(doc, kb, vision_keys, defaulted_keys)`: a defaulted key the non-empty
  dataset leaves None or unset mirrors the dataset (None stays None, unset is popped); an empty dataset config keeps
  the document's. Pins `test_effective_config_equals_the_forks`, `test_effective_config_mirrors_the_datasets_defaulted_keys`
  (opt-out cell included). Both goldens pinning `vision_rag.py` (`plan_enrichment_golden.json`,
  `fork_settings_golden.json`) move with any change of it.

## L91 — A failed symbol-map listing is a read failure, re-listed per request (register R-10; 2026-11-28)

- Wire: `symbol_maps` carries `available_error` (repr or null) and `listing_errors` (list, never null); `coverage_plan`
  may answer `{"read_error": repr}`. Golden cases `symbol_maps_failed`, `plan_failed` (`probe_compute_goldens.json`),
  decoded by `TestProbeDecodesTheListingGoldens`. Sidecar and binary deploy together (`DisallowUnknownFields`).
- Operator decision: the worker re-lists the coverage directories per frame (a named exception to the probe worker's
  fixed reads); the lexicon stays loaded once. `SymbolMapsCache` keeps a failed answer marked failed: `Cached` serves
  it and starts a refresh; `Get`/`Await` join a refresh, and a busy pool answers the failed answer at once; a late
  failed answer never replaces a clean one of its generation. A clean cached answer is not re-listed until the next
  `coverage_plan` or worker generation (kept divergence from the fork's per-request listing).
- Precedence as fork `_resolve_auto`/`_classify_auto`: `available_error` before `Detect`, `ConfigUnreadable` over
  `listing_errors`; explicit R2 answers `{100, repr, null}` on `available_error` only; evaluation unaffected.
- `GET /symbol_maps` ports `list_symbol_maps` at `fc9848db9`: configured entries listed (pathlib normalisation, `..`
  kept), a missing built-in skipped, a configured map file skipped, `Path.exists` stat errors raised first, any other
  failure `server_error_response`. Pins `probe_r10_test.go` (K1-K7b), `fork_eval_r10_test.go`, `symbol_maps_test.go`,
  `test_canonical_probe.py` listing cells.

## L92 — The text layer's encoded word space: invariant 286 and the boundary space, one rule in both parsers (register RC-285, RC-329; 2026-11-28)

Record `audits/rc329_rc285_space_20261128/` (design v3, sol reviews, code review, reparse).

- Vendored `pdf_parser.py`: `_UNSPACED_SCRIPT_CHAR` + `_keeps_text_layer_space` are the fork's `11db0f569` verbatim;
  `_chars_text` applies them to a `" "` glyph only (other whitespace as RC-128) and suppresses the next geometric gap
  after a drop; `__ocr` keeps the page's upright whitespace glyph centres (`_space_glyphs`) and each box's
  `text_x0`/`text_x1`; `_text_merge` (`_boundary_space`) inserts one space iff a glyph centre lies between the two
  text extents inside the current band (glyph y + `page_cum_height`), no whitespace at the join, and the predicate
  keeps it; the keys are popped. A fork rebase that rewrites `__ocr` or `_text_merge` must keep all four. Do not take
  a fork `__ocr` hunk blind: the lab's is the RC-128 rewrite.
- Go: `layout.KeepsTextLayerSpace` reads `layout/text_layer_space_classes.json`, generated in the lab image by
  `vision_sidecar/gen_text_layer_space_classes.py` (regex 2025.11.3, unicodedata 15.1.0); a Python or `regex` upgrade
  fails `test_text_layer_space` until the generator is re-run. `LineToTextBox` (predicate on `" "`, text extent),
  `AttachLineSpaces` at the end of `processPageBoxes`, `TextMerge` (same separator rule, `SameLineSpaces` offsets;
  the field was `RestoredSpaces` before RC-343, L97), `cleanIntraWordHyphens` (keeps a hyphen before a same-line
  space). An upstream rewrite of these keeps the
  `doctype.TextBox` fields `TextX0/TextX1/LineSpaces/SameLineSpaces` flowing from `processPageBoxes` to
  `Dehyphenate`.
- Shared golden `layout/testdata/text_layer_space_cells.json` (56 fork vectors + 6 lab cells), pinned on both sides
  with the exact count.
- Pins: Go `text_layer_space_test.go`, `text_layer_space_merge_test.go`, `dehyphen_inbox_test.go`,
  `pdf/text_layer_space_page_test.go`; sidecar `test_text_layer_space.py`, `test_rc329_boundary_space.py`.

## L93 — Chat audio is fed once per flush; the SSE hook buffers undelivered segments (register RC-275, RC-281; 2026-11-28)

Record `audits/rc275_rc281_web_20261128/` (design, sol reviews, mutants).

- RC-275 is the fork's `1b086eb2d` verbatim in `message-item/{hooks,group-button,index}.tsx` and
  `chat-stream/run-stream.ts`. The fork's `omitAudioSeq` in `services/chat-completion-stream.ts` is not ported: the
  lab request sends `question` + `files`, no history. An upstream change that sends history there must strip
  `audioSeq` as `use-send-single-message.ts` does.
- RC-281 (`hooks/logic-hooks.ts` `useSendMessageWithSse`): the frame id (since L94 from `nextAudioFlushSeq()`), the `pendingAudio` ref, the layout-effect
  drop keyed on a committed answer with text (the consumers' `if (answer.answer)` forward), and the send-start reset
  (pending audio, timer, answer). An upstream rewrite of `send` keeps all four; a consumer that forwards on another
  condition must change the drop condition with it.
- Pins: `message-item/__tests__/use-speech-flush.test.ts`, `chat-stream/__tests__/run-stream-audio{,-seq}.test.ts`,
  `hooks/__tests__/use-send-message-with-sse-audio.test.tsx`,
  `next-chats/hooks/__tests__/use-send-single-message-audio-seq.test.tsx`.

## L94 — The speech player is fed once it is ready; a remount feeds an unplayed flush only while streaming (register RC-292; 2026-11-29)

Record `audits/rc292_player_readiness_20261129/` (design v3, sol r1/r2, code review).

- `message-item/hooks.ts` `useSpeech`: a flush with an id that arrives before the player's `init()` resolved waits in
  `pending` and is drained as ONE concatenated `feed`; the module-level `fedFlushSeqs` records ids handed to a ready
  player by any instance; an id present at an instance's mount is due only if the row is `streaming`
  (`MessageItem` `loading` → `AssistantGroupButton` `streaming`); the init effect's cleanup cancels the drain, keeps
  `pending` and `destroy()`s the player in try/catch. Without an id the string-change rule is unchanged.
- Both drivers (`chat-stream/run-stream.ts`, `hooks/logic-hooks.ts`) draw ids from `utils/audio-flush-seq.ts`; a new
  driver that stamps `audioSeq` must use it too.
- An upstream change of `useSpeech`, of the player library, or of who renders flush ids must keep the four rules
  above. Fork side (agent driver, `next-message-item`) is prod's.
- Pins: `message-item/__tests__/use-speech-flush.test.ts` (RC-292 block),
  `hooks/__tests__/use-send-message-with-sse-audio.test.tsx` (pin 15), `utils/audio-flush-seq.test.ts`.

## L95 — The Go legacy stream's closing frame is the final event (register RC-282; 2026-11-29)

- `ChatCompletions` legacy branch: the closing frame says `final:true` and carries the final's answer as the native
  final sends it (no second visible-answer strip, so an authoritative final keeps its `<think>` block); only an empty
  final falls back to `ForkVisibleAnswer` of the streamed text (L98). It also takes the final's `prompt`, `created_at`
  (when set) and `chat_id`, as Python's `final_chunk = {**final_answer, "answer": visible}`. Deltas stay
  `final:false`; the audio rule of L86 is unchanged. Upstream PR candidate. Pins
  `TestChatCompletionsLegacyClosingFrameIsTheFinal`, `TestChatCompletionsStreamDeltaCarriesItsAudio` (legacy cells).

## L96 — Geometric word-space guard is the unspaced class plus pdf.IsCJK (register RC-344; 2026-11-29)

- `LineToTextBox` turns a wide gap into a space only when neither glyph matches `hasUnspacedScript`: the
  text-layer space table's `unspaced` class (Line_Break ID/SA/CJ, invariant 286) OR `pdf.IsCJK` (keeps Hangul, as
  the fork's `_CJK_PATTERN`; RC-351). Deliberate: ID pictographs and fullwidth forms are guarded too, and a
  script/Latin boundary on both sides. D1 = (a) (fork invariant 296): the gap rule is stricter than the
  encoded-space rule (invariant 286), wide punctuation included, so `A＆` and `－A` get no space; `，` (Line_Break
  CL) stays a boundary on either side. The vendored `_chars_text` gap test uses `_has_unspaced_script` (`_CJK_PATTERN` or
  `_UNSPACED_SCRIPT_CHAR` on either glyph, the fork's a05090c0f shape; lab change RC-344 on `pdf_parser.py`). The
  wrapped-line separator follows fork invariant 297 on all three writers (RC-408): Go `mergeTwoBoxes` writes
  `wrapSeparator` (`text_layer_space.go`, the twin of the vendored `_wrap_separator`: no space when the
  invariant-286 left side or the first character of the lower text is Line_Break ID/SA/CJ; Hangul syllables and
  conjoining jamo keep the space until RC-351, compatibility jamo do not; the texts are trimmed with the
  `str.isspace` set, as the fork's `str.strip`; a fork divergence from upstream's `" "`), the vendored `_wrap_separator` and `_naive_vertical_merge`
  join equal fork e167b23bc's hunks byte-for-byte, and the vendored `_chars_text` joins its lines with
  `_wrap_separator` on the text joined so far (no `_CJK_PATTERN` line join). Not covered: line breaks inside one
  Go detect box, which `LineToTextBox` reads as one glyph run under the gap rule (RC-411). Not covered either
  (RC-614, C, pre-existing; recorded in U14, 2026-12-09): the Go cross-page prose join, a fourth writer, uses its
  own separator (`lyt.JoinPageContinuations`, `internal/deepdoc/parser/pdf/parser.go:635`;
  `pageContinuationSeparator`, `layout/page_continuations.go:155-163`), not `wrapSeparator`. The separator is
  pre-existing (at BASE the same join sat in the General chunker,
  `72032afa8:internal/ingestion/component/chunker/general_pdf_continuation.go:19`); upstream `df95cdb6b` moved it into the
  DeepDOC parser and so changed its reach twice: the non-DeepDOC backends, which return before the DeepDOC branch
  (`internal/parser/parser/pdf_parser_common.go:477-497`), lost the join, and DeepDOC parses outside the General
  chunker's default-delimiter path gained it. Upstream-profile PDFs only; fork-profile PDFs run the sidecar. An upstream change of
  `mergeTwoBoxes` keeps `wrapSeparator`; pins `TestWrapSeparatorCells` (shared
  `layout/testdata/rc408_wrap_cells.json`), `TestMergeTwoBoxesWrapSeparator`, `TestNaiveVerticalMergeWrapSeparator`,
  sidecar `test_rc408_wrap_separator.py`. An upstream change of the gap rule keeps the class table as the guard. Pins `TestLineToTextBoxGapGuardByScript` (23 script cells, 8 D1
  decision cells); sidecar `test_rc344_gap_guard.py` (the same cells, the fork's multi-character glyph cells, CJ-only
  cells, threshold and whitespace-glyph cells, and the dropped-space suppression cell `ก，A`).

## L97 — In-box hyphen rejoin needs same-line evidence (register RC-343; 2026-11-29)

Record: `audits/rc343_inbox_hyphen_20261129/design.md` (v3).

- `doctype.TextBox.SameLineSpaces` (was `RestoredSpaces`): byte offsets of ' '/'\t' known to separate two glyphs of
  one line. `LineToTextBox` records the whitespace it writes between two content glyphs that overlap vertically by at
  least half the smaller height (finite geometry, `sameLineGlyphs`); `buildTextBoxes` copies them and clears them with
  a box's text before OCR fills it; `TextMerge` adds its restored separators. `cleanIntraWordHyphens` keeps a hyphen
  before such a space. Valid up to `Dehyphenate` only.
- Without evidence (OCR text, a Y-first multi-line detect box, whitespace at a box edge at a TextMerge join) the
  upstream rejoin applies as before. An upstream rewrite of `LineToTextBox`, `buildTextBoxes`, `TextMerge` or
  `Dehyphenate` keeps the field flowing. Pins `TestLineToTextBoxSameLineSpaces`, `TestSameLineGlyphsDegenerateGeometry`,
  `TestTextMergeCarriesLineToTextBoxOffsets`, `TestDehyphenateJoinEdgeWhitespaceResidual`,
  `TestSameLineSpacesMultiLineDetectBox`, `TestSameLineSpacesBuildTextBoxes`, `TestDehyphenateSameLineSpaces`.

## L98 — Chat and Ask finals carry the fork's think form (register RC-350; 2026-11-30)

- `think_tag.go` `ForkVisibleAnswer` (fork `_extract_visible_answer`, `<think>T</think>\n\nA`) builds the AsyncChat
  stream final (`decorateStreamFinal`: exactly one `</think>` splits, only the body is decorated), the solo stream
  final, the legacy closing fallback, the Ask final (from `StreamThinkTagDelta`'s raw text) and the agentic final
  (`agenticFinalAnswer`); `RemoveReasoningContent` (fork `_remove_reasoning_content`) strips the non-stream tool-loop
  answer and is what `answerIsError` reads at the five `**ERROR**` checks of `ChatCompletions`; native and OpenAI
  non-stream answers use `nonStreamVisibleAnswer`; OpenAI `final_content` is the final as sent; upstream
  `ExtractVisibleAnswer` keeps its strip form. Record `audits/rc350_visible_answer_20261130/design.md` (r3); pins in
  `fork_visible_answer_test.go`, `think_tag_test.go`.

## L99 — Ask and chat citations follow the fork's `insert_citations` (register RC-353, RC-360; 2026-11-30)

- `citation.go` `InsertCitations(ctx, scorer, answer, citationTexts, embedder, chunkVectors, tkweight, vtweight)`
  scores pieces with `nlp.HybridSimilarity` (fork `hybrid_similarity`; token-only when every cosine is 0) through an
  injected `citationScorer` (query builder + tokenize; nil = process-wide); `splitAnswer` / `applyCitations` are a
  port of `rag/nlp/search.py:1858-1945` (fork regex with U+060C/U+06D4, anchored fix-up, rune length ≥ 5, fence
  `\n`, rebuilt text). `citation_text.go`: `citationTextForChunk` (fork `citation_text_for_chunk`, page text, not
  `cited_content_with_weight`) and the `stripMarkup` / `pyUnescape` port of `common/string_utils.py` `strip_markup`.
- Ask (`ask_service.go`, `ask_embedding.go`, wired in `server.go`): `NewAskEmbeddingResolver` runs the dataset
  `OperationUse` check, then `bindAskEmbedding` (fork `_resolve_shared_kb_model_config`: `tenant_embd_id` first)
  before retrieval; the model loads only when a kept chunk carries a vector (upstream-kind; fork-profile chunks carry
  none, so they score on tokens as prod does, RC-359); `KbPrompt` returns the kept count and only kept chunks are
  scored and referenced; 0.7/0.3; rebuilt text adopted unconditionally; `doc_aggs` narrowed to cited docs (all when
  none match); API-key hint on the final. Chat (`decorateAnswer`): dataset ids to `HydrateChunkVectors`, no `dim > 0`
  gate, `1 - vsw` / `vsw`. `HydrateChunkVectors` has no engine skip (Go retrieval does not return vectors on
  Infinity/OceanBase/SereneDB). Record `audits/rc353_ask_citations_20261130/design.md` (r3); pins in
  `citation_test.go`, `ask_citation_test.go`, `chat_citation_test.go`, `citation_manual_test.go` (manual tier),
  `handler/searchbot_ask_citation_test.go`.

## L100 — Plain chat streams parse think tags like the fork's merged stream; OpenAI routes reasoning by the markers (register RC-352; 2026-11-30)

- `chat_pipeline.go` `plainThinkStream` (sender / endReasoning / finish) drives both plain stream callbacks
  (AsyncChat no-tool, AsyncChatSolo) through one `ThinkStreamState`, as the fork's `_stream_with_think_delta` parses the
  driver's merged stream (`<think>`, reasoning, `</think>`, content): content goes through `NextThinkDelta` (inline
  tags become `StartToThink`/`EndToThink` results; `BufferAnswerDelta` is gone), and every marker of every parser
  call is forwarded in order. `think_tag.go`: `EnterReasoning` returns the deltas the fork's parser emits for the
  driver's `<think>` chunk (a deferred close, the buffered answer, the open marker unless already in think) and puts
  the parser into think (`lastModelFull` is gone, L106); `ExitReasoning` the same for `</think>`; `endReasoning`
  sends one `EndToThink` only while the block is open; `NextThinkDelta` emits a close only when in think (fork
  `in_think` guard; also reaches Ask through `StreamThinkTagDelta`).
- `openai_chat.go` `openAIStreamEvents`: Answer between the markers is `reasoning_content`, otherwise `content`
  (fork `openai_api.py`); in-think text counts tokens, not `fullContent`. `chat_session.go`: a native marker frame
  carries the flag and the result's own text, not the tag text (the web merge appends the tag per flag);
  since v1.1.0 the channel client reads the completion stream in `chat_channel_rest.go`
  `consumeChatChannelRESTStream` (`:107`), which drives its think state from the flags (`:179-203`).
- Harness: `chat_stub.py` run option `reasoning_channel` streams `<think>R</think>A` as `reasoning_content` R +
  content A. Record `audits/rc352_openai_think_routing_20261130/design.md`, `audits/rc352_deploy_20261130/`; pins in
  `rc352_think_routing_test.go`, `chat_channel_test.go` (`TestStripChannelThink`), `chat_channel_rest_test.go`
  (`TestChatChannelRESTStreamDropsThinking`), `chat_session_stream_audio_test.go`, `test_chat_stub.py`.

## L101 — The retrieval stream final replaces the stored turn; solo keeps the deltas (register RC-356; 2026-11-30)

- `chat_pipeline.go` AsyncChat stream path: the final built by `decorateStreamFinal` sets `AnswerIsAuthoritative`
  (it carries the inserted citation markers the deltas lack), as the fork's `structure_answer` replaces the stored turn
  with a non-empty final. `AsyncChatSolo`'s final stays unflagged: the fork's solo stream yields no final and stores
  the deltas. `chat_session.go` ChatCompletions stream loop: the store takes `result.Answer` only when it is non-empty
  and (no deltas or authoritative); the `fullAnswer` reset runs only on a non-empty authoritative final (an empty one
  keeps the legacy closing frame's streamed fallback). An upstream change to the stream final or the session writer
  must keep both rules. Accepted divergence: the legacy route stores the visible fork form, not the fork's raw
  `think + answer`.
- v1.1.0 (WP17 U3, DM: both rules apply) in the same loop (`internal/service/chat_session.go`): the store rule decides
  `content` (`:1427-1430`); the tag's presentation copy is written by `setAssistantDisplay` only where
  `displayText(deltas, final)` differs from that content (`:1438-1440`), and the read API swaps it in
  (`messagesForDisplay`, `:2157`); the save is `updateSessionMessages` (`:1448-1450`), the stream path's only save;
  the `fullAnswer` reset follows (`:1453-1456`). The final then reaches `compactSessionAssistant` on the legacy
  (`:1477`) and the native (`:1553`) branch, which sets the in-memory assistant message to a non-blank final
  (`:2111-2116`) after the save, and no later save in the stream path writes it, so the stored content is the
  store rule's.
- Record `audits/rc356_stored_citations_20261130/design.md`, `audits/rc356_deploy_20261130/`; pins
  `TestChatCompletionsStreamStoresAuthoritativeFinal`, the authoritative checks in
  `TestAsyncChatStreamFinalIsForkVisibleForm` / `TestAsyncChatSoloStreamFinalIsForkVisibleForm`
  (`fork_visible_answer_test.go`), `TestChatCompletionsStreamFinalCarriesDecoratedReference` (`chat_session_test.go`).

## L102 — The sub-folder listing excludes a self-parented root (register RC-157; 2026-12-01)

- `internal/dao/file.go` `ListFolderByParentID` binds `parent_id = ? AND id != ? AND type = ?`, like
  `ListAllFilesByParentID` and `ListNonFolderByParentID`; a tenant root is its own parent, and without the filter the
  uncommitted-changes scan (`collectAllFilesRecursive`) recursed into it without bound. Upstream `753c8f94e` moves the
  file-commit feature (its only caller) to the enterprise edition: when a merge deletes that caller, keep the DAO
  filter if the listing survives, and drop the `file_commit_changes_test.go` pins with the deleted code.
- Pins `TestFileDAO_ListFolderByParentID_ExcludesSelfParentedRoot` (`internal/dao/file_test.go`),
  `TestUncommittedChanges_RootFolderScanTerminates`, `TestUncommittedChanges_OrdinaryFolderScanUnchanged`
  (`internal/service/file/file_commit_changes_test.go`).

## L103 — The evidence-budget render takes the delivery question (register RC-139; P-XLANG U2; 2026-12-01)

- Vendored `api/db/services/dialog_service.py` (lab change at its commit `317a1ee02`, register RC-139): the budget
  render of `VISION_GROUNDED_ANSWER_PROMPT` passes `question=pre_translation_question or question_text`, as the
  delivery render `_render_grounded` does. Under `cross_languages` (served on fork chats since P-XLANG U1) the logged
  `evidence_token_budget` measures the question as asked, not the translation; packing is unchanged. A re-vendor of
  `dialog_service.py` keeps the line until the fork carries it (then retire the record).
- The pin lives in the vendored `test_dialog_service_final_answer.py` (lab change at `c6a22f151`):
  `test_rc139_budget_render_takes_the_delivery_question_under_cross_languages`. These are the first lab changes on
  files ahead of the base; `test_vendor.py` takes a lab change's commit from `PER_FILE_COMMITS`. Record
  `audits/p_xlang_20261201/ENUMERATION.md` (Unit U2).

## L104 — Existence probes fail closed; one storage probe (register RC-507 Go half, RC-510; 2026-12-06)

- `storage.Storage` has one existence probe, `ObjectExists(ctx, bucket, key) (bool, error)`: a missing object or
  bucket is `(false, nil)`, any other stat failure is an error. `ObjExist` (which read any error as "absent") is
  deleted from the interface and every backend. A probe error never reads as "absent": the upload placement loops
  (`document_upload.go`: `UploadLocalDocuments`, `copyDocumentToDataset`, `UploadWebDocument`), `storeChunkImage`
  (`chunk.go`) and `GetDocumentArtifact` (`document_artifact.go`) return it:
  - before any storage write (`Put`/`Copy`) or object read (`Get`);
  - work done before the probe is not undone: the upload's `ensureKBFolder` folder row and the input read (design D4).
- The metadata existence lookup is the same rule (RC-510). `documentMetadataExists` (`metadata_lock.go`) returns
  `(bool, error)`, so a lookup error cannot skip the replacement lease check.
  - Each lookup in `SetDocumentMetadata` (`document_metadata.go:69`), `replaceDocumentMetadata` (`:691`) and
    `patchDocumentMetadata` (`:741`) returns its error before the first record write it guards.
  - Since v1.1.0 (WP17 U3; the tag's `writeDocumentMetadataSnapshot`) replace and patch write through `writeDocumentMetadataStore` (`:635`) and never
    call `SetDocumentMetadata`, so each takes one lookup and no lookup follows a delete. A replacement clears the
    record and then writes the new one (`writeDocumentMetadataSnapshot`, `:655-678`): a failed write after the
    clear leaves the record deleted until the request is retried.
- A `Remove` of a possibly-absent object is unconditional, with no probe before it (every backend's `Remove` is nil on
  a missing object or bucket): `restoreChunkImage`, `removeChunkImage` (`chunk.go`), `deleteDocumentChunkImages`
  (`document_parse.go`), and since v1.1.0 user delete's document objects (`deleteExternalData`,
  `internal/service/user_delete.go:485-486`). That removal runs after the row commit (DX-u, L24), so on a `Remove`
  error the user stays deleted and the object stays: `CleanupUserExternal` logs the error and returns it as a
  warning (`:267-272`).
- An upstream merge that reintroduces `ObjExist`, calls `ObjectExists` (or `documentMetadataExists`) while ignoring
  its error, or puts a probe back in front of one of these `Remove` calls is held. Enterprise `*_ee.go` cannot be
  checked from here; a call of `ObjExist` there stops compiling under the `ee` tag, which is intended.
- Record `audits/rc507_go_fix_20261206/design.md` (r3). Pins: `existence_probe_test.go` (P-U1e/U1x
  `TestUploadLocalDocumentsRefusesAFileWhoseProbeFails`, `TestUploadLocalDocumentsPlacesPastAnOccupiedKey`; P-U2e
  `TestCopyDocumentToDatasetFailsWhenTheProbeFails`; P-U3e/U3x `TestUploadWebDocumentFailsWhenTheProbeFails`,
  `TestUploadWebDocumentPlacesPastAnOccupiedKey`; P-P1 `TestDeleteDocumentChunkImagesRemovesWithoutProbing`;
  P-A1e/A1x `TestGetDocumentArtifactReturnsTheProbeError`, `TestGetDocumentArtifactMissingIsNotFound`; P-M1e/M2e
  `TestSetDocumentMetadataFailsWhenTheLookupFails`, `TestReplaceDocumentMetadataFailsWhenTheLookupFails`);
  `chunk_image_restore_test.go` (P-C1e
  `TestStoreChunkImageFailsWhenTheProbeFails`, P-C2 `TestAddChunkRestoreRemovesWithoutProbing`); `chunk_test.go`
  (P-C3 `TestRemoveChunkImageRemovesWithoutProbing`); storage: P-S3 bodyless 404/403 cells of
  `TestS3StorageExistenceChecksDistinguishMissingFromFailure`, P-GCS
  `TestGCSStorageObjectExistsDistinguishesMissingFromFailure`, P-MEM `TestMemoryStorage_ObjectExists`, P-MINIO
  (integration) `TestMinioStorage_ObjectExistsOnANeverCreatedBucket`.

## L105 — Sidecar R1 re-vendor at fork de13f98db: parsers, RC-410, RC-417 (2026-12-06)

Record: `audits/r1_revendor_20261206/README.md`; plan `audits/revendor_enum_20261205/ENUMERATION.md` §3 R1.

- Plain entries at `de13f98db` (`R1_COMMIT` in `test_vendor.py`): the parser component (`figure_parser.py`,
  `mineru_parser.py`, `layout_recognizer.py`, `book/manual/paper.py`, `rag/nlp/__init__.py`), `chunk_service.py`,
  `sections.py`, `page_orientation.py` (RC-417, invariant 316), `landscape.py`, and their fork pins. A rebase moves
  them as fork blobs.
- Lab changes over the `de13f98db` blob:
  - `pdf_parser.py`: RC-128 `_chars_text` and RC-329. The helper definitions are the fork's. The fork's
    `_insert_word_spaces` path is not taken.
  - `naive.py`: RC-49.
  - `test_pdf_garbled_detection.py`: RC-128.
  - Three pins pointed at the lab: `test_rc344_geometric_word_space.py` and `test_text_layer_space_rc129c1.py` on
    `_chars_text`, and `test_rc410_chunk_order.py`, whose resync case patches `get_by_id` until P-RC267.
  - A rebase re-ports these. It never takes the fork blob over them.
- `task_executor.py` and `vision_rag.py` stay lab changes on the base bytes, with `5166002f3`'s RC-410 hunks only. R2
  takes the rest of their fork history.
- The fork pin `test_sideways_detector_inv316.py` is vendored unchanged. Its P1 cell reads a PDF fixture that the
  allowlist does not take, so it fails in `forktest.sh` by design. P1 and the RC-478 216/648 dpi parity run in
  `test_rc417_sideways_detector.py` against `testdata/rc417/rc408_wraps.pdf`.
- `scripts/backfill_vision_frames.py` (RC-417's refusal, `cbc680fa2`) and its pin wait for R2. The script carries
  RC-267 step 4.
- Resolved by R2 (P-RC267 U0, deployed with U12 on 2026-12-07; L107):
  - `vision_rag.py` is the `de13f98db` blob.
  - `task_executor.py` is at `de13f98db` with its recorded lab change (manifest `lab_change`).
  - `scripts/backfill_vision_frames.py` is vendored at `de13f98db`.
  - `test_rc410_chunk_order.py`'s resync case now patches `KnowledgebaseService.get_vision_generation` (`:472`).

## L106 — The think parser treats every chunk as a delta (register RC-369, fork invariant 294; U0-G; 2026-12-06)

- `think_tag.go` `NextThinkDelta` appends every non-empty chunk to `fullText` and parses it whole, as the fork's
  `_think_delta_events` does since RC-369 D-A (vendored `dialog_service.py:5024-5030`). There is no cumulative-prefix
  check and no `lastModelFull` state; `EnterReasoning`/`ExitReasoning` write the tags into `fullText` only.
- Why it is safe: no Go producer reaching the parser yields cumulative text or an error tail that repeats sent text
  (`audits/u0_revendor_20261206/u0g_producers.md` r2). A rebase must not bring the prefix check back; a new producer
  that yields cumulative text is diffed at the producer, not in the parser.
- Pins: C1 `The`,`There` → `TheThere` and C2 `1`,`1` → `11` in `think_tag_test.go`
  (`TestNextThinkDeltaEveryChunkIsADelta`), `rc352_think_routing_test.go` (`TestPlainStreamThinkSequence`, both plain
  paths) and `fork_visible_answer_test.go` (Ask, AsyncChat and AsyncChatSolo finals). Record
  `audits/u0_revendor_20261206/u0g_design.md` (sol r1 `review_sol_u0g_design_r1.md`).

## L107 — The vision collection generation (register RC-267 lab half, RC-332, RC-333, RC-357, RC-376, RC-377, RC-479 delete half, RC-544, RC-554; fork invariant 291; P-RC267 U0-U10; deployed 2026-12-07)

Plan and records: `audits/prc267_go_plan_20261205/PLAN.md` (its §7 has the per-unit amendments) and the `u*_design.md`
and `u*_implementation.md` files beside it. R2 (U0): `audits/u0_revendor_20261206/`, at prod `de13f98db`. Deployed
in U12 (`dc7968e27`, binary `52c0f452…`).

- **Names.** One codec, `internal/engine/qdrant/vision_name.go`: `VisionName(tenant, kb, gen)`, `ParseVisionName`,
  `OwnsVisionCollection`; g0 is `ragflow_<tenant>_<kb>_vision`, gN is `…_g<N>_vision`. It is bound to prod's
  name golden v2, vendored byte-equal (`vision_name_test.go`, `rc267_vision_collection_name_golden.json`). A rebase
  never adds a second name builder. A new site calls the codec with an explicit generation, never a gen-0 literal.
- **Schema.** `knowledgebase.vision_generation` and `task.vision_generation` are `int NOT NULL DEFAULT 0`. They are
  added by `--migrate`, and a server start refuses an unmigrated database (`requireVisionGeneration`).
- **The run stamp.** The run reads `vision_generation` in the same statement as the settings generation (U3). It
  stamps the ledger and enrichment rows and carries the stamp across the sidecar boundary in the task dict and the
  frames (U4, cross-boundary goldens on both sides). Query admission and the chat frames read it from one row read
  (U5). At the sidecar boundary slots, a missing key is refused by name on both sides, with no default. The
  exception is a stored enrichment verdict without the key: it decodes to g0 (U3 C3, `DecodeEnrichmentVerdict`),
  which holds only while no `task` row with a verdict is imported.
- **The settings route bumps; no store write before the commit** (U7, invariant 291 as ported, L31). The decision
  is `forksettings.VisionChangeDecision`:
  - no V7 change, or an inert one: nothing happens;
  - a model change while the current generation and the dataset's legacy points hold any point: refused (full id,
    RC-332);
  - a sparse change from a mode other than off, on the same count: refused;
  - an empty current generation (legacy points do not count here): a bump. It is a compare-and-set
    `vision_generation + 1` in the save transaction, together with `settings_generation + 1`. Past
    `qdrant.MaxVisionGeneration` it is refused;
  - a stage raise to 3 while the current generation holds points: refused whatever the schema (lab rule RC-333,
    stricter than prod);
  - otherwise in place.

  The empty-collection drop, the stage drop and the sparse wipe are gone, and a rebase must not bring them back.
- **The quantization converge** (U8, RC-357): a strict reader, then a detached worker after the commit
  (`fork_vision_converge.go`, rule `forksettings.ConvergeVisionQuantization`, four slots). The route waits up to
  `ConvergeDeadline` and answers with D3's texts. It logs `RC-357: …` at ERROR for an end other than CONVERGED, and at
  WARN for a failed write that it then reads again.
  `vision_quantization` is not in the lab's null rule (Binding 5).
- **PageRank** (U8, RC-377): on the fork route only, a strict store write after the save, with a compare-and-set
  write-back on failure. The upstream `UpdateDataset` is unchanged.
- **The DONE gate** (U9): a fork run completes only through `MarkCompletedIfGeneration`
  (`ingestion_task_service.go:763`). It locks the task row first, then `knowledgebase` (L18), and completes only
  when the stamp equals the row's generation. On a mismatch (`failVisionGenerationChanged`), the pending compile
  and enrichment events are dropped and no "completed" event is sent. The task is marked FAILED, which emits the
  "failed" lifecycle event, unless the run lease was lost (then a redelivery owns it). The ingestor makes no purge
  of its own: the purge sweep removes the output at every generation the ledger names (U9 C1).
  `RecordVisionSettingsAt` compares the run's settings generation under the profile row's
  `FOR UPDATE` (RC-544).
- **Lifecycle** (U6, U9 S1): the document purge deletes at the dataset's current generation and at every distinct
  generation of the document's ledger and enrichment rows (`PurgeDocument` → `purgeDocumentAt`). Dataset and user delete list and drop every owned generation after the row transaction
  (`forkrun.DropDatasetVisionCollections`, L27).
- **Lab data** (U10, RC-554): the export names collections from the row's generation. The import requires and maps
  the column, and checks the manifest before any write.
- Not in the lab (PLAN §5): a Go sweep of stale generations, chunk-edit sync of vision points, and storage GC.
  Residuals are RC-536, RC-557, RC-493, and the A-B-A and two-failure cases under RC-545.
- Pins: each unit's record lists its cells and killed mutants. The live checks are `u11b/README.md` (the gN path)
  and `u11/README.md` (the converge with points).

## L108 — Upstream v1.1.0 merge decisions (WP17 U3, 2026-12-09)

Merge of upstream `v1.1.0` (`43ee1ef65`) into the lab. Plan `audits/wp17_merge_plan_v110_20261207/PLAN.md` (§1
decisions, §8 U3 lead rulings); per-unit records under `inputs/u3/`. Lines below are those of the merge tree.

Decisions (PLAN §1), one rule each:
- D1 file commits: lab code in untagged lab files, served in every build: service `internal/service/file/
  file_commit.go`, DAO `internal/dao/file_commit.go`, routes `internal/router/router.go:494-532`, models registered
  in the baseline list (`internal/dao/database.go:635`). The compile writer keeps its own `recordWikiPageCommits`
  (`internal/ingestion/knowledge_compile/writer.go:514,614`). User delete keeps the lab's commit order (L51).
- D2 model-type bits: `ModelTypeScoring = 1<<10`; vision 128/256 and decision 512 unchanged (L38).
- D3 WPS formats: upstream's removal taken; no WPS format is listed in Go or web.
- D3b `html4excel`/`task_page_size`, as ruled in U3 (Q-D3b, Q-D3b-2): the spreadsheet parsers warn on an enabled
  `html4excel` (`deprecatedHTML4Excel`, `internal/parser/parser/office_table_render.go:512-521`, called from
  `csv_parser.go:78`, `xls_parser.go:61`, `xlsx_parser.go:55`); the parser-config migration deletes both keys from
  the upstream columns (`ingestionRetiredFlatKeys`, `internal/dao/ingestion_parser_config_migration.go:211-223`,
  deleted at `:383-393`), except on a row with a custom pipeline or a parser id without a Go template, which it leaves
  unchanged (`:348-356`);
  the fork defaults keep `html4excel: false` (`internal/forksettings/parser_config.go:69`); the web keeps
  `excel-to-html-form-field.tsx` (fork-profile chunk-method dialog) and the locale keys. The upstream-column
  defaults (`internal/common/parser_config.go`, `internal/ingestion/component/parser.go`) carry no `html4excel`, as
  the tag's.
- D4 permission row locks: the tag's `permission.NewDatabaseChecker`, without permission-row locks; the dataset row
  lock stays at both `lockAccessibleDatasetForUpdate` sites (L29).
- D5 document-graph delete CE gap: owner the operator (outward report); not part of this merge.
- D6 error-text redaction: the `085dc5e88` body sinks are adopted. C1 (Qdrant reply text) is closed at source in
  `internal/engine/qdrant`: `send` returns `StatusError` without body or `RequestError` with a fixed class, and the
  payload-batch status (`chunkstore_update.go`) is logged, not returned (L17, U10). C2 (MySQL server text through
  adopted upstream sinks) is an operator item. X1-X4 are registered: RC-611 closes with U10; RC-612 and RC-613
  stay.
- D7 heartbeat (the other D7 capabilities are U7-U9): the lab starter `bootstrap.StartAdminHeartbeat`
  (`internal/server/bootstrap/admin_heartbeat.go:41`) runs in api (`internal/server/api/server.go:381`), ingestor
  (`internal/ingestion/ingestor/server.go:209`), syncer (`internal/syncer/server.go:133`) and chatter
  (`internal/server/chatter/server.go:54`), in untagged files, so the standalone process runs all four
  (`cmd/ragflow_server.go:748-759`). A failed local-address lookup logs a warning and starts no reporter (`admin_heartbeat.go:49-52`).
  No production call site calls upstream's `bootstrap.StartHeartbeat` (`!ee` stub, `internal/server/bootstrap/stub.go:29`) in
  any build; an `ee` build reports through the lab starter too (check the enterprise files on the next merge). The
  lab conf template sets no `heartbeat_interval`, so the 3 s default applies
  (`internal/server/config/general_config.go:41`).
- D7 DingTalk AI Table (U7, 2026-12-10; record `audits/wp17_merge_plan_v110_20261207/inputs/u7/design_u7.md`):
  upstream `8d301ed26` removed the connector from the community tree (it registers enterprise sources through the
  `!ee` seam below); the lab keeps it as production has it. The
  lab file `internal/syncer/connector/dingtalk_ai_table.go` is the `8d301ed26^` file (byte-identical to
  production's) minus its `truncateRunes`, which the package now has in `models.go`. It is registered by one lab
  line, `builtin.go:53`, above the `!ee` seam `registerEnterpriseBuiltIns(registry)` (`builtin.go:73`; stub
  `connector/stub.go`, registers none, byte-identical). Registration replaces by key, so an `ee` build that also
  registers the source keeps the enterprise factory; if the enterprise web overlay also lists the key in
  `eeDataSourceKeys`, an `ee` build duplicates it in the flat available-key list (`backend-adapter.ts:8-9`, which
  feeds the role-integration items), not in the category cards, whose groups filter through a set (check the
  enterprise files on the next merge). Web: the
  `DataSourceKey.DINGTALK_AI_TABLE` entries in `web/src/pages/user-setting/data-source/constant/index.tsx` (enum
  `:68`, category Business applications `:174` (a lab choice; the category groups came after the deletion),
  deleted-file sync `:256`, card `:449`, form fields `:1419`, default values `:2774`) and
  `setting.dingtalkAITableDescription` in 17 locales; `web/src/ee-stub/.../ee-extensions.tsx` stays
  byte-identical. Pins: `internal/syncer/connector/dingtalk_ai_table_registry_test.go` (registry open, base-URL
  host, request-config validation) and the six restored `dingtalk_ai_table_test.go` tests;
  `web/src/pages/user-setting/data-source/dingtalk-ai-table.test.ts`. Each pin file has a mutant that fails it
  (`inputs/u7/res/summary.txt`; no mutant targets the restored `…ValidateConnectorSetting` and
  `…RejectsUnapprovedAPIBaseURL` tests). The lab runs no
  syncer process, so a DingTalk sync is not observed at runtime; the api's test-connection route reaches the
  connector.
- D7 Timeline compile kind (U8, 2026-12-10; record `audits/wp17_merge_plan_v110_20261207/inputs/u8/design_u8.md`):
  upstream `18a0b0b4f` (Go) and `998096ce38` (web) removed the timeline compile kind from the community tree; the
  lab keeps it as production has it, restored from the two commits' parents.
  - Go lab files (untagged): `knowledge_compiler/common/kinds_lab.go` (`TaskTypeTimeline`, `labKindTaskTypes`),
    `knowledge_compiler/structure/timeline_lab.go` (`labIsChainKind` = list and timeline, `labPostprocessKind`,
    `dropIsolatedTimelineEntities` as at `18a0b0b4f^`), `ingestion/knowledge_compile/dataset_log_lab.go`
    (`labStructureTaskTypes`), `service/dataset/compilation_kinds_lab.go` (`labStructureCompilationKinds`),
    `service/datasetartifact/structure_kinds_lab.go` (`labDatasetStructureKinds`). Eleven call sites read them in
    place of the `!ee` seam vars (Seams below); the stubs stay byte-identical. One seam call is kept:
    `compilation_template_service.go:306` still calls `additionalBuiltinTemplates()` (none), because
    `ingestion/knowledge_compile/templates/timeline.yaml` is in the shared directory and the palette
    (`loadBuiltinTemplates`) lists it once `KindToVariant` accepts `timeline`.
  - Legacy structure queue entries count under Timeline too, as at `18a0b0b4f^`. An entry with no task types and
    `Variants: ["structure"]` matches Timeline in `compilationStatusEntryMatches`
    (`service/dataset/compilation_status.go:117-139`, through `labStructureCompilationKinds`). An entry with neither
    field matches every kind. `taskTypesForVariants` (`knowledge_compile/dataset_log.go:68-90`) expands `structure`
    to Graph, Timeline and PageIndex, and the `allDatasetTaskTypes` fallback includes Timeline. Pinned by
    `service/dataset/compilation_kinds_lab_test.go` (Timeline count 3).
  - Engine gate (RC-644, pre-existing): on the lab engine (qdrant) a non-empty structure compile, timeline
    included, fails at `WriteMergedStructure`'s engine gate, and `artifacts/structure` answers 500 for every
    structure kind; timeline is selectable under the same gate as `knowledge_graph` and `mind_map`. A timeline
    compile and the X6 view are not observed in the lab; unit pins only.
  - Tests: `common/kinds_oss_test.go` (absence only) is deleted; `structure/kinds_oss_test.go` keeps `unknown` and
    drops `timeline`; `service/compilation_templates_stub_test.go` drops the timeline `Fatal`;
    `knowledge_compile/dataset_log_test.go:96` reads `labStructureTaskTypes`. The tag's other timeline → other-kind
    fixture edits stay.
  - Web: `CompilationTemplateKind.Timeline`; `timeline`/`Timeline` in `BaseProcessingType`, `ProcessingTypeMap`,
    `BaseGenerateType`, `BaseTraceType`, `GenerateTypeMap` (`constants/knowledge.ts`), `TraceTypeMap`
    (`hooks/use-dataset-generate.ts`), `BaseViewMode`, `StructureKinds`, the label, icon, processing-type and
    generate-type maps (`pages/dataset/compilation/constants.ts`) and the empty-state title
    (`empty-state.tsx`, beside its `...EmptyStateTitleKeyMap` spread). Where a map carries a `...Private*` spread,
    the entry sits beside it and the spread stays; `CompilationTemplateKind` is a plain enum. Also
    `components/structure-graph/timeline-x6-graph/` (from `998096ce38^`), `adaptTimelineToX6Data` and its types in `adapters.tsx`, and the
    renderer's `CompilationTemplateKind.Timeline` case; the `timeline`, `structureTimeline` and
    `noStructureTimeline` keys in az, en, ja (kind label only), tr, uz and zh. The `web/src/ee-stub/` files stay
    byte-identical.
  - Pins: `common/kinds_lab_test.go`, `structure/timeline_lab_test.go` (with the restored
    `TestDropIsolatedTimelineEntities` and `TestStructureRunTimelineKind`), `knowledge_compile/
    dataset_log_lab_test.go`, `service/dataset/compilation_kinds_lab_test.go`, `service/datasetartifact/
    structure_kinds_lab_test.go`, `service/compilation_templates_lab_test.go`, `knowledge_compiler/
    storage_lab_test.go`; web `components/structure-graph/__tests__/timeline-kind.test.tsx` and the timeline case
    in `hooks/__tests__/use-dataset-generate-status.test.tsx`. Each call-site swap has a mutant that fails a pin
    (`inputs/u8/res/`).
  - `ee` build: the enterprise files define the same capability; `TaskTypeTimeline` may collide with an
    enterprise constant of the same name, and the lab maps are read instead of the enterprise vars, so an `ee`
    build uses the lab's timeline entries (check the enterprise files on the next merge).
- D7 Pipeline preview (U9, 2026-12-11; record `audits/wp17_merge_plan_v110_20261207/inputs/u9/design_u9.md` r2):
  upstream `fc356f03d` removed the standalone pipeline preview (a synchronous, side-effect-free run of a dataflow
  canvas over one uploaded file, answered inline on `POST /agents/chat/completions`). The lab keeps it as production
  has it, restored from `fc356f03d^` only.
  - Go lab files (untagged): `ingestion/task/preview_lab.go` (G1: `NewDebugTaskContext`, `isPreviewRun` =
    `KB.ID == ""`, `labPipelinePreviewResult`, `labPreviewOutput`, `labPreviewTaskID`, `labPreparePreviewInputs`
    with the 3-chunk and 2-page caps, `labPublishPreviewResult`), `task/preview_log_sink_lab.go` (G2: the preview
    log sink and the `-result` payload; keys and TTL from `runlog.Key`/`runlog.TTL`, R9),
    `task/preview_result_dsl_lab.go` (G3: `ResultSink`, `BuildDebugResultDSL`, composed on `buildPipelineLogDSL`,
    `detectFormat`), `ingestion/pipeline/parser_page_cap_lab.go` (G4), `component/file_preview_lab.go` (G5),
    `component/chunker/preview_lab.go` (G6), `component/globals/debug_chunk_cap_lab.go` (G7),
    `handler/agent_pipeline_preview_lab.go` (G8: the default executor factory over `labPreviewDeps()` with all
    four dependencies, `labRunPipelinePreview`, `extractChatDebugFile`, `runCanvasPipelineDebug`,
    `labRespondWithDebugResult`, `labMergePipelinePreviewResult`) and `service/pipeline_preview_lab.go` (G9:
    `LabPipelinePreviewEnabled`, false for a built-in registry id). Sixteen one-line call-site swaps S1-S16 and the
    `DebugChunkCapKey` entry in `GlobalMetadataKeys` (Seams below); the stubs stay byte-identical.
  - Kept stub calls on purpose: `svc.configurePreview()` (`task/pipeline_executor.go:296`; the handler wires the
    sink), `embeddingEnabledForRun` (`component/tokenizer.go:1096`) and `versionedMapEnabledForRun`
    (`knowledge_compiler/wiki/wiki.go:653`), each equal to the `fc356f03d^` condition (R6), the built-in branch
    `handler/agent.go:1166-1167` (R4) and `filterLicensedPipelines` (`handler/pipeline.go:77`).
  - Rulings: R2 `RunAgent` keeps both upstream refusals (`service/agent.go:1801`, `:2067`); R3 the preview runs only
    on a `dataflow_canvas` row, an agent canvas holding an ingestion component answers HTTP 403 (a wrapped
    `license.ErrFeatureDisabled` with its own message), and the logs, component-debug and agentbot-logs gates open
    for every canvas row; R4 a built-in pipeline id stays refused; R5 a failed run answers `CodeServerError` with
    `data.message_id` (as production; `fc356f03d^` omitted `data`); R7 no cancel (the run is synchronous; the log
    sheet has no cancel button, a divergence from production's file); R8 the dead `dataflow-service.ts` and
    `/v1/dataflow/*` URLs are not restored; R9 `runlog` keys.
  - Which DSL a preview runs (F4, all as at `fc356f03d^`): the Run button saves the graph first (`saveGraph()`
    without `autosave`), which mints a version row; the preview runs whichever version is newest when it executes,
    so a concurrent save can intervene. Each Run takes one `MaxCanvasVersions` slot; at the cap the save fails with
    `ErrCanvasVersionLimitExceeded` and the run does not start. The save carries no `release`, so it writes
    `release=false` and unpublishes a published pipeline canvas.
  - Run button (R1, F8): the lab shows the pipeline Run button, as production does. This diverges from
    `fc356f03d^`, where the community edition hid it (`showPipelineRunButton = false`).
  - Tests: lab test files beside G1-G9 (upstream test files unchanged): the `fc356f03d^` debug tests restored and
    renamed (`task/preview_*_lab_test.go`, `handler/agent_pipeline_preview_lab_test.go`,
    `handler/agent_pipeline_preview_chat_lab_test.go`, the component and chunker lab tests), the integration
    page-cap test `task/preview_pages_integration_lab_test.go` (tag `integration`; it reads the tracked
    `ingestion/forkrun/testdata/thirty-pages.pdf` and fails, not skips, when it cannot), and the pins P-H1..P-H6,
    P-S1, P-S2, P-T1..P-T6, P-C1..P-C3 (`handler/agent_pipeline_preview_pins_lab_test.go`,
    `service/pipeline_preview_lab_test.go`, `task/preview_executor_lab_test.go`,
    `task/preview_run_inputs_lab_test.go`, `task/preview_detect_format_lab_test.go`). Each behavioural seam swap has
    a killed mutant (`inputs/u9/res/`). S6 (`runPipelineWithDSL`) is pinned at the unit tier by
    `TestRunPipelineWithDSL_PreviewInputsReachTheRun`: the real run with a recording component factory, asserting
    that `binary`, `name`, `file_type`, the chunk cap and the 2-page cap reach the run. P-H1 also asserts that a
    refused mixed canvas downloads nothing (R3 runs before the upload is read). S1 and S11 are type embeds whose
    revert fails the build. P-T6 pins the loader the preview depends on and has no U9 mutant.
  - Web: restored at their old paths from `fc356f03d^`: `pages/agent/hooks/{use-run-dataflow,
    use-fetch-pipeline-log,use-download-output}.ts`, `pages/agent/pipeline-run-sheet/`, `pages/agent/
    pipeline-log-sheet/` (edited: no cancel, "View result" through the lab URL helper), `use-run-dataflow.ts`
    (edited: the upload is stored before the run, so a failed run's "View result" carries its own document; R5
    makes that branch reachable; a run-sequence ref lets only the latest of overlapping runs set the upload and
    the message_id, so they always belong to the same run), `pages/agent/utils/debug-run-limits{,.test}.ts`. Lab files:
    `pages/agent/pipeline-preview-lab.tsx` (the Run button, Tokenizer check and both sheets), `pages/dataflow-result/pipeline-preview-result-lab.tsx` (the agent-run result view),
    `pages/dataflow-result/pipeline-preview-url-lab.ts` (`pipelinePreviewResultUrl` and the param reader, free of the
    view stack, so the agent page's log sheet does not import the result view), `pages/agent/pipeline-preview-locale-lab.ts`
    (`flow.tokenizerRequired`, `exportJson`, `viewResult` in 13 languages, `debugRunLimits` where `fc356f03d`
    removed it). It must stay outside `src/locales/`: vite's `manualChunks` gives each `src/locales/<name>.ts` its
    own chunk, and that chunk imports `LanguageAbbreviation` back from `locale-config`, which imports it, so the
    bundle crashes at page load (`f9fbdd6782`). One-line import
    swaps: `pages/agent/index.tsx:1`, `pages/dataflow-result/index.tsx:1`, `locales/config.ts:1`;
    `builtin-pipeline/index.tsx:1` keeps the ee import (R4). The `web/src/ee-stub/` files stay byte-identical.
    Web pins: `pages/agent/__tests__/pipeline-preview-lab.test.tsx`, `agent-page-preview-slot-lab.test.tsx`,
    `pages/dataflow-result/__tests__/pipeline-preview-result-lab.test.tsx`, `locales/pipeline-preview-lab.test.ts`.
  - `ee` build: an `ee` build defines the same capability in enterprise files, and the lab call sites read the lab
    functions there too. Exported lab names (`NewDebugTaskContext`, `DebugLogSink`, `BuildDebugResultDSL`,
    `BuildParserPageCapOverride`, `DebugChunkCap*`, `LabPipelinePreviewEnabled`) may collide with enterprise names;
    check the enterprise files on the next merge.
- D8 access model: the tag's model, whole; on the upstream-profile routes a file's owner is its creator and
  auto-parse checks `run` per document (L29). M3 and the fork-rule callers (three on the tag's checker, two keep
  `IsJoinedTenant`): U4, L29.
- RV-1..RV-3 (fork `/retrieval` identity and readable set): done in U4 (`a6ad1c9b9`); L29's M3 and Callers
  bullets.
- G1-a: one idempotent lab migrate hook, run by every `--migrate` under the lock after the numbered steps, and its
  readiness checks behind `NeedsMigration` (`internal/migration/README.md`, L18, L58).
- G1-b: one migrate lock in `internal/migration/lock.go` under the tag's name, its context passed to every step; on
  MySQL a blocking 30-minute acquire and the loss watcher, on Postgres a non-waiting advisory lock, on SQLite one
  transaction (L18).
- G1-c: the standalone process is refused under fork mode; chatter is allowed; a channel turn over fork datasets is
  refused before the channel session is written (L37; deferred rows (c), (d) below).
- G1-d (lab divergence; v1.1.0 and upstream main never assign `--port`): `applyServerPort`
  (`cmd/ragflow_server.go:408`, called by `runServer`) passes `--port` to the mode's setter and names api/admin
  `<mode>_server_<port>` from the resolved HTTP port (`--port`, else config) unless `<mode>.name` is configured,
  which wins; pins `cmd/ragflow_server_port_test.go`.
- DX: dataset delete keeps the lab boundary; external removals run before the row transaction and return their
  errors (L24).
- DY: a fork-profile dataset gets no stop phase at dataset delete (L24).
- DX-u: user delete is the tag's `DeleteTx`/`CleanupUserExternal`, with every per-dataset store drop in the
  pre-stage on qdrant (L24).
- DZ: `recoverStoppingTasks` and the purge sweep finalize a fork-profile STOPPING task only under its run lease (L24).
- DL: `leaseForkRun` takes `taskRootCtx`, and all three of its returns derive from it (L24).
- DR: `removeDroppedChunks` deletes nothing in a fork-profile dataset (L23).
- DA: `deleteDocRecordWithCounters` deletes the file mappings first (L18 lock order).
- DK: a folder's owner change runs in its own transaction after the knowledgebase transaction (L48).
- DS: the sync name re-align runs inside `ensureSyncDocumentPostWrite`, under the parse lock it holds (L32).
- DM: the lab's store rule decides `content`; the tag's `content_display` is written only where it differs (L101).
- DC: chunk add and edit refuse fork-profile datasets (R03 below).
- DB title boosts: U12 took the tag's `title_tks^2`, `title_sm_tks^2` (`internal/service/nlp/query_builder.go:79-80,
  113-114`), pinned on the builder retrieval uses (`TestInitQueryBuilderGlobalQueryFields`,
  `query_builder_init_lab_test.go:26`, which checks `InitQueryBuilder`'s global, in a child process because of its
  `sync.Once`) and in `query_builder_test.go:33-34,386-387`. The Qdrant ChunkStore lexical spec follows it at v2
  (`u7-lexical-2-fnv1a32`). The reindex is the U13 runbook step (PLAN U13 row; U12 design §9 F1-F3): list the
  `chunks_*` points off the v2 stamp before the install, re-parse their documents (rows with `doc_id == kb_id`:
  re-run the dataset compile or delete them), done when each is DONE with chunks > 0 and a recount finds 0.
- DV `image2text` → `vlm`: taken; `entity` maps `vlm`, `vision` and `image2text` to the image-to-text bit
  (`internal/entity/types.go:162`).
- L34 (§1) / RV-4: the upstream-profile document PATCH validates `chunk_method` with the tag's registry (L34).

Behaviour changes of the merged tree:
- R01 (DX-u): user delete's external cleanup runs after the row commit; a storage outage leaves the user deleted
  and is reported as a warning (L24, L104).
- R03 (DC): chunk add and edit on a fork-profile dataset are refused by name (`errForkChunkWrite`,
  `internal/service/chunk/chunk.go:2327-2335`) in `PrecheckAddChunk` (`:1952`) and `PrecheckUpdateChunk` (`:2046`),
  before the tag's `200 processing`, and again in `AddChunk` (through `PrecheckAddChunk`, `:2123`) and `UpdateChunk`
  (`:1494`), before the image store and the embedding. A PATCH carrying only `available` is refused too;
  `SwitchChunks` (`:1322`) still toggles availability (deferred-refusal row (b)). Datasets without a fork profile
  delete a replaced or removed image once the index update has landed, only when the replaced id names another
  object than the new id: both ids are compared by `chunkversion.ImageObjectName` (S1-F4, `:1750-1752`), so an
  unprefixed legacy id that names the new key keeps the live object; a removed image (new id `""`) names none.
- R06: `RenameDocumentForRestore` (`internal/service/document/document_dataset_update.go:1066`) can answer
  `errRenameIndexed` or a probe error from `checkRename` (called at `:1100-1102`, the refusal at `:1015`); it has no caller in this tree (the `ee` restore uses it).
- R07: linking a dataset file (`linkDatasetFile`, `internal/service/document/file2document.go:217-219,400-441`)
  records no upload version (finding, not fixed). The tag's `UploadEmptyDocument` sets a state sink it never
  flushes (`document_upload.go:271`); both are no-ops in CE (`internal/service/datasetversion/stub.go`).
- R09: the chunk image locks are keyed differently: `storeChunkImage` locks `bucket/chunkID`
  (`chunk.go:2619`), `removeChunkImage` locks `bucket/objectKey` (`:2721`), and the restore removes through the
  latter (`:2700`). The difference opens no race: an object key is the chunk id plus an image hash
  (`chunkImageObjectKey`, `:2586-2589`), and every `storeChunkImage` and `removeChunkImage` call runs under that
  chunk's edit lock, in `AddChunk` (chunk id from `common.ChunkID(docID, content)`, `:2143`, lock `:2145-2148`) and
  `UpdateChunk` (`:1475-1479`, the replaced-image removal at `:1752`); each restore is a deferred call registered
  after the lock (`:2222-2224`, `:1638-1642`), so it runs before the unlock. Both lock maps are in-process
  (`:2770-2787`): the exclusion holds within one API process. The store comment (`:2604-2605`, "Every mode holds
  the same per-chunk lock") is true of the store's own modes. The remove comment claimed that lock for the removal
  too; U14-C (`b69712df5`, `3bc93af1a`) corrected it (`:2707-2712`: it locks `bucket/objectKey`, and its
  `AddChunk` and `UpdateChunk` callers hold the chunk's edit lock). Removals outside the chunk service (`deleteDocumentChunkImages`,
  `document_parse.go:999`; the fork purge) take neither lock: both locks live only in `chunk.go`.
- R15: the standalone process runs `checkForkMode` (`cmd/fork_mode.go:26-31`, called at `cmd/ragflow_server.go:573`):
  with fork mode off and a fork profile present it refuses to start (`dao.CheckForkProfiles`,
  `internal/dao/fork_profile.go:526-543`).
- R16 (and E-a): the CLI is the tag's kingpin parser (`cmd/ragflow_server.go:73-101`). A single-dash long flag reads
  as short flags (`-fork-abstain=ab` is `-f`, `--config`; pinned in `cmd/fork_abstain_test.go:115-116`). Nine lab
  HEAD options are gone and fail as unknown flags: `--admin-host`, `--name`, `-p`, `--deepdoc` (the deepdoc mode),
  `--deepdoc-inference-concurrency`, `--deepdoc-inference-cpu-cores`, `--ingestor-concurrent-workers`,
  `--ingestor-page-concurrency`, `--init-superuser` (L33). Five of them (`--admin-host`,
  `--ingestor-concurrent-workers`, `--ingestor-page-concurrency`, `--name`, `-p`) were upstream v1.0.0 flags that the
  tag's parser removed (A3 lead overrides, UPSTREAM-SUPERSEDED; no runtime user). Each mode's `--help`, the compose
  command lines and the lab's standalone commands parse on the merged binary
  (`build-wp17/u3-work/end/b5.log`).
- R17: D7 above.
- R21 (tag-file records): `forkmodetest.Off` in the tag files `internal/ingestion/service/doc_state_test.go:93`
  (which also carries lab cells such as `TestRemoveDroppedChunksKeepsForkProfileRows`),
  `internal/agent/tool/retrieval_batch_test.go:103` and `internal/server/bootstrap/retrieval_test.go:85`.
  `internal/handler/dify_retrieval_fork_test.go` (lab file) is split into subtests (`:179,196,206`).
- R26: the lab's `setupServiceTestDB` (`internal/service/document/document_test.go:536-550`) puts a per-call counter
  in the SQLite DSN (`serviceTestDBSeq`) for every test built on it (`setupConcurrentServiceTestDB`, `:552-556`,
  names its shared-cache DSN after the test instead), because a re-migrate of `user` on a shared
  DSN truncated the table (cause inferred in U3 layer 4: the SQLite driver rebuilds the table over a `timezone`
  default holding a tab). The tag's helper has no counter.
- R27/R43: seams below.
- R28: the lab's commit routes are registered in every build (`router.go:494-532`, no build tag); on the next
  enterprise merge, check that the enterprise repository's own commit handler does not register the same paths.
- R34 (web, C46): kept verbatim from the base although they break `web/AGENTS.md`: the raw `<button>` and inline
  `handleClick` in `web/src/pages/dataset/compilation/wiki-history/version-history-item.tsx:16,21`, the hex diff
  colours in `wiki-version-diff-panel.tsx:20-21`, the inline `onOk` in `wiki-commit-modal.tsx:31`.
- R35 (web, C46): `web/src/pages/dataset/compilation/llm-wiki-view.tsx:23` imports the lab component
  `./wiki-history/wiki-history-detail-content` directly instead of `@/ee/pages/dataset/compilation/
  wiki-detail-content` (stub `web/src/ee-stub/pages/dataset/compilation/wiki-detail-content.tsx`): a one-line
  divergence against `web/AGENTS.md` "Enterprise Overlays".
- R36 (web, C46): wiki edit numbering (`b305b6561`, `ee` at the tag) and the source-read hook (`0976cf30e`) are not
  carried; `wikiPageSourceReadable` stays the tag's stub, unreferenced
  (`internal/handler/dataset_artifact_permission_stub.go:21`). A6's residual: the non-carry sweep is path-selected,
  not exhaustive.
- RC-619 (U14-F, 2026-12-10): the bounded qdrant `Search` serves `{doc_id}` plus a `kb_id` that repeats the request's
  one dataset (a string or a one-element list). It drops that `kb_id` and sends the plain `{doc_id}` scroll
  (`searchFilter`, `internal/engine/qdrant/docengine.go`).
  - Why: the tag's `engine.VisitChunkGroups` (`internal/engine/group.go:44`) adds that key. Without the accept,
    `documentKnowledgeCompileTypes` failed for every fork-profile document. Delete and keep-file removal failed; the
    re-parse clear failed whenever the collection exists (`document_parse.go:502-512`); and the status toggle skipped
    its compile publish with a warning (`knowledge_compile_status.go:38-42`). The oracle merges the same key
    (`qdrant_conn.py:1760, 1777`).
  - Accepted gap (diff review sol r1 finding 1): `{doc_id: <non-string>, kb_id}` is refused by
    `parseChunkCondition` without the fork-route hint, as a plain `{doc_id: <non-string>}` already was. No caller
    sends one.
  - Every other `kb_id` (another dataset, two or more values, an empty list, a blank or non-string value, a third
    key) is refused before HTTP with the fork-route hint.
  - Enumeration and flip set: `audits/wp17_merge_plan_v110_20261207/inputs/u14/u14f_enumeration.md`.
  - Pins:
    - `TestSearchAcceptsTheScopeKbID` and `TestSearchRefusesOtherKbIDsNamingTheForkRoute` (`qdrant`);
    - `TestRouterForkDatasetServesChunkGroupFallback` (`engine`);
    - `TestDeleteDocumentFullOnTheBoundedEngine`, `TestRemoveDocumentKeepFileOnTheBoundedEngine` and
      `TestClearParseResultsOnTheBoundedEngine` (`service/document`).
  - Mutation-checked:
    - the old `{doc_id}`-only gate, and passing `kb_id` on to the parser: both fail the router, accept, delete,
      keep-file and re-parse pins;
    - dropping the equality check, the one-element bound or the key-count check: each fails the refusal pin;
    - an extra `kb_id` condition: fails the accept pin's body comparison.

Deferred refusals (refused in this merge, recorded for a later unit):
- (a) G1-c: chat channels do not start without a chatter process, and no compose file runs `--chatter`; existing
  channel rows are untouched.
- (b) R03: a chunk PATCH carrying only `available` on a fork-profile dataset is refused.
- (c) C23: a channel turn over fork-profile datasets is refused by name before the channel session is written (L37).
- (d) the standalone process is refused under fork mode (`cmd/ragflow_server.go:544-546`;
  `TestRunServerRefusesStandaloneUnderForkMode`, `cmd/fork_mode_wiring_test.go:412`).
- (e) built-in pipeline preview (U9 R4): `POST /agents/chat/completions` on a built-in registry id answers the stub's
  HTTP 403 (`handler/agent.go:1166-1167`), `GetAgentLogs` refuses built-in ids (`LabPipelinePreviewEnabled`), and
  `web/src/pages/builtin-pipeline/index.tsx:1` keeps the ee import. The community edition never had it.
- (f) preview and orchestrator runs of a mixed canvas (U9 R2, R3): an `agent_canvas` holding an ingestion component
  is refused by the preview (HTTP 403, `labRunPipelinePreview`) and by `RunAgent` (`service/agent.go:2067`); a
  `dataflow_canvas` is refused by `RunAgent` (`:1801`). No client used the orchestrator path.

Seams (PLAN §1 "How kept capabilities are carried"; one line per call site). Upstream's `!ee` stubs stay
byte-identical and are no-ops; the lab's code runs beside them in every build:
- `internal/router/router.go:537` `registerWikiPageVersionRoutesEE(v1)` (stub `router/stub.go:60`, registers
  nothing): the lab's commit routes are registered above it (`router.go:494-532`); the comment `router.go:534-536` says so ("The lab serves the file commit routes above itself (D1). Only the wiki
  page version routes are enterprise-only"); the tag's comment at the same call
  (`43ee1ef65:internal/router/router.go:438`, "Wiki page history and workspace commit routes are enterprise-only.")
  is replaced, because the lab serves the commit routes (U3 C46; recorded in U14).
- `internal/handler/dataset_artifact.go:313` `recordWikiPageEditVersionEE` (stub `handler/stub.go:146`, no-op): a
  wiki page Save (`UpdateArtifact`, `dataset_artifact.go:243`) that changes a non-empty body (`:292`) first records
  the lab's page-edit commit (`fileCommitSvc.RecordPageEdit`, `dataset_artifact.go:299-311`; a failure is logged).
- `internal/ingestion/knowledge_compile/wiki_page_version.go:49` `newWikiPageVersionRecorder` (stub `stub.go:29`,
  no recorder): a compile records the lab's page commits through `recordWikiPageCommits` (`writer.go:514`, `:614`,
  `RecordPageEdit` `:629`), at most one per distinct page target (`wikiPageCommitTargetForProduct`, `:620`; targets
  are deduplicated, sections and other products are skipped, and an unchanged page records none,
  `internal/service/file/file_commit.go:873-875`).
- `internal/dao/stub.go:107-109` `fileCommitDataModelsEE` (returns none, no caller): the commit models are in the
  baseline list (`database.go:635`). The stub's comment reads as if the commit tables were absent; the stub file
  stays byte-identical.
- `internal/service/stub.go:463` `deleteFileCommitsEE` (no caller): user delete deletes the commit rows itself (L51).
- `internal/server/bootstrap/stub.go:29` `StartHeartbeat` (no production caller; `bootstrap/runtime_test.go:69` calls it): D7 above.
- `internal/syncer/connector/builtin.go:73` `registerEnterpriseBuiltIns` (stub `connector/stub.go:23`, registers
  none): the lab line `builtin.go:53` registers `dingtalk_ai_table` above it (D7 DingTalk above).
- Timeline (D7 Timeline above; `KC` = `internal/ingestion/component/knowledge_compiler`). Six of the seven stubs
  are now unread; each stays byte-identical:
  - `KC/common/stub.go:5` `additionalKindTaskTypes` (unread): `KC/common/types.go:331` (`KindToVariant`) and `:355`
    (`KindToTaskType`) read `labKindTaskTypes`.
  - `KC/structure/stub.go:7` `isChainKind` (unread): `KC/structure/chain.go:309` (`validateAndCorrectChain`) and
    `KC/structure/structure.go:281` (`Run`) call `labIsChainKind`.
  - `KC/structure/stub.go:11` `postprocessAdditionalKind` (unread): `KC/structure/structure.go:290` calls
    `labPostprocessKind`.
  - `internal/ingestion/knowledge_compile/dataset_log_kinds_stub.go:5` `additionalStructureTaskTypes` (unread):
    `dataset_log.go:41` (`allDatasetTaskTypes`), `:45` (`structureTaskTypes`) and `:130` (`normalizeTaskType`)
    read `labStructureTaskTypes`.
  - `internal/service/dataset/compilation_kinds_stub.go:5` `additionalStructureCompilationKinds` (unread):
    `compilation_status.go:136` (`compilationStatusEntryMatches`) and `:156` (`normalizeCompilationKind`) read
    `labStructureCompilationKinds`.
  - `internal/service/datasetartifact/stub.go:20` `additionalDatasetStructureKinds` (unread):
    `structure_graph.go:717` (`resolveDatasetStructureKind`) reads `labDatasetStructureKinds`.
  - `internal/service/stub.go:448` `additionalBuiltinTemplates` (still called, returns none):
    `compilation_template_service.go:306` (`loadBuiltinTemplates`); `timeline.yaml` is in the shared template
    directory.
- Pipeline preview (D7 Pipeline preview above; `T` = `internal/ingestion/task`, `C` = `internal/ingestion/component`).
  Each stub stays byte-identical; after U9 all but the kept calls are unread:
  - S1 `T/pipeline_executor.go:68`: `PipelineResult` embeds `labPipelinePreviewResult` (stub type
    `pipelinePreviewResult`, `T/stub.go:29`, unread).
  - S2 `T/pipeline_executor.go:129` (`validateTaskContext`) and S3 `:365` (`Execute`, skips
    `persistResolvedPipeline` and `PrepareDocumentPreview` for a preview): `isPreviewRun` (stub `IsDebug`,
    `T/stub.go:31`, unread).
  - S4 `T/pipeline_executor.go:375`: `labPreviewOutput` (stub `previewOutput`, `T/stub.go:32`).
  - S5 `:588` (`purgeRunState`): `labPreviewTaskID` (stub `previewTaskID`, `T/stub.go:35`).
  - S6 `:1591` (`runPipelineWithDSL`): `labPreparePreviewInputs` (stub `preparePreviewInputs`, `T/stub.go:36`).
  - S7 `:1629` (`buildLogDSL`): `labPublishPreviewResult` (stub `publishPreviewResult`, `T/stub.go:39`).
  - Kept stub call: `T/pipeline_executor.go:296` `svc.configurePreview()` (`T/stub.go:41`, configures nothing).
  - S8 `C/file.go:160` `labPublishPreviewFile` and `:191` `labPreviewFileInputs` (stubs `publishPreviewFile`,
    `previewFileInputs`, `C/stub.go:41-42`).
  - S9 `C/chunker/register.go:107` `labPreviewChunks` and `:141` `labSkipPreviewMedia` (stubs `previewChunks`,
    `skipPreviewMedia`, `C/chunker/stub.go:25-26`).
  - S10 `C/globals/globals.go:70`: `DebugChunkCapKey` in `GlobalMetadataKeys` (lab entry; no stub).
  - Kept stub calls (R6): `C/tokenizer.go:1096` `embeddingEnabledForRun` (`C/stub.go:44`) and
    `C/knowledge_compiler/wiki/wiki.go:653` `versionedMapEnabledForRun` (`wiki/stub.go:23`).
  - S11 `internal/handler/agent.go:79` embeds `labPipelinePreview` and `:108` calls `labInitPipelinePreview` (stub
    type `pipelinePreviewHandler` and `initPipelinePreview`, `handler/stub.go:122-124`, unread).
  - S12 `handler/agent.go:1172`: `labRunPipelinePreview(c, user, &req, cv)` (stub `runPipelinePreview`,
    `handler/stub.go:126`). Kept stub call: `:1167`, the built-in branch (R4).
  - S13 `handler/agent.go:1548` (`GetAgentLogs`), S15 `handler/agent_component.go:166` (`DebugComponent`) and S16
    `internal/service/bot.go:197` (`AgentbotLogs`): `LabPipelinePreviewEnabled(id)` (stub
    `IngestionPipelinePreviewEnabled`, `service/stub.go:450`, unread).
  - S14 `handler/agent.go:1566`: `labMergePipelinePreviewResult` (stub `mergePipelinePreviewResult`,
    `handler/stub.go:130`).
  - Kept stub call: `handler/pipeline.go:77` `filterLicensedPipelines` (`handler/stub.go:132`).
  - Web: `pages/agent/index.tsx:1`, `pages/dataflow-result/index.tsx:1` and `locales/config.ts:1` import the lab
    files in place of `@/ee/pages/agent/pipeline-preview`, `@/ee/pages/dataflow-result/pipeline-preview-result` and
    `@/ee/locales/pipeline-preview`.
- Wiring: `internal/server/api/server.go:204,224` build the commit handler and the artifact handler on
  `file.NewFileCommitService()`.
- The lab's Save and compile commit paths are covered by unit pins only; their runtime proof (a Save through the
  deployed api) is a U13 post-deploy item.

Fix batch after the tag check (U3 Phase A round 3; `inputs/u3/u3_fix_plan.md`, reviews `review_u3fix_plan_sol_r1.md`,
`_r2.md`):
- S1-F2 (deviates from the tag): the tool stream's `inThink` lives per stream, beside `fullAnswer`
  (`internal/service/chat_pipeline.go:1439`), not per delta inside `onToolDelta` (`:1478`) as at the tag. The tag's
  tool loop sends `<think>`, each reasoning delta and `</think>` as separate deltas
  (`43ee1ef65:internal/entity/models/chat_tools.go:312-327`), so a per-delta flag routed every reasoning delta as
  answer text. The failover attempt does not reset it (R3): a retry runs only when nothing streamed
  (`chat_pipeline.go:1569`), and `fullAnswer += text` (`:1485`) precedes `inThink = true` (`:1488`), so the flag is
  false at every retry. Pin `TestAsyncChatToolStreamRoutesReasoningAcrossDeltas`.
- S3-C2: the DONE gate returns the status it persisted or found: `MarkCompletedIfGeneration` answers
  `(string, error)` (`internal/service/ingestion_task_service.go:763`), the locked row's COMPLETED, STOPPED or
  FAILED with no write (`:779`), COMPLETED after its update (`:808`), `""` with every error; lock order, transaction
  body and permanent cases are unchanged. `completeOrSettle` maps it through `terminalRunStatus`
  (`internal/ingestion/service/ingestion_service.go:1223,1280`), the mapping `settleToTerminal` uses for its
  terminal cases, so a stamped fork task that another writer stopped or failed records CANCEL or FAIL in the run log
  and STOPPED or FAILED in the progress snapshot (`progressTerminalStatus`), not DONE and COMPLETED. Pins `TestStampedRunRecordsThePersistedStatus`, `TestGateLeavesATerminalTask`.
- S3-C1: the vision-generation failure flips the progress snapshot to FAILED with its run log
  (`markProgressTerminal`, `ingestion_service.go:1145`, inside the written-FAILED branch); a lost lease or a failed
  FAILED write leaves it RUNNING. Pins `TestMismatchFailsTheTaskOnce`, `TestMismatchAfterALostLeaseLeavesTheTask`,
  `TestMismatchWithAFailedWriteLeavesTheSnapshotRunning`.
- S1-F4: the replaced-image comparison is by object name (R03 above). Pin
  `TestUpdateChunkRemovesTheReplacedObjectOnlyWhenItsNameDiffers`.
- S2-F1 / RC-592, RC-594: dataset and skills folders are picked by type and the merge refuses a non-folder (L49).
- S1-F3 / RC-593: the unchanged-content skip proceeds only on its own content (L32); L36's open item is narrowed.

Records from the U3 run:
- 08e: D4 (the fork dataset update reads and locks the knowledgebase row only, no permission-row lock: L29); D8 (a
  tenant owner cannot delete a member's file: L29); `IngestDocuments` (a connector owner without the dataset's `run`
  is refused at auto-parse: L29); DK/C12-b (a mapped upload or `InitDatasetDocs` call whose dataset folder is gone fails
  with `ErrParentFolderGone`: `document_upload.go:433`, L48).
- Gate row 11: `TestBatchUpdateDocumentStatusRetainsPartialFailure` was written by upstream `e4ab718ca` and dropped
  by the tag with D8's `60d466f44`; the merge takes the removal. `BatchUpdateDocumentStatus`
  (`internal/service/document/document_dataset_update.go:41`) answers `CodeServerError, "partial failure: %v"` at
  `:95` when no document passed the access check and another failure occurred, and at `:196` on the batch path,
  after the accessible documents were switched; `:196` is the case the removed pin covered.
- Lost pins (A3, E-b): `TestResolveSavedProviderModelConfigUsePermissionCannotOverrideSavedEndpoint`,
  `TestNLPRetrievalAdapter_ResolveEmbeddingModelPriority`, `TestParseRejectsInaccessibleDataset` and
  `TestUploadDocumentsHandler_LocalPartialFailureOmitsData` are UPSTREAM-SUPERSEDED (removed in the tag's ancestry).
  Coverage gap: a non-owner with override fields is still denied (`internal/service/model_service.go:373-375`), and
  no test pins it. `TestBatchUpdateDocumentStatusRetainsPartialFailure`: gate row 11 above.
  `TestReplaceDocumentMetadataStopsWhenTheSecondLookupFails` (lab pin P-M3e, HEAD
  `internal/service/document/existence_probe_test.go:450`) is gone: it pinned the second lookup inside
  `SetDocumentMetadata` after the delete, and the merged replace and patch paths (the tag's
  `writeDocumentMetadataSnapshot`, `43ee1ef65:internal/service/document/document_metadata.go:623`) have no second
  lookup (L104).
- E-c: `TestUpdateChunkMarksWikiDirtyWhenImageRemovalFails` is a lab test again
  (`internal/service/chunk/chunk_wiki_dirty_lab_test.go:19`; cells: remove fails, replace fails, remove succeeds).
  Not pinned: an `available`-only change, append mode, and a request that schedules no refresh while the removal
  fails.
- E-d: `enrichmentRulesDigest` was re-recorded at version 5 for a comment-only input change
  (`internal/ingestion/forkrun/enrichment_recovery_test.go:96-104`); U15 recomputes it from the merged files.
- E-e: a layer gate ran `forkrun` with a test filter that matched nothing (`no tests to run`), so the digest pin did
  not run on that layer; Phase B's unfiltered run found it.
- E-f (RC-583, C): the repository-wide MySQL tier on the merge tree had 40 reds in 6 packages, all environmental
  (19 unreachable default-localhost services, 20 absent gitignored fixtures, 1 missing font), none reaching merged
  code (lead ruling, `inputs/u3/u3_end_b.md` B4). Three lab lock pins skip in that tier as at HEAD
  (`TestAddColumnAcceptsAColumnAddedAfterItsCheckOnMySQL`, `TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL`,
  `TestConcurrentUserDeletesRetryAGapDeadlockOnMySQL`) and have no run on the merged tree. The merged
  `deepdoc/native` code (`dla.go` session cache, `ModelInput`) is covered by U13's post-deploy PDF smoke.
- E-g: `internal/dao/stub.go:107-108` stays byte-identical (seams above).
- E-h: C45-init is pinned: `TestInitQueryBuilderGlobalQueryFields` (DB above).
- R32 (web): the web suite goes from HEAD 237/237 green to 32 known-red shared tests; the gate is that the red set
  (suite › test) stays within `audits/wp17_merge_plan_v110_20261207/inputs/u3/web_known_red_tag_v110.txt` (32
  lines; on the list path, `report_layer7_r1.md:70-77`; B6 round 2's red set equals it). The dataset-creating dialog
  hash pin is re-anchored to v1.1.0 (`web/src/pages/datasets/__tests__/dataset-creating-dialog.test.tsx:86`).
- R30 (operator decision B): the order after U3 is U4, U10, U11, U12 (when its reindex is approved), U14, U13a,
  U13, U15, then the measurement against `docs/develop/vision_rag_goal.md`, then U7-U9. U13, U13a and U14 do not
  depend on U7-U9.

U14 records (2026-12-09; `audits/wp17_merge_plan_v110_20261207/inputs/u14/`; tip `3bc93af1a` before this doc commit):
- Verifier (the lab's form of `rebase-invariant-verifier`, which exists only in ragflow_p1's agents): four
  read-only agents checked L1-L108 at `b3435a7e5`, base `72032afa8` (`verify_{a,b,c,d}_*.md`). No behaviour
  regression. The rule text the merge made false (L7, L41) and the stale anchors (L17-L19, L24, L27, L29, L30,
  L38-L41, L47, L57, L58, L60, L64, L71-L79) are corrected in this commit (`report_docs.md`). L96: the cross-page
  join's separator is pre-existing, its reach changed by upstream (RC-614, C; L96). The lead checked L60's content
  (lexical spec `u7-lexical-2-fnv1a32`, the QueryBuilder fields, the Elasticsearch default): with it U14 covers U12
  at the doc level; the live Qdrant integration run stays with U13.
- U14-T (`71a56c403`, `c2aabebc2`; test files only, every mutant red, `report_tests.md`): P1, P2, P5 (one level of
  alias of `common.ServerTypeMigrate` counts) and P7 in `TestRunServerWiresForkModeAroundInitDB` and
  `TestRunServerMigratesOnEveryMigrateRun` (`cmd/fork_mode_wiring_test.go:292`, `:366`); P4 through the shared
  `topLevelCalls` (`:62`) of `TestRunServerInstallsKnowledgeCompilePublisherAfterQueue`
  (`cmd/knowledge_compile_wiring_test.go:17`); P3 (the starter `if` tests the handle its Init assigns) in
  `TestServerRunsStartAdminHeartbeat` (`internal/server/bootstrap/admin_heartbeat_test.go:217`); RV-2's
  `APITokenUser` cells (NULL, `''`, a real user, an unknown token) in `TestAPITokenUser`
  (`internal/forkquery/route/api_token_user_test.go:66`, SQLite) and `TestAPITokenUserMySQL`
  (`store_mysql_integration_test.go:53`, integration tier).
- U14-C (`b69712df5`, `3bc93af1a`; `*.go` comments only, proven mechanically, `report_comments.md`): the
  `removeChunkImage` lock comment (R09 above); the removed-flag clauses of `internal/server/config/ingestor_config.go`
  and `internal/common/environments.go`; the duplicated paragraph in `ingestion_service.go`; the `DeleteTx`
  outer-transaction sentence in `user_delete.go` (its CE caller `admin/service.go:328` passes `dao.DB`).
- Q-TT: the merge inserted `forkmodetest.Off` into the three tag tests of R21; the earlier count of two predates
  the bootstrap test (U3 layer 5 r3a). One tag test the merge added, `TestCreateDataset_EnrichmentBuiltins`
  (`internal/service/dataset/create_test.go:79`), runs under it through the lab helper `testDatasetCreateService`.
  Lab helpers and cells from `20f3a335b` put other tag-file tests under it before the merge (`internal/service/dataset/create_test.go:38`,
  `internal/handler/dataset_list_test.go:34`, `internal/service/document/document_applykb_chain_test.go:301`,
  `internal/service/dataset/list_test.go:430`).
- S2-F3 (not restored): `internal/service/user_delete_keep_test.go` (package `service`) reads D2's storage address
  by DAO calls instead of `document.GetDocumentStorageAddress` (`internal/service/document/document_crud.go:27`),
  because `service/document` imports `service` (`document.go:23`, `document_list.go:13`). An external
  `service_test` form would need the unexported fixture (`newKeepFixture`) and the storage double
  (`deletionStorage`, `user_delete_test.go:79`) exported or copied.
- Run in U14-D: the L77 locale pin (`locale-keys.test.ts`, 74/74, `u14d_l77_jest.txt`); the R16 probe log
  `build-wp17/u3-work/end/b5.log` was read (every mode's help, the compose lines, the unknown-flag control).
- UNVERIFIED, with the reason: L68 `pipeline_replay.mjs` and the R32 red-set gate (owner U13, deploy tree); the `ee`
  build claims (D7, R28: enterprise repository only); the verifiers' unchecked items: L1 `vendor_tool.py verify`,
  the L9 manual entrypoint pin, the L10 weight hashes and the L14 runtime probes (not run read-only); the L18/L38
  `deleteDatabaseRows` row order (read from comments only); L26's gateway text against U10; the L37 PUT caller; L38
  and L41 (checked by caller listing only); the L31 historical rename gap; the sidecar beyond its bytes (verify_b).
- Checked in U14-V (2026-12-10), no gap: six new engine-delete sites outside L23's document paths (from nine new
  sink lines in verify_a's sink diff): `internal/ingestion/knowledge_compile/writer.go:1150,1967,1979,2006`,
  `internal/ingestion/task/knowledge_compiler_wiring.go:635`, `internal/ingestion/task/pipeline_executor.go:967`.
  On a fork-profile dataset none of the first five deletes anything. The `writer.go` sites at lines 1150 and 1967
  return first at the engine-type gate `datasetStructureSupported` (`writer.go:364-376`, checked at `:1041`,
  `:1949`). The wiring site's caller returns first, because the bounded engine refuses its earlier three-key
  `Search` (`knowledge_compiler_wiring.go:469-485`). The `writer.go` sites at lines 1979 and 2006 reach the bounded
  engine, which refuses their `type_kwd` and `compile_kwd` filters before any HTTP
  (`internal/engine/qdrant/docengine.go:230-231`). The sixth sends an accepted `{id, kb_id}` shape, but a
  fork-profile document never reaches the pipeline executor (`internal/ingestion/service/ingestion_service.go:1520-1526`).
  Each returns its delete error.

## L109 — A doc_deleted retracts dataset-level products only; its publisher owns the document's rows (register RC-649 U1, RC-662; 2026-12-11)

- The consumer's retraction of a `doc_deleted` strips the document from dataset-level merged products, runs the
  structure ghost cleanup and removes it from navigation (`knowledge_compile/consumer.go` `processBatch`). It never
  deletes by `doc_id`, so a replayed or late `doc_deleted` cannot remove a re-parsed document's fresh rows. The
  contract is stated on the `Publisher` interface (`knowledge_compile/scheduler.go:110-111`).
- Every publisher deletes the document's own rows (source chunks and compiled rows) itself and fences the dirty Wiki
  compile with the two revision bumps (`bumpDocumentWikiDirty`, 15 s each), so a compile that loaded the old sources
  has its product write refused (`replaceDirtyWikiProducts` checks revision, state and owner under the dirty-row
  lock, `task/knowledge_compiler_wiring.go:420`), or its write lands before a bump and a later pass removes it:
  - re-parse, `clearParseResults` (`service/document/document_parse.go:441`): bump 1, `doc_deleted` first, compiled
    pass with verify, the `available_int` 0 delete, chunk images, source delete with verify, bump 2, final compiled
    pass;
  - document delete, `deleteDocEngineData` (`service/document/document_crud.go:695`): bump 1, the `{doc_id}` sweep,
    bump 2, the final sweep, then the metadata delete; the `doc_deleted` commits with the document row delete
    (`deleteDocRecordWithCounters`, `EnqueueTx`, `OnlyIfScheduled`, empty snapshot allowed; RC-649 U7d, RC-670
    closed). After the first sweep, bump 2 and the final sweep run detached from the request. An exit after the first
    sweep that keeps the row (fence, metadata delete, row-delete transaction) enqueues the `doc_deleted` best effort
    on its own transaction (`deleteRetractTimeout`; `DELETE-RETRACT-PENDING` on failure). An exit before it enqueues
    nothing. With no document engine no sweep runs and the row-delete transaction still appends the `doc_deleted`.
- Why: base's consumer swept `{doc_id}` on every `doc_deleted`; a replayed one removed fresh rows (RC-649 P0). With
  the sweep gone, the publisher's fence is the only thing that removes a late dirty write (U1 review r1 F1).
- A rebase must keep both halves. A new or enterprise `doc_deleted` publisher (none exists in this tree; X14) must
  delete the document's rows and fence the dirty writer the same way; a consumer change must not bring the
  `doc_id` delete back. A nil `Publish` error means enqueued, or deliberately not enqueued (no database, no
  publisher, no variants).
- Pins: `service/document` `TestRC649R8dCleanupOrder`, `TestRC649R1bSourceOnlyDocumentLosesItsChunks`,
  `TestRC649R3CompiledDeleteFailureAfterPublishThenRetry`, `TestRC649R7DocumentDeleteKeepsItsDocIDDelete`,
  `TestRC649F1aDocumentDeleteOrder`, `TestRC649F1bDocumentDeleteFailureStates`,
  `TestRC649F1dFenceRunsDetachedAfterTheSweep`, `TestRC649U7dD*`, `TestRC649U7dL1d*`; integration (`integration` tag, MySQL and qdrant-go):
  `TestRC649R1CleanupOnTheUpstreamChunkStore`, `TestRC649R8bCleanupWaitsForTheHeldProductWrite`,
  `TestRC649F1cDocumentDeleteFenceOnTheRealConsumer`, `TestRC649R2CleanupOnTheBoundedEngine`;
  `ingestion/knowledge_compile` `TestRC649R6RetractionDeletesNoDocumentRows` and the P0 pins
  (`rc649_p0_integration_test.go`). Design `audits/rc649_fix_design_20261211.md` §2.1 and its "Fold of the U1 diff
  review r1".

## L110 — The compile store is the dataset's own ChunkStore collection, reached through engine.CompileStore (register RC-650 X1; 2026-12-13)

- On the lab's qdrant router a fork-profile dataset's chunk verbs go to the bounded engine and an upstream dataset's to
  its ChunkStore collection. Compile-side code (the compile consumer, the dirty Wiki compile's writes, navigation, the
  dataset artifact service) addresses the dataset's own ChunkStore collection whatever its profile. `engine.CompileStore`
  (`internal/engine/compile_store.go`) returns a view for that: on a `*forkQdrantRouter`, the eight dataset chunk verbs
  go to the store when the dataset id is non-blank and the index is a tenant text collection, with no profile read; a
  mixed scope reads the store; a search on a dataset index without `kb_ids` is `ErrSearchWithoutDatasets`; every other
  method is the router's. Any other engine, and nil, comes back as is. The view implements none of the router's five
  optional interfaces.
- Four injections in upstream files, each one statement; a rebase keeps each and its row in
  `internal/engine/testdata/compile_sites.tsv`:
  - `internal/ingestion/service/ingestion_service.go` `newKnowledgeCompileConsumer`:
    `knowledge_compile.WithStorage(engine.CompileStore(e.deps.Engine), e.deps.DB)`;
  - `internal/ingestion/task/knowledge_compiler_wiring.go` `InitKnowledgeCompilerDeps`: `kcWiringDeps` holds two
    handles, `SourceEngine` (the process engine, the router; read by `loadActiveSourceChunks`, the only source read)
    and `Engine` (`engine.CompileStore` of it; the compile's reads and writes);
  - `internal/service/nlp/datasetnav.go` `docEngine`: `return engine.CompileStore(de), nil` (the injected `s.engine`
    stays as is);
  - `internal/service/datasetartifact/service.go` `compileEngine()` (`engine.CompileStore(engine.Get())`), used by
    `compiledSearchEngine` when no engine is injected and by the five direct sites; `structure_graph.go`
    `graphRowSearch` takes the engine as its second parameter: the eleven compile callers (ten in `structure_graph.go`, one in `service.go` `ListDocumentStructureClaims`) pass `compileEngine()`, and
    `structureSourceOrder` passes `engine.Get()`, so it stays on the router until X9 gives it its own fork read.
- The view refuses features through the gate for every dataset (`RefuseDatasetFeature`): the nav keyword search
  (`refuseKeywordSearch`) and the wiki-graph keyword search are refused by name for a fork-profile dataset too, since
  the compile store does not serve their field set.
- A rebase must keep the view off every retrieval route: the retrieval and agentic read sites (E9, E13) stay on the
  router. A discarded view (`engine.CompileStore(x)` as a statement) or a swap of the two `kcWiringDeps` handles
  undoes the fix; the first fails P2, the second only a real router tells apart (X1b).
- Pins: `internal/engine` `TestRC650X1P1_ViewRouting`, `TestRC650X1P2_SiteInventory`, `TestRC650X1P5_ViewSurface`;
  `internal/ingestion/task` `TestRC650X1P4_DirtyCompileReadsTheSourceEngine`. Design
  `audits/rc650_fix_design_20261213.md` X1 and `audits/rc650_x1a_implementer_brief.md`.
- Qdrant pins (X1b, integration tier on qdrant-go, `rc650_x1b_qdrant_integration_test.go` in `internal/engine`,
  `ingestion/knowledge_compile`, `ingestion/task`, `service/datasetartifact`, `service/nlp`): one
  `TestRC650X1B<cell>_*` per compile site of `audits/rc650_x1b_cell_table.md`, each with a same-id decoy row in the
  tenant collection; `TestRC650X1BB4_*` goes through the real `InitKnowledgeCompilerDeps` and fails on the handle swap.

## L111 — A nav cluster split stamps doc_id on its split rows (register RC-717; 2026-12-13)

- `internal/service/nlp/datasetnav.go` `maybeSplitCluster`: the two split `nav_cluster` rows carry
  `"doc_id": kbID`, as the create path does. The Qdrant chunk store and the ES engine skip a row without `doc_id` and
  return nil, so without it the split deletes the original cluster and leaves its rehomed children without a parent
  row. Prod's `_maybe_split_cluster` builds the rows with `_make_nav_cluster_row` (`doc_id = kb_id`). A rebase that
  takes upstream's split row keeps this field. Pin: `internal/service/nlp`
  `TestRC650X1BA54c_SplitReplacesTheCompiledCluster` (integration, qdrant-go).


## L112 — Navigation refuses fork datasets; structure source order reads the fork store (register RC-650 X9; 2026-12-13)

- `internal/service/nlp/datasetnav.go`: `NavService.Search` starts with the package guard `navForkGuard`
  (`forkprofile.Guard(dao.ErrForkNavigation)`) and returns its error; `SummariesByDocIDs` runs the same guard after
  its empty-input return and answers an empty map with a Warn. `internal/agentic_rag/tool_navigate_structure.go` and
  `tool_navigate_tree.go` `invokableRun` run `navigateStructureForkGuard` on the whole bound slice after the
  empty-scope return, so the model reads the named refusal, not "nav-tree descent failed". A rebase that takes
  upstream's versions of these entries keeps the guards. Pins: `internal/service/nlp` `TestRC650X9P94a`-`P94d`,
  `internal/agentic_rag` `TestRC650X9P97a`/`P97c`, `internal/service/nav` `TestRC650X9P93n` (unit).
- `internal/service/datasetartifact/structure_graph.go` `structureSourceOrder`: on a fork dataset
  (`forkprofile.Scope` = `ForkAll`) it reads each source id by `GetChunk` on `ragflow_<tenant>` through the router,
  skips absent rows and keeps a zero `chunk_order_int`; other datasets keep `graphRowSearch`. One row in
  `internal/engine/testdata/compile_sites.tsv` (`…structureSourceOrder::GetChunk::1 source`). Pins:
  `internal/service/datasetartifact` `TestRC650X9P91`, `P92`, `P95a`, `P95b`, `P96`; `wikisearch` `TestRC650X9P93w`,
  `agentic_rag` `TestRC650X9P93c` (integration, qdrant-go). `TestRC644P14ForkProfileDatasetRefusedByName` is deleted
  (X9P92 replaces it: a never-compiled fork dataset answers empty).
- Test harness: `TestMain` in `internal/service/nlp/rc650_x9_test.go` and `internal/agentic_rag/rc650_x9_test.go`
  sets `forkmode.Set(false)` for the package (undecided mode counts as on; the pins turn it on per test). A later
  `TestMain` in either package merges into these.

## L113 — A bound fork document compiles after its run; attempt-scoped discard and stale delete at DONE (register RC-650 X5, RC-718; 2026-12-13)

- `internal/ingestion/task/fork_compile_run.go` `CompileForkDocument`: reads a bound fork document's source rows on
  the router and writes its compiled rows and wiki MAP active states on the compile store view
  (`engine.CompileStore`). `internal/ingestion/service/fork_document.go` `runForkDocument` calls it (through the
  `forkCompileDocument` var) between the metadata replay and the staged compile event, so the DONE publish carries the
  variants and task types. A rebase that takes upstream's fork run keeps this call and its position.
- Slot and record (`ingestion_service.go`, `fork_document.go`): each delivery owns a `forkCompileSlot` (the run
  lease's own context, not the task root's, and a `ForkCompileRecord`), opened right after `claimTask` succeeds and
  removed by a defer before `releaseRun`; the open replaces an entry, the close removes it only while it is still that
  slot. The compile records every new compiled id before `InsertChunks` and every new MAP key before its put;
  `StaleIDs` is set last, only after every write succeeded.
- Fence: `discardForkCompileDetached` deletes the record's `NewIDs` on a live, bounded, detached context at every
  clear site (user cancel, timeout, plain failure, non-DONE settle, vision-generation refusal, recovered panic, the
  compile's own failure) and deletes nothing when the slot's lease context is done (lost lease or root cancel). At DONE,
  `keepForkCompileRows` hands `NewIDs` to the DONE generation (a later panic deletes nothing) and
  `deleteForkCompileStale` deletes `StaleIDs` under the same fence after the completion's
  `doc_completed` committed with COMPLETED (RC-649 U7b); a successful non-empty stale delete is followed by the
  non-re-arming `doc_deleted, doc_completed` pair (`enqueueStaleRepair`, `OnlyIfScheduled`), and the worker notify
  waits for both.
  `task.DeleteForkCompileIDs` pages the delete (1000 per page, `kb_id` on every page, stops on error).
- Shared helpers: `loadCompiledState` and `staleCompiledIDs` (`pipeline_executor.go`) serve both the pipeline
  reconcile and the fork compile. `internal/engine/testdata/compile_sites.tsv`: nine new rows (`runForkDocument`,
  `forkCompileDeleter`, `CompileForkDocument`, `DeleteForkCompileIDs`) and the `loadDocumentCompiledState` Search row
  becomes `loadCompiledState::Search::1 compile` (was `unreachable-on-fork`).
- RC-718: `knowledge_compiler/component.go` `overlayTemplateConfig` maps a template's wiki `mode` (`topic` → plan,
  `entity` → no plan) when no earlier source set the switch; exact strings, as prod compares them.
- Pins (unit): `internal/ingestion/task` `TestRC650X5P51_NotBound`, `P513_DatasetLanguage`,
  `P514_StaleSetAndReconcile`, `P54_CompileRun`, `P54_DeleteForkCompileIDs`; `internal/ingestion/service`
  `TestRC650X5P55_CompileAfterTheRun`, `P59_SlotAndRecord`, `P59_DiscardAndStaleDelete`, `P511_ClearSiteInventory`;
  `knowledge_compiler` `TestRC650X5P512_ModeOverlay`; `internal/engine` `TestRC650X1P2_SiteInventory`. Integration
  (qdrant-go): `internal/ingestion/task` `TestRC650X5P52_BoundWikiTemplate`, `P53_BoundTreeTemplate`. Cell table
  `audits/rc650_x5_cell_table.md`; 39 mutants in `audits/scripted_steps_20261212/x5_gate.sh`.

## L114 — Deactivation revokes API keys, beta keys and login; admin user writers are column-scoped (register RC-798, RC-813; 2026-12-18)

- Upstream (`origin/main`, `v1.1.0`) uses `IsActive` as an auth gate only in the email login. F1, F3, F4 and F5 below edit
  upstream-owned code; a rebase that takes upstream's version of these functions keeps each change.
- F1 `internal/service/user.go` `resolveAPITokenIdentity`: right after the user load, `IsActive != "1"` answers
  `CodeUnauthorized`, "user is disabled". It serves `ResolveAPIToken`, `ResolveBetaAPIToken` and
  `chatChannelExecutionKey` (which skips the key and tries the tenant's next one).
- F3 `completePasswordLogin`: the token write is `WHERE id = ? AND password = ? AND is_active = ?` with `"1"`; no
  matched row refuses the login as before, so a login racing a deactivation leaves no live session (if the login's write commits first,
  the deactivation's `INVALID_` rewrite revokes the token it returned).
- F5 `ResolveAccessToken`: right after the user load, `IsActive != "1"` answers `CodeUnauthorized`. It also gates the
  admin auth (`admin/stub.go` `resolveAdminIdentity`) and the user logout.
- F4 `internal/admin/service.go`: `UpdateUserActivateStatus` writes `is_active` (and an `INVALID_` `access_token` when
  deactivating), `GrantAdmin`/`RevokeAdmin` write `is_superuser`, `ChangePassword` writes `password` only, each by
  `updateUserColumns` (`Model(&entity.User{}).Where("id = ?", id).Updates(map)`), never a full-row `Save` of the
  loaded struct. The unexported `userWriteHook` (nil in production) runs between each writer's read and its write.
- F2 `internal/forkquery/route/store.go` `DBStore.authUsers`: `AND is_active = ?` with `"1"` on the shared user query
  (`UserByID`, `UserByAccessToken`). This deliberately departs from the fork's `_load_user`, which reads no
  `is_active`.
- Deleted: `admin.Service.GetUserByToken` (no caller), `dao.UserDAO.Update` (the full-row `Save`),
  `service.UserService.ChangePassword`, `service.ChangePasswordRequest` and `handler.UserHandler.ChangePassword`
  (not mounted). A rebase that brings any of them back routes its write through column-scoped `Updates`.
- Pins (unit): `internal/service` `TestRC798P1_APIKeyOfInactiveOwnerRefused`, `P2_BetaKeyOfInactiveOwnerRefused`,
  `P3_InactiveFirstOwnerFallsThroughToSecondKey`, `P5_LoginAfterDeactivationRefused`,
  `P9_SessionOfInactiveRowRefused` with controls `C1`, `C2`, `C3`, `C5`, `C9`; `internal/forkquery/route`
  `TestRC798P4_APIKeyOfInactiveOwnerAnswersNoUser`, `C4`; `internal/admin`
  `TestRC798P7a_GrantAdminKeepsConcurrentDeactivation`, `P7b_RevokeAdminKeepsConcurrentDeactivation`,
  `P7c_ChangePasswordKeepsConcurrentDeactivation`, `P8_DeactivationKeepsConcurrentPasswordChange`. Integration (lab
  MySQL): `TestRC798P4m_APIKeyOfInactiveOwnerAnswersNoUserMySQL`, `C4m`. Plan
  `audits/rc798_deactivation_revocation_20261218/plan.md`; gate and mutants
  `audits/scripted_steps_20261212/rc798_gate.sh`.
