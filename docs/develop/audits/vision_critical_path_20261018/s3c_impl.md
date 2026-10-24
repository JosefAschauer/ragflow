# S3c implementation (2026-10-24)

Spec: `s3c_design.md` r1 §2-§3, brief `brief_s3c_implement.md`. Worktree `/home/jo/rf/ragflow_go-s3c`, branch
`lab/s3c` from `8fa806186`. Nothing deployed.

## Hard facts

- Tests: `LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc2
  bash docker/go-lab-test.sh …` (runs `build.sh --test` in the offline builder). A fresh worktree needs the
  gitignored mountpoints `.cache/`, `internal/binding/cpp/cmake-build-release/` and `ragflow_deps/cl100k_base.tiktoken`.
- Mutation checks: the package copied to the scratchpad, one mutant applied, overlaid read-only over
  `/src/internal/forkquery` through `BUILDER_EXTRA`, the pin's test run; "killed" = the pin's test reports
  `--- FAIL`.
- Recorded bodies: `internal/forkquery/testdata/answer_requests.json`, 11 bodies copied verbatim from
  `s3b/classify/{tcm,music}_store.jsonl` (seq 154, 175, 190, 191, 193, 194, 202, 1188, 1190, 1200; music 20). The
  loader checks each body against its `req_sha256` and then maps the lab ids to the test ids (`ids`). Responses are
  synthetic (the fake Qdrant of `gateway_test.go`).

## Slice 1: grammar (`shapes.go`)

Impact checked (CodeGraph `callers`, this session): `parseFilter` ← `checkFilter`, `checkVisualGraphFilter`;
`checkFilter` ← `checkHybrid`, `checkDenseOnly`, `checkMaxSim`, `checkVisionSparse`, `checkScroll`;
`filterMatchKeys` ← `checkScroll`; `checkVisualGraphFilter` ← `checkScroll`; `checkScroll` ← `serveScroll`, test
`shapeOf`. No method values among them (Serena not needed). `checkMetaFilter` keeps its own clause reader.
`sameKeys` became generic over the map's value type (its callers pass `map[string][]any` and now `map[string]any`).

Changes: `parseFilter` reads match-value clauses into a third map and refuses a key repeated across the three clause
kinds; `leafSpec.valueRequired`, checked first in `checkFilter` (before the match-any and is_empty sets and every
scope check); a value `doc_id` is the one-element list on the existing doc branch; `page_num_int` non-negative JSON
integers (`limitValue`), a non-empty list or one value; `sectionPagesLeaf` (S29) and `continuationLeaf` (S30);
`filterMatchKeys` returns the match-any and match-value keys; `checkScroll` dispatches S29/S30 after the `id` cases;
`checkVisualGraphFilter` refuses any value clause. Docs: shape comment, package doc (`registry.go:1-12`),
`vision_sidecar/QUERY.md` shape list.

Pins: `internal/forkquery/section_test.go`.

| Pin | Test | Mutant | Result |
|---|---|---|---|
| P1 | `TestSectionReadsAreAdmitted/P1` | M1 drop the S29 dispatch case | killed |
| P2 | `…/P2` | M2 require `len(pages) > 1` | killed |
| P3 | `…/P3` | — (by design; M1 also kills it) | M1 killed |
| P4 | `TestSectionChainDrainAndRestart` | M4 skip `restartChain` on first pages | killed |
| P5 | `TestSectionChainRestartForgetsEarlierOffsets` | M5 keep offsets across runs | killed |
| P6 | `TestSectionReadsAreAdmitted/P6` | M6 drop the S30 dispatch case | killed |
| P7 | `…/P7` | — (by design; M6 also kills it) | M6 killed |
| P8 | `TestSectionReadsAreScoped/P8` | M8 refuse a value `doc_id` under a restriction | killed |
| P9 | `…/P9` (S29, S30) | M9 ignore the value `doc_id` on the doc branch | killed |
| P10 | `…/P10` (S29, S30) | M10 skip the kb check for the new leaves | killed |
| P11 | `TestSectionFilterRefusals/P11` (`"3"`, `3.5`, `-1`, `1e2`) | M11 accept any JSON number | killed (`"3"` stays refused under M11: not a number) |
| P12 | `…/P12` | M12 accept an empty list | killed |
| P13 | `…/P13` | M13a `compile_kwd` optional; M13b an optional extra key | both killed |
| P14 | `…/P14` (list — an S29 body without S29's exclusions —, no page clause, `"86"`, `86.5`, `-1`, no navigation exclusion, extra key, extra exclusion) | M11; M14 navigation exclusion optional; M18a S30 without the page requirement | all killed ("without page_num_int" added after review r1 F1) |
| P15 | `…/P15` (S29 and S30: `""`, `3`, `{}`) | M15 skip the string check for a value `doc_id` | killed |
| P16 | `…/P16` | M16 drop the cross-kind duplicate check | **survives, as the design says**: the leaves' value/any/empty key sets are disjoint, so `sameKeys` refuses the extra any `doc_id` |
| P17 | `TestValueClausesStayRefusedOnEarlierShapes/P17` | M17 `textSearchLeaf` with `valueRequired doc_id` | killed |
| P18 | `…/P18` | M18a (design's mutant) S30 without the page requirement | **survives**; see below |
| P19 | `…/P19` | M19 drop the value refusal in `checkVisualGraphFilter` | killed |
| P20 | `TestSectionFilterRefusals/P20` | M20 value-set check after the scope checks | killed |
| P21 | `TestSectionReadsOnlyOnTextCollections` (per-dataset vision, legacy vision, doc-meta) | M21 S29/S30 dispatch before the kind cases | killed |
| P22 | `TestSectionPagesAreCheckedAfterTheRead/P22` | M22 skip the kb check in `checkPoints` | killed |
| P23 | `…/P23` | M23 `documents=false` for text scrolls | killed |
| P24 | `TestRefusedSectionPageLeavesNoState` | — (by design) | ledger and chain assertions |

Contradiction with design P18: the named mutant cannot fail the pin. The recorded S16 body carries
`artifact_group_kind` as an exclusion, which `continuationLeaf` refuses on its own, so dropping S30's page
requirement still refuses it; reading a value clause as a one-element match-any (M18b) does not reach the dispatch,
which reads value keys separately, so it survives as well. Two guards refuse the body independently. M18c (S30
without the page requirement **and** with S16's exclusions optional) kills it, so the pin bites once both guards
are gone. For the S16 body P18 is defence in depth like P16; S30's page requirement itself is pinned by P14 "without page_num_int" (the P6 body without its page clause), which M18a kills (review r1 F1).

Classifier re-run (worktree copy of `s3b/classify.sh`, outputs kept in the scratchpad only): TCM 2246 requests,
music 112, S33 control 3, **no refusal left**. Flips against the S3b outputs: TCM S16/filter → S29 711, → S30 112;
music S16/filter → S29 28; S33 control `S21, S21, S29`.

Tests: `bash docker/go-lab-test.sh -count=1 ./internal/forkquery/...` → `ok forkquery`, `ok forkquery/labdata`,
`ok forkquery/route`, `ok forkquery/worker`.

## Slice 2: gateway (`gateway.go`)

Impact checked (CodeGraph `callers`): `serveObject` ← `ServeHTTP`; `serveQdrant` (forkquery) ← `ServeHTTP`;
`serveNeighbours`, `checkNeighbourFetch` ← `serveQdrant`. `Delegation.VisualGraph` is read only by the vision
`POST /points` gate (removed) and `checkScroll`'s S24 case (kept); writers `route.go:616` and `chat_fork.go:180`
unchanged. Counter names: nothing gates on them (`Admitted` feeds the answer turn log and `forkanswer`); `object` now
counts only reads that reach storage, `object_missing` is new. Worker side: `canonical_query.py` `get_object` turns
any non-200 into `RuntimeError` (only 403 + marker is `GatewayRefused`), unchanged; `harness/q1_fake_gateway.py` is
a recording harness, not touched.

Changes: the vision by-id read drops its `VisualGraph` gate (A6; `checkNeighbourFetch` and `serveNeighbours`
unchanged, counter `vision_neighbours` kept); `serveObject` counts the inventory for `(bucket, bucket, key)`
without the document restriction first: 0 → 404 without a marker and `object_missing`; then the restricted count
(0 → `object_scope`); then `admit("object")` and the storage read. Docs: `checkNeighbourFetch`, `serveNeighbours`,
`serveObject` comments, `Delegation.VisualGraph` doc (`registry.go`), `QUERY.md` object route line. The S3b
classifier (`s3b/zz_s3b_classify_test.go`) mirrors the gate drop.

Flipped existing pins: `TestObjectsComeFromTheDelegatedInventory` loses "key outside the inventory" and "key of
another dataset's bucket" (now P29/P30 in `TestObjectMissesAnswerNotFound`); "object of a non-delegated doc" keeps
`object_scope`; `TestVisualGraphNeedsTheDelegationFlag` now admits the by-id read without the visual graph and
expects it forwarded once (the relation scroll stays refused, unforwarded).

| Pin | Test | Mutant | Result |
|---|---|---|---|
| P25 | `TestVisualGraphNeedsTheDelegationFlag` (admitted, forwarded once verbatim, `vision_neighbours` 1) | M25 restore the `VisualGraph` gate | killed |
| P26 | same test, foreign-kb point | M26 skip `checkPoints` in `serveNeighbours` | killed |
| P27 | `TestNeighbourFetchIsCheckedAfterTheRead`, `TestDocMetaByIDIsCheckedByDataset` (unchanged) | — (by design) | pass |
| P28 | `TestVisionVectorReadStaysRefused` (`with_vector: ["vision_late"]`, with and without the visual graph, nothing forwarded) | M28 admit a list `with_vector` | killed |
| P29 | `TestObjectMissesAnswerNotFound/P29` (404, no marker, `object_missing` only, empty ledger, 0 storage reads) | M29a restore the refusal; M29b read storage before the count | both killed |
| P30 | `…/P30` | M30 count without the bucket | killed |
| P31 | `…/P31` (`object_scope`, ledger `[object_scope]`, 0 reads) | M31 drop the restricted count | killed |
| P32 | `…/P32` (`object_scope`, no inventory query: GORM query callback counter) | M32 drop the bucket check | killed |
| P33 | `…/P33` (inventoried key, no stored object: 502, `object` 1, 1 read) | M33 map the storage error to 404 | killed |

Classifier re-run with the mirrored gate: TCM 2246 (11 S25 by-id reads), music 112, S33 3; zero refusals. The A5
object keys are not classified (the classifier covers Qdrant routes); their lab data is slice 4.

Tests: `bash docker/go-lab-test.sh -count=1 ./internal/forkquery/...` → `ok forkquery`, `ok forkquery/labdata`,
`ok forkquery/route`, `ok forkquery/worker`.

Review r1 (`review_s3c_slice2_r1.md`, SHIP WITH FIXES): four Low comment fixes (route.go `visualGraph`,
`visual_graph_test.go` doc, `RefusalNeighbour` and the shape-id comment, `admitted` doc naming `object_missing`),
applied in the follow-up commit; no code change.

## Slice L (`internal/service/chat_fork_stream.go`)

Impact checked: `forkRelay` ← `forkTurn` (`chat_fork.go:145`), CodeGraph. The change touches only the turn log's
two fields: `retire` is read from a non-nil terminal right after `Stream` (before every return, so a refused turn
logs the worker's retire flag; a refusal with a killed worker has no terminal), and the entry is `Warn` whenever
`outcome` is not `final` (refusals, failures and the fork's own `error_*` terminals). No caller reads the log.

| Pin | Test (`chat_fork_turnlog_test.go`, zap observer on `common.Logger`) | Mutant | Result |
|---|---|---|---|
| P34 | refused ledger + `refused` terminal with `Retire` → one entry, Warn, `retire` true, outcome `gateway_refusal` | M34 read `Retire` after the refusal return (the pre-slice code) | killed |
| P35 | refused ledger + `ErrCrashed`, no terminal → Warn, `retire` false, no panic | M35 drop the nil guard | killed (nil dereference panic) |
| P36 | final turn → Info | M36 log every turn at Warn | killed |

Tests: `bash docker/go-lab-test.sh -count=1 ./internal/service/ ./internal/handler/ ./internal/forkanswer/...
./internal/forkquery/...` → all `ok`.

## Closing checks (before the merge)

- `bash docker/go-lab-test.sh -race -count=1 ./internal/service/ ./internal/handler/ ./internal/forkanswer/...
  ./internal/forkquery/...` → `ok service 95.2s`, `ok handler`, `ok forkanswer`, `ok forkquery 41.4s`, `ok labdata`,
  `ok route 137.8s`, `ok worker`; no `DATA RACE`.
- Classifier outputs with slices 1-2 retained: `s3b/classify/s3c_{tcm,music,s33}_out.jsonl` (zero refusals).
- Reviews: slice 1 r1 (`review_s3c_slice1_r1.md`) SHIP WITH FIXES → r2 SHIP; slice 2 r1 (`review_s3c_slice2_r1.md`)
  SHIP WITH FIXES → r2 SHIP; slice L r1 SHIP (`review_s3c_sliceL_r1.md`, which also holds both r2 rounds).
- Lab preflight for the merge (`vision_sidecar/QUERY.md` goes live in the bind mount): `ingestion_task` COMPLETED
  112 / FAILED 8 / STOPPED 2, none RUNNING.
