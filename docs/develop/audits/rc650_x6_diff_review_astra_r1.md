# RC-650 X6 diff review, astra r1 (MAP base compare, interleaving (a))

Scope: `git -C /home/jo/rf/ragflow_go-rc650x6 diff 3fe6c9f38e 458887c618 -- internal` (95c7693b7c + 458887c618).
All source read via `git show 458887c618:<path>` (mutation run live in the worktree).
Reviewer: codex gpt-6-astra (profile: default; Codex 0.177.4, read-only, EXIT=0, verdict SHIP), every claim re-verified
by the reviewing agent with `git show 458887c618:<path>`; two findings below added by the reviewing agent (Codex did not
raise them). Raw Codex output: /tmp/ragflow-go-codex-review-rc650x6.out. Tree-untouched check not possible on the
worktree (the mutation run is changing it); Codex ran with `-s read-only`.

## Impact checked (reviewer, CodeGraph CLI + git grep for literals)

- PutWikiMapActiveState (`codegraph callers`): putWikiActiveStates (knowledge_compiler_wiring.go:742), CompileForkDocument
  (fork_compile_run.go:193), tests only otherwise. putWikiActiveStates callers: replaceLockedDirtyWikiProducts (:659, W,
  under L for fork docs) and PipelineExecutor.processOutput (pipeline_executor.go:520, upstream canvas path; fork-profile
  datasets never reach it: ingestion_service.go:1551-1554 routes them to runForkDocument).
- Other writers of `wiki_map_active` rows (literal grep): clearWikiActiveStates (wiring:666, W full delete, under L);
  X5 discard/stale delete via DeleteForkCompileIDs (fork_document.go:398-446, leaseCtx-checked, R3);
  restore_state.go WithDatasetRewriteLock has no non-test caller in the !ee tree.
- GetWikiMapActiveState readers: runVersionedMap (wiki_map_cache.go:55, store built at wiring:899 on kcWiringDeps.Engine),
  CompileForkDocument (fork_compile_run.go:186), compareDirtyMapBase (wiki_dirty_fork.go:288, kcWiringDeps.Engine).
- Store identity: kcWiringDeps.Engine = engine.CompileStore(eng) (wiring:89); X5 writes on engine.CompileStore(engine.Get())
  (fork_document.go:306). Same compileStoreView; Get = Search{id, type_kwd=wiki_map_active, available_int=0}; Put writes
  available_int=0. Qdrant upsert `wait=true` (qdrant/chunkstore.go:393); ES InsertChunks waits for refresh (es chunk.go:150).
- HoldRunLease: same lock name `forkrun_<doc>` for X5 (fork_document.go:468), purge, enrichment and W; release cancels
  the lease context (vg_lease.go:183-188).
- Codex (gpt-6-astra) ran `codegraph impact` on compileDirtyWikiDocument, wikiActiveStates, runVersionedMap,
  PutWikiMapActiveState, GetWikiMapActiveState, HoldRunLease, compareDirtyMapBase, replaceDirtyWikiProducts,
  replaceLockedDirtyWikiProducts (activeStateKey is a field; CodeGraph did not resolve it); its writer table matches the
  list above, spot-checked here with `git show`.
- wikiActiveStates: CompileForkDocument, processOutput, compileDirtyForkWikiDocument, compileDirtyWikiDocument (decoder
  only; base_sha256 is ignored by every reader except compareDirtyMapBase).

## Findings


### Answer to the binding question

Yes, for the race it names. Every MAP writer a fork document reaches runs under the run lease `forkrun_<doc>`:
X5 `CompileForkDocument` (taken in handleAndExecute, ingestion_service.go:671, held through settle), W's window,
W's full delete, and X5's discard/stale delete (leaseCtx-checked, accepted R3). processOutput is not reachable for fork
datasets. So a put by X5, whole or partial (put A lands, put B fails, or the run ends in `fail`), that lands after
W's compile read and before W's window is seen by the compare, which reads what is stored. The compare covers every
returned state (wiki_dirty_fork.go:287, one per wiki template, enforced at :217), and the compared slice is exactly the
slice written (:268 -> wiring:659). Key parity: X5 writes the `state.Key` the same component returned
(fork_compile_run.go:145/193), derived in runVersionedMap (wiki_map_cache.go:48-51); same params on both sides except
`wiki_incremental`, which is not in the key. Absent/empty parity: the store returns nil for no row or empty content
(wiki_map_store.go:62-68); capture hashes only `len>0` (wiki_map_cache.go:58-61); `dirtyHash` returns "" for empty
(wiki_dirty_fork.go:76-82). Same store and visibility: both on the compile-store view, `available_int=0` on read and put,
Qdrant upsert `wait=true`; P1q (rc650_x6_qdrant_integration_test.go:215-227) passes the compare end to end on real
Qdrant. ES visibility rests on the code comment at elasticsearch/chunk.go:150 (InsertChunks waits for refresh); not
otherwise verified. Limit: lease protection is cooperative (no fencing token); a put in flight when L is lost is the
accepted R3/R5 boundary.

What the compare does NOT close: a stale base that an X5 attempt left behind BEFORE W's read (F1). That is not an
interleaving, it is persisted state, and it predates X6.

### F1
- UNIT: X5 discard vs the MAP active state (pre-existing; reached by W's next incremental compile)
- VERDICT: SHOULD (bug register, not an X6 fix; reachability of missing pages SUSPECTED)
- REASON: A failed X5 attempt that overwrote an existing MAP key leaves its own plan stored while its new page rows are
  discarded; W's next attempt reads that payload as its base, the compare passes (nothing changed since the read), and
  the incremental REFINE does not regenerate pages that plan lists as unchanged, so pages whose rows the discard removed
  can stay missing.
- EVIDENCE: 458887c618:internal/ingestion/task/fork_compile_run.go:185-195 (a key enters NewIDs only when
  `len(existing)==0`; an overwritten key is never restored); internal/ingestion/service/fork_document.go:398-416
  (discard deletes NewIDs only); internal/ingestion/service/ingestion_service.go:1084, 1095, 1105 (cancel, timeout and
  failure after the compile discard and mark the task terminal, no redelivery); wiki/wiki_incremental_state.go:61-94
  (with a previous plan, only changed/touched slugs are affected; `!mapChanged` returns none); wiki/wiki.go:924-931
  (incremental REFINE emits only affected pages); knowledge_compiler_wiring.go:603-614 (planned-but-absent slugs are not
  re-inserted). Not a regression: before X6 a fork document took the upstream dirty path, which passed `wiki_incremental: true`
  too (`git show 3fe6c9f38e:internal/ingestion/task/knowledge_compiler_wiring.go`, line 264) and read the same key. Unverified: that X5's page ids for a new slug are ids outside the old snapshot (likely, not checked).
- SCOPE: X5 only (fork_compile_run.go record + discard), e.g. record every MAP key X5 overwrites in NewIDs so the discard
  deletes it and the next compile runs full (selectAffectedPages treats an empty previous state as all-affected). Not
  in X6.

### F2
- UNIT: pins X6P11a / X6P11b (secondary question)
- VERDICT: SHOULD (test-only)
- REASON: Both cells start from a stored state (`storedState: true`) and a single wiki template, so three plausible wrong
  compares pass them: (i) comparing only `states[0]` (or breaking after the first match); (ii) skipping the compare when
  `BaseSHA256 == ""` (absent at the compile read, then X5's first put lands: the common first-parse race); (iii)
  treating an absent stored state as a match (stored at read, deleted before the window). None of the 34 mutants in
  /home/jo/rf/ragflow-go-lab/build-wp17/rc650x6-evidence/mutants/ targets them (patches read: `tk-no-map-compare`
  removes the call, `tk-map-compare-before-lease` moves it, `kw-absent-not-empty` changes the capture's absent hash). X6P11c bites on the capture (stored-bytes hash vs produced, and absent -> ""); its key is learnt
  from the implementation, so it does not pin key parity with X5 (P1q covers parity on the real store, positively).
- EVIDENCE: 458887c618:internal/ingestion/task/rc650_x6_test.go:824-847 (cell helper, both cells), :348-466 (fixture: one
  wiki template, one key x6Key), :468-475 (x6Output returns one state); wiki_dirty_fork.go:287-295.
- SCOPE: internal/ingestion/task/rc650_x6_test.go only: add a cell with no stored state whose seam puts one after the
  read; a cell whose stored state is removed at window acquisition; and a two-wiki-template fixture where only the
  second key changes. Mutate the compare once per cell.

### Checked and clean
- Dirty lease owner `wikidirty:<owner>` has no nonce, but AcquireWithin is plain SETNX (kvrocks/redis.go:1111-1134,
  not re-entrant), so two holders cannot overlap; the owner is the worker loop's (wiki_dirty.go:181-198).
- No unleased deleter of `wiki_map_active` rows found (method: `codegraph callers CompilationFilter` -> engine filter
  builders only; `codegraph callers DeleteChunks`, 20 of 25 interface callers listed, each condition read). MAP rows
  carry `compile_kwd: wiki`, `type_kwd: wiki_map_active`, `doc_id: wiki_map_active:<doc>`, no template ids. Deletes by
  `doc_id` (wiki_refresh.go:272 and the re-parse cleanup) cannot match that doc_id; deletes by id take ids of page or
  graph rows (datasetartifact service.go:790, :1774); contribution ClearDataset filters `type_kwd`
  wiki_contribution_state; DeleteKnowledgeGraph filters `knowledge_graph_kwd`. The only matching deletes are W's
  clearWikiActiveStates and X5's discard (both under L). 5 DeleteChunks callers were not listed by the CLI: residual
  coverage gap, SUSPECTED clean.
- `oldKeywords` (engine/types/compilation.go:319) only widens `compile_kwd`/kind filters; no delete passes `compile_kwd:
  wiki` or a wiki kind.
- Availability toggle skips MAP rows (service/document/wiki_refresh.go:73-80).
- Ordering: compare before any write; on mismatch nothing is inserted, deleted or published (P11a/b assert it).

## Verdict

SHIP WITH CHANGES: the compare closes interleaving (a), partial puts included; add the F2 cells (test-only) before
merge. F1 goes to the production bug register as pre-existing X5 residue. Remaining risk: F1 (stale base from a
failed X5 attempt, pre-existing); lease loss with a put in flight (accepted R3/R5); ES visibility asserted from a code
comment only.
