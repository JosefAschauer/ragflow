# RC-650 X1b brief review, Terra round 1

Reviewer: codex gpt-6.1-terra, reasoning high (profile: default), read-only; every finding re-verified in code by the
reviewing agent. F6 was added by the agent itself (Codex reported A37 as feasible but did not flag the plant gap).
Scope: `rc650_x1b_cell_table.md`, `rc650_x1b_implementer_brief.md`, `scripted_steps_20261212/x1b_gate.sh` at
spike `0bf5ff513f`. Codex raw output: session scratchpad only (not retained).

**Codex's own verdict was REWORK** with three MAJORs (A54b attribution = F1, gate subtest SKIP = F2, gate mutant
restore = F3) and two MINORs (F4, F5). The agent kept F1 MAJOR and downgraded F2 and F3 to MINOR: F2 needs a pin
that skips inside a subtest (the harness env skip is normally top-level) and F3 needs qdrant-go's network check to
fail after the first patch is applied; neither yields a false KILLED/PASS on a normal run, and both are
one-line gate edits. F6 and F7 were added by the agent. The adjusted verdict below is the agent's, not Terra's.

## Findings

### F1. A54b: the listed mutants fail before the site the cell pins
- UNIT: cell A54b (cell table row A54b; mutants `nl-view-delete`, `nl-e8-nowrap`)
- VERDICT: MAJOR
- REASON: with the prescribed plant (nav_doc N with `parent_kwd=c`), `RemoveDoc` deletes N first (`deleteNavDoc`,
  datasetnav.go:1838) and only then reaches `cleanupEmptyCluster` (:1876 -> :1256). `nl-view-delete` patches every view
  delete, so it fails at :1838 with `ErrTextWriteFenced` and `RemoveDoc` returns before :1256; `nl-e8-nowrap` fails
  earlier on the first nav search. The gate records A54b as killed by both, but neither run ever executes site :1256,
  so the kill does not show that the A54b pin bites on its own site.
- EVIDENCE: datasetnav.go:1812-1843 (deleteNavDoc deletes when a nav_doc row exists), :1850-1880 (RemoveDoc order),
  :1219-1262 (cleanupEmptyCluster delete at :1256), compile_store.go:60-65 (view DeleteChunks), docengine.go:315-326.
- SCOPE: cell table row A54b (and its pin). Cheapest fix: plant **no** nav_doc row; plant K (`nav_cluster`, title c,
  `parent_kwd=root`, `doc_ids_kwd=[d]`, `doc_count_int=1`). `deleteNavDoc` then returns "" without a delete
  (:1835-1837), `findClusterContainingDoc` finds K, `removeDocFromCluster` (:1917-1946, UpdateChunks only) zeroes it,
  and :1256 is the first delete on the path, so `nl-view-delete` fails exactly there. Alternative: add a site mutant
  (`nl-1256-get`: `:1256` deletes through `engine.Get()`), killed by A54b only.
  Plant details read in code: `removeDocFromCluster` and `cleanupEmptyCluster` address K by `navClusterCondition`, i.e.
  `id = navClusterID(tenant, kb, c)` (datasetnav.go:1169-1183), so K's id (and the decoy S's id) must be that hash;
  `findClusterContainingDoc` (filter `type_kwd=nav_cluster` only) returns `navRowLabel(K)`, so K's `title_kwd`
  must be c.

### F2. Gate `pins_check` passes a pin whose subtest skipped
- UNIT: x1b_gate.sh `pins_check` (lines 48-58); brief "qdrant" bullet ("the gate counts a SKIP as missing")
- VERDICT: MINOR
- REASON: the gate requires a top-level `--- PASS: TestRC650X1B<id>_` and counts only `^--- SKIP:` lines. Cells may
  use `t.Run`; a subtest that calls `t.Skip` (for example an env check placed inside the subtest) prints an indented
  `    --- SKIP:` and the parent still prints `--- PASS`, so the cell passes with its assertion unexecuted. Inherited from
  x4_gate.sh, but X1b is the first gate whose table invites sub-cells.
- EVIDENCE: x1b_gate.sh:54 (PASS check), :56 (`grep -c -- '^--- SKIP: '`); cell table "Pin ids ... (sub-cells as `t.Run`)".
- SCOPE: x1b_gate.sh `pins_check`: treat any `--- SKIP:` line in the block, indented or not, as a failure (and report
  the count without the `^` anchor).

### F3. Gate `mutants`: a patch stays applied when Qdrant init stops
- UNIT: x1b_gate.sh `mutants` (lines 125-146), `qd_init` (:77-84)
- VERDICT: MINOR
- REASON: the first iteration applies the patch (:130), then calls `qd_init`, whose network/address checks call `stop`
  (exit 1). At that point no EXIT trap restores the tree (the INT/TERM trap does not fire on exit, and `qsweep` only
  deletes collections), so production code is left mutated in the worktree; the next `mutants` run then refuses with
  "commit first", inviting the implementer to commit the mutant. Same order in x4_gate.sh:115-118 (inherited).
  Related NIT: the INT/TERM handler restores and then lets the loop continue with the next mutant, so Ctrl-C does not
  stop the run.
- EVIDENCE: x1b_gate.sh:130-134, :77-84; x4_gate.sh:115-118.
- SCOPE: x1b_gate.sh only: call `go_mounts; qd_init` before the patch loop; make the INT/TERM trap restore and `exit`.

### F4. P16: wrong error named for the `en-view-insert` mutant
- UNIT: cell P16 (killing-mutant note)
- VERDICT: MINOR
- REASON: the table says the router sends the fork insert to the bounded engine and returns `ErrTextWriteFenced`.
  The bounded `InsertChunks` returns `ErrUnsupported` ("InsertChunks") unconditionally; it never reaches a fence. The
  prescribed `errors.Is(err, qdrant.ErrStoreMissing)` assertion still kills the mutant, but an implementer who also
  asserts the documented error under the mutant, or uses it to triage a STOP, is misled. (`en-view-create` likewise
  meets `ErrUnsupported` from bounded `CreateChunkStore`.)
- EVIDENCE: fork_qdrant_router.go:164-173; qdrant/docengine.go:84-89.
- SCOPE: cell table P16 text only.

### F5. Gate `go` scope check sees only Go files
- UNIT: x1b_gate.sh `go` (line 95); brief "Scope" ("Nothing else: no production code, no existing test file, no testdata")
- VERDICT: MINOR
- REASON: touched files are enumerated with the `'*.go'` pathspec, so a changed or new non-Go file (testdata, docs,
  scripts) passes `ok step=scope+gofmt`.
- EVIDENCE: x1b_gate.sh:95.
- SCOPE: x1b_gate.sh `go`: enumerate all paths (diff + untracked, excluding `.codegraph/` and `.serena/`), stop on
  any non-`*_integration_test.go`, run gofmt on the Go subset.

### F6. A37: the plant omits two preconditions of the recorded row
- UNIT: cell A37
- VERDICT: MINOR
- REASON: `recordArtifactVersions` records nothing (a) when `artifactVersionFrom(ctx) <= 0` outside a batch and (b) for
  `wiki_page` / `wiki_section` rows (`datasetArtifactHistoryRows`). The table names only "an artifact-version recorder
  the test can read". The test needs `WithArtifactVersion(ctx, n>0)` (artifact_version.go:86) and an R2 whose row type
  is not a wiki page or section (for example a dataset-scope entity). Without them the base pin is RED on "nothing
  recorded" (a wasted fix cycle, not a false pass). Note also that `source_doc_ids=[e]` in the recorded row does not
  separate view from router (stripSources overwrites it with `keptCopy`, writer.go:1471); only the content B1/B2 does,
  which the table already asserts.
- EVIDENCE: artifact_version.go:86-90, :106-111, :118-129, :140-160; writer.go:1462-1475.
- SCOPE: cell table row A37 (plant and action text).

### F7. A25: the plant omits the page-target fields
- UNIT: cell A25
- VERDICT: MINOR
- REASON: `loadWikiPageContent` keeps a searched row only if `wikiPageCommitTargetForRow(WikiPageCategory(row),
  slug_kwd)` matches the product's target, and builds targets only for products with `Variant=VariantWiki` and Meta
  `kind=page`, `page_type`, `slug`. `WikiPageCategory` reads `entity_type_kwd` (when `compile_kwd=wiki`) or
  `page_type_kwd`. The table names only "`slug_kwd` of the product". A row without the page type (or a product
  without those Meta keys) returns an empty map before `GetChunk`, so the base pin is RED, and under the mutants
  the result would also be empty (no false pass, but a wasted fix cycle).
- EVIDENCE: writer.go:539-547, :579-588, :642-668; engine/types/compilation.go:159-166.
- SCOPE: cell table row A25 (plant text: `compile_kwd=wiki`, `entity_type_kwd` or `page_type_kwd` = T,
  `slug_kwd = T/<slug>`; product Meta `kind=page`, `page_type=T`, `slug=<slug>`).

## Verified clean (cells and mutants traced to the engine)

- A2: the view is no `ChunkGrouper`, so `VisitChunkGroups` falls back to `Search` with `{doc_id, kb_id:[kb]}` and
  `SelectFields` without `*`/`_vec` (group.go:42-64); under `kc-view-search` the bounded engine accepts it
  (searchFilter, docengine.go:353-383) and returns the decoy V2 (or nothing, if the decoy has no content). Kills.
- A12, A28, A36, D11, B4 (`tk-view-delete`), A54a: the mutated delete goes router -> fork -> bounded and returns
  `ErrTextWriteFenced` after `parseChunkCondition` (`{id, kb_id}` shape); the entry returns the error. A28's delete
  (:851) is the first delete on its path.
- A16: under `kc-view-exists` the bounded `ChunkStoreExists` answers from the tenant collection (docengine.go:126-131),
  the create is skipped, and the vector-less store insert returns `ErrStoreMissing` (chunkstore.go:377-384). Kills.
- A25, D7: neither search selects `md_with_weight`; a body-only row reaches `GetChunk`; under the getchunk mutants the
  bounded `GetChunk` (docengine.go:563-597) returns the decoy's B2. `kc-view-search` on A25 is refused for `OrderBy`
  (docengine.go:389). `da-d7-get` / `da-d11-get` sites match service.go:467 / :778.
- A30, A36 under `kc-view-search`: the scans carry no `doc_id` (A30) or an `OrderBy` (A36): refused.
- A54a-c under `nl-e8-nowrap`: every nav search carries `type_kwd` (navFilter) plus `kb_id`; the bounded searchFilter
  admits only `doc_id` or `{doc_id, kb_id}`, so the three-key `deleteNavDoc` search and the doc_id-less cluster searches
  are all refused.
  A54c: thresholds are constants (`navMaxFanout=64`, `navMaxDocsPerCluster=50`, datasetnav.go:51-52), children read
  limit 200, signature `(ctx, tenant, kb, clusterName, vecCol)`; the ChunkStore search accepts a `q_<n>_vec` projection
  (chunkstore_search.go:142-160).
- B4: `tk-e5-swap` makes `kcWiringDeps.Engine` the router; the search filter `{doc_id, type_kwd, available_int}` is
  refused by the bounded engine. With nil rows and `fullReplace=true` there is no insert (wiring.go:538-545) and
  the stale delete at :622 is the first delete on the path (read :467-640). The F1 binding of the X1a brief review is
  carried.
- Gate: `MUT_CELLS` has 14 entries matching the table, each prefix names the cell's package; `pins_re` keeps A2/A25 and
  A54a-c apart (the `_` after the id) and selects subtests through their parent; the kill-rule extraction reads only
  unindented top-level `--- FAIL` lines and stops the id at the first `_`.

## Verdict

SHIP WITH FIXES (agent's adjustment; Codex: REWORK). F1 is a table change in A54b (plant without a nav_doc row, or one
extra site mutant); F2, F3, F5 are small gate edits; F4, F6 and F7 are table text. None needs production code.

## Impact checked

Codex ran the codegraph CLI (`callers`, `node`, `impact`); CodeGraph is initialised in the main checkout. The agent
re-ran `codegraph callers` for InitKnowledgeCompilerDeps, CompileStore and DeleteWikiPages (results marked [agent]).
Callers found:
loadDocProductTypes <- recoverDocVariantsBatch; engineWikiContributionStore.Delete <- wikiContributionStore interface
<- commitWikiContributions; PutWikiMapActiveState / ensureInfinityChunkStore <- active-state store interface,
PutWikiMapVersions; loadWikiPageContent <- WriteMerged; WriteMergedStructure <- writer interface <- mergeStructureDataset;
DeleteStructureForDocs, StripMergedSources <- writer interface <- processBatch; artifactRowAfterUpdate <- stripSources;
RemoveDoc <- nav interface; cleanupEmptyCluster <- RemoveDoc, UpsertDoc; maybeSplitCluster <- appendDocToCluster;
replaceLockedDirtyWikiProducts <- replaceDirtyWikiProducts; GetWikiPage <- UpdateWikiPage, artifact handlers;
DeleteWikiPages: 0 callers reported by codegraph [agent] (not chased further; D11 drives it directly); compileStoreView.InsertChunks/CreateChunkStore <- DocEngine
interface; InitKnowledgeCompilerDeps <- NewAgentServices (server/bootstrap/agent.go:80), two tests [agent]; CompileStore <-
InitKnowledgeCompilerDeps (:88), compileEngine (service.go:131), NavService.docEngine (datasetnav.go:168),
newKnowledgeCompileConsumer (ingestion_service.go:573), P1/P5 tests [agent]: exactly the four injections; compileEngine <-
GetWikiPage, DeleteWikiPages, compiledSearchEngine, graph readers; NavService.docEngine <- navSearch, deleteNavDoc,
cleanupEmptyCluster, maybeSplitCluster, removeDocFromCluster and other nav operations. Interface-dispatch callers are
representative, not exhaustive (CLI limits). Serena was not activated.
