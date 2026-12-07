# P-RC267 Go plan 2026-12-05 (r3c: Neon r3 findings applied; r3c's own text unreviewed; gaps in §7)

Handover `handover_20261205z_lab_next.md`, "Next" item 1. This plan answers the open items of
`prc267_go_enum_20261205/ENUMERATION.md` §10 and the binding gaps of §11. It adds no code. R2 of
`revendor_enum_20261205/ENUMERATION.md` §3 starts only after this plan is approved.

The four traces in this directory were written this session (read-only, at lab `b91015db0`, whose `internal`, `cmd`
and `vision_sidecar` are identical to the enumeration pin `377b42f6f`, and at prod `55f918263`):

- `trace_e3_done_settle.md`;
- `trace_r2_claims.md`;
- `trace_lock_and_prod_bump.md`;
- `impact.md`.

The lead re-read every row marked ✓.

## 1. Hard facts (closing the §11 gaps)

- **E3 is closed. Go never writes a document DONE** (✓).
  - `entity.Document` has no `run` field.
  - The status shown is the newest `ingestion_task.status`. The SQL is `latestIngestionTaskJoin` at
    `dao/document.go:150-178`; `document.run` is read only as a fallback for rows that predate the column.
  - `ingestion_task` is unique per document (`entity/ingestion_task.go:22`).
  - A fork run ends COMPLETED at `completeTask` (`ingestion/service/ingestion_service.go:981,1014`, then
    `MarkCompleted`). It runs in no transaction and takes no lock.
  - **Consequence:** the DONE gate's site is `completeTask`/`MarkCompleted`. It is a design choice, settled in U9.
- **R2-1d is confirmed** (✓).
  - Answer mode's bulk read is `KnowledgebaseService.get_vision_generations` (prod `knowledgebase_service.py:495`): a
    strict SELECT of `knowledgebase.vision_generation`.
  - Through the narrowed ORM, a column the lab lacks is a `MaskedColumn` (`canonical_answer.py:117`). It raises
    `SideEffectDenied` when the column is touched, so the answer turn fails closed.
  - **Consequence (as of r1; superseded in r2):** r1 read this as forcing a `knowledgebase` column. Since sol r1 P2,
    `get_vision_generations` is answered from the frame in query, probe and answer (D3), so this read no longer
    forces the carrier. D2 states the reasons that still hold.
  - `narrow_models` learns the lab schema from the live `information_schema.columns` (`canonical_answer.py:44,203`).
    After U1's `--migrate` the column is real and no longer masked, so answer's other ORM reads of `knowledgebase`
    work without a lab-owned list to update.
  - `annotate_group_displays` reads the value through `KbRow` as well. So answer, query and probe also need the
    `KB_FIELDS` slot.
- **R2-1e is confirmed.** The probe's pure frames and enrich dry-run never reach a generation read. The probe's
  `retrieve` frame does reach one.
- **R2-4 is confirmed.** The visual graph build only reads the vision collection; every write goes to the text index.
  The register's writer list drops it. Its read set (`forkindex/visualgraph.go:187`) still needs the generation name.
- **The register's "every writer holds the tenant lock" note (§6) is false.** Per writer (`trace_lock_and_prod_bump.md`
  B1-B5):
  - **Dataset delete and user delete: UNSAFE, narrow.**
    - The drop runs before the row transaction (✓ `crud.go:602` before `:650`).
    - A document created after the delete read its document list can end DONE with its vision points gone. The
      delete then refuses with `ErrDatasetChanged`.
    - Prod drops after the row delete.
  - **Document purge: SAFE.** It holds the run lease and the purge token, and its point deletes commute with the
    route's steps.
  - **Toggles at `document_dataset_update.go:146,217` and `document_parse.go:1019`: UNSAFE.**
    - An enrichment group insert forces `available_int = 1` (✓ `forkindex/enrichment.go:216`).
    - A toggle that holds no lease and disables the document between the loader read and the insert therefore
      leaves the new group points available.
    - Against a re-index of the same document the verdict is UNKNOWN.
    - The toggle under the PATCH's reset lease is SAFE.
  - **Lab-data import: SAFE.** The target is absent and collections are written before the rows. Its rollback is
    UNKNOWN: a check-then-delete with no lock.
- **The lab has no bump today** (`trace_lock_and_prod_bump.md` C).
  - No Go code writes a vision generation, and every name builder returns the gen-0 name.
  - Go serves the dataset update route, so the vendored `write_locked_dataset` never runs in the lab.
- **Prod as built (55f918263; `trace_lock_and_prod_bump.md` A1, A2):**
  - **The bump.** `vision_generation` bumps only in `write_locked_dataset`, from `update_dataset`.
    - Trigger: a V7 input changed (the enable flag, the full model id, quantization, sparse mode or model, the
      effective stages) and the exact count of the current generation's points is 0.
    - It is a compare-and-set.
    - It is refused while a parse is active.
  - **With points:**
    - a model change is refused;
    - an S2 sparse change (old mode not `off`) is refused;
    - quantization is converged in place after the commit (RC-357: D1, C, D3).
  - **Removed:** the empty-collection drop and the sparse wipe. Prod drops collections only in dataset delete (after
    the row delete) and in the operator sweep.
  - The other deviations of the as-built code from the 11-29 plan are tabled in the trace (A2).
- **The task dicts and the closed sets** (`trace_r2_claims.md` EXTRA, ✓ `KB_FIELDS` at `canonical_query.py:39`):
  - **Open:** the index and enrich task dict. Today a `vision_generation` key is accepted and passed through.
  - **Closed, so an extra key is refused today:**
    - the vg request, its `scope` and `TASK_FIELDS`;
    - the plan request, its `scope` and `DOC_FIELDS`;
    - `KB_FIELDS` (query, probe and answer), with Go's `FrameKB` (`frame.go:95-107`).
  - **Denied reads, no slot:** `dataset_lookup` (vg) and `Knowledgebases(Closed)` (plan; only `get_by_id`).
- **Impact** (`impact.md`; CodeGraph at depth 2, grep for method values, Serena not run):
  - **Largest blast radii:**
    - `forkquery.Dataset` 72;
    - `qdrant.TextCollection` 43;
    - `route.FrameKB` 37;
    - `EnrichmentRows.Create` 36;
    - `MarkEnrichmentDue` 32;
    - `BumpPurgeToken` 31.
  - **Name builders:** the 11 name builders are independent copies; only `qdrant.VisionCollectionNames` is shared.
    14 qdrant functions use `HasSuffix(_, "_vision")`.
  - **Whole-struct writes:**
    - `Knowledgebase`: `KnowledgebaseDAO.Create` (from `CreateDataset` and `CreateForkDataset`) and the importer
      `:654`.
    - `Task`: the G1-G7 creators.
  - **Migration:** both entities are in `autoMigrateModels()` (`database.go:259,263`). The explicit-ALTER precedent
    is `migrateForkSettingsGeneration` (`migration.go:1464`), with `requireForkSettingsBackfill` (`:1438`)
    refusing a server start on an unmigrated database.
  - **Callbacks:** none found by grep.

## 2. Decisions (in order of the tightest constraint)

### D1. Go bumps, as prod does. The lab's empty-collection drop, stage-raise drop and sparse wipe are deleted

The alternative was a constant 0: Go sends a 0 stamp, keeps its drop and wipe, and the vendored generation code idles.
It loses for three reasons:

- The lab would keep a second mechanism for the same job (AGENTS.md: converge to one implementation).
- It would keep the drop-before-commit window that RC-267 exists to remove. A lease lapse (W4) cannot stop an
  in-flight drop, and Qdrant has no conditional delete.
- It would diverge from the fork's behaviour on S2.

So, in the route (U7):

- The bump replaces both drops: a V7 input changed and the current generation holds 0 points. The bump creates no
  collection; the next ingest creates it.
- With points:
  - a model change is refused, comparing the full id (RC-332);
  - an S2 sparse change (old mode not `off`) is refused: the lab wipe goes. **Behaviour change:** today the lab wipes
    and allows the change;
  - quantization converges after the commit (D6);
  - stages raised from below 3 to 3 is refused when the current generation holds points (RC-333). Today the empty
    `case s.hasGlobal:` (`fork_vision_settings.go:428`) lets 3→2→3 through on a collection whose schema still has
    the global vector while the stage-2 points lack it (vendored `task_executor.py:1555`). The schema does not
    prove the points carry the vector. Prod's rule 5 (`trace_lock_and_prod_bump.md` A1 row 5) refuses only when the
    collection lacks the vector. Prod's fix for RC-333 itself is **not** in `55f918263` (the register lists RC-333 as
    open in prod too), so the lab rule is stricter than prod's. Relay it to prod as the lab's fix for RC-333 (U11).
    With 0 points the change bumps, and the next ingest creates gN with the global vector.

**Lab-only route state a bump replaces (U7):**

- **The vision record** in `fork_dataset_profile`: a bump clears it, as the drop does today (`steps.record = nil`).
  The first gN ingest records the new settings. A record that is not cleared would compare the next run against
  the old generation's settings.
- **The `chunkZero` compare** in `applyInTx` (`:516`) was the drop's guard. It goes, replaced by the exact count of
  the current generation under the tenant lock plus the compare-and-set on `vision_generation`.
- **An accepted change with points keeps writing the record** (`steps.record = want`), as today. Otherwise later
  parses fail the record comparison (`sidecar.go:592`). (sol r1 P5)
- **Counts as prod counts** (sol r1 P6). The model and S2 refusals count the current generation's points **plus the
  dataset's points in the legacy tenant-wide collection** (a `kb_id` filter). The Go count today (`vision.go:214`)
  counts a whole collection, so U7 adds a filtered exact count. Prod's step 0 is ported too: no V7 input changed,
  or vision is off before and after with model and sparse unchanged, means no read, no bump, no refusal.
- **The two passes** (refusals under the lock, then the commit) stay. The store-step list (`forkVisionSteps.drop`,
  `wipe`, `quantize`), `runForkVisionSteps` and `ran()` go, because no store step runs before the commit any more.
  The plan step keeps the count, the refusals and the record decision (`fork_vision_settings.go:453-464`; sol r2
  R2-7).

**The relation to `settings_generation`:**

- It bumps on every vision change, as today, and stays the run fence.
- A `vision_generation` bump is always one of those changes. U7 makes both bumps happen in one transaction.
- **Invariant (pinned):** a commit that changes `knowledgebase.vision_generation` also increments
  `fork_dataset_profile.settings_generation`.
- Consequence: a run that read generation N meets `ErrSettingsChanged` at its next fenced index call (under the
  tenant lock) before it can write into N after a bump. The existing fence covers the vision generation, and no
  second fence is added.

### D2. Carrier: shared columns `knowledgebase.vision_generation` and `task.vision_generation`, as in prod

- **The dataset value: a choice, not forced** (r3; the r1 "forced by R2-1d" reason fell away with the frame
  adapter, §1). Reasons that still hold:
  - the schema and stamp take prod's shape (same columns, same DDL), so the vendored models match the lab tables
    and answer's ORM reads all of `knowledgebase` unmasked;
  - the lab-data import maps prod's column onto the same column (U10). A profile-row carrier would need a
    translation there;
  - the compare-and-set and the DONE gate's `FOR SHARE` read sit on the `knowledgebase` row the route already locks
    first (lock order, sol r1).
  - The lost option, `fork_dataset_profile`, would avoid the whole-struct `Knowledgebase` writers (`impact.md`).
    Those are two creates, which write the default 0, and the importer, which copies prod's value (U10), so that
    gain is small (neon r3 F7).
- **The task stamp:**
  - a column on the `task` rows Go creates (G1 ledger, G2 enrichment, G5 vg build), with the same name and DDL as
    prod;
  - G6 (memory) stores 0, as prod does;
  - the markers (G3, G4, G7) keep the default of 0 and are never read for it.
  - `rearmRow` re-stamps the requeued row with the current value (a single-column add to its update map), so a
    re-armed row never carries a pre-bump stamp.
- **Read rule:** a run reads `vision_generation` together with the profile's `settings_generation` in **one
  statement** (the profile read at `runner.go:300` gains a JOIN on `knowledgebase`). A read that straddles a bump
  could otherwise pair N with S+1 and get past the fence.
- **No index:** prod has none on these columns, so there is nothing to reconcile.
- **Ingestion task (Go only):** `ingestion_task` gets no stamp. The DONE gate (U9) compares the run's snapshot
  stamp, carried in `forkrun.Output` (D7). It reads no `task` rows. (sol r1 P11)
- **The column type** is a 32-bit `int`, as prod's `IntegerField` (`INT NOT NULL DEFAULT 0`), not a Go `int64`/BIGINT.
  (sol r1 P9)
- **Every reader and refresher of the fenced settings generation reads `vision_generation` in the same statement.**
  (sol r1 P3) These are:
  - the run-start profile read (`runner.go:300`);
  - the enrichment backfill's profile read (`enrichment.go:901`). It also sends the value in its plan request
    (`:942`) and writes it into the G2 verdict (`Rows.Create` → `rearmRow`, `:953-955`; sol r2 R2-1);
  - the enrichment `Finish` requeue (`enrichment_run.go:206`);
  - the hold release (`enrichment_hold.go:50`);
  - the `VisualGraphInput` read.

  The verdict JSON that carries the fenced settings generation carries `vision_generation` too. **An enrichment
  attempt makes no generation read of its own** (neon r3 F3). `PrepareEnrich` still reads the profile
  (`enrich.go:110`, `SQLStore.Profile`) and receives `in.KB`. Once U3 adds `vision_generation` to `SQLStore.Profile`
  (shared with `runner.go:300`, `enrichment.go:901` and `visualgraph.go:102`), the generation there is the live
  value. Enrich ignores it: every enrich name site (`enrich.go:181,182,201`, the gateway's `visionReadName`, and
  `initVision`) takes the value from the verdict (`enrich.go:206`). That verdict is enrich's single name source. The D3 row below says "the verdict", not an attempt read. The stamps on G2 and
  G5 (including `ArmBuild`/`writeBuild` re-arm) are the value of that same read. No name is ever taken from a row
  stamp: names come from the snapshot.

### D3. Slot per mode

| Mode | Value source | Slot | Sidecar side |
|---|---|---|---|
| index | the run's snapshot read (D2) | `forkTask` key `vision_generation` (open set) | none: the vendored `task_vision_generation(task)` reads it |
| enrich | the G2 verdict (written from one D2 read by the parse run, from its `Output` via `createEnrichmentRow` (`fork_enrichment.go:28-35`; neon r3 F3), or by the backfill, `Finish` requeue or hold release) | task dict key `vision_generation`, plus a scope field for the live re-check | `canonical_enrich.py` adapts `KnowledgebaseService.get_vision_generation` to answer from the scope. This is a stated reduction: Go's fence under the tenant lock is the real re-check (D1), so the adapter returns the verdict's value (the D2 read that wrote the verdict) |
| plan | the run's snapshot read, taken before the plan call | plan `REQUEST_FIELDS`/`scope` gains `vision_generation`; Go `visioncanonical/plan.go` sends it | `Knowledgebases(Closed)` gains `get_vision_state`, answered from the request. No return path is needed: Go stamps the ledger rows itself with the value it sent |
| vg | KB-run start (prod N14) | vg `scope` gains `vision_generation` | `canonical_vg.py` adapts `get_vision_generation` from the scope |
| query, probe, answer | the route's dataset read | `KB_FIELDS` and `FrameKB` gain `vision_generation`; `forkquery.Dataset` gains it too | `install_kb_adapters` (`canonical_query.py:529`, shared by query, probe and answer) gains `get_vision_generations` answered from the frame rows. Unlike the adapter's `get_by_ids`, which raises
`SideEffectDenied("kb_scope")` for an id outside the frame, it follows prod's contract
(`knowledgebase_service.py:495-500`): it drops empty ids, omits ids absent from the frame, and returns `{}` for no
ids (neon r3 F5). Without it the vendored `_vision_collection_names` (prod `search.py:294`) hits the SQL denial in query and probe (sol r1 P2). Answer then reads the same frame value, so all three agree with Go's registration (P4). The real column (D2) still serves answer's other ORM reads of `knowledgebase` |

**One source for both query carriers:**

- `FrameKBs` (chat) and the query route's own slices take `FrameKB.VisionGeneration` and
  `forkquery.Dataset.VisionGeneration` from the same row read.
- The registry admits exactly the name built from that value.
- The worker reads the generation only from the frame (the adapter above), never live, in query, probe **and**
  answer. Registration and worker therefore name the same collection.
- A bump after the route's read leaves the request on the old generation. A bump requires 0 points, so that
  collection is empty or absent, and the result loses nothing that existed before the bump. Documented, pinned for
  all three modes. (sol r1 P4)

### D4. Cutover: P-RC267 Go lands on the R2 branch and in the R2 deploy, not before

- **The fact that decides it:** before R2, the vendored index code derives the gen-0 name itself. Go's gateway
  matches names exactly, so once a dataset is at N ≥ 1 every vision write would be refused. A Go bump cannot be live
  before the vendored step-4 code is.
- **Mixed versions** (the sidecar is bind-mounted live; the binary is deployed separately). The closed sets refuse
  the new keys:
  - a new Go binary against the old sidecar fails plan, vg and query;
  - the reverse fails on the missing keys.
  - So no mixed window is allowed. Deploy is one step: preflight, then stop the app containers, `--migrate`, swap
    the binary and the sidecar bytes, start (U12).
- **Branch:** one worktree `/home/jo/rf/ragflow_go-prc267` (then `codegraph init`). The R2 vendor pass (its own
  reviewed unit list in the re-vendor enumeration) lands first. The P-RC267 units follow on top. Each unit is its own
  commit and passes its own package tests.
- **What gates R2.** R2 depends on the *approval* of this plan, not on its code. Every unit below is on the R2
  deploy path, because without them the vendored step 4 fails every vision mode closed (enumeration §3). Nothing in
  P-RC267 is on the Phase 8 / R1 path.

### D5. Golden route: Go reads the vendored golden

- R2 vendors `test/unit_test/rag/utils/rc267_vision_collection_name_golden.json` (`split_held.txt:69`) into
  `vision_sidecar/vendor/test/...`, hashed in `manifest.json`.
- The Go test reads that path relative to the repo, as `forksettings/golden_test.go:22` reads its own golden. After
  R2 there is exactly one byte source and no lab copy to keep in sync.
- Verified that the unit tier sees the path:
  - `docker/go-lab-test.sh:25` mounts the whole repo read-only at `/src`;
  - `forksettings/visual_graph_keys_test.go:43-73` already reads files under `vision_sidecar/vendor/`;
  - `vision_sidecar/vendor/test/unit_test/rag/utils/` exists and is not gitignored.
- **Lost alternatives:**
  - a lab copy under `testdata/`: two sources, plus a sha pin and a removal step;
  - a targeted pre-R2 vendor: unnecessary, since the Go code lands on the R2 branch anyway.

### D6. RC-357 shape in Go: prod's D1, C and D3

- The quantization PATCH moves out of the locked pre-commit steps.
- The route commits the row (and the bump, if any). Then a converge loop runs: a strict state read, the stall rule,
  and a PATCH followed by another read, inside a bounded deadline of 10 s.
- **Trigger:** prod's `_save_then_submit_converge` (`dataset_api_service.py:806-825`) submits the converge after
  **every** committed save (rows ≥ 1, no refusal), not only after a diff. Go does the same for every committed
  update of a fork dataset whose stored vision is on. A resend of unchanged values therefore converges an
  unconverged collection. With no sweep in this package, the route is the only repair path. Today's
  `decideForkVision` early return (`:179-182`) still decides the bump, but no longer the converge.
- It answers with prod's D3 texts and never rolls back a committed save.
- The strict reader is ported: both vectors, the collection-level fallback, `mismatch` is read and then written,
  and only an absent collection counts as absent.
- **Windows:** RC-376 W5, W6, W8 and W9 close by construction: no store write before the commit, no snapshot
  comparison against a store step. W4 (a lease lapse during a PATCH) leaves only a post-commit converge that a
  repeat fixes.
- **RC-377 is taken:** the error suffix "the vision store steps already ran …" goes with the pre-commit steps. Errors
  after the commit (`fork_routes.go:745-752`) answer with D3's committed-save text.
  - Its two PageRank parts are taken too (r3b), by porting prod's as-built F-E (`trace_lock_and_prod_bump.md` A2, U9
    row): the PageRank store write after the save, with a write-back on failure:
    - the swallowed `ErrIndexNotFound` (`update.go:603-607`);
    - the retry skip (`fork_routes.go:691`).

    They become U8 pin cells: a store failure leaves a state a same-value retry repairs, and an absent text
    collection is not reported as success. Unreviewed: the diff review checks the port against prod.
  - **Fork route only** (neon r3 F4). `updateDatasetPagerankChunks` (`update.go:594-609`) has two callers: the fork
    route (`fork_routes.go:746`) and the upstream `UpdateDataset` (`update.go:519`). Its swallow is the upstream
    route's documented parity with Python's `docStoreConn.update` (`:603-606`), and RC-377 is a fork-route entry.
    - The shared helper and `UpdateDataset` stay unchanged.
    - The fork route treats `ErrIndexNotFound` as a failure in its own code and writes `kb.Pagerank` back on any
      failure, as prod (`dataset_api_service.py:1096-1102`).
    - The store write already runs after the row commit (`fork_routes.go:731,746`). The port adds the strict
      error, the write-back and D3's committed-save text.
    - A U8 pin keeps the upstream caller tolerant of `ErrIndexNotFound`.
- **No Go sweep (D2a/E4) in this package.** The generations a bump leaves behind are empty when it happens (the bump
  requires 0 points). A writer whose lease lapsed (W4, the case D7's gate exists for) can still add points to an old
  generation. The cost is a storage leak and stale points that no search reads (searches name only the current
  generation). The dataset delete's list-and-drop (D7) removes every owned generation. Recorded as a gap, not
  taken.

### D7. Delete and DONE gate

- **Delete (closes RC-479's delete half, B1/B2).**
  - Dataset delete and user delete list the tenant's collections and drop every generation that `owns` the dataset
    (golden O rows).
  - This happens **after** the row transaction commits, as in prod, and still inside the fork guard: the guard is
    released by a `defer` for the whole of `deleteDataset` (`crud.go:546`). Before it, the legacy points are
    deleted by a `kb_id` filter, as today.
  - A drop error after the commit is logged and reported. The collection is then an orphan that the next delete of
    the same id would not see: recorded as a gap, the same as prod's (prod reports it and leaves the collection to
    the sweep).
  - The legacy points delete keeps its place before the row transaction, and any probe or delete error fails the
    delete (`DropDatasetVision` → `DeleteLegacyDatasetPoints`; `CollectionExists`, `vision.go:39`, returns the
    transport error, a non-2xx answer or a missing flag as an error). Prod at `de13f98db` (inv 318, `8da920188`)
    now probes the shared collection strictly after its row delete and appends a failure to the delete's error list
    instead of only logging it; with any row deleted the answer is still a success carrying at most five errors
    (`dataset_api_service.py:720-727`).
    Go stays the stricter of the two, so the decision is unchanged (U0-S re-check,
    `u0_revendor_20261206/slot_recheck.md` R3, R20).
- **DONE gate (U9).** The gate does **not** select `task` rows.
  - **What it compares:** the fork run returns its snapshot stamp in `forkrun.Output` (next to `SettingsGeneration`,
    `runner.go:445`), and the ingestor passes it to `completeTask`. This avoids every selector problem: the G3, G4
    and G7 marker rows share the `task` table at stamp 0.
  - **Which runs it covers:** each fork run reads its own snapshot at start.
    - A redelivered or resumed run finds the prior ledger, purges the prior output (`runner.go:414-417`) and writes
      a new ledger with its own snapshot.
    - So the stamp always belongs to the run whose points are being settled.
    - The writer list that reaches `completeTask` for a fork document is the fork parse task alone. Enrichment
      settles separately, behind its own fence (`enrich.go:327`). U9 re-verifies this list with CodeGraph callers of
      `completeTask` before the code.
  - **The stamp's path** (sol r1 P11; neon r3 F2): `runDocumentTask` stays `func(ctx, task) error`. It is a func
    field (`ingestion_service.go:148`) with 63 references in the package's tests, so its signature does not change.
    - The fork path records the stamp in a pending slot keyed by task id, `pendingVisionStamp`, next to
      `pendingEnrichment` (`fork_enrichment.go:45`).
    - `runTask` takes the stamp from the slot and calls `completeTask(ctx, taskID, kbID, stamp *int32)`, with
      `kbID = task.DatasetID`. Non-fork tasks have no entry (nil), and no gate runs for them.
    - A fork run that leaves no entry is an error before completion (pinned). At `runTask`, a fork task with no
      entry looks the same as a non-fork task, so the enforcement sits in the fork path. `runForkDocument` returns
      an error when its `Output` carries no stamp or the slot cannot be set, before `runDocumentTask` returns nil.
      `runTask` therefore never sees a successful fork run without a stamp.
    - Every branch that clears `pendingEnrichment` clears the slot too: the failure branch (`:944-946`) and the
      completion-failure branch (`:981-984`). So does the mismatch branch below. `impact.md` gains the slot.
  - **The check** (sol r2 R2-2; neon r3 F1): `MarkCompleted` cannot be reused. It uses the global `dao.DB`, returns
    nil for a task that is already FAILED (`ingestion_task_service.go:589-590`), and emits its "completed" event
    inline.
    - U9 adds `IngestionTaskService.MarkCompletedIfGeneration(ctx, taskID, kbID string, stamp int32) error`. It owns
      its transaction, as `stopUnstartedTask` does (`:546-581`: `dao.DB.WithContext(ctx).Transaction`,
      `GetByIDForUpdate(ctx, tx, …)`, `UpdateStatusIfCurrent(ctx, tx, …)`).
    - It emits the "completed" event after `Transaction` returns nil, inside the service package. The emitter is
      unexported (`:172`), so a caller-owned transaction could not emit after its own commit.
    - Inside the transaction, lock order is the route's: the `knowledgebase` row first, then the task row.
      1. `SELECT vision_generation FROM knowledgebase WHERE id = ? FOR SHARE`;
      2. the task row `FOR UPDATE`;
      3. then the table below.
    - U9 lists every locking read of `knowledgebase` and `ingestion_task` (CodeGraph callers of
      `GetByIDForUpdate` and the `FOR UPDATE`/`FOR SHARE` sites) and confirms that none takes the reverse order.

    | task status (locked) | generation | write | returns | event | `completeOrSettle` → message | stamped purge |
    |---|---|---|---|---|---|---|
    | COMPLETED, STOPPED, FAILED | not read for the decision | none | nil (idempotent, as `MarkCompleted` `:589-591`) | none | nil → Ack (terminal) | none |
    | STOPPING | not read for the decision | none | `InvalidTaskTransitionError` (as `transition` gives for STOPPING → COMPLETED) | none | `settleToTerminal` → `markStopped` → STOPPED → Ack, as today: the user's stop wins | none: a mismatched run's points stay in the stamped generation (§ prior-run purge gap) |
    | RUNNING | equal | RUNNING → COMPLETED (`UpdateStatusIfCurrent` on `tx`) | nil | "completed", after the commit | Ack | none |
    | RUNNING | equal, compare-and-set lost | none (rollback) | `TaskStatusConflictError` | none | `settleToTerminal` by the new status, as today | none |
    | RUNNING | different | none (rollback); the task stays RUNNING | `ErrVisionGenerationChanged` | none | `backoff.Permanent` → `runTask` mismatch branch (below) | yes, before `markFailed` |
    | any | lock or read error | none (rollback) | the error | none | retried by `backoff` (3 tries), then the transient branch as today (Nack) | none |
  - **The retry** (sol r1 P1; neon r3 F2): the mismatch is returned as `backoff.Permanent(ErrVisionGenerationChanged)`.
    The gate writes nothing on a mismatch, so a retry would only repeat the comparison. But between tries, a
    concurrent stop or failure can move the task out of RUNNING. A later try would then hit a terminal row and
    return nil. The caller would log "Task completed" and publish the events for a run whose generation no longer
    exists. `Permanent` ends the retry on the first mismatch.
  - **On a mismatch** (the `runTask` branch):
    - `completeTask` returns `ErrVisionGenerationChanged` (unwrapped from `backoff.Permanent`);
    - the branch clears `pendingCompileEvents`, the pending enrichment and `pendingVisionStamp` (sol r1 P10: an
      entry would otherwise leak per mismatch);
    - **first, the stamped purge** (neon r3 F2): the document's points in the **stamped** generation plus legacy,
      through U6's purge with an explicit generation. It runs under the delivery's run lease: `leaseForkRun` is
      taken before the status change and released by `defer` after settlement (`ingestion_service.go:587-597`),
      and the lease context reaches the task context (`:651`). It runs whatever `markFailed` does next. A purge
      error is logged and falls into the recorded gap below; it does not stop `markFailed`;
    - **then `markFailed`**, with prod's text "the dataset's vision settings changed during this parse; re-parse".
      That path writes FAILED and the FAIL pipeline log (`recordTerminalPipelineLog`), so the log carries the text
      (sol r2 R2-3);
    - no "Task completed" log, and no compile or enrichment event;
    - **the message** (read 2026-12-05): `settleMessage` settles by the database status, not the returned bool
      (`ingestion_service.go:1114-1119`, `safeGetTerminal`). A FAILED task is Acked. If `markFailed` itself fails,
      the task is still RUNNING and the message is Nacked. The redelivery runs a fresh fork run, which purges the
      prior output in the current generation and takes a new snapshot (`runner.go:414-417`). The stamped purge
      already ran, so only a failed stamped purge leaves old-generation points behind. Both message cases are
      pinned.
    - The lifecycle purge of U6 takes an explicit generation; the normal purge passes the current one.
  - D1's fence makes this nearly unreachable. It covers the W4 lease-lapse window, as prod's settle gate does.
    EXPLAIN-check the locking read on lab MySQL (`feedback_locking_read_design_checks`).
- **Prior-run purge at run start:** current generation plus legacy. A bump requires 0 points in the current
  generation, so a prior run's points can sit in an older generation only after a gate failure.
  - That case purges them in its stamped generation.
  - If the process dies before the stamped purge finishes, or that purge fails, or a mismatched run is settled
    STOPPED by a concurrent stop (the table's STOPPING row), the points stay in the old generation (neon r3 F1,
    F2). Later
    purges use the current one, and the next run deletes the old ledger. The cost is points no search reads; the
    dataset delete's list-and-drop removes them. This is a recorded gap, not a claim of completeness. (sol r1 P8)

### D8. RC dispositions

| RC | Taken here | How |
|---|---|---|
| RC-266 | no, with R2 | vendored `search.py` (Go picks no stages) |
| RC-267 | yes | D1-D7 |
| RC-332 | yes | U7: full model id compare |
| RC-333 | yes | U7: schema read for the stage raise |
| RC-342 | no, with R2 | T1 strict read, vendored |
| RC-357 / RC-376 | yes | D6 (Go) + R2 (vendored D5) |
| RC-377 | yes | D6 |
| RC-479 | delete half yes (D7). The toggle race and the importer rollback are **not**: neither is caused or fixed by a generation | the toggle race is a second instance of RC-430's lab residual (insert against the lease-free toggles), filed there instead of a new number. The importer rollback stays UNKNOWN, listed under RC-479 |
| RC-71, RC-272 | fire only if `PlanDocumentPatch` or a `parser_config` writer changes. Neither is planned | recorded as not firing |

## 3. Units

Every unit runs in the worktree, on top of the R2 vendor commit, with its pins written first. Tests go only through
`bash build.sh --test ./pkg/...`, and the sidecar suites run in the lab image (CLAUDE.md commands).

| Unit | Job | Input → output | Failure state | Needs |
|---|---|---|---|---|
| U0 | R2 vendor pass (its own unit list; the re-vendor enumeration §3). `task_executor.py` keeps `merge_vision_indexes_parser_config` for `chunk_builder.py`. **Exit check:** re-verify this plan's §1 slot rows and the D3 table against the prod HEAD actually vendored (this plan binds to `55f918263`). A changed row returns the plan to review before U1 | prod HEAD → vendored bytes, manifest, slot re-check | the vendor tool refuses, or a slot row changed: stop, nothing below starts | plan approval; R1's vendor commit merged (see the order note) |
| U1 schema | `VisionGeneration int32 \`gorm:"column:vision_generation;type:int;not null;default:0"\`` on `entity.Knowledgebase` and `entity.Task`. An explicit `migrateVisionGeneration` (ADD, NULL→0 + MODIFY, SET DEFAULT, as prod's helpers) next to `migrateForkSettingsGeneration`, and a start-time `require…` that refuses an unmigrated DB | entities → columns | migrate error: exit ≠ 0. Server start refuses when the column is missing | U0 |
| U2 name codec | one Go package (`internal/engine/qdrant` naming file): `VisionName(t, kb, gen)`, `ParseVisionName`, `Owns`. All 11 builders (enumeration §2 / `impact.md`) call it; the copies are deleted. The golden test binds E, R, P, X and O rows from the vendored path (D5) | golden → functions | a refused encode returns an error; callers fail closed | U0 |
| U3 snapshot + stamps | the run-start read (D2 rule). Every settings-generation reader and refresher of D2 (run start, enrichment backfill, `Finish` requeue, hold release, `VisualGraphInput`) reads `vision_generation` in the same statement, and the verdict JSON carries it. The backfill also puts the value in its plan request (`enrichment.go:942-943`) and in the verdict it writes (`:953-955`). The enrichment attempt makes no generation read of its own; it takes the value from the verdict (D2; neon r3 F3). Stamps on G1, G2 and G5 (`ArmBuild`/`writeBuild` re-arm included); G6 is 0. `rearmRow` re-stamps. `forkTask` key. Pass the value to every name site of the run (runner `:1017`, enrich `:201`, the gateways `visiongateway.go:57`, `enrichment.go:170`, `visualgraph.go:187`) | rows → stamps, names | a read error fails the run before the ledger write; nothing is stamped with a guess | U1, U2 |
| U4 boundary | The D3 slots:<ul><li>Go request structs and goldens: `go_vision_index_request.json`, `go_toc_index_request.json`, and the enrich, plan and probe frame goldens.</li><li>Sidecar: `canonical_plan.py`, `canonical_vg.py`, `canonical_enrich.py`, `canonical_query.py` (`KB_FIELDS`, plus `get_vision_generations` in `install_kb_adapters`); Go `FrameKB` (`frame.go:95-107`, moved here from U5 because the frame golden needs it).</li><li>A cross-boundary golden on both sides (`feedback_cross_boundary_golden`).</li><li>**Lab-owned Python name sites** (enumeration §3, `trace_wire.md` Q4): after R2 a `kb_id` without a generation raises (golden R1), so each passes an explicit generation or, for a fixture, carries a gN case. The sites:<ul><li>harness `gen_fork_settings_golden.py:321`, `f_h_acceptance.py:212`, `gen_retrieval_goldens.py`, `q1_fake_gateway.py`, the `q1e_*` drivers;</li><li>tests `test_canonical_enrich.py:1209`, `test_canonical_{index,index_vision,query,vg}`, `test_prodbug_qdrant_write`, `test_q1e*`;</li><li>fixtures `probe_retrieve_goldens.json`, `recorded_requests.json`, `rc247_stages3_requests.json`, `vision_qdrant_bodies.json`, `fork_settings_golden.json`.</li></ul></li></ul> | slots → accepted reads | a missing key is refused by name on both sides (no default); a harness site left unchanged fails its suite loudly | U3 |
| U5 query | `forkquery.Dataset.VisionGeneration` and registry admission (`registry.go:243-247`) from one read (D3), filled into `FrameKB` (U4). The explicit SELECT in `DBStore.knowledgebases` (`route/store.go:104`) and the chat path (`FrameKBs`) select the column; a missing select would read 0 (sol r1 P7). The `labdata/selection.go:27` export name moves with U10 | dataset rows → names | read error: the query fails as a DB error does | U2, U4 |
| U6 lifecycle | purge, image ids, availability and point deletes (`vision_lifecycle.go:125,156,210`, `DropDatasetVision`) take an explicit generation plus legacy. The callers pass the current one; U9's gate failure passes the stamp. The delete list-and-drop after the row transaction (D7) needs a new `ListCollections` on the qdrant client | dataset row → names | drop error after the commit: logged and reported (D7 gap). An absent current collection is skipped as today | U1, U2 |
| U7 route bump | D1 in `fork_vision_settings.go`: delete the drop, the stage drop and the wipe; add the bump rule, S2, RC-332 and RC-333; compare-and-set `UPDATE knowledgebase SET vision_generation = vision_generation + 1 WHERE id = ? AND vision_generation = ?` inside `applyInTx`, with `settings_generation++` in the same transaction | request → row (+ bump) | count error, lock or compare-and-set failure: refuse, roll back, nothing saved | U1, U2 |
| U8 RC-357 | D6: post-commit converge, strict reader, D3 texts, RC-377 suffix, and RC-377's PageRank F-E port on the fork route only (strict `ErrIndexNotFound`, write-back; the shared helper and the upstream `UpdateDataset` unchanged; neon r3 F4) | commit → converged mode | deadline or stall: the committed save stands; the D3 text names the unconverged state; a repeat converges | U7 |
| U9 DONE gate | D7: `MarkCompletedIfGeneration(ctx, taskID, kbID, stamp)` in the task service (own transaction, event after the commit, D7's status table), called from `completeOrSettle` with the stamp from `pendingVisionStamp`; on a mismatch, `ErrVisionGenerationChanged` takes `runTask`'s mismatch branch: stamped purge, then `markFailed` | stamp + row → COMPLETED, or FAILED with no completion hooks | lock error: retried by the existing `backoff` (3 tries), then a transient error as today. A mismatch is `backoff.Permanent` (never retried) | U1, U3, U6 |
| U10 lab-data | export: the name from the row's `vision_generation`; import: `mapKnowledgebase` and the task map read the column; the manifest names carry the generation | rows → manifest | a column it neither reads nor drops fails as today | U1, U2 |
| U11 records | ledger checkpoint, register (RC-267/332/333/357/376/377/479 status, the corrected writer list), the rebase prompt and this plan's review record | – | – | all |
| U11b gN e2e | **The first step after U12's start**, before U12 is declared done. (sol r1 P7: before `--migrate` the new binary refuses to start, and the lab stack mounts the main checkout's sidecar, so no earlier run is real.) Uses a throwaway dataset (`feedback_lab_ingest_encodes_ok`): ingest an image page at g0, then delete the documents. Change a V7 input (bump to g1) and ingest again. Check that the points are in `…_g1_vision`, that the g0 collection got no new writes, and that a retrieval hits g1. Then delete the dataset; every owned generation is dropped, and the other datasets' collections are untouched. The e2e tier, or a scripted lab run recorded in the ledger | live stack → observed collections | any check fails: delete the throwaway dataset (no other dataset has bumped), then take U12's rollback | U12 |
| U12 deploy | preflight: 0 RUNNING ingestion tasks, 0 running `artifact_enrichment` task rows, a MySQL backup. Then stop the app, `--migrate`, swap the binary and the sidecar bytes, start; one retrieval smoke per test dataset; log scan | branch → lab live | any step fails: restore the old binary and the main checkout's sidecar bytes. The additive columns stay (the old code ignores them). **The rollback is valid only until the first bump.** Once any dataset is at g ≥ 1, the old code builds g0 names and loses that dataset's vision data. After a bump, the rollback first resets those datasets (delete and re-create) or is not taken | U0-U10, reviews (neon r3 F6) |

**Order:** U0 → U1 → U2 → {U3 → U4 → U5}, U6, U7 → U8, U9, U10 → U12 → U11b → U11. The records follow the
observed deploy and the gN e2e (sol r2 R2-6).

- **U11b's rollback precondition:** before taking it, `SELECT id FROM knowledgebase WHERE vision_generation > 0`
  must list only the throwaway dataset. Any other row makes the rollback unavailable (U12).

**U0 against R1:**

- R1 (parsers, RC-410, RC-417) is blocked on prod's RC-417 source commit. U0 is the `--all` pass over the rest of
  the delta, and the re-vendor enumeration orders R1 first.
- U0 starts only after R1's vendor commit is merged. If R1 stays blocked when this plan is approved, the operator
  decides whether U0 may absorb R1's files (an R1 re-plan), not this plan.
- Until then the P-RC267 units can be written and unit-tested in the worktree on top of a **local, uncommitted**
  trial vendor of the step-4 files. They are rebased onto U0 when it lands.

- U6, U7 and U10 need only U1 and U2, but they share no file with U3-U5. One implementer (`feedback_lead_implementer_
  pipelining`) works through them in this order. Parallel editing is not planned because U3, U5 and U6 meet in
  `forkrun`.

## 4. Pins (input shapes × paths; one pin per cell, written before the code; each mutation-checked)

| Unit | Cells |
|---|---|
| U1 | migrate on a DB without the column, with a NULL-able column, and with a wrong default; after each, and after a second migrate, `SHOW CREATE TABLE` shows `int NOT NULL DEFAULT '0'` (sol r2 R2-8). A start without the column refuses |
| U2 | every golden row against the codec, including R4 and R5 (empty `kb_id`). A builder that bypasses the codec is caught by a grep test over `"_vision"` literals outside the codec |
| U3 | the stamp equals the dataset value for G1, G2 and G5; G6 is 0; `rearmRow`, `Finish` requeue, hold release and `ArmBuild` re-arm re-stamp from the same read. A straddling read is impossible (one statement). A read error stops the run before the ledger. A gN backfill sends gN in its plan request and writes it into the verdict; an enrichment attempt whose queued verdict generation differs from the live one names every collection from the verdict, not from `profile` or `in.KB` (sol r2 R2-1; neon r3 F3) |
| U4 | each slot: present → used; absent → refused by name (Go and sidecar). The cross-boundary golden is byte-equal on both sides. `get_vision_generations`: an id absent from the frame is omitted (not a raise), an empty id is dropped, no ids → `{}` (sol r2 R2-9; neon r3 F5) |
| U5 | <ul><li>a multi-KB request with mixed generations, each dataset under its own name, in query, probe and answer;</li><li>the registry refuses another generation;</li><li>a bump between registration and the worker read, in each of the three modes, searches the old generation's empty or absent collection plus the dataset's legacy points, and raises no error (sol r2 R2-5)</li></ul> |
| U6 | purge, toggle and image ids at gN; delete drops g0..gN of its own dataset only, after the commit; a refused row delete drops nothing |
| U7 | <ul><li>each V7 input on 0 current points bumps (step 0 excepted), with `settings_generation` + 1 (the invariant), and clears the record;</li><li>0 current points plus the dataset's legacy points: a model or S2 change is refused, any other V7 change bumps (sol r2 R2-4);</li><li>with points:<ul><li>a model change is refused (full id, RC-332);</li><li>an S2 change is refused;</li><li>off→on is allowed;</li><li>a stage raise to 3 is refused whatever the schema (RC-333: the 3→2→3 cell on a schema with the global vector);</li></ul></li><li>the counts include the dataset's legacy points (a `kb_id` filter); points of another dataset in the legacy collection do not count;</li><li>step 0: vision off before and after, with model and sparse unchanged → no read, no bump;</li><li>an in-place change with points writes the record, and a following parse passes the record comparison (sol r2 R2-7);</li><li>a lost compare-and-set is refused;</li><li>an active run is refused;</li><li>no store write runs before the commit (a spy)</li></ul> |
| U8 | <ul><li>equal → no PATCH;</li><li>differing → PATCH, then read;</li><li>an unchanged resend over an unconverged collection → converges;</li><li>stall → UNCONVERGED text;</li><li>deadline → committed text;</li><li>strict reader rows (both vectors, collection level, mismatch)</li><li>RC-377: a PageRank store failure is reported and a same-value retry repairs it; an absent text collection is not success; errors after the commit carry the committed-save text, not "nothing else was saved";</li><li>the upstream `UpdateDataset` still tolerates `ErrIndexNotFound` and writes nothing back (neon r3 F4)</li></ul> |
| U9 | <ul><li>one pin per row of D7's status table (neon r3 F1): terminal rows → nil, no write, no event; STOPPING (matched and mismatched) → STOPPED through `settleToTerminal`, no stamped purge; RUNNING equal → COMPLETED; RUNNING with a lost compare-and-set → settled by the new status; RUNNING mismatch → no write; lock error → retried;</li><li>the stamped purge runs before `markFailed`, also when `markFailed` fails; a failed stamped purge does not stop `markFailed` (neon r3 F2);</li><li>`pendingVisionStamp` is cleared on the failure, completion-failure and mismatch branches;</li><li>an equal stamp → COMPLETED;</li><li>a bump between the last write and completion → FAILED with the text, the stamped generation purged, and no compile or enrichment event published (a spy);</li><li>the retry path: a mismatch on try 1 is not retried, and no "Task completed" log or event appears (`backoff.Permanent`);</li><li>a fork run that returns no stamp → error before completion;</li><li>non-fork tasks (nil stamp) → no gate;</li><li>`pendingCompileEvents` cleared on the gate failure;</li><li>a mismatch writes nothing in the gate transaction (the task stays RUNNING until `markFailed`);</li><li>the message: FAILED → Ack; `markFailed` failing → Nack, and the redelivery runs a fresh snapshot;</li><li>the "completed" event fires only after the commit;</li><li>the gate's FAIL pipeline log carries the re-parse text (sol r2 R2-2, R2-3);</li><li>a redelivered run carries its own new stamp;</li><li>a non-fork document is untouched;</li><li>EXPLAIN shows primary-key equality</li></ul> |
| U10 | export of a gN dataset ships gN; import maps the column; a prod table with the column imports |

## 5. Not taken (recorded gaps)

- Go sweep of stale generations (D2a/E4); orphaned drops after a failed post-commit drop (D7).
- E1 (chunk edits do not touch vision points; Go has no chunk sync of vision points, so there is no generation work)
  and E2 (no Go storage GC of vision collections).
- The toggle race (RC-430's second lab instance) and RC-479's importer rollback (D8).
- R2-1e's probe `retrieve` frame is covered by U4/U5 (the frame read). Its pure frames need nothing.

## 6. Review

- **This plan:** one sol pass (gpt-6.2-sol, `TIER: regular`), with a narrow brief:
  - D1 (bump and the deletions), D2 (carrier and the one-statement read), D4 (cutover and deploy order);
  - unit order and failure states;
  - pins against cells.
  - Findings go to `sol_r1_findings.md`.
- **The diff:** agy Neon and sol in the same turn with a byte-identical brief (handover item 4). Then one astra pass
  on U7, U8 and U9 (state machine and cross-process).

## 7. Review record

- **sol r1** (gpt-6.2-sol, `sol_r1_findings.md`, on r1b `ac53108c1`): **REVISE**, P1-P11 (P1, P2 High; P3-P7 Medium;
  P8-P11 Low).
  - The lead re-read the load-bearing evidence:
    - P1: `completeTask` wraps `completeOrSettle` in `backoff.Retry`, and `settleToTerminal` returns nil for FAILED;
    - P2: `install_kb_adapters` adapts only `get_by_ids`/`get_by_id` (`canonical_query.py:529-550`);
    - P6: the count at `vision.go:214` covers the whole collection;
    - P7: `DBStore.knowledgebases` at `route/store.go:104`.
  - All eleven are applied in r2, each marked "(sol r1 Pn)" in the text.
  - The reviewer also verified as clean:
    - D1's deletions against prod;
    - the two-counter bump as sufficient for the fences;
    - "only the fork parse task reaches `completeTask`" (`runTask` is the sole production caller; enrichment is
      dispatched at `ingestion_service.go:559`);
    - the lock order: the route locks the `knowledgebase` row `FOR UPDATE` before the profile, and no
      `ingestion_task` row.
- **sol r2** (`sol_r2_findings.md`, on the r1b→r2 diff; **review cap reached**).
  - **Verdicts:** Codex REVISE (two Highs); the reviewer agent SHIP WITH FIXES. The agent lowered R2-2 to Medium
    because it could not reproduce the race: the `FOR SHARE` lock holds while the compare-and-set commits.
  - **No finding reverses a decision.** R2-1..R2-3 are Medium specification completions; R2-4..R2-9 are Low pin, order
    and text edits.
  - The lead re-read R2-1 (`enrichment.go:901,942-955`; `enrich.go:206`) and R2-2 (`MarkCompleted` returns nil on a
    FAILED task and emits inline, `ingestion_task_service.go:584-597`).
  - **All nine are applied in r3, unreviewed, marked "(sol r2 R2-n)".**
- **Binding on the implementation (recorded gaps; the operator decides between going ahead with them and another
  round):**
  - The r3 corrections were not reviewed. The diff review must check:
    - U9's `MarkCompletedIfGeneration`: event after commit, no write on a mismatch, the `markFailed` route and its FAIL pipeline log, the Ack/Nack cells;
    - the backfill's wiring of the generation into its plan request and verdict.
  - The astra pass on U7, U8 and U9 (§6) is the second check of these.
  - **Remaining risk:**
    - regressions of the plan text: none known after r3;
    - pre-existing in the code: the gen-0 names everywhere; dataset and user delete dropping before the row
      transaction (RC-479); the toggle race (RC-430 lab residual); the importer rollback gap.
- **r3b** (lead with the advisor, post-cap, unreviewed). Consistency fixes:
  - D2's carrier restated as a choice (the frame adapter removed the "forced" reason);
  - `narrow_models` reads the live `information_schema`;
  - enrich's name source is the verdict;
  - U9 writes nothing on a mismatch and routes FAILED through `markFailed`. The message settles by the database
    status (FAILED → Ack, otherwise Nack), and the r3 read-back is dropped;
  - RC-377 is taken in full (F-E port).
- **Neon r3** (agy `gemini-4-neon-high`, `neon_r3_findings.md`, on the r2→r3b diff). The round was the operator's
  choice on 2026-12-05, beyond the two-round cap. The verdict was **APPROVE WITH CHANGES**: F1 High, F2-F4 Medium,
  F5-F7 Low.
  - The lead re-read every finding and its sub-claims against the code:
    - F1: `emitLifecycleEvent` is unexported in `internal/service` (`:172`), and the caller is in
      `internal/ingestion/service`. `GetByIDForUpdate` and `UpdateStatusIfCurrent` take a `tx`.
    - F2: `runDocumentTask` is `func(ctx, task) error` with 63 test references. The run lease spans settlement
      (`ingestion_service.go:587-597`, `:651`). The prior-run purge is `PurgeDocument` by document.
    - F3: `enrich.go:110` reads the profile; the parse run writes the G2 verdict from its `Output`
      (`runner.go:445`, `fork_enrichment.go:28-35`).
    - F4: the helper has the two callers named, and prod writes back at `dataset_api_service.py:1096-1102`.
    - F5: the adapter raises at `canonical_query.py:539`; prod filters empty ids at `knowledgebase_service.py:497`.
    - F6 and F7: as stated.
  - **Applied in r3c, each marked "(neon r3 Fn)":**
    - D7's gate is a service-owned transaction with a status × generation table (F1);
    - the stamp travels in a pending slot, not a signature change; the stamped purge runs first, regardless of
      `markFailed`; the retry rationale is restated (F2);
    - U3 names the backfill and its pins, D2 says "no generation read", and D3 lists the parse run as a G2 writer
      (F3);
    - RC-377's PageRank port is fork-route-only (F4);
    - the adapter contract and its pin move to U4 (F5);
    - U12 needs U0-U10 (F6);
    - D2's importer wording (F7).
  - **r3c's own text is unreviewed.** The diff review must also check:
    - D7's status table against `completeOrSettle`/`settleToTerminal`, including the lock-order survey;
    - `pendingVisionStamp`'s clears;
    - the fork-route-only PageRank port and the upstream caller's pin.
  - No finding reverses D1-D7. The remaining risk is unchanged from sol r2, plus the STOPPING-mismatch cell, which
    joins the recorded orphan gap.
- **Operator approval (2026-12-05):** r3c is approved as written, with the gaps above binding on the diff review.
  R1 is still blocked (prod RC-417 is not in prod main), and the operator kept §3's default route: U1 onward is
  written and unit-tested in `/home/jo/rf/ragflow_go-prc267` on a local, uncommitted trial vendor of the step-4
  files, then rebased onto U0 when R1's vendor commit lands. U0 does not take over R1's files.
- **U3 design amendment (lead, 2026-12-06; `u3_design.md` r2, sol `u3_sol_r1_findings.md` APPROVE WITH CHANGES,
  F1-F9 applied).** It reassigns work between units and changes no decision D1-D7. The U3 and U4 rows above are
  read with it:
  - **C1:** the plan request's `vision_generation` moves from U3 to U4, for the run and the backfill. So does the U3
    pin "a gN backfill sends gN in its plan request". The plan `scope` is a closed set, so the key can only go with
    U4's sidecar slot.
  - **C4:** the `forkTask` key moves from U3 to U4, with the four goldens that bind `forkTask` output
    (`go_vision_index_request.json`, `go_toc_index_request.json`, `go_parse_request_image.json`,
    `go_parse_request_extras.json`) and the open-set check of every task-dict reader (parse, admit, index, enrich).
    U4 decides whether the key goes on every `forkTask` output or only on the index and enrich dicts.
  - **G1:** the abstain export (`forkeval/abstain`, dry-run enrichment gateway) is a name site this plan did not list.
    Its Go side is in U3. U4 re-checks, against the committed step-4 vendor, that the sidecar export reads no
    generation.
  - **C3:** an enrichment verdict without the key decodes to g0. This binds U10: if U10 ever imports `task` rows,
    it must write the verdict's generation.
  - The other two clarifications are internal to U3: C2 adds a separate `ProfileSnapshot` read beside `Profile`, and
    the no-`Knowledgebase.VisionGeneration`-read rule comes with decoy pins.
- **U7 design amendment (lead, 2026-12-07; `u7_design.md` §2, recorded on close per its §5).** The design departs
  from the PLAN text in C3-C7. It changes no decision D1-D7; the U7 and U8 rows above are read with it:
  - **C3:** D8's RC-333 row says "schema read for the stage raise". U7 follows D1 and §4 ("whatever the schema"): it
    makes no schema read, and `VisionCollectionState` is deleted.
  - **C4:** the RC-377 suffix goes in U7 with `ran()`, since no store step runs before the commit. U8 keeps only the
    committed-save texts.
  - **C5:** §4's "off→on is allowed" means the sparse mode (prod step 3), not the enable flag. Turning vision on
    with points is an in-place change unless the stage rule refuses it.
  - **C6:** these behaviour changes go beyond D1's list and follow prod's order:
    - a change with chunks but 0 vision points and no collection now bumps;
    - a model change with points answers with prod's point-count text;
    - a V7 change with vision off and a model or sparse change makes the reads (prod's inert rule).
  - **C7:** the record decision's `!present` arm becomes the bump arm. Step 0 keeps the record without a read, so a
    non-V7 change no longer clears the record when the collection is absent; the run gate re-records on an absent
    collection.
  - **Review closed:**
    - sol r1 (`u7_diff_sol_r1.md`), F2 fixed in `666ee6021`;
    - sol r2 (`u7_diff_sol_r2.md`), register text only;
    - the single astra pass (`u7_diff_astra.md`), RC-544 recorded, W4 and R5 text corrected.
  - **Register entries done:** RC-534 to RC-544, with RC-544 binding on the U9 design. Disposition:
    `u7_implementation.md`, "Sol r2 and the astra pass".
- **U0-U6 (2026-12-06 to 2026-12-07).**
  - U0, the R2 vendor pass at prod `de13f98db`: records in `audits/u0_revendor_20261206/` (gate `u0x_record.md`, sol
    r1 APPROVE WITH CHANGES). `prc267/go` was rebased onto it (`rebase_u0/record.md`, sol r1 APPROVE WITH CHANGES, sol
    r2 SHIP; id map `rebase_u0/idmap.txt`).
  - U1 and U2 have no review record of their own. Their pins and mutants are in `handover_20261206_lab_next.md`
    (U1: 10 killed; U2: 38 killed). Their code is reviewed only through the later unit diffs that build on it.
    This is a recorded gap.
  - U3 (`u3_design.md` §6): sol and Neon diff r1, both SHIP WITH FIXES.
  - U4 (`u4_implementation.md`): sol r2 SHIP.
  - U5 (`u5_implementation.md`): sol r1 SHIP WITH FIXES.
  - U6 (`u6_implementation.md`): sol SHIP WITH FIXES, plus U6-DIFF-01 SHIP. Its G1 residuals are RC-536 and RC-556.
- **U8 design amendments (lead, 2026-12-07; `u8_design.md` A1-A9, Q1-Q6).** These change no decision D1-D7:
  - the fork route's PageRank store write is split out of the shared helper, and the upstream `UpdateDataset` is
    unchanged (A3);
  - the converge rule and the texts are Go functions pinned by the fork-settings golden (A4, U8-G);
  - Binding 5: `vision_quantization` leaves the lab's null rule (A5);
  - a PageRank failure after the commit answers 102, following prod (A6). The response read's failure answers
    "Database operation failed" with the converge text (A9);
  - Q6 (a failed write-back is not repaired by a same-value retry) is accepted as a recorded gap, as in prod.
  - Review: sol design r1; Neon diff r1 SHIP WITH CHANGES, astra SHIP WITH FIXES (RC-545's two-failure residual),
    Neon r2 SHIP. The deploy was deferred to U12 (`u8_implementation.md`, "Deploy: deferred to U12").
- **U9 design amendments (`u9_design.md` §2, C1-C5).** They change D7 only:
  - no stamped purge in the ingestor; `purgeDocumentAt` deletes at every ledger and enrichment generation (C1);
  - the task row is locked before `knowledgebase` (C2);
  - the dataset id comes from the locked task row (C3);
  - added cells for an absent row and CREATED/SCHEDULED (C4);
  - the lost compare-and-set cell is dropped (C5).

  RC-544 is taken (§4). RC-545's two-failure residual is not (§5).

  Review: Neon design r1 REVISE, then r2 APPROVE WITH CHANGES. Diff: astra on S2/S3 found nothing; Neon r1 SHIP WITH
  CHANGES; Neon r2 SHIP (`u9_implementation.md`). The residuals are RC-557 and the P13 run-level bypass below.
- **U10 (`u10_design.md` r1, `u10_implementation.md`).** Neon design r1 APPROVE WITH CHANGES. Neon diff r1 and r2
  both SHIP. It closes RC-554 and binds the export name to the row's generation. U3's C3 needs no action: U10
  imports no `task` rows.
- **U12 deploy (2026-12-07, `u12_deploy/README.md`): DONE.**
  - Operator decision the same day: no tool rollback of the 2026-10-11 prod4 import is needed. After U12 the U10
    tool refuses that rollback; the way back is a fresh export and import, or a lab reset.
  - `dc7968e27` was merged and fast-forwarded into the lab main. Binary `52c0f452…` (LLD 20.1.8) was deployed with
    `--migrate`.
  - The U12 rollback (the old binary and the `fcb435cd2` sidecar bytes) stays valid while
    `MAX(knowledgebase.vision_generation)` is 0. It is 0 after U11b and after the U11 smoke.
- **U11b (`u11b/README.md`): PASS on run 2.** Every gN behaviour of the row was observed live. Its step-6 FAIL is a
  check-design error, not re-run: the shared tenant text collection held the throwaway's chunk.
- **U11 records (2026-12-07, `u11/README.md`).**
  - U8's deferred smoke item ran live and PASSED: an in-place int8 converge with points, the dataset kept at g0,
    `vision_hit` retrieval, and no `RC-357` log line.
  - Register (main `bab860360`):
    - the U12 deploy moves;
    - per-entry statuses for RC-267 (with the corrected writer list), 332/333, 357, 376, 377, 479, 430, 493, 536,
      544 and 545;
    - new entries RC-555 (D), RC-556 (C) and RC-557 (C).
  - Ledger checkpoint and rebase-prompt entries: see the same U11 commit series.
  - **Residuals carried, with where each now lives:**
    - Q6 and the A-B-A case: RC-377 and RC-545 (C).
    - RC-545's two-failure residual: RC-545 (C). The relay of its amendment to prod still waits for the operator.
    - The §3.2 W4 residual and the W4-class enrichment-generation overwrite: RC-557 (C).
    - RC-493: its trigger fired. It stays C with a new trigger.
    - **P13 run-level bypass** (test gap, not a defect): a mutant that bypasses `runStamp` in `runForkDocument` is
      not pinned, because there is no `Runner` seam (`u9_implementation.md`, lead decision). Recorded here only.
    - **U10 E4 lax-parse mutant**: equivalent at the `Exporter.run` level (`u10_implementation.md` row 3). This is a
      note, not an action.
    - **U12 smoke gap**: no g0 vision read on the existing datasets is shown after U12, since U12's smoke recorded
      counts only. The U11 smoke shows a g0 vision read on a throwaway dataset after U12 (`vision_hit` at g0), on
      the same code path.
    - The PLAN §5 gaps stand as listed there.
  - The RC-333 and RC-332 relay to prod (§2, line 129) waits for the operator's OK, with the RC-545 amendment.
  - PLAN D8's RC-333 row ("schema read") is superseded by U7 C3: no schema read is made.
