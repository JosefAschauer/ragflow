# P-RC267 U5 design: the query carriers (2026-12-07, r2b: sol r1 F1-F8 applied; sol r2 SHIP WITH FIXES, binding fixes in §8)

This design implements PLAN.md (r3c, operator-approved 2026-12-05) §2 D3 (the "query, probe, answer" row and "One
source for both query carriers"), §3 row U5 and §4 row U5. It also carries U4's binding note O3
(`u4_implementation.md` §7). It was written at `prc267/go` `d4198698d` (U1-U4 rebased onto U0). U5 changes Go only.
The sidecar half of D3 (`KB_FIELDS`, `get_vision_generations`) landed in U4 and is pinned there (Q11-Q15).

## 0. Impact (CodeGraph `callers`, 2026-12-07, untruncated, plus grep for unqualified literals in `forkquery`)

| Symbol | Production callers | Test callers | Notes |
|---|---|---|---|
| `forkquery.Dataset` (`registry.go:34`) | `route.FrameKBs` (`datasets.go:48`), `Shell.retrieve` (`route.go:714`); `checkScope` (`route.go:968`) reads `.ID` only | `gateway_test.go:296-305` (`datasets`, `tenantsOf`), `:321-323` (`register`), `:1858-1896` (`TestRegisterValidates`); `chat_fork_test.go:948` (`TestForkTurnDelegation`) | `labdata.Dataset` (`labdata/selection.go:13`) is a different type (U10) |
| `forkquery.Registry.Register` / `build` | through the interfaces `route.Delegations` (`frame.go:62`) and `forkanswer.Delegations` (`laberror.go:168`); called by `retrieve` (`route.go:721`) and `forkTurn` (`chat_fork.go:185`) | `gateway_test.go:323, 1314, 1330, 1859-1896, 2005, 2173` | admission is an exact-name map (`e.collections[name]`), §1 S4 |
| `DBStore.knowledgebases` (`store.go:107`) | `KnowledgebasesByIDs` (`:135`), `KnowledgebaseByID` (`:142`) | route goldens (`seed`), `store_mysql_integration_test.go` | every fork query, probe and chat row comes from this one SELECT (§1 S1) |
| `route.KnowledgebasesByIDs` | `Shell.retrieve` (`route.go:442`), `handler.go:132` (the route predicate, reads `.Profile` only), `chat_fork.go:85` (`forkRoute`, through `forkKBReader`) | — | |
| `route.KnowledgebaseByID` | `serve` `:606` (embedding of `kbIDs[0]`), `retrieve` `:708` (spelling refusal), `fork_eval.go:27,41` (tenant and parser_config only), `forkEmbeddingCheck` (`service/dataset/fork_embedding_check.go:180`; a read error is `storeRaised`) | — | none of these builds a frame or a delegation (sol r1 F7) |
| `FrameKBs` | `forkTurn` (`chat_fork.go:166`) | `TestFrameKBsCarryEachRowsVisionGeneration`, `TestVisionGenerationWireGolden` | |
| `frameKB` | `FrameKBs`, `retrieve` (`route.go:715`) | — | already copies `VisionGeneration` (U4) |

**Exit check for the generation-0 literals (`codegraph callers VisionName`).** After U5 the non-test sites that still
pass a literal 0 are exactly the ones PLAN assigns to later units:

- U6: `qdrant/vision_lifecycle.go:14` (`VisionCollectionNames`) and `qdrant/vision.go:232` (`DropVisionCollection`);
- U10: `labdata/selection.go:29`.

Every other `VisionName` caller (`runner.go:1042`, `enrich.go:206`, `visualgraph.go:187`, `enrichment.go:170`,
`visiongateway.go:59`) passes a value since U3. `registry.go:248` is U5's.

## 1. Sites (read at `d4198698d`)

- **S1 `DBStore.knowledgebases`** (`route/store.go:93-133`). `kbScan` gains `VisionGeneration int32`. The SELECT
  gains `k.vision_generation`, and the copy into `Knowledgebase` sets it. The column is `NOT NULL DEFAULT 0` after
  U1's migration, so the scan field is not a pointer.
- **S2 `FrameKBs`** (`route/datasets.go:39-51`, chat). `forkquery.Dataset` gets `VisionGeneration:
  rows[i].VisionGeneration`, from the same `rows[i]` that `frameKB` copies.
- **S3 `Shell.retrieve`** (`route/route.go:690-720`, query and probe). The loop reads `row := byID[id]`. `byID` is
  built from the `KnowledgebasesByIDs` rows of `serve` `:442`, passed to `retrieve` (`:678`). Both the
  `forkquery.Dataset` (`:714`) and `frameKB(row, …)` (`:715`) take that row. The `serve` `:606` read (`kb`, the
  embedding of `kbIDs[0]`) and the `retrieve` `:708` read (spelling refusal) never feed either carrier, and U5 does
  not make them (sol r1 F7).
- **S4 `Registry.build`** (`forkquery/registry.go:233-255`). `qdrant.VisionName(tenant, ds.ID, 0)` becomes
  `qdrant.VisionName(tenant, ds.ID, int64(ds.VisionGeneration))`. The loop stays tenant × dataset, as the vendored
  `_vision_collection_names` (`search.py:297-300`) is. Admission is an exact-name lookup in `e.collections`, so a
  delegation at gN admits `…_gN_vision` (for N = 0 the unsuffixed name, U2's codec) and no other generation's
  name, for every request shape on a vision collection: `exists`, the vision searches (S19/S20), the group scroll
  (S22) and the by-id read (S25). The S24 relation scroll targets the text collection (`search.py:788-800`); on a
  vision name `checkScroll` takes S22 first (`shapes.go:900-903`), so S24 is not a vision-name shape (sol r1 F3).
- **S5 `forkquery.Dataset`** gains `VisionGeneration int32`. The comment on `Delegation.Vision`
  (`registry.go:50-54`) names the per-dataset collection at the dataset's generation.
- **Not in U5:** `labdata/selection.go` (U10); `vision_lifecycle.go` and `vision.go:232` (U6). `handler.go:132` and
  `fork_eval.go` read no generation.

## 2. Clarifications against PLAN

- **C1, the bump window.** PLAN D3 says a bump after the route's read leaves the request on the old generation. In
  Go the frame and the delegation are built from one row slice (S2, S3), so they cannot disagree; the only window
  is between the route's read and the worker's searches. The worker never reads the generation live (U4's adapter
  answers from the frame). A bump needs 0 points (D1), so the old generation's collection is empty or absent. The
  §4 cells P9-P14 pin what the worker does in that window, in each mode, with the fake gateway answering as the
  real Go gateway does (C2).
- **C2, what the gateway answers.** The Go gateway forwards `GET /collections/<name>/exists` for an admitted name
  (`gateway.go:142-194`) to Qdrant, which answers `exists: false` for an absent collection. The vendored
  `QdrantConnection.search` (`qdrant_conn.py:1605`) keeps only the names whose strict check
  (`_collection_exists_strict`) answers true (`:1626`). Since RC-464 a *failed* check raises; a false answer drops
  the name. A missing name raises only when a lexical expression is present (`:1635-1637`), which the vision
  branch's `[multi_expr]` search (`search.py:651-663`) does not send; the cells pin that the vision branch raises
  nothing. `q1_fake_gateway.FakeGateway` answers `{"exists": coll in store}` (`:513-514`), the same shape.
  The other vision sites that name the old generation also skip an absent collection without raising: the sparse
  leg (`search.py:721`; its vector is `"sparse"`, not `"text_lexical"`), the neighbour fetch (`:824` →
  `qdrant_conn.py:1585`), patch grounding (`:1002` → `:1477`) and group annotation (`:1334`). The bump cells' fixture
  enables each of these branches, or the cell names the ones it leaves off (sol r1 F8). The cells therefore run through the real `QdrantConnection` against
  `FakeGateway`, not through a `Store` stub, so they take the production branch (exists false → skip).
- **C3, the O3 binding, corrected path.** U4's note names `internal/forkquery/testdata/probe_frames.json`. The file
  is `vision_sidecar/testdata/probe_frames.json` (`probe_test.go:22`); there is no such file under
  `internal/forkquery/testdata/`. "The route golden" is `TestRetrieveLegsJobFrame` (the only Go test that writes a
  frame's `kbs` into a shared file). The route goldens' `assertFrame` (`golden_test.go:771`, `:829-836`) **does**
  compare each `kbs` row by `DeepEqual`, with a `want` whose `VisionGeneration` is left at 0; it is the other half
  of O3. U5 takes `want.VisionGeneration` from the seeded row in the test database (the world map has no such key)
  and adds one route-golden cell at 17 (P16) (sol r1 F5).
- **C4, where N≠0 comes from.** The golden world (`q1_retrieval_goldens.json` `world.datasets`) carries no
  `vision_generation`, and `seed` (`golden_test.go:522-528`) creates the knowledgebase rows without it, so every
  route golden runs at 0. U4's O5 keeps the fake world at 0, and U5 keeps it so: no generator change and no
  regeneration of `q1_retrieval_goldens.json`. N≠0 comes from a test-local row update after `seed`
  (`UPDATE knowledgebase SET vision_generation = 17 WHERE id = KB1`) in the tests that need it. `probeT1` does this,
  so `probe_frames.json` is re-recorded with `"vision_generation": 17` on both frames. The sidecar's
  `SharedFrameTests` (`test_canonical_probe.py:155-169`) reads the file through `read_probe_request`, which admits
  any in-range int (U4 Q12), so it passes unchanged; it is re-run.
- **C5, the U4 pins U5 relies on and does not repeat.** Q11 (`frameKB` copies the value), Q12 names (the vendored
  core names each row's generation under a query binding and an answer binding), Q13 (`get_vision_generations`) and
  Q14 (`annotate_group_displays`). U5 adds the probe binding's naming (P8) and the end-to-end bump cells.

## 3. Failure states

- **S1 read error:** `KnowledgebasesByIDs` returns the error. The query route fails as any store error does
  (`route.go:443-445`), chat as `fork chat: %w` (`chat_fork.go:86-88`). Nothing is registered.
- **The column is missing** (an unmigrated database): the SELECT fails with the driver's unknown-column error, the
  same path. U1's start-time `require…` refuses to start the server first, so this is reachable only in a test.
- **S4 encode refused** (`VisionName` returns an error, e.g. a negative generation): with `Vision` on, `Register`
  returns the error; the route answers `FailDelegation` (`route.go:723-725`), chat its existing register error, and
  nothing is sent to a worker. With `Vision` off, `build` never calls the codec (`registry.go:240-242`), so the
  delegation registers and the worker refuses the frame by name (`canonical.py:80-86` via `canonical_query.py:345`).
  The column is `NOT NULL DEFAULT 0` and every writer bumps from it (D1), so a negative value needs a manual
  database write. U5 does not add a vision-off validation; P7b pins the worker refusal (sol r1 F6).
- **The bump window (C1):** no error. The request searches the old generation's empty or absent collection and the
  legacy collection.

## 4. Pins (one per cell, written first, each mutation-checked; the cell × mutant table is recorded)

N = 17, decoy M = 3, as in U4. The sidecar cells run through the mode's real worker path, `QdrantConnection` and
`FakeGateway`; they observe the gateway's request log (`FakeGateway.requests`, `q1_fake_gateway.py:451`).

| # | Cell | Tier |
|---|---|---|
| P1 | `DBStore.KnowledgebasesByIDs` over `openTestDB` with two seeded datasets at 17 and 3 returns each row's value; `KnowledgebaseByID` the same. A GORM `DryRun` probe of the SELECT shows `k.vision_generation` in one statement | unit (SQLite) |
| P1m | P1 on MySQL through `mysqlTestDB` (`store_mysql_integration_test.go`) | integration |
| P2 | `FrameKBs`: rows at 17 and 3 give `Dataset.VisionGeneration` 17 and 3, each equal to its `FrameKB` row's value | unit |
| P3 | `retrieve` (query route) in a vision-on world (a dataset with `enable_vision_rag`, so `Delegation.Vision` is true) with two datasets of one tenant, seeded at 17 and 3: the spied `Register` call's `Datasets` and the frame's `kbs` carry 17 and 3, pairwise equal. `kbIDs[0]` is the dataset at 3, so a generation taken from `serve`'s `:606` row fails the cell. Name admission is P5/P6's (sol r1 F4) | unit (route) |
| P4 | `forkTurn` (chat): `TestForkTurnDelegation`'s two rows at 17 and 3 → `d.Datasets` and `frame.KBs` carry them, pairwise | unit (service) |
| P5 | registry, one tenant: a delegation with datasets at 17 and 0 admits `…_KBa_g17_vision`, the unsuffixed `…_KBb_vision` and the legacy name; it refuses `…_KBa_vision` (g0), `…_KBa_g16_vision`, `…_KBa_g18_vision` and `…_KBb_g1_vision`, on the `exists`, vision search (S19/S20), group scroll (S22) and by-id read (S25) shapes (sol r1 F3) | unit (forkquery) |
| P6 | registry, two tenants × two datasets at 17 and 3: all four cross-product names carry their dataset's generation | unit (forkquery) |
| P7 | registry, `Vision` on: a negative generation → `Register` refuses (the codec's error), nothing registered | unit (forkquery) |
| P7b | `Vision` off: a frame row with a negative generation is refused by the worker by name (`vision_generation`); covered by U4 Q12 −1, named here (sol r1 F6) | existing sidecar pin |
| P8 | probe binding naming: `Dealer._vision_collection_names` under the probe worker's binding with rows at 0 and 17 → `…_vision` and `…_g17_vision` (C5: query and answer are Q12) | sidecar |
| P8w | mixed generations through a worker run, one cell per mode (query, probe, answer): datasets at 17 and 3 of one tenant, each with points in its own collection; the request log shows a vision search of `…_KBa_g17_vision` and of `…_KBb_g3_vision`, none of `…_KBa_vision`, `…_KBb_vision`, `…_g3` for KBa or `…_g17` for KBb, and the answer holds hits of both datasets (sol r1 F2) | sidecar (fake gateway) |
| P9 | bump window, query, **absent**: frame row at 3; `FakeGateway` holds `…_g4_vision` with the dataset's points and the legacy collection with the dataset's points; `…_g3_vision` absent. The request log shows an `exists` request for `…_g3_vision`, no search of it, and no request naming g4; the answer holds the legacy hits; nothing raises (sol r1 F1) | sidecar (fake gateway) |
| P10 | bump window, query, **empty**: as P9 with `…_g3_vision` present and empty; the log shows a search of `…_g3_vision` that returns no hit, and no g4 request (sol r1 F1) | sidecar |
| P11 | P9 in probe mode | sidecar |
| P12 | P10 in probe mode | sidecar |
| P13 | P9 in answer mode | sidecar |
| P14 | P10 in answer mode | sidecar |
| P15 | O3, probe: `TestRetrieveLegsJobFrame` with `KB1` at 17 (C4) writes `"vision_generation": 17` into both frames of `probe_frames.json`; `SharedFrameTests` passes on the re-recorded file | unit + sidecar |
| P16 | O3, route golden: `assertFrame` takes `want.VisionGeneration` from the seeded row; one golden case run with its dataset updated to 17 passes, and fails if the frame carries 0 (sol r1 F5) | unit (route) |

The P9-P14 fixture enables the sparse leg, the neighbour fetch, patch grounding and group annotation (C2), or the
cell names each branch it leaves off and why (sol r1 F8).

**Mutants (at least):**

| Mutant | Cells that must fail |
|---|---|
| M1 the SELECT drops `k.vision_generation` | P1, P1m |
| M2 the `kbScan` → `Knowledgebase` copy drops the field | P1, P1m |
| M3 `FrameKBs` leaves `Dataset.VisionGeneration` 0 | P2, P4 |
| M4 `retrieve` leaves `Dataset.VisionGeneration` 0 | P3 |
| M5 `serve` passes its `:606` row (`kb`) into `retrieve`, and `retrieve` takes every dataset's generation from it (sol r1 F7) | P3 |
| M6 `build` passes 0 | P5, P6 |
| M7 `build` uses the first dataset's generation for all datasets | P5, P6 |
| M8 `build` passes `ds.VisionGeneration + 1` | P5 |
| M9 sidecar: the `get_vision_generations` adapter answers frame value + 1 (a live read stand-in) | P8w, P9-P14 |
| M9b sidecar: the adapter answers `{}` (the per-dataset name dropped, legacy only) (sol r1 F1) | P8w, P9-P14 |
| M10 `probeT1` without the row update | P15 |
| M11 `assertFrame`'s `want` keeps `VisionGeneration` 0 | P16 |

If a fake for answer mode cannot reach the vendored `_vision_collection_names` through `QdrantConnection` and
`FakeGateway`, the implementer stops and reports; P8w (answer), P13 and P14 are not replaced by a `Store` stub
without a lead ruling.

## 5. Done criteria

- Every cell is pinned and its mutant killed, with the table in the implementation record.
- `bash build.sh --test ./internal/forkquery/... ./internal/service/...` (through `go-lab-test.sh`) is green; then
  the package-scoped run of `./internal/...` shows no failure against the tip's baseline.
- The integration tier for `./internal/forkquery/route/` (`TestGoldensMySQL` and P1m) passes on the lab MySQL image
  through `go-lab-mysql-it.sh`.
- The all-tags compile check shows no new failure; the only known one is RC-497 (`pipeline_e2e_test.go:75,99`).
- Sidecar: `test_canonical_query`, `test_canonical_probe` and `test_canonical_answer` in the lab image show no
  pass → fail against `rebase_u0/suite_tip.json`; the class-(c) ids of `u0x/classes.tsv` stay as classed (U7/U8).
  `vendor_tool.py verify` ok; pyright on the lab config shows no new error.
- The build in `build-u2adm/bin-prc267` links with LLD 20, and every mode's help runs.
- U2's grep pin (no `_vision` literal outside the codec) passes.
- The exit check of §0 holds (only the U6 and U10 literal-0 sites remain).
- Commits on `prc267/go` in the worktree, staged by explicit path.

## 6. Review

- **This design:** one sol pass (`TIER: regular`), findings to `u5_sol_r1_findings.md`.
- **The diff:** sol, findings to `u5_diff_sol_r1.md`. The astra pass of PLAN §6 is for U7, U8 and U9, not U5.

## 7. Review record

- **sol r1** (gpt-6.2-sol, `u5_sol_r1_findings.md`, on r1 `6cbddc28d`): **REVISE**, F1-F8 (F1 High; F2-F5 Medium;
  F6-F8 Low). The lead re-read F3 (`shapes.go:900-903`), F4 (`registry.go:295-324`), F5 (`golden_test.go:829-836`)
  and F6 (`registry.go:240-242`) against the code. All eight are applied in r2, each marked "(sol r1 Fn)". The
  reviewer cleared S1-S5, C1, C2, C4 and the §0 exit check; r2 sends back only the pin table, C2's added text,
  C3, §3 and the §0 row.
- **sol r2** (gpt-6.2-sol, `u5_sol_r2_findings.md`, on r2 `7f5aa42d4`): **SHIP WITH FIXES**. F1-F6 closed; F7, F8
  partial; R2-1..R2-4 new (R2-1 Medium, the rest Low). The two-round cap is reached; the fixes in §8 bind the
  implementer and need no further design round.

## 8. Binding fixes from sol r2 (on the implementer)

- **R2-1 (P8w):** "hits of both datasets" is not enough, because the text branch also returns both datasets.
  Assert that the g17 query's and the g3 query's `answered` lists (request log) hold that dataset's seeded vision
  point ids, and that the output holds vision-derived chunks.
- **F8 rest (P9-P14):** in the absent cells (P9, P11, P13) every request naming g3 is an `exists`; no by-id read
  (`POST …/points`), no query. In the empty cells (P10, P12, P14) the log shows the by-id read on g3 for each
  enabled by-id branch (`get_points_payloads`, `qdrant_conn.py:1584`; `retrieve_vision_vectors`, `:1477`), so the
  absent cells' negative assertion is not vacuous.
- **R2-2 (tier):** answer mode has never run against `FakeGateway`. The real answer worker installs `Dealer(conn)` on
  START's `gateway_url` (`canonical_answer.py:339-344`) and loads its modules against START's `database` (`:337`),
  so P8w (answer), P13 and P14 run in the lab image with the lab MySQL (as the real-main test does,
  `test_canonical_answer.py:2172`). The §4 stop clause applies if the fixture cannot be built.
- **R2-3 (P16):** `runGoldens` owns `db := seed(...)` (`golden_test.go:947`). After a test-local UPDATE to 17, pass
  the expected generation to `assertFrame` through a new parameter at its three call sites (`golden_test.go:962`,
  `route_test.go:432`, `:1211`), not through `extra` (that feeds the params `want`). The expected value is the
  constant 17 or a direct row read, never a `DBStore` read (under M1/M2 both sides would be 0).
- **R2-4 (fixture):** `World.build` makes only the unsuffixed `ragflow_TA_KBV_vision` and the legacy collection
  (`q1_fake_gateway.py:197-209`), and `configure()` rebuilds the world (`:472-481`). The cells inject the g17, g3,
  g4 and empty-g3 collections (and a second vision dataset's points for P8w) into `gateway.world.store` after
  `configure`. The store for every existing cfg stays byte-identical, so the g0 recordings (C4, O5) do not move.
- **F7 rest:** §3's S1 read-error row also covers `forkEmbeddingCheck` (`KnowledgebaseByID` → `storeRaised`); no
  pin change.
