# Design: the enrichment object-count bound and the source-size bound (P5, 2026-11-08)

Enumerations: `p5_enum_object_bound.md`, `p5_enum_source_bound.md` (both 2026-11-08). The P5 TCM parse is running on
the live-mounted main checkout; this work is on `lab/p5-bounds` and merges and deploys after the parse drains.

## Hard facts

- Enrichment sends the document's whole object inventory as an allow-list (`forkrun/enrich.go:162`). It reads only the
  crops of candidate and group members. TCM documents have 2,997-19,162 objects; the 2048 count bound refuses them at
  three places: `forkrun/enrich.go:239` (pre-check), `visioncanonical/enrich.go:157`, `canonical_enrich.py:89`.
- The enrich request is also bounded by bytes: `maxRequest` = `MAX_INPUT` = 187,345,580 on both sides. A key pair
  is about 80-100 bytes as JSON, so 19k keys are about 2 MB.
- Parse and index keep their count bound per range. It bounds `ObjectCapture` (objects held in memory and returned in
  the 64 MiB result) and the index request.
- Production's enrichment has no object-count bound (`artifact_enrichment.py:1173-1217`).
- Production's source limit is `MAX_CONTENT_LENGTH=1000000000`; the lab hard-codes 128 MiB in ten places
  (`p5_enum_source_bound.md` "Open questions" 1). A vision range call carries the whole source base64 in its request,
  for every range (`runner.go:254-264`, the index request), so a large source costs its copies on every call.
- Parse-side aggregate bytes: Go `MaxTotalObjectBytes` 64 MiB, Python 32 MiB (`canonical.py:249`). The objects travel
  base64 inside the 64 MiB result (`canonical.py:376, 392`), so the Python bound always fires first and the Go one is
  never the binding bound. No effect; recorded, not changed.

## U1: enrich mode has no object-count bound (implement now)

- Job: delete the count bound from enrich mode only. Remove the pre-check (`forkrun/enrich.go:239-242`), the
  `len(r.ObjectKeys) > l.MaxObjects` term of `visioncanonical/enrich.go:157`, and the `len(keys) > MAX_OBJECTS` term
  of `canonical_enrich.py:89`, and the `MAX_OBJECTS` import it leaves unused (`canonical_enrich.py:13`, review F6).
  The request byte bound (both sides) stays the bound on the list.
- Unchanged: parse and index count bounds; per-object 32 MiB; the allow-list checks (foreign bucket, repeated key,
  malformed, nil).
- Pins: `TestProcessSidecarEnrichNamesTheObjectBound` is replaced by a pin that an enrich request with
  `MaxObjects+1` keys passes the Go pre-check and the Go validator, and one sidecar pin that `read_enrich_request`
  accepts `MAX_OBJECTS+1` keys. A request over `MAX_INPUT` is still refused (existing `test_canonical_enrich.py:174-180`).
  Index keeps its `MaxObjects+1` refusal pins (`index_test.go:238-240`, `test_canonical_index_vision.py:115`).
- Docs: `CANONICAL.md:341`, the `design.md:897` row (the count is no longer a setup failure).
- Failure state: a request over the byte bound is refused by `CallEnrich`'s marshal-size check
  (`visioncanonical/enrich.go:131-135`), after the Qdrant reads, the exclusive tenant lock and the gateway listener
  (`forkrun/enrich.go:250-305`), not before any work (review F7). At about 2 MB against 187 MB it does not fire on
  any known document.

## Review (sol, 2026-11-08, `review_bounds_design.md` in the session scratchpad)

U1 SHIP with F6 and F7 folded in (above). Object enumeration SHIP. U2 and the source enumeration BLOCK:
- F1: nothing keeps large sources one at a time. `Run` holds the source and its base64 for the whole task
  (`runner.go:254-264`); plan and canonical calls take no lease (`sidecar.go:159-165`); plan also runs from the
  enrichment-marker goroutine outside the 5 workers (`service/fork_enrichment.go:223`). The measurement of one large
  document alone cannot prove "fits beside four ordinary ones"; the planned re-admission of all four large PDFs
  contradicts it.
- F2: no `memory.peak` on kernel 5.15. Poll the ingestor cgroup's `memory.current` (about every 200 ms) and read each
  sidecar's `VmHWM` before it exits.
- F3: the ingestor's only scratch space is the 1 GiB `/tmp` tmpfs (`compose.go-app.yml:17-18`), shared by every
  worker and counted against the 20 GiB limit. RLIMIT_FSIZE at 4x512 MiB exceeds it. Whether the TCM parse writes the
  source to `/tmp/docling` (`canonical_bootstrap.py:303`) is not established.
- F4: `ChatModel.InputLimit = maxIndexRequest` (`runner.go:638`, `forkrun/enrich.go:194`) bounds the LLM-cache body
  read (`llmcache.go:154-168`); it follows the value.
- F5: the "128 MiB" comments (`forkrun/sidecar.go:28-29`, `canonical.py:18`) change with the value.

U2 goes back to design after the parse drains: the decision is between an admission gate for large sources (one at a
time, including plan) and measuring k concurrent large documents, plus the tmpfs size. Operator decision.

## U2: source bound (BLOCKED; superseded by the review above)

- Job: one value on both sides. Every derived cap follows it by formula (`maxRequest`, `maxIndexRequest`,
  `MAX_INPUT`, `INDEX_MAX_INPUT`, the stdin read, `DOC_MAXIMUM_SIZE`, RLIMIT_FSIZE = 4x). The Go upload default
  `DefaultMaxDocumentUploadBytes` is not changed: the TCM documents are already stored. A new pin ties Go `maxSource`
  to Python `MAX_SOURCE` (the shared-golden pattern of the existing `INDEX_MAX_INPUT` pin).
- Value: the smallest power-of-two MiB above the largest stored TCM source (270,257,515 bytes): 512 MiB. Not
  production's 1e9: each range call holds about 5x the source in Go and 5-7x in the worker (INFERRED,
  `p5_enum_source_bound.md` "Peak memory").
- Measurement before the value is committed (after the parse drains, ingestor otherwise idle): re-admit the
  270 MB PDF alone and read the ingestor's peak memory (cgroup `memory.peak`) and the worker's peak RSS for one
  parse range and one index range. Claim: at 512 MiB, one large-source call fits beside four ordinary ones within
  the 20 GiB limit. If the measured peak breaks that, the value stays and the design goes back for a decision
  (fewer workers or source streaming); no partial raise.
- Failure state: a source over the new bound is refused at admission as today, with the new number.

## Verification

- U1: `bash build.sh --test ./internal/ingestion/forkrun/... ./internal/visioncanonical/...`; the lab-runtime
  modules `test_canonical_enrich`, `test_canonical_index_vision`; mutation: restore each removed term once (the new
  pin must fail).
- U2: the measurement record, the equality pin, the derived-cap pins updated, the same test sets plus
  `test_canonical`, `test_canonical_query` (RLIMIT_FSIZE).
- After deploy: enrichment of `0870d1fe` (19,162 objects) gets past setup; re-admission of the four large PDFs.
