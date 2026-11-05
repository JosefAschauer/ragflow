# Visual-graph follow-up and `source_name`: design v1, states and variants (2026-11-05)

For D25 and D27 (`decisions.md:92,94`). Input: enumeration v2 (`vg_followup_enumeration.md`, e6af8cc86), accepted by
the operator on 2026-11-05 with review r2's recorded gaps N2, N4 and N5 (`review_vg_enumeration_r2.md`). Requirements
carried in: D27 detach, RC-113 durable "graph due", RC-114/N1 publication fence, an own lock, the importer guard (F7)
and `source_name`. This is the states/variants page. Code-level detail follows once the review accepts it.

## Hard facts (verified in this session or by the enumeration and both reviews)

- Lab: pre-P5 state (`p5/run.md`): binary `b1c433c1…`, vendor fork `22bb64331`, 0 enrichment rows, 0 `task` rows for
  TCM. `vision_sidecar/` is bind-mounted live from the main checkout. Implementation goes in a separate worktree;
  the merge is the live switch.
- TCM tenant collection: 314,126 `vg1` rows, all TCM. None has a `doc_id`. `source_id` is the only owner field in use
  (`source_doc_ids` and `doc_ids_kwd` are on 0 points). The production build took 16.5 h, about 14.7 h of it embedding
  and writing, with no LLM call.
- `EnginePurger.PurgeDocument` (`forkrun/purge.go:66`) deletes text rows by `doc_id` only (`:107-111`). Its callers are
  `Runner.Run`, `purgeForkDocument` and `Guard.Purge`; every lab purge path reaches it (CodeGraph, enumeration E2).
- Qdrant `parseChunkCondition` accepts `kb_id`, `doc_id`, `id` and `available_int` only; there is no owner-array
  update.
- `entity.Task` has no `kb_id` column. `doc_id` is `size:32, not null, index` (`entity/task.go:24`).
- Task deleters: `crud.go:559` (`id IN` index task ids), `crud.go:571` and `dao/connector.go:330` (`doc_id IN`
  documents), `dao/task.go:99`, `admin/user_delete.go:692,695` (memory ids, document ids). `PurgeDocument:136` deletes
  `task_type IN ('', artifact_enrichment)`.
- The S6 marker (`forkrun/enrichment_marker.go`) is a `task` row whose `chunk_ids = {"revision": uuid}` changes on
  every write. Every write of the marker pass is guarded by `WHERE chunk_ids = <revision read>`.
- Enrichment holds the tenant `CollectionLock` across the whole sidecar call (`enrich.go:278` to `CallEnrich:310`).
  Sidecar `BUDGETS["enrich"]` is 3 h (`canonical_bootstrap.py:219`). The CPU rlimit is wall × cores.
- `assertNoLabWork` (`labdata/importer.go:1244`) checks `ingestion_task`, `pipeline_operation_log`, `document` and
  `knowledgebase`. It does not check `task`.
- The sidecar runs with `DOCLING_OUTPUT_DIR=/tmp/docling` (`canonical_bootstrap.py`, `isolate`).
- Fork detach `detach_document_qdrant_ownership` (`document_service.py:951-1020`): it calls
  `remove_dataset_nav_doc_sync` first, then, for each of `source_doc_ids`, `source_id` and `doc_ids_kwd`, pages through
  rows with `kb_id ∧ field ∋ doc` (1,000 per page). Each row with other owners is rewritten to keep only those owners;
  each row with no other owner is deleted. A final verification query raises if any row still names the document.
  The nav step is a lock-guarded tree removal that also cascades away empty clusters (`dataset_nav.py:1106-1143`).

## 1. States (per VG-enabled dataset)

Two `task` rows per dataset, both with `doc_id = kb_id` (32 hex, unique per dataset). The fork uses the shared fake
id `graph_raptor_x`, which no `doc_id IN <documents>` deleter would ever reach.

| Row | id | task_type | Fields |
|---|---|---|---|
| due marker | `xxh64("<kb>:visual-graph-due")` | `visual_graph_due` | `chunk_ids = {"revision"}`, new on every write; `digest` = the **purge token**, new on purge writes only; `retry_count`; `progress_msg` |
| build row | `xxh64("<kb>:visual-graph")` | `visual_graph` | `chunk_ids` verdict `{due_revision, purge_token, owner}` taken at start; `progress` (0 queued, 0.01-0.99 running, 1 done, -1 failed); `retry_count`; re-armed per build (one row per dataset, the fork's `visual_graph_task_id`) |

```
            settle / purge / VG-key change (upsert: new revision; a purge also gets a new token)
                 v
 (no marker) --> DUE --gate passes, KB lease taken--> BUILDING(due_revision=R, purge_token=P)
                  ^                                     |
                  |  marker re-written during the build |-- success, marker still at R --> marker deleted, build 1
                  +-------------------------------------|-- success, marker moved past R --> build 1, marker stays DUE
                                                        |-- purge token != P at a write --> ABORTED (vg1 wiped, verified 0),
                                                        |     build -1 "superseded" (not counted as a retry), marker stays DUE
                                                        |-- failure --> retry_count+1, DUE; at MaxRetries 3: build -1,
                                                        |     marker kept with progress_msg "exhausted" and skipped until
                                                        |     its revision changes
                                                        +-- lease lost / shutdown --> no terminal write, DUE (redelivery)
```

**Gate** (the ingestor sweep, own goroutine and ticker beside the S6 marker pass, keyset cursor): the build starts
only when all of these hold:
- a marker exists and is not exhausted;
- `fork_dataset_profile.parser_config.visual_graph_enabled` is true;
- no `ingestion_task` of the dataset is in an active status;
- no enrichment row of the dataset is queued or running, and no S6 enrichment marker of the dataset is unresolved;
- the KB VG lease is free.
A marker on a dataset whose VG is off, or which no longer exists, is deleted.
The fork's gate covers only "no other doc RUNNING" plus the in-flight guard. The added enrichment condition makes
the P5 order "re-parses, then enrichment, then one build" deterministic. In the fork that order is a race (E6 Q4);
the lab picks the converged state, where the graph sees the GROUP rows.

## 2. Variants and picks

| # | Question | Pick | Rejected, and why |
|---|---|---|---|
| V1 | Granularity | Dataset-wide build. Fork code runs unmodified (`TaskHandler._run_visual_graph` → `run_visual_graph_for_kb`), with cross-document edges by default. | Per-document: not fork code. `visual_graph_scope=file` limits only similarity nomination |
| V2 | Trigger carrier | The due marker above (S6 pattern). Writers: (a) a DONE settle, written in `runForkDocument` before `completeTask`; a failed write fails the run step, so redelivery retries it and the trigger is never silently lost (RC-113); (b) every `PurgeDocument` of a VG-enabled dataset, which covers a failed or stopped tail and every delete; (c) a dataset update that changes any `visual_graph_*` key (the lab's substitute for the fork's manual `run_index`) | The fork's in-flight guard (loses triggers, RC-113); a `knowledgebase` column (needs a migrate, a shared schema, and a whole-struct writer enumeration) |
| V3 | Single flight | Kvrocks KB lease `forkvg_<kb>`, held and renewed by Go for the whole build. The fork's `_kb_build_lock` (`visual_graph.py:1760`) is replaced by name at the sidecar boundary with a stand-in that answers from Go's lease, like `GatewayLease` in enrich mode | Holding the tenant `CollectionLock` for 16 h, which would serialise every parse of the tenant (F5) |
| V4 | Tenant `CollectionLock` | Taken by Go when the gateway admits the build's **first mutation** (the fork's `vg1` delete), and held until the call ends. Every write comes last in the fork (`:2196-2259`), so this covers the write window only. The settings fence is checked right after it is taken | The whole call (F5); no lock at all (the write would race a parse's `_ensure_*` schema calls) |
| V5 | Publication fence (N1, RC-114) | The **purge token** (below) | Purges take the KB lease: a delete would wait up to the 16 h build. Filtering rows in the gateway: the fork's count verification (`:2244-2259`) then fails anyway, and the result is a mixed graph |
| V6 | D27 detach | A new Qdrant primitive `DetachDocumentOwner(ctx, index, kbID, docID)` that mirrors the fork's loop field for field: a scroll with `kb_id ∧ field ∋ doc`, `set_payload` with the remaining owners or a delete by id, and a count verification per field (L27). It is reached by type assertion, as `engineVision` is, because only a Qdrant engine holds fork rows. It runs in `PurgeDocument` after the `doc_id` text delete and before metadata, and is idempotent | Extending `DocEngine` and `parseChunkCondition` for every engine (no other engine holds owner rows) |
| V7 | Nav step of the detach | Not ported: the lab has no nav writer and 0 nav rows (E5, N2). The three-field detach removes `nav_cluster` rows that name the document through `doc_ids_kwd`. The parent-cluster cascade is a recorded gap, to be done when a nav writer is admitted | Porting the nav tree now (no reader, no writer) |
| V8 | Sidecar mode | `fork-vg.v1` (`canonical_vg.py`). Request: index mode's model slots (the dataset text embedding; the vision retrieval model when `align_k > 0` or `text_vision_budget > 0`), scope `{tenant, kb}`, `gateway_url` and `settings`. `BUDGETS["visual_graph"] = 24 h`; Go's `VisualGraphBudget = 24 h + 1 min` | Reusing `enrich` (doc-scoped, 3 h) |
| V9 | Gateway attempt kind `VisualGraph` | Admits: the reads index mode already admits (scroll, count, get), plus `points/query/batch` (read) on the dataset's vision collection and the tenant text collection; on the text collection only, a delete with exactly the filter `kb_id = kb ∧ visual_graph_kwd non-empty`; an upsert of points whose payload has `visual_graph_kwd = "vg1"`, `kb_id = kb`, no `doc_id`, field names from the E1 output list only, and `source_id` ⊆ the documents of the dataset at the snapshot. Refuses everything else, including every vision-collection write | Admitting unchecked writes (the single-applier rule) |
| V10 | Vision runtime lease | Not taken. The rule of enrichment amendment A1 applies: VG makes text encodes only (row embeddings, the 6b text→vision queries); figures are read as stored multivectors. Acceptance criterion: no image encode in the build window | Holding it for 16 h (would block every vision parse) |
| V11 | Sweep bounds | Stale-after = budget + 1 h for a running build row; `MaxRetries 3`; a lease renewal of 1 min with a 5 min TTL (L24 values) | Enrichment's 3 h bounds |
| V12 | `source_name` | Option (a): `check_source_name` admits `/`; NUL, control characters, `.`/`..` and the 255-byte limit stay. This is production parity (`naive.py:1284` keeps the full name in `docnm_kwd` and `title_tks`). Docling writes `Path(name).name` (no traversal). A same-basename collision in `/tmp/docling` exists today for any two same-named documents; `/` does not introduce it (pre-existing; INFERRED, to be traced in the implementation, not fixed here) | (b) sending a basename, which breaks parity in `docnm_kwd` and the title tokens |
| V13 | Control surface | No `run_index`, `trace_index` or `delete_index` port in this slice. The trigger substitute is V2(c). State is readable from the build row. Recorded as a decision for the operator | Porting the three endpoints (no lab UI for them) |

**The purge token (V5).** A short Kvrocks fence lock, `forkvg_fence_<kb>`, serialises two critical sections:
- **Purge.** Under the fence lock, upsert the due marker with a new revision and a new token. Release the lock, then
  run the detach (V6).
- **Gateway, for every build mutation.** Under the fence lock, read the marker and compare its token to the build's
  snapshot token P. If they match, forward the request and then release the lock. If they do not, or the marker is
  missing (dataset deleted), refuse.

The order follows: a batch forwarded before the token moved is seen by that purge's detach. Every later batch is
refused. A refusal before any mutation went through (the purge landed during the 14 h compute) leaves the old graph,
already detached by the purge. A refusal after the first mutation makes Go run the abort itself: under the
`CollectionLock`, delete the dataset's `vg1` rows and verify a count of 0, so the dataset never holds a mixed graph,
in line with the fork's own invariant (`:2214-2215`). Dataset delete removes the marker in its transaction, so an
in-flight build is refused at its next write. The forked `run_visual_graph_for_kb` then fails on the refusal, which is
the expected path. Livelock risk: a dataset purged at least once in every 16 h window never finishes a build. That is
bounded by operator activity, and the gate's "no active parse" condition makes it unlikely; recorded, not designed
around.

**Carrier reach (S6 table, re-run for `doc_id = kb_id`).**

| Site | Reaches the VG rows? | Change |
|---|---|---|
| `SQLStore.Ledger`, `forkPurgeCandidates` (`task_type = ''`), enrichment supersede and sweep (`= artifact_enrichment`), S6 `DueMarkers` (`= …_backfill`) | no (type filter) | none |
| `PurgeDocument:136` (`doc_id = <doc>`) | no (`doc_id` is the kb) | none (a purge writes the marker; it never deletes it) |
| `crud.go:571`, `connector.go:330`, `dao/task.go:99`, `user_delete.go:695` (`doc_id IN <documents>`) | no | **dataset delete** (`crud.go` transaction) and **admin user delete** also delete `doc_id IN <kb ids> AND task_type IN (visual_graph, visual_graph_due)`; otherwise the rows outlive their dataset |
| `crud.go:559`, `user_delete.go:692` (`id IN …`) | no | none |
| `assertNoLabWork` | no today | add `task` with `doc_id IN <kbs> OR doc_id IN <docs>`, so a VG row or any other lab ledger row refuses rollback (F7) |

## 3. Pins (input shape × code path, one per cell; each mutation-tested)

| # | Shape | Path | Expect |
|---|---|---|---|
| P1 | Row owned only by doc A, one per field (`source_id`, `source_doc_ids`, `doc_ids_kwd`) | `PurgeDocument(A)` | deleted; verification count 0 |
| P2 | Shared row (`source_id = [A, B]`) | `PurgeDocument(A)` | rewritten to `[B]` |
| P3 | Owner rows in another dataset naming A | same | untouched (kb filter) |
| P4 | Dataset delete with VG rows | `deleteDataset` | 0 `vg1` rows; marker and build row gone |
| P5 | Admin user delete | `deleteExternalData` | the dataset-level rows gone |
| P6 | DONE settle, VG on / off | `runForkDocument` | marker written / not written; a failed write fails the step |
| P7 | Failed tail (last document fails) | sweep purge | marker written (RC-113) |
| P8 | Settle during a build | gate + build end | marker survives (revision moved); a second build follows |
| P9 | Purge during compute | gateway first mutation | refused; old graph intact minus the detached rows; build "superseded" |
| P10 | Purge between two insert batches | gateway | later batch refused; abort wipes `vg1` and verifies 0; no row names A |
| P11 | Gate: an active parse, a queued enrichment row, an unresolved S6 marker, the lease held | sweep | no build; the marker stays |
| P12 | VG off, or the dataset gone | sweep | marker deleted |
| P13 | Gateway: a vision write, a `doc_id` on a VG row, a foreign `kb_id`, a non-`vg1` delete filter, `source_id` outside the dataset | gateway | each refused |
| P14 | Rollback with a VG ledger row | `assertNoLabWork` | refused |
| P15 | `"a/b.pdf"` / `"a\x00b"` / `".."` / 256-byte name | `check_source_name` | admitted / refused / refused / refused |
| P16 | KB `visual_graph_enabled` | `admission()` | admitted (the refusal is removed); the integration pin `admit_integration_test.go:82-110` is updated |

Sample-refusal Go tests move to a stage that stays refused (`raptor`): the E4 list plus N4
(`chunk_reparse_test.go:172,234`). Contract and invariant text moves with them: `CANONICAL.md:314` (stale `:1654`),
`go_lab_rebase_prompt.md:1144,1300,1477,1743,2116`, and the stale comment at `purge.go:32-37`.

## 4. Acceptance (after deploy, before P5)

- Run one TCM build from the copied state (its first act replaces the 314,126 copied rows).
- Record the wall time per phase, the `CollectionLock` hold time (the V4 claim), the image-encode count (V10, expect 0)
  and the final row counts against production's 317,399.
- Then re-run P5 from A0 (handover R66 item 2).

## 5. Open for the reviewer / operator

1. V2(a): should a failed due-marker write fail the settle step (the pick), or only be logged with the enrichment
   create? Losing it silently is RC-113.
2. V13: confirm there is no manual control surface in this slice.
3. The livelock in V5 is recorded and not designed around.

Recorded gaps carried, not reopened: N2 (GraphRAG and nav owner rows absent from the owner table; the detach is keyed
by field), N4 (folded into §3), N5 (all `clearParseResults` entry points converge on `PurgeDocument`; the P1/P2 pins sit
at `PurgeDocument`).

## Impact checked

CodeGraph CLI (`codegraph callers`, this session, HEAD 426351676):
- `PurgeDocument` → `Runner.Run`, `Guard.Purge`, `purgeForkDocument`, plus tests.
- `deleteDatasetEngineData` → `deleteDataset` (`crud.go:545`).
- `assertNoLabWork` → `rollback`.
- `check_source_name` → `check_document`, `read_source`.
- `createEnrichmentRow` → `runForkDocument` (`fork_document.go:236`).
- `startForkPurgeSweep` → `start` (`ingestion_service.go:282`).

The `task` deleters were found with grep for `Delete(&entity.Task` and `removeIDs` (listed in the hard facts).
The `Guard.Purge` caller set (7 sites) and the method-value sites behind `clearParseResults` come from review r2,
which checked them with Serena. They were not re-run here. Before the code step, the implementer re-runs Serena
`find_referencing_symbols` on `PurgeDocument`, `Guard.Purge` and the `task` deleters.
