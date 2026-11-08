# Enumeration: the fork object-count bound (P5, 2026-11-08)

Enumeration only (no design). Read-only sweep of `lab/p5-bounds` by the explorer agent, saved by the main agent.
Marked INFERRED where read from code shape rather than run.

Context: artifact enrichment refuses TCM documents with 2,997, 8,047, 8,410, 14,925 and 19,162 inventoried objects
("over the sidecar request's bound of 2048", `artifact_enrichment/p5/run2/run.md:72-73, 91-93`). Parse and index of
the same documents succeed.

## Impact checked

- CodeGraph does not resolve the Go struct field `MaxObjects`; the Go side was swept by grep.
- `codegraph callers MAX_OBJECTS`: `canonical.py:25`; importers `canonical_enrich.py:13`, `canonical_index.py:21`;
  used in `ObjectCapture.put` (`canonical.py:249`).
- `SidecarLimits` ← `IndexLimits` (`sidecar.go:60`), `ProcessLimits` (`:67-68`), `recordedForkResult`
  (`service/fork_redelivery_test.go:146`).
- `RecordObject` (inventory writer) ← `store.go:73`, `runner.go:404` (canonicalRange), `runner.go:659`
  (visionAttempt), `enrich.go:187` (Enrich); plus `labdata/importer.go:742`.
- `ObjectInventory` (reader) ← `enrich.go:143` (the only production caller), `store.go:134`.
- Not completed: `callers validEnrichRequest`; Serena not run.

## Definitions, enforcement, pins

A range is one parse or index call; doc is the whole document's inventory.

| Bound | Go | Python | Mode | Scope | Pin |
|---|---|---|---|---|---|
| Count 2048 | `forkrun/sidecar.go:53`; `validate.go:205` | `canonical.py:25`; `:249` | parse | range | `test_canonical.py:1052-1054`; `validate_test.go:291` |
| Count 2048 | `visioncanonical/index.go:221` | `canonical_index.py:165` | index | range | `index_test.go:238-240`; `test_canonical_index_vision.py:115` |
| Count 2048 | `forkrun/enrich.go:239` (pre-check); `visioncanonical/enrich.go:157` | `canonical_enrich.py:89` | enrich | **doc** | `forkrun/enrich_test.go:518-533` only; no visioncanonical or sidecar pin |
| Per-object bytes 32 MiB | `forkindex/visiongateway.go:20` | `canonical.py:24 MAX_OBJECT_BYTES` | all | object | `visiongateway_test.go:798, 906`; `test_canonical_enrich.py:756`; `test_canonical_index_vision.py:280, 337` |
| Aggregate bytes | `sidecar.go:53 MaxTotalObjectBytes` 64 MiB; `validate.go:225` | `canonical.py:249` uses `MAX_OBJECT_BYTES` (32 MiB) as the aggregate | parse | range | `validate_test.go:293`; `test_canonical.py:1053` |
| Request bytes | `maxRequest` 187,345,580 | `MAX_INPUT` same | enrich | request | `read_enrich_request` |

The enrich request is about 2 MB at 19k keys (INFERRED, 80-100 bytes per key), far under the request cap: the count
is the binding bound.

## How enrichment builds its object list

| Step | Where |
|---|---|
| Inventory read, `WHERE doc_id=? ORDER BY bucket, object_key` | `runner.go:141`; `store.go:134-143` |
| Cross-bucket check | `enrich.go:145-149` |
| Request field `ObjectKeys: inventory` | `enrich.go:162` |
| Attempt allow-list (no count bound) | `enrich.go:171`; `forkindex/gateway.go:299-301` |
| Sidecar allow-list | `canonical_enrich.py:538`; `EnrichStorage.get` `:541-544`; `obj_exist` `:546-549` |

- An object is one crop per chunk (`chunk_service.py:266`, `objname = d["id"]`) plus display panels
  (`chunk_service.py:273`; group panels `artifact_enrichment.py:1515` in production), not one per page.
- The run reads only crops of candidate and group members; the allow-list is a superset of what it reads.
- Splitting today is not possible without new persisted state: grouping runs over the whole ordered chunk list
  (`canonical_enrich.py:704-709`) and the document stamp is written only at full completion (`:670-678`). INFERRED.

## State that survives a call

| State | Where | Lifetime |
|---|---|---|
| Enrichment row | `enrich.go:148-149` | row |
| Decision store (`fork_enrichment_decision`) | `artifact_enrichment.py:1100-1109`; design.md:454-463 | across runs; purged with the doc |
| Version stamp, on done only | `canonical_enrich.py:670-675` | doc |
| `retry_count` (max 3) | design.md:496-499 | row |
| `VLMCallCap` counter | `canonical_enrich.py:493-527` | per run |
| Panel objects + inventory rows | `canonical_enrich.py:551-561`; `enrich.go:187` | persist; inventory grows |

## Production (read-only)

- `artifact_enrichment.py:1173-1217`: candidate loop, direct storage get/exists; no object-count or byte bound, no
  batch. Group panels have "No fixed panel cap" (`:1474`).
- Call cap `ARTIFACT_ENRICHMENT_VLM_CALL_CAP`, default 0 = unbounded (`common/constants.py:273`,
  `artifact_enrichment.py:1186` `if cap and`).

## Open questions

1. The needed-set size per document (dry-run stats count candidates, not crops).
2. Does re-enrichment inflate the inventory with unreferenced panels (design.md:485-490)?
3. Do lab-data-imported rows (`importer.go:742`) inflate the counts?
4. The count refusal is pinned `EnrichmentRetryable` (`forkrun/enrich_test.go:518-533`). Checked by the main
   agent: design.md:897 records exactly that ("deterministic setup failures ... are classified retryable", S4
   deviation 9). Consistent, not a contradiction.
5. Aggregate object bytes on parse: Go 64 MiB, Python 32 MiB (one constant name for two bounds).
6. Lab VLM call cap 0 refuses every call (`canonical_enrich.py:510`); production's 0 is unbounded. Checked by the main
   agent: deliberate (`fork_sidecar_config.go:29-32`, "until the operator raises it"); A3 raises it. Not a defect.
