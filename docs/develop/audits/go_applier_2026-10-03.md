# Durable applier gate — October 3, 2026

Scope: the ledger's next gate, which is to apply fork canonical results durably through Go with
explicit metadata/outline intents. This audit records each verified step. It authorizes no
production action. Production (`/home/jo/rf/ragflow_p1` and its containers) was not touched. Its
docker config and `~/rf/config` were only grepped, read-only, for `TE_RUN_MODE`.

## Decisions (operator, 2026-10-03)

- Follow upstream rc1 Go mechanisms. Keep the seam between upstream and `vision_sidecar/` narrow.
  Diverge only by operator decision. Record every invariant in
  [`go_lab_rebase_prompt.md`](../go_lab_rebase_prompt.md).
- Fork rows join upstream at `chunkIndexWriter.Write`. The outline goes through upstream
  `mergeDocMetadata`, which stores it in the doc engine, the same place upstream keeps document
  metadata.
- D1: port the fork's `update_metadata_to` semantics into upstream `utility.UpdateMetadataTo`.
- D2: the fork's metadata lock policy, on an extended upstream Kvrocks lock. It covers every
  metadata writer.
- D3: upstream delimiter parent/child is not used and is cleared by fork grouping. Such rows fail
  closed. The fork's enrichment GROUP parent/child stays in the structural-child/GROUP gate.
- Admit Docling in this gate, so the outline path is proven through a real parse.

The plan went through four gpt-6.1-sol reviews (v1 DO NOT SHIP, v2 DO NOT SHIP, v3 DO NOT SHIP,
v4 SHIP WITH FIXES). Each finding was checked against the code before it was accepted. v1 proposed
a bespoke SQL fence and metadata store. It was dropped for the upstream path.

## Step A0+A1 — sidecar runs the live fork path; contract v2

**Defect found in the Oct 2 milestone.** The fork worker defaults to `TE_RUN_MODE="0"`
(`vendor/rag/svr/task_executor.py:3263-3277`), which runs the refactored
`ChunkService.build_chunks` (`task_executor_refactor/chunk_service.py:139-225`). That path applies
the dataset Element-grouping config (`chunk_builder.py:99`, fork invariant 147f). The sidecar
instead called the original `task_executor.build_chunks`, which skips the grouping config.
`TE_RUN_MODE` is set nowhere in production's docker config or `~/rf/config`. The Oct 2 round trip
compared against a fixture produced on the same original path, so it did not establish parity with
the live worker for grouping datasets.

**Change.**
- `canonical_bootstrap.load_chunk_service` builds `TaskContext`/`ChunkService` the way
  `TaskManager.run_refactored_task` does: the executor's five limiters, `NullRecordingContext`
  from the active recording context, and no write interceptor. It stops at `build_chunks`.
- `progress` has the fork's exact `set_progress` signature. A negative progress value means parser
  failure and fails closed.
- `MetadataCapture` is bound on `chunk_builder.DocMetadataService`. It records the fork's outline
  write as the optional result field `document_metadata`, an exact delta from an empty read base.
- Schema is `fork-canonical.v2`, and v1 is removed.
- Both boundaries reject `mom`/`mom_with_weight` rows with `delimiter_child`.
- Go keeps `document_metadata` as raw JSON. It rejects `null`, non-object values and duplicate
  keys.

**Observed.** Every run used the pinned image `sha256:765e899a…`, network `none`, read-only
mounts, capabilities dropped, and no production mounts.

| Run | Result |
|---|---|
| Retained Oct 2 fixture through Go `Call`, v2 | PASS in 41.35s. Canonical fields and image bytes identical to Oct 2, timestamps aside ([comparison](go_applier_20261003/fixture-comparison.json), [result](go_applier_20261003/result-fixture-v2.json)). |
| Public outline PDF (SHA256 `a6ddce95…`), grouping on, document delimiter `\n` | PASS in 42.01s. 1 chunk, no parent/child rows, no `document_metadata`. |
| Same PDF, grouping off | Processor failure with `canonical: delimiter_child`. The code was confirmed by a direct isolated run. |
| [L9 pin](go_applier_20261003/entrypoint_pin.py) | PASS. With the entry point reverted to the original `build_chunks`, the pin fails with `delimiter_child` ([log](go_applier_20261003/entrypoint-pin.log)). |

**Outline finding.** The fork's DeepDOC naive path never sets `pdf_parser.outlines`, because
`naive.Pdf.__call__` (`rag/app/naive.py:893`) only runs `__images__`. The following parsers do set
it:
- Docling, MinerU, PaddleOCR, TCADP, Somark, OpenDataLoader and Mistral;
- `PlainParser`/`VisionParser`;
- `RAGFlowPdfParser.__call__`/`parse_into_bboxes`.

An isolated diagnostic showed the fork's own `extract_pdf_outlines` reads all three bookmarks of
the fixture. The outline intent therefore cannot be reached with DeepDOC. The operator chose to
admit Docling in this gate.

**Checks.**
- [38 Python tests](go_applier_20261003/python-tests.log) pass.
- Pyright reports [0 errors](go_applier_20261003/pyright.log). Ruff is clean.
- [Go race tests](go_applier_20261003/go-race-tests.log) pass with `-tags manual`, and Go vet is
  clean.
- Mutation checks: disabling the delimiter rejection, the metadata object check or the unweighted
  `mom` check each fails `TestResultRejections`.
- `bash build.sh --test` is still blocked on the host because `office_oxide` is absent, as
  recorded before. The native gate is not cleared.

**Review.** gpt-6.1-sol verdict SHIP, with no defects in the diff. The independent pass added
three findings: stale docs, a missing L9 pin, and `**kwargs` on `progress`. All three are fixed
above.

## Step A1b — Docling admitted; processes allowed and recorded

**Weights.** The operator approved a host download of the public weights plus a read-only hash
check of production's cache.
- Production caches `docling-layout-heron@main → 8f39ad3c…` and `docling-models@v2.3.0 →
  fc0f2d45…` under `/home/jo/rf/.hf-cache`.
- The same commits were fetched into `.runtime/vision/hf-cache`, which git ignores, and the same
  refs were written.
- All 14 resolved files are byte-identical to production's ([hashes](go_applier_20261003/docling-weights.txt)).
  An earlier hashing attempt used an invalid `sha256sum -L` flag and produced empty hashes. It was
  corrected before comparing.

**Failures retained, in order.** All were found with a diagnostic observer that is not part of the
acceptance runs:
1. `[Errno 30] Read-only file system: /sidecar/vendor/.docling_tmp`. The fork writes its Docling
   working copy into the current directory. Fixed by setting the fork's own
   `DOCLING_OUTPUT_DIR=/tmp/docling`.
2. The fork's OCR language probe (`deepdoc/parser/ocr_language.py:360`) runs `tesseract stdin
   stdout`, which the subprocess ban denied. The operator first approved a Tesseract-only
   allowlist.
3. Docling's own Tesseract OCR call uses a different argument shape, so the allowlist denied it.
   The operator then decided that process creation is allowed and recorded, with the container as
   the boundary. The import-phase `PermissionError` handling and the threadpoolctl warm-up are
   removed.

**Observed.** These are actual runs with no observer:

| Run | Result |
|---|---|
| Docling outline PDF, grouping on, sidecar direct | PASS in 43.4s. 6 atomic chunks, 6 objects. `document_metadata` = three-entry outline (Introduction/Method/Results, pages 1–3). `executed`: tesseract ×5, ldconfig ×2, fc-list ×2, uname ×1. |
| Same, through the Go caller ([runner](go_applier_20261003/run-go-python.sh), [prep](go_applier_20261003/prepare_go_trials.py)) | PASS in 43.15s ([result](go_applier_20261003/result-go-docling1003.json)). |
| Retained fixture through the Go caller, processes now allowed | PASS in 40.26s. Canonical fields and object bytes still identical to Oct 2 ([result](go_applier_20261003/result-go-fixture1003.json)). |
| L9 + L10 pin | PASS ([log](go_applier_20261003/entrypoint-pin-l10.log)). |

This is not a production parity comparison. There is no production Docling output for this
fixture, and running production is out of bounds. The evidence is the identical vendored code and
the identical weights.

**Review of A1b.** gpt-6.1-sol said DO NOT SHIP; after verification the independent verdict was
SHIP WITH FIXES, with all findings confirmed against the code:
1. The Go-caller runner's trial directory is writable to child processes. This is now documented
   precisely. The helper reads its inputs before the processor starts and creates its result
   exclusively, so tampering fails the run.
2. The audit-hook guarantees were overstated for child processes. They are now scoped to the
   Python process in the README, CANONICAL.md and L3.
3. The inventory counter had a race. It is now under a lock. The new
   `test_process_inventory_is_thread_safe` test fails when the lock is removed.
4. The inventory wording was overstated. It now says "started directly by Python, as named".
5. The open list still said Docling was pending. That entry is removed.

The rerun gave 37 Python tests, Pyright 0 and Ruff clean.

## Step D1 — fork metadata merge and split ported into upstream Go

`utility.UpdateMetadataTo` and `common.SplitCombinedMetadataValues` now follow the fork's Python
exactly (rebase invariant L7):
- the fork's own `test_update_metadata_to.py` is transcribed, plus every remaining branch;
- deduplication uses Python `str()` identity through `common.PythonStr`;
- one splitter, applied once in `SetDocumentMetadata`; the duplicate and the second split are
  removed.

Upstream had dropped stored bools, numbers, dicts and outlines on every merge. Mutation checks
(dropping structured lists, bool/None scalars or Python-str deduplication) each fail a pin. The
first bool/None case survived a mutation, and that pin was added.

The gpt-6.1-sol review gave SHIP WITH FIXES with six Low findings, all applied:
- the float and dict-order limits of Go JSON decoding are documented;
- Python-style escaping of non-printable characters is added;
- the unported string-input branch is removed;
- `dedupeStrings` is unexported again.

## Step D2 — fork metadata lock and lease policy

Implemented as described in rebase invariant L6. Evidence:
- The [builder race tests](go_applier_20261003/gate-a-builder-race-tests.log) pass under the offline
  `build.sh --test -race`, covering `common`, `utility`, `service/document`, `ingestion/service`,
  `ingestion/component`, `ingestion/task/...` and `engine/kvrocks`.
- The [real lab Kvrocks 2.16 lock test](go_applier_20261003/kvrocks-lock-integration.log) passes.
  The builder was attached only to the internal lab network, with the password file mounted
  read-only. It wrote one random lock key, which the test deletes.

Three mutations are each caught. One wrapper defect was found and fixed along the way: an
unquoted `-run` regex had been parsed as a shell pipe, so the first mutation runs executed no
tests. Test fixtures that ran a nil metadata engine now give the existence read an engine.

**D2 review** (gpt-6.1-sol): SHIP WITH FIXES, both findings verified.
1. Delete-all was unlocked. It now holds the lock without needing a lease (L6).
2. Lock sites were unpinned. New tests cover the merge read and write inside the lock, the batch
   update inside the lock, delete-all serialisation and the key string. Two more mutations
   (reading outside the lock in each site) are caught.

The audit's earlier "wrong lock key" wording described per-call identities and is corrected in L6.

## Step A2 — the fork canonical apply stage

`ApplyForkCanonical` (rebase invariant L4) uses upstream's own pieces: the storage `Put`, the
availability stamp (moved into a shared helper), and `chunkIndexWriter` with its compensation.
Evidence:
- The stage tests pass under the builder's `-race` run.
- Three mutations are each caught.
- The chain test (rebase invariant L5) runs the real retained Docling result through validation,
  the stage and the locked finalizer. The outline lands next to the stored fields, and no write
  happens outside the lock.

This is not yet persistence in a real engine. The stage is not dispatched, rows carry no
embeddings, and the lab Qdrant `DocEngine` does not exist yet. Those are gates B and C.

## Fork invariant 161 ported (L12)

Upstream Go rendered every document-metadata key, including the PDF outline, into evidence and
citation cards. The fork's attribute filter is now applied at both of its sites. The service tests
pass under the builder's `-race` run, and the mutation is caught.

The fork parity inventory draft is in [`fork_parity_inventory.md`](../fork_parity_inventory.md).
A read-only Sonnet agent built it from the fork's 5126-line rebase prompt, its routes and its
code. It captures 168 invariants (#1–#169; #159 is undefined in the source) and 10 fork-only
routes. The main agent spot-checked six rows.

## Gate C+B — the fork index path through the Go gateway

The plan went through three reviews:
- **v1:** DO NOT SHIP.
- **v2:** SHIP WITH FIXES.
- **v3:** SHIP WITH FIXES. This is the gateway design; its review was recovered from the Codex
  output after the reviewer agent hit a session limit.

The first diff review (gpt-6.1-sol) was DO NOT SHIP, with 15 findings. All were verified. The
first fix round left one item open (response truncation), two partial and one documentation-only;
the re-review also found new defects. Both rounds are covered below and in the second fix round's
section:
- **JSON key case.** Mutation bodies are now parsed strictly: case-sensitive keys, any key repeated
  in another letter case rejected. Go's decoder folds case and keeps the last duplicate, while
  Qdrant reads keys case-sensitively, so the gateway could have validated one body and Qdrant
  executed another.
- **Collection bodies.** Create, PATCH and payload-index bodies are now checked against the fork's
  shapes.
- **Journal ordering.** Intended point ids are journalled before forwarding.
- **Concurrent attempts.** A per-collection Kvrocks lock and freshness from both points and the
  task checkpoint. The document counters are deferred to Gate D, which owns the document table.
- **Availability.** It now follows the fork per row.
- **MySQL changed-vs-matched rows.** The task is checked by row and the DSN uses
  `clientFoundRows=true`.
- **Object deletes** stop after cancellation, and **compensation** reaches the audit journal.
- **Evidence tooling.** The verifier checks coverage, value lengths and sparse values. The trial
  driver retains logs, exits non-zero on failure and has a checked-in readback step.
- **Scope and wording.** The gate's scope is renamed below. The forwarder's limit is documented
  as network-level, the egress forwarder closes idle connections on shutdown, and the sidecar
  reads its input under a deadline.

Implementation (rebase invariants L13–L15):
- the sidecar index mode;
- the Go gateway `internal/ingestion/forkindex`;
- the command `tools/golabforkindex`;
- the egress forwarder `tools/golabegress`.

**Second fix round** (the re-review found 14 of 18 items resolved, plus one High and three Medium
findings, some of them new). All were verified, and fixed as listed:
- **Schema values.** Create, PATCH, payload-index and named-vector bodies now require the fork's
  exact values: IDF on-disk sparse params, the text index (type text, a fork tokenizer, lowercase,
  on-disk), a keyword generation marker, and on-disk payload. Before this, a PATCH could turn off
  IDF for a tenant collection.
- **Open payloads.** Exact duplicate keys are rejected everywhere. Case variants are rejected only
  in the allowlisted envelopes, so open payload dictionaries keep keys that differ only in case,
  as `CANONICAL.md` requires.
- **Response size.** Oversized Qdrant responses fail closed with a 502 instead of being
  truncated.
- **Trial driver.** It asserts the gateway's exit code (3 compensated, 0 stopped) with
  `docker wait`, and a failed readback fails the step.
- **Lock renewal.** It tolerates transient Kvrocks errors until the lease could have expired. A
  real loss stops serving and compensates. `release()` waits for the renewal goroutine.
- **Wording.** The egress files say "single destination, raw TCP" rather than "inference-only".

**Third review** (gpt-6.1-sol, SHIP WITH FIXES; Codex alone rated R1 High). R1: compensation could
report success while a mutation was still in flight. Now every mutation registers as in-flight
before its cancellation check, and `Gateway.Stop` refuses new mutations and waits for admitted
ones. Compensation runs only after `Stop` succeeds; otherwise the coordinator exits 4. The review's
remaining items were also fixed:
- the evidence logs are force-added;
- the doc wording is corrected (single-destination forwarder, L15's case and value rules);
- refusal tests pin exact duplicate keys, vector sizes 0, -1 and 1.5, unknown tokenizers,
  `on_disk_payload: false` and an extra PATCH key.

**Final review** (gpt-6.1-sol, [review](go_applier_20261003/review_gate_cb_round3.md)): one High
finding, verified in the code. A successful rollback delete removed its ids from the compensation
journal while an upsert of the same id could still be in flight; if Qdrant applied the delete first,
the later upsert was missing from compensation. The journal is now append-only (deleting an absent
point is a no-op). `TestRollbackDeleteKeepsInFlightUpsertInJournal` holds an upsert, deletes the
same id, releases the upsert and requires the id in the journal; restoring removal-on-delete fails
it. The operator approved this fix round. Medium: the evidence logs were not yet tracked; they are
force-added in the Gate C+B commit. Non-blocking, carried to Gate D: the lock is reported lost with
about one minute of lease left, so `Stop` and `Compensate` can outlive the lease (they touch only
this attempt's points and task row); generation fencing closes it.

The whole evidence sequence below was re-recorded with the strict gateway; every fork body passed
the exact-value checks.

**Scope.** This gate proves the fork's index path through the gateway. It is not a registered
Qdrant `DocEngine` and does not cover the object store: the trial gateway's object remover is not
wired, and cancellation is driven by the coordinator.

**Lab-only writes.**
- In `ragflow_go_lab`, which was empty: the upstream `system_settings` and `task` tables, created
  with upstream's entities, plus the trial task row.
- In `qdrant-go`: `ragflow_trial-tenant`. Its earlier contents (the first-round runs, all trial
  data) were removed by the trial's `reset` step before re-recording.

**Production touchpoint.** One forwarder container joined `rf_ragflow-network` only during the
runs. Production container ids and start times are unchanged, and production Qdrant health is 200.

**Re-recorded evidence**, in order (see
[`index-trial.log`](go_applier_20261003/index-trial.log)):
0. Re-recorded at 07:21 UTC on October 4 with the final gateway (`Stop` before compensation, append-only journal).
1. [Negative probes](go_applier_20261003/egress-negative-probes.log): only `model-egress:18080`
   is reachable; 64 targets are blocked.
2. **Reset:** collection deleted, and the trial's state and task rows removed.
3. **Run 1 (fresh collection), passed in 47.9s.**
   - [Journal](go_applier_20261003/run1/): create collection, payload indexes, then upserts of 4
     and 2 points.
   - [Verification](go_applier_20261003/run1/index-readback.json): `coverage_ok` and `all_ok`. Sent
     6 = canonical 6 = stored 6. All 2048 dense values per point are within 1.1e-8 of the
     L2-normalized float32 of what was sent. `text_lexical` and sparse indices, values and lengths
     match. Payloads are equal to what was sent, and the canonical fields are kept.
   - The state reads `complete`, with `update_time`. The checkpoint holds the 6 ids.
4. **Compensation:** [journal](go_applier_20261003/compensation/) entry 0008 deletes the 6 ids.
   Readback shows 0 points, the checkpoint is restored to NULL, and the state stays `complete`.
5. **Run 2 (existing collection, readiness path), passed in 43.2s.**
   - [Journal](go_applier_20261003/run2/); [verification](go_applier_20261003/run2/index-readback.json):
     `coverage_ok` and `all_ok`.

**Checks.**
- [Builder race run](go_applier_20261003/gate-cb-builder-race-tests.log) over forkindex, dao,
  kvrocks, qdrant, service/document, ingestion/service, ingestion/task and `tools/golabegress`.
  `tools/golabforkindex` has no tests; its behaviour is exercised by the recorded trial.
- 43 Python tests; Pyright 0; Ruff clean.
- Gateway mutation checks: payload scope, rollback-delete journal and state name are each caught.
  Third round: removing the duplicate-key check, the positive-size check or the tokenizer
  allowlist fails the refusal tests, and making `Stop` return without waiting fails
  `TestStopWaitsForInFlightMutationsAndRefusesNewOnes` in 0.1s. That test unblocks its fake
  Qdrant in a cleanup registered last, so a failure never hangs on server `Close`.
- Production container ids and start times were unchanged after the re-recording, and
  production Qdrant health was 200.
- One pre-existing upstream test race was fixed:
  - `TestWorkerDispatcherBurstCompletesEveryTask` restored the global DB in a `defer` that ran
    before the `t.Cleanup` stopping the ingestor.
  - It raced on the base commit 926246d92 (1 of 3 runs).
  - With the DB restore registered as a cleanup, it passed 5 of 5.

**Known differences, recorded.**
- The fork creates the collection before chunking and probes the vector size with `encode`; here
  the collection is created after embedding.
- Document and task accounting is returned in the result and applied by Gate D.

## Gate D planning and D1 (2026-10-04)

**Planning.** Two read-only maps of the document lifecycle, cited file:line:
[fork](go_applier_20261003/fork_lifecycle_map.md) and
[upstream Go](go_applier_20261003/upstream_lifecycle_map.md). Plan v1 was rejected by gpt-6.1-sol
([review](go_applier_20261003/review_gate_d_plan.md)). Its F1 fix did not hold, metadata was
routed through an engine with no Qdrant case, and the purge and finalizer paths could not pass the
gateway. The operator then chose engine route C, a per-dataset profile and fail-closed admission
(ledger). Plan v2 is still under revision ([review](go_applier_20261003/review_gate_d_plan_v2.md)).
It found the profile cannot live in the component-scoped `parser_config`, a duplicate-delivery
ownership gap, and that the purge barrier and the lab runtime need their own steps.

**D1 (verified).** Fixes upstream finding F1 (rebase invariant L16). A redelivered run no longer
counts its document twice in the knowledge base. The fix:
- `TestPrepareValidatedRunTakesDocumentCountsOutOfKnowledgebase` covers a first run, a simulated
  apply, then a redelivery. The knowledge base goes back to the other documents' counts (50, 5)
  both times.
- Dropping the knowledge-base decrement fails the test: the first run reads (150, 15).
- The builder `-race` run over `./internal/service/...` and `./internal/ingestion/...` passes
  (32 packages).
- The plan v2 reviewer confirmed the lock order and that the rerun path does not subtract twice.

## Gate D0 — Qdrant DocEngine and the fork profile (2026-10-04)

Plan v3.1 ([plan](go_applier_20261003/gate_d_plan_v3.1.md),
[round 3 review](go_applier_20261003/review_gate_d_plan_v3.md): proceed with fixes). Invariants
L17 and L18.

**Built.**
- `internal/engine/qdrant.DocEngine` with the per-method contract in `COVERAGE.md`. The adapter
  was written by a subagent from the vendored fork code
  ([notes](go_applier_20261003/d0a_adapter_notes.md)). I integrated and verified it.
- Registration through the `qdrant` config section, `DOC_ENGINE`, the config export and
  `global.go`.
- The fork's lexical-migration write fence (`forkindex.TextWriteFence`).
- The fork profile tables, with their create, delete and user-delete paths.

**Review** (gpt-6.1-sol, [review](go_applier_20261003/review_gate_d0_diff.md), ship with fixes).
All six findings were verified and fixed:
- **High:** on qdrant, admin user delete removed storage and then failed on a whole-tenant drop,
  so every retry stopped at the same point. Fix: per-dataset drops, and memories are refused before
  anything is removed. Both pins were mutation-checked.
- **Medium:** the chunk API's `{id, doc_id}` delete was refused. It is now native and pinned on the
  wire and live.
- **Medium:** the live test had no endpoint or prefix guard. It now uses the conformance guard and
  skips when unset.
- **Low:** integers beyond 2^53 were rounded on read. They now stay exact, pinned and
  mutation-checked.
- **Low:** connector rebuild left document configs behind. It now removes them.
- **Docs:** the departures from plan v3.1 are recorded in the ledger.

**Evidence.**
- [Builder race run](go_applier_20261003/gate-d0-builder-race-tests.log): 48 packages ok over
  engine, dao, server, admin, service, ingestion and tools.
- [Live run](go_applier_20261003/d0-docengine-live.log) against `qdrant-go` in throwaway
  conformance collections, which it removes.
- Mutation checks:
  - 20 in the adapter;
  - 2 in the fence (phase and duplicate rows);
  - 1 for the profile on create;
  - 2 for user delete;
  - 1 for exact large integers.
- Production containers were unchanged, and only the Gate C+B trial collection remains in
  `qdrant-go`.
- Also fixed: a `gofmt` defect in `internal/visioncanonical/validate_test.go` from my own commit
  `0e60e8e7d` (whitespace only).

## Gate D2/D3 and DR — fork-profile dispatch, ranges and the lab runtime (2026-10-05)

Invariants: L4 (rewritten), L19–L23.

**Built.**
- `internal/visioncanonical`: one bounded process runner and strict plan and index callers.
- `internal/ingestion/forkrun`: runner, process sidecar with a loopback gateway, store, purge and
  lease.
- The selector in `defaultRunDocumentTask`.
- The sidecar's plan mode `fork-plan.v1`: the vendored `queue_tasks` with recording adapters. A
  subagent wrote it; it is reviewed and verified.
- The `fork_object_inventory` table.
- The `fork_sidecar` config section.
- The old `ApplyForkCanonical` row-write path is deleted.

**Reviews** (gpt-6.1-sol):
- [Diff review](go_applier_20261003/review_gate_d3_diff.md): ship with fixes, 8 findings, all fixed
  and pinned:
  - availability read per range;
  - collection-lock contention waits instead of failing;
  - a lost lease is not a user stop;
  - the bound embedding id first;
  - overlapping ranges get distinct ledger ids;
  - the fork's fold direction;
  - gateway server close and read timeout;
  - zero planned ranges fail rather than finish empty.
- [Final delta review](go_applier_20261003/review_gate_d3_final.md): ship with fixes, 8 findings,
  all fixed:
  - The document status is now read live by the gateway when the fork's insert asks
    (`/document/status`), after embedding as in the fork, and inserts are validated against it.
    `doc_status` left the index request. The pin `TestDocumentStatusIsReadLiveAndGovernsInserts`
    and removing the status reader are both caught.
  - The ledger id includes the range ordinal, since ranges can repeat.
  - The sidecar's file-size limit allows a 128 MiB source to be written to `/tmp`.
  - The sidecar's documented runtime codes reach the Go error.
  - Cancellation is re-checked after validation.
  - The fold claim is qualified.
  - The lab script fails unless the run is DONE.
  - The bound embedding id is pinned.

**Lab runtime (DR).**
- `docker/Dockerfile.go-lab-app`: the sidecar base image plus the Go runtime resources.
- `docker/compose.go-app.yml`: API, ingestor and admin on the internal lab networks only, nothing
  published, read-only mounts, all capabilities dropped.
- Migrations run with the real binary.
- Bootstrap goes through the real API (`d6_lab.py`).

**Evidence.**
- [First live run](go_applier_20261003/d6-first-live-run.md), COMPLETED through the real Go server:
  3 points with exact page ranges, 2048-dimension vectors, text-lexical vectors, chunk images
  stored under their chunk ids, and document counts of 3 chunks and 303 tokens. The two root-caused
  live failures before it are recorded there.
- Go's own plan request through the real sidecar: [log](go_applier_20261003/d3-plan-live.log),
  [results](go_applier_20261003/d3-plan-results.json).
- [Builder race run](go_applier_20261003/gate-d3-builder-race-tests.log): 50 ok after all fixes. An earlier
  run's one failure was
  the pre-existing `TestNatsKVStoreTTLExpiry`, timing-dependent under full parallel load (a single
  `Get` deadline). It passes 3/3 alone. It is fixed: the poll retries a timed-out `Get` within its
  own deadline.
- Host Python 49 passed. In the lab container, 49 passed; one host-only CLI test is deselected
  there by design. Pyright 0, ruff clean.
- Mutation checks:
  - selector;
  - canvas refusal;
  - object put before inventory;
  - refusal ignored;
  - ledger deleted first;
  - `AllowedBuckets` with `FreshDocument`;
  - fold direction;
  - status read once.
- Production containers were unchanged, and production Qdrant health was 200.

**Data-store rename** (operator): `ragflow_go_lab` → `ragflow_go`, `ragflow-go-lab` → `ragflow-go`
(ledger).

## Open

- Gate D, in order:
  - D2: the selector and fail-closed admission.
  - D3: the fork's range plan and per-range execution.
  - D4: accounting.
  - D5: the run lease, purge and barrier, and every delete path.
  - DR: the lab runtime (app image with Python bundled, startup, bootstrap).
  - D6: evidence from the real server, against the operator's read-only production oracle.
- Wire the object store (`minio-go`) into the fork path; object puts arrive with the D3
  object-only applier.
- Run the fork feature parity inventory (L11).
