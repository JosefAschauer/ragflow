**SHIP** — Round 2 of 2 on `rc736/reads` (`62275e8b0f..9e0df96982`). Both round-1 fixes (`9e0df96982` `compareScalars`/`exactNumber` and `f50ced137c` `ChunkHandler.ListChunks` narrowing) are sound, no error on `ChunkService.List` that should answer its application code is regressed to HTTP 500 (INFERRED), and the design's binding U2 fork-reach narrowing holds across every Go apply choke point. Four **Low** findings emerged (one rare `bool`/overflow sort-parity edge, two surviving-mutant pin gaps in `L4`/`L5`/`L9`, and two stale comments).

## Impact checked

Checked via CodeGraph (`projectPath=/home/jo/rf/ragflow_go-rc736`, index at `9e0df96982`) and direct source inspection:

- **`exactNumber`** ([fork_reads.go:241-252](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/fork_reads.go#L241-L252)): unexported; 1 caller (`compareScalars` at [fork_reads.go:226-227](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/fork_reads.go#L226-L227)).
- **`compareScalars`** ([fork_reads.go:212-238](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/fork_reads.go#L212-L238)): unexported; 1 caller (`compareSortValues` at [fork_reads.go:198](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/fork_reads.go#L198)).
- **`compareSortValues`** ([fork_reads.go:185-203](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/fork_reads.go#L185-L203)): unexported; 1 caller (`sortChunkRows` at [fork_reads.go:169](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/fork_reads.go#L169)).
- **`sortChunkRows`** ([fork_reads.go:165-176](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/fork_reads.go#L165-L176)): unexported; 1 production caller (`DocEngine.ListDocumentChunks` at [fork_reads.go:114](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/fork_reads.go#L114)) and 2 unit tests (`TestRC736L5_SortKeys`, `TestRC736L9_EmptyListAndNumberAgainstList` in [rc736_fork_reads_test.go:27-97](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/rc736_fork_reads_test.go#L27-L97)).
- **`ChunkHandler.ListChunks`** ([chunk.go:184-253](file:///home/jo/rf/ragflow_go-rc736/internal/handler/chunk.go#L184-L253)): 1 production route (`GET /api/v1/datasets/:dataset_id/documents/:document_id/chunks` at [router.go:446](file:///home/jo/rf/ragflow_go-rc736/internal/router/router.go#L446)), calling `ChunkService.List` ([chunk.go:1021](file:///home/jo/rf/ragflow_go-rc736/internal/service/chunk/chunk.go#L1021)). All 5 production `service.ErrorCoder` implementers in the tree were checked: `*types.CodedRefusal`, `chunkNotFoundError`, `addChunkError`, `updateChunkError`, and `*infinity.poolExhaustedError`.

## Findings

### F1
- **UNIT:** U1
- **SEVERITY:** Low
- **VERDICT:** CONFIRMED
- **REASON:** `Client.send` decodes Qdrant responses with `UseNumber()` and `normalizeNumbers` yields `bool`, `float64`, `int64`, `string` (including `json.Number` overflowing `float64`), `[]any`, `map[string]any`, or `nil`. In prod's Python sort (`_sortable_value` / `_sort_hits`), `bool` is a subclass of `int` (`False == 0 == 0.0`, `True == 1 == 1.0`, `False < True < 2`), whereas `exactNumber` only handles `int64` and `float64`, so a `bool` value on a sort key falls through to `strings.Compare(fmt.Sprint(a), fmt.Sprint(b))` (`"false" > "2"`, `"false" != "0"`) (INFERRED). (For comparison, `availableAsProd` in the same file handles `case bool:`.) Similarly, JSON numbers overflowing `float64` become `v.String()` in `normalizeNumbers` and compare as text rather than `Inf`/big-int, and unsigned 64-bit integers above `math.MaxInt64` round to `float64`. Unlikely on real chunk sort keys (`chunk_order_int`, `page_num_int`, `top_int`, `create_timestamp_flt`).
- **EVIDENCE:** [fork_reads.go:212-252](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/fork_reads.go#L212-L252), [fork_reads.go:143-146](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/fork_reads.go#L143-L146), [docengine.go:535-563](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/docengine.go#L535-L563), [connector.go:215-218](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/connector.go#L215-L218), [qdrant_conn.py:526-545](file:///home/jo/rf/ragflow_p1/rag/utils/qdrant_conn.py#L526-L545)
- **SCOPE:** `internal/engine/qdrant/fork_reads.go`

### F2
- **UNIT:** U1
- **SEVERITY:** Low
- **VERDICT:** CONFIRMED
- **REASON:** Surviving mutant on the round-1 L5 precision subtest. `TestRC736L5_SortKeys`'s `"integers beyond float64 precision"` subtest uses `int64(10000000000000000)` and `int64(9999999999999998)` with `5.0`. Both integers are in `[2^53, 2^54)` (`9007199254740992..18014398509481984`) where IEEE 754 `float64` has ULP = 2, and both are even, so both are exactly representable in `float64`. A mutant replacing `big.Float` in `exactNumber` with a lossy `float64(n)` cast still orders `5.0 < 9999999999999998 < 10000000000000000` and survives every pin (INFERRED). (An odd value such as `int64(9999999999999999)` or `int64(1<<53+1)` vs `float64(1<<53)` would kill it; `NaN` vs `int64` is likewise unpinned.)
- **EVIDENCE:** [rc736_fork_reads_test.go:65-78](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/rc736_fork_reads_test.go#L65-L78), [fork_reads.go:241-252](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/fork_reads.go#L241-L252)
- **SCOPE:** `internal/engine/qdrant/rc736_fork_reads_test.go`

### F3
- **UNIT:** U1
- **SEVERITY:** Low
- **VERDICT:** CONFIRMED
- **REASON:** Surviving mutants and cell-map pin gaps in L4 and L5/L9:
  1. **L4 (`TestRC736L4_Prefix`)** — Brief row L4 requires "`Total` counts only prefix matches; the window is cut after". Because the matching row `ab1` is seeded at `chunk_order_int: 1` (index 0) and queried with `Offset: 0, Limit: 1`, a mutant that slices `[0:1]` *before* applying `IDPrefix` (while counting `Total` from prefix matches) still returns `["ab1"]` and `Total: 2` (INFERRED). Additionally, no seeded non-matching row contains `"ab"` internally (only `ac1`, `b1`), so mutating `strings.HasPrefix` to `strings.Contains` at `fork_reads.go:108` survives (INFERRED).
  2. **L5 / L9 (`TestRC736L5_SortKeys`, `TestRC736L9_EmptyListAndNumberAgainstList`)** — Design row L5 requires "list keys lexicographic". In L5 every list has length 1, and in L9 the multi-element lists (`[0.5, 9.0]`, `[2.0, 3.0]`) are already separated by element 0 (`0.5`, `1.0`, `2.0`) and length (`[2.0]` vs `[2.0, 3.0]`). A mutant in `compareSortValues` that compares only element `0` and then `len(left)-len(right)` (ignoring elements at index `>= 1`) survives every pin (INFERRED).
- **EVIDENCE:** [rc736_fork_reads_integration_test.go:216-232](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/rc736_fork_reads_integration_test.go#L216-L232), [fork_reads.go:107-127](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/fork_reads.go#L107-L127), [rc736_fork_reads_test.go:47-97](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/rc736_fork_reads_test.go#L47-L97), [fork_reads.go:196-202](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/fork_reads.go#L196-L202), [rc736_implementer_brief.md:141-146](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc736_implementer_brief.md#L141-L146)
- **SCOPE:** `internal/engine/qdrant/rc736_fork_reads_integration_test.go`, `internal/engine/qdrant/rc736_fork_reads_test.go`

### F4
- **UNIT:** U1 / U2 / U3
- **SEVERITY:** Low
- **VERDICT:** CONFIRMED
- **REASON:** Two stale/inaccurate comments introduced by the diff:
  1. `compareSortValues` cites `search.py:1560-1574` as prod's sort key; in both `ragflow_p1` and `vision_sidecar/vendor`, `search.py:1560-1574` is `Dealer.get_filters` (not sorting; prod's sort key is in `qdrant_conn.py:526-545`, and `OrderByExpr` construction is in `search.py:1717-1724`).
  2. `internal/engine/rc736_fork_reads_test.go:23` still reads `(U1 chunk list)` though the file covers U1, U2, and U3 router tests.
- **EVIDENCE:** [fork_reads.go:178-179](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/fork_reads.go#L178-L179), [search.py:1560-1574](file:///home/jo/rf/ragflow_p1/rag/nlp/search.py#L1560-L1574), [rc736_fork_reads_test.go:23](file:///home/jo/rf/ragflow_go-rc736/internal/engine/rc736_fork_reads_test.go#L23)
- **SCOPE:** `internal/engine/qdrant/fork_reads.go`, `internal/engine/rc736_fork_reads_test.go`

## Answers

1. **Round-1 fold (`compareScalars` + handler narrowing):**
   - **NaN ordering:** Total and consistent across `float64`-`float64` and `float64`-`int64`: `NaN` sorts last ascending / first descending, `NaN == NaN` returns `0`, and `exactNumber` guards `math.IsNaN(n)` before `big.NewFloat(n)` so `SetFloat64(NaN)` never panics (`EXTERNAL`, `https://pkg.go.dev/math/big#Float.SetFloat64`; INFERRED).
   - **`±Inf`:** `big.NewFloat(±Inf)` succeeds without panicking and `xn.Cmp(yn)` orders `-Inf < int64 < +Inf` (`EXTERNAL`, `https://pkg.go.dev/math/big#Float.SetFloat64`; INFERRED).
   - **`int64` vs `float64` exactness:** `new(big.Float).SetInt64(n)` sets 64-bit precision (exact for full `int64`), `big.NewFloat(f)` uses 53-bit precision (exact for all finite `float64`), and `Cmp` compares exact values across precisions (`EXTERNAL`, `https://pkg.go.dev/math/big#Float.SetInt64`; INFERRED).
   - **Other `normalizeNumbers` types:** `bool` (and `float64`-overflow strings) fall to text comparison vs Python's numeric `bool` sort — see **F1**.
   - **Handler narrowing ([chunk.go:230-234](file:///home/jo/rf/ragflow_go-rc736/internal/handler/chunk.go#L230-L234)):** No error reachable from `ChunkService.List` that should answer its code now gets HTTP 500 (INFERRED). Permission errors are caught earlier by `respondPermissionErrorIf` ([chunk.go:225](file:///home/jo/rf/ragflow_go-rc736/internal/handler/chunk.go#L225)); `chunkNotFoundError`, `addChunkError`, and `updateChunkError` are not returned by `List`; only `*types.CodedRefusal` is returned by `ListDocumentChunks` on fork keywords; `*infinity.poolExhaustedError` keeps HTTP 500 as intended. (`ChunkService.List` at [chunk.go:1159](file:///home/jo/rf/ragflow_go-rc736/internal/service/chunk/chunk.go#L1159) still checks `service.ErrorCoder`, which is currently equivalent because `*types.CodedRefusal` is the only `ErrorCoder` reachable from `engine.ListDocumentChunks`.)
2. **Fresh lens & binding U2 fork-reach check ([rc736_design.md:344-347](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc736_design.md#L344-L347)):**
   - Surviving mutants and stale comments are recorded in **F2–F4**.
   - **Binding fork-reach confirmation:** Confirmed across all Go apply choke points that no fork write path can produce `imagetemps-…` or cross-dataset `img_id`s: `forkrun.Runner.Run` refuses custom pipelines (`refuseCustomPipeline`, [runner.go:311](file:///home/jo/rf/ragflow_go-rc736/internal/ingestion/forkrun/runner.go#L311), [admit.go:147](file:///home/jo/rf/ragflow_go-rc736/internal/ingestion/forkrun/admit.go#L147)); canonical parse results run with `FreshDocument: true` ([runner.go:611-612](file:///home/jo/rf/ragflow_go-rc736/internal/ingestion/forkrun/runner.go#L611-L612)) where `ValidateResult` restricts `allowedBucket` to `e.Scope.KBID` and checks `img_id`/`display_img_id` against admitted objects ([validate.go:77-86,342,372-390,471-488](file:///home/jo/rf/ragflow_go-rc736/internal/visioncanonical/validate.go#L77-L86)); vision and enrichment gateways enforce `g.attempt.KBID` ([visiongateway.go:421-428,510](file:///home/jo/rf/ragflow_go-rc736/internal/ingestion/forkindex/visiongateway.go#L421-L428), [enrichment.go:271-278](file:///home/jo/rf/ragflow_go-rc736/internal/ingestion/forkindex/enrichment.go#L271-L278)); manual chunk writes call `refuseForkChunkWrite` ([chunk.go:1546,2009,2103](file:///home/jo/rf/ragflow_go-rc736/internal/service/chunk/chunk.go#L2009-L2011)); and `qdrant.DocEngine.InsertChunks` returns `ErrUnsupported` ([docengine.go:87-89](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/docengine.go#L87-L89)).

## Round-1 Resolutions

- **r1 C2 (`compareScalars` int64 > 2^53):** **RESOLVED** in `9e0df96982` (`exactNumber` via `math/big` handles `int64`, `float64`, `NaN`, and `±Inf` accurately; minor optional follow-ups in F1/F2).
- **Handler narrowing (`ListChunks` `*types.CodedRefusal`):** **RESOLVED** in `f50ced137c` (narrows HTTP 200 coded response strictly to `*types.CodedRefusal` with no unintended HTTP 500 regressions; unit-pinned by `TestChunkHandlerListChunksAnswersOnlyTheRefusalWithItsCode`).

## Verdict & Remaining Risk

**Verdict: SHIP**

Remaining risk:
- **F1 (`bool` / float64-overflow strings on sort keys) — regression of this diff (narrow):** Only affects a fork document whose Qdrant sort key holds a JSON boolean or `> float64` overflow value; real sort fields are integer/timestamp values.
- **F2–F3 (pin hardening gaps on `L4`, `L5`, `L9`) — regression of this diff (test-only):** Production logic for `IDPrefix`, `exactNumber`, and multi-element list comparison is correct by inspection, but the noted mutants are not yet killed by unit/integration pins.
- **MySQL execution of `DatasetVisionGenerations` ([fork_vision_generation.go:57-71](file:///home/jo/rf/ragflow_go-rc736/internal/dao/fork_vision_generation.go#L57-L71)) — regression of this diff (untested on MySQL):** All tests calling `DatasetVisionGenerations` (`au`, `di`) run on SQLite (`ei` `C2` fails earlier at `forkReadSurface`). The generated SQL (`SELECT DISTINCT vision_generation FROM task WHERE doc_id IN (SELECT id FROM document WHERE kb_id = ?) AND task_type IN (?, ?) ORDER BY vision_generation`) is valid MySQL 8 under `ONLY_FULL_GROUP_BY` (INFERRED).
- **`FindDocumentImageOwner` hyphen-less `ImageID == DatasetID` ([fork_reads.go:269](file:///home/jo/rf/ragflow_go-rc736/internal/engine/qdrant/fork_reads.go#L269)) — regression of this diff (unreachable via HTTP):** `strings.Cut` ignores `found`; both production callers (`GetDocumentImage`, `GetDocumentImageForDocument`) already reject image IDs without `"-"`.
- **Fork chunk list keyword search (RC-739 / U4), `?id=` miss/pagination parity, `sortKnowledgeGraph` instability, and `display_img_id` web parity — pre-existing / deferred by design.**

