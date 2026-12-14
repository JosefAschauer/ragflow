# RC-650 X6 implementer brief (lead, 2026-12-14, session 14g): dirty recompile of a fork document, fenced by the run lease; RC-735

X6 builds two specs:
- the main design `rc650_fix_design_20261213.md` §X6, which gives the binding and loader choice and pins P6.1-P6.4;
- the fence page `rc650_x6_fence_design.md` revision 3, Design C, which gives the pre-check, the snapshot, the write
  window, the MAP base compare, RC-735, and pins P6.5-P6.18.

This brief settles what those two leave open against the code as it stands (section "Decisions"). Class: RC-650 is A
and RC-735 is B.

The work runs under the scripted-steps workflow. Run the fixed command list in order. Each gate command prints `ok`
lines, or one `STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then open only
the log it names.

**Challenge the brief.** If a hard fact below does not match the code, or a prescribed assertion would still let a
plausible wrong implementation pass, say so under "Brief challenges". Fix it if the fix stays inside SCOPE. Otherwise
stop and report it. An empty section is a valid answer.

**Code lookup rules.** Look code up in this order:
1. CodeGraph first, in the worktree, which is indexed: `codegraph explore/node/callers/impact`.
2. Serena `find_referencing_symbols` for callbacks and method values.
3. Grep or Read for literals.

## Hard facts (lead-read this session at spike `3fe6c9f38e`)

### The unit

- **Worktree** `/home/jo/rf/ragflow_go-rc650x6`, branch `rc650/x6`, at `3fe6c9f38e`. It is CodeGraph-indexed (`codegraph
  init`, 8,859 files). It is not bind-mounted anywhere. **The unit ends at a commit on `rc650/x6`.** The lead merges and
  deploys it.

### The dirty compile today

- **`compileDirtyWikiDocument`** (`internal/ingestion/task/knowledge_compiler_wiring.go:198-282`) is installed by
  `knowledge_compile.SetWikiDirtyCompiler` (`:95`). It runs in these steps:
  1. It reads the document (`:212`). Not found returns nil (`:214-216`).
  2. Moved or disabled goes to a full delete (`:219-221`).
  3. It takes params from `loadWikiCompilerParams(doc)` (`:222`), which reads `doc.ParserConfig`.
  4. It resolves template ids with `resolveWikiTemplateIDs` (`:226`, body `:333-367`); the wiki-kind filter is
     `:351-366`. None means a full delete (`:230-232`).
  5. It loads the dataset (`:233`) and sets the embedding model (`:237`, `knowledgeCompilerEmbeddingModelForDataset`,
     `knowledge_compiler_embedding.go:24`).
  6. It loads the sources with `loadActiveSourceChunks` (`:238`, body `:369-408`), on `kcWiringDeps.SourceEngine`. None
     means a full delete (`:242-244`).
  7. Per template, it calls `knowledgecompiler.NewKnowledgeCompilerComponent("Compiler", params)` and then `Invoke`
     with `wiki_incremental: true` (`:249-265`).
  8. It needs exactly one active state per template (`:276-278`).
  9. It ends in `replaceDirtyWikiProducts(..., false)` (`:281`).

  **No fork logic exists in this path yet.** A fork document therefore finds no binding, and it is fully deleted.
- **`replaceDirtyWikiProducts`** (`:428-465`) writes and publishes:
  - The revision, `running` and owner check runs under the dirty-row lock (`:430-456`). A claim that is not current
    returns nil without writing.
  - `knowledge_compile.PublishCompleted(..., ["wiki"], [kc.TaskTypeWiki])` runs after the transaction (`:464`).
  - `replaceLockedDirtyWikiProducts` (`:467-…`) writes on `kcWiringDeps.Engine`, the compile store. The incremental
    path calls `dirtyWikiPlannedSlugs` (`:471`).
- **`processWikiDirty`** (`internal/ingestion/knowledge_compile/wiki_dirty.go:241-280`) settles the claim:
  - A nil error deletes the row at (revision, owner) (`:263-266`).
  - Any error re-pends it at `+20s` with `error_msg` (`:268-279`).

  The worker runs in the ingestor (`knowledge_compile/service.go:164`, `Provision`), the same process that holds fork
  run leases.
- **`kcWiringDeps`** (`:72-76`, set by `InitKnowledgeCompilerDeps` `:86-90`) has three fields:
  - `SourceEngine` is the process engine, the router on the lab.
  - `Engine` is `engine.CompileStore(eng)`.
  - The compile's MAP store is `knowledge_compile.NewWikiMapVersionStoreWithVectorSizeResolver(kcWiringDeps.DB,
    kcWiringDeps.Engine, …)` (deps resolver `:878-887`).

### Fork binding and fork sources

- **Fork binding (X2):** `forkprofile.ReadCompileBinding(ctx, db, tenantID, kbID, docID) (CompileBinding, error)`
  (`internal/forkprofile/compile_binding.go:42-48`). `CompileBinding{TemplateIDs, LLMID}` returns the template ids in
  prod's order and does **no wiki-kind filtering**. It returns the zero binding for "no profile", for "fork mode off"
  and for "unbound". The main design's name `forkCompilerParams` does not exist.
- **Fork profile:** `forkprofile.Of(ctx, db, kbID)` (`internal/forkprofile/forkprofile.go:46-51`) returns nil when
  fork mode is off, with no DB read. Unit tests run with fork mode off unless they call `forkmode.Set(true)`
  (`internal/forkmode/forkmode.go:57`, returns a restore func).
- **X5's compile** (`task/fork_compile_run.go:66-205`) is the reference shape:
  - its params are `{"compilation_template_id": id}`, plus `"llm_id"` when `binding.LLMID != ""`;
  - its inputs are `chunks, tenant_id, dataset_id, kb_id, doc_id` and `lang` (when the dataset language is not
    empty).
  - It reads and puts the MAP state under L with no compare (`:179-196`).
  - **X6 does not change this file.** The gate's ALLOW leaves it out.
- **Fork loader (X4):** `loadForkSourceChunks(ctx, source, tenantID, datasetID, docID)` (`task/fork_compile.go:52-82`):
  - It filters `{doc_id: <string>}` (`:218`).
  - It keeps rows client side: `available_int` missing, null or ≥ 1; empty `compile_kwd` and `artifact_group_kind`.
  - It restarts when `Total` drifts, at most 3 attempts.
  - It sorts by `chunk_order_int, page_num_int, top_int`.
  - It sets `row["text"] = content_with_weight`.

### Lease and MAP state

- **Lease:** `forkrun.HoldRunLease(ctx, docID, owner) (context.Context, func(), error)` (`internal/ingestion/forkrun/lease.go:43-49`).
  - It returns `ErrLeaseUnavailable` when the lock is held after the 1 s wait (`vg_lease.go:154-156`). Other errors
    pass through, for example a missing Kvrocks client from `RunLocks` (`lease.go:33-39`).
  - `forkrun.RunLocks` is a package var that tests replace. Its `Lock` interface is `AcquireWithin`, `Renew` and
    `Release` (`lease.go:12-16`).
  - The lease ctx derives from the caller's ctx.
- **MAP read in the compile:** `wikiPipeline.runVersionedMap` (`component/knowledge_compiler/wiki/wiki_map_cache.go:40-64`)
  computes `p.activeStateKey` (`:46-49`). It reads the stored payload once with `GetWikiMapActiveState` (`:51-61`); an
  empty or absent row gives `nil`.
- **MAP state output:**
  - `buildActiveMapState` (`wiki/wiki_incremental_state.go:116-131`) builds the returned `common.WikiMapActiveState`.
  - The pipeline keeps it in `p.pendingActiveState` (`wiki.go:115`, `:458`) and adds it to the output at `wiki.go:346-347`.
  - The component encodes it across the eino boundary with `wikiActiveStateValues` (`component/knowledge_compiler/component.go:311`),
    which writes five fixed keys.
  - `wikiActiveStates` (`task/pipeline_executor.go:1173-1228`) decodes it. That decoder is shared by the pipeline, X5
    and the dirty path.
  - The struct is `WikiMapActiveState{Key, TenantID, DatasetID, DocumentID, Payload}` (`component/knowledge_compiler/common/deps.go:208-214`).
- **MAP store:** `wikiMapVersionStore.GetWikiMapActiveState` (`knowledge_compile/wiki_map_store.go:48-71`) searches `{id:
  [key], type_kwd, available_int: 0}` and returns `content_with_weight` or nil. `PutWikiMapActiveState` (`:73-100`)
  stores `Payload` only, so a new struct field is not persisted.

### Chunk remove (RC-735)

- **`RemoveChunks`** (`internal/service/chunk/chunk.go:1810-1904`) runs in this order:
  1. the engine delete (`:1860`);
  2. when `deletedCount > 0`: `decrementChunkStats` (`:1866-1868`, which returns an error **before** the mark);
  3. `chunkHistoryVersion` (`:1884-1887`, which returns an error before the mark);
  4. the tombstones;
  5. `s.markWikiDirty(ctx, targetTenantID, doc.KbID, req.DocID, req.ChunkIDs, historyVersion)` (`:1901`).

  Seams: `decrementChunkStatsFunc` (`:2573-2576`) and `markWikiDirtyFunc` (`:122`, `:2324-2326`). Under `!ee`,
  `chunkHistoryVersion` is a plain stub that returns `(0, nil)` (`stub.go:36-38`). So in this tree the version-error
  return cannot be reached, and `historyVersion` is always 0. The switch's mark is at `:1445`.

### Test doubles and the gate

- **Test doubles to reuse or copy:**
  - `dirtyWikiReconcileSetup` (`task/knowledge_compiler_wiki_reconcile_test.go:118-…`) builds a SQLite DB with the dirty
    row (`document`/`dataset`/`tenant`, revision 2, running), an engine double and a publisher double.
  - That engine double's `Search` **fatals** on any filter other than `doc_id: []string{"document"}` with
    `available_int` 0/1 (`:37-45`). So the fork loader's `{doc_id: "document"}` needs its own double in `rc650_x6_test.go`.
  - X5's qdrant fixture `x5QdrantSetup` (`task/rc650_x5_qdrant_integration_test.go:42-…`) has a real component, a
    fake chat and the real MAP store. Raw-HTTP planting is `x1bSetup` (`rc650_x1b_qdrant_integration_test.go:48-…`; the type `x1bEnv` is at `:37`).
  - In-memory lock patterns: `exclusiveLocks` and `hookLock` (`forkrun/purge_test.go:250`, `lookahead_test.go:959`). They are test files of another package: **copy** the pattern, do not import it.
- **Engine call-site inventory:** `TestRC650X1P2_SiteInventory` (`internal/engine/compile_sites_test.go:290`) scans
  `ingestion/task` among others. It fails on a new call of `Search`, `InsertChunks`, `DeleteChunks` or another chunk
  verb that has no row in `internal/engine/testdata/compile_sites.tsv`. X6 needs none: it calls `loadForkSourceChunks`
  and a store's `GetWikiMapActiveState`, and neither is a verb. The tsv is not in ALLOW, so a new site is a STOP.
- **Gate** `$S/x6_gate.sh` (subcommands `go`, `unit [tk|kw|kc|kd|ch|en]`, `qdrant`, `mutants`). Read its header once.
  For the lead's base dry run, see "Dry run".

## Decisions (what the specs leave open, settled here)

### D1. The fork choice point

In `compileDirtyWikiDocument`, after the document read (not found → nil, as today), call `forkprofile.Of(ctx,
kcWiringDeps.DB, request.DatasetID)`:
- An error returns `fmt.Errorf("Wiki dirty compile: read the fork profile: %w", err)`, and the row re-pends.
- A nil profile keeps today's code **unchanged**: no L, and the lock factory is never called.
- A profile goes to the new `compileDirtyForkWikiDocument(ctx, request)` in the new file
  `task/wiki_dirty_fork.go`.

The fork choice uses the dirty row's dataset, `request.DatasetID`. A document moved out of it is fully deleted under L
(step 3.1).

### D2. Binding and params

The snapshot's binding is read in two steps:
1. `forkprofile.ReadCompileBinding(ctx, kcWiringDeps.DB, request.TenantID, request.DatasetID, request.DocumentID)`.
2. Its template ids are restricted to wiki kinds by a helper `wikiTemplateIDs(ctx, ids []string) ([]string, error)`.

Extract that helper from `resolveWikiTemplateIDs` `:351-366`. Both paths call it. It returns ids in **database order**, exactly as the filter does today (`id IN ?`, no ORDER BY). The non-fork path therefore stays unchanged. The fork path then keeps `binding.TemplateIDs` in binding order, restricted to the helper's set (Terra r1 F5). Valid status and kind `wiki` or
`wiki_page` (case-folded), which includes the `Config["kind"]` override, keep today's semantics. Also:
- Keep prod's order of the binding in the compile loop. Only the digest sorts the ids.
- Params per template are exactly X5's: `{"compilation_template_id": id}`, plus `"llm_id": binding.LLMID` when not empty.
- Inputs are X5's (`chunks, tenant_id, dataset_id, kb_id, doc_id`, and `lang` when the dataset language is not empty)
  **plus `wiki_incremental: true`** (the dirty path's incremental reconcile).
- The embedding model goes into the ctx as today (`:237`), from the dataset in the snapshot.

`lang` is a compile input that is not in the digest. That is named residual **R11**, the same class as R8: a language
edit marks nothing dirty.

### D3. The compile seam

Add one package var in `knowledge_compiler_wiring.go`:

```go
dirtyWikiCompile = func(ctx context.Context, params, inputs map[string]any) (map[string]any, error)
```

Its default is `NewKnowledgeCompilerComponent("Compiler", params)` followed by `Invoke(ctx, kcWiringDeps.DB, inputs)`.

- Both paths call it: the non-fork loop `:254-265` and the fork path. The non-fork path's behaviour is unchanged.
- Fork-path cells replace it so that they can count calls, assert that L is free, and put MAP payloads.
- The qdrant cells keep the real default.

### D4. Lease seam and window

Add these in `wiki_dirty_fork.go`:

```go
var holdDirtyRunLease = forkrun.HoldRunLease
var wikiDirtyWriteWindow = 2 * time.Minute
var errDirtyRunLeaseHeld = errors.New("wiki dirty compile: the document's run lease is held")
var errDirtyInputsChanged = errors.New("wiki dirty compile: the inputs changed before the write")
```

- The owner is `"wikidirty:" + request.Owner`.
- Map `errors.Is(err, forkrun.ErrLeaseUnavailable)` to `errDirtyRunLeaseHeld`, both at the pre-check and at the window.
  Any other `holdDirtyRunLease` error is returned wrapped.
- The pre-check takes L and releases it at once.
- The window runs in this order:
  1. take L;
  2. `wctx, cancel := context.WithTimeout(leaseCtx, wikiDirtyWriteWindow)`;
  3. `defer release()`; `defer cancel()`;
  4. run every re-read and the write with `wctx`.

  The release is deferred, so it runs after the publish inside `replaceDirtyWikiProducts`.

### D5. The snapshot S and its digest

S is read **before any branch decision**, on every branch. The branch decision and the compile use S's values; there
are no second reads. S holds:
- `docFound`, `doc.KbID`, `doc.Status`;
- the wiki template ids, sorted for the digest;
- `LLMID`;
- the embedding model id, from `dao.NewKnowledgebaseDAO().GetByID(ctx, kcWiringDeps.DB, request.DatasetID)` and
  `knowledgeCompilerEmbeddingModelForDataset`. A load error returns an error;
- the sources from `loadForkSourceChunks(ctx, kcWiringDeps.SourceEngine, request.TenantID, request.DatasetID,
  request.DocumentID)`, loaded on every branch.

The digest is the lowercase hex sha256 of `json.Marshal` of one struct. Its fields come in a fixed order: kb id,
status (nil-safe string), sorted template ids, LLM id, embedding model id, and the ordered list of `[id,
content_with_weight]` pairs, exactly as passed to the compiler.

The branches:
- moved, disabled, no wiki template, or no source rows: a full delete through the window, with
  `replaceDirtyWikiProducts(wctx, request, nil, nil, nil, nil, true)`;
- otherwise: the compile, and then the window.

### D6. The window body (page step 3)

Under L, the window runs these steps in order:
1. Re-read the document. Not found → return nil (no write, no publish). Moved → the full delete under this L. Then
   re-read the rest of S with the same readers and `wctx`; a digest mismatch → `errDirtyInputsChanged`.
2. On the compiled path only, the MAP base compare. Build a store on `kcWiringDeps.Engine` the way
   `putWikiActiveStates` does (`:707-727`). For each active state the compile returned, read
   `GetWikiMapActiveState(wctx, state.TenantID, state.DatasetID, state.Key)` and hash it as in D7. If the hash differs
   from `state.BaseSHA256` → `errDirtyInputsChanged`.
3. `replaceDirtyWikiProducts(wctx, …)`, with the compiled path's args exactly as `:281` passes them.

### D7. The base-hash carrier (page step 3.2; a wire shape, pinned on both sides)

- **Field:** `BaseSHA256 string` on `common.WikiMapActiveState`.
- **Hash:** `""` when the payload read was empty or absent. Otherwise the lowercase hex sha256 of the exact bytes that
  `GetWikiMapActiveState` returned.
- **Set in `runVersionedMap`:** store it on the pipeline (a new field `activeStateBaseSHA256`) at the read
  `:51-61`, from the raw `payload` **before** it is unmarshalled.
- **Copied** into the state by `buildActiveMapState`.
- **Encoded:** `wikiActiveStateValues` adds the key `"base_sha256"`.
- **Decoded:** `wikiActiveStates` reads `"base_sha256"` when it is a string, and leaves `""` when it is absent. The
  `[]kccommon.WikiMapActiveState` case passes the field through.

The pipeline and X5 ignore the field. `PutWikiMapActiveState` does not store it.

### D8. RC-735

In `RemoveChunks`, both error returns after a delete that removed rows mark first, with source version 0:
- the stats return `:1866-1868`;
- the version return `:1884-1887`.

Use the same call with `0` for `historyVersion`. The happy path keeps its line `:1901` unchanged (KEEP). The
pinnable part under `!ee` is the stats branch (X6P13). Two parts are **named unpinned clauses**: the version-error
mark (unreachable, `stub.go:36`) and "0 vs `historyVersion`" (both are 0). They are written for parity and listed in
the report. There is no mutant for them.

### D9. R5

Read `dirtyWikiPlannedSlugs` and `replaceLockedDirtyWikiProducts`. Report whether the next incremental attempt removes
rows that an attempt which failed midway left behind (page step 5). That is a finding in the report, not a code change.

## Cells (one pin per cell; test names `TestRC650<cell>_<Words>`)

### Fixture

- **Lock:** an in-memory lock replaces `forkrun.RunLocks` and is restored in `t.Cleanup`. It records the factory calls
  and the holder per key. It has an `onAcquire` hook that runs after a successful acquire, and a way to mark the key
  held by another owner.
- **Lease ctx:** the cells that need a lease ctx replace `holdDirtyRunLease` with a func that returns a ctx the test
  cancels.
- **Fork profile:** `forkmode.Set(true)` and a `fork_dataset_profile` row. The binding is a `fork_document_config` row
  with `compilation_template_group_id` → a group → templates. Read `compile_binding_test.go` for the minimal rows.
- **Engines:** a source engine double that serves `{doc_id: "document"}` pages and returns `ctx.Err()` once its ctx is cancelled (X6P7e depends on that: Terra r1 F7); this is **the engine below the
  loader**. The compile store double answers the MAP get and records writes.

### Cell table

| Pkg key | Cell | Setup → assertion |
|---|---|---|
| tk | X6P1 | Bound fork doc with these source rows: available; `available_int` 0; `available_int` missing; `artifact_group_kind` set; `compile_kwd` set, with order values out of order. The seam returns one wiki page and one state, with `BaseSHA256` = the stored hash. Assert: the seam saw the fork loader's selection in sort order (the available and the missing row only); the page was inserted on the compile store; publish was called once; nil returned; L is free afterwards |
| tk | X6P3 | (a) fork mode on, no profile; (b) fork mode off. The doc's `ParserConfig` binds a wiki template. Assert: the lock factory is never called; the seam sees the legacy params from `ParserConfig` |
| tk | X6P3w | The fork binding has a wiki template, a non-wiki template and `llm_id`, and the dataset has a language. Assert: the seam is called once, for the wiki id, with params exactly `{compilation_template_id, llm_id}` and inputs with `wiki_incremental: true` and `lang` |
| tk | X6P4 | Bound fork doc; the seam bumps the revision (`BumpWikiDocumentDirtyRevision`). Assert: no insert, no publish, nil |
| tk | X6P5 | L is held by another owner at the pre-check. Assert: `errors.Is(err, errDirtyRunLeaseHeld)`, 0 seam calls |
| tk | X6P6 | L is free at the pre-check; the seam marks it held. Assert: the sentinel, no insert, no publish |
| tk | X6P7 | The seam changes one source row's content and returns. Assert: `errDirtyInputsChanged`, no insert, no publish |
| tk | X6P7b | The `onAcquire` hook of the window's acquire changes a source row. Assert: the same as X6P7 (kills a re-load before taking L) |
| tk | X6P7c | The hook keeps the ids and changes `content_with_weight`. Assert: the same |
| tk | X6P7d | The hook swaps two rows' `chunk_order_int`, with the same ids and content. Assert: the same |
| tk | X6P7e | The lease seam returns a ctx that is cancelled during the re-load, with the parent live. Assert: an error, no insert, no publish |
| tk | X6P7f | Bound fork doc. The seam asserts that L is free (a second owner can acquire it) while it runs. Assert: the seam was called once, the page was inserted, publish was called once, nil returned (Terra r1 F1: on base the unbound path never calls the seam) |
| tk | X6P8 | The publisher blocks, for **at most 2 s** (a test-set bound, then `t.Errorf`). While it blocks, another owner's acquire fails; after it returns, L is free |
| tk | X6P9 | (a) `wikiDirtyWriteWindow` = 1 ms, and the compile-store insert waits for ctx done, **bounded at 2 s** (then `t.Errorf` and return an error, so that a mutant without the deadline fails the cell by name instead of hanging the package: Terra r1 F2). (b) The lease ctx is cancelled at the write, with the parent live. Assert for each: an error, no publish |
| tk | X6P10a | An unbound fork doc with source rows, inputs stable. The engine double's delete asserts that L is held. Assert: the full delete ran, nil |
| tk | X6P10b | The same for a disabled doc (status "0") |
| tk | X6P10c | Unbound at S; the hook binds a wiki template. Assert: `errDirtyInputsChanged`, no delete, no publish |
| tk | X6P11a | The seam reads the stored payload, reports its hash, then puts a new payload under that key. Assert: `errDirtyInputsChanged`, no insert, no publish |
| tk | X6P11b | The hook puts a new payload under the key. Assert: the same |
| tk | X6P11e | `wikiActiveStates` decodes `base_sha256` from both the `[]map[string]any` and the `[]any` forms; absent gives `""` |
| tk | X6P12 | The hook deletes the doc row, with the source selection empty. Assert: nil, no write, no publish |
| tk | X6P15 | The hook changes the binding's `llm_id`. Assert: `errDirtyInputsChanged` |
| tk | X6P16 | The hook changes `doc.KbID`. Assert: the full delete (no compiled insert), L held at the delete, nil |
| tk | X6P17 | The hook sets the status to "0". Assert: `errDirtyInputsChanged` |
| tk | X6P18 | The hook changes the dataset's embedding model. Assert: `errDirtyInputsChanged` |
| kw | X6P11c | Real `wikiPipeline` with a MAP store double: (a) a stored payload P → the returned state's `BaseSHA256` = hex sha256(P). P must **differ** from the state this run produces, for example with an extra chunk entry that is not in the inputs, so that hashing `nextActiveState` cannot equal it (Terra r1 F6); (b) no stored row → `""` |
| kc | X6P11d | `wikiActiveStateValues` emits `base_sha256` equal to the field |
| kd | X6P14 | SQLite with the real dirty table. The compiler set by `SetWikiDirtyCompiler` calls `MarkWikiDocumentDirty` (the late mark) and returns nil, then `processWikiDirty` runs. Assert: the row stays pending at revision R+1 |
| ch | X6P13 | (a) The delete removes 1 row and `decrementChunkStatsFunc` errors. Assert: the mark is called once, with (doc, ids, 0), and the error is returned. (b) Happy path: the mark is called once |
| en | X1P2 | Unchanged; it must still pass |
| tq | X6P1q | On qdrant-go: a fork dataset, a bound doc, three source rows in the tenant collection. Switch one off through the router with the X-SW shape: `UpdateChunks({id: "<id>", doc_id: "<doc>"}, {available_int: 0, id: "<id>"})`. Run `compileDirtyWikiDocument`, with the real component and X5's fake chat. Assert: the compile collection holds wiki rows whose `source_chunk_ids` are **non-empty**, name the two remaining chunks and exclude the switched one; an active state row exists for the key after run 1, with a non-empty payload; the tenant collection is unchanged apart from that row's availability; publish is called. **Run it a second time** with a new claim and assert nil: the real base hash equals the stored, non-empty state. Without `base_sha256` on the wire, run 2 would refuse. That the compare runs at all is pinned by X6P11a/b (Terra r1 F3) |
| tq | X6P2q | Every source row is switched off, and wiki rows plus an active state are planted in the compile collection. Assert: they are deleted and the tenant rows are untouched |

**Setup conditions that decide whether a mutant dies:**
- X6P7d: the swap must change the loader's output order.
- X6P10a/b: the delete assertion runs inside the engine double, so a delete outside L fails the cell, not only a count.
- X6P11a: the payload is changed **after** the seam reports the hash.
- X6P1: the missing-`available_int` row is the one that `tk-fork-legacy-loader` (`available_int: 1` filter) drops.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-rc650x6`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc650x6-evidence`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT spike/go-qdrant-rc1` | no `DONE` line |
| 2 | Write the pins, plus stubs that are behaviour-neutral so that every package builds: the `BaseSHA256` field, the two sentinels, `holdDirtyRunLease`, `wikiDirtyWriteWindow`, `wikiTemplateIDs` (extracted, used by `resolveWikiTemplateIDs`), and `dirtyWikiCompile` wired into the non-fork loop. Then run `bash $S/x6_gate.sh unit` per key and `bash $S/x6_gate.sh qdrant`, and copy the FAIL lines. Expected GREEN on base: X6P3, X6P14, X1P2 and X6P2q (existing behaviour). **Every other cell is RED** | An existing test fails, or a cell outside that set passes on base: fix the pin (at most three cycles), then stop |
| 3 | The production change (D1-D8) | none |
| 4 | `bash $S/x6_gate.sh unit` (all six keys) | STOP: fix, rerun 4 |
| 5 | `bash $S/x6_gate.sh qdrant` | STOP: fix, rerun 5 |
| 6 | `bash $S/x6_gate.sh go` | STOP: fix, rerun 6 |
| 7 | Commit, staged by name. Message: "fix(wiki): RC-650 X6 dirty recompile of a fork document under the run lease; RC-735 remove marks after a failed stats step". Body: the fork binding and loader, the snapshot digest and the MAP base compare under L, RC-735. Trailers: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3` | `git status --porcelain --untracked-files=no` is not empty, or `git ls-files --others --exclude-standard -- internal` is not empty |
| 8 | Write the mutants below as patches: edit, then `git -C $WT diff > $EV/mutants/<id>.patch`, then `git -C $WT checkout -- .` | none |
| 9 | `bash $S/x6_gate.sh mutants` | SURVIVED or PARTIAL: strengthen the pin, amend, rerun 4-9. INVALID: fix the patch |
| 10 | Report | none |

**Stop rule.** At most three fix-and-rerun cycles on one step. Then stop and report in the fixed shape: UNIT,
VERDICT, REASON, EVIDENCE (log lines), SCOPE.
- Never edit the gate script.
- Never merge or push.
- Never touch the main checkout, production containers or `localhost:6333`.
- No deploy: the lead runs the deploy smoke.

**Mutants.** The ids are the gate's `MUT_CELLS`. Each one must make every listed cell fail.

| id | Mutation |
|---|---|
| `tk-no-precheck` | the pre-check removed |
| `tk-sentinel-swallowed` | `ErrLeaseUnavailable` returned as nil (at both sites) |
| `tk-no-window-lease` | the window runs without taking L |
| `tk-no-digest` | the digest compare removed |
| `tk-reload-before-lease` | the window re-reads S before taking L |
| `tk-digest-ids-only` | the digest over the source ids only |
| `tk-digest-unordered` | the source pairs sorted by id before hashing |
| `tk-window-parent-ctx` | the re-reads and the write use the caller's ctx, not `wctx` |
| `tk-lease-whole-compile` | L taken before the compile and held through it (variant B) |
| `tk-release-before-publish` | L released before `replaceDirtyWikiProducts` publishes (release called before the call returns) |
| `tk-no-window-deadline` | `wctx` without the timeout |
| `tk-fulldelete-outside-lease` | the full-delete branches call `replaceDirtyWikiProducts` directly |
| `tk-digest-no-binding` | the template ids left out of the digest |
| `tk-no-map-compare` | the MAP base compare removed |
| `tk-map-compare-before-lease` | the MAP compare runs before L is taken |
| `tk-decode-drops-base` | `wikiActiveStates` ignores `base_sha256` |
| `tk-no-doc-reread` | the window does not re-read the document |
| `tk-digest-no-llm` | the LLM id left out of the digest |
| `tk-moved-not-rechecked` | a move under L is treated as a digest mismatch instead of a full delete |
| `tk-digest-no-status` | the status left out of the digest |
| `tk-digest-no-embedding` | the embedding model left out of the digest |
| `tk-lease-nonfork` | the pre-check also runs for a non-fork document |
| `tk-no-wiki-filter` | the fork path compiles every bound template |
| `tk-fork-legacy-params` | the fork path takes params from `loadWikiCompilerParams` |
| `tk-no-incremental` | `wiki_incremental` dropped from the fork inputs |
| `tk-fork-legacy-loader` | the fork path loads sources with `loadActiveSourceChunks` |
| `tk-no-publish` | the fork compiled path returns nil before `replaceDirtyWikiProducts` |
| `kw-base-after-compile` | the base hash taken over `p.nextActiveState`'s encoding instead of the read payload |
| `kw-absent-not-empty` | an absent state hashes as hex sha256 of empty bytes |
| `kc-no-base-key` | `wikiActiveStateValues` drops `base_sha256` |
| `ch-stats-error-no-mark` | the mark on the stats-error branch removed |
| `ch-stats-error-swallowed` | the stats error logged, mark kept, nil returned |
| `tq-loader-on-compile-store` | the fork loader gets `kcWiringDeps.Engine` |
| `tq-write-on-source` | `replaceLockedDirtyWikiProducts` writes on `kcWiringDeps.SourceEngine` |

## Scope

The gate's `ALLOW` list:
- production files: `knowledge_compiler_wiring.go`, the new `wiki_dirty_fork.go` and `pipeline_executor.go` (decode
  only) in `ingestion/task`; `component.go` (encode only), `common/deps.go` (field only), `wiki/wiki.go`,
  `wiki/wiki_map_cache.go` and `wiki/wiki_incremental_state.go` in `component/knowledge_compiler`; `service/chunk/chunk.go`
  (RC-735 only);
- the six new `rc650_x6_test.go` / `rc650_x6_qdrant_integration_test.go` files.

**Not allowed:** `fork_compile_run.go` (X5 unchanged) and `compile_sites.tsv` (no new engine site). A needed change
anywhere else: stop and report it.

## Report

Per failure, the fixed shape. Otherwise:
- the commit id;
- the RED lines of step 2;
- the gate's `ok` lines of steps 4, 5, 6 and 9, verbatim;
- the mutant table;
- the R5 finding (D9);
- the unpinned clauses (D8);
- "Brief challenges";
- trial numbers: tool calls, wall time, pins and cells, mutants, STOPs.

## Lead DONE list (after the merge, not the implementer's)

1. The diff review. The binding narrow question goes to a strong reviewer, concurrency pass: does the base compare
   close (a) for the MAP state, including X5's partial puts, and do P6.11a-c bite (page "Binding on the X6 brief")?
2. Deploy. Smoke: on a lab fork dataset bound to a wiki template whose `llm_id` is the **lab chat stub** (no paid
   LLM, D6), switch one chunk off and check four things:
   - the dirty row clears;
   - the compile collection's wiki rows drop that chunk;
   - `doc_completed ["wiki"]` is published;
   - the API and ingestor logs are clean.

   If the stub cannot serve the wiki compile, ask the operator before a paid run.
3. Update the register for RC-650 X6 and RC-735.

## Dry run

The lead ran a dry run on base `3fe6c9f38e`, 2026-12-14, with `CHECK_NAMES=0`. Logs are in `$EV/dryrun/`.
- `go`: `touched none`.
- `unit`: tk, kw, kc, kd, ch and en are each whole-package ok, exit 0.
- `qdrant`: tq is whole-package ok with tag integration, exit 0. It has two skips that existed before X6 and need
  fixtures absent from the runner: `TestPipelineExecutor_Run_RealPDF_ProducesIndexedChunks` and
  `TestVisionSeamCapture`. They are not X6 cells; the gate fails only an X6 SKIP.

## Review record

- The fence page has had three reviews: Sol r1 (`rc650_x6_fence_review_sol_r1.md`), Neon r2
  (`rc650_x6_fence_review_neon_r2.md`, folded in revision 3), and the round cap. Step 3.2 is unreviewed and is binding
  on the diff review.
- Brief: Terra r1 (`rc650_x6_brief_review_terra_r1.md`, gpt-6.1-terra high) said SHIP WITH CHANGES. All findings were lead-checked and folded:
  - F1: X6P7f asserts the compiled path ran.
  - F2: X6P8/X6P9 waits are bounded.
  - F3: X6P1q asserts non-empty ids and a stored state.
  - F5: the template order.
  - F6: X6P11c uses P different from the produced state.
  - F7: the source double honours ctx.
  - F8: the citations are fixed.
  - F4 (the gate judges log text, not the runner's exit) is accepted: `pins_check` needs the package `ok` line.
