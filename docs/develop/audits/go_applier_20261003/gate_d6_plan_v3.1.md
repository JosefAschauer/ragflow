# Gate D6 — real-server evidence (plan v3.1, 2026-10-06)

v3 review: `review_gate_d6_plan_v3.md`, PROCEED WITH FIXES (N1–N7, folded in below as [v3.1]).
[v3.1] Operator note (N7): scenario 7a is an untagged unit test (SQLite and fakes only), not
`integration`-tagged. AGENTS.md reserves the tags for real services. Recorded for the operator to
acknowledge.

v2 review: `review_gate_d6_plan_v2.md` (REVISE; D6-1..D6-10). v3 changes are marked [v3].

v1 review: `review_gate_d6_plan.md` Part B (REVISE, B1–B10). Operator decisions 2026-10-06: both
production oracles, each scoped; the crash window by an integration-tagged Go test plus a live
kill; keep the audit driver `d6_lab.py` (evidence tooling, not shipped code).

Base: a83c8c687. Lab stack: `ragflow-go-app-{api,ingestor,admin}-1`, `qdrant-go`,
`ragflow-go-stack-*`, egress forwarder `ragflow-go-egress-jina-egress-1`. Every scenario enters
through the real API and NATS (driver in a container on the internal lab network). Production is
touched only by the operator-approved read-only Qdrant reads (scroll/count, no vectors).

## Audit per scenario
- SQL:
  - the document row (run, progress, chunk_num, token_num, process_duration);
  - knowledge-base counters against the sums over its documents;
  - ingestion_task status;
  - ledger `task` rows (from_page/to_page asserted against the expected ranges);
  - `fork_object_inventory`, `fork_document_config`;
  - pipeline operation log and task log rows.
- Stores:
  - MinIO objects under `ragflow-go/<kb>/` (key, size, SHA-256);
  - Qdrant text points of the document;
  - the metadata point in `ragflow_doc_meta_<tenant>`.
- Lease and broker (B8):
  - the Kvrocks key `forkrun_<doc>`, which must be absent after any terminal state;
  - the NATS consumer state: pending 0, ack-pending 0, and the redelivery count for scenarios 3
    and 7.
- Images (B6): each point's `img_id` resolves to `<kb>-<key>` in the dataset bucket. The object's
  size and SHA-256 must equal the canonical result's object intent for that chunk (CANONICAL.md).
  Production image bytes are not compared: production MinIO is outside the operator's read-only
  Qdrant decision. [Superseded 2026-10-06: read-only access to production is always
  permitted; the image comparison was not run.]

## Fork document config (B2)
`fork_document_config` replaces the profile parser_config (`runner.go:152-155`); the lab profile's
is `{}`. Each scenario therefore writes a complete config: the fork's own naive defaults
(`vendor/api/utils/api_utils.py:get_parser_config("naive", None)`, captured by running that function
in the sidecar image) plus the scenario keys below. [v3] The captured defaults are recorded verbatim in the audit
(`fork-naive-defaults.json`, from the vendored function with `VISION_SPARSE_MODE`/`VISION_SPARSE_MODEL`
unset). Each key is marked evidenced (by production points) or assumed (fork default).
[v3] The knowledge-base-level config (vision, table/OCR merge, element grouping) is the profile's
`{}`. Production's is unknown: it is listed per key as unknown, and any difference it could explain
(e.g. chunk boundaries under element grouping) is UNRESOLVED with that key named, never "config
difference" without a witness. The rows are written through lab SQL as fixture
preparation (plan v3.1 allows bootstrap to set them). This is not evidence for an admin API, which
remains a parity row.

## Oracles (operator: both, each scoped)
Production configuration is in production MySQL, which the operator decision does not cover. It is
inferred from the points; each inference and its evidence is listed. [Superseded 2026-10-06: the
operator permits read-only access to production; the stored configuration was read, see
`d6_evidence/prod-oracle-config.md`.]

**O1 — "Dividing the Sky" (Plantiko).**
- Production doc `b30afb8817bd11f192c52fc662030096`, dataset `a1da760e…`, which has no vision
  collection.
- Host copy (outside ragflow_p1:
  `/home/jo/rf/ragflow_p1_opus_damaged_20260903/.docling_tmp_old/…`): md5
  `d4c9a21d66f6b5843b19fa943e483da3`, the md5 Anna's Archive puts in the production name. 38 pages,
  412 KB.
- Export: 44 points (30 text, 13 image, 1 table), created 2026-03-09.
- Inferred production config:
  - `toc_extraction` on: one `toc_kwd` point, and every chunk sits in one whole-document task (a
    chunk crosses a 12-page boundary, and `queue_tasks` makes one task when TOC is on);
  - layout Docling: the source sat in a `.docling_tmp` folder of the fork. This is weak evidence,
    so the lab runs both Docling and DeepDOC, and the layout whose text matches is reported as the
    inference.
- Lab config: defaults plus `task_page_size: 64` (one range [0,38), the production task shape).
  `toc_extraction` stays off, because TOC is refused (fail closed).
- Scope: text points (no `doc_type_kwd`), excluding the TOC point.

**O2 — "The Conquest of Civilization" (Breasted).**
- Production doc `a01897d88c2011f183980f225967c07d`, dataset `44a6b434…`.
- Host copy: md5 `d8bd47a0fb92098673ee123dc57f0b8f`, matching the production name. 708 pages.
- Export: 723 points, created 2026-07-31.
- Production vision RAG was on: 1,431 points in that dataset's vision collection for the document.
- Production ranges were 12 pages: no chunk crosses a 12-page boundary.
- Lab config: defaults plus `pages: [[97, 133]]` (B1; `queue_tasks` takes `e = min(e-1, pages)`).
  The expected ledger ranges [96,108), [108,120), [120,132) are asserted. Layout DeepDOC is the
  default inference, with Docling run as well, as in O1.
- Scope: text points whose first page is in 97..132 (26 in production).

[v3] Each oracle document is uploaded under its exact production name (`docnm_kwd`), because
`title_tks` comes from the file name. Each layout runs in its own fresh fork-profile dataset, so
no duplicate-name renaming happens.

**Comparison (both oracles, B4, B7, B10).**
- [v3] Points are matched on (sorted page_num_int, then ordinal by top_int within the first page).
  position_int is compared as a field, not used as a key.
- Fields compared:
  - content_with_weight: exact;
  - content_ltks, content_sm_ltks, title_tks, title_sm_tks: exact;
  - top_int, position_int: exact;
  - available_int: exact;
  - source_blocks_json: parsed, exact;
  - img_id: present iff present in production.
- Not compared:
  - ids, which hash the doc_id;
  - times;
  - production's sparse-migration fields;
  - figure and table points, because production described figures with a vision model and the lab
    refuses llm_extras;
  - embeddings and the embedding model (the export has no vectors, and the lab embeds with local
    Jina).
- [v3] Every unmatched point, on either side, and every unequal field gets exactly one class,
  each with a concrete witness:
  - **lab defect:** the self-consistency oracle below fails for it;
  - **fork drift:** [v3.1] (N4) a commit in `<production revision>..3ce39fb67`, by ancestry, that
    touches the function producing the field, with the mechanism stated. The production revision
    is unknown unless evidenced, so without it no drift witness exists and the item is
    UNRESOLVED. History is read with `git log`/`git show` from ragflow_go, which shares the
    object database; never `git status`, fetch or gc inside ragflow_p1;
  - **config difference:** a named key whose value the production points evidence (the witness);
  - **refused stage:** a field or point the refused stage writes (TOC: `toc_kwd`; vision: figure
    descriptions) is the witness;
  - **UNRESOLVED:** no witness.
- [v3] Verdicts per oracle:
  - **PASS:** every item is classified with a witness, UNRESOLVED is 0, and lab defects are 0;
  - **FAIL:** any lab defect;
  - **INCOMPLETE:** otherwise, with every UNRESOLVED item listed. INCOMPLETE is not a parity
    pass; it is reported as such.
- [v3] **Self-consistency oracle (falsifiable).** A `manual`-tagged Go test (local only, like
  `plan_manual_test.go`) runs the lab runner's own plan and canonical calls on the same source
  bytes, config and lab doc_id, through a recording sidecar wrapper. It writes the exact plan and
  canonical requests and results to the scratchpad. The audit script then requires:
  - each lab Qdrant text point's canonical fields (content, tokens, positions, ids, img_id) to
    equal the recorded canonical row byte for byte;
  - each MinIO object's size and SHA-256 to equal the recorded object intent (this also closes
    B6/D6-4).
  [v3.1] (N1) The recording reproduces the indexed run, not a second one. It takes the exact scope
  from lab SQL: tenant, kb, doc, generation (= pipeline_log_id) and the ingestion task id. It uses
  a fake Store, Purger and Index, so the lab ledger and points are never touched. It runs with the
  ingestor's sidecar command, image and env. It records twice: the two recordings must be
  byte-identical, and any field that differs between them is reported as a determinism limit and
  excluded from the lab-defect test.
  [v3.1] (N3) The check runs both ways:
  - recorded chunk ids = Qdrant point ids of the document;
  - recorded object keys = inventory keys = MinIO keys;
  only then are fields and SHA-256 compared.
  Any mismatch is a lab defect. This checks the Go applier and the gateway against the sidecar;
  it does not prove the sidecar wrapper equals production, which is what the production
  comparison is for.

## Scenarios
1. Outline: a 3-page outline PDF with Docling (complete config) → COMPLETED. The outline is in the
   metadata point and counts are consistent.
2. O1 and O2 as above, with every scenario-level audit.
3. Cancel mid-range → STOPPED → sweep purge → counts 0. The lease key is gone, and NATS shows
   nothing pending.
4. Failure in range 2:
   - use O2's config with a 3-range window;
   - stop the egress forwarder once ledger range 1 is complete (`task.progress = 1` for range 0);
   - [v3.1] (N5) Ranges are ordinals 0, 1, 2 = pages [96,108), [108,120), [120,132). The trial
     counts only if ledger ordinal 0 is complete, ordinal 1 has progress 0, and the failure reason
     matches `fork profile: range 108-120: index: … runtime_failure:<Class>:<module>` with
     Class/module not `unknown`. Otherwise it is discarded and retried;
   - expect FAILED, then a sweep purge of everything;
   - restart the forwarder.
5. Rerun with delete of a COMPLETED document:
   - the pre-run purge runs and a new generation follows;
   - the chunk set equals the first run's (content and keys);
   - counts are consistent and no residue of the first run is left (points, objects, ledger).
6. Delete → nothing left.
7. Crash and redelivery (B3, operator decision; [v3] D6-1 corrected):
   - **7a — deterministic Go test.** The double-count window is after the runner applied the
     document's counts (inside `runDocumentTask`) and before `completeTask`, with the task still
     RUNNING. A failed Ack comes after COMPLETED and never reaches it. The test:
     - sets `Ingestor.fork` to a `forkrun.Runner` with fake Sidecar, Purger and Models;
     - runs `handleAndExecute` once to completion;
     - sets the task row back to RUNNING, simulating a crash after the count apply and before
       `completeTask`;
     - delivers the same message again;
     - asserts the second pass really ran (the fake sidecar was called twice, the ledger was
       regenerated, the pre-run purge happened);
     - asserts the document and knowledge-base counts equal one application, and the lease is
       free.
     [v3.1] (N2) The fake Purger deletes the document's `task` and `fork_object_inventory` rows,
     as purge.go does; the run lease is replaced with `useRunLocks`/`fakeForkLock`; regeneration
     is asserted through ledger progress (1, then 0 after the purge, then 1) and the purge call
     count. (N6) A second document gives the knowledge base a non-zero baseline B, and the test
     asserts B+N. It is mutation-checked by dropping the subtraction in `resetDocumentForRun`,
     which must give B+2N. Only counts are asserted on redelivery.
     It needs no external service (SQLite, fakes), so it is a default-tier unit test (AGENTS.md:
     tags are for real services); the seams are in test files only. It does not touch the lab
     database.
   - **7b — live.** `docker kill` the ingestor during range 2, then [v3]
     `docker compose -p ragflow-go-app -f docker/compose.go-app.yml up -d ingestor` (the service
     has `restart: "no"`). Wait, bounded by 15 min, for NATS redelivery (backoff 5/15/30/60 s,
     MaxDeliver 16) and for the lease to expire (TTL 5 min). Then the redelivered run purges and
     completes, counts are consistent, and the delivery count is recorded.
8. Unported stage: complete config with `raptor.do_raptor: true` → FAILED, the reason names
   `raptor`, and nothing is written (no ledger, points or objects).

## Driver (B9, operator decision)
`d6_lab.py` stays as audit tooling under `docs/develop/audits/`. The Go-side guarantees get Go
tests (7a, plus the existing unit pins).

## Exit
- Every scenario is observed with the audit above. Results go in `d6-real-server-evidence.md`
  (the D5 sections of `d6-first-live-run.md` stay where they are).
- The oracle comparison tables are generated by a script in the audit dir from the scratchpad
  exports; book text stays out of the repository and only hashes and per-field verdicts go in.
- Ledger checkpoint.
- gpt-6.1-sol review of the driver, the 7a and self-consistency tests, the audit script and the record.
- Local commit.
- Failures are recorded as failures.
