# Visual-graph follow-up and `source_name`: design v2, states and variants (2026-11-05)

**Changelog.** v1 `cfe7a0ef0`. v2 folds review r1 (`review_vg_design_r1.md`, codex gpt-6-astra, NEEDS FIXES). Each
finding was re-checked against the code at the cited lines:
- F1, M2: a per-dataset purge lock serialises purges, and a build snapshot never falls inside a purge.
- F2: "due" is derived from completed parses; the settle marker is no longer load-bearing.
- F3, F4, F5, M9: V9 is rebuilt from what the fork actually sends.
- M1: the tenant lock is taken in the lease stand-in with its own wait.
- M3: the token moves on every purge of a dataset with a fork profile.
- M4: dataset delete gets an explicit `vg1` delete.
- M5: the stand-in's surface is specified.
- M6, M7, M8, M10: corrected or specified.

**v3** (after review r2, `review_vg_design_r2.md`, NEEDS FIXES, cap reached; the main agent verified every finding
at the cited lines). v3's fixes have **not been reviewed**; the operator decides between merging with them as recorded
gaps and another round. The fixes are listed in §6, which overrides §1 to §3 wherever they conflict.

**v4** (after review r3, operator-authorised, NEEDS FIXES): §7. Its amendments are unreviewed and override §6.

**v5** (after review r4, NEEDS FIXES): §8, overrides §7. **v6** (after review r5, NEEDS FIXES): §9, unreviewed,
overrides §8.
**v7** (operator choice A after review r6): §10 replaces the purge-lock rule with the token fence; unreviewed.

For D25 and D27 (`decisions.md:92,94`). Input: enumeration v2 (`vg_followup_enumeration.md`, e6af8cc86), accepted by
the operator on 2026-11-05 with review r2's recorded gaps N2, N4 and N5 (`review_vg_enumeration_r2.md`). Requirements
carried in: D27 detach, RC-113 durable "graph due", RC-114/N1 publication fence, an own lock, the importer guard (F7)
and `source_name`. Code-level detail follows once the review accepts this page.

## Hard facts (verified in this session, by the enumeration or by review r1)

- Lab: pre-P5 state (`p5/run.md`): binary `b1c433c1…`, vendor fork `22bb64331`, 0 enrichment rows, 0 `task` rows for
  TCM. `vision_sidecar/` is bind-mounted live from the main checkout. Implementation goes in a separate worktree;
  the merge is the live switch.
- TCM tenant collection: 314,126 `vg1` rows, none with a `doc_id`, `source_id` the only owner field in use.
  Production's build took 16.5 h, with no LLM call.
- `PurgeDocument` (`forkrun/purge.go:66`) runs these steps in order:
  1. object removal (`:100-104`);
  2. text rows deleted by `doc_id` (`:107-111`);
  3. vision points deleted (`:113-116`);
  4. metadata (`:118-126`);
  5. the ledger transaction (`:130-137`).
  Every lab purge path reaches it.
- Each purge holds only its document's lease `forkrun_<doc>` (`purge.go:282-296`). Nothing serialises purges of two
  documents in one dataset (r1 F1).
- Qdrant `parseChunkCondition` accepts `kb_id`, `doc_id`, `id` and `available_int` only.
- `entity.Task` has no `kb_id` column; `doc_id` is `size:32`.
- `ingestion_task` has `dataset_id`, `status` and `BaseModel` update_time, with an index on `(dataset_id, status)`.
- `runTask` sends any `runDocumentTask` error to `markFailed` and acks the message. Only a lost lease or a shutdown
  leaves the message for redelivery (`ingestion_service.go:930-964`). `completeTask` is called from `runTask` (`:967`).
- `Runner.Run` purges only when prior ledger rows exist (`runner.go:293-300`). A fresh upload never purges.
- The sidecar's Qdrant client has a 60 s timeout per request (`canonical_index.py:595-598`).
- `CollectionLock` waits up to `IndexBudget` (3 h 1 min, `fork_document.go:98-101`, `sidecar.go:43`). Index and
  enrichment calls hold it for the whole call (`enrich.go:278→310`).
- The fork's writes, as sent:
  - **Delete.** `delete(condition)` scrolls the matching rows, then sends `points/delete {"points": [ids]}` in batches,
    with no filter (`qdrant_conn.py:1873-1893`). The gateway's `checkDelete` admits only ids written by the same
    attempt (`gateway.go:1037-1056`).
  - **Insert.** `insert` first calls `_ensure_sparse_schema` and `_ensure_text_indexes` (`qdrant_conn.py:1684-1688`).
    `_make_point` copies the whole row into the payload (`:935-941`), so figure rows also carry `title_tks` and `id`
    (`visual_graph.py:1399-1405`). Inserts use `wait=True` (`:1712`).
- The fork's build lease is `RedisDistributedLock("visual_graph_build:{kb}", timeout=…, blocking_timeout=0)`.
  - It is imported inside the function from `rag.utils.redis_conn` (`visual_graph.py:1774-1781`).
  - The fork calls `acquire()`, `lock.lock.extend(ttl, replace_ttl=True)`, `lock.lock.owned()` and `release()`
    (`:1709,1800`).
  - It is taken after computation, around the write window (enumeration E1).
- `_load_vision_points` tries `ragflow_<tenant>_<kb>_vision`, then the legacy `ragflow_<tenant>_vision`
  (`visual_graph.py:1921-1925`). The gateway admits only the attempt's collections (`gateway.go:725-736`).
- `deleteDatasetEngineData` deletes by `doc_id` only (`crud.go:905`). It is skipped when the dataset has no documents
  (`crud.go:543`).
- Task deleters:
  - `crud.go:559` and `user_delete.go:692` delete by `id IN`;
  - `crud.go:571`, `connector.go:330`, `dao/task.go:99` and `user_delete.go:695` delete by `doc_id IN <documents>`;
  - `PurgeDocument:136` deletes `task_type IN ('', artifact_enrichment)`.
- The S6 marker (`forkrun/enrichment_marker.go`): `chunk_ids = {"revision"}`, and every write is guarded by
  `WHERE chunk_ids = <revision read>`.
- `assertNoLabWork` (`labdata/importer.go:1244`) does not check `task`.
- The fork detach (`document_service.py:951-1020`) is read-modify-write per row. The fork has the same lost-update
  race as F1 (pre-existing).

## 1. States (per dataset with the visual graph on)

Two `task` rows per dataset, both with `doc_id = kb_id`. The fork's shared fake id `graph_raptor_x` is not used.

| Row | id | task_type | Fields |
|---|---|---|---|
| due marker | `xxh64("<kb>:visual-graph-due")` | `visual_graph_due` | `chunk_ids = {"revision"}`, new on every write; `digest` = the **purge token**, new on every purge; `retry_count`; `progress_msg` |
| build row | `xxh64("<kb>:visual-graph")` | `visual_graph` | `chunk_ids` verdict `{due_revision, purge_token, snapshot_ms, owner}`; `progress` (0, 0.01-0.99, 1, -1); `retry_count`; re-armed per build (the fork's `visual_graph_task_id`) |

**Due** (derived, so it cannot be lost: RC-113, r1 F2) means the marker exists, **or** the dataset has a `COMPLETED`
`ingestion_task` whose `update_time` is later than the last build row's `snapshot_ms`. The writers of the marker:
- (b) every `PurgeDocument` of a dataset with a fork profile, whatever the VG flag (r1 M3);
- (c) a dataset update that changes a `visual_graph_*` key.
The settle write V2(a) of v1 is dropped: a completed parse needs no marker, because the reconciliation finds it, and a
failed tail always goes through the sweep purge, which is (b). The first sweep after deploy finds TCM due, because no
build row exists yet. That build is the §4 acceptance build, triggered by the deploy, and this is stated here so it
is no surprise.

```
 settle (derived) / purge (marker, new token) / VG-key change (marker)
        v
   DUE --gate passes; snapshot under the purge lock--> COMPUTING(token P, snapshot_ms S)
    ^                                                    | stand-in acquire(): Go takes CollectionLock (wait ≤ IndexBudget)
    |                                                    v
    |                                               WRITING (fence-checked mutations)
    |   success, token still P, no completion after S ------> build 1; marker deleted iff revision unchanged
    |   success, but due again (marker moved, or a completion after S) --> build 1, still DUE
    +-- token moved at a mutation, or dataset gone ---------> refused. Mutations before it: Go wipes vg1 and verifies 0;
    |                                                          none: the old graph stays. Build -1 "superseded", not a retry
    +-- other failure ------------------------------------> same wipe rule (r1 M7: never a partial graph); retry+1;
    |                                                          at MaxRetries 3 the marker is "exhausted" until its revision moves
    +-- lease lost / shutdown -----------------------------> no terminal write, no wipe (another holder may be writing);
                                                               partial graph possible until the next build (pre-existing in the fork)
 VG turned off: no new build. A running build finishes (the flag is read at the gate only). Rows stay, as in the
 fork, and the query reader is gated by the flag. Turning VG on again writes the marker (c). The sweep deletes the
 marker of a VG-off dataset only while the KB lease is free.
```

**Gate** (the ingestor sweep, own goroutine and ticker, keyset cursor over datasets with a fork profile). A build
starts only when all of these hold:
- the dataset is due;
- `visual_graph_enabled` is true;
- no `ingestion_task` of the dataset is active;
- no enrichment row of the dataset is queued or running, and no S6 marker of the dataset is unresolved;
- the KB lease `forkvg_<kb>` is taken.
Then, under the purge lock (try-acquire; when it is held, release the KB lease and stay DUE), read the token and
`snapshot_ms` and write the build row. The added enrichment condition makes the P5 order deterministic: re-parses,
then enrichment, then one build.

## 2. Variants and picks

| # | Question | Pick | Rejected, and why |
|---|---|---|---|
| V1 | Granularity | Dataset-wide build: the fork's `TaskHandler._run_visual_graph` → `run_visual_graph_for_kb`, unmodified | Per-document (not fork code) |
| V2 | Trigger | "Due" derived from completed parses, plus the marker (§1) | A marker write at settle that fails the step: a failed task is acked, not redelivered, and the sweep then purges good output (r1 F2) |
| V3 | Single flight and the fork's lease | Go holds the KB lease `forkvg_<kb>` for the whole build. The sidecar boundary replaces `rag.utils.redis_conn.RedisDistributedLock` with a stand-in, accepted only for the key `visual_graph_build:{kb}` of the request's kb. Its surface is `acquire()`, `release()`, `.lock.extend(ttl, replace_ttl=True)` and `.lock.owned()`, each a call to a gateway lease route answered from Go's lease context (r1 M5). Its HTTP client has its own timeout, longer than the 60 s Qdrant client | Holding the tenant `CollectionLock` for the build (F5 of the enumeration) |
| V4 | Tenant `CollectionLock` | Taken by Go inside the stand-in's `acquire()`, with a wait of up to `IndexBudget`; the computed result is not thrown away because another dataset of the tenant is parsing. Released at `release()` or at the call's end. The settings fence is checked right after it is taken. It covers the write window: the delete, the schema calls (F5) and the inserts. **Bound claimed: ≤ 1 h for TCM** (about 5,000 batches of 64; embedding runs before `acquire()`, enumeration E1). §4 checks the claim; an overrun is a finding, not a recalibration. On an `acquire()` timeout the fork raises, and the build is -1 "contended", DUE, not a retry | Taking it on the first mutation inside a Qdrant request: the 60 s client timeout fires first (r1 M1) |
| V5 | Publication fence | Purge lock + purge token, specified below | Purges take the KB lease (a delete would wait 16 h); filtering rows in the gateway (the fork's count check fails, and the graph is mixed) |
| V6 | D27 detach | New Qdrant primitive `DetachDocumentOwner(ctx, index, kbID, docID)`, mirroring the fork field for field: a scroll of `kb_id ∧ field ∋ doc` (1,000 per page), then `set_payload` of the remaining owners or a delete by id, then a count verification per field (L27). Reached by type assertion, as `engineVision` is. It runs inside the purge lock, so the read-modify-write cannot lose an update (r1 F1; the fork's race stays recorded as pre-existing) | Extending `DocEngine` for every engine (no other engine holds owner rows) |
| V7 | Nav step | Not ported. The lab has no nav writer and 0 nav rows. The detach removes `doc_ids_kwd` rows; the parent-cluster cascade is a recorded gap (N2) | Porting the nav tree now |
| V8 | Sidecar mode | `fork-vg.v1` (`canonical_vg.py`). Request: the model slots of index mode (the text embedding; the vision retrieval model when `align_k > 0` or `text_vision_budget > 0`), scope `{tenant, kb}`, `gateway_url`, `settings`. `BUDGETS["visual_graph"] = 24 h`, which includes the V4 wait; Go's `VisualGraphBudget = 24 h + 1 min` | Reusing `enrich` (doc-scoped, 3 h) |
| V9 | Gateway attempt kind `VisualGraph` | Reads: the reads of index mode on the tenant text collection, the per-KB and the legacy vision collections (r1 M9; the implementer first checks where TCM's points live), and `points/query/batch` on those collections. Schema: the checked schema routes of index mode, unchanged (r1 F5). **Delete**: `points/delete {"points": ids}` only. Each batch's ids are retrieved first, and every one must be a row with `kb_id = kb` and `visual_graph_kwd == "vg1"` (r1 F3: the fork matches the value, not "non-empty"). **Upsert**: every point needs `kb_id = kb`, `visual_graph_kwd == "vg1"`, no `doc_id`, `source_id` ⊆ the documents of the dataset, and a field set equal to one of the per-family golden field sets. The goldens are captured from `_build_rows` → `_make_point` in the lab image, per family: figure, text and cluster entities, and each relation type (r1 F4). Every vision-collection write is refused | Hand-listed fields from copied rows (r1 F4) |
| V10 | Vision runtime lease | Not taken (enrichment amendment A1: text encodes only). Acceptance: no image encode in the window | Holding it for 16 h |
| V11 | Sweep bounds | Stale-after = budget + 1 h; `MaxRetries 3`; the L24 renewal (1 min, 5 min TTL) | The enrichment bounds (3 h) |
| V12 | `source_name` | `check_source_name` admits `/`; `\`, NUL, control characters, `.`/`..` and the 255-byte limit stay refused. `\` stays because no lab or production name was seen with it (r1 M8). Production parity: `naive.py:1284` writes the full name to `docnm_kwd`/`title_tks`; Docling writes `Path(name).name`. A same-basename collision in `/tmp/docling` exists today for any two same-named documents (pre-existing; INFERRED, traced in the implementation) | Sending a basename (a parity break) |
| V13 | Control surface | No port of `run_index`, `trace_index` or `delete_index`; the trigger is V2(c), the state lives in the build row. For the operator to confirm | The three endpoints |

**V5 fence.** Two locks, both Kvrocks, both keyed by the dataset. The lock order is `forkrun_<doc>` → `forkvg_purge_<kb>`
→ `forkvg_fence_<kb>`. The build holds `forkvg_<kb>` and takes the other two only briefly.

- **Purge lock** `forkvg_purge_<kb>`. `PurgeDocument` takes it after object removal (images are not build inputs) and
  holds it across these steps:
  1. a token bump (marker upsert, new revision and token, under the fence lock);
  2. the text delete;
  3. the vision delete;
  4. the D27 detach;
  5. metadata.
  Its wait is bounded (10 min); a timeout fails the purge, which the callers already retry or report. Purges of one
  dataset are therefore serial (r1 F1).
- **Build snapshot.** The token and `snapshot_ms` are read under the purge lock (try-acquire). The snapshot therefore
  lies before the bump of every purge it overlaps, or after the end of that purge's input deletes (r1 M2).
- **Fence lock** `forkvg_fence_<kb>` has a TTL of 2 min (r1 M10). Every build mutation runs under it:
  1. read the token;
  2. if it equals P and the `knowledgebase` row exists, forward the request with a deadline of 90 s, cancelled when
     the client disconnects;
  3. otherwise refuse.
  A forward that times out counts as a mutation and as a refusal.

Correctness, case by case:
- **The snapshot is before a purge's bump.** Every mutation after the bump is refused. Mutations before it landed with
  `wait=True` before the purge's detach scrolls, so the detach covers them.
- **The snapshot is after the purge.** The purged inputs were gone when the snapshot was taken, so the build never
  read them.
- **Dataset delete.** It purges every document, so the token moves. It then deletes both rows and, explicitly, the
  dataset's `kb_id ∧ vg1` rows (r1 M4). That delete also runs when the dataset has no documents, and it removes rows
  whose owners are no longer documents.

Livelock (r1 M6, corrected): a re-parse started during the build purges and aborts the build; a fresh upload does
not. The cost is one lost build per re-parse that overlaps one. This is recorded, not designed around.

**Carrier reach (`doc_id = kb_id`).** Review r1 checked the readers with Serena and found none that would read these
rows by mistake.

| Site | Reaches? | Change |
|---|---|---|
| `SQLStore.Ledger`, `forkPurgeCandidates`, enrichment supersede and sweep, S6 `DueMarkers` | no (type filter) | none |
| `PurgeDocument:136` | no | none (it writes the marker) |
| `crud.go:571`, `connector.go:330`, `dao/task.go:99`, `user_delete.go:695` | no | **dataset delete** and **admin user delete** also delete `doc_id IN <kb ids> AND task_type IN (visual_graph, visual_graph_due)` |
| `crud.go:559`, `user_delete.go:692` | no | none |
| `assertNoLabWork` | no | add `task` with `doc_id IN <kbs> OR doc_id IN <docs>` (F7) |

## 3. Pins (input shape × code path, one per cell; each mutation-tested)

| # | Shape | Path | Expect |
|---|---|---|---|
| P1 | Row owned only by A, one per owner field | `PurgeDocument(A)` | deleted; verification 0 |
| P2 | Shared row `[A, B]`, one per owner field | `PurgeDocument(A)` | rewritten to `[B]` |
| P2b | Shared row `[A, B]`, concurrent purges of A and B | two `PurgeDocument` | row gone; neither owner comes back (r1 F1) |
| P3 | An owner row naming A in another dataset | `PurgeDocument(A)` | untouched |
| P4 | Dataset delete: with documents, with no documents, with a `vg1` row whose owner is not a document | `deleteDataset` | 0 `vg1` rows; both ledger rows gone (r1 M4) |
| P5 | Admin user delete | `deleteExternalData` | the dataset-level rows gone |
| P6 | A COMPLETED parse after the last snapshot, no marker | gate | due; a build starts (r1 F2) |
| P7 | Failed tail | sweep purge | marker written, token moved |
| P8 | A parse completes during a build | build end | still DUE; a second build follows |
| P9 | Purge during the compute | first mutation | refused; old graph intact minus the detached rows; "superseded" |
| P10 | Purge between two insert batches | gateway | later batch refused; Go wipes `vg1` and verifies 0; no row names A |
| P11 | A build snapshot attempted while a purge holds the purge lock | gate | no snapshot; DUE (r1 M2) |
| P12 | A purge of a VG-off dataset with a build running | purge | token moved; the build is refused (r1 M3) |
| P13 | Gate: an active parse, a queued enrichment row, an unresolved S6 marker, the KB lease held | sweep | no build |
| P14 | VG off with the lease free / the dataset gone | sweep | marker deleted |
| P15 | Gateway: a vision write; a delete id that is not `vg1` or is in another kb; an upsert with `doc_id`, a foreign `kb_id`, `source_id` outside the dataset, or a field set outside the goldens | gateway | each refused |
| P15b | Gateway: the fork's real delete (graph populated / empty), its real upsert per family, the schema calls (existing / missing schema) | gateway | admitted (r1 F3, F4, F5) |
| P16 | Stand-in `acquire()` with `CollectionLock` held elsewhere: released within the wait / timed out | V4 | write proceeds / build "contended", DUE |
| P17 | A failure after the first mutation; a lost lease after it | build end | wiped and verified 0 / no wipe |
| P18 | Rollback with a VG ledger row | `assertNoLabWork` | refused |
| P19 | `"a/b.pdf"` / `"a\\b.pdf"` / `"a\x00b"` / `".."` / a 256-byte name | `check_source_name` | admitted / refused / refused / refused / refused |
| P20 | KB `visual_graph_enabled` | `admission()` | admitted; `admit_integration_test.go:82-110` updated |

The Go tests that use `visual_graph` as a sample refusal move to `raptor`: the E4 list plus N4
(`chunk_reparse_test.go:172,234`). The contract and invariant text that moves with this:
- `CANONICAL.md:314`, which also carries the stale `:1654`;
- `go_lab_rebase_prompt.md:1144`, `:1300`, `:1477`, `:1743` and `:2116`;
- the stale comment at `purge.go:32-37`.

## 4. Acceptance (after deploy, before P5)

The first sweep after deploy runs one TCM build from the copied state (§1). Record:
- the wall time per phase;
- the `CollectionLock` hold time, checked against the ≤ 1 h claim (V4);
- the image-encode count (V10, expect 0);
- the row counts by family, against production's 317,399.
Then re-run P5 from A0 (handover R66 item 2).

## 5. Open for the operator

1. V13: no manual control surface in this slice.
2. Deploying starts a 16 h TCM build automatically (§1). The alternative is to hold the sweep behind a flag until
   the operator starts it.
3. The livelock (V5) is recorded and not designed around.

Recorded gaps carried, not reopened: N2, N4 (folded into §3), N5. Pre-existing in the fork: the lost-update race of
the detach (F1) and the partial graph after a lost lease (M7). Both are recorded for the register.

## 6. v3 amendments (review r2; unreviewed)

| r2 | Change |
|---|---|
| R2-1 (High) | The build row holds two separate times: `built_through_ms` (the `snapshot_ms` of the last **successful** build) and the current attempt's `snapshot_ms`. **Due** = the marker exists, **or** there is a COMPLETED `ingestion_task` of the dataset with `update_time > built_through_ms` (no build row ⇒ due). The retry and exhausted state lives on the build row. After `MaxRetries`, the dataset is "exhausted" until a marker write, or a completion later than the exhausted attempt's `snapshot_ms`. A crash, lost lease, "contended" or failure after the snapshot therefore leaves the dataset due. Pin P21: crash after the snapshot ⇒ still due; exhausted ⇒ no build until new evidence |
| R2-2 (Medium) | A new writer of the marker: `RemoveIngestionTasks` (`dao/ingestion_task.go:139-149`), when it deletes a COMPLETED task of a dataset with a fork profile, writes the marker in the same transaction. Pin P22: a fresh upload completes, its task is removed before the sweep runs ⇒ the dataset is due |
| R2-3 (Medium) | A durable **purge-open** row, `task_type = visual_graph_purging`, `doc_id = <doc>`, id `xxh64("<doc>:visual-graph-purging")`. It is written with the token bump and deleted in the final ledger transaction of a successful purge only. The gate refuses a dataset while any of its documents has such a row (`doc_id IN (SELECT id FROM document WHERE kb_id = ?)`). Every document deleter already removes it, through `doc_id IN <documents>`. The purge lock is taken **before** object removal. A failed purge therefore blocks builds of its dataset until a retried purge succeeds, which the gate logs. Pin P23: the vision delete fails after the text delete ⇒ no snapshot until the purge succeeds |
| R2-4 (Low) | The stand-in's lease client timeout is `IndexBudget + 5 min`. The gateway lease handler binds the `CollectionLock` wait and hold to the request context: if the request ends before the lock is acquired, the wait is abandoned; if it ends after, the lock is released |
| R2-5 (Low) | Dataset delete, after its per-document purges: under the fence lock, bump the token (even for a dataset with no documents), then delete `kb_id ∧ vg1`, then run the transaction that removes the rows and the knowledgebase row |

Remaining risk after r2 (operator decision). Regressions if v3 is wrong:
- the five unreviewed fixes above;
- a timed-out (90 s) Qdrant write that lands after the Go wipe's `verify 0` (§4 needs runtime evidence);
- the ≤ 1 h `CollectionLock` claim (§4).

Pre-existing, for the bug register:
- the fork's detach lost-update race;
- a partial graph after a lost lease (M7);
- partially failed purges in general;
- the nav cascade gap (N2).

Recorded design costs, not defects:
- one lost build per overlapping re-parse;
- a failed purge blocks the dataset's builds (R2-3).

## 7. v4 amendments (review r3, operator-authorised third round; unreviewed)

Review r3 (`review_vg_design_r3.md`, NEEDS FIXES). The main agent re-checked R3-2 (`user_delete.go:576-586`) and R3-4
(`crud.go:500` 5-min `cleanupCtx` before `Guard.Purge:511`; API `WriteTimeout` 180 s, `server.go:447`); R3-3 follows
from §6's own wording and `net/http` request-context semantics. §7 overrides §6 and §1-§3 where they conflict.

| r3 | Change |
|---|---|
| R3-3 (High) | **R2-4 corrected.** Only the `CollectionLock` **wait** is bound to the `acquire()` request's context: if that request ends first, the wait is abandoned and nothing is held. Once acquired, the lock is held on the **build's lease context** (V3's `forkvg_<kb>`), until `release()`, the loss of that lease, or the end of the sidecar call, whichever comes first. P16 gains a cell: the lock is still held after `acquire()` has returned, and the settings fence ran under it |
| R3-2 (Medium) | Admin user delete writes the marker, in its own transaction, for every dataset that survives the delete and loses a COMPLETED `ingestion_task` (a member's parse of another user's document). The marker writer becomes one shared function in `dao` (`forkrun` imports `dao`). Both `IngestionTaskDAO.Delete` (R2-2) and admin user delete call it with their transaction. Pin P24: member U parsed V's document in a shared dataset, then U is deleted ⇒ the dataset is due |
| R3-4 (Medium) | The purge-lock wait gets its own short bound, not the 10 min of §2 V5. On the request paths (document delete, keep-file delete, `clearParseResults`, fork reset, connector, dataset delete, admin delete) the bound is **30 s**. On a timeout the purge returns a typed `ErrDatasetPurgeBusy` **before any change** (before the token bump and before the purge-open row), and the API maps it to 409 "retry". The sweep's `purgeForkDocument` and `Runner.Run` wait up to 10 min on their own contexts. The pre-existing 5-min `cleanupCtx` of dataset delete (serial purges of a large dataset can exhaust it already) is recorded, not changed here. Pin P25: purge lock held ⇒ a document delete returns 409 and changes nothing |
| R3-6 (Low) | The purge sweep gets a second candidate set: documents with a `visual_graph_purging` row. `purgeForkDocument` re-runs the purge for them, so the dataset's inputs end consistent and the block lifts without a person acting. For a document whose user-requested delete failed, the document row stays until the user deletes again; the sweep only finishes the engine half. Implementation requirements: the ledger delete at `purge.go:136` adds `visual_graph_purging` to its success transaction, and the purge-open write is an upsert on the stable id. Pin P23 extended: a failed purge, then the sweep ⇒ purge-open row gone, then a build |
| R3-5 (Low) | Retry accounting on the build row: a crash, a stale reclaim (stale-after = budget + 1 h) or a lost lease counts **retry + 1**; a shutdown does not. Re-arming the build row for a new attempt **keeps** `retry_count`. It resets to 0 only on success, or on new evidence: a marker revision written after the last attempt's snapshot, or a completion later than it. P21 gains a cell: a deterministic crash ⇒ exhausted after 3 attempts, not an endless 16 h loop |
| R3-1 (Low, recorded) | The "due" comparison uses Go wall-clock milliseconds written by whichever process stamps `update_time`. Across hosts with clock skew, a completion stamped behind a snapshot can be missed. The lab runs every mode on one host, so this is **latent, recorded as a gap**. Computing `built_through` as `MAX(update_time)` (r3's suggestion) narrows the window but does not remove it across skewed writers. A complete fix needs a database-assigned sequence and is out of scope |

Remaining risk after r3. Regressions if v4 is wrong: the six amendments above, which nobody has reviewed. Still
needing §4 runtime evidence: a Qdrant write that times out and lands after the wipe's `verify 0`; the ≤ 1 h
`CollectionLock` claim. Pre-existing: the dataset-delete 5-min cleanup budget (lab), partially failed purges, RC-116,
RC-117 (M7), N2.

## 8. v5 amendments (review r4, operator-authorised fourth round on §7; unreviewed)

Review r4 (`review_vg_design_r4.md`, NEEDS FIXES). The main agent re-checked findings 1, 2, 4 and 5 against the
code they cite (listed in the review header). §8 overrides §7 and anything earlier where they conflict.

| r4 | Change |
|---|---|
| 1, 2 (Medium, R3-4) | **Where the purge lock is taken moves to guard acquisition.** `forkvg_purge_<kb>` is taken inside the guard's lease acquisition (`GuardForkDocuments` / `GuardDocumentsByID`, the outermost guard only), right after the documents' `forkrun_<doc>` leases (V5 order kept). It is held and renewed for the guard's life and released by `Guard.Release`; `PurgeDocument` asserts it is held and never takes it. So one acquisition covers every target of a multi-document purge (`Guard.Purge`'s loop, the batch re-parse under `WithGuard`), and a busy lock refuses before the first target. Every writer acquires its guard before its first write. Checked: file/folder delete (guard `file_delete.go:73`, blob `:80`), fork PATCH (`CheckReset` precheck, before any PATCH write), batch re-parse (`document_ingest.go`, guard before the step loop), dataset delete (`crud.go:506`). **Two changes:** (a) `StartParseDocuments` writes `enable_vision_rag` (`document_parse.go:153`) before `clearParseResults` takes its guard (`:448`) when no outer guard exists (chunk re-parse, connector sync); with `RerunWithDelete` it takes the guard at entry, before the toggle, and `clearParseResults` reuses it. The connector's `BeforePurge` (`sync_document.go:250`) already runs after acquisition. (b) `DeleteDocuments` takes one request-level guard over all ids before its loop (the per-document guards reuse it). `ErrDatasetPurgeBusy` is not swallowed by the loop's Warn-and-continue (`document_crud.go:262-266`); it returns, and the handler maps it to 409. **The wait** is chosen when the guard is acquired: 30 s by default; 10 min only for callers with no HTTP request behind them, named in code: the purge sweep, `Runner.Run`, connector sync. `convertFiles` keeps the default. Pin P25 becomes one cell per writer: purge lock held ⇒ 409 / typed error and no change at all. Covered writers: document delete with 1 and with 2 ids, file delete, folder delete, fork PATCH, batch re-parse with 2 documents, chunk re-parse, dataset delete, admin user delete |
| 4 (Medium, R3-6) | **The sweep must not wipe a good parse.** `Runner.Run` purges when the ledger has rows (`runner.go:293-301`); it also purges when a `visual_graph_purging` row exists for the document. A successful `PurgeDocument` deletes that row in its success transaction (§7). So after any successful purge, including the run's own, the row is gone, and the sweep finds no candidate. Sweep and run serialise on `forkrun_<doc>`. Pin: purge fails on a document with no fork output, then a successful parse ⇒ the row is gone, then the sweep ⇒ counts and chunks are unchanged |
| 5 (Low, R3-3) | **What happens when the `CollectionLock`'s renewal fails.** A new lease helper splits the wait context from the hold context. The wait is bound by the `acquire()` request; the hold is bound by the build lease context (`hold()` at `lease.go:67-75` binds both to one context and is not reused). When renewal fails past `ttl - renewEvery`, the hold context is cancelled with `errLeaseLost`. From then on the stand-in's `.lock.owned()` returns false, the gateway refuses the attempt's writes (as Index mode does, `sidecar.go:212`), and the publication fence refuses too. P16 gains a cell: `CollectionLock` renewal lost ⇒ the next write is refused |
| 3 (Low, R3-5) | **Shutdown is recorded.** A graceful shutdown writes `ended: shutdown` on the build row before it releases the lease. A stale reclaim of a row with that mark does not count; one without it counts retry + 1. A failed shutdown write is therefore counted as a crash: conservative and bounded. P21 gains a cell: 3 graceful restarts ⇒ not exhausted |
| Notes | R3-2: the shared marker writer runs inside admin delete's `deleteDatabaseRows` transaction (`user_delete.go:94`). This replaces §7's "in its own transaction". It writes only for fork-profile datasets and never touches the marker's `digest` (the purge token); only purges bump the token. |

Remaining risk after r4. Regressions if v5 is wrong: the five changes above, which nobody has reviewed. The two
items needing §4 runtime evidence are unchanged. Pre-existing: a multi-document delete makes partial progress when
it fails for a reason other than a busy lock; the 5-min `cleanupCtx` of dataset delete; RC-116, RC-117, N2; the
R3-1 clock skew.

## 9. v6 amendments (review r5, operator-authorised fifth round on §8; unreviewed)

Review r5 (`review_vg_design_r5.md`, NEEDS FIXES, 8 findings). The main agent re-checked findings 1-7 at the cited
lines (`user_delete.go:447-459`, `fork_document.go:278-282,364-384`, `purge.go:231-320,359-380`,
`dataset/crud.go:472-479`, `file/file_delete.go:46-57`, `document_ingest.go:222-228`, `file2document.go:205-215`,
`fork_document_update.go:155-158,285-287`, `sync_prune_service.go:55-66`); finding 8 is a gap in §8's text. §9
overrides §8 and anything earlier where they conflict.

**One acquisition rule.** Every acquisition takes, in this order: the run leases of its documents (try-once, as
today), then the purge locks `forkvg_purge_<kb>` of their distinct datasets in **ascending `kb_id`**, under **one
deadline for all of them** (the wait class). The doc leases never wait, the purge locks are the only waits and are
always taken in one global order, so no wait cycle exists. A guard on `ctx` (`WithGuard`) is reused per item: a
document it holds is not leased again, a dataset whose purge lock it holds is not locked again; anything not covered
is taken by the inner acquisition under the same rule. `PurgeDocument` asserts that the purge lock of its `kb` is
held on its `ctx` and never takes it.

| r5 | Change |
|---|---|
| 1 (Medium) | The purge-lock step lives in `HoldGuard`, the common core under `GuardForkDocuments`, `GuardDocumentsByID` and admin user delete (`user_delete.go:459`). `Runner.Run`'s purge branch and the sweep's `purgeForkDocument` take a new `HoldPurgeLock(ctx, kb)` right after `HoldRunLease` (same order: lease, then lock), with the 10 min class |
| 2 (Medium) | **A request takes one guard before its first write**, over every fork document it can reach, and runs its loop under `WithGuard`: dataset delete with several datasets (all their documents, before `crud.go:473`); file and folder delete (the documents linked to every selected file, folders enumerated recursively first, before `file_delete.go:46`); delete-only ingest (before the loop at `document_ingest.go:222`). `convertFiles` has no request behind it: per file, on `ErrDatasetPurgeBusy` it skips that file's whole re-link (no `RemoveDocumentKeepFile`, no new links) and warns, instead of linking anyway. A busy refusal therefore happens before any change on every HTTP path |
| 3 (Medium) | The ascending `kb_id` order and the single deadline above. A guard over five busy datasets waits at most 30 s in total, inside `WriteTimeout` 180 s |
| 4 (Medium) | `forkrun.ErrDatasetPurgeBusy` is a sentinel, wrapped and never turned into a string. HTTP 409 at: `DeleteDocument`/`DeleteDocuments` (`handler/document.go:511-520`), file and folder delete, batch ingest (`document_ingest.go:161`), chunk re-parse (`chunk.go:798`), dataset delete (`dataset/crud.go:476`), connector rebuild (`connector.go:1123`), admin user delete. Fork PATCH: `forkPatchEffects.Reset` returns the error instead of a `CodeDataError` refusal, and `CheckReset` maps it to `RouteError{Status: 409}` (today HTTP 200, `fork_document_update.go:155-158`) |
| 5 (Low) | Syncer prune (`sync_prune_service.go:62` → `deleteDocumentFull`) is a writer with the 10 min class. A busy lock ends the prune with the error; the deletions before it are final and correct, and the next sync resumes the prune. P25 gains prune and connector rebuild |
| 6 (Low) | Covered by the per-dataset reuse rule: a document linked during a file delete takes only its own lease; the request already holds its dataset's purge lock (or takes a missing one under the same order) |
| 7 (Low) | The `visual_graph_purging` predicate lives in `forkPurgeCandidates` itself, so the recheck under the lease (`fork_document.go:371`) sees it. A document whose purging row vanished between selection and lease (a parse finished) is skipped |
| 8 (Low) | The shutdown mark is the build row's `ended` column. Arming an attempt (the statement that takes the row for the new attempt) reads it and clears it in the same statement. Counting happens at arm time for every re-arm, stale reclaim and lease expiry alike: the previous attempt counts retry + 1 unless it ended `shutdown`, succeeded, or was superseded. P21 cells: 3 graceful restarts ⇒ not exhausted; shutdown, then a crash ⇒ counted once |

**Wait classes (named in code at the call site):** 30 s for HTTP requests (all of finding 4's sites, admin
included); 10 min for `Runner.Run`, the sweep, connector sync, syncer prune and `convertFiles`. §8's "convertFiles
keeps the default" is replaced.

**P25, one cell per writer and shape** (purge lock held ⇒ typed error or 409, no change at all): document delete with
1 and 2 ids; file delete with 1 and 2 files; folder delete; fork PATCH (409, not 200); batch re-parse with 2
documents; delete-only ingest; chunk re-parse; dataset delete with 1 and 2 datasets; admin user delete; connector
rebuild; connector sync; syncer prune (stops; earlier deletions stay); `convertFiles` (file not re-linked);
`Runner.Run`; the sweep. Plus: two guards over datasets {A, B} requested in opposite orders ⇒ one waits, both finish,
no refusal while neither is held elsewhere; five busy datasets ⇒ refusal within 30 s.

Remaining risk after r5. Regressions if v6 is wrong: the rules above, unreviewed. Recorded gap (new): a document
linked into a dataset the request did not lock, while a file delete runs, can still be refused after the request
made progress (it needs a concurrent link). The §4 runtime items and the pre-existing gaps are unchanged.

**Review r6 (`review_vg_design_r6.md`): NEEDS FIXES, 2 Medium and 7 Low; not folded.** The main agent re-checked
findings 1 and 2 (`file_delete.go:108-110`, `lease.go:38`, `validate/route.go:57`). This is the third failed
fix-review cycle on the purge-lock rule (r4, r5, r6), so the design stops here for an operator decision on the
approach (handover R67 status).

## 10. v7: purges are fenced by the token, not by a purge lock (operator choice A, 2026-11-05; unreviewed)

The operator chose to replace the purge-lock rule after three failed fix-review cycles on it (r4, r5, r6). **§10
replaces** V5's "Purge lock" and "Build snapshot" bullets, R3-4 (§7), §8 rows 1-2 and the §8 wait rule, and all of §9
except rows 7 and 8, which stay, amended below. Precedence: §10 > §9 > §8 > §7 > §6 > §1-§3.

**Why the purge lock existed** (re-read in V5, V6, R2-3): (1) a build snapshot must not fall inside a purge (r1
M2); (2) the D27 detach is a read-modify-write of shared owner lists, so two purges of one dataset can lose an update
(r1 F1). Neither needs a lock that every writer takes at guard acquisition.

**(1) Snapshot vs purge: the purge-open row under the fence lock.**
- `PurgeDocument` writes, in one transaction under the fence lock `forkvg_fence_<kb>` and **before its first engine
  delete**: the token bump (marker upsert, new revision and token) and the purge-open row (R2-3). Object removal may
  come before it (images are not build inputs).
- The gate takes the snapshot under the same fence lock: no purge-open row in the dataset, then read the token and
  `snapshot_ms`, then write the build row. Otherwise it stays DUE and logs the open purge.
- The purge's success transaction deletes the purge-open row after its last delete (as today). No second bump.
- Cases. Snapshot before a purge's bump: the token moves, so every later build mutation and the publication are
  refused (V5 fence, unchanged), and mutations before the bump landed before the detach scrolls. Snapshot after the
  bump: the purge-open row exists until all of that purge's deletes are done, so no snapshot falls inside it. A failed
  purge keeps its row, so builds stay blocked until the sweep re-runs it (R3-6, unchanged).

**(2) Detach vs detach: a short detach mutex.** `forkvg_detach_<kb>` (Kvrocks, renewed lease) is held only around the
D27 detach of one document inside `PurgeDocument` (V6), taken after the purge-open write, released before the ledger
transaction. Nothing else is held or taken inside it, so it adds no lock-order edge. Its wait is bounded by the
caller's context, as every other purge step is. A timeout fails that purge like any other step failure: the
purge-open row stays, the sweep re-runs it, builds of the dataset stay blocked meanwhile. The build never takes it:
its mutations are fenced by the token (a detach runs after the bump, so build writes to the same rows are refused).

**What goes away.** No purge lock at guard acquisition, no lock order across datasets, no wait classes, no
`ErrDatasetPurgeBusy`, no 409 contract, no request-level guards added for this slice, no `convertFiles` or syncer
changes, no `HoldPurgeLock`. Guards keep their current behaviour (`purge.go:231-320`). r6 findings 1, 2, 3, 5, 6, 7
and 9 have nothing left to apply to. A purge that fails part-way through a multi-document request is the recorded
pre-existing gap "partial deletes", now for every failure reason.

**Kept and amended.**
- §8 row 4 / §9 row 7: the purge-open predicate in `forkPurgeCandidates` is an **OR branch** next to the existing
  FAILED/STOPPED ledger condition, not ANDed into its join (r6 finding 8), and the recheck under the run lease uses
  the same function.
- §9 row 8: arm-time counting **replaces** counting at the terminal write (no double count), and it does not count
  an attempt that ended "contended" or "superseded" (V4; r6 finding 4). The `ended` column takes `shutdown`,
  `contended`, `superseded`, `failed`, `success`; arm counts retry + 1 only when it is empty (crash, lost lease, stale
  reclaim) or `failed`, and clears it.
- §8 row 3, row 5 (the `CollectionLock` wait/hold split) and Notes R3-2: unchanged.

**Pins replacing P11, P25 and the §8/§9 P25 cells.**
- P11: a purge-open row in the dataset ⇒ the gate takes no snapshot and logs it; after the purge succeeds ⇒ snapshot.
- P25a: snapshot, then a purge bumps the token ⇒ the build's next mutation and its publication are refused, and the
  graph holds no row owned only by the purged document.
- P25b: two purges of one dataset, documents A and B sharing a vg1 row, run concurrently ⇒ the row loses both owners
  (deleted when none remain). Mutation check: without the detach mutex the pin fails (scripted interleaving).
- P25c: the detach mutex is held past the caller's deadline ⇒ the purge fails, the purge-open row stays, a sweep then
  completes it and the row is gone.
- P25d: the fence lock is held by a build mutation ⇒ the purge's bump waits for it (at most the 90 s forward
  deadline, within `WriteTimeout` 180 s; the 2 min TTL if the holder died), then proceeds.
- P21: 3 graceful restarts ⇒ not exhausted; a crash ⇒ retry + 1 once; a "contended" end ⇒ no retry; a failed attempt
  ⇒ retry + 1 once (not twice).

**Remaining risk.** Regressions if v7 is wrong: the fence-lock bump plus purge-open write, the snapshot rule and the
detach mutex. The two §4 runtime items are unchanged (a timed-out Qdrant write landing after `verify 0`; the ≤ 1 h
`CollectionLock`). The fence lock is now on every purge's path (a few ms per purge, contended only by build
mutations). Pre-existing, recorded: partial multi-document deletes, R3-1, RC-116, RC-117, N2/N4/N5, the 5-min
`cleanupCtx`.

### 10.1 v7.1: review r7 folded (`review_vg_design_r7.md`, gpt-6.1-sol, NEEDS FIXES, six Low)

The main agent re-checked findings 1 and 6 (`kvrocks/redis.go:1092-1118`: `AcquireWithin` polls `SET NX` every
100 ms, no hand-off; `purge.go:100-104`: object removal is `PurgeDocument`'s first change). §10.1 overrides §10.

| r7 | Change |
|---|---|
| 1 | **Purges get priority at the fence.** Before it waits, the purge sets `forkvg_bump_pending_<kb>` (Kvrocks, TTL 3 min, value = its owner). The gateway refuses every build mutation while that key exists (the token is about to move, so the mutation would be refused anyway). The purge therefore waits at most for one in-flight mutation (90 s forward deadline). Its fence wait has a named `blockingTimeout` of 2 min; a timeout fails the purge **before any change** (row 6) and deletes the pending key. P25d: back-to-back build mutations ⇒ the purge acquires within one mutation; holder dead ⇒ TTL; wait timeout ⇒ error, nothing changed |
| 2 | The detach mutex has a named `blockingTimeout` of 2 min, independent of the caller's context (callers without a deadline: `convertFiles`, the sweep, `Runner.Run`). A timeout fails the purge with the purge-open row kept; the sweep re-runs it. P25c gains the cell with a deadline-free context |
| 3 | The detach's rewrite and delete go through a filter (`kb_id = kb` and the point ids, the repo's payload-write form at `qdrant/connector.go:576`), never bare ids, so a concurrent build wipe of the same row cannot be resurrected by it. Pin: a build wipe deletes a vg1 row between the detach scroll and its rewrite ⇒ the row stays deleted. (Already true of V5/V6; stated here.) |
| 4 | Kvrocks fence, MySQL rows: the purge **commits** the bump + purge-open transaction before it releases the fence lock; the gate's check and read, and every mutation's token read, start a **new** transaction after acquiring the fence lock (never one opened before it). P11 cell: a gate transaction opened before the fence is acquired is not reused (the reads run after the purge's commit and see the row) |
| 5 | Pins added, one per cell: the bump + purge-open commit precedes the first engine delete and the first object removal; r6-8 OR branch (a failed delete-purge of a COMPLETED document, then the sweep ⇒ purged, row gone); a purging row that vanished before the recheck ⇒ skipped, nothing changed; P21 `superseded` and `success` ⇒ no retry; arm counts **before** it checks exhaustion (the third crash makes the next arm exhausted); dataset delete while a purge of one of its documents runs ⇒ refused before any change (the run lease) |
| 6 | **The fenced transaction is `PurgeDocument`'s first change**, before object removal (the reads of the inventory and image references may precede it; they change nothing). A fence failure therefore changes nothing; a failure after it leaves the purge-open row, which the sweep picks up. P23 cell: fence wait fails ⇒ objects, rows and ledger unchanged |

Remaining risk after r7 (fold unreviewed; the diff review checks it against the code): the six rows above. The §4
runtime items and the pre-existing gaps (including `lockDocumentParse` held across a purge) are unchanged.

### Operator answers to §5 (2026-11-05)

1. No manual control surface in this slice; it can come later.
2. The sweep stays behind a flag, off by default (§1's automatic start is overridden). The test starts with one
   re-parsed document: first on a one-document throwaway dataset, then on one TCM document, which starts a 16 h
   build because the build is dataset-wide. The operator confirmed that order on 2026-11-05.
3. The livelock is accepted: a re-parse during a build aborts it, and a fresh build follows.
4. §8 gets its own review (round 5, operator-authorised on 2026-11-05) before any code; the diff review does not
   replace it.

## Impact checked

- **CodeGraph CLI, this session.**
  - `PurgeDocument` → `Runner.Run`, `Guard.Purge`, `purgeForkDocument`.
  - `deleteDatasetEngineData` → `deleteDataset`.
  - `assertNoLabWork` → `rollback`.
  - `check_source_name` → `check_document`, `read_source`.
  - `createEnrichmentRow` → `runForkDocument`.
  - `startForkPurgeSweep` → `start`.
- **Review r1** (CodeGraph and Serena).
  - `Guard.Purge` → the 7 sites: dataset delete, admin user delete, document delete, keep-file delete, parse-result
    clear, fork reset and connector.
  - `runForkDocument` → `defaultRunDocumentTask` → `runTask` (`ingestion_service.go:1282`).
  - Serena found no `task` reader without a type filter.
- **Grep**: the `task` deleters.
- **Before the code step**, the implementer re-runs Serena `find_referencing_symbols` on `PurgeDocument`,
  `Guard.Purge` and the `task` deleters, and CodeGraph impact on `checkDelete`, `checkUpsert` and the gateway routes.
