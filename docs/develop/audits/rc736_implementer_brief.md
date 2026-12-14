# RC-736 implementer brief (lead, 2026-12-14, session 14l): named fork reads for the chunk list, the image owner and the dataset graph

The work builds units U1, U2 and U3 of `audits/rc736_design.md` (sections "Decision" and "Units"). The design is
reviewed: Sol r1 and Neon r2, with a lead-verified fold of the U2 bucket narrowing on 2026-12-14. **The design is the
specification. This brief adds the hard facts, the cell map and the commands.** RC-736 is class A: fork answer
citations reach the image routes (`audits/rc736_step0_20261214.md`).

The work runs under the scripted-steps workflow. Run the fixed command list in order. Each gate command prints `ok`
lines or one `STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then open only
the log it names.

**Challenge the brief.** Say so under "Brief challenges" in two cases: a hard fact below does not match the code, or a
prescribed assertion would still let a plausible wrong implementation pass. Fix it if the fix stays inside SCOPE;
otherwise stop and report it. An empty section is a valid answer.

**Code lookup rules.**
- CodeGraph first: `codegraph explore/node/callers/impact`, run in the worktree, which is indexed.
- Serena `find_referencing_symbols` for callbacks and method values.
- Grep and Read for literals.

## Hard facts (verified by the lead this session at `62275e8b0f`)

- **Worktree.** `/home/jo/rf/ragflow_go-rc736`, branch `rc736/reads`, at `62275e8b0f`, CodeGraph-indexed. It is not
  bind-mounted anywhere. **Each unit ends at its own commit on `rc736/reads`.** The lead merges and deploys.
- **Router** (`internal/engine/fork_qdrant_router.go`):
  - `forkQdrantRouter{bounded *qdrant.DocEngine; store upstreamChunkStore; db func() *gorm.DB}` (`:40-46`).
  - `surfaceOfScope(ctx, ids)` (`:221-238`) answers `surfaceBounded` for all-fork, `surfaceUpstream` for none, and
    `dao.ErrForkMixedRetrieval` for a mix. `Search` (`:257-272`) uses it.
  - `surfaceOfDataset` (`:107-120`) does **not** guard the spelling. The new methods must use `surfaceOfScope` (R2-6).
  - `RefuseDatasetFeature` (`:417-431`) is the precedent for an optional interface that the services reach through
    `engine.Get()`. Its helper sits in `compile_store.go:106`.
- **Bounded engine** (`internal/engine/qdrant/docengine.go`):
  - `Search` (`:391-458`) is the Q1 backstop and stays unchanged.
  - `scrollChunks` (`:462-490`) follows the cursor to the end and takes a `chunkSelection{scope, additional}`.
  - `normalizeNumbers` and `externalPointID` sit at `:526-563`.
  - `ScrollAvailableIDs` (`:502-523`) is the closest precedent for a new bounded read: chunk-collection check,
    `CollectionExists`, `scrollChunks`, `externalPointID`.
- **`Client.ScrollPoints`** (`storage.go:79-134`):
  - It always requests `id`, `kb_id` and `doc_id` and checks `kb_id`/`doc_id` against the scope (`:122`).
  - It then **deletes every payload key not in `opts.PayloadFields`** (`:125-130`). So a key the read must see has to
    be in `PayloadFields`; this is R2-4.
- **Legacy vision collection.**
  - `Client.scrollMatching` (`vision_lifecycle.go:34-62`) has no scope, `limit 256`, and pages to the end.
  - `VisionCollectionNames(tenant, dataset, generation)` (`:10-18`) returns `(perDataset, legacy)`.
  - `VisionDocumentImageIDs` (`:162`) is the precedent for a read that uses both.
- **Generation functions to move.** `datasetVisionGeneration` (`internal/ingestion/forkrun/purge.go:104-114`) and
  `documentVisionGenerations` (`:123-136`) are unexported and take `(ctx, *gorm.DB, …)`.
  - Move them verbatim to `internal/dao/fork_vision_generation.go` (exported). `forkrun` then calls them, and
    `EnrichmentTaskType` stays the predicate's value.
  - The seven tests in `purge_generations_test.go` must stay green **with the file unchanged**. The gate refuses any
    edit to it, and its SQL callback hook (`:170`) must still fire.
  - `EnrichmentTaskType` is `common.TaskTypeArtifactEnrichment` (`forkrun/enrichment.go:30`,
    `common/task.go:82`). The moved functions use the `common` constant, not an import of `forkrun`, which would
    create a cycle.
  - Their only callers are `purge.go:93` and `:166`.
- **Caller sites.**
  - `ChunkService.List` (`internal/service/chunk/chunk.go:1021`):
    - `searchReq` is built from `:1083`, with prefix filter `id_prefix` at `:1130` and `available_int` at `:1135`.
    - `invalidPrefix` is the short-circuit at `:1141`, and the `docEngine.Search` call is at `:1145`.
    - Its one production caller is `handler/chunk.go:222`.
  - `ChunkHandler.ListChunks` (`handler/chunk.go:183-240`): the error branch at `:223-229` writes **HTTP 500 /
    CodeServerError for every non-permission error**.
    - U1 adds **one** branch before that 500: an error that `errors.As` a `service.ErrorCoder` (`chunk_types.go:129`,
      a `Code() common.ErrorCode` **method**) goes to `respondCodedError` (`handler/common.go:56-66`). That answers
      HTTP 200 with the code (`common.RespondError`, `response.go:56-58`), which is the `{code, message}` contract.
    - Every other error keeps today's HTTP 500. Switching the whole branch to `respondCodedError` would turn every
      list error into HTTP 200, against the design's "as today" (Terra r1 T4).
    - `common.CodedError` (`error_code.go:118`) has a `Code` **field**, not a method, so it does **not** satisfy
      `ErrorCoder` (T3). The keyword refusal needs a type with a `Code()` method: a small type in `engine/types`, or a
      wrapper in `chunk.go`. Name the choice in the report.
  - `imageDocumentID` (`internal/service/document/document_artifact.go:151-187`) is reached from
    `GetDocumentImage` (`:45-65`; a direct call at `:53` with the bucket as the dataset, then the delegation at
    `:64`) and from `GetDocumentImageForDocument` (`:69`, which
    calls `imageDocumentID(ctx, doc.KbID, imageID, doc.ID)` at `:87`, after the document load and the access check).
  - `GetKnowledgeGraph` (`handler/dataset.go:902`):
    - The `ChunkStoreExists` gate (`:935-948`) stays.
    - The `Search` at `:950-960` (filter `kb_id`, `knowledge_graph_kwd: ["graph"]`, `Limit 1`) is the one U3
      replaces.
- **The U2 bucket check (design U2 step 4, narrowed 2026-12-14)** sits **in the bounded `FindDocumentImageOwner`**,
  before any collection read: an image id whose bucket (the part before the first `-`) is not `q.DatasetID` answers
  `""`. Nothing is added in the caller.
  - Upstream datasets keep serving shared-bucket `imagetemps-…` ids, which `TestGetDocumentImageForDocumentAllowsIndexedSharedBucketImage`
    and `TestGetDocumentImageConvertsStoredTIFF` pin.
  - Those tests' fake engine (`imageOwnershipEngine`, `document_test.go:133`) does not implement the new interface, so the caller falls back
    to `Search`.
- **Unit fixtures.**
  - Router unit tests use `newRouterFixture` (`fork_qdrant_router_test.go:179`): a SQLite `routerDB` holding
    `kb-fork` (profile + row), `kb-up` (row only) and `kb-norow`, plus a fake Qdrant `boundedServer` with
    `recorded()` requests.
  - That fake answers **404 to everything** (`:101-165`), and `routerDB` has no document or task tables (Terra r1 T2).
    The `eu` cells that need a scroll answer, a 500, a collection that exists, or a generation read (X2, X2i, X2g,
    I7, I8e, I9) therefore build their own fake Qdrant (`httptest`, with a request log) and their own SQLite tables in
    the new `rc736_*_test.go`. The existing test file is outside ALLOW.
- **R11 constraint** (`TestRouterCoversTheBoundedMethodSet`, `fork_qdrant_router_test.go:445-467`; its file is
  outside ALLOW, T8):
  - Every exported method of `*qdrant.DocEngine` must exist on `*forkQdrantRouter` with an **identical signature**.
    `routerWithheld` is empty and cannot be edited.
  - The router keeps exactly 3 fields and embeds nothing.
  - So the three bounded methods carry the `forkReader` signatures exactly, including the `served bool` that the
    bounded engine always answers `true`. Otherwise they must be unexported, which is impossible across packages.
- **Integration fixtures.**
  - `engine.NewQdrantEngineForIntegrationFenced(endpoint, dbFn, fence)` and
    `engine.InstallForIntegration(eng) (restore func())` are in `internal/engine/qdrant_integration.go`.
  - The precedent for env and skip handling is `internal/engine/rc650_x1b_qdrant_integration_test.go:87-90`:
    `U7IT_QDRANT_URL` and `U7IT_RUN`, skip only when both are unset, and refuse a run id not matching
    `^[a-z0-9]{8,24}$`.
  - Collections are named under tenant `u7it<run>`, and `t.Cleanup` drops what the test creates. **Never use
    `QDRANT_CONFORMANCE_*`**: those tests skip under the gate's runner.
  - The `ei` letter-case cells need **MySQL**. The mysql runner's database is `utf8mb4_unicode_ci`; lab MySQL was
    checked at the same collation. SQLite cannot express this cell.
- **Lab data facts used by the pins** (design "Hard facts"):
  - `page_num_int` and `top_int` are lists.
  - Navigation rows have `chunk_order_int` and `available_int=1`.
  - The pins seed their own rows; they read no lab dataset.

## Prescribed change

Follow the design exactly: "Decision" (types, interface, router rule), U1, U2 and U3 (bounded read, caller, failure
state). Three points the design leaves to placement:

1. The request types go in `internal/engine/types` (a new file there is allowed). The `forkReader` interface and the
   `engine.ListDocumentChunks` / `engine.FindDocumentImageOwner` / `engine.DatasetGraph` helpers go in
   `internal/engine/fork_reads.go`. The bounded methods go in `internal/engine/qdrant/fork_reads.go` (new) or in
   `docengine.go`.
2. U2's legacy-route generation query is a new exported function in `internal/dao/fork_vision_generation.go`, next
   to the moved two. The router resolves `q.Generations` before it calls the bounded method:
   - on the doc route, `documentVisionGenerations(current)`;
   - on the legacy route (`DocID == ""`), the new query.
3. Upstream datasets answer `served=false` from all three methods, and the caller's unchanged `Search` runs.

## Cells (one pin per cell; test names `TestRC736<cell>_<Words>`; files `rc736_*_test.go`)

The tier keys are the gate's: `eu`, `qu`, `cu`, `du`, `hu`, `au` and `fu` are unit; `qi`, `ei`, `di` and `hi` are
integration. Integration files start with `//go:build integration` and are named `rc736_*_integration_test.go`.

| Cell | Key | Design pin row | Assert (beyond the design row) |
|---|---|---|---|
| L1 | qi | plain list, mixed kinds | seed a compile row, a GROUP (`artifact_group_kind`) row, a `mom_kwd` row, a navigation row and two plain rows; exact `Total` |
| L2 | qi | `available_int` 0 / 1 / unset | three subtests, one row with each of 0, 1 and no field |
| L3 | qi | `ChunkIDs` | an id of another document of the same dataset is absent |
| L4 | qi | prefix | `Total` counts only prefix matches; the window is cut after |
| L5 | qu | sort | pure Go test of the sort function on hand-built rows (no Qdrant), **more than 12 rows with ties on every key**: Go's pdqsort uses insertion sort, which is stable, at 12 rows or fewer, so a smaller fixture lets `sort.Slice` pass (T5) |
| L6 | qi | window | two subtests: offset ≥ total → empty `Chunks` with `Total` exact; a partial last page (offset + limit > total) → exactly the remaining rows (T6) |
| L7 | qi | projection | `Fields` without the sort keys → no sort key in any row; with one requested → present |
| L8 | qi | missing text collection | `served=true`, empty, `Total` 0, nil error |
| L9 | qu | empty list vs missing; number vs list | as the design row |
| L10 | qi | `available_int` as a string | `"0"` stored, `Fields` without `available_int`. `AvailableInt=1` excludes it: Qdrant's `must_not range lt 1` does not match a string, so only the `float()` re-check removes it. `AvailableInt=0` also excludes it, because the range on `must` never matches a string (prod `qdrant_conn.py:602-606`; T1). The key is absent from the answer |
| L11 | hi | keywords on a fork doc | through the real handler and router: the coded DataError code and message, not 500 |
| L14r | eu | upstream dataset (router) | `kb-up`: all three router methods answer `served=false`, nil error, and the fake Qdrant got no request |
| L14c | cu | upstream dataset (caller) | a fake engine whose forkReader answers `served=false`: `Search` receives a request deep-equal to today's `searchReq` |
| L15 | qu | Q1 backstop | `DocEngine.Search` with `OrderBy`, and with `MatchExprs`, still refuses |
| X1a / X1b / X1c | eu | profile or scroll error (per method: list / image / graph) | a router whose `db` answers an error: the error is returned, `served` is not false-with-nil, and nothing was scrolled |
| X2 | eu | scroll error | fake Qdrant answers 500 on `/points/scroll`: `ListDocumentChunks` returns an error, never `served=false` or an empty result |
| X2i | eu | scroll error, image | as X2 for `FindDocumentImageOwner`: an error, never `""` (T14) |
| X2g | eu | scroll error, graph | as X2 for `DatasetGraph`: an error, never an empty result (T14) |
| C1 / C2 / C3 | ei | dataset id in another letter case (per method) | MySQL: profile row `kb_id` lower case, request upper case → `dao.ErrForkMixedRetrieval` |
| H1 | hi | DONE handler test | `ListChunks` HTTP on the real router + qdrant-go for a seeded fork dataset: the rows, order and total of L1 through the handler's own formatting |
| I1 | qi | text hit, legacy / doc route | as the design row |
| I2 | qi | vision-only image | seed the image only in the per-dataset vision collection at the given generation |
| I3 | du | miss | the fake forkReader answers `""` with `served=true` → `ErrDocumentImageNotFound`, and the fake storage got no `Get` |
| I4 | di | legacy-collection hit without `kb_id` | found on both URLs |
| I4x | di | hit on another dataset's document (same tenant, read access to both) | 404 on both URLs; the bytes are never read |
| I5 | eu | fork, bucket of another dataset | the bounded read answers `""` and the fake Qdrant recorded **no** request |
| I5u | du | upstream, shared-bucket `imagetemps-…` | served (the fake engine has no forkReader); the bytes are returned |
| I6 | di | earlier vision generation | served on both URLs |
| I7 | eu | failed generation read | the `knowledgebase` row is missing → error, not `ErrDocumentImageNotFound` |
| I8e | eu | `CollectionExists` error | fake Qdrant answers 500 on the collection GET → error, not 404 |
| I8s | qi | `CollectionExists` false | the per-dataset collection is absent, the legacy one holds the image → found |
| I9 | eu | legacy collection, two generations | the legacy collection is scrolled exactly once (`recorded()`) |
| I10 | au | moved generation functions | missing `knowledgebase` row → error (SQLite) |
| I11p / I11k / I11d | au | legacy generation query | a purge-open task's generation is not read / another dataset's document's is not read / a disabled document's is read |
| I12 | eu | upstream dataset | covered by L14r's image subtest; its own cell so that the mutant has one |
| G1 | qi | seeded graph row / none | seed plain rows of the dataset **before** the graph row, so they come first in scroll order; "none" holds plain rows only. Otherwise a dropped `knowledge_graph_kwd` filter survives (T15) |
| G2e | qi | two graph rows | `len(Chunks) == 1` |
| G1h | hi | graph through the handler | `GET /datasets/:id/graph` on the real router answers the seeded row's JSON |
| G2h | hi | first graph row with bad JSON | the empty object |
| G3 | eu | upstream dataset | covered by L14r's graph subtest; its own cell |

The cited tests that must stay green unchanged are listed in the gate's `CITED`: the router's two surface tests, the
three document image tests and the seven purge-generation tests.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-rc736`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc736-evidence`, `G="bash $S/rc736_gate.sh"`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT 62275e8b0f` | no `DONE` line |
| 2 | **U1.** Write the types, the interface and helper stubs (`served=false`), then the U1 pins. `UNITS=u1 $G unit qu`, `unit eu`, `unit cu`, `it qi`: expect RED on the U1 cells, except L5, L9 and L15 if the sort function is written first. Copy the FAIL lines | an existing test fails: fix (three cycles at most), then stop |
| 3 | U1 production change; then `UNITS=u1 $G unit qu`, `unit eu`, `unit cu`, `unit hu`, `it qi`, `it ei`, `it hi` (every gate call of steps 3–5 with `UNITS=u1`; the gate then checks only the U1 cells) | any STOP: fix, rerun 3 |
| 4 | `$G go`; commit U1, staged by name: "fix(engine): RC-736 U1 a fork document's chunk list through a named bounded read". The body names the keyword interim (RC-739) and the handler's coded-error branch. Trailers below | the worktree is not clean after the commit |
| 5 | Write the U1 mutants (table below; `git -C $WT diff > $EV/mutants/<id>.patch; git -C $WT checkout -- .`). `$G mutants u1` | SURVIVED or PARTIAL: strengthen the pin, amend, rerun 3–5 |
| 6 | **U2.** Move the two generation functions, add the legacy query and the pins, then the bounded read and the router branch, then the caller. `UNITS="u1 u2"` for every gate call of steps 6–8: `$G unit au`, `unit fu`, `unit eu`, `unit du`, `it qi`, `it ei`, `it di` | any STOP: fix, rerun 6 |
| 7 | `$G go`; commit U2: "fix(engine): RC-736 U2 prove a fork image's owner through a named bounded read". The body names the fork-only bucket check and the moved `dao` functions | not clean |
| 8 | U2 mutants; `$G mutants u2` | as 5 |
| 9 | **U3.** Bounded read, router branch, handler call, pins. Then the full gate: `$G unit`, `$G it`, `$G go` | any STOP: fix, rerun 9 |
| 10 | Commit U3: "fix(engine): RC-736 U3 a fork dataset's graph through a named bounded read"; U3 mutants; `$G mutants u3` | as 5 |
| 11 | Report | none |

Every commit ends with these trailers:

```
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3
```

**Stop rule.**
- Make at most three fix-and-rerun cycles on one step. Then stop and report in the fixed shape: UNIT, VERDICT, REASON,
  EVIDENCE (log lines), SCOPE.
- Never edit the gate script.
- Never merge or push.
- Never touch the main checkout, the production containers or `localhost:6333`.
- `$G mutants` needs a clean HEAD, so commit before step 5, 8 and 10. Amending a unit's own commit is allowed.

## Mutants (ids are the gate's `MUT_CELLS`; each must make every listed cell fail)

| id | Mutation |
|---|---|
| `qi-u1-no-compile-excl` / `-no-group-excl` / `-no-mom-excl` | drop that `is_empty` condition |
| `qi-u1-nav-excluded` | add an `is_empty` on `navigation_kind_kwd` |
| `qi-u1-avail0-mustnot` | `available_int=0` mapped like 1 (`must_not range lt 1`) |
| `qi-u1-avail1-strict` | `available_int=1` as `must range gte 1` (a row without the field drops) |
| `qi-u1-no-avail-projection` | `available_int` not added to the scroll projection |
| `qi-u1-no-float-recheck` | the post-scroll re-check removed |
| `qi-u1-chunkids-ignored` / `qi-u1-no-docid` | the `id` MatchAny dropped / the `doc_id` must dropped (scope stays) |
| `qi-u1-prefix-after-total` | `Total` counted before the prefix filter |
| `qi-u1-window-off` | the window end computed without clamping (or offset applied twice): any off-by-one the pin catches |
| `qi-u1-sortkeys-leak` | the final strip to `Fields` removed |
| `qi-u1-missing-coll-scroll` | no `CollectionExists` check before the scroll |
| `qu-u1-missing-first-asc` / `qu-u1-ts-asc` / `qu-u1-unstable` | missing value first ascending / timestamp ascending / `sort.Slice` |
| `qu-u1-emptylist-as-missing` / `qu-u1-num-vs-list` | `[]` treated as missing / number compared as greater than every list |
| `qu-u1-search-accepts-order` | `DocEngine.Search` lets `OrderBy` through |
| `eu-u1-swallow-profile-error` / `eu-u1-scroll-error-unserved` / `eu-u1-upstream-served` | profile error → `served=false` / scroll error → `served=false, nil` / upstream routed to the bounded read |
| `ei-u1-surface-of-dataset` | the list method classifies with `surfaceOfDataset` |
| `cu-u1-fallback-changes-request` | the `served=false` fallback drops `OrderBy` from `searchReq` |
| `hi-u1-keywords-unfiltered` / `hi-u1-coded-as-500` / `hi-u1-handler-bypass` | keywords ignored (plain list answered) / the handler's old 500 branch restored / `List` skips `engine.ListDocumentChunks` |
| `qi-u2-no-docid-filter` / `qi-u2-no-vision-fallback` / `qi-u2-exists-false-stops` | `doc_id` must dropped on the text read / vision collections not read / an absent per-dataset collection ends the read |
| `eu-u2-no-bucket-check` | the bucket check removed from the bounded read |
| `eu-u2-generation-error-as-miss` / `eu-u2-exists-error-as-absent` / `eu-u2-legacy-no-dedupe` | generation read error → `""` / `CollectionExists` error → skip / names not deduplicated |
| `eu-u2-swallow-profile-error` / `eu-u2-upstream-served` / `ei-u2-surface-of-dataset` | as the U1 ones, image method |
| `eu-u2-scroll-error-as-miss` | a scroll error in the image read answered as `""` |
| `eu-u3-scroll-error-empty` | a scroll error in the graph read answered as an empty result, nil error |
| `du-u2-miss-as-failed` | `""` mapped to "Failed to find document image" |
| `du-u2-guard-in-caller` | a bucket ≠ `doc.KbID` check added in `GetDocumentImageForDocument` for every dataset |
| `di-u2-legacy-with-kbid` / `di-u2-no-bucket-check` / `di-u2-current-generation-only` | the legacy read adds `kb_id` / the bucket check removed / `Generations` = current only |
| `au-u2-missing-kb-row-ok` / `au-u2-no-tasktype` / `au-u2-no-kb-subquery` / `au-u2-status-filter` | missing row → 0, nil / `task_type` predicate dropped / dataset subquery dropped / a `document.status` filter added |
| `qi-u3-no-limit1` / `qi-u3-no-kwd-filter` | limit raised / `knowledge_graph_kwd` must dropped |
| `eu-u3-swallow-profile-error` / `eu-u3-upstream-served` / `ei-u3-surface-of-dataset` | as the U1 ones, graph method |
| `hi-u3-handler-bypass` | the handler skips `engine.DatasetGraph` |

## Scope

The gate's `ALLOW` list (`rc736_gate.sh`). Every other file, including `purge_generations_test.go`,
`document_test.go`, `preview_image_test.go` and `internal/engine/testdata/compile_sites.tsv`, stays unchanged. A
needed change anywhere else is a design change: stop and report it.

## Report

- Fixed shape per failure.
- Otherwise:
  - the three commit ids;
  - the RED lines of step 2;
  - the gate's `ok` lines of steps 3, 6 and 9, verbatim;
  - the three mutant tables;
  - the `EnrichmentTaskType` choice and the coded-error HTTP status;
  - "Brief challenges";
  - trial numbers: tool calls, wall time, pins and cells, mutants, STOPs.

Accepted gaps (Terra r1 T12, no mutant): the empty-dataset-id refusal, U1's input validation, the exact `img_id`
equality in the answer, and G2h, which pins handler code that is unchanged. The mutants subcommand runs
`git clean -fq -- internal` after each patch, so every pin file must be committed before `$G mutants` (T10).

## Dry run

Lead dry run on base `62275e8b0f`, 2026-12-14, `CHECK_NAMES=0`:
- `unit`: eu (cited 2 PASS), qu, cu, du (cited 3 PASS), hu and fu (cited 7 PASS) are whole-package ok.
- au is ok with one tolerated failure: `TestForkDocumentConfigHasOneCreator` is pre-existing and registered as
  **RC-740**. The gate's `KNOWN_FAIL` accepts it only with its exact message. An altered message, for example a real
  second creator, still STOPs; this was checked with a synthetic log.
- `it`: qi (4 SKIP), ei (0 SKIP), di (4 SKIP) and hi (0 SKIP) are whole-package ok; the SKIPs are pre-existing.
- Logs are under `$EV/`.

## Review record

Terra r1 (`audits/rc736_brief_review_terra_r1.md`), SHIP WITH CHANGES. The lead verified every finding against the
code before folding it:
- T1 is fixed in L10.
- T2 and T8 are new hard facts.
- T3 and T4 change the handler branch.
- T5, T6 and T15 change the pin specs.
- T9 adds the gate's `UNITS`.
- T11 is in the hard facts.
- T13 confirms the U2 fork-only narrowing through the Go apply choke points (`validate.go`, `visiongateway.go:420-430`,
  `:510`, `enrichment.go:268-277`, `refuseForkChunkWrite`).
- T14 adds the X2i and X2g cells and mutants.
- T10 and T12 are noted above.
